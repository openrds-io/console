"""System Containers (plan phases 5c and 5d): general-purpose Linux boxes on the openrds-api API.

List, create (location, OS image, size, storage, one of the console's SSH key pairs), and a page per container with
its SSH command, start/stop/reboot/delete, resize, snapshots, metrics and events. Snapshots outlive their container,
so they also have a list of their own, where they can be restored to a new container. A browser console (xterm.js)
reaches a shell in the container through two websocket hops: browser -> this app -> openrds-api, so the API token
never reaches the browser.
"""
import re
import time
from datetime import datetime

from flask import Blueprint, abort, redirect, render_template, request, url_for
from markupsafe import Markup

from . import apiforms, auth, charts, clock, consoles, rds
from . import row_actions as row_actions_
from .catalog import HOURS_PER_MONTH, money
from .i18n import N_, _

bp = Blueprint("containers", __name__)

STORAGE_CHOICES = [10, 50, 100]   # GiB, trimmed to the location's limits; the first is the default (100 GiB at
                                  # most since 2026-12-08: the API's limit)
METRICS_REFRESH = 5
# API field -> form field, so API problems land next to the right input.
FIELD_MAP = {"system_container_identifier": "name", "location": "location", "image": "image",
             "container_class": "container_class", "allocated_storage": "storage", "ssh_public_key": "key",
             "deletion_protection": "deletion_protection"}

SORT_COLUMNS = {
    "name": (N_("Name"), lambda c: c["name"].lower()),
    "image": (N_("Image"), lambda c: c.get("image") or ""),
    "class": (N_("Class"), lambda c: c.get("container_class") or ""),
    "location": (N_("Location"), lambda c: (c.get("location") or "").lower()),
    "ssh": (N_("SSH"), lambda c: (c["endpoint"].get("address") or "", c["endpoint"].get("port") or 0)),
    "created": (N_("Created"), lambda c: c["created"] or datetime.min),
    "user": (N_("Username"), lambda c: (c.get("created_by") or "").lower()),
    "team": (N_("Team"), lambda c: (c.get("team") or "").lower()),
    "status": (N_("Status"), lambda c: (c["status_label"] or "").lower()),
}


def _prices(opts):
    """{container class: its sample monthly price} from the API's options."""
    return {c["container_class"]: c.get("monthly_price") for c in opts["classes"]}




# ---------------------------------------------------------------- list

@bp.get("/containers")
def index():
    return _list()


def _list(action_error=None, status=200):
    """The list; `action_error`: what the Actions menu couldn't do (shown above the table)."""
    rows, api_error = [], None
    try:
        rows = rds.list_containers(deleted=True) if auth.logged_in() else []    # logged out: the empty list
    except rds.APIError as e:
        api_error = str(e)
    shown = {k: v for k, v in SORT_COLUMNS.items() if k != "team" or auth.show_team()}   # Team: more than one in view
    sort = request.args.get("sort", "name")
    sort = sort if sort in shown else "name"
    desc = request.args.get("dir") == "desc"
    rows = sorted(rows, key=lambda c: (shown[sort][1](c), c["name"]), reverse=desc)
    poll = row_actions_.list_poll(rows)
    return render_template("containers/list.html", rows=rows, api_error=api_error, poll=poll, sort=sort, desc=desc,
                           columns=[(k, _(label)) for k, (label, _key) in shown.items()],
                           selected=request.values.get("selected"), action_error=action_error), status


@bp.post("/containers/actions")
def row_actions():
    """The list's Actions menu (app/row_actions.py)."""
    return row_actions_.handle("containers.index", rds.get_container, rds.container_action,
                               rds.delete_container,
                               lambda n, on: rds.modify_container(n, deletion_protection=on),
                               _list, _("Choose a machine first."),
                               snapshot=lambda n, sid: rds.create_container_snapshot(sid, n))


# ---------------------------------------------------------------- create

def _options(cat, location):
    loc = next((l for l in cat["locations"] if l["location"] == location), None) or (cat["locations"] or [None])[0]
    if loc is None:
        return None
    o = cat["options"][loc["location"]]
    storages = [g for g in STORAGE_CHOICES if o["min_storage"] <= g <= o["max_storage"]]
    if o["min_storage"] not in storages:
        storages.insert(0, o["min_storage"])
    return {"location": loc["location"], "locations": cat["locations"], "images": o["images"],
            "classes": o["container_classes"], "storages": storages,
            "storage_price": o.get("storage_price_gib_month") or 0.0}


