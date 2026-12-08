"""Databases: the list, the create form, an instance's page and its changes, read replicas, metrics and the SQL console."""
import re
from datetime import datetime

from flask import abort, redirect, render_template, request, url_for
from markupsafe import Markup

from . import apiforms, auth, charts, clock, features, rds
from . import row_actions as row_actions_
from .routes import bp
from .i18n import N_, _

METRICS_REFRESH = 5    # seconds between Metrics card refreshes, matching openrds-api's default sample interval


# ---------------------------------------------------------------- list

@bp.get("/databases")
def databases():
    return _list()


def _list(action_error=None, status=200):
    """The list; `action_error`: what the Actions menu couldn't do (shown above the table)."""
    instances, api_error = [], None
    try:
        instances = rds.list_instances(deleted=True) if auth.logged_in() else []    # logged out: the empty list
    except rds.APIError as e:
        api_error = str(e)
    team = auth.show_team()   # the Team column, after Username, when more than one team is in view
    shown = {k: v for k, v in SORT_COLUMNS.items() if (k != "team" or team) and k not in HIDDEN_COLUMNS}
    sort = request.args.get("sort", "name")
    if sort not in shown:
        sort = "name"
    desc = request.args.get("dir") == "desc"
    instances = sorted(instances, key=lambda i: (shown[sort][1](i), i["name"]), reverse=desc)
    poll = row_actions_.list_poll(instances)
    return render_template("databases.html", instances=instances, api_error=api_error, poll=poll,
                           columns=[(k, _(label)) for k, (label, _key) in shown.items()], sort=sort, desc=desc,
                           selected=request.values.get("selected"), action_error=action_error), status


@bp.post("/databases/actions")
def row_actions():
    """The list's Actions menu (app/row_actions.py)."""
    return row_actions_.handle("console.databases", rds.get_instance, rds.action, rds.delete,
                               lambda n, on: rds.modify(n, deletion_protection=on),
                               _list, _("Choose a database first."),
                               snapshot=lambda n, sid: rds.create_snapshot(sid, n),
                               backup=lambda n: rds.create_backup("db-instance", n, rds.browser_zone()))


# Instances table columns: query value -> (header, sort key). Ties break on name.
SORT_COLUMNS = {
    "name": (N_("Name"), lambda i: i["name"].lower()),
    "engine": (N_("Engine"), lambda i: (i["engine_label"] or "").lower()),
    "topology": (N_("Topology"), lambda i: (i["replica_of"] or i["topology"] or "").lower()),
    "class": (N_("Class"), lambda i: i["db_instance_class"] or ""),
    "location": (N_("Location"), lambda i: (i["location"] or "").lower()),
    "endpoint": (N_("Endpoint"), lambda i: (i["endpoint"].get("address") or "", i["endpoint"].get("port") or 0)),
    "created": (N_("Created"), lambda i: i["created"] or datetime.min),
    "user": (N_("Username"), lambda i: (i.get("created_by") or "").lower()),
    "team": (N_("Team"), lambda i: (i.get("team") or "").lower()),
    "status": (N_("Status"), lambda i: (i["status_label"] or "").lower()),
}


# Columns left out of the table for now (2026-12-07): bring one back by taking it out of this set.
HIDDEN_COLUMNS = {"topology", "location"}


# ---------------------------------------------------------------- create

def _api_wizard(form=None, errors=None, status=200):
    """The create form fed by the API's catalog. A catalog that can't be read shows as an error on the page."""
    try:
        cat = rds.catalog()
    except rds.APIError as e:
        return render_template("wizard_api.html", cat_error=str(e), cfg=None, opts=None, errors={}), 502
    cfg, opts = apiforms.parse(form, cat)
    errors = errors or {}
    name_help = ({"ok": "name" not in errors, "text": errors.get("name") or apiforms.ident_error(cfg["name"]) or _(apiforms.IDENT_HELP_OK)}
                 if cfg["name"] or errors else {"ok": True, "text": _(apiforms.IDENT_HELP_OK)})
    return render_template("wizard_api.html", cfg=cfg, opts=opts, errors=errors, quote=apiforms.quote(cfg),
                           retentions=apiforms.RETENTION_CHOICES, name_help=name_help, engines=cat["engines"],
                           engine_label=apiforms.engine_label(cfg), class_price=apiforms.class_prices(opts).get,
                           cat_error=None), status


@bp.get("/databases/new")
def wizard_page():
    """The create form; query parameters pre-fill it."""
    return _api_wizard(request.args or None)


