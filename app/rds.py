"""The console's link to the openrds-api REST API (console-on-API plan, phase 0).

The console's only path to a database. It talks to openrds-api at ``OPENRDS_ENDPOINT`` (default
http://127.0.0.1:8080, where ``openrds-api server`` runs in the macOS dev setup) through the API's Python client
(``openrds_cli.client.OpenRDSClient``, from openrds-cli), server side only, so no token ever reaches the browser.
"""
import re
from datetime import datetime, timedelta

from flask import current_app, g, request, session

from . import clock
from .i18n import N_, _

HEALTH_TTL = timedelta(seconds=10)   # a burst of page loads shares one probe
_health_cache = {}                     # endpoint -> (expires_at, result)

try:
    from openrds_cli.client import OpenRDSClient, OpenRDSClientError
    from openrds.messages import MESSAGES   # openrds-api's messages by code: the English the console translates
except ImportError:   # openrds-api isn't installed in this environment
    OpenRDSClient = OpenRDSClientError = None
    MESSAGES = {}


class APIError(Exception):
    """The API couldn't do what was asked; the message is for the user.

    ``fields`` maps API field names (db_instance_identifier, allocated_storage, ...) to their problem, when the API
    said which field was wrong; ``code`` is the API's kind of error (InvalidParameterValue, UnsupportedOperation, ...)
    and ``message_code`` its message's code (RDS-2002, ...)."""

    def __init__(self, message, fields=None, code="", status=None, message_code=""):
        super().__init__(message)
        self.fields, self.code, self.status, self.message_code = fields or {}, code, status, message_code

    @property
    def not_found(self):
        """The API said the thing doesn't exist (404)."""
        return self.status == 404

    def field_message(self):
        """The API's message about the first field it named, or the whole message."""
        return next(iter(self.fields.values()), None) or str(self)

    def mentions(self, fields=(), codes=()):
        """Whether the error is about one of `fields`, or has one of `codes` (a kind of error, or a message's code):
        how a form decides which of its fields to show an API error on."""
        return any(f in self.fields for f in fields) or self.code in codes or self.message_code in codes


DEFAULT_ENDPOINT = "http://127.0.0.1:8080"


def endpoint():
    return current_app.config.get("OPENRDS_ENDPOINT") or DEFAULT_ENDPOINT


def client():
    """An OpenRDSClient for the configured endpoint. Tests swap it with ``OPENRDS_CLIENT_FACTORY``."""
    factory = current_app.config.get("OPENRDS_CLIENT_FACTORY")
    if factory:
        c = factory()
    elif OpenRDSClient is None:
        raise APIError(_("The openrds-api client isn't installed. Run: pip install -e ../api"))
    else:
        c = OpenRDSClient(endpoint(), token=current_app.config.get("OPENRDS_TOKEN") or None,
                          timeout=current_app.config["OPENRDS_TIMEOUT"])
    user = g.get("user")
    if user:   # openrds-api records changes under the logged-in user (it trusts the console's token for this)
        c.s.headers["X-OpenRDS-Actor"] = user
        if request.remote_addr:   # and with the browser's address, as sign-ins are (the action log's IP and place)
            c.s.headers["X-OpenRDS-Client-IP"] = request.remote_addr
        # The team chosen in the header: creates go in it and lists show only its (the client leaves it off fetches
        # by name and lists about one resource). None: the user's own team for a create, all their teams for a list.
        c.team = session.get("team") if session.get("team") in (session.get("teams") or ()) else None
        posted = request.form.get("team") if request.method == "POST" else None
        if posted:   # a create form's Team field (all teams in view): openrds-api checks it is one of theirs
            c.team = posted
    return c


def my_teams():
    """The signed-in user's teams (sorted) and their own team, from openrds-api."""
    me = _call(lambda c: c.whoami())
    return {"teams": sorted(me.get("teams") or []), "default_team": me.get("default_team")}


def message(e):
    """A short, readable message for an API error."""
    if e.status == 0:
        return _("Can't reach the openrds-api API at %(url)s. Is openrds server running?") % {"url": endpoint()}
    if e.status == 401 or (e.status == 403 and not e.message_code):   # the token itself; a 403 with a code is
        return _("The openrds-api API refused the console's token. Check OPENRDS_TOKEN.")   # about the user: say it
    code = e.message_code
    if code == "RDS-1000":   # a request with problems: each one, translated
        text = "; ".join(f"{p['field']}: {problem(p)}" if p.get("field") else problem(p) for p in _problems(e))
    else:
        text = api_text(code, e.values, None)
    return f"{code}: {text}" if text else e.message or e.code


def api_text(code, args, english):
    """openrds-api's message `code` in the console's language, with its values. `english` (what the API sent) when
    the console doesn't know the code (an older entry, or a newer openrds-api) or its translation doesn't fit."""
    template = MESSAGES.get(code or "")
    if template is None:
        return english
    try:
        return _(template).format(**(args or {}))
    except (KeyError, IndexError, ValueError):
        return english


def coded(code, args, english):
    """An error-like message (a status reason, why something was refused) translated, with its code in front."""
    if not code:
        return english
    return f"{code}: {api_text(code, args, (english or '').partition(': ')[2])}"


def problem(p):
    """One of a request's problems (details.problems), translated."""
    return api_text(p.get("message_code"), p.get("args"), p.get("message"))


