"""Tools -> Control Plane Status, and the API health row and workers it loads; each worker's own page."""
from flask import abort, render_template, url_for

from . import auth, features, rds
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
# The periodic loops of the worker with the scheduled work: name, what it does.
LOOP_LABELS = {"reconcile": (N_("Daily backups and status checks"),
                             N_("Starts the daily backups that are due, deletes expired ones and checks each "
                                "resource's status.")),
               "metrics": (N_("Metrics"), N_("Samples the charts on each resource's Monitoring tab."))}
# The same loop while the console leaves daily backups out (scheduled-backups off).
LOOP_LABELS_NO_DAILY = {"reconcile": (N_("Status checks"), N_("Checks each resource's status."))}


# How many of each workstation's backups the LAN pool keeps. Shown as decided for now: the console has no form to change them yet.
LAN_POOL_RETENTION = {"hourly": 24, "daily": 2, "monthly": 0, "drop_after_days": 7}


def _job(j):
    prefix, _sep, name = (j.get("resource") or "").partition(":")
    link = RESOURCE_LINKS.get(prefix)
    href = None
    if link and name and features.page_on(link[0]):   # no link to a page that's off
        href = url_for(link[0], **{link[1]: name})
    label = JOB_LABELS.get(j["kind"])
    return dict(j, label=_(label) if label else j["kind"], name=name or j.get("resource"), href=href)


def _administrators_only():
    """Control Plane Status (the API's health, the workers and what they run, the LAN pool's retention) is for
    administrators; openrds-api refuses anyone else the workers too."""
    if not auth.is_admin():
        abort(403)


@bp.get("/api/health")
def api_health():
    _administrators_only()
    """The openrds-api API banner (htmx partial)."""
    return render_template("partials/api_health.html", h=rds.health(), endpoint=rds.endpoint())


@bp.get("/api/workers")
def api_workers():
    """openrds-api's workers (htmx partial), loaded like the health row so a slow API never holds up the page."""
    _administrators_only()
    try:
        return render_template("partials/workers.html", workers=rds.workers(), error=None)
    except rds.APIError as e:
        return render_template("partials/workers.html", workers=[], error=str(e))


@bp.get("/control-plane")
def control_plane():
    _administrators_only()
    """Tools -> Control Plane: the openrds-api API health row and its workers."""
    return render_template("control_plane.html", lan=LAN_POOL_RETENTION)


@bp.get("/control-plane/workers/<name>")
def worker_page(name):
    """One worker: what it runs now, the jobs waiting for any worker, and its scheduled work. The details load by
    htmx (worker_live), so a slow API never holds up the page."""
    _administrators_only()
    return render_template("worker.html", name=name)


@bp.get("/control-plane/workers/<name>/live")
def worker_live(name):
    """The worker page's details (htmx partial, refreshed every 10 s)."""
    _administrators_only()
    try:
        w = rds.worker(name)
        # Every worker shares the queue; this worker's own running jobs are already in Running now.
        queue = [_job(j) for j in rds.queued_operations() if not (j["state"] == "running" and j["worker"] == name)]
    except rds.APIError as e:
        return render_template("partials/worker_live.html", w=None, gone=e.not_found, error=str(e))
    labels = LOOP_LABELS if features.on("scheduled-backups") else {**LOOP_LABELS, **LOOP_LABELS_NO_DAILY}
    loops = [dict(v, key=k, label=_(labels[k][0]) if k in labels else k,
                  help=_(labels[k][1]) if k in labels else "") for k, v in w["loops"].items()]
    return render_template("partials/worker_live.html", w=dict(w, running=[_job(j) for j in w["running"]]),
                           queue=queue, loops=loops, gone=False, error=None)