@bp.post("/databases/new/form")
def wizard_form():
    """The whole form again for the posted choices: htmx swaps it in when the engine changes, since the version,
    size and access fields all depend on it."""
    return _api_wizard(request.form)


@bp.post("/databases/new/preview")
def wizard_preview():
    try:
        cat = rds.catalog()
    except rds.APIError:
        return "", 204   # keep the summary as it was; the create step reports the problem
    cfg, opts = apiforms.parse(request.form, cat)
    return render_template("partials/wizard_api_summary.html", cfg=cfg, opts=opts, errors={}, quote=apiforms.quote(cfg),
                           engine_label=apiforms.engine_label(cfg))


@bp.post("/databases/new/validate-name")
def validate_name():
    name = request.form.get("name", "").strip().lower()
    err = apiforms.ident_error(name)
    if not err:
        try:
            if rds.get_instance(name):
                err = _("An instance named “%(name)s” already exists.") % {"name": name}
        except rds.APIError:
            pass   # can't tell now; the API checks again on create
    return render_template("partials/name_help.html", name_help={"ok": err is None, "text": err or _(apiforms.IDENT_HELP_OK)}, name=name)


@bp.post("/databases")
def create():
    try:
        cat = rds.catalog()
    except rds.APIError as e:
        return _api_wizard(request.form, {"launch": str(e)}, 502)
    cfg, _ = apiforms.parse(request.form, cat)
    err = apiforms.ident_error(cfg["name"])
    if err:
        return _api_wizard(request.form, {"name": err}, 422)
    typed = request.form.get("master_password", "")
    password = typed or apiforms.new_password(cfg["engine"])   # generated only when the form leaves it empty
    try:
        inst = rds.create(**apiforms.body(cfg, password))
    except rds.APIError as e:
        return _api_wizard(request.form, apiforms.form_errors(e), 422 if e.fields else 409)
    # Rendered directly (no redirect) so the password never appears in a URL or history entry.
    page = render_template("instance_created.html", i=inst, password=None if typed else password)
    return page, 201, {"Cache-Control": "no-store"}


# ---------------------------------------------------------------- an instance

def _instance(name, confirm=None, error=None):
    """The API instance called `name` as page context, or a 404 / error page to return instead."""
    try:
        inst = rds.get_instance(name)
        events = rds.events(name) if inst else []
        loc = rds.location_info(inst["location"]) if inst else {}
        snaps = rds.snapshots(name)[:10] if inst else []
        replicas = [r for r in rds.list_instances() if r["replica_of"] == name] if inst and not inst["replica_of"] else []
        groups = [g["db_parameter_group_name"] for g in rds.parameter_groups()] if inst else []
        backups = rds.backups("db-instance", name) if inst and inst["supports"]["logical_backups"] else []
    except rds.APIError as e:
        return None, (render_template("instance_error.html", name=name, error=str(e)), 502)
    if inst is None:
        abort(404)
    settled = not inst["transitional"]
    can = {"stop": settled and inst["status"] == "available" and "stop-start" in loc["capabilities"],
           "start": settled and inst["status"] == "stopped",
           "modify": settled and inst["status"] == "available",
           "delete": settled and not inst["deletion_protection"],
           "replica": settled and inst["status"] == "available" and not inst["replica_of"] and "read-replicas" in loc["capabilities"],
           "promote": settled and inst["status"] == "available" and bool(inst["replica_of"])}
    confirm = confirm if confirm in ("stop", "delete", "promote") and can.get(confirm) else None
    snapshot_default = f"{name[:45]}-{clock.now():%Y%m%d-%H%M%S}"
    return {"i": inst, "events": events, "poll": None if settled else rds.POLL_SECONDS, "can": can, "loc": loc,
            "confirm": confirm, "error": error, "snapshots": snaps, "snapshot_default": snapshot_default,
            "can_snapshot": inst["status"] == "available" and "snapshots" in loc["capabilities"],
            "replicas": replicas, "replica_default": _free_name(f"{name[:58]}-ro", {r["name"] for r in replicas}),
            "groups": groups, "needs_reboot": (inst.get("db_parameter_group") or {}).get("apply_status") == "pending-reboot",
            "logical_needs_reboot": inst.get("logical_replication_apply_status") == "pending-reboot",
            "backups": backups, "backup_error": request.args.get("backup_error"), "kind": "databases", "name": name,
            "can_backup": settled and inst["status"] == "available", "daily": inst.get("daily_backup", False),
            "daily_hour": inst.get("daily_backup_hour_utc"),
            "next_daily": dict(inst["next_daily_backup"], next=rds._ts(inst["next_daily_backup"]["next_at"]))
            if inst.get("next_daily_backup") else None,
            "daily_days": inst.get("daily_backup_retention_days") or rds.DAILY_RETENTION_DAYS}, None


