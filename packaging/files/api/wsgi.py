"""openrds-api under gunicorn (openrds-api.service): the API and, in the same process, the job worker, as
`openrds-api server` runs them. Settings come from OPENRDS_CONFIG; gunicorn.conf.py stops the worker cleanly."""
import logging
import os

from openrds import api
from openrds.config import load_config

logging.basicConfig(level=os.environ.get("OPENRDS_LOG_LEVEL", "INFO"),
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")

app = api.create_app(load_config(os.environ.get("OPENRDS_CONFIG", "/etc/openrds/openrds.yaml")))