def _problems(e):
    return (e.details or {}).get("problems") or []


def _call(fn):
    try:
        return fn(client())
    except APIError:
        raise
    except Exception as e:
        if OpenRDSClientError is not None and isinstance(e, OpenRDSClientError):
            fields = {p["field"]: problem(p) for p in _problems(e) if p.get("field")}
            raise APIError(message(e), fields, e.code, e.status, e.message_code or "") from e
        raise APIError(_("The openrds-api API call failed: %(error)s") % {"error": e}) from e


def worker():
    """openrds-api's job worker, one per server, and what it's doing: name, host, started, threads, running (the jobs
    it runs now), loops (the scheduled work: interval, last and next run, ok) and daily_backups (each database's next
    daily backup). An API that runs no worker raises a 404 APIError."""
    w = _call(lambda c: c.describe_worker())
    loops = {k: dict(v, last=_ts(v.get("last_started")), next=_ts(v.get("next_run")),
                     error=coded(v.get("error_code"), v.get("error_args"), None))
             for k, v in (w.get("loops") or {}).items()}
    daily = [dict(d, next=_ts(d["next_at"])) for d in w.get("daily_backups") or []]
    return dict(w, started=_ts(w.get("started_at")), loops=loops, daily_backups=daily,
                running=[_operation(j) for j in w.get("running") or []])


def queued_operations():
    """The jobs waiting for the worker or running, in the order it takes them."""
    return [_operation(j) for j in _call(lambda c: c.list_operations(state=["pending", "running"], max_records=500))]


def _operation(j):
    return dict(j, created=_ts(j.get("created_at")), updated=_ts(j.get("updated_at")), runs=_ts(j.get("run_after")))


def health():
    """Where the API and its locations stand, for the banner.

    Returns {"state": "ok" | "degraded" | "down", "locations": [{name, provider, ok, detail}], "error": str}.
    "degraded" means the API answered but at least one location is unhealthy; "down" means the API didn't answer.
    """
    now = clock.now()
    cached = _health_cache.get(endpoint())
    if cached and now < cached[0]:
        return cached[1]
    try:
        locs = _call(lambda c: c.describe_locations(health=True))
        rows = []
        for loc in locs:
            h = loc.get("health") or {}
            ok = bool(h.get("ok")) and not loc.get("error")
            detail = loc.get("error") or h.get("error") or (f"server {h['server_version']}" if h.get("server_version") else "")
            rows.append({"name": loc["location"], "provider": loc.get("provider", ""), "ok": ok, "detail": detail})
        if not rows:
            result = {"state": "degraded", "locations": [], "error": _("The API has no locations configured.")}
        else:
            result = {"state": "ok" if all(r["ok"] for r in rows) else "degraded", "locations": rows, "error": ""}
        result["url"] = _public_url()
    except APIError as e:
        result = {"state": "down", "locations": [], "error": str(e)}
    _health_cache[endpoint()] = (now + HEALTH_TTL, result)
    return result


def _public_url():
    """Where users reach the API: the install's own address (its console_url, where nginx passes /v1/ on to the API),
    not the 127.0.0.1 hop the console takes. The console's endpoint when the API names none (a dev setup)."""
    try:
        url = _call(lambda c: c.describe_server()).get("console_url")
    except APIError:
        url = None
    return f"{url}/v1/" if url else endpoint()


def clear_cache():
    _health_cache.clear()


# ---------------------------------------------------------------- instances (phase 1: read only)

# openrds-api instance status -> (label, badge class, dot colour). Anything not listed shows as-is, amber.
STATUS = {
    "available": (N_("Available"), "ok", "var(--ok)"),
    "stopped": (N_("Stopped"), "off", "#9CA3AF"),
    "deleted": (N_("Deleted"), "off", "#9CA3AF"),   # just deleted: the lists show it a few minutes (openrds-api)
    "failed": (N_("Failed"), "bad", "#B91C1C"),
    "inaccessible": (N_("Inaccessible"), "bad", "#B91C1C"),
    "incompatible-parameters": (N_("Incompatible parameters"), "bad", "#B91C1C"),
    # The changing ones show as amber "Creating", "Backing up", ...
    **{k: (v, "busy", "var(--warn)") for k, v in {
        "creating": N_("Creating"), "backing-up": N_("Backing up"), "modifying": N_("Modifying"),
        "rebooting": N_("Rebooting"), "starting": N_("Starting"), "stopping": N_("Stopping"),
        "deleting": N_("Deleting")}.items()},
}
TRANSITIONAL = {"creating", "backing-up", "modifying", "rebooting", "starting", "stopping", "deleting"}
POLL_SECONDS = 5
DELETED_POLL_SECONDS = 30   # a list showing a just-deleted one refreshes this often, so it goes by itself


def _ts(value):
    """openrds-api timestamps (2026-11-18T12:32:04Z) as naive UTC datetimes, like the rest of the console."""
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00")).replace(tzinfo=None)


CREATING_OR_DELETING = ("creating", "deleting")