def _free_name(base, taken):
    """`base`, or base2, base3… : the first one not in `taken`."""
    n, cand = 1, base
    while cand in taken:
        n += 1
        cand = f"{base}{n}"
    return cand


@bp.get("/databases/<name>")
def detail(name):
    ctx, err = _instance(name, confirm=request.args.get("confirm"))
    return err or render_template("instance.html", **ctx)


@bp.get("/databases/<name>/live")
def live(name):
    ctx, err = _instance(name)
    return err or render_template("partials/instance_live.html", **ctx)


# ---------------------------------------------------------------- instance changes on the API (phase 2)

def _after(name, fn):
    """Run an API change and go back to the instance page; or show the page with the API's message."""
    try:
        fn()
    except rds.APIError as e:
        ctx, err = _instance(name, error=str(e))
        return err or (render_template("instance.html", **ctx), 409)
    return redirect(url_for("console.detail", name=name), code=303)


@bp.post("/databases/<name>/power")
def power(name):
    act = request.form.get("action")
    if act not in ("stop", "start", "reboot"):
        abort(400)
    return _after(name, lambda: rds.action(name, act))


@bp.post("/databases/<name>/modify")
def modify(name):
    f = request.form
    if ("instance_class" in f or "storage" in f) and not features.on("larger-instances"):
        abort(404)   # Resize and Grow are greyed out while the flag is off; a hand-made request finds nothing
    if "instance_class" in f:
        cls = f["instance_class"]
        return _after(name, lambda: rds.modify(name, db_instance_class=cls))
    if "storage" in f:
        try:
            gib = int(f["storage"])
        except ValueError:
            gib = 0
        return _after(name, lambda: rds.modify(name, allocated_storage=gib))
    if "db_parameter_group" in f:
        grp = f["db_parameter_group"]
        return _after(name, lambda: rds.modify(name, db_parameter_group_name=grp))
    if "deletion_protection" in f:
        on = f["deletion_protection"] == "1"
        return _after(name, lambda: rds.modify(name, deletion_protection=on))
    if "logical_replication" in f:
        on = f["logical_replication"] == "1"
        return _after(name, lambda: rds.modify(name, logical_replication=on))
    if "auto_reboot" in f:
        on = f["auto_reboot"] == "1"
        return _after(name, lambda: rds.modify(name, auto_reboot=on))
    abort(400)


@bp.post("/databases/<name>/delete")
def delete(name):
    snap = None
    if request.form.get("final_snapshot") == "1":
        stamp = request.form.get("final_stamp", "")      # the browser's local time; UTC if it didn't send one
        if not re.fullmatch(r"\d{14}", stamp):
            stamp = f"{clock.now():%Y%m%d%H%M%S}"
        snap = f"{name[:44]}-final-{stamp}"
    resp = _after(name, lambda: rds.delete(name, snap))
    if getattr(resp, "status_code", None) == 303:   # deleted: back to the list (errors come back as (page, status))
        return redirect(url_for("console.databases"), code=303)
    return resp


# ---------------------------------------------------------------- read replicas on the API (phase 3)

@bp.post("/databases/<name>/replicas")
def create_replica(name):
    f = request.form
    new = f.get("name", "").strip().lower()
    err = apiforms.ident_error(new)
    if err:
        ctx, page_err = _instance(name, error=err)
        return page_err or (render_template("instance.html", **ctx), 422)
    return _after(name, lambda: rds.create_replica(name, new, f.get("instance_class") or None, f.get("public_access") == "1"))


@bp.post("/databases/<name>/promote")
def promote(name):
    return _after(name, lambda: rds.promote(name))


# ---------------------------------------------------------------- metrics on the API (phase 3)

@bp.get("/databases/<name>/metrics")
def instance_metrics(name):
    """The Metrics card's body (htmx partial): one small chart per metric for the chosen period."""
    period = request.args.get("period", "15m")
    if period not in rds.METRIC_PERIODS:
        period = "15m"
    try:
        m, error = rds.metrics(name, period), None
    except rds.APIError as e:
        m, error = {}, str(e)
    import time
    return render_template("partials/metrics.html", name=name, period=period, periods=rds.METRIC_PERIODS, refresh=METRICS_REFRESH,
                           tiles=charts.tiles(m, time.time()) if m else [], error=error,
                           step=m.get("step_seconds") if m else None)



