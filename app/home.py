"""The home page: the service cards and their refresh (part of the console blueprint, see routes.py)."""
from flask import current_app, redirect, render_template, url_for

from . import auth, features, rds
from .catalog import SERVICES
from .routes import bp
from .i18n import _, ngettext

REFRESH_SECONDS = 15   # how often the home page's service cards refresh


# ---------------------------------------------------------------- home

def _services():
    """The service cards with their live counts (logged out: no counts)."""
    texts = ("name", "category", "desc", "create_label")
    hidden = {key for key, flag in features.CARDS.items() if not features.on(flag)}
    shown = [s for s in SERVICES if s["key"] not in hidden]
    if not auth.logged_in():
        return [dict(s, count="", extra="", **{k: (_(s[k]) if s[k] else "") for k in texts}) for s in shown]

    def fetch(fn):
        try:
            return fn()
        except rds.APIError:
            return None
    calls = {"db": rds.list_instances, "compute": rds.list_containers, "secrets": rds.ssh_keys,
             "storage": lambda: rds.buckets(include_managed=True),
             }
    found = {k: fetch(fn) for k, fn in calls.items() if k not in hidden}   # no API calls for hidden cards
    counts = {"db": lambda n: ngettext("%(n)s instance", "%(n)s instances", n),
              "compute": lambda n: ngettext("%(n)s machine", "%(n)s machines", n),
              "storage": lambda n: ngettext("%(n)s bucket", "%(n)s buckets", n),
              "secrets": lambda n: ngettext("%(n)s key", "%(n)s keys", n)}
    out = []
    for s in shown:
        s = dict(s, **{k: (_(s[k]) if s[k] else "") for k in texts})
        rows = found.get(s["key"])
        if s["key"] in found:
            if rows is None:
                s["count"], s["extra"] = _("openrds-api unreachable"), ""
            else:
                n = len(rows)
                s["count"] = counts[s["key"]](n) % {"n": n}
                if s["key"] in WITH_AVAILABLE:
                    s["extra"] = _("%(n)s available") % {"n": sum(1 for i in rows if i["status"] == "available")}
        out.append(s)
    return out


# The cards whose services have an available status, counted under their count.
WITH_AVAILABLE = {"db", "compute",
                  }


@bp.get("/")
def home():
    """The service cards. Signed out, the front door is the website (SITE_URL), or the sign-in page without one."""
    if not auth.logged_in():
        return redirect(current_app.config.get("SITE_URL") or url_for("auth.login"))
    return render_template("home.html", services=_services(), grid_refresh=REFRESH_SECONDS)


@bp.get("/services")
def services_partial():
    """The cards again, for the home page's 15-second refresh of their counts."""
    return render_template("partials/services.html", services=_services())
