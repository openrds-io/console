"""Console Activity and each service's Activity tab, read from openrds-api's /v1/activity."""
from flask import render_template, request, url_for

from . import rds
from .routes import bp
from .i18n import N_, _


# ---------------------------------------------------------------- activity

ACTIVITY_PAGE = 25
KIND_LABELS = {"auth": N_("Sign-ins"), "cluster": N_("Databases"), "snapshot": N_("Snapshots"), "parameter-group": N_("Parameter groups"),
               "container": N_("Machines"), "container-snapshot": N_("Machine snapshots"), "bucket": N_("Buckets"),
               "pgadmin": N_("pgAdmins"),   # pgadmin: entries from before it was removed
               "user": N_("Users"),
               "lan-pool": N_("Workstation backups")}
SYSTEM_ACTORS = {"daily backup": N_("daily backup"), "lan pool prune": N_("backup prune")}   # openrds-api's own actors; the others are user names
LINKS = {"cluster": ("console.detail", "name"), "snapshot": ("console.snapshot_detail", "sid"),
         "parameter-group": ("console.pg_detail", "name"), "container": ("containers.detail", "name"),
         "container-snapshot": ("containers.snapshot_detail", "sid"),
         "bucket": ("storage.detail", "name"),
         }


def _activity_rows(entries):
    """Add a link to each entry's resource (API resources are linked without a lookup; a gone one shows a 404)."""
    out = []
    for a in entries:
        href = None
        if a["kind"] in LINKS and a["resource_id"]:
            endpoint, arg = LINKS[a["kind"]]
            href = url_for(endpoint, **{arg: a["resource_id"]})
        # Older entries (demo clusters, settings, instances, cloud credentials) keep a plain label.
        actor = _(SYSTEM_ACTORS[a["actor"]]) if a.get("actor") in SYSTEM_ACTORS else a.get("actor")
        out.append(dict(a, href=href, actor=actor,
                        kind_label=_(KIND_LABELS.get(a["kind"], a["kind"].replace("-", " ").capitalize()))))
    return out




# Each service's Activity tab shows only its own kinds.
SERVICE_KINDS = {"database": ("cluster", "snapshot", "parameter-group"), "compute": ("container", "container-snapshot"),
                 "storage": ("bucket",),
                 }


@bp.get("/activity")
def activity_page():
    return _activity_page(None)


@bp.get("/activity/databases")
def database_activity():
    return _activity_page("database")


@bp.get("/activity/compute")
def compute_activity():
    return _activity_page("compute")








@bp.get("/activity/storage")
def storage_activity():
    return _activity_page("storage")


def _activity_page(service):
    """Tools -> Console Activity (service None), or one service's Activity tab."""
    kinds = {k: _(v) for k, v in KIND_LABELS.items() if not service or k in SERVICE_KINDS[service]}
    kind = request.args.get("kind", "")
    kind = kind if kind in kinds else ""
    result = {"ok": True, "failed": False}.get(request.args.get("result", ""))
    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        page = 1
    which = [kind] if kind else (SERVICE_KINDS[service] if service else None)
    try:
        rows, total = rds.activity(which, result, None, ACTIVITY_PAGE, (page - 1) * ACTIVITY_PAGE)
        api_error = None
    except rds.APIError as e:
        rows, total, api_error = [], 0, str(e)
    entries = _activity_rows(rows)
    endpoint = {None: "console.activity_page", "database": "console.database_activity", "compute": "console.compute_activity",
                "storage": "console.storage_activity",
                }[service]
    return render_template("activity.html", entries=entries, total=total, kind=kind, result=request.args.get("result", ""),
                           api_error=api_error,
                           page=page, pages=max(1, -(-total // ACTIVITY_PAGE)), kinds=kinds, service=service, endpoint=endpoint)
