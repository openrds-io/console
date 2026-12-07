"""Object Storage: buckets, through openrds-api's /v1/buckets. openrds's own bucket (openrds-managed, which holds
database backups) is listed too, for those who see every team: since 2026-12-07 it can be browsed and its files
downloaded, but nothing in it changes here (openrds-api refuses too): backups are managed from each database's
Backups tab. The console doesn't offer access keys yet (the API has them)."""
import re
from datetime import datetime

from urllib.parse import quote

from flask import Blueprint, Response, abort, redirect, render_template, request, stream_with_context, url_for

from . import auth, rds
from .i18n import N_, _

bp = Blueprint("storage", __name__)

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")
NAME_HELP = N_("3–63 characters: lowercase letters, numbers, dots or hyphens; start and end with a letter or number.")
RESERVED = "openrds"     # openrds-managed and any other name starting "openrds" are openrds's own
RESERVED_HELP = N_("Bucket names starting with “openrds” are reserved.")
UPLOAD_MAX = 100 * 1024 * 1024     # one file at a time, through openrds-api


# ---------------------------------------------------------------- buckets

# The Buckets table's columns: query value -> (header, sort key). Ties break on name.
SORT_COLUMNS = {
    "name": (N_("Name"), lambda b: b["name"]),
    "team": (N_("Team"), lambda b: (b.get("team") or "").lower()),
    "created": (N_("Created"), lambda b: b["created"] or datetime.min),
}


@bp.get("/buckets")
def index():
    rows, api_error = [], None
    try:
        rows = rds.buckets(include_managed=True) if auth.logged_in() else []                # logged out: the empty list
    except rds.APIError as e:
        api_error = str(e)
    shown = {k: v for k, v in SORT_COLUMNS.items() if k != "team" or auth.show_team()}   # Team: more than one in view
    sort = request.args.get("sort", "name")
    sort = sort if sort in shown else "name"
    desc = request.args.get("dir") == "desc"
    rows = sorted(rows, key=lambda b: (shown[sort][1](b), b["name"]), reverse=desc)
    poll = rds.POLL_SECONDS if any(b["transitional"] for b in rows) else None
    return render_template("storage/list.html", rows=rows, api_error=api_error, poll=poll, sort=sort, desc=desc,
                           columns=[(k, _(label)) for k, (label, _key) in shown.items()])


@bp.get("/buckets/new")
def new():
    return render_template("storage/new.html", form={}, errors={})


@bp.post("/buckets")
def create():
    f = request.form
    name = (f.get("name") or "").strip()
    if not NAME_RE.match(name) or ".." in name:
        return render_template("storage/new.html", form=f, errors={"name": _(NAME_HELP)}), 422
    if name.startswith(RESERVED):
        return render_template("storage/new.html", form=f, errors={"name": _(RESERVED_HELP)}), 422
    try:
        rds.create_bucket(name)
    except rds.APIError as e:
        field = "name" if e.mentions(["bucket_name"], ["BucketAlreadyExists", "InvalidParameterValue"]) else "page"
        return render_template("storage/new.html", form=f, errors={field: e.field_message()}), 422
    return redirect(url_for("storage.detail", name=name), code=303)


@bp.get("/buckets/<name>")
def detail(name):
    return _detail(name)


def _read_only(name):
    """403 for openrds's own buckets, before anything that would change them (the API refuses too)."""
    b = rds.get_bucket(name)
    if not b:
        abort(404)
    if b.get("managed"):
        abort(403)


def _detail(name, status=200, errors=None):
    b = rds.get_bucket(name)
    if not b:
        abort(404)
    managed = bool(b.get("managed"))   # openrds's own: browse and download only
    usage = listing = None
    usage_error = None
    prefix = _prefix(request.args.get("prefix", ""))
    if b["status"] == "available":
        try:
            usage = rds.bucket_usage(name)
            listing = rds.list_objects(name, prefix, request.args.get("token") or None)
        except rds.APIError as e:
            usage_error = str(e)
    crumbs = [(part, "".join(p + "/" for p in prefix.split("/")[:i + 1])) for i, part in enumerate(prefix.split("/")[:-1])]
    return render_template("storage/detail.html", b=b, usage=usage, usage_error=usage_error,
                           listing=listing, prefix=prefix, crumbs=crumbs, upload_max=UPLOAD_MAX,
                           confirm_object=None if managed else request.args.get("delete_object"), managed=managed,
                           errors=errors or {},
                           confirm=not managed and request.args.get("confirm") == "delete",
                           poll=rds.POLL_SECONDS if b["transitional"] else None), status


@bp.post("/buckets/<name>/delete")
def delete(name):
    _read_only(name)
    try:
        rds.delete_bucket(name)
    except rds.APIError as e:
        if e.not_found:
            abort(404)
        return _detail(name, 409, {"delete": str(e)})
    return redirect(url_for("storage.index"), code=303)


# ---------------------------------------------------------------- objects

def _prefix(p):
    """A folder path: "" or "a/b/" (no leading slash)."""
    p = (p or "").lstrip("/")
    return p if not p or p.endswith("/") else p + "/"


def _back(name, prefix):
    return url_for("storage.detail", name=name, prefix=prefix or None) + "#h-objects"


@bp.post("/buckets/<name>/objects")
def upload(name):
    _read_only(name)
    prefix = _prefix(request.form.get("prefix", ""))
    f = request.files.get("file")
    if not f or not f.filename:
        return _detail(name, 422, {"upload": _("Choose a file to upload.")})
    if (request.content_length or 0) > UPLOAD_MAX:
        return _detail(name, 413, {"upload": _("Files up to %(mb)s MB can be uploaded here.")
                                    % {"mb": UPLOAD_MAX // (1024 * 1024)}})
    filename = f.filename.replace("\\", "/").rsplit("/", 1)[-1]
    key = prefix + filename
    try:
        rds.put_object(name, key, f.stream, f.mimetype or "application/octet-stream")   # streamed, not read whole
    except rds.APIError as e:
        if e.not_found:
            abort(404)
        return _detail(name, 422, {"upload": str(e)})
    return redirect(_back(name, prefix), code=303)


@bp.get("/buckets/<name>/objects/<path:key>")
def download(name, key):
    if not rds.get_bucket(name):   # openrds-managed too: a bucket the caller can see
        abort(404)
    try:
        chunks, ctype = rds.stream_object(name, key)
    except rds.APIError as e:
        if e.not_found:
            abort(404)
        raise
    filename = key.rsplit("/", 1)[-1]
    return Response(stream_with_context(chunks), mimetype=ctype, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}", "Cache-Control": "no-store"})


@bp.post("/buckets/<name>/objects/<path:key>/delete")
def delete_object(name, key):
    _read_only(name)
    prefix = _prefix(key.rsplit("/", 1)[0]) if "/" in key else ""
    try:
        rds.delete_object(name, key)
    except rds.APIError as e:
        if e.not_found:
            abort(404)
        return _detail(name, 409, {"upload": str(e)})
    return redirect(_back(name, prefix), code=303)
