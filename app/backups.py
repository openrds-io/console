"""Database backups into Object Storage: Database's Backups tab, a backup's page (restore into a new database,
delete), Back up now and the Daily backup setting on a database's page. The bucket they live in (openrds-managed) is
shown read-only under Object Storage. Machines have snapshots instead."""
import re

from flask import Blueprint, abort, redirect, render_template, request, url_for

from . import apiforms, rds
from .i18n import _

bp = Blueprint("backups", __name__)

def _list(source_type, tab_service, template_title):
    rows, api_error = [], None
    try:
        rows = rds.backups(source_type)
    except rds.APIError as e:
        api_error = str(e)
    poll = rds.POLL_SECONDS if any(b["transitional"] for b in rows) else None
    return render_template("backups/list.html", rows=rows, api_error=api_error, poll=poll, service=tab_service,
                           title=template_title, source_type=source_type)


@bp.get("/database-backups")
def database_backups():
    return _list("db-instance", "database", _("Database backups"))


# ---------------------------------------------------------------- one backup

def _page(bid, status=200, errors=None, form=None):
    b = rds.get_backup(bid)
    if not b:
        abort(404)
    return render_template("backups/detail.html", b=b, errors=errors or {}, form=form or {},
                           confirm=request.args.get("confirm") == "delete",
                           default_name=f"{b['source_identifier'][:52]}-restored",
                           poll=rds.POLL_SECONDS if b["transitional"] else None), status


@bp.get("/backups/<bid>")
def detail(bid):
    return _page(bid)


@bp.post("/backups/<bid>/restore")
def restore(bid):
    b = rds.get_backup(bid)
    if not b:
        abort(404)
    f = request.form
    name = (f.get("name") or "").strip().lower()
    err = apiforms.ident_error(name)
    if err:
        return _page(bid, 422, {"name": err}, f)
    storage = apiforms._int(f.get("storage"), 0) or None
    password = f.get("master_password", "")
    if len(password) < 8:
        return _page(bid, 422, {"master_password": "8–128 characters."}, f)
    try:
        new = rds.restore_db_from_backup(bid, **{k: v for k, v in {
            "db_instance_identifier": name, "master_user_password": password, "allocated_storage": storage}.items()
            if v is not None})
        target = url_for("console.detail", name=new["name"])
    except rds.APIError as e:
        if e.not_found:
            abort(404)
        name = e.mentions(["db_instance_identifier"], ["RDS-2001"])
        field = ("name" if name
                 else "storage" if e.mentions(["allocated_storage"], ["RDS-1017", "RDS-1018", "RDS-1019"]) else "page")
        return _page(bid, 422, {field: e.field_message()}, f)
    return redirect(target, code=303)


@bp.post("/backups/<bid>/delete")
def delete(bid):
    b = rds.get_backup(bid)
    if not b:
        abort(404)
    try:
        rds.delete_backup(bid)
    except rds.APIError as e:
        return _page(bid, 409, {"delete": str(e)})
    return redirect(url_for("backups.database_backups"), code=303)


# ---------------------------------------------------------------- on a database's page

def _source(kind):
    return "db-instance", "console.detail"


@bp.post("/<any(databases):kind>/<name>/backups")
def back_up_now(kind, name):
    source_type, page = _source(kind)
    try:
        rds.create_backup(source_type, name, rds.browser_zone())
    except rds.APIError as e:
        if e.not_found:
            abort(404)
        return redirect(url_for(page, name=name, backup_error=str(e)) + "#h-backups", code=303)
    return redirect(url_for(page, name=name) + "#h-backups", code=303)


@bp.post("/<any(databases):kind>/<name>/daily-backup")
def daily_backup(kind, name):
    source_type, page = _source(kind)
    on = request.form.get("daily_backup") == "1"
    hour = request.form.get("hour_utc", "")
    hour = int(hour) if re.fullmatch(r"\d{1,2}", hour) and int(hour) < 24 else None
    try:
        rds.set_daily_backup(source_type, name, on, hour, rds.browser_zone())
    except rds.APIError as e:
        if e.not_found:
            abort(404)
        return redirect(url_for(page, name=name, backup_error=str(e)) + "#h-backups", code=303)
    return redirect(url_for(page, name=name) + "#h-backups", code=303)
