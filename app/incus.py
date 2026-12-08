"""The sign-in check behind Tools -> Incus Console. nginx asks `auth_request /internal/incus-auth` before it lets a
request through to /incus/ (incus-console, a separate app); a 204 lets it through, with the OpenRDS user's name in
X-OpenRDS-User, which incus-console trusts. Only an OpenRDS administrator passes. nginx 404s /internal/ from outside.

The page is in auth.OPEN_ENDPOINTS: the login gate still rechecks the session's role first, but doesn't redirect,
because nginx needs a plain 401 here."""
from flask import Blueprint, Response, g

from .auth import is_admin, logins_required

bp = Blueprint("incus", __name__)


@bp.get("/internal/incus-auth")
def auth():
    if not logins_required():
        return Response(status=204, headers={"X-OpenRDS-User": "admin"})
    if not g.get("user"):
        return Response(status=401)
    if not is_admin():
        return Response(status=403)
    return Response(status=204, headers={"X-OpenRDS-User": g.user})