def shaped(doc, statuses=STATUS, transitional=TRANSITIONAL, created_from=("created_at",)):
    """What every resource's page shows the same way: its status (label, badge class, dot colour) and why it failed,
    whether it's changing (pages poll while it is), and when it was created (the first of `created_from` that's
    set)."""
    status = doc.get("status") or "unknown"
    label, badge, dot = statuses.get(status, (status.replace("-", " ").capitalize(), "busy", "var(--warn)"))
    created = next((_ts(doc[k]) for k in created_from if doc.get(k)), None)
    return {"status": status, "status_label": _(label), "badge": badge, "dot": dot,
            "transitional": status in transitional, "created": created,
            "status_reason": coded(doc.get("status_reason_code"), doc.get("status_reason_args"),
                                   doc.get("status_reason"))}


# What each engine supports, by feature, as the API's /v1/engines says. Pages show or hide
# a feature by these flags, never by the engine's name.
FEATURES = ("parameter_groups", "read_replicas", "pitr", "logical_backups", "logical_replication", "auto_reboot",
            "logs")


def engine_facts():
    """The API's engine facts, by engine: fetched once per request (they only change with the API's release)."""
    if "engine_facts" not in g:
        g.engine_facts = {e["engine"]: e for e in _call(lambda c: c.describe_engines())}
    return g.engine_facts


def supports(engine):
    """{feature: bool} for `engine`. Where the API can't say (an older API, or it can't be asked), PostgreSQL has
    every feature and the other engines none, as before the flags."""
    engine = engine or "postgres"
    try:
        flags = (engine_facts().get(engine) or {}).get("supports")
    except APIError:
        flags = None
    if flags is None:
        return {f: engine == "postgres" for f in FEATURES}
    return {f: bool(flags.get(f)) for f in FEATURES}


def engine_label(engine, version):
    if engine == "oracle":
        return f"Oracle {version or '26ai'} Free"                          # "Oracle 26ai Free"
    if engine == "mariadb":
        return f"MariaDB {version or '11.8'}"                            # "MariaDB 11.8"
    if engine == "sqlserver":
        return f"SQL Server {version or '2025'} Express"                 # "SQL Server 2025 Express"
    return f"PostgreSQL {version or ''}".strip()


def view(inst):
    """One API instance, shaped for the console's pages."""
    ep = inst.get("endpoint") or {}
    oracle, mariadb = inst.get("engine") == "oracle", inst.get("engine") == "mariadb"
    sqlserver = inst.get("engine") == "sqlserver"
    user = inst.get("master_username", "")
    dbname = inst.get("db_name") or ("FREEPDB1" if oracle else "" if mariadb else "master" if sqlserver else "postgres")
    uri = ezconnect = jdbc = sqlplus = mariadb_cmd = sqlcmd_cmd = adonet = ""
    if ep.get("address") and oracle:
        ezconnect = f"{ep['address']}:{ep['port']}/{dbname}"
        jdbc, sqlplus = f"jdbc:oracle:thin:@//{ezconnect}", f"sqlplus {user}@//{ezconnect}"
        uri = ezconnect
    elif ep.get("address") and mariadb:
        hostport = f"{ep['address']}:{ep['port']}"
        uri = f"mariadb://{user}@{hostport}/{dbname}"
        jdbc = f"jdbc:mariadb://{hostport}/{dbname}"
        mariadb_cmd = f"mariadb -h {ep['address']} -P {ep['port']} -u {user} -p" + (f" {dbname}" if dbname else "")
    elif ep.get("address") and sqlserver:
        uri = f"{ep['address']},{ep['port']}"
        # the server's certificate is its own (self-signed): trust it, or current clients refuse the connection
        sqlcmd_cmd = f"sqlcmd -S {ep['address']},{ep['port']} -U {user} -C" + (f" -d {dbname}" if inst.get("db_name") else "")
        jdbc = f"jdbc:sqlserver://{ep['address']}:{ep['port']};databaseName={dbname};encrypt=true;trustServerCertificate=true"
        adonet = (f"Server={ep['address']},{ep['port']};Database={dbname};User Id={user};"
                  "Encrypt=True;TrustServerCertificate=True;")
    elif ep.get("address"):
        uri = f"postgresql://{user}@{ep['address']}:{ep['port']}/{dbname}?sslmode=require"
    return dict(inst, name=inst["db_instance_identifier"], **shaped(inst),
                topology=_("Multi-AZ") if inst.get("multi_az") else _("Single-AZ"),
                engine_label=engine_label(inst.get("engine"), inst.get("engine_version")), oracle=oracle, mariadb=mariadb,
                sqlserver=sqlserver, sqlcmd_cmd=sqlcmd_cmd, adonet=adonet,
                engine_name="Oracle 26ai Free" if oracle else "MariaDB" if mariadb
                else "SQL Server 2025 Express" if sqlserver else "PostgreSQL", mariadb_cmd=mariadb_cmd,
                supports=supports(inst.get("engine")),
                ezconnect=ezconnect, jdbc=jdbc, sqlplus=sqlplus, endpoint=ep, uri=uri,
                user=user, dbname=dbname, restorable=_ts(inst.get("latest_restorable_time")),
                replica_of=inst.get("read_replica_source_db_instance_identifier") or "",
                replica_names=inst.get("read_replica_db_instance_identifiers") or [])


def list_instances(deleted=False):
    """Every instance the API knows, newest first; with `deleted`, also those deleted in the last few minutes (status
    deleted: only the Databases list shows them). Raises APIError."""
    rows = [view(i) for i in _call(lambda c: c.describe_db_instances()) if deleted or i.get("status") != "deleted"]
    return sorted(rows, key=lambda v: v["created"] or datetime.min, reverse=True)


