// The browser console: xterm.js on a websocket to /containers/<name>/console/ws, which this app
// relays to openrds-api. We send {"t":"i","d":keys} and {"t":"r","c":cols,"r":rows}; output arrives as binary
// frames, then {"t":"x"} when the shell ends, or {"t":"e","m":message} if it couldn't start.
(function () {
  var el = document.getElementById("term");
  if (!el || !window.Terminal) return;
  var state = document.getElementById("con-state"), again = document.getElementById("con-again");
  var term = new Terminal({ cursorBlink: true, fontFamily: '"JetBrains Mono", ui-monospace, monospace', fontSize: 14,
                            theme: { background: "#0B1220" }, scrollback: 5000 });
  var fit = new FitAddon.FitAddon();
  term.loadAddon(fit);
  term.open(el);
  fit.fit();
  var ws = null;

  function show(text, cls) { state.textContent = text; state.className = "badge " + cls; }
  function send(msg) { if (ws && ws.readyState === 1) ws.send(JSON.stringify(msg)); }

  function connect() {
    again.hidden = true;
    show(t("Connecting…"), "busy");
    var url = (location.protocol === "https:" ? "wss://" : "ws://") + location.host + el.dataset.ws +
              "?cols=" + term.cols + "&rows=" + term.rows;
    ws = new WebSocket(url);
    ws.binaryType = "arraybuffer";
    var ended = false;
    ws.onopen = function () { show(t("Connected"), "ok"); term.focus(); };
    ws.onmessage = function (e) {
      if (typeof e.data !== "string") { term.write(new Uint8Array(e.data)); return; }
      var m = {};
      try { m = JSON.parse(e.data); } catch (err) { return; }
      if (m.t === "x") { ended = true; show(t("Session ended"), "off"); term.write("\r\n" + t("[session ended]") + "\r\n"); }
      if (m.t === "e") { ended = true; show(t("Couldn't connect"), "bad"); term.write("\r\n" + m.m + "\r\n"); }
    };
    ws.onclose = function () {
      if (!ended) { show(t("Disconnected"), "bad"); term.write("\r\n" + t("[disconnected]") + "\r\n"); }
      again.hidden = false;
    };
  }

  term.onData(function (d) { send({ t: "i", d: d }); });
  term.onResize(function (s) { send({ t: "r", c: s.cols, r: s.rows }); });
  window.addEventListener("resize", function () { fit.fit(); });
  again.addEventListener("click", function () { term.reset(); connect(); });
  connect();
})();
