"""Secrets -> SSH keys: the pages for /v1/secrets/ssh-keys. Nothing here is recorded in Console Activity."""
from flask import Blueprint, abort, redirect, render_template, request, url_for

from . import auth, rds
from .i18n import N_, _

bp = Blueprint("sshkeys", __name__, url_prefix="/secrets")


NAME_HELP = N_("1–63 characters: letters, numbers, dots, hyphens or underscores.")


def _ctx(**extra):
    return {"can_generate": True, "name_help": _(NAME_HELP), **extra}


def _field(e):
    """Which form field an API error belongs to."""
    if e.mentions(["ssh_key_name"], ["SSHKeyAlreadyExists", "RDS-5003"]):
        return "name"
    if e.mentions(["description"]):
        return "description"
    if e.mentions(["public_key"], ["InvalidParameterValue", "MissingParameter"]):
        return "public_key"
    return "page"


@bp.get("/ssh-keys")
def index():
    rows, api_error = [], None
    try:
        rows = rds.ssh_keys() if auth.logged_in() else []               # logged out: the empty list
    except rds.APIError as e:
        api_error = str(e)
    return render_template("sshkeys/list.html", rows=rows, api_error=api_error)


@bp.get("/ssh-keys/new")
def new():
    return render_template("sshkeys/new.html", **_ctx(form={"mode": "generate"}, errors={}))


@bp.post("/ssh-keys")
def create():
    f = request.form
    mode = f.get("mode", "generate")
    if mode not in ("generate", "import"):
        mode = "import"
    name = f.get("name", "").strip()
    description = (f.get("description") or "").strip()
    private = None
    try:
        if mode == "generate":     # openrds-api makes the pair and returns the private key this once
            k, private = rds.generate_ssh_key(name, description)
        else:
            k = rds.import_ssh_key(name, f.get("public_key", ""), description)
    except rds.APIError as e:
        return render_template("sshkeys/new.html", **_ctx(form=dict(f, mode=mode), errors={_field(e): e.field_message()})), 422
    if private:
        # Rendered directly (no redirect) so the private key never appears in a URL or history entry.
        return render_template("sshkeys/created.html", k=k, private=private), 201, {"Cache-Control": "no-store"}
    return redirect(url_for("sshkeys.detail", name=k["name"]), code=303)


@bp.get("/ssh-keys/<name>")
def detail(name):
    return _render(name)


def _render(name, errors=None, status=200, form=None):
    k = rds.get_ssh_key(name)
    if not k:
        abort(404)
    page = render_template("sshkeys/detail.html", k=k, confirm=request.args.get("confirm") == "delete",
                           errors=errors or {}, form=form or {}, **_ctx())
    return page, status


@bp.post("/ssh-keys/<name>")
def update(name):
    f = request.form
    try:
        rds.modify_ssh_key(name, (f.get("description") or "").strip())
    except rds.APIError as e:
        if e.not_found:
            abort(404)
        return _render(name, {"description": e.field_message()}, 422, f)
    return redirect(url_for("sshkeys.detail", name=name), code=303)


@bp.post("/ssh-keys/<name>/delete")
def delete(name):
    try:
        rds.delete_ssh_key(name)
    except rds.APIError as e:
        if e.not_found:
            abort(404)
        return _render(name, {"delete": str(e)}, 409)
    return redirect(url_for("sshkeys.index"), code=303)