def get_instance(ident):
    """One instance, or None if the API has no such instance. Raises APIError for anything else."""
    try:
        return view(_call(lambda c: c.describe_db_instances(ident))[0])
    except APIError as e:
        if e.not_found:
            return None
        raise


def events(ident, limit=25):
    """The instance's events, newest first, as {at, text, who}: what openrds did to it (who: "openrds"), with what
    people asked of it (its action log entries, who: the user, and how when not in the console: "denis (cli)")."""
    done = [dict(event(e), who="openrds") for e in _call(lambda c: c.describe_events("db-instance", ident, limit))]
    try:
        asked, _total = activity(["cluster"], None, ident, limit, 0)
    except APIError:   # an older openrds-api, or none allowed: openrds's own events alone
        asked = []
    for a in asked:
        via = a.get("via")
        who = a.get("actor") or ""
        done.append({"at": a["at"], "text": a["text"] + (f" ({a['detail']})" if not a["ok"] and a.get("detail") else ""),
                     "who": f"{who} ({via})" if via and via not in ("console", who) else who, "failed": not a["ok"]})
    epoch = datetime.min.replace(tzinfo=None)
    return sorted(done, key=lambda e: e["at"] or epoch, reverse=True)[:limit]


def event(e):
    """One event, {at, text}, translated; a failure's reason (an error) keeps its code."""
    args = dict(e.get("args") or {})
    if args.get("reason_code"):
        args["reason"] = coded(args["reason_code"], args.get("reason_args"), args.get("reason"))
    return {"at": _ts(e.get("date")), "text": api_text(e.get("message_code"), args, e.get("message", ""))}


# ---------------------------------------------------------------- catalog and changes (phase 2: lifecycle)

def catalog():
    """What the create form can offer: locations (with capabilities), engine versions and, per location, the orderable
    instance classes with their storage limits."""
    def fetch(c):
        locs = c.describe_locations()
        versions = c.describe_db_engine_versions()
        ok = [l for l in locs if not l.get("error")]
        classes = {l["location"]: c.describe_orderable_db_instance_options(l["location"]) for l in ok}
        engines = c.describe_engines()
        # An engine that needs a location capability (Oracle) has its own orderable options where it's offered.
        own = {e["engine"]: {l["location"]: c.describe_orderable_db_instance_options(l["location"], e["engine"])
                             for l in ok if e["capability"] in (l.get("capabilities") or [])}
               for e in engines if e.get("capability")}
        return ok, versions, classes, own, engines
    locs, versions, classes, own, engines = _call(fetch)
    # Each engine's label, fixed facts (Oracle's port, admin user, limits) and what it supports, keyed by engine, as
    # the form uses them.
    engines = {e["engine"]: {**e, "pdb": e.get("db_name"), "preview": False} for e in engines}
    return {"locations": locs, "versions": versions, "classes": classes, "engine_classes": own, "engines": engines}


def create(**body):
    return view(_call(lambda c: c.create_db_instance(**body)))


def action(ident, name):
    """start | stop | reboot"""
    return view(_call(lambda c: c.instance_action(ident, name)))


def modify(ident, **changes):
    return view(_call(lambda c: c.modify_db_instance(ident, apply_immediately=True, **changes)))


def delete(ident, final_snapshot_id=None):
    """Delete, taking a final snapshot named `final_snapshot_id` unless it is None."""
    return view(_call(lambda c: c.delete_db_instance(ident, skip_final_snapshot=final_snapshot_id is None,
                                                     final_db_snapshot_identifier=final_snapshot_id)))



def location_info(location):
    """The instance classes and capabilities of one location, for an instance's change forms."""
    def fetch(c):
        loc = next((l for l in c.describe_locations() if l["location"] == location), {})
        return loc, c.describe_orderable_db_instance_options(location) if loc and not loc.get("error") else []
    loc, classes = _call(fetch)
    return {"classes": [o["instance_class"] for o in classes], "capabilities": loc.get("capabilities") or [],
            "max_storage": min([o.get("max_storage", 65536) for o in classes] or [65536])}


# ---------------------------------------------------------------- snapshots (phase 3)

SNAPSHOT_STATUS = {"available": (N_("Available"), "ok", "var(--ok)"), "failed": (N_("Failed"), "bad", "#B91C1C"),
                   "creating": STATUS["creating"], "deleting": STATUS["deleting"]}


def snapshot_view(s):
    return dict(s, id=s["db_snapshot_identifier"],
                **shaped(s, SNAPSHOT_STATUS, CREATING_OR_DELETING, ("created_at", "snapshot_create_time")),
                engine_label=engine_label(s.get("engine"), s.get("engine_version")),
                automated=s.get("snapshot_type") == "automated", source=s.get("db_instance_identifier", ""))


def snapshots(instance=None):
    """Snapshots, newest first; only `instance`'s when given."""
    rows = [snapshot_view(s) for s in _call(lambda c: c.describe_db_snapshots(instance=instance))]
    return sorted(rows, key=lambda v: v["created"] or datetime.min, reverse=True)


def get_snapshot(sid):
    try:
        return snapshot_view(_call(lambda c: c.describe_db_snapshots(sid))[0])
    except APIError as e:
        if e.not_found:
            return None
        raise


