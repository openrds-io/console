"""The Actions menu on the Databases and Machines lists (2026-12-07), as in the AWS consoles: one row is picked
(a radio per row), then Stop, Start, Take snapshot, Back up now (databases), Terminate or Toggle termination
protection.

Each acts at once, with no confirmation, and comes back to the list with the row still picked. Terminate takes a
final snapshot first (<name>-final-<UTC time>), so nothing is lost, except of a failed one: there is nothing left to
take one of; Take snapshot names its snapshot as a
page's does (<name>-<UTC date>-<time>). Without JavaScript every item is offered; with it, app.js greys out what the picked row's
data-can doesn't list."""
from flask import abort, redirect, request, url_for

from . import clock, rds
from .routes import bp

ACTIONS = ("stop", "start", "snapshot", "backup", "terminate", "protect")


@bp.app_template_global("row_can")
def row_can(r):
    """What the Actions menu offers for a row, space-separated (its <tr data-can>): nothing while it's changing."""
    if r.get("transitional") or r.get("status") == "deleted":
        return ""
    can = []
    if r.get("status") == "available":
        can.append("stop")
    if r.get("status") == "stopped":
        can.append("start")
    database = "supports" in r   # a database row knows what its engine supports; a machine row doesn't
    if r.get("status") == "available" or (not database and r.get("status") == "stopped"):
        can.append("snapshot")
    if database and r.get("status") == "available" and r["supports"].get("logical_backups"):
        can.append("backup")
    if not r.get("deletion_protection"):
        can.append("terminate")
    can.append("protect")
    return " ".join(can)


def list_poll(rows):
    """How often a list refreshes itself: often while something changes, now and then while a just-deleted one is
    shown (so it goes by itself), else not at all."""
    if any(r["transitional"] for r in rows):
        return rds.POLL_SECONDS
    return rds.DELETED_POLL_SECONDS if any(r["status"] == "deleted" for r in rows) else None


def final_snapshot(name):
    """The final snapshot a list's Terminate takes, named as a page's Delete names it (in UTC here)."""
    return f"{name[:44]}-final-{clock.now():%Y%m%d%H%M%S}"


def snapshot_name(name):
    """The snapshot a list's Take snapshot takes, named as a page's Take snapshot names it (in UTC here)."""
    return f"{name[:45]}-{clock.now():%Y%m%d-%H%M%S}"


def handle(list_endpoint, get, power, terminate, set_protection, render_list, none_chosen, snapshot, backup=None):
    """POST {list}/actions: `get(name)` reads a row (None: gone); `power(name, "stop"|"start")`,
    `terminate(name, final_snapshot)`, `set_protection(name, on)`, `snapshot(name, snapshot_id)` and `backup(name)`
    (databases only) call the API; `render_list(error, status)` shows the list with a message."""
    f = request.form
    act, name = f.get("action"), (f.get("selected") or "").strip()
    if act not in ACTIONS or (act == "backup" and backup is None):
        abort(400)
    if not name:
        return render_list(none_chosen, 422)
    try:
        if act in ("stop", "start"):
            power(name, act)
        elif act == "snapshot":
            snapshot(name, snapshot_name(name))
        elif act == "backup":
            backup(name)
        elif act == "terminate":
            r = get(name)
            if r is None:
                abort(404)
            terminate(name, None if r["status"] == "failed" else final_snapshot(name))
        else:
            r = get(name)
            if r is None:
                abort(404)
            set_protection(name, not r["deletion_protection"])
    except rds.APIError as e:
        return render_list(str(e), 409)
    keep = {k: f[k] for k in ("sort", "dir") if f.get(k)}
    return redirect(url_for(list_endpoint, **keep, selected=name), code=303)
