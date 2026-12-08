"""Tools -> About OpenRDS, for everyone signed in: a box like pgAdmin's About. Over the page (htmx fills the
#about-dialog in base.html), or a page of its own without JavaScript. Administrators also see where the console reaches
openrds-api, the server's software and the feature flags that are on, as pgAdmin shows its server's details to its
administrators only."""
import platform
import re
import sys

from flask import Blueprint, current_app, render_template, request, session

from . import features, i18n, rds
from .auth import is_admin
from .i18n import _

bp = Blueprint("about", __name__)
INCUS_CONSOLE_VERSION_FILE = "/opt/openrds/incus-console/app/version.py"   # config: INCUS_CONSOLE_VERSION_FILE

# Browsers, the most specific first: Edge and Opera say "Chrome" too, Chrome says "Safari".
_BROWSERS = [("Edge", r"Edg(?:e|A|iOS)?/([\d.]+)"), ("Opera", r"OPR/([\d.]+)"), ("Firefox", r"(?:Firefox|FxiOS)/([\d.]+)"),
             ("Chrome", r"(?:Chrome|CriOS)/([\d.]+)"), ("Safari", r"Version/([\d.]+).*Safari/")]
_SYSTEMS = [("iOS", r"iPhone|iPad|iPod"), ("Android", r"Android"), ("Windows", r"Windows"), ("macOS", r"Macintosh|Mac OS X"),
            ("ChromeOS", r"CrOS"), ("Linux", r"Linux|X11")]


def browser_of(ua: str) -> str:
    """"Firefox 140.0" from a User-Agent header; what it says, when it names no browser we know."""
    for name, pattern in _BROWSERS:
        m = re.search(pattern, ua or "")
        if m:
            return f"{name} {m.group(1)}"
    return ua or "—"


def system_of(ua: str) -> str:
    for name, pattern in _SYSTEMS:
        if re.search(pattern, ua or ""):
            return name
    return "—"


def incus_console_version():
    """The installed incus-console's version, or None: `__version__` read as text from its version.py (never imported)."""
    path = current_app.config.get("INCUS_CONSOLE_VERSION_FILE", INCUS_CONSOLE_VERSION_FILE)
    try:
        with open(path, encoding="utf-8") as f:
            m = re.search(r"""^__version__\s*=\s*['"]([^'"]+)['"]""", f.read(), re.M)
    except OSError:
        return None
    return m.group(1) if m else None


@bp.get("/about")
def about():
    try:
        version = rds._call(lambda c: c.describe_version())
    except rds.APIError:
        version = _("unknown (openrds-api can't be reached)")
    ua = request.headers.get("User-Agent", "")
    admin = is_admin()
    facts = {
        "version": version,
        "user": session.get("user") or "—",
        "role": _("Administrator") if admin else _("User"),
        "team": session.get("team") or session.get("default_team") or "—",
        "browser": browser_of(ua),
        "system": system_of(ua),
        "language": i18n.current_language(),
    }
    if admin:
        facts.update(endpoint=rds.endpoint(), server=f"{platform.system()} {platform.release()}",
                     python=platform.python_version() or sys.version.split()[0],
                     flags=", ".join(k for k, v in current_app.config["FEATURES"].items() if v) or "—")
        facts["incus_console"] = incus_console_version()
    if request.headers.get("HX-Request"):   # into base.html's dialog, over the page
        return render_template("partials/about_box.html", facts=facts, admin=admin, dialog=True)
    return render_template("about.html", facts=facts, admin=admin)