def _keys():
    """Secrets -> SSH keys, for the key pickers; none when the API can't list them."""
    try:
        return rds.ssh_keys()
    except rds.APIError:
        return []


def _parse(form, opts):
    f = form or {}
    images = [i["image"] for i in opts["images"]]
    classes = [c["container_class"] for c in opts["classes"]]
    default_image = next((i["image"] for i in opts["images"] if i.get("default")), images[0] if images else "")
    keys = [k["name"] for k in _keys()]
    key = f.get("key") if form is not None else (keys[0] if len(keys) == 1 else "")
    return {
        "location": opts["location"],
        "image": f.get("image") if f.get("image") in images else default_image,
        "container_class": f.get("container_class") if f.get("container_class") in classes else
        ("sc.micro" if "sc.micro" in classes else (classes[0] if classes else "")),
        "storage": apiforms._int(f.get("storage"), opts["storages"][0]),
        "name": (f.get("name") or "").strip().lower(),
        "key": key if key in keys else "",
        "deletion_protection": bool(f.get("deletion_protection")),
    }


def _quote(cfg, opts):
    compute = _prices(opts).get(cfg["container_class"]) or 0.0
    storage = cfg["storage"] * opts["storage_price"]
    return {"lines": [{"label": _("Compute (%(cls)s)") % {"cls": cfg["container_class"]}, "value": money(compute)},
                      {"label": _("Storage (%(gib)s GiB)") % {"gib": cfg["storage"]}, "value": money(storage)}],
            "total": money(compute + storage), "hourly": money((compute + storage) / HOURS_PER_MONTH) + "/hr"}


def _form(form=None, errors=None, status=200):
    try:
        cat = rds.container_catalog()
    except rds.APIError as e:
        return render_template("containers/new.html", cat_error=str(e), opts=None, cfg=None, errors={}), 502
    opts = _options(cat, (form or {}).get("location"))
    if opts is None:
        return render_template("containers/new.html", cat_error=None, opts=None, cfg=None, errors={}), status
    cfg = _parse(form, opts)
    errors = errors or {}
    name_help = {"ok": "name" not in errors, "text": errors.get("name") or apiforms.ident_error(cfg["name"]) or _(apiforms.IDENT_HELP_OK)} \
        if cfg["name"] or errors.get("name") else {"ok": True, "text": _(apiforms.IDENT_HELP_OK)}
    image = next((i for i in opts["images"] if i["image"] == cfg["image"]), {})
    return render_template("containers/new.html", cat_error=None, opts=opts, cfg=cfg, errors=errors, name_help=name_help,
                           keys=_keys(), quote=_quote(cfg, opts), class_price=_prices(opts).get,
                           login_user=image.get("login_user", "")), status


@bp.get("/containers/new")
def new():
    return _form()


@bp.post("/containers/new/preview")
def preview():
    """The create form again, for htmx to pick the summary out of when a choice changes."""
    return _form(request.form)


@bp.post("/containers/new/validate-name")
def validate_name():
    name = request.form.get("name", "").strip().lower()
    err = apiforms.ident_error(name)
    if not err:
        try:
            if rds.get_container(name):
                err = _("A machine named “%(name)s” already exists.") % {"name": name}
        except rds.APIError:
            pass   # can't tell now; the API checks again on create
    return render_template("partials/name_help.html", name_help={"ok": err is None, "text": err or _(apiforms.IDENT_HELP_OK)},
                           name=name)


@bp.post("/containers")
def create():
    f = request.form
    try:
        cat = rds.container_catalog()
    except rds.APIError as e:
        return _form(f, {"launch": str(e)}, 502)
    opts = _options(cat, f.get("location"))
    if opts is None:
        return _form(f, {"launch": _("openrds-api has no location that offers machines.")}, 409)
    cfg = _parse(f, opts)
    err = apiforms.ident_error(cfg["name"])
    if err:
        return _form(f, {"name": err}, 422)
    body = {"system_container_identifier": cfg["name"], "location": cfg["location"], "image": cfg["image"],
            "container_class": cfg["container_class"], "allocated_storage": cfg["storage"],
            "deletion_protection": cfg["deletion_protection"]}
    if cfg["key"]:
        body["ssh_key_name"] = cfg["key"]          # the API looks up the stored key
    try:
        c = rds.create_container(**body)
    except rds.APIError as e:
        errors = {FIELD_MAP.get(k, "launch"): v for k, v in e.fields.items()} or {"launch": str(e)}
        return _form(f, errors, 422 if e.fields else 409)
    return redirect(url_for("containers.detail", name=c["name"]), code=303)


