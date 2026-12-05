"""The web console under gunicorn (openrds-ui.service). Settings come from /etc/openrds/ui.env."""
import os

from app import create_app

app = create_app(instance_path=os.environ.get("OPENRDS_UI_DATA", "/var/lib/openrds-ui"))