def create_snapshot(sid, instance):
    return snapshot_view(_call(lambda c: c.create_db_snapshot(db_snapshot_identifier=sid, db_instance_identifier=instance)))


def delete_snapshot(sid):
    return _call(lambda c: c.delete_db_snapshot(sid))


def restore_snapshot(sid, new_ident, **overrides):
    return view(_call(lambda c: c.restore_db_instance_from_db_snapshot(sid, db_instance_identifier=new_ident, **overrides)))


# ---------------------------------------------------------------- read replicas (phase 3)

def create_replica(source, ident, instance_class=None, public=None):
    """A read replica of `source` called `ident`; class and public access default to the source's."""
    kw = {"db_instance_identifier": ident}
    if instance_class:
        kw["db_instance_class"] = instance_class
    if public is not None:
        kw["publicly_accessible"] = public
    return view(_call(lambda c: c.instance_action(source, "create-read-replica", **kw)))


def promote(ident):
    """Turn a read replica into a standalone instance."""
    return action(ident, "promote")



# ---------------------------------------------------------------- parameter groups (phase 3)

def parameter_groups():
    """All groups, defaults first, then by name."""
    groups = _call(lambda c: c.describe_db_parameter_groups())
    return sorted(groups, key=lambda g: (not g.get("is_default"), g["db_parameter_group_name"]))


def get_parameter_group(name):
    try:
        return _call(lambda c: c.describe_db_parameter_groups(name))[0]
    except APIError as e:
        if e.not_found:
            return None
        raise


def parameters(name):
    return _call(lambda c: c.describe_db_parameters(name))


def create_parameter_group(name, family, description=""):
    return _call(lambda c: c.create_db_parameter_group(db_parameter_group_name=name, db_parameter_group_family=family,
                                                       description=description))


def set_parameters(name, changes):
    """changes: [{parameter_name, parameter_value, apply_method}]; sent 20 at a time (the API's limit)."""
    for i in range(0, len(changes), 20):
        _call(lambda c, part=changes[i:i + 20]: c.modify_db_parameter_group(name, part))


def reset_parameters(name, names=None):
    """Reset `names`, or every parameter when None."""
    return _call(lambda c: c.reset_db_parameter_group(name, reset_all=names is None, names=names))


def delete_parameter_group(name):
    return _call(lambda c: c.delete_db_parameter_group(name))


def engine_families():
    """Parameter group families (PostgreSQL's; Oracle databases have no parameter groups)."""
    return sorted({v["db_parameter_group_family"] for v in _call(lambda c: c.describe_db_engine_versions())
                   if v.get("db_parameter_group_family")})


# ---------------------------------------------------------------- metrics (phase 3)

METRIC_PERIODS = ("15m", "1h", "3h")


def metrics(ident, period="15m"):
    return _call(lambda c: c.describe_db_instance_metrics(ident, period))


# ---------------------------------------------------------------- system containers

def container_view(c):
    """One API system container, shaped for the console's pages."""
    ep = c.get("endpoint") or {}
    user = c.get("login_user") or ""
    ssh = ""
    if ep.get("address"):
        ssh = f"ssh {user}@{ep['address']}" if ep.get("port") in (22, None) else f"ssh -p {ep['port']} {user}@{ep['address']}"
    known_host = (f"[{ep['address']}]:{ep['port']}" if ep.get("port") not in (22, None) else ep.get("address", "")) if ep else ""
    return dict(c, name=c["system_container_identifier"], **shaped(c), endpoint=ep, ssh=ssh, known_host=known_host,
                user=user, restored_from=(c.get("restored_from") or {}).get("system_container_snapshot_identifier", ""))


def _or_none(fn):
    """fn()'s result, or None when the API says the resource doesn't exist."""
    try:
        return fn()
    except APIError as e:
        if e.not_found:
            return None
        raise


def list_containers(deleted=False):
    """Every machine, newest first; with `deleted`, also those just deleted (only the Machines list shows them)."""
    rows = [container_view(c) for c in _call(lambda c: c.describe_system_containers())
            if deleted or c.get("status") != "deleted"]
    return sorted(rows, key=lambda v: v["created"] or datetime.min, reverse=True)


def get_container(ident):
    return _or_none(lambda: container_view(_call(lambda c: c.describe_system_containers(ident))[0]))


def container_events(ident, limit=25):
    return [event(e) for e in _call(lambda c: c.describe_events("system-container", ident, limit))]


def container_catalog():
    """Locations that offer system containers, each with its images, classes and storage limits."""
    def fetch(c):
        locs = [l for l in c.describe_locations()
                if not l.get("error") and "system-containers" in (l.get("capabilities") or [])]
        return locs, {l["location"]: c.describe_orderable_container_options(l["location"]) for l in locs}
    locs, options = _call(fetch)
    return {"locations": locs, "options": options}


def create_container(**body):
    return container_view(_call(lambda c: c.create_system_container(**body)))


def container_action(ident, name):
    """start | stop | reboot"""
    return container_view(_call(lambda c: c.system_container_action(ident, name)))


def modify_container(ident, **changes):
    return container_view(_call(lambda c: c.modify_system_container(ident, **changes)))


def delete_container(ident, final_snapshot_id=None):
    """Delete a machine, taking a final snapshot named `final_snapshot_id` first unless it is None."""
    return container_view(_call(lambda c: c.delete_system_container(ident, final_snapshot_id)))


