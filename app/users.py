"""Users, kept by openrds-api (/v1/users): Tools -> Users and Tools -> Action log for administrators, and My account
(your password, your second step, your personal tokens and your recent sign-ins) for everyone signed in."""
import re

from flask import Blueprint, abort, g, redirect, render_template, request, session, url_for
from markupsafe import Markup

from . import features, qr, rds
from .auth import is_admin
from .i18n import N_, _

bp = Blueprint("users", __name__)

NAME_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,19}$")   # openrds-api's rule: a Linux user name (names like root are kept back)
NAME_HELP = N_("Up to 20 characters: lowercase letters, numbers, _ or -, starting with a letter or _.")
PW_HELP = N_("8–128 characters.")
PAGE = 50


@bp.before_request
def administrators_only():
    if not (request.endpoint or "").startswith("users.account") and not is_admin():
        abort(403)


def _page(status=200, errors=None, form=None, confirm=None, edit=None):
    rows, api_error = [], None
    try:
        rows = rds.users()
    except rds.APIError as e:
        api_error = str(e)
    return render_template("users.html", rows=rows, api_error=api_error, errors=errors or {}, form=form or {},
                           confirm=confirm, edit=edit, me=g.get("user"), name_help=_(NAME_HELP), pw_help=_(PW_HELP)), status


def _passwords(f, prefix="", optional=False):
    """(password or None, error): the two fields must match; empty is fine when `optional`."""
    pw, again = f.get(prefix + "password", ""), f.get(prefix + "password2", "")
    if optional and not pw and not again:
        return None, None
    if not 8 <= len(pw) <= 128:
        return None, _(PW_HELP)
    if pw != again:
        return None, _("The two passwords don't match.")
    return pw, None


@bp.get("/users")
def index():
    confirm = request.args.get("confirm_delete")
    return _page(confirm=confirm if confirm and confirm != g.get("user") else None, edit=request.args.get("edit"))


@bp.post("/users")
def create():
    f = request.form
    name, email = (f.get("name") or "").strip(), (f.get("email") or "").strip()
    by_email = features.on("email-logins")
    if not NAME_RE.match(name):
        return _page(422, {"name": _(NAME_HELP)}, f)
    if by_email:   # invited by email: they sign in with Google, or a password they create and confirm by link
        if not email:
            return _page(422, {"email": _("Enter their email: they sign in with it, by Google or a password they "
                                          "create.")}, f)
        pw = None
    else:          # a username and a password set here; no email to sign in by
        email = ""
        pw, err = _passwords(f)
        if err:
            return _page(422, {"password": err}, f)
    try:
        rds.create_user(name, pw, "admin" if f.get("role") == "admin" else "user", email)
    except rds.APIError as e:
        field = "email" if e.mentions(["email"], ["RDS-5025", "RDS-5030", "RDS-5026"]) else \
            "name" if e.code in ("UserAlreadyExists", "InvalidParameterValue") else "page"
        return _page(422, {field: str(e)}, f)
    return redirect(url_for("users.index"), code=303)


@bp.post("/users/<name>")
def change(name):
    """The edit row: role, email, enabled and (email logins off) an optional new password; only what changed is
    sent. With email logins on, nobody sets another's password: Forgot password is the way."""
    try:
        u = rds.get_user(name)
    except rds.APIError as e:
        return _page(409, {"page": str(e)})
    if u is None:
        abort(404)
    f = request.form
    pw, err = (None, None) if features.on("email-logins") else _passwords(f, "new_", optional=True)
    if err:
        return _page(422, {"edit": err}, edit=name)
    wanted = {"role": "admin" if f.get("role") == "admin" else "user", "email": (f.get("email") or "").strip().lower(),
              "enabled": f.get("enabled") == "1" or name == g.get("user")}   # you can't disable yourself here
    now = {"role": u.get("role", "user"), "email": u.get("email") or "", "enabled": u.get("enabled", True)}
    changes = {k: v for k, v in wanted.items() if v != now[k]}
    if pw:
        changes["password"] = pw
    if changes:
        try:
            rds.modify_user(name, **changes)
        except rds.APIError as e:
            return _page(422, {"edit": str(e)}, edit=name)
        if name == g.get("user"):
            session.pop("role", None)   # your own role changed: the next request reads it again
    return redirect(url_for("users.index"), code=303)


@bp.post("/users/<name>/unlock")
def unlock(name):
    try:
        rds.unlock_user(name)
    except rds.APIError as e:
        if e.not_found:
            abort(404)
        return _page(409, {"page": str(e)})
    return redirect(url_for("users.index"), code=303)


@bp.post("/users/<name>/delete")
def delete(name):
    if name == g.get("user"):
        return _page(409, {"page": _("You can't delete the user you're logged in as.")})
    try:
        rds.delete_user(name)
    except rds.APIError as e:
        if e.not_found:
            abort(404)
        return _page(409, {"page": str(e)})
    return redirect(url_for("users.index"), code=303)