# ---------------------------------------------------------------- a container

def _container(name, confirm=None, error=None):
    try:
        c = rds.get_container(name)
        if c is None:
            abort(404)
        events = rds.container_events(name)
        snaps = rds.container_snapshots(name)[:10]
        cat = rds.container_catalog()
    except rds.APIError as e:
        return None, (render_template("instance_error.html", name=name, error=str(e), back="containers"), 502)
    loc = next((l for l in cat["locations"] if l["location"] == c["location"]), {})
    opts = cat["options"].get(c["location"]) or {}
    settled = not c["transitional"]
    caps = loc.get("capabilities") or []
    can = {"stop": settled and c["status"] == "available", "start": settled and c["status"] == "stopped",
           "reboot": settled and c["status"] == "available",
           "modify": settled and c["status"] in ("available", "stopped"),
           "delete": settled and not c["deletion_protection"],
           "snapshot": settled and c["status"] in ("available", "stopped") and "snapshots" in caps}
    confirm = confirm if confirm in ("stop", "delete") and can.get(confirm) else None
    return {"c": c, "events": events, "snapshots": snaps, "can": can, "confirm": confirm, "error": error,
            "poll": None if settled else rds.POLL_SECONDS, "classes": opts.get("container_classes") or [],
            "max_storage": opts.get("max_storage", 65536),
            "snapshot_default": f"{name[:45]}-{clock.now():%Y%m%d-%H%M%S}"}, None


@bp.get("/containers/<name>")
def detail(name):
    ctx, err = _container(name, confirm=request.args.get("confirm"))
    return err or render_template("containers/detail.html", **ctx)


@bp.get("/containers/<name>/live")
def live(name):
    ctx, err = _container(name)
    return err or render_template("containers/live.html", **ctx)


def _after(name, fn):
    """Run an API change and go back to the machine's page; or show the page with the API's message."""
    try:
        fn()
    except rds.APIError as e:
        ctx, err = _container(name, error=str(e))
        return err or (render_template("containers/detail.html", **ctx), 409)
    return redirect(url_for("containers.detail", name=name), code=303)


@bp.post("/containers/<name>/power")
def power(name):
    act = request.form.get("action")
    if act not in ("stop", "start", "reboot"):
        abort(400)
    return _after(name, lambda: rds.container_action(name, act))


@bp.post("/containers/<name>/modify")
def modify(name):
    f = request.form
    if "container_class" in f:
        cls = f["container_class"]
        return _after(name, lambda: rds.modify_container(name, container_class=cls))
    if "storage" in f:
        gib = apiforms._int(f["storage"], 0)
        return _after(name, lambda: rds.modify_container(name, allocated_storage=gib))
    if "deletion_protection" in f:
        on = f["deletion_protection"] == "1"
        return _after(name, lambda: rds.modify_container(name, deletion_protection=on))
    abort(400)


@bp.post("/containers/<name>/delete")
def delete(name):
    snap = None
    if request.form.get("final_snapshot") == "1":   # ticked by default; as for a database
        stamp = request.form.get("final_stamp", "")      # the browser's local time; UTC if it didn't send one
        if not re.fullmatch(r"\d{14}", stamp):
            stamp = f"{clock.now():%Y%m%d%H%M%S}"
        snap = f"{name[:44]}-final-{stamp}"
    resp = _after(name, lambda: rds.delete_container(name, snap))
    if getattr(resp, "status_code", None) == 303:
        return redirect(url_for("containers.index"), code=303)
    return resp


