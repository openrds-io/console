"""The console blueprint ("console"): shared template filters and globals. Its pages live in one module per area,
imported at the bottom so their routes register on this blueprint (endpoint names stay console.*)."""
from datetime import timedelta

from flask import Blueprint, abort, current_app, redirect, request, session
from markupsafe import Markup, escape

from . import clock
from .i18n import N_, _

bp = Blueprint("console", __name__)


def _local(dt, style, text):
    """A <time> that app.js rewrites in the browser's time zone; `text` (UTC) shows until it does."""
    return Markup(f'<time datetime="{dt.isoformat(timespec="seconds")}Z" data-local="{style}">{escape(text)}</time>')


@bp.app_template_filter("when")
def when(dt):
    return _local(dt, "when", _when(dt))


@bp.app_template_filter("full")
def full(dt):
    """The whole timestamp, to the second, whatever its age: for logs (the Action log's Time column)."""
    return _local(dt, "full", dt.strftime("%Y-%m-%d %H:%M:%S UTC"))


@bp.app_template_filter("ago")
def ago(dt):
    return _local(dt, "ago", _ago(dt))


@bp.app_template_filter("until")
def until(dt):
    """A moment ahead: now, in so many minutes, or the time (with its day when it isn't today)."""
    return _local(dt, "until", _until(dt))


@bp.app_template_filter("moment")
def moment(dt):
    """A day and a time, whether past or ahead: Nov 2, 03:05 (the test clock's pass)."""
    return _local(dt, "moment", f"{_(MONTHS[dt.month - 1])} {dt.day}, {dt.strftime('%H:%M UTC')}")


@bp.app_template_filter("gib")
def gib(n):
    """A storage size: GiB, or TB for whole thousands of GiB (1024 -> "1 TB")."""
    return f"{n // 1024} TB" if n >= 1024 and n % 1024 == 0 else f"{n} GiB"


@bp.app_template_filter("date")
def date(dt):
    """A day, with its year: for dates ahead, such as when a token expires."""
    return _local(dt, "date", f"{_(MONTHS[dt.month - 1])} {dt.day}, {dt.year}")


@bp.app_template_filter("day")
def day(dt):
    """A day as YYYY-MM-DD, in the browser's time zone: for the lists' Created column."""
    return _local(dt, "day", dt.strftime("%Y-%m-%d"))


MONTHS = [N_("Jan"), N_("Feb"), N_("Mar"), N_("Apr"), N_("May"), N_("Jun"), N_("Jul"), N_("Aug"), N_("Sep"),
          N_("Oct"), N_("Nov"), N_("Dec")]


def _when(dt):
    now = clock.now()
    if dt - now >= timedelta(minutes=1):   # ahead: a backup the test clock made
        return f"{_(MONTHS[dt.month - 1])} {dt.day}, {dt.strftime('%H:%M UTC')}"
    if now - dt < timedelta(minutes=1):
        return _("Just now")
    if dt.date() == now.date():
        return dt.strftime("%H:%M UTC")
    if dt.date() == (now - timedelta(days=1)).date():
        return _("Yesterday")
    return f"{_(MONTHS[dt.month - 1])} {dt.day}"


def _until(dt):
    secs = int((dt - clock.now()).total_seconds())
    if secs <= 0:
        return _("Now")
    if secs < 60:
        return _("In under a minute")
    if secs < 3600:
        return _("In %(n)s min") % {"n": secs // 60}
    hhmm = dt.strftime("%H:%M UTC")
    if dt.date() == clock.now().date():
        return hhmm
    if dt.date() == (clock.now() + timedelta(days=1)).date():
        return _("Tomorrow, %(time)s") % {"time": hhmm}
    return f"{_(MONTHS[dt.month - 1])} {dt.day}, {hhmm}"


def _ago(dt):
    secs = int((clock.now() - dt).total_seconds())
    if secs < 60:
        return _("Just now")
    if secs < 3600:
        return _("%(n)s min ago") % {"n": secs // 60}
    if secs < 86400:
        return _("%(n)s hr ago") % {"n": secs // 3600}
    return _when(dt)


@bp.post("/team")
def choose_team():
    """The header's team switcher: one of the user's teams, or "" for all of them; then back to the page."""
    from . import auth
    team = (request.form.get("team") or "").strip()
    if team and team not in auth.my_teams():
        abort(400)
    if team:
        session["team"] = team
    else:
        session.pop("team", None)
    return redirect(auth._safe_next(request.form.get("next")), code=303)


@bp.app_context_processor
def inject_globals():
    return {"accent": current_app.config["ACCENT"], "product": current_app.config["PRODUCT_NAME"],
            "site_url": (current_app.config.get("SITE_URL") or "").rstrip("/")}


# The areas' pages (they add their routes to `bp`).
from . import activity, control_plane, databases, home, parameter_groups, snapshots  # noqa: E402,F401
