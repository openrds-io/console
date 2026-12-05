# gunicorn's settings for openrds-api.service (wsgi.py beside this file is the app).
#
# One process: the job worker runs inside it (one per server, as `openrds-api server` runs it), and the
# metadata store can be a SQLite file. Threads carry the load: every open database terminal holds one for as
# long as it is open, as in the console.
bind = "127.0.0.1:8080"
workers = 1
worker_class = "gthread"
threads = 50
accesslog = "-"
# On stop, requests in flight get this long; open terminals are closed after it.
graceful_timeout = 10
# No runtime control socket (gunicorn 27 opens one by default): systemd starts and stops this server.
control_socket_disable = True


def worker_exit(server, worker):
    """A clean stop removes the job worker's record, so the console doesn't list it as not seen recently and
    another worker can take the periodic role at once. A job still running is picked up again once its lease
    ends."""
    app = getattr(worker, "wsgi", None)
    job_worker = app.config.get("OPENRDS_WORKER") if app is not None and hasattr(app, "config") else None
    if job_worker is not None:
        job_worker.stop(timeout=2)
