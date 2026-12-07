"""Usage: a team's month of usage with its OpenRDS cost beside the same on AWS RDS. openrds-api prices everything
(GET /v1/usage); this only lays it out."""
from flask import Blueprint, abort, g, render_template, request, session

from . import auth, clock, rds
from .i18n import N_, _, ngettext

bp = Blueprint("usage", __name__)

METERS = {"compute": N_("Compute"), "storage": N_("Storage"), "public-ip": N_("Public IP address"),
          "data-out": N_("Data out"), "snapshot-storage": N_("Snapshot storage"),
          "backup-storage": N_("Backup storage"), "object-storage": N_("Object storage"),
          "incremental-snapshots": N_("Snapshots stored incrementally"),
          "free-backup-storage": N_("Free backup storage"), "data-out-tiers": N_("Free data out and volume tiers")}
KINDS = {"db-instance": N_("Database"), "system-container": N_("Machine"),
         "bucket": N_("Bucket"), "db-snapshot": N_("Snapshot"),
         "db-auto-snapshot": N_("Automated snapshot"), "sc-snapshot": N_("Machine snapshot"), "backup": N_("Backup")}
MISSING_SHOWN = 5
# The price plans an administrator can see every team under (the API checks the name), and the customer types, which
# pick a team's own plan.
PLANS = ("early-adopter", "reference", "standard", "aws-rds")
CUSTOMER_TYPES = {"early-adopter": N_("Early adopter"), "reference": N_("Reference"), "standard": N_("Standard")}


@bp.app_template_filter("money")
def money(x):
    """$1.85; a cost too small to show in cents, <$0.01; none, a dash."""
    if x is None:
        return "—"
    if 0 < abs(x) < 0.005:
        return "<$0.01" if x > 0 else "-<$0.01"
    return f"-${-x:,.2f}" if x < 0 else f"${x:,.2f}"


def saving_pct(pct):
    """A saving as a whole percent, rounded down so it never claims more than it is; None when there's none."""
    return int(pct) if pct is not None and int(pct) > 0 else None


def saving_label(pct):
    n = saving_pct(pct)
    return None if n is None else _("You save %(pct)d%%") % {"pct": n}


def amount(line):
    q = line["quantity"]
    if line["unit"] in ("hours", "IP-hours"):
        return ngettext("%(num)d hour", "%(num)d hours", int(q)) % {"num": int(q)}
    if line["unit"] == "GB":
        return _("%(q)s GB") % {"q": f"{q:,.2f}"}
    return _("%(q)s GiB-months") % {"q": f"{q:,.2f}"}


def layout(u):
    """The lines grouped by resource (team-wide ones last), each with its footnote number, and the footnotes."""
    notes, groups = {}, {}
    for line in u["lines"]:
        note = notes.setdefault(line["aws_method"], len(notes) + 1) if line.get("aws_method") else None
        key = line["resource"]
        groups.setdefault(key, {"resource": key, "kind": _(KINDS.get(line["kind"], line["kind"]))
                                if key is not None else None, "lines": []})
        groups[key]["lines"].append({**line, "what": _(METERS.get(line["meter"], line["meter"])),
                                     "amount": amount(line), "note": note})
    ordered = [g_ for k, g_ in groups.items() if k is not None] + ([groups[None]] if None in groups else [])
    return ordered, sorted(notes.items(), key=lambda kv: kv[1])


def _team():
    """The team to show: ?team=, else the one chosen in the header, else the user's own (logins off: the API's)."""
    if request.args.get("team"):
        return request.args["team"]
    if auth.chosen_team():
        return auth.chosen_team()
    return session.get("default_team") if g.get("user") else None


@bp.get("/usage")
def page():
    month = (request.args.get("month") or "").strip() or None
    try:
        u = rds.usage(_team(), month)
    except rds.APIError as e:
        if e.not_found:
            abort(404)
        return render_template("usage.html", u=None, error=str(e), month=month or "", groups=[], notes=[]), 422
    groups, notes = layout(u)
    # The picker offers the user's teams and the one shown (an administrator may be looking at any team), so Show
    # keeps that team; with nothing to pick, the form carries the team shown.
    picker = list(auth.my_teams())
    if picker and u["team"] not in picker:
        picker.append(u["team"])
    return render_template("usage.html", u=u, error=None, month=u["month"], groups=groups, notes=notes,
                           so_far=u["month"] == clock.now().strftime("%Y-%m"), missing_shown=MISSING_SHOWN,
                           picker=picker, saving=saving_label(u["totals"]["saving_pct"]),
                           unpriced=any(not x["priced"] for x in u["lines"]))


@bp.get("/usage/teams")
def teams():
    """Usage, all teams: every team's month in totals, under its own plan or the one picked. Administrators."""
    if not auth.is_admin():
        abort(403)
    month = (request.args.get("month") or "").strip() or None
    plan = request.args.get("plan") or None
    try:
        u = rds.team_usage(month, plan)
    except rds.APIError as e:
        return render_template("usage_teams.html", u=None, error=str(e), month=month or "", plan=plan,
                               plans=PLANS, types=CUSTOMER_TYPES), 422
    for t in u["teams"]:
        t["saving"] = saving_pct(t["saving_pct"])
    return render_template("usage_teams.html", u=u, error=None, month=u["month"], plan=plan, plans=PLANS,
                           types=CUSTOMER_TYPES, total=sum(t["cost"] for t in u["teams"]),
                           aws_total=sum(t["aws_cost"] for t in u["teams"]))
