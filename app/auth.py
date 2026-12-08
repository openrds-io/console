"""Sign-in: users are kept by openrds-api (its /v1/users and /v1/auth/*); the console keeps only Flask's signed
session cookie (who is logged in, and when that was last confirmed, or a sign-in's second step in progress). It has
no database of its own.

The sign-in page: Continue with Google, or an email and an OpenRDS password, then a second step (an authenticator
app, a text message or a recovery code) that is set up at the first sign-in. A user an administrator added by email
creates their password here, confirmed by an emailed link; Forgot password emails a reset link. `openrds login`
(the CLI) is approved on /cli/approve by the signed-in user.

Logged out, only the home page, the login page and the services' empty View all lists are open; everything else
redirects to the login page. REQUIRE_LOGINS = False turns logins off entirely (every page open, as before).
Add users on Tools -> Users, or with openrds-api's CLI: `openrds add-user NAME`."""
import logging
import os
import secrets
import time
from urllib.parse import urlsplit

from flask import Blueprint, abort, current_app, g, redirect, render_template, request, session, url_for
from markupsafe import Markup

from . import features, qr, rds
from .i18n import N_, _

log = logging.getLogger("openrds-web")
RECHECK_SECONDS = 60     # how often a session confirms its user still exists in openrds-api

bp = Blueprint("auth", __name__)

# Open without a login: the home page (and its card refresh), the View all lists (shown empty), logging in, files.
OPEN_ENDPOINTS = {"language.choose", "console.home", "console.services_partial", "console.databases", "containers.index",
                  "storage.index",
                  "sshkeys.index", "auth.login", "auth.login_with",
                  "auth.login_callback", "auth.login_password", "auth.login_create", "auth.verify_email",
                  "auth.choose_name", "auth.forgot_password", "auth.reset_password", "auth.second_step", "auth.setup_totp",
                  "auth.setup_sms", "incus.auth", "terms.oracle", "terms.sqlserver", "static"}
TRUSTED_COOKIE = "openrds_trusted"   # "Trust this browser": openrds-api's token for it, HttpOnly


def logins_required():
    return bool(current_app.config.get("REQUIRE_LOGINS", True))


def logged_in():
    """True when someone is logged in, or logins are off."""
    return not logins_required() or g.get("user") is not None


def is_admin():
    """An administrator is logged in, or logins are off. openrds-api checks it too."""
    return not logins_required() or (g.get("user") is not None and session.get("role") == "admin")


def secret_key(instance_path):
    """The session cookie's signing key: SECRET_KEY from the environment, else one kept in the instance folder."""
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    path = os.path.join(instance_path, "secret_key")
    log.warning(
        "SECRET_KEY isn't set: using %s. That's fine for one console process; with several, give them all the same "
        "SECRET_KEY (environment or instance/config.py) so a login works on every one.", path)
    if not os.path.exists(path):
        os.makedirs(instance_path, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_hex(32))
    with open(path) as f:
        return f.read().strip()


# ---------------------------------------------------------------- requests

