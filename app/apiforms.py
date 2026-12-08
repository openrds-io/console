"""The create form when the console runs on the openrds-api API.

Choices come from the API's catalog (locations, engine versions, orderable instance classes); the API validates the
request, and its field-level problems are shown next to the matching form fields. Engine facts and the sample prices
also come from the API.
"""
import re
import secrets


from . import features, rds
from .catalog import HOURS_PER_MONTH, money
from .i18n import N_, _, ngettext

DEFAULT_MASTER_USER = "postgres"   # the instance's real superuser: openrds lets you own your PostgreSQL
STORAGE_CHOICES = [10, 50, 100]   # GiB, trimmed to the location's limits; the first is the default (100 GiB at
                                  # most since 2026-12-08: the API's limit)
# With the larger-instances feature flag off, the console offers no instance bigger than 2 vCPU and 4 GiB, and no
# storage above 50 GiB: larger ones are shown greyed out. It is on by default from 2026-12-07 (every size).
# Oracle and SQL Server run only on db.medium either way.
MAX_VCPU, MAX_MEMORY_GIB = 2, 4
SMALL_CLASSES = ("db.micro", "db.small", "db.medium")   # the sizes offered while the larger-instances feature flag
                                                       # is off (private beta 1, db.small and db.medium from 2026-12-07)
MAX_STORAGE_GIB = 50        # the storage choices that can be picked while larger-instances is off
RETENTION_CHOICES = [2]                     # days: one choice for now, shown as a fixed box (openrds-api's default)
DEFAULT_RETENTION = 2
DEFAULT_CLASS = "db.micro"
IDENT_RE = re.compile(r"^[a-z][a-z0-9-]{0,62}$")
IDENT_HELP_OK = N_("Lowercase letters, digits and hyphens; starts with a letter.")
IDENT_HELP_BAD = N_("Use 1–63 characters: start with a letter, then lowercase letters, digits or hyphens. "
                  "No trailing hyphen, no two hyphens in a row.")

# API field -> form field, so API problems land next to the right input.
FIELD_MAP = {"db_instance_identifier": "name", "location": "location", "engine_version": "version",
             "db_instance_class": "instance_class", "allocated_storage": "storage", "multi_az": "multi_az",
             "backup_retention_period": "retention", "master_username": "master_username", "db_name": "db_name",
             "publicly_accessible": "public_access", "deletion_protection": "deletion_protection",
             "master_user_password": "master_password",
             "accept_license": "accept_license"}


def ident_error(name):
    if not IDENT_RE.match(name or "") or "--" in name or name.endswith("-"):
        return _(IDENT_HELP_BAD)
    return None


def new_password(engine="postgres"):
    """URL-safe characters only, so it never holds the API's forbidden '/', '"', '@' or space. Oracle's and SQL
    Server's also have upper- and lowercase letters and a digit (SQL Server's rule: three of four kinds)."""
    while True:
        pw = secrets.token_urlsafe(18)
        if engine not in ("oracle", "sqlserver") or (any(c.isupper() for c in pw) and any(c.islower() for c in pw)
                                                     and any(c.isdigit() for c in pw)):
            return pw


def _int(raw, default):
    try:
        return int(raw)
    except (TypeError, ValueError):
        return default


def _hour(raw):
    """A UTC hour (0-23) from a form, or a random one from 01:00 to 05:00 UTC (evening in the Americas, night in
    Europe), so daily backups don't all start at the same time."""
    try:
        h = int(raw)
    except (TypeError, ValueError):
        h = -1
    return h if 0 <= h <= 23 else secrets.choice(range(1, 6))


def engine_of(form, engines):
    e = (form or {}).get("engine")
    return e if e in engines else "postgres"


# The create form's Engine step: always these four, in this order (the user, 2026-12-04: MariaDB second). An engine the location
# can't run is greyed out with the reason openrds-api gives (its /v1/locations[*].engines).
FORM_ENGINES = ("postgres", "mariadb", "oracle", "sqlserver")
ENGINE_NAMES = {"sqlserver": N_("SQL Server")}   # an older openrds-api has no facts for SQL Server: the console names it


def _engine_tiles(cat, loc, own):
    """The form's engine tiles for location `loc`: {id, label, available, reason, ...the API's facts}. An older
    openrds-api says nothing about engines it doesn't run: then, as before, only those offered here, all available."""
    offered = {k for k in cat["engines"] if k not in own or own[k]}
    says = loc.get("engines")
    if not says:
        return [{"id": k, **v, "available": True, "reason": None} for k, v in cat["engines"].items() if k in offered]
    from . import rds   # (rds imports nothing from here; kept local so apiforms stays importable on its own)
    tiles = []
    for k in FORM_ENGINES:
        a = says.get(k) or {"available": False, "reason_code": "RDS-1073", "reason": "Coming soon"}
        facts = cat["engines"].get(k) or {}
        ok = bool(a.get("available")) and k in offered
        code = a.get("reason_code") or ("RDS-1073" if not ok else None)
        reason = None if ok else rds.api_text(code, {}, a.get("reason") or "Coming soon")
        tiles.append({**facts, "id": k, "label": facts.get("label") or _(ENGINE_NAMES.get(k, k)), "available": ok,
                      "reason": reason})
    return tiles