def container_metrics(ident, period="15m"):
    return _call(lambda c: c.describe_system_container_metrics(ident, period))


def container_snapshot_view(s):
    return dict(s, id=s["system_container_snapshot_identifier"],
                **shaped(s, SNAPSHOT_STATUS, CREATING_OR_DELETING, ("snapshot_create_time", "created_at")),
                source=s.get("system_container_identifier", ""))


def container_snapshots(container=None):
    rows = [container_snapshot_view(s) for s in _call(lambda c: c.describe_system_container_snapshots(container=container))]
    return sorted(rows, key=lambda v: v["created"] or datetime.min, reverse=True)


def get_container_snapshot(sid):
    return _or_none(lambda: container_snapshot_view(_call(lambda c: c.describe_system_container_snapshots(sid))[0]))


def create_container_snapshot(sid, container):
    return container_snapshot_view(_call(lambda c: c.create_system_container_snapshot(
        system_container_snapshot_identifier=sid, system_container_identifier=container)))


def delete_container_snapshot(sid):
    return _call(lambda c: c.delete_system_container_snapshot(sid))


def restore_container_snapshot(sid, new_ident, **overrides):
    return container_view(_call(lambda c: c.restore_system_container_from_snapshot(
        sid, system_container_identifier=new_ident, **overrides)))


def open_container_console(ident, cols=80, rows=24):
    """A websocket-client connection to openrds-api's console for `ident`. Raises APIError."""
    return _call(lambda c: c.open_system_container_console(ident, cols, rows))


# ---------------------------------------------------------------- PostgreSQL logs

def log_files(ident):
    """A PostgreSQL database's log files, the one being written first: name, size, current, compressed and
    last_written (a datetime). Raises APIError: 409 while it can't be read (stopped, creating)."""
    return [dict(f, last_written=_ts(f.get("last_written"))) for f in _call(lambda c: c.describe_db_log_files(ident))]


def log_portion(ident, name, before=None, max_bytes=None):
    """The end of a log file, or the portion that ends at byte `before`: name, size, start, end, at_start, text
    (whole lines, passwords masked by openrds-api). Raises APIError: 404 for a file that isn't there."""
    return _call(lambda c: c.download_db_log_file_portion(ident, name, before, max_bytes))


def open_log_tail(ident, lines=0):
    """A websocket-client connection that follows the database's current log: `lines` of its last lines, then each
    new one, as binary frames (masked by openrds-api); {"t": "x"} if it ends. Raises APIError."""
    return _call(lambda c: c.tail_db_log_file(ident, lines))


def open_db_console(ident, cols=80, rows=24):
    """A websocket-client connection to openrds-api's SQL console for `ident`. Raises APIError."""
    return _call(lambda c: c.open_db_instance_console(ident, cols, rows))



# ---------------------------------------------------------------- secrets: ssh keys

def ssh_key_view(k):
    return dict(name=k["ssh_key_name"], team=k.get("team"), description=k.get("description") or "",
                algorithm_label=k.get("key_type_label", ""),
                public_key=k["public_key"], fingerprint=k["fingerprint"],
                created_at=_ts(k.get("created_at")), updated_at=_ts(k.get("updated_at") or k.get("created_at")))


def ssh_keys():
    return [ssh_key_view(k) for k in _call(lambda c: c.describe_ssh_keys())]


def get_ssh_key(name):
    k = _or_none(lambda: _call(lambda c: c.describe_ssh_keys(name))[0])
    return ssh_key_view(k) if k else None


def import_ssh_key(name, public_key, description=""):
    return ssh_key_view(_call(lambda c: c.import_ssh_key(name, public_key, description)))


def modify_ssh_key(name, description):
    return ssh_key_view(_call(lambda c: c.modify_ssh_key(name, description)))


def delete_ssh_key(name):
    return _call(lambda c: c.delete_ssh_key(name))


# ---------------------------------------------------------------- object storage

def bucket_view(b):
    url = b.get("s3_url") or ""
    return dict(b, name=b["bucket_name"], **shaped(b, transitional=CREATING_OR_DELETING),
                endpoint=url.rsplit("/", 1)[0] if url else "")


def buckets(include_managed=False):
    """The buckets, by name; `include_managed` adds openrds's own (openrds-managed, read-only in the console), as the
    bucket list and the home card's count do."""
    got = _call(lambda c: c.describe_buckets(include_managed=include_managed))
    return sorted((bucket_view(b) for b in got), key=lambda b: b["name"])


def get_bucket(name):
    b = _or_none(lambda: _call(lambda c: c.describe_buckets(name))[0])
    return bucket_view(b) if b else None


def create_bucket(name):
    return bucket_view(_call(lambda c: c.create_bucket(name)))


def delete_bucket(name):
    return _call(lambda c: c.delete_bucket(name))


def bucket_usage(name):
    return _call(lambda c: c.describe_bucket_usage(name))


def list_objects(bucket, prefix="", token=None):
    """One level of a bucket: {"folders": [prefix/...], "objects": [{key, size, last_modified}], "next": token}."""
    got = _call(lambda c: c.list_objects(bucket, prefix, token))
    for o in got["objects"]:
        o["modified"] = _ts(o.get("last_modified"))
    return got


