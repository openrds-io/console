"""Tools -> Control Plane Status: the API health row and the Background Worker card it loads. openrds-api runs one job worker, in its own process."""
import re

from flask import abort, redirect, render_template, request, url_for

from . import auth, clock, features, rds
from .i18n import N_, _
from .routes import bp

# openrds-api's job kinds, in plain words.
JOB_LABELS = {
    "instance.create": N_("Create database"), "instance.create_replica": N_("Create read replica"),
    "instance.restore_snapshot": N_("Restore database from snapshot"),
    "instance.restore_pitr": N_("Restore database to a point in time"),
    "instance.restore_backup": N_("Restore database from backup"), "instance.modify": N_("Modify database"),
    "instance.apply_params": N_("Apply parameter group"), "instance.reboot": N_("Reboot database"),
    "instance.auto_reboot": N_("Automatic reboot"), "instance.stop": N_("Stop database"),
    "instance.start": N_("Start database"), "instance.promote": N_("Promote read replica"),
    "instance.delete": N_("Delete database"), "snapshot.create": N_("Take snapshot"),
    "snapshot.delete": N_("Delete snapshot"), "backup.create": N_("Back up database"),
    "backup.delete": N_("Delete backup"), "container.create": N_("Create machine"),
    "container.start": N_("Start machine"), "container.stop": N_("Stop machine"),
    "container.reboot": N_("Reboot machine"), "container.modify": N_("Modify machine"),
    "container.restore": N_("Restore machine from snapshot"), "container.delete": N_("Delete machine"),
    "csnap.create": N_("Take machine snapshot"), "csnap.delete": N_("Delete machine snapshot"),
    # pgAdmin is gone; these name its jobs from before
    "pgadmin.create": N_("Create pgAdmin"), "pgadmin.start": N_("Start pgAdmin"),
    "pgadmin.stop": N_("Stop pgAdmin"), "pgadmin.reboot": N_("Reboot pgAdmin"),
    "pgadmin.modify": N_("Modify pgAdmin"), "pgadmin.delete": N_("Delete pgAdmin"),
    "pgadmin.move-data": N_("Move pgAdmin data to its own volume"),
    "bucket.create": N_("Create bucket"), "bucket.delete": N_("Delete bucket"),
}
# A job's resource ("db:dev1") and the page it links to.
RESOURCE_LINKS = {"db": ("console.detail", "name"), "sc": ("containers.detail", "name"),
                  "bk": ("storage.detail", "name"),
                  "bak": ("backups.detail", "bid"), "snap": ("console.snapshot_detail", "sid"),
                  "csnap": ("containers.snapshot_detail", "sid")}
# The worker's periodic loops (its scheduled work): name, what it does.
LOOP_LABELS = {"reconcile": (N_("Daily backups and status checks"),
                             N_("Starts the daily backups that are due, deletes expired ones and checks each "
                                "resource's status.")),
               "metrics": (N_("Metrics"), N_("Samples the charts on each resource's Monitoring tab.")),
               "usage": (N_("Usage"), N_("Records each hour's use of databases and machines, once the hour is over."))}
# The same loop while the console leaves daily backups out (scheduled-backups off).
LOOP_LABELS_NO_DAILY = {"reconcile": (N_("Status checks"), N_("Checks each resource's status."))}


def _job(j):
    prefix, _sep, name = (j.get("resource") or "").partition(":")
    link = RESOURCE_LINKS.get(prefix)
    href = None
    if link and name and features.page_on(link[0]):   # no link to a page that's off
        href = url_for(link[0], **{link[1]: name})
    label = JOB_LABELS.get(j["kind"])
    return dict(j, label=_(label) if label else j["kind"], name=name or j.get("resource"), href=href)


def _administrators_only():
    """Control Plane Status (the API's health, the worker and what it runs) is for
    administrators; openrds-api refuses anyone else the worker too."""
    if not auth.is_admin():
        abort(403)


@bp.get("/api/health")
def api_health():
    _administrators_only()
    """The openrds-api API banner (htmx partial)."""
    return render_template("partials/api_health.html", h=rds.health(), endpoint=rds.endpoint())


@bp.get("/api/worker")
def api_worker():
    """The Background Worker card's contents (htmx partial, refreshed every 10 s): its jobs and scheduled work,
    loaded like the health row so a slow API never holds up the page."""
    _administrators_only()
    try:
        w = rds.worker()
        # The jobs it runs now are listed first; a running job whose lease ran out waits to be picked up again.
        queue = [_job(j) for j in rds.queued_operations()
                 if not (j["state"] == "running" and j["worker"] == w["name"])]
    except rds.APIError as e:
        return render_template("partials/worker_live.html", w=None, gone=e.not_found, error=str(e))
    labels = LOOP_LABELS if features.on("scheduled-backups") else {**LOOP_LABELS, **LOOP_LABELS_NO_DAILY}
    loops = [dict(v, key=k, label=_(labels[k][0]) if k in labels else k,
                  help=_(labels[k][1]) if k in labels else "") for k, v in w["loops"].items()]
    return render_template("partials/worker_live.html", w=dict(w, running=[_job(j) for j in w["running"]]),
                           queue=queue, loops=loops, gone=False, error=None)


@bp.get("/control-plane")
def control_plane():
    """Tools -> Control Plane: the openrds-api API health row and its Background Worker, and what the test clock's
    daily backup pass just did (ran, pass_error: daily_backup_pass sends them back here)."""
    _administrators_only()
    ran = None
    if request.args.get("ran"):
        try:
            when = rds._ts(request.args["ran"])
        except ValueError:
            when = None
        started, expired = request.args.get("started", type=int) or 0, request.args.get("expired", type=int) or 0
        ran = {"when": when, "started": started, "expired": expired} if when else None
    return render_template("control_plane.html", ran=ran, pass_error=request.args.get("pass_error"))


@bp.get("/control-plane/test-clock")
def test_clock():
    """The test clock's form (htmx partial, loaded once so a refresh never clears what's typed): on a dev or lab
    install only (openrds-api's testing.clock); empty otherwise."""
    _administrators_only()
    try:
        on = bool(rds.worker().get("test_clock"))
    except rds.APIError:
        on = False
    if not on or not features.on("scheduled-backups"):
        return ""
    return render_template("partials/test_clock.html", default=f"{clock.now():%Y-%m-%dT%H:%M}")


@bp.post("/control-plane/daily-backup-pass")
def daily_backup_pass():
    """Run the daily backup pass as of the time typed, then back to Control Plane with what it did. app.js sends
    the browser's local time typed in UTC too (as_of_utc); without it the box holds UTC."""
    _administrators_only()
    utc = re.fullmatch(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(\.\d+)?Z", request.form.get("as_of_utc", "").strip())
    raw = utc.group(1) if utc else request.form.get("as_of", "").strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?", raw):
        return redirect(url_for("console.control_plane", pass_error=_("Type a time such as 2026-12-09T03:00."))
                        + "#test-clock", code=303)
    try:
        got = rds.run_daily_backup_pass(raw + ("" if raw.count(":") == 2 else ":00") + "Z")
    except rds.APIError as e:
        return redirect(url_for("console.control_plane", pass_error=str(e)) + "#test-clock", code=303)
    return redirect(url_for("console.control_plane", ran=got["as_of"], started=len(got["started"]),
                            expired=len(got["expired"])) + "#test-clock", code=303)