def options(cat, location, engine="postgres"):
    """The choices for `location` from the API catalog, fitted to `engine`. An engine that needs a location capability
    (Oracle) is offered where the API lists it; its classes are the location's, with those it can't run on disabled."""
    loc = next((l for l in cat["locations"] if l["location"] == location), None) or (cat["locations"] or [None])[0]
    if loc is None:
        return {"location": None, "locations": [], "versions": [], "classes": [], "storages": [], "storages_open": [], "multi_az": False,
                "engine": engine, "engines": []}
    name = loc["location"]
    # The engines that need a capability, with their own orderable options here (none: not offered here).
    own = {k: ((cat.get("engine_classes") or {}).get(k) or {}).get(name) or []
           for k, v in cat["engines"].items() if v.get("capability")}
    engines = _engine_tiles(cat, loc, own)
    small_only = not features.on("larger-instances")
    if engine not in {e["id"] for e in engines if e["available"]}:   # not offered here, or greyed out
        engine = "postgres"
    versions = [v for v in cat["versions"] if v.get("engine", "postgres") == engine and name in v.get("locations", [name])]
    classes = [dict(c) for c in cat["classes"].get(name, [])]
    if engine in own:
        allowed = {o["instance_class"] for o in own[engine]}
        for c in classes:
            c["disabled"] = c["instance_class"] not in allowed
        lo = max([o.get("min_storage") or 10 for o in own[engine]] or [10])
    else:
        lo = max([c.get("min_storage", 10) for c in classes] or [10])
    for c in classes:   # bigger than the console offers while larger-instances is off: shown, greyed out
        if small_only and ((c.get("vcpu") or 0) > MAX_VCPU or (c.get("memory_gib") or 0) > MAX_MEMORY_GIB):
            c["disabled"] = True
        if small_only and c["instance_class"] not in SMALL_CLASSES:
            c["disabled"] = True
            c["reason"] = _("Coming soon")
    hi = min([c.get("max_storage", 65536) for c in classes] or [65536])
    storages = [g for g in STORAGE_CHOICES if lo <= g <= hi]
    if lo not in storages:   # an engine's own minimum (Oracle's 25 GiB) is its first choice
        storages.insert(0, lo)
    return {"location": name, "locations": cat["locations"], "versions": versions, "classes": classes,
            "storages": storages, "storages_open": storages if not small_only else [g for g in storages if g <= MAX_STORAGE_GIB] or storages[:1],
            "multi_az": "multi-az" in (loc.get("capabilities") or []),
            "description": loc.get("description", ""), "engine": engine, "engines": engines}


def parse(form, cat):
    """(cfg, opts): the form's values, fitted to what the chosen location and engine offer."""
    opts = options(cat, (form or {}).get("location"), engine_of(form, cat["engines"]))
    engine = opts["engine"]
    versions = [v["engine_version"] for v in opts["versions"]]
    default_version = next((v["engine_version"] for v in opts["versions"] if v.get("default")), versions[0] if versions else "")
    class_ids = [c["instance_class"] for c in opts["classes"] if not c.get("disabled")]
    default_class = DEFAULT_CLASS if DEFAULT_CLASS in class_ids else (class_ids[0] if class_ids else "")
    f = form or {}
    first_look = "name" not in f   # opened by a link (maybe with ?engine=), not posted: the switches take their defaults
    cfg = {
        "engine": engine,
        "location": opts["location"],
        "version": f.get("version") if f.get("version") in versions else default_version,
        "instance_class": f.get("instance_class") if f.get("instance_class") in class_ids else default_class,
        "storage": (_int(f.get("storage"), opts["storages"][0]) if _int(f.get("storage"), 0) in opts["storages_open"]
                    else opts["storages"][0]) if opts["storages"] else 10,
        "multi_az": False,                    # Multi-AZ is out of scope for now: the form shows it greyed out
        "retention": _int(f.get("retention"), DEFAULT_RETENTION),
        "name": (f.get("name") or "").strip().lower(),
        "master_username": (f.get("master_username") or DEFAULT_MASTER_USER).strip() if form else DEFAULT_MASTER_USER,
        "db_name": (f.get("db_name") or "").strip(),
        # on unless unticked; always on while the private-databases feature flag is off
        "public_access": True if first_look or not features.on("private-databases") else bool(f.get("public_access")),
        "deletion_protection": bool(f.get("deletion_protection")),   # off unless ticked, as for machines
        # on until the form says otherwise (an unchecked box sends nothing, so the form marks that it showed it)
        "logical_replication": bool(f.get("logical_replication")),   # not on the form: set later, on the instance
        "auto_reboot": bool(f.get("auto_reboot")),   # off unless ticked
        "daily_backup": bool(f.get("daily_backup")),
        "daily_backup_hour": _hour(f.get("daily_backup_hour")),
        "accept_license": bool(f.get("accept_license")),
    }
    if engine == "oracle":   # what Oracle Database Free fixes
        eng = cat["engines"]["oracle"]
        cfg.update(master_username=eng["admin_user"], db_name=eng["pdb"], port=eng["port"])
    elif engine == "sqlserver":   # sa on 1433, fixed
        eng = cat["engines"]["sqlserver"]
        cfg.update(master_username=eng["admin_user"], port=eng["port"])
    elif engine == "mariadb" and cfg["master_username"] in ("", DEFAULT_MASTER_USER):
        cfg["master_username"] = cat["engines"]["mariadb"].get("admin_user") or "root"   # root: it's your server
    elif engine == "postgres" and cfg["master_username"] in ("root", "sa"):   # back from MariaDB or SQL Server
        cfg["master_username"] = DEFAULT_MASTER_USER
    cfg["supports"] = cat["engines"].get(engine, {}).get("supports") or {}   # what the form offers for it
    # The labels and sample prices the summary shows, from the API.
    cfg["engine_name"] = cat["engines"].get(engine, {}).get("label", engine)
    cfg["monthly_price"] = class_prices(opts).get(cfg["instance_class"])
    cfg["storage_price"] = next((c.get("storage_price_gib_month") for c in opts["classes"]
                                 if c.get("storage_price_gib_month") is not None), 0.0)
    return cfg, opts


