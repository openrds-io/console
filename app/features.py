"""Feature flags: parts of the console an install leaves out. The console only:
openrds-api and the CLI keep every feature. A flag that is off takes its home card, its links and its wording away,
and its pages answer 404.

FEATURE_FLAGS sets them, in the environment or instance/config.py: "secrets=on,two-factor=off"; a name alone means on;
"all=on" (or "all=off") sets every flag, and later entries win."""
from flask import Blueprint, abort, current_app, request

bp = Blueprint("features", __name__)

# name: on unless FEATURE_FLAGS says otherwise. All off for private beta 1 but email-logins (its invited users),
# usage, object-storage and scheduled-backups.
FLAGS = {
    "object-storage": True,       # Object Storage
    "secrets": False,             # the Secrets home card (the SSH key pages stay: Compute needs them)
    "scheduled-backups": True,    # daily backups; Back up now stays
    "larger-instances": True,     # New database sizes above db.medium and storage above 50 GiB (off: those are
                                  # greyed out), and a database's Resize and Grow; on from 2026-12-07
    "private-databases": False,   # New database's LAN access can be turned off (off: it is on and stays on)
    "two-factor": False,          # My account's Two-factor authentication card and its pages
    "personal-tokens": False,     # My account's Personal tokens card
    "usage": True,                # Usage: a team's month beside the same on AWS RDS, every team's for administrators,
                                  # and a team's customer type on Teams (the point of the beta: showing the saving)
    "test-clock": False,          # Control Plane's test clock (dev and lab installs): runs the daily backup pass as
                                  # of another time; off from 2026-12-08, a footgun on a real install
    "email-logins": True,         # signing in by email (a password they create, Forgot password) and with Google;
                                  # off: a username and the password an administrator set, nothing else
}
CARDS = {   # catalog.SERVICES key: flag
    "storage": "object-storage",
    "secrets": "secrets",
}
# Pages that go with a flag: a whole blueprint, or single endpoints.
BLUEPRINTS = {
    "storage": "object-storage",
    "usage": "usage",
}
ENDPOINTS = {"backups.daily_backup": "scheduled-backups", "users.set_customer_type": "usage",
             "console.test_clock": "test-clock", "console.daily_backup_pass": "test-clock",
             "console.storage_activity": "object-storage",
             "users.account_totp": "two-factor", "users.account_sms": "two-factor",
             "users.account_remove": "two-factor", "users.account_recovery_codes": "two-factor",
             "users.account_tokens": "personal-tokens", "users.account_revoke": "personal-tokens",
             "auth.login_with": "email-logins", "auth.login_callback": "email-logins",
             "auth.login_create": "email-logins", "auth.verify_email": "email-logins",
             "auth.choose_name": "email-logins",
             "auth.forgot_password": "email-logins", "auth.reset_password": "email-logins"}
ON, OFF = ("on", "true", "yes", "1"), ("off", "false", "no", "0")


def parse(setting):
    """FEATURE_FLAGS as {flag: bool}, over the defaults. A dict is taken as it is. Raises ValueError on a name
    that isn't a flag or a value that isn't on/off."""
    flags = dict(FLAGS)
    if isinstance(setting, dict):
        entries = list(setting.items())
    else:
        entries = []
        for part in (setting or "").split(","):
            if part.strip():
                name, sep, value = part.partition("=")
                value = value.strip().lower() if sep else "on"
                if value not in ON + OFF:
                    raise ValueError(f"FEATURE_FLAGS: {part.strip()!r} must be =on or =off")
                entries.append((name.strip().lower(), value in ON))
    for name, value in entries:
        if name == "all":
            flags = dict.fromkeys(flags, bool(value))
        elif name in flags:
            flags[name] = bool(value)
        else:
            raise ValueError(f"FEATURE_FLAGS: {name!r} is not a feature flag. The flags: {', '.join(FLAGS)}, all")
    return flags


def init(app):
    app.config["FEATURES"] = parse(app.config.get("FEATURE_FLAGS"))
    app.jinja_env.globals["feature"] = on
    app.register_blueprint(bp)


def on(name):
    return current_app.config["FEATURES"][name]


def page_on(endpoint):
    """Whether the page at this endpoint is there: False while its flag is off."""
    flag = ENDPOINTS.get(endpoint) or BLUEPRINTS.get((endpoint or "").split(".")[0])
    return not flag or on(flag)


@bp.before_app_request
def _off_is_not_found():
    flag = ENDPOINTS.get(request.endpoint) or BLUEPRINTS.get(request.blueprint)
    if flag and not on(flag):
        abort(404)
