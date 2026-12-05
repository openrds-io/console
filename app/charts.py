"""Small server-drawn SVG line charts for instance metrics (one series per chart, one y-axis, no JS)."""
from datetime import datetime, timezone

from .i18n import N_, _

W, H, PAD_TOP = 300, 72, 6     # viewBox size; the plot spans the full width

# The tiles, in reading order: (metric, title). Network in/out are separate charts, never two scales on one.
TILES = [("cpu_pct", N_("CPU")), ("mem_pct", N_("Memory")), ("connections", N_("Connections")),
         ("tps", N_("Transactions")), ("storage_pct", N_("Storage")), ("cache_hit_pct", N_("Cache hit ratio")),
         ("net_rx_kbps", N_("Network in")), ("net_tx_kbps", N_("Network out")), ("replica_lag_s", N_("Replica lag")),
         ]
PERCENT = {"cpu_pct", "mem_pct", "storage_pct", "cache_hit_pct"}


def _nice(v):
    """A round axis maximum at or above v (1, 2, 5 × 10ⁿ)."""
    if v <= 0:
        return 1
    mag = 10 ** len(str(int(v))) / 10 if v >= 1 else 1
    for m in (1, 2, 5, 10):
        if v <= m * mag:
            return m * mag
    return 10 * mag


def fmt(v, unit):
    if v is None:
        return "—"
    if unit == "%":
        return f"{v:.0f}%" if v >= 10 else f"{v:.1f}%"
    if unit == "MiB":
        if v >= 1024:
            return f"{v / 1024:.1f} GiB"
        return f"{v:.0f} MiB" if v >= 10 else f"{v:.1f} MiB"
    if unit == "kB/s":
        if v >= 1000:
            return f"{v / 1000:.1f} MB/s"
        return f"{v:.0f} kB/s" if v >= 10 else f"{v:.1f} kB/s"   # one decimal when small: a 0-1 scale's 0.5 isn't "0"
    if unit == "s":
        return f"{v:.1f} s"
    if unit == "/s":
        return f"{v:.0f}/s" if v >= 10 else f"{v:.1f}/s"
    return f"{v:.0f}" if abs(v) >= 10 or v == int(v) else f"{v:.1f}"


def _iso(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _hhmm(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%H:%M UTC")


def tile(metric, title, data, t0, t1, ceiling=None):
    """One chart: line + area paths, hover targets, latest value, axis max. None when there are no points."""
    if not data or not data.get("points"):
        return None
    pts, unit = data["points"], data.get("unit", "")
    top = 100 if metric in PERCENT else _nice(max(max(p["v"] for p in pts), ceiling or 0) * 1.1)
    span = max(t1 - t0, 1)

    def xy(p):
        x = (p["t"] - t0) / span * W
        y = H - (min(p["v"], top) / top) * (H - PAD_TOP)
        return round(x, 1), round(y, 1)

    coords = [xy(p) for p in pts]
    line = "M" + " L".join(f"{x},{y}" for x, y in coords)
    area = f"{line} L{coords[-1][0]},{H} L{coords[0][0]},{H} Z"
    step = W / max(len(pts), 1)
    hits = [{"x": round(max(0, x - step / 2), 1), "w": round(step, 1), "cx": x, "cy": y, "t": p["t"], "value": fmt(p["v"], unit),
             "label": f"{fmt(p['v'], unit)} at {_hhmm(p['t'])}"} for (x, y), p in zip(coords, pts)]
    # Value scale: 0, half and the top, as gridlines in the SVG and labels beside it (positions as % of height).
    ticks = [{"y": round(H - f * (H - PAD_TOP), 1), "pct": round((H - f * (H - PAD_TOP)) / H * 100, 2),
              "label": fmt(top * f, unit).replace(".0", "", 1) if (top * f) == int(top * f) else fmt(top * f, unit)}
             for f in (1, 0.5, 0)]
    return {"metric": metric, "title": title, "line": line, "area": area, "hits": hits, "ticks": ticks,
            "latest": fmt(pts[-1]["v"], unit), "top": fmt(top, unit), "unit": unit,
            "rows": [(_hhmm(p["t"]), fmt(p["v"], unit), _iso(p["t"])) for p in pts]}


def tiles(metrics, now):
    """All tiles that have data, from the API's metrics response."""
    import time
    secs = {"15m": 900, "1h": 3600, "3h": 10800}.get(metrics.get("period"), 900)
    t1 = int(now or time.time())
    t0 = t1 - secs
    m = metrics.get("metrics") or {}
    cap = None
    if m.get("max_connections", {}).get("points"):
        cap = m["max_connections"]["points"][-1]["v"]
    out = []
    for metric, title in TILES:
        t = tile(metric, _(title), m.get(metric), t0, t1)
        if t:
            if metric == "connections" and cap:
                t["note"] = _("of %(max)s max") % {"max": fmt(cap, "")}
            out.append(t)
    return out
