"""Parameter groups: the list, create, a group's page (change, reset), delete."""
from flask import abort, redirect, render_template, request, url_for

from . import rds
from .routes import bp
from .i18n import _


# ---------------------------------------------------------------- parameter groups on the API (phase 3)

def _pg_list(error=None, status=200, form=None):
    try:
        groups = rds.parameter_groups()
        usage = {}
        for i in rds.list_instances():
            g = (i.get("db_parameter_group") or {}).get("name")
            usage.setdefault(g, []).append(i["name"])
        families = rds.engine_families()
    except rds.APIError as e:
        return render_template("parameter_groups.html", groups=[], usage={}, families=[], error=str(e), form={}), 502
    return render_template("parameter_groups.html", groups=groups, usage=usage, families=families, error=error,
                           form=form or {}), status


@bp.get("/parameter-groups")
def pg_list():
    return _pg_list()


@bp.post("/parameter-groups")
def pg_create():
    f = request.form
    name = f.get("name", "").strip().lower()
    try:
        rds.create_parameter_group(name, f.get("family", ""), f.get("description", "").strip())
    except rds.APIError as e:
        return _pg_list(str(e), 409 if not e.fields else 422, f)
    return redirect(url_for("console.pg_detail", name=name), code=303)


def _pg_page(name, error=None, status=200, notice=None):
    try:
        g = rds.get_parameter_group(name)
        if g is None:
            abort(404)
        params = rds.parameters(name)
        users = [i for i in rds.list_instances() if (i.get("db_parameter_group") or {}).get("name") == name]
    except rds.APIError as e:
        return render_template("instance_error.html", name=name, error=str(e)), 502
    confirm = request.args.get("confirm") if request.args.get("confirm") in ("delete", "reset") else None
    return render_template("parameter_group.html", g=g, params=params, users=users, error=error, notice=notice,
                           confirm=confirm, editable=not g.get("is_default")), status


@bp.get("/parameter-groups/<name>")
def pg_detail(name):
    return _pg_page(name)


@bp.post("/parameter-groups/<name>")
def pg_save(name):
    """Send only the values that changed: static ones wait for a reboot, dynamic ones apply now."""
    try:
        current = {p["parameter_name"]: p for p in rds.parameters(name)}
    except rds.APIError as e:
        return _pg_page(name, str(e), 502)
    changes = []
    for pname, p in current.items():
        new = request.form.get(f"p:{pname}")
        if new is None or not p.get("is_modifiable", True):
            continue
        new = new.strip()
        if new != str(p.get("parameter_value") or ""):
            changes.append({"parameter_name": pname, "parameter_value": new,
                            "apply_method": "pending-reboot" if p.get("apply_type") == "static" else "immediate"})
    if not changes:
        return _pg_page(name, notice=_("Nothing changed."))
    try:
        rds.set_parameters(name, changes)
    except rds.APIError as e:
        return _pg_page(name, str(e), 422)
    return redirect(url_for("console.pg_detail", name=name), code=303)


@bp.post("/parameter-groups/<name>/reset")
def pg_reset(name):
    one = request.form.get("parameter")
    try:
        rds.reset_parameters(name, [one] if one else None)
    except rds.APIError as e:
        return _pg_page(name, str(e), 409)
    return redirect(url_for("console.pg_detail", name=name), code=303)


@bp.post("/parameter-groups/<name>/delete")
def pg_delete(name):
    try:
        rds.delete_parameter_group(name)
    except rds.APIError as e:
        return _pg_page(name, str(e), 409)
    return redirect(url_for("console.pg_list"), code=303)