def put_object(bucket, key, data, content_type):
    """`data`: bytes, or a readable binary file, which is streamed to openrds-api."""
    return _call(lambda c: c.put_object(bucket, key, data, content_type))


def stream_object(bucket, key):
    """(an iterator of the object's bytes, its content type), streamed from openrds-api."""
    return _call(lambda c: c.stream_object(bucket, key))


def delete_object(bucket, key):
    return _call(lambda c: c.delete_object(bucket, key))



# ---------------------------------------------------------------- backups (into Object Storage)

DAILY_RETENTION_DAYS = 3   # openrds-api's default; the console offers only this for now


def backup_view(b):
    daily = bool(b.get("daily"))   # backups from before the mark were made by hand
    return dict(b, id=b["backup_identifier"], **shaped(b, transitional=CREATING_OR_DELETING),
                source=b.get("source") or {},
                daily=daily, made=_("Daily") if daily else _("Manual"),
                expires=_ts(b.get("expires_at")), kept_as_newest=bool(b.get("kept_as_newest")))


def backups(source_type=None, source_identifier=None):
    return [backup_view(b) for b in _call(lambda c: c.describe_backups(None, source_type, source_identifier))]


def get_backup(bid):
    b = _or_none(lambda: _call(lambda c: c.describe_backups(bid))[0])
    return backup_view(b) if b else None


def browser_zone():
    """The browser's time zone, which app.js sends with each form (time_zone: America/New_York), or None."""
    z = request.form.get("time_zone", "") if request else ""
    return z if re.fullmatch(r"[A-Za-z0-9_+\-]+(/[A-Za-z0-9_+\-]+)*", z) and len(z) <= 64 else None


def create_backup(source_type, ident, zone=None):
    """A backup now, named in `zone` (the browser's) when given."""
    return backup_view(_call(lambda c: c.create_backup(source_type, ident, zone)))


def delete_backup(bid):
    return _call(lambda c: c.delete_backup(bid))


def restore_db_from_backup(bid, **body):
    return view(_call(lambda c: c.restore_db_instance_from_backup(bid, **body)))


def run_daily_backup_pass(as_of):
    """The test clock of a dev or lab install: the daily backup pass as of `as_of` ("2026-12-09T03:00:00Z").
    as_of, started, expired."""
    return _call(lambda c: c.run_daily_backup_pass(as_of))


def set_daily_backup(source_type, ident, on, hour_utc, zone=None):
    """`zone`: the browser's time zone, kept with the setting: daily backups are named, and the hour said, in it."""
    body = {"daily_backup": bool(on)}
    if hour_utc is not None:
        body["daily_backup_hour_utc"] = hour_utc
    if zone:
        body["daily_backup_time_zone"] = zone
    return _call(lambda c: c.modify_db_instance(ident, **body))   # databases only: machines have snapshots



# ---------------------------------------------------------------- activity (recorded by openrds-api)

def activity(kinds=None, ok=None, resource_id=None, limit=25, offset=0):
    """(entries newest first, total). Each entry: time, actor, kind, action, resource_id, ok, text, detail; the text
    and detail (why it was refused, with its code) translated."""
    got = _call(lambda c: c.describe_activity(list(kinds) if kinds else None, ok, resource_id, limit, offset))

    def translated(a):
        return dict(a, at=_ts(a.get("time")), text=api_text(a.get("message_code"), a.get("args"), a["text"]),
                    detail=coded(a.get("detail_code"), a.get("detail_args"), a.get("detail") or ""))
    return [translated(a) for a in got["activity"]], got["total"]


# ---------------------------------------------------------------- users (console logins, kept by openrds-api)

def check_login(name, password, client_ip=None, trusted_device=None):
    """The password step: {"user"} when that's all it takes, {"challenge", "two_step"} when a second step is needed,
    or None for a wrong name or password. A locked user raises APIError (RDS-5045), as does a refusal of the
    console's own token (a different problem, which says so). openrds-api records the attempt, with the browser's
    address (`client_ip`), in its action log."""
    try:
        return _call(lambda c: c.sign_in(name, password, client_ip, trusted_device))
    except APIError as e:
        if e.status == 401 and e.message_code == "RDS-5024":
            return None
        raise


def second_step(challenge, method, code, trust_device=False, client_ip=None):
    return _call(lambda c: c.second_step(challenge, method, code, trust_device, client_ip))


def send_sign_in_text(challenge):
    return _call(lambda c: c.send_sign_in_text(challenge))


def totp_setup(challenge=None):
    return _call(lambda c: c.totp_setup(challenge))


def totp_confirm(code, challenge=None, trust_device=False, client_ip=None):
    return _call(lambda c: c.totp_confirm(code, challenge, trust_device, client_ip))


def sms_setup(phone, challenge=None):
    return _call(lambda c: c.sms_setup(phone, challenge))


def sms_confirm(code, challenge=None, trust_device=False, client_ip=None):
    return _call(lambda c: c.sms_confirm(code, challenge, trust_device, client_ip))


def new_recovery_codes():
    return _call(lambda c: c.new_recovery_codes())


def remove_second_step(name, method):
    return _call(lambda c: c.remove_second_step(name, method))


def email_start(email):
    return _call(lambda c: c.email_start(email))


def create_password(email, password, user_name=None, client_ip=None):
    return _call(lambda c: c.create_password(email, password, user_name, client_ip))


