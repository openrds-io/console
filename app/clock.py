from datetime import datetime, timezone


def now():
    """Naive UTC 'now'. Tests monkeypatch this."""
    return datetime.now(timezone.utc).replace(tzinfo=None)
