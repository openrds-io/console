"""What the console knows on its own: the home page's service cards (UI wording) and how it shows money.

Everything else (locations, engines and their facts, versions, classes, storage limits, sample prices) comes from the
openrds-api API.
"""

from .i18n import N_

HOURS_PER_MONTH = 730

# The home page's service cards; the route fills in live counts from the API.
SERVICES = [
    dict(key="db", name=N_("Managed Databases"), category="", tint="#EAF0FD",
         ink="#1F5BD8", desc=N_("Postgres, MariaDB, Oracle & SQL Svr"),
         count="", extra="", create_label=N_("Create database"), create_href="/databases/new", list_href="/databases"),
    dict(key="storage", name=N_("Object Storage"), category="", tint="#F1EDFD", ink="#6D28D9",
         desc=N_("S3 style buckets"),
         count="", extra="", create_label=N_("Create bucket"), create_href="/buckets/new", list_href="/buckets"),
    dict(key="compute", name=N_("Compute"), category="", tint="#EEF7EE", ink="#127A3E",
         desc=N_("General-purpose Linux machines"),
         count="", extra="", create_label=N_("Create machine"), create_href="/containers/new", list_href="/containers"),
    dict(key="secrets", name=N_("Secrets"), category=N_("SSH keys"), tint="#FFF4E5", ink="#B45309",
         desc=N_("SSH key pairs for your machines"),
         count="", extra="", create_label=N_("Create SSH key"), create_href="/secrets/ssh-keys/new", list_href="/secrets/ssh-keys"),
]

def money(n):
    return "${:,.2f}".format(n)
