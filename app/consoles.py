"""The browser consoles' websocket relay, shared by a machine's shell (Compute) and a database's SQL console.

The browser's xterm.js talks to this app, which relays frame for frame to an openrds-api console websocket (messages:
openrds-api's openrds/api/console.py), so the API token never reaches the browser. Problems reach the browser as
{"t": "e", "m": message}, since a browser can't read a failed handshake.
"""
import json
import threading
from urllib.parse import urlsplit

from flask import Response, abort, render_template, request, url_for

from . import rds


def ws_path(endpoint, **values):
    """url_for gives a websocket rule as an absolute ws:// URL; pages want the path (they pick ws: or wss: themselves)."""
    return urlsplit(url_for(endpoint, **values)).path


def page(**ctx):
    """The terminal page (templates/console.html)."""
    return render_template("console.html", **ctx)


def same_origin():
    """A browser always sends Origin on a websocket; refuse other sites' pages (cross-site websocket hijacking)."""
    origin = request.headers.get("Origin")
    return origin is None or urlsplit(origin).netloc == request.host


def relay(open_upstream):
    """Accept the browser's websocket and relay it to `open_upstream(cols, rows)` (an openrds-api console websocket,
    which openrds-api records in its activity). Returns the request's response."""
    from simple_websocket import ConnectionClosed, Server
    if not same_origin():
        abort(403)
    try:
        cols, rows = int(request.args.get("cols", 80)), int(request.args.get("rows", 24))
    except ValueError:
        cols, rows = 80, 24
    ws = Server.accept(request.environ)
    try:
        upstream = open_upstream(cols, rows)
    except rds.APIError as e:
        try:
            ws.send(json.dumps({"t": "e", "m": str(e)}))
            ws.close()
        except ConnectionClosed:
            pass
        return _done(ws)

    def down():   # openrds-api -> browser
        import websocket
        try:
            while True:
                opcode, data = upstream.recv_data()
                if opcode == websocket.ABNF.OPCODE_CLOSE:
                    break
                ws.send(data.decode() if opcode == websocket.ABNF.OPCODE_TEXT else bytes(data))
        except (websocket.WebSocketException, OSError, ConnectionClosed):
            pass
        finally:
            try:
                ws.close()
            except ConnectionClosed:
                pass

    t = threading.Thread(target=down, name="console-down", daemon=True)
    t.start()
    try:
        while True:   # browser -> openrds-api
            msg = ws.receive()
            if msg is None:
                continue
            if isinstance(msg, str):
                upstream.send(msg)
            else:
                upstream.send_binary(msg)
    except Exception:  # noqa: BLE001 - the browser left, or openrds-api did
        pass
    finally:
        try:
            upstream.close()
        except Exception:  # noqa: BLE001
            pass
        t.join(5)
    return _done(ws)


def _done(ws):
    """The response once a websocket is finished (the connection already belongs to it)."""
    class WebSocketResponse(Response):
        def __call__(self, *args, **kwargs):
            if ws.mode == "werkzeug":
                raise ConnectionError()   # tells Werkzeug the socket was taken over
            if ws.mode == "gunicorn":
                raise StopIteration()
            return []
    return WebSocketResponse()
