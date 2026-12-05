"""Database snapshots: taking one, the list, a snapshot's page, restore and delete."""
from datetime import datetime

from flask import abort, redirect, render_template, request, url_for

from . import apiforms, auth, rds
from .i18n import N_, _
from .databases import _instance
from .routes import bp


# ---------------------------------------------------------------- snapshots on the API (phase 3)

@bp.post("/databases/<name>/snapshots")
def take_snapshot(name):
    sid = request.form.get("snapshot_id", "").strip().lower()
    try:
        rds.create_snapshot(sid, name)
    except rds.APIError as e:
        ctx, err = _instance(name, error=str(e))
        return err or (render_template("instance.html", **ctx), 409)
    return redirect(url_for("console.detail", name=name), code=303)


@bp.get("/snapshots")
def snapshots_page():
    try:
        snaps, error = rds.snapshots(), None
    except rds.APIError as e:
        snaps, error = [], str(e)
    shown = {k: v for k, v in SNAPSHOT_COLUMNS.items() if k != "team" or auth.show_team()}
    sort = request.args.get("sort") if request.args.get("sort") in shown else "created"
    desc = request.args.get("dir", "desc" if sort == "created" else "asc") == "desc"
    snaps = sorted(snaps, key=lambda s: (shown[sort][1](s), s["id"]), reverse=desc)
    poll = rds.POLL_SECONDS if any(s["transitional"] for s in snaps) else None
    return render_template("snapshots.html", snaps=snaps, error=error, poll=poll, sort=sort, desc=desc,
                           columns=[(k, _(label)) for k, (label, _key) in shown.items()])


# The Snapshots table's columns: query value -> (header, sort key). Ties break on the snapshot's name.
SNAPSHOT_COLUMNS = {
    "name": (N_("Snapshot"), lambda s: s["id"].lower()),
    "team": (N_("Team"), lambda s: (s.get("team") or "").lower()),
    "instance": (N_("Instance"), lambda s: (s["source"] or "").lower()),
    "type": (N_("Type"), lambda s: s["automated"]),
    "size": (N_("Size"), lambda s: s.get("allocated_storage") or 0),
    "created": (N_("Created"), lambda s: s["created"] or datetime.min),
    "status": (N_("Status"), lambda s: (s["status_label"] or "").lower()),
}


def _snapshot_page(sid, error=None, status=200, form=None):
    try:
        snap = rds.get_snapshot(sid)
    except rds.APIError as e:
        return render_template("instance_error.html", name=sid, error=str(e)), 502
    if snap is None:
        abort(404)
    confirm = request.args.get("confirm") == "delete" and snap["status"] not in ("creating", "deleting", "failed")
    return render_template("snapshot.html", s=snap, error=error, confirm=confirm, form=form or {},
                           restore_default=f"{snap['source'][:50]}-restored"), status


@bp.get("/snapshots/<sid>")
def snapshot_detail(sid):
    return _snapshot_page(sid)


@bp.post("/snapshots/<sid>/restore")
def snapshot_restore(sid):
    f = request.form
    new = f.get("name", "").strip().lower()
    err = apiforms.ident_error(new)
    if err:
        return _snapshot_page(sid, err, 422, f)
    try:
        inst = rds.restore_snapshot(sid, new, publicly_accessible=f.get("public_access") == "1")
    except rds.APIError as e:
        return _snapshot_page(sid, str(e), 409, f)
    return redirect(url_for("console.detail", name=inst["name"]), code=303)


@bp.post("/snapshots/<sid>/delete")
def snapshot_delete(sid):
    try:
        rds.delete_snapshot(sid)
    except rds.APIError as e:
        return _snapshot_page(sid, str(e), 409)
    return redirect(url_for("console.snapshots_page"), code=303)
