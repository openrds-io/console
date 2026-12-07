"""Our pages on Oracle's and Microsoft's terms: what New database's "I accept" means, in our words, with a link to read
more. Open without signing in."""
from flask import Blueprint, render_template

bp = Blueprint("terms", __name__)

# Where each page sends readers for more (the user's choice, 2026-12-07): Oracle's page on Oracle Database Free, and
# Wikipedia's on SQL Server Express. openrds-api's catalog keeps the license texts' own addresses for its messages.
ORACLE_TERMS_URL = "https://www.oracle.com/database/free/"
SQLSERVER_TERMS_URL = "https://en.wikipedia.org/wiki/SQL_Server_Express"


@bp.get("/terms/oracle")
def oracle():
    return render_template("terms/oracle.html", official=ORACLE_TERMS_URL)


@bp.get("/terms/sqlserver")
def sqlserver():
    return render_template("terms/sqlserver.html", official=SQLSERVER_TERMS_URL)