# Tools -> Action log: its kinds, as the filter offers them.
KINDS = (("auth", N_("Sign-ins")), ("cluster", N_("Databases")), ("container", N_("Machines")),
         ("bucket", N_("Buckets")), ("user", N_("Users")), ("snapshot", N_("Snapshots")),
         ("pgadmin", N_("pgAdmin")),
         )


# The action log's columns, each sortable by its header: openrds-api's sort name, header. The sort runs in
# openrds-api, over the whole log, not just the page shown.
LOG_COLUMNS = (("time", N_("Time")), ("actor", N_("Who")), ("action", N_("What")), ("ok", N_("Result")),
               ("ip", N_("IP address")), ("place", N_("Place")))


@bp.get("/action-log")
def action_log():
    """Everything people did, newest first: sign-ins (and their second step) and changes; who, whether it worked
    and why not, and for sign-ins how and where from."""
    kind = request.args.get("kind") or ""
    kind = kind if kind in dict(KINDS) else ""
    failed, user = request.args.get("failed") == "1", (request.args.get("user") or "").strip()
    page = max(1, request.args.get("page", 1, type=int))
    sort = request.args.get("sort") if request.args.get("sort") in dict(LOG_COLUMNS) else "time"
    desc = request.args.get("dir", "desc" if sort == "time" else "asc") != "asc"   # newest first unless asked
    rows, total, api_error = [], 0, None
    try:
        rows, total = rds.action_log([kind] if kind else None, user or None, failed, PAGE, (page - 1) * PAGE,
                                     sort=None if (sort, desc) == ("time", True) else sort, desc=desc)
    except rds.APIError as e:
        api_error = str(e)
    return render_template("action_log.html", rows=rows, total=total, page=page, pages=max(1, -(-total // PAGE)),
                           failed=failed, user=user, kind=kind, kinds=[(k, _(v)) for k, v in KINDS],
                           api_error=api_error, sort=sort, desc=desc,
                           columns=[(k, _(label)) for k, label in LOG_COLUMNS])


@bp.post("/users/<name>/reset-two-step")
def reset_two_step(name):
    """A lost phone: the user's authenticator app and text messages go; they set one up again at the next
    sign-in."""
    try:
        u = rds.get_user(name)
        if u is None:
            abort(404)
        for method in ("totp", "sms"):
            if (u.get("two_step") or {}).get(method):
                rds.remove_second_step(name, method)
    except rds.APIError as e:
        return _page(409, {"page": str(e)})
    return redirect(url_for("users.index"), code=303)


TOKEN_DAYS = (30, 90, 365)


def _me():
    me = g.get("user")
    if not me:
        abort(404)   # logins are off: there's no account
    return me


def _account(me, status=200, errors=None, done=False, token_form=None, new_token=None, confirm=None, notice=None):
    rows, user, tokens, api_error = [], None, [], None
    try:
        user = rds.get_user(me)
        rows, _total = rds.sign_in_attempts(me, limit=10)
        tokens = rds.tokens()
    except rds.APIError as e:
        api_error = str(e)
    confirm = next((t for t in tokens if t["token_id"] == confirm), None)
    headers = {"Cache-Control": "no-store"} if new_token else {}
    return render_template("account.html", me=me, user=user or {}, errors=errors or {}, done=done, rows=rows,
                           tokens=tokens, token_days=TOKEN_DAYS, token_form=token_form or {}, new_token=new_token,
                           confirm=confirm, api_error=api_error, notice=notice), status, headers


@bp.post("/account/tokens")
def account_tokens():
    """A new personal token, shown on this one page (never in a URL or a redirect)."""
    me, f = _me(), request.form
    name = (f.get("token_name") or "").strip()
    days = int(f["days"]) if f.get("days", "").isdigit() and int(f["days"]) in TOKEN_DAYS else 90
    if not 1 <= len(name) <= 64:
        return _account(me, 422, {"token_name": _("1–64 characters.")}, token_form=f)
    try:
        return _account(me, 201, new_token=rds.create_token(name, days))
    except rds.APIError as e:
        key = "token_name" if e.message_code == "RDS-5059" else "page"
        return _account(me, 422, {key: _("You already have a token with this name.") if key == "token_name"
                                  else str(e)}, token_form=f)


@bp.post("/account/tokens/<token_id>/revoke")
def account_revoke(token_id):
    me = _me()
    try:
        rds.delete_token(token_id)
    except rds.APIError as e:
        return _account(me, 422, {"page": str(e)})
    return redirect(url_for("users.account"), 303)


@bp.route("/account", methods=["GET", "POST"])
def account():
    """My account: your password, your second step, your personal tokens and your recent sign-ins."""
    me = _me()
    errors, done, status = {}, False, 200
    if request.method == "POST":
        pw, err = _passwords(request.form, "new_")
        if err:
            errors["new_password"], status = err, 422
        else:
            try:
                rds.set_user_password(me, pw)        # the current one isn't asked (2026-12-07)
                done = True
            except rds.APIError as e:
                errors["page"], status = str(e), 422
    return _account(me, status, errors, done, confirm=request.args.get("revoke"))


# -------------------------------------------- My account: your second step
def _two_step_of(me):
    u = rds.get_user(me) or {}
    admin = u.get("role") == "admin"
    return {"setup_methods": ["totp"] if admin else ["totp", "sms"],
            "totp_required": admin and bool(u.get("has_password")) and not (u.get("two_step") or {}).get("totp")}


@bp.route("/account/two-step/app", methods=["GET", "POST"])
def account_totp():
    """Adding (or replacing) your authenticator app: a QR code, then a code from it."""
    me, error, status = _me(), None, 200
    if request.method == "POST":
        try:
            got = rds.totp_confirm((request.form.get("code") or "").strip())
        except rds.APIError as e:
            error, status = (_("That code isn't right. Try again.") if e.message_code == "RDS-5062" else str(e)), 422
        else:
            return _codes_or_back(got, _("Your authenticator app is set up."))
    try:
        secret = rds.totp_setup()
    except rds.APIError as e:
        return _account(me, 502, {"page": str(e)})
    return render_template("two_step_setup.html", kind="totp", two=_two_step_of(me), error=error, secret=secret,
                           qr=Markup(qr.svg(secret["otpauth_uri"])), action=url_for("users.account_totp"),
                           sms_url=url_for("users.account_sms"), account=True), status


@bp.route("/account/two-step/text", methods=["GET", "POST"])
def account_sms():
    """Adding (or changing) the number for text-message codes."""
    me = _me()
    two = _two_step_of(me)
    if "sms" not in two["setup_methods"]:
        abort(403)   # administrators use an authenticator app
    error, sent, phone, status = None, None, request.form.get("phone", ""), 200
    if request.method == "POST" and request.form.get("action") == "send":
        try:
            sent = rds.sms_setup(phone)
        except rds.APIError as e:
            error, status = str(e), 422
    elif request.method == "POST":
        try:
            got = rds.sms_confirm((request.form.get("code") or "").strip())
        except rds.APIError as e:
            error, sent, status = (_("That code isn't right. Try again.") if e.message_code == "RDS-5062"
                                   else str(e)), {"phone_last4": ""}, 422
        else:
            return _codes_or_back(got, _("Text-message codes are set up."))
    return render_template("two_step_setup.html", kind="sms", two=two, error=error, sent=sent, phone=phone,
                           action=url_for("users.account_sms"), app_url=url_for("users.account_totp"),
                           account=True), status


def _codes_or_back(got, notice):
    if got.get("recovery_codes"):
        return render_template("recovery_codes.html", codes=got["recovery_codes"], next=url_for("users.account"),
                               account=True), \
            200, {"Cache-Control": "no-store"}
    return _account(_me(), notice=notice)


@bp.post("/account/two-step/<any(totp, sms):method>/remove")
def account_remove(method):
    me = _me()
    try:
        rds.remove_second_step(me, method)
    except rds.APIError as e:
        return _account(me, 422, {"two_step": str(e)})
    return redirect(url_for("users.account"), 303)


@bp.post("/account/recovery-codes")
def account_recovery_codes():
    me = _me()
    try:
        codes = rds.new_recovery_codes()
    except rds.APIError as e:
        return _account(me, 422, {"two_step": str(e)})
    return render_template("recovery_codes.html", codes=codes, next=url_for("users.account"), account=True), 200, \
        {"Cache-Control": "no-store"}


# ---------------------------------------------------------------- teams (Tools -> Teams, administrators)

def _teams_page(status=200, error=None, form=None):
    rows, users = [], []
    try:
        rows, users = rds.teams(), [u["user_name"] for u in rds.users()]
    except rds.APIError as e:
        error = error or str(e)
    from .usage import CUSTOMER_TYPES
    return render_template("teams.html", rows=rows, users=users, error=error, form=form or {},
                           customer_types=CUSTOMER_TYPES), status


def _team_change(fn):
    """A change from the Teams page, then the page again; openrds-api's refusal is shown on it."""
    try:
        fn()
    except rds.APIError as e:
        return _teams_page(422, str(e), request.form)
    from .auth import _recheck_teams
    _recheck_teams()                          # the administrator's own teams may have changed: the switcher at once
    return redirect(url_for("users.teams"), code=303)


@bp.get("/teams")
def teams():
    return _teams_page()


@bp.post("/teams")
def create_team():
    return _team_change(lambda: rds.create_team((request.form.get("team_name") or "").strip()))


@bp.post("/teams/<name>/delete")
def delete_team(name):
    return _team_change(lambda: rds.delete_team(name))


@bp.post("/teams/<name>/members")
def add_team_member(name):
    return _team_change(lambda: rds.add_team_member(name, (request.form.get("user_name") or "").strip()))


@bp.post("/teams/<name>/customer-type")
def set_customer_type(name):
    """A team's customer type, which picks its price plan (the usage flag)."""
    ctype = (request.form.get("customer_type") or "").strip()
    if not ctype:   # said here rather than as openrds-api's "isn't one of" with nothing in it
        return _teams_page(422, _("Choose a customer type."), request.form)
    return _team_change(lambda: rds.set_customer_type(name, ctype))


@bp.post("/teams/<name>/members/<user>/remove")
def remove_team_member(name, user):
    return _team_change(lambda: rds.remove_team_member(name, user))