@bp.before_app_request
def same_origin():
    """No forged form posts: a POST that says where it came from (Origin, else Referer) must come from this console.
    One that says nothing is let through: the session cookie is SameSite=Lax, so a cross-site post doesn't carry it."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return None
    src = request.headers.get("Origin") or request.headers.get("Referer")
    if src:
        u = urlsplit(src)
        if f"{u.scheme}://{u.netloc}" != f"{request.scheme}://{request.host}":
            log.warning("refused a %s to %s from %s", request.method, request.path, src)
            abort(403)
    return None


@bp.before_app_request
def require_login():
    g.user = session.get("user")
    if g.user and ("role" not in session or "teams" not in session
                   or time.time() - session.get("checked", 0) > RECHECK_SECONDS):
        try:
            u = rds.get_user(g.user)
        except rds.APIError:
            u = {"enabled": True, "role": session.get("role", "user")}   # openrds-api unreachable: check next time
        if u and u.get("enabled", True):
            session["checked"], session["role"] = int(time.time()), u.get("role", "user")
            _recheck_teams()
        else:                                         # the user was deleted or disabled
            session.clear()
            g.user = None
    if not logins_required() or g.user or request.endpoint in OPEN_ENDPOINTS:
        return None
    return redirect(url_for("auth.login", next=request.full_path if request.query_string else request.path))


def _recheck_teams():
    """The user's teams, from openrds-api, into the session (with the recheck of the user, and at sign-in); a chosen
    team they are no longer in is dropped: back to all their teams."""
    try:
        got = rds.my_teams()
    except rds.APIError:                          # openrds-api unreachable: keep what we had, check at the next recheck
        session.setdefault("teams", [])              # (not on every page: "teams" missing forces a recheck)
        return
    session["teams"], session["default_team"] = got["teams"], got["default_team"]
    if session.get("team") not in got["teams"]:
        session.pop("team", None)


def chosen_team():
    """The team chosen in the header, or None (all the user's teams)."""
    return session.get("team") if g.get("user") and session.get("team") in (session.get("teams") or ()) else None


def my_teams():
    return list(session.get("teams") or ()) if g.get("user") else []


def show_team():
    """Whether more than one team is in view, so lists show a team column: all of a user's teams, when they are in
    more than one; an administrator sees every team's resources."""
    return bool(g.get("user")) and chosen_team() is None and (len(my_teams()) > 1 or is_admin())


def ask_team():
    """Whether create forms ask for the team: all teams in view, and more than one the user may create in."""
    return chosen_team() is None and len(my_teams()) > 1


@bp.app_context_processor
def _user():
    return {"current_user": g.get("user"), "require_logins": logins_required(), "is_admin": is_admin(),
            "google_sign_in": provider_configured("google") and features.on("email-logins"), "my_teams": my_teams(), "chosen_team": chosen_team(),
            "show_team": show_team(), "ask_team": ask_team(), "default_team": session.get("default_team") if g.get("user") else None}


def _safe_next(target):
    """Only a path on this site (no scheme, no host, no //, no backslash: browsers read /\\ as //)."""
    if not target or not target.startswith("/") or target.startswith("//") or "\\" in target:
        return url_for("console.home")
    u = urlsplit(target)
    return target if not u.scheme and not u.netloc else url_for("console.home")


def _logged_in_as(user, nxt, got=None):
    """Signed in: the session names the user. `got` (openrds-api's answer) may carry a trusted browser's token, kept
    in its own cookie."""
    session.clear()
    session.permanent = True                  # PERMANENT_SESSION_LIFETIME: 12 hours
    session["user"], session["role"] = user["user_name"], user.get("role", "user")
    session["checked"] = int(time.time())
    g.user = user["user_name"]                # their teams, asked as them
    _recheck_teams()
    resp = redirect(_safe_next(nxt), code=303)
    _remember_browser(resp, got)
    return resp


def _remember_browser(resp, got):
    if got and got.get("trusted_device"):
        resp.set_cookie(TRUSTED_COOKIE, got["trusted_device"], max_age=30 * 86400, httponly=True, samesite="Lax",
                        secure=bool(current_app.config.get("SESSION_COOKIE_SECURE")))


LOCKED = N_("Too many failed attempts. Try again later, or ask an administrator to unlock your account.")
WRONG_PASSWORD = N_("Wrong email or password.")
WRONG_CODE = N_("That code isn't right. Try again.")
EXPIRED = N_("That took too long. Sign in again.")
PW_HELP = N_("8–128 characters.")


# ------------------------------------------------------------- Continue with Google
# What Authlib registers, the token openrds-api checks, and the message when it refuses the account.
PROVIDERS = {
    "google": {"label": N_("Continue with Google"), "token": "id_token", "refused": "RDS-5047",
               "register": {"server_metadata_url": "https://accounts.google.com/.well-known/openid-configuration",
                            "client_kwargs": {"scope": "openid email", "code_challenge_method": "S256"}},
               "message": N_("This Google account can't sign in here. Ask an administrator to add its email.")},
}


def provider_configured(name):
    """GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET both set."""
    p = name.upper()
    return bool(current_app.config.get(f"{p}_CLIENT_ID") and current_app.config.get(f"{p}_CLIENT_SECRET"))


def _client(name):
    """Authlib's client for Google (state, nonce and PKCE), registered once per app."""
    from authlib.integrations.flask_client import OAuth
    oauth = current_app.extensions.get("openrds_oauth")
    if oauth is None:
        oauth = current_app.extensions["openrds_oauth"] = OAuth(current_app)
    if oauth.create_client(name) is None:
        p = name.upper()
        oauth.register(name, client_id=current_app.config[f"{p}_CLIENT_ID"],
                       client_secret=current_app.config[f"{p}_CLIENT_SECRET"], **PROVIDERS[name]["register"])
    return oauth.create_client(name)


def _page(step, status=200, **kw):
    """The sign-in page at `step`: start (Google, or an email), password, create, choose_name, sent, forgot,
    forgot_sent, reset."""
    kw.setdefault("next", request.values.get("next", ""))
    kw.setdefault("email", "")
    kw.setdefault("mode", request.values.get("mode", ""))   # "login": a returning user (the website's Log in button)
    kw.setdefault("error", None)
    kw.setdefault("sign_up", False)        # the create step asks for a username too (self sign-up)
    kw.setdefault("user_name", "")
    kw.setdefault("name_error", None)      # under the Username field
    return render_template("login.html", step=step, pw_help=_(PW_HELP), **kw), status


@bp.get("/login/<any(google):provider>")
def login_with(provider):
    if not provider_configured(provider):
        abort(404)
    session["login_next"] = request.args.get("next", "")
    return _client(provider).authorize_redirect(url_for("auth.login_callback", provider=provider, _external=True))


@bp.get("/login/<any(google):provider>/callback")
def login_callback(provider):
    """Google sends the browser back here. Authlib checks the state and gets the token; openrds-api checks the token
    itself and finds the user by the Google account."""
    if not provider_configured(provider):
        abort(404)
    p, nxt = PROVIDERS[provider], session.pop("login_next", "")
    try:
        token = _client(provider).authorize_access_token()
    except Exception as e:  # noqa: BLE001 - cancelled there, a stale or forged callback, the provider unreachable
        log.warning("%s login didn't complete: %s", provider, e)
        return _page("start", 400, error=_("Signing in didn't complete. Try again."), next=nxt)
    try:
        got = rds.external_login(provider, token.get(p["token"], ""), request.remote_addr)
    except rds.APIError as e:
        error = _(LOCKED) if e.message_code == "RDS-5045" else _(p["message"]) if e.message_code == p["refused"] \
            else str(e)
        return _page("start", 401 if e.status == 401 else 502, error=error, next=nxt)
    if "choose_name" in got:   # signing up: no account until they choose a username
        return _choose_name(got, nxt, "google")
    return _logged_in_as(got["user"], nxt)


def _choose_name(got, nxt, method):
    session["sign_up"] = {"token": got["choose_name"], "email": got["email"], "suggested": got.get("suggested") or "",
                          "next": nxt, "method": method}
    return redirect(url_for("auth.choose_name"), code=303)


SIGN_UP_EXPIRED = N_("This sign-up has expired. Start again.")


@bp.route("/login/choose-name", methods=["GET", "POST"])
def choose_name():
    """Signing up: the username, after Google, or when the one chosen with a confirmed email was taken meanwhile."""
    s = session.get("sign_up")
    if not s:
        return redirect(url_for("auth.login"), code=303)
    name = (request.form.get("user_name") or "").strip() if request.method == "POST" else s["suggested"]
    if request.method == "GET":
        return _page("choose_name", email=s["email"], user_name=name, next=s["next"])
    try:
        got = rds.complete_sign_up(s["token"], name, request.remote_addr)
    except rds.APIError as e:
        if e.message_code in ("RDS-5063", "RDS-5087"):
            session.pop("sign_up", None)
            return _page("start", 400, error=_(SIGN_UP_EXPIRED), next=s["next"])
        return _page("choose_name", 422 if e.message_code in NAME_ERRORS or e.status == 400 else 502, email=s["email"],
                     user_name=name, name_error=str(e), next=s["next"])
    session.pop("sign_up", None)
    if "user" in got:
        return _logged_in_as(got["user"], s["next"])
    return _page("password", email=got.get("email") or got["user_name"], next=s["next"],
                 notice=_("Your email is confirmed. Sign in with your new password."))


@bp.route("/login", methods=["GET", "POST"])
def login():
    """Step 1: Continue with Google, or an email. A form with a password too (a password manager filling both, or
    a user name) goes straight to the password step."""
    if request.method == "GET":
        return _page("start")
    if request.form.get("password"):
        return login_password()
    email = (request.form.get("email") or request.form.get("username") or "").strip()
    by_email = features.on("email-logins")   # off: a username and its password, no account made from here
    if not email:
        return _page("start", 422, error=_("Enter your email.") if by_email else _("Enter your username."))
    try:
        got = rds.email_start(email) if by_email and "@" in email else {"next": "password"}
    except rds.APIError as e:
        return _page("start", 502, error=str(e), email=email)
    if got["next"] == "create":
        return _page("create", email=email, sign_up=bool(got.get("sign_up")))
    return _page("password", email=email)


@bp.post("/login/password")
def login_password():
    """Step 2: the password. Then signed in, or on to the second step (or setting one up)."""
    nxt = request.values.get("next", "")
    name = (request.form.get("email") or request.form.get("username") or "").strip()
    try:
        got = rds.check_login(name, request.form.get("password") or "", request.remote_addr,
                              request.cookies.get(TRUSTED_COOKIE)) if name else None
    except rds.APIError as e:
        if e.message_code == "RDS-5045":
            return _page("password", 401, error=_(LOCKED), email=name)
        return _page("password", 502, error=str(e), email=name)
    if not got:
        return _page("password", 401, error=_(WRONG_PASSWORD), email=name)
    if "user" in got:
        return _logged_in_as(got["user"], nxt)
    session["signin"] = {"challenge": got["challenge"], "two_step": got["two_step"], "next": nxt, "email": name}
    if got["two_step"]["setup_required"]:
        return redirect(url_for("auth.setup_totp"), code=303)
    first = got["two_step"]["methods"][0] if got["two_step"]["methods"] else "totp"
    return redirect(url_for("auth.second_step", method=first if first != "recovery" else "totp"), code=303)


def _signin():
    """The sign-in in progress (from the password step), or None."""
    return session.get("signin")


def _expired():
    session.pop("signin", None)
    return _page("start", 401, error=_(EXPIRED))


@bp.route("/login/2fa", methods=["GET", "POST"])
def second_step():
    """Step 3: the code from the authenticator app (totp), a text (sms) or a recovery code."""
    s = _signin()
    if not s:
        return redirect(url_for("auth.login"), code=303)
    two = s["two_step"]
    method = request.values.get("method", "totp")
    if method not in ("totp", "sms", "recovery") or (method != "recovery" and method not in two["methods"]):
        method = next((m for m in two["methods"] if m != "recovery"), "recovery")
    error, sent, status = None, False, 200
    if request.method == "POST" and request.form.get("action") == "send":
        try:
            rds.send_sign_in_text(s["challenge"])
            sent = True
        except rds.APIError as e:
            if e.message_code == "RDS-5061":
                return _expired()
            error, status = str(e), 429 if e.message_code in ("RDS-5067", "RDS-5068") else 502
    elif request.method == "POST":
        code = (request.form.get("code") or "").strip()
        try:
            got = rds.second_step(s["challenge"], method, code, request.form.get("trust") == "1", request.remote_addr)
        except rds.APIError as e:
            if e.message_code == "RDS-5061":
                return _expired()
            if e.message_code == "RDS-5045":
                session.pop("signin", None)
                return _page("start", 401, error=_(LOCKED))
            error, status = (_(WRONG_CODE) if e.message_code == "RDS-5062" else str(e)), 401
        else:
            return _logged_in_as(got["user"], s.get("next"), got)
    return render_template("two_step.html", method=method, two=two, error=error, sent=sent), status


def _set_up(got, s):
    """A second step was set up during the sign-in: signed in, then the recovery codes (shown this once)."""
    resp = _logged_in_as(got["user"], s.get("next"), got)
    if got.get("recovery_codes"):
        page = render_template("recovery_codes.html", codes=got["recovery_codes"], next=_safe_next(s.get("next")))
        resp.set_data(page)
        resp.status_code = 200
        resp.headers.pop("Location", None)
        resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.route("/login/2fa/setup", methods=["GET", "POST"])
def setup_totp():
    """Setting up an authenticator app at the first sign-in: a QR code (and the key), then a code from it."""
    s = _signin()
    if not s:
        return redirect(url_for("auth.login"), code=303)
    error, status = None, 200
    if request.method == "POST":
        try:
            got = rds.totp_confirm((request.form.get("code") or "").strip(), s["challenge"],
                                   request.form.get("trust") == "1", request.remote_addr)
        except rds.APIError as e:
            if e.message_code == "RDS-5061":
                return _expired()
            error, status = (_(WRONG_CODE) if e.message_code == "RDS-5062" else str(e)), 401
        else:
            return _set_up(got, s)
    try:
        secret = rds.totp_setup(s["challenge"])
    except rds.APIError as e:
        if e.message_code == "RDS-5061":
            return _expired()
        return render_template("two_step_setup.html", kind="totp", two=s["two_step"], error=str(e), secret=None,
                               action=url_for("auth.setup_totp"), sms_url=url_for("auth.setup_sms")), 502
    return render_template("two_step_setup.html", kind="totp", two=s["two_step"], error=error, secret=secret,
                           qr=Markup(qr.svg(secret["otpauth_uri"])), action=url_for("auth.setup_totp"),
                           sms_url=url_for("auth.setup_sms")), status


@bp.route("/login/2fa/setup/sms", methods=["GET", "POST"])
def setup_sms():
    """Setting up text-message codes at the first sign-in: a mobile number, then the code we text to it."""
    s = _signin()
    if not s:
        return redirect(url_for("auth.login"), code=303)
    if "sms" not in s["two_step"]["setup_methods"]:
        return redirect(url_for("auth.setup_totp"), code=303)   # administrators use an app
    error, sent, phone, status = None, None, request.form.get("phone", ""), 200
    if request.method == "POST" and request.form.get("action") == "send":
        try:
            sent = rds.sms_setup(phone, s["challenge"])
        except rds.APIError as e:
            if e.message_code == "RDS-5061":
                return _expired()
            error, status = str(e), 422
    elif request.method == "POST":
        try:
            got = rds.sms_confirm((request.form.get("code") or "").strip(), s["challenge"],
                                  request.form.get("trust") == "1", request.remote_addr)
        except rds.APIError as e:
            if e.message_code == "RDS-5061":
                return _expired()
            error, sent, status = (_(WRONG_CODE) if e.message_code == "RDS-5062" else str(e)), {"phone_last4": ""}, 401
        else:
            return _set_up(got, s)
    return render_template("two_step_setup.html", kind="sms", two=s["two_step"], error=error, sent=sent, phone=phone,
                           action=url_for("auth.setup_sms"), app_url=url_for("auth.setup_totp")), status


@bp.post("/login/create")
def login_create():
    """A user an administrator added chooses a password; we email them a link to confirm the address."""
    email = (request.form.get("email") or "").strip()
    sign_up = "user_name" in request.form   # the create step asked for a username (self sign-up)
    name = (request.form.get("user_name") or "").strip() or None
    pw, again = request.form.get("password") or "", request.form.get("password2") or ""
    page = dict(email=email, sign_up=sign_up, user_name=name or "")
    if not 8 <= len(pw) <= 128:
        return _page("create", 422, error=_(PW_HELP), **page)
    if pw != again:
        return _page("create", 422, error=_("The two passwords don't match."), **page)
    try:
        rds.create_password(email, pw, name, request.remote_addr)
    except rds.APIError as e:
        if e.message_code in NAME_ERRORS:   # under the Username field, which the step shows from now on
            return _page("create", 422, name_error=str(e), **{**page, "sign_up": True})
        return _page("create", 422 if e.status == 400 else 502, error=str(e), **page)
    return _page("sent", email=email)


# openrds-api's refusals of a username: choose one, not valid, taken (by a user or a team)
NAME_ERRORS = {"RDS-5088", "RDS-5022", "RDS-5020", "RDS-5302", "RDS-5312"}


@bp.get("/verify-email")
def verify_email():
    """The emailed link: the email is confirmed and the password takes effect; then sign in."""
    try:
        got = rds.verify_email(request.args.get("token", ""))
    except rds.APIError:
        return _page("start", 400, error=_("This link has expired or was already used. Create your password again."))
    if "choose_name" in got:   # the username chosen was taken meanwhile: choose another
        return _choose_name(got, "", "email")
    return _page("password", email=got.get("email") or got["user_name"],
                 notice=_("Your email is confirmed. Sign in with your new password."))


@bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    email = (request.values.get("email") or "").strip()
    if request.method == "POST" and email:
        try:
            rds.forgot_password(email)
        except rds.APIError as e:
            return _page("forgot", 502, error=str(e), email=email)
        return _page("forgot_sent", email=email)
    return _page("forgot", email=email)


@bp.route("/reset-password", methods=["GET", "POST"])
def reset_password():
    token = request.values.get("token", "")
    if request.method == "POST":
        pw, again = request.form.get("password") or "", request.form.get("password2") or ""
        if not 8 <= len(pw) <= 128:
            return _page("reset", 422, error=_(PW_HELP), token=token)
        if pw != again:
            return _page("reset", 422, error=_("The two passwords don't match."), token=token)
        try:
            got = rds.reset_password(token, pw)
        except rds.APIError as e:
            if e.status == 401:
                return _page("forgot", 400, error=_("This link has expired or was already used. Ask for a new one."))
            return _page("reset", 422, error=str(e), token=token)
        return _page("password", email=got["user_name"], notice=_("Your password is changed. Sign in with it."))
    return _page("reset", token=token)


@bp.route("/cli/approve", methods=["GET", "POST"])
def cli_approve():
    """`openrds login`: the signed-in user checks the code matches their terminal, and approves or cancels."""
    code = (request.values.get("code") or "").strip().upper()
    if request.method == "POST":
        approve = request.form.get("action") == "approve"
        try:
            rds.device_approve(code, approve)
        except rds.APIError as e:
            return render_template("cli_approve.html", code=code, device=None, error=str(e)), 400
        return render_template("cli_approve.html", code=code, device=None, done="approved" if approve else "cancelled")
    device, error = None, None
    if code:
        try:
            device = rds.device_lookup(code)
        except rds.APIError as e:
            error = str(e)
    return render_template("cli_approve.html", code=code, device=device, error=error)


@bp.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("console.home"), code=303)