def engine_label(cfg):
    if cfg["engine"] == "oracle":
        return f"Oracle {cfg['version']} Free"                      # "Oracle 26ai Free"
    if cfg["engine"] == "sqlserver":
        return f"SQL Server {cfg['version']} Express"               # "SQL Server 2025 Express"
    return f"{cfg['engine_name']} {cfg['version']}".strip()


def body(cfg, password):
    """The POST /v1/db-instances request for `cfg`."""
    if cfg["engine"] == "oracle":   # the API fills Oracle's fixed user, database and port
        b = {"db_instance_identifier": cfg["name"], "location": cfg["location"], "engine": "oracle",
             "engine_version": cfg["version"], "db_instance_class": cfg["instance_class"],
             "allocated_storage": cfg["storage"], "backup_retention_period": cfg["retention"],
             "master_user_password": password, "publicly_accessible": cfg["public_access"],
             "deletion_protection": cfg["deletion_protection"], "accept_license": cfg["accept_license"]}
        return b
    b = {"db_instance_identifier": cfg["name"], "location": cfg["location"], "engine": cfg["engine"],
         "engine_version": cfg["version"], "db_instance_class": cfg["instance_class"],
         "allocated_storage": cfg["storage"], "multi_az": cfg["multi_az"],
         "backup_retention_period": cfg["retention"], "master_username": cfg["master_username"],
         "master_user_password": password, "publicly_accessible": cfg["public_access"],
         "deletion_protection": cfg["deletion_protection"]}
    sup = cfg.get("supports") or {}   # only what the engine has (MariaDB: no logical replication, for one)
    if sup.get("logical_replication"):
        b["logical_replication"] = cfg["logical_replication"]
    if cfg["auto_reboot"] and sup.get("auto_reboot"):
        b["auto_reboot"] = True
    if cfg["db_name"]:
        b["db_name"] = cfg["db_name"]
    # into Object Storage, at a UTC hour the form picked; only while the console offers it
    if cfg["daily_backup"] and sup.get("logical_backups") and features.on("scheduled-backups"):
        b.update(daily_backup=True, daily_backup_hour_utc=cfg["daily_backup_hour"])
        if rds.browser_zone():   # the browser's: daily backups are named in it
            b["daily_backup_time_zone"] = rds.browser_zone()
    if cfg["engine"] == "sqlserver":   # the API fills sa and 1433; the licence is the user's to accept
        b["accept_license"] = cfg["accept_license"]
    return b


def form_errors(e):
    """An APIError's field problems as form errors; anything without a field goes under 'launch'."""
    out = {FIELD_MAP.get(k, "launch"): v for k, v in e.fields.items()}
    if not out:
        out["launch"] = str(e)
    return out


def class_prices(opts):
    """{instance class: its sample monthly price} from the API's options."""
    return {c["instance_class"]: c.get("monthly_price") for c in opts["classes"]}


def quote(cfg):
    nodes = 2 if cfg["multi_az"] else 1
    per_node = cfg["monthly_price"] or 0.0
    compute, storage = nodes * per_node, nodes * cfg["storage"] * cfg["storage_price"]
    total = compute + storage
    compute_label = _("Compute (%(n)s × %(cls)s)") % {"n": nodes, "cls": cfg["instance_class"]}
    return {"lines": [{"label": compute_label, "value": money(compute)},
                      {"label": _("Storage (%(n)s × %(gib)s GiB)") % {"n": nodes, "gib": cfg["storage"]},
                       "value": money(storage)},
                      {"label": ngettext("Backups (%(days)s day)", "Backups (%(days)s days)", cfg["retention"])
                       % {"days": cfg["retention"]}, "value": _("Included")}],
            "total": money(total), "hourly": money(total / HOURS_PER_MONTH) + "/hr"}