@bp.post("/containers/<name>/snapshots")
def take_snapshot(name):
    sid = request.form.get("snapshot_id", "").strip().lower()
    try:
        rds.create_container_snapshot(sid, name)
    except rds.APIError as e:
        ctx, err = _container(name, error=str(e))
        return err or (render_template("containers/detail.html", **ctx), 409)
    return redirect(url_for("containers.detail", name=name), code=303)


@bp.get("/containers/<name>/metrics")
def metrics(name):
    period = request.args.get("period", "15m")
    period = period if period in rds.METRIC_PERIODS else "15m"
    try:
        m, error = rds.container_metrics(name, period), None
    except rds.APIError as e:
        m, error = {}, str(e)
    return render_template("partials/metrics.html", name=name, period=period, periods=rds.METRIC_PERIODS,
                           refresh=METRICS_REFRESH, tiles=charts.tiles(m, time.time()) if m else [], error=error,
                           step=m.get("step_seconds") if m else None, metrics_endpoint="containers.metrics")


# ---------------------------------------------------------------- snapshots

@bp.get("/container-snapshots")
def snapshots():
    try:
        snaps, error = rds.container_snapshots(), None
    except rds.APIError as e:
        snaps, error = [], str(e)
    poll = rds.POLL_SECONDS if any(s["transitional"] for s in snaps) else None
    return render_template("containers/snapshots.html", snaps=snaps, error=error, poll=poll)


def _snapshot_page(sid, error=None, status=200, form=None):
    try:
        s = rds.get_container_snapshot(sid)
        if s is None:
            abort(404)
        cat = rds.container_catalog()
    except rds.APIError as e:
        return render_template("instance_error.html", name=sid, error=str(e), back="containers"), 502
    opts = cat["options"].get(s["location"]) or {}
    confirm = request.args.get("confirm") == "delete" and s["status"] not in ("creating", "deleting", "failed")
    return render_template("containers/snapshot.html", s=s, error=error, confirm=confirm, form=form or {},
                           classes=opts.get("container_classes") or [], keys=_keys(),
                           restore_default=f"{s['source'][:50]}-restored"), status


@bp.get("/container-snapshots/<sid>")
def snapshot_detail(sid):
    return _snapshot_page(sid)


@bp.post("/container-snapshots/<sid>/restore")
def snapshot_restore(sid):
    f = request.form
    new_name = f.get("name", "").strip().lower()
    err = apiforms.ident_error(new_name)
    if err:
        return _snapshot_page(sid, err, 422, f)
    overrides = {}
    if f.get("container_class"):
        overrides["container_class"] = f["container_class"]
    if f.get("key") in [k["name"] for k in _keys()]:
        overrides["ssh_key_name"] = f["key"]
    try:
        c = rds.restore_container_snapshot(sid, new_name, **overrides)
    except rds.APIError as e:
        return _snapshot_page(sid, str(e), 409, f)
    return redirect(url_for("containers.detail", name=c["name"]), code=303)


@bp.post("/container-snapshots/<sid>/delete")
def snapshot_delete(sid):
    try:
        rds.delete_container_snapshot(sid)
    except rds.APIError as e:
        return _snapshot_page(sid, str(e), 409)
    return redirect(url_for("containers.snapshots"), code=303)


# ---------------------------------------------------------------- browser console (phase 5d)

@bp.get("/containers/<name>/console")
def console_page(name):
    try:
        c = rds.get_container(name)
    except rds.APIError as e:
        return render_template("instance_error.html", name=name, error=str(e), back="containers"), 502
    if c is None:
        abort(404)
    who = Markup(_('Logged in as <span class="mono">%(user)s</span>, with sudo. <span class="mono">exit</span> ends the '
                   'session.')) % {"user": c["login_user"]}
    return consoles.page(
        title=_("Console"), name=name, who=who, back_href=url_for("containers.detail", name=name),
        crumbs=[(_("Compute"), url_for("containers.index")), (name, url_for("containers.detail", name=name)),
                (_("Console"), None)],
        unavailable=None if c["status"] == "available" else
        _("%(name)s is %(status)s: the console needs it available.") % {"name": name, "status": c["status_label"].lower()},
        ws_path=consoles.ws_path("containers.console_ws", name=name))


def console_ws(name):
    return consoles.relay(lambda cols, rows: rds.open_container_console(name, cols, rows))


bp.add_url_rule("/containers/<name>/console/ws", "console_ws", console_ws, websocket=True)