# ---------------------------------------------------------------- PostgreSQL logs

def _logs_unreadable(e):
    """Why a database's logs can't be shown, for the page: 409 is the database's state (stopped, creating)."""
    return _("Logs can be read while the database is running.") if e.status == 409 else str(e)


@bp.get("/databases/<name>/logs")
def log_files(name):
    """The Logs card's body (htmx partial): the database's log files."""
    try:
        files, error = rds.log_files(name), None
    except rds.APIError as e:
        if e.not_found:
            abort(404)
        files, error = [], _logs_unreadable(e)
    return render_template("partials/log_files.html", name=name, files=files, error=error)


@bp.get("/databases/<name>/logs/<file>")
def log_page(name, file):
    """A log file from its end, with Older for the portion before."""
    try:
        portion, error = rds.log_portion(name, file), None
    except rds.APIError as e:
        if e.not_found or e.message_code == "RDS-2093":   # no such database or file, or an Oracle database
            abort(404)
        portion, error = None, _logs_unreadable(e)
    from . import consoles
    follow = consoles.ws_path("console.log_follow_ws", name=name) if CURRENT_LOG.fullmatch(file) else None
    return render_template("log.html", name=name, file=file, portion=portion, error=error, follow=follow,
                           autofollow=bool(follow) and request.args.get("follow") == "1")


@bp.get("/databases/<name>/logs/<file>/older")
def log_older(name, file):
    """The portion before byte `before` (htmx partial), above what the page shows. `size` is the file's size when the
    page loaded: a smaller file now means it was rotated meanwhile."""
    try:
        before, size = int(request.args["before"]), int(request.args.get("size") or 0)
    except (KeyError, ValueError):
        abort(400)
    try:
        portion, error = rds.log_portion(name, file, before), None
    except rds.APIError as e:
        if e.not_found or e.message_code == "RDS-2093":
            abort(404)
        portion, error = None, _logs_unreadable(e)
    rotated = portion is not None and portion["size"] < size
    return render_template("partials/log_portion.html", name=name, file=file, size=size, before=before,
                           portion=None if rotated else portion, error=error, rotated=rotated)


CURRENT_LOG = re.compile(r"postgresql-\d+-main\.log")   # the file being written: the one a follow reads


def log_follow_ws(name):
    """Follow the database's current log (phase 5): the console's websocket relay to openrds-api's, from no lines
    back (the page already shows the end of the file)."""
    from . import consoles
    return consoles.relay(lambda cols, rows: rds.open_log_tail(name, 0))


bp.add_url_rule("/databases/<name>/logs/follow/ws", "log_follow_ws", log_follow_ws, websocket=True)


# ---------------------------------------------------------------- the SQL console (psql / SQL*Plus in the browser)

@bp.get("/databases/<name>/console")
def sql_console(name):
    from . import consoles
    try:
        inst = rds.get_instance(name)
    except rds.APIError as e:
        return render_template("instance_error.html", name=name, error=str(e)), 502
    if inst is None:
        abort(404)
    if inst["oracle"]:
        who = Markup(_('SQL*Plus as <span class="mono">SYS</span> in <span class="mono">FREEPDB1</span>. '
                       '<span class="mono">exit</span> ends the session.'))
    elif inst["sqlserver"]:
        who = Markup(_('sqlcmd as an administrator login. <span class="mono">exit</span> ends the session.'))
    elif inst["mariadb"]:
        who = Markup(_('mariadb as <span class="mono">%(user)s</span>. <span class="mono">exit</span> ends the '
                       'session.')) % {"user": inst["user"]}
    else:
        who = Markup(_('psql on <span class="mono">%(db)s</span> as <span class="mono">%(user)s</span>. '
                       '<span class="mono">\\q</span> ends the session.')) % {"db": inst["dbname"], "user": inst["user"]}
    return consoles.page(
        title=_("SQL console"), name=name, who=who, back_href=url_for("console.detail", name=name),
        crumbs=[(_("Database"), url_for("console.databases")), (name, url_for("console.detail", name=name)),
                (_("SQL console"), None)],
        unavailable=None if inst["status"] == "available" else
        _("%(name)s is %(status)s: the SQL console needs it available.") % {"name": name, "status": inst["status_label"].lower()},
        ws_path=consoles.ws_path("console.sql_console_ws", name=name))


def sql_console_ws(name):
    from . import consoles
    return consoles.relay(lambda cols, rows: rds.open_db_console(name, cols, rows))


bp.add_url_rule("/databases/<name>/console/ws", "sql_console_ws", sql_console_ws, websocket=True)
