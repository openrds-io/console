import logging
import os

from flask import Flask


def create_app(test_config=None, instance_path=None):
    app = Flask(__name__, instance_relative_config=True, instance_path=instance_path)
    app.config.from_mapping(
        ACCENT="#1F5BD8",          # accent colour: #1F5BD8 | #0F766E | #7C3AED | #C2410C
        PRODUCT_NAME="OpenRDS",
        # The openrds-api REST API (see rds.py): every database and container page goes through it.
        OPENRDS_ENDPOINT=os.environ.get("OPENRDS_ENDPOINT") or "http://127.0.0.1:8080",
        OPENRDS_TOKEN=os.environ.get("OPENRDS_TOKEN", ""),
        # The API's docs page (Swagger UI, served by openrds-api at /docs/), linked from Account > Personal tokens.
        # Set it when browsers reach the API at another address than the console does; "" hides the link.
        OPENRDS_DOCS_URL=os.environ.get("OPENRDS_DOCS_URL"),
        GOOGLE_CLIENT_ID=os.environ.get("GOOGLE_CLIENT_ID", ""),          # Continue with Google: both set, or neither
        GOOGLE_CLIENT_SECRET=os.environ.get("GOOGLE_CLIENT_SECRET", ""),
        OPENRDS_TIMEOUT=float(os.environ.get("OPENRDS_TIMEOUT", "8")),   # health probes take up to ~5 s per location
        # True (the default): log in to see anything past home (see auth.py). False: no logins, every page open.
        REQUIRE_LOGINS=os.environ.get("REQUIRE_LOGINS", "true").lower() not in ("0", "false", "no"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",            # with the Origin check in auth.py: no cross-site form posts
        PERMANENT_SESSION_LIFETIME=12 * 3600,     # a login lasts 12 hours
        LANGUAGE="en",             # the console's language, set by the installer (see i18n.py)
        # True behind NGINX (or another proxy) serving HTTPS: trust its X-Forwarded-* headers, cookies over HTTPS only.
        BEHIND_PROXY=os.environ.get("BEHIND_PROXY", "false").lower() in ("1", "true", "yes"),
        # The website's address (www-html, a separate project), e.g. https://openrds.io: the sign-in pages link to it
        # and to its Terms and Privacy pages, and / sends signed-out visitors there. "" : no website.
        SITE_URL=os.environ.get("SITE_URL", ""),
        # Parts of the console this install shows or leaves out (features.py): "secrets=on,two-factor=off", "all=on".
        FEATURE_FLAGS=os.environ.get("FEATURE_FLAGS", ""),
    )
    if test_config:
        app.config.update(test_config)
    else:
        app.config.from_pyfile("config.py", silent=True)    # instance/config.py, e.g. REQUIRE_LOGINS = False
    site = (app.config["SITE_URL"] or "").rstrip("/")
    if site and not site.startswith(("http://", "https://")):
        logging.getLogger("openrds-web").warning(
            "SITE_URL = %r is ignored: it must start with http:// or https://", site)
        site = ""
    app.config["SITE_URL"] = site
    if app.config["OPENRDS_DOCS_URL"] is None:
        app.config["OPENRDS_DOCS_URL"] = app.config["OPENRDS_ENDPOINT"].rstrip("/") + "/docs/"
    if app.config["BEHIND_PROXY"]:
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)   # one proxy in front: its headers
        app.config["SESSION_COOKIE_SECURE"] = True
    if not app.config.get("SECRET_KEY"):
        from .auth import secret_key
        app.config["SECRET_KEY"] = secret_key(app.instance_path)
    # No database here: everything is openrds-api's, through its API; a session's own state is in its cookie.

    from . import about, auth, backups, containers, features, i18n, incus, rds, routes, sshkeys, terms, usage, users
    from . import storage
    i18n.init(app)
    features.init(app)   # before the others: a page whose flag is off is not found, logged in or not
    app.jinja_env.globals["daily_retention_days"] = rds.DAILY_RETENTION_DAYS   # the create forms' Daily backup
    app.register_blueprint(auth.bp)
    app.register_blueprint(routes.bp)
    app.register_blueprint(sshkeys.bp)
    app.register_blueprint(containers.bp)
    app.register_blueprint(storage.bp)
    app.register_blueprint(backups.bp)
    app.register_blueprint(users.bp)
    app.register_blueprint(usage.bp)
    app.register_blueprint(terms.bp)
    app.register_blueprint(about.bp)
    app.register_blueprint(incus.bp)
    app.register_blueprint(i18n.bp)
    return app