def complete_sign_up(token, user_name, client_ip=None):
    """Signing up: the username chosen for a sign-up token. {"user"} (Google: signed in) or {"user_name", "email"}
    (a confirmed email: sign in with its password)."""
    return _call(lambda c: c.complete_sign_up(token, user_name, client_ip))


def verify_email(token):
    return _call(lambda c: c.verify_email(token))


def forgot_password(email):
    return _call(lambda c: c.forgot_password(email))


def reset_password(token, password):
    return _call(lambda c: c.reset_password(token, password))


def device_lookup(code):
    return _call(lambda c: c.device_lookup(code))


def device_approve(code, approve=True):
    return _call(lambda c: c.device_approve(code, approve))


def external_login(provider, token, client_ip=None):
    """Log in with Google (an ID token): openrds-api checks the token and answers {"user"} (APIError if none), or,
    signing up, {"choose_name", "email", "suggested"}."""
    return _call(lambda c: c.google_login(token, client_ip))


def action_log(kinds=None, actor=None, failed=False, limit=50, offset=0, sort=None, desc=True):
    """(entries newest first, total): sign-ins (kind auth) and changes, each with at, its text translated by code,
    why not (detail), and for sign-ins the place. `sort` (openrds-api's names: time, actor, action, ok, ip, place)
    and `desc` order them another way."""
    got = _call(lambda c: c.describe_action_log(kinds or None, actor or None, False if failed else None, None, None,
                                                None, limit, offset, sort=sort, desc=desc))

    def shaped(a):
        place = _("Local network") if a.get("local") else \
            ", ".join(p for p in (a.get("city"), a.get("region"), a.get("country")) if p)
        return dict(a, at=_ts(a.get("time")), place=place, text=api_text(a.get("message_code"), a.get("args"),
                                                                          a.get("text")),
                    detail=coded(a.get("detail_code"), a.get("detail_args"), a.get("detail")))
    return [shaped(a) for a in got["action_log"]], got["total"]


def _user(u):
    return dict(u, created=_ts(u.get("created_at")), last=_ts(u.get("last_sign_in_at")))


def users():
    return [_user(u) for u in _call(lambda c: c.describe_users())]


def get_user(name):
    u = _or_none(lambda: _call(lambda c: c.describe_users(name))[0])
    return _user(u) if u else None


def create_user(name, password=None, role="user", email=None):
    return _call(lambda c: c.create_user(name, password or None, role, email or None))


def modify_user(name, **changes):
    """role, email ("" removes it), enabled, password."""
    return _call(lambda c: c.modify_user(name, **changes))


def unlock_user(name):
    return _call(lambda c: c.unlock_user(name))


def set_user_password(name, password, current_password=None):
    return _call(lambda c: c.set_user_password(name, password, current_password))


def sign_in_attempts(user=None, failed=False, limit=50, offset=0):
    """(attempts newest first, total): each with at, user_name, method, ok, reason (translated), ip and place."""
    got = _call(lambda c: c.describe_sign_in_attempts(user, False if failed else None, limit, offset))

    def shaped(a):
        place = _("Local network") if a.get("local") else \
            ", ".join(p for p in (a.get("city"), a.get("region"), a.get("country")) if p)
        return dict(a, at=_ts(a.get("time")), place=place,
                    reason=api_text(a.get("reason_code"), {}, a.get("reason") or "") if a.get("reason_code") else "")
    return [shaped(a) for a in got["sign_in_attempts"]], got["total"]


def delete_user(name):
    return _call(lambda c: c.delete_user(name))


# teams (openrds-api's README, Teams): every team for an administrator, else the user's
def teams():
    return sorted(_call(lambda c: c.describe_teams()), key=lambda t: (t.get("personal", False), t["team_name"]))


def create_team(name):
    return _call(lambda c: c.create_team(name))


def delete_team(name):
    return _call(lambda c: c.delete_team(name))


def add_team_member(name, user):
    return _call(lambda c: c.add_team_member(name, user))


def remove_team_member(name, user):
    return _call(lambda c: c.remove_team_member(name, user))


def set_customer_type(name, customer_type):
    return _call(lambda c: c.modify_team(name, customer_type=customer_type))


# usage (openrds-api's GET /v1/usage): a team's month priced under its plan, beside the same on AWS RDS
def usage(team=None, month=None, plan=None):
    return _call(lambda c: c.describe_usage(team=team, month=month, plan=plan))


def team_usage(month=None, plan=None):
    return _call(lambda c: c.describe_team_usage(month=month, plan=plan))


def _token(t):
    return dict(t, created=_ts(t.get("created_at")), expires=_ts(t.get("expires_at")), last=_ts(t.get("last_used_at")))


def tokens():
    """The logged-in user's personal tokens, for the CLI and scripts."""
    return [_token(t) for t in _call(lambda c: c.describe_tokens())]


def create_token(name, days):
    """A new personal token for the logged-in user: its view, with the token itself in "token" (shown once)."""
    return _token(_call(lambda c: c.create_token(name, days)))


def delete_token(token_id):
    return _call(lambda c: c.delete_token(token_id))


def generate_ssh_key(name, description=""):
    """A new key pair made by openrds-api: (the stored key's view, the private key shown once)."""
    k = _call(lambda c: c.generate_ssh_key(name, description))
    private = k.pop("private_key")
    return ssh_key_view(k), private
