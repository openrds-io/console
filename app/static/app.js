// The page's words for scripts, translated (base.html's #text block): t("Copied"), t("%(n)s min ago", {n: 3}).
var TEXT = JSON.parse((document.getElementById("text") || {}).textContent || "{}");
function t(s, v) { return (TEXT[s] || s).replace(/%\((\w+)\)s/g, function (m, k) { return v[k]; }); }

// Copy-to-clipboard for connection endpoints (delegated so it survives htmx swaps).
document.addEventListener("click", function (e) {
  var btn = e.target.closest("[data-copy]");
  if (!btn) return;
  var done = function () {
    var old = btn.textContent;
    btn.textContent = t("Copied");
    setTimeout(function () { btn.textContent = old; }, 1500);
  };
  if (navigator.clipboard) navigator.clipboard.writeText(btn.dataset.copy).then(done, function () {});
});

// Forms that create something (launch, create cluster) go once: a double click or Enter-then-click would launch twice.
document.addEventListener("submit", function (e) {
  var form = e.target.closest("form[data-submit-once]");
  if (!form) return;
  if (form.dataset.sent) { e.preventDefault(); return; }
  form.dataset.sent = "1";
  var banner = document.createElement("div");
  banner.className = "busy-banner";
  banner.setAttribute("role", "status");
  banner.innerHTML = '<span class="spinner" aria-hidden="true"></span><span></span>';
  banner.lastChild.textContent = form.dataset.busy || form.dataset.submitOnce;
  var main = document.querySelector("main");
  main.insertBefore(banner, main.firstChild);
  window.scrollTo({ top: 0, behavior: "smooth" });
  setTimeout(function () {   // after the browser has read the button's value
    form.querySelectorAll("button[type=submit]").forEach(function (b) {
      b.dataset.label = b.textContent;
      b.disabled = true;
      b.innerHTML = '<span class="spinner" aria-hidden="true"></span> ';
      b.appendChild(document.createTextNode(form.dataset.submitOnce));
    });
  }, 0);
});
window.addEventListener("pageshow", function (e) {   // back to the form from the browser's page cache: usable again
  if (!e.persisted) return;
  document.querySelectorAll(".busy-banner").forEach(function (b) { b.remove(); });
  document.querySelectorAll("form[data-submit-once]").forEach(function (form) {
    delete form.dataset.sent;
    form.querySelectorAll("button[type=submit]").forEach(function (b) {
      b.disabled = false;
      if (b.dataset.label) b.textContent = b.dataset.label;
    });
  });
});

// Tools menu: close on outside click or Escape. Region choice sticks across pages.
(function () {
  var open = function () { return document.querySelectorAll("details.tools[open]"); };   // Tools, Language, Team, Actions
  document.addEventListener("click", function (e) { open().forEach(function (m) { if (!m.contains(e.target)) m.open = false; }); });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") open().forEach(function (m) { m.open = false; m.querySelector("summary").focus(); }); });
  var region = document.getElementById("region");
  if (region) region.addEventListener("change", function () { region.form.submit(); });   // the server keeps the choice in a cookie
})();

// Countdown rings ([data-countdown]): the ring drains in CSS; this ticks the seconds down. Each refresh swaps in a
// fresh element, so the countdown restarts with the new content.
(function () {
  function start(root) {
    (root || document).querySelectorAll("[data-countdown]").forEach(function (el) {
      if (el.dataset.started) return;
      el.dataset.started = "1";
      var left = parseInt(el.dataset.countdown, 10), num = el.querySelector(".rnum");
      var timer = setInterval(function () {
        if (!document.body.contains(el)) { clearInterval(timer); return; }
        left = Math.max(0, left - 1);
        if (num) num.textContent = left;
      }, 1000);
    });
  }
  document.addEventListener("DOMContentLoaded", function () { start(); });
  document.addEventListener("htmx:afterSettle", function (e) { start(e.target); });
})();

// Sections that remember being open or closed in this browser ([data-remember] on a <details>). The page refreshes
// parts of itself, so the saved state is applied again after every swap.
(function () {
  function get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function set(k, v) { try { localStorage.setItem(k, v); } catch (e) {} }
  function apply(root) {
    (root || document).querySelectorAll("details[data-remember]").forEach(function (d) {
      var saved = get(d.dataset.remember);
      if (saved !== null) d.open = saved === "1";
      if (d.dataset.remembering) return;
      d.dataset.remembering = "1";
      d.addEventListener("toggle", function () { set(d.dataset.remember, d.open ? "1" : "0"); });
    });
  }
  document.addEventListener("DOMContentLoaded", function () { apply(); });
  document.addEventListener("htmx:afterSettle", function (e) { apply(e.target); });
})();

// Times in the browser's own time zone. The server sends UTC: each <time data-local> carries the exact moment in
// `datetime` and a UTC fallback as text, rewritten here; chart hover labels carry an epoch in `data-t`.
(function () {
  function hhmm(d) { return d.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"}); }
  function sameDay(a, b) { return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate(); }
  function moment(d) { return d.toLocaleDateString(document.documentElement.lang, {month: "short", day: "numeric"}) + ", " + hhmm(d); }
  function when(d) {
    var now = new Date(), y = new Date(now); y.setDate(now.getDate() - 1);
    if (d - now >= 60000) return moment(d);   // ahead: a backup the test clock made
    if (now - d < 60000) return t("Just now");
    if (sameDay(d, now)) return hhmm(d);
    if (sameDay(d, y)) return t("Yesterday");
    return d.toLocaleDateString(document.documentElement.lang, {month: "short", day: "numeric"});
  }
  function ago(d) {
    var s = Math.floor((new Date() - d) / 1000);
    if (s < 60) return t("Just now");
    if (s < 3600) return t("%(n)s min ago", {n: Math.floor(s / 60)});
    if (s < 86400) return t("%(n)s hr ago", {n: Math.floor(s / 3600)});
    return when(d);
  }
  function until(d) {
    var s = Math.floor((d - new Date()) / 1000), now = new Date(), tm = new Date(now); tm.setDate(now.getDate() + 1);
    if (s <= 0) return t("Now");
    if (s < 60) return t("In under a minute");
    if (s < 3600) return t("In %(n)s min", {n: Math.floor(s / 60)});
    if (sameDay(d, now)) return hhmm(d);
    if (sameDay(d, tm)) return t("Tomorrow, %(time)s", {time: hhmm(d)});
    return d.toLocaleDateString(document.documentElement.lang, {month: "short", day: "numeric"}) + ", " + hhmm(d);
  }
  function date(d) { return d.toLocaleDateString(document.documentElement.lang, {year: "numeric", month: "short", day: "numeric"}); }
  function full(d) { return stamp(d, "%Y-%m-%d %H:%M:%S"); }   // the whole timestamp, in local time
  function day(d) { return stamp(d, "%Y-%m-%d"); }              // the lists' Created column
  var STYLES = {when: when, ago: ago, hhmm: hhmm, date: date, until: until, full: full, day: day, moment: moment};
  function localize(root) {
    (root || document).querySelectorAll("time[data-local]").forEach(function (el) {
      var d = new Date(el.getAttribute("datetime")), f = STYLES[el.dataset.local];
      if (!f || isNaN(d)) return;
      el.textContent = f(d);
      el.title = d.toLocaleString();   // the full local date and time on hover
    });
    (root || document).querySelectorAll("rect[data-t]").forEach(function (r) {
      var tip = r.querySelector("title");
      if (tip) tip.textContent = t("%(value)s at %(time)s", {value: r.dataset.v, time: hhmm(new Date(parseInt(r.dataset.t, 10) * 1000))});
    });
  }
  // Names stamped with the time (snapshot ids): the server fills in UTC; restamp in local time unless edited.
  function stamp(d, fmt) {
    var p = function (n) { return String(n).padStart(2, "0"); };
    return fmt.replace("%Y", d.getFullYear()).replace("%m", p(d.getMonth() + 1)).replace("%d", p(d.getDate()))
              .replace("%H", p(d.getHours())).replace("%M", p(d.getMinutes())).replace("%S", p(d.getSeconds()));
  }
  function restamp(root) {
    // A date-and-time box (the test clock) starts at the browser's local now; its label says so.
    (root || document).querySelectorAll("input[data-local-now]:not([data-filled])").forEach(function (el) {
      el.value = stamp(new Date(), "%Y-%m-%dT%H:%M");
      el.setAttribute("data-filled", "");
    });
    (root || document).querySelectorAll("[data-local-alt]").forEach(function (el) { el.textContent = el.dataset.localAlt; });
    (root || document).querySelectorAll("input[data-stamp]").forEach(function (el) {
      if (el.dataset.edited) return;
      el.value = el.dataset.stamp + stamp(new Date(), el.dataset.stampFormat);
      if (!el.dataset.bound) {
        el.dataset.bound = "1";
        el.addEventListener("input", function () { el.dataset.edited = "1"; });
      }
    });
  }
  document.addEventListener("submit", function (e) {
    e.target.querySelectorAll && e.target.querySelectorAll('input[type=hidden][data-stamp]').forEach(function (el) {
      el.value = stamp(new Date(), el.dataset.stampFormat);   // the moment of the click, not of the page load
    });
    // Every form says the browser's time zone, so what it makes (a backup's name, the daily backup) is in local time.
    if (e.target.method && e.target.method.toLowerCase() === "post" && !e.target.elements["time_zone"]) {
      var tz = document.createElement("input");
      tz.type = "hidden"; tz.name = "time_zone";
      tz.value = (Intl.DateTimeFormat().resolvedOptions() || {}).timeZone || "";
      e.target.appendChild(tz);
    }
    // A local date and time typed in a box, sent in UTC too (the box names it: data-local-from).
    e.target.querySelectorAll && e.target.querySelectorAll('input[type=hidden][data-local-from]').forEach(function (el) {
      var box = e.target.elements[el.dataset.localFrom], d = box && new Date(box.value);
      el.value = d && !isNaN(d) ? d.toISOString() : "";
    });
  }, true);
  document.addEventListener("DOMContentLoaded", function () { localize(); restamp(); });
  document.addEventListener("htmx:afterSettle", function (e) { restamp(e.target); });
  document.addEventListener("htmx:afterSettle", function (e) { localize(e.target); });
})();

// Hour pickers hold UTC hours; show them in this browser's time zone, in local order ("03:00 your time").
(function () {
  function localHour(utc) {
    const d = new Date(); d.setUTCHours(utc, 0, 0, 0);
    return d.getHours();
  }
  function label(h) { return String(h).padStart(2, "0") + ":00"; }
  function apply(root) {
    root.querySelectorAll("select[data-utc-hours]:not([data-localized])").forEach(function (sel) {
      const opts = Array.from(sel.options);
      opts.forEach(function (o) { o.textContent = t("%(time)s your time", {time: label(localHour(+o.value))}); });
      opts.sort(function (a, b) { return localHour(+a.value) - localHour(+b.value); }).forEach(function (o) { sel.appendChild(o); });
      sel.setAttribute("data-localized", "");
    });
    root.querySelectorAll("[data-utc-hour]:not([data-localized])").forEach(function (el) {
      el.textContent = t("%(time)s your time", {time: label(localHour(+el.getAttribute("data-utc-hour")))});
      el.setAttribute("data-localized", "");
    });
  }
  document.addEventListener("DOMContentLoaded", function () { apply(document); });
  document.addEventListener("htmx:afterSettle", function (e) { apply(e.target); });
})();

// A log page opens at the end of the file ([data-scroll-end]). A portion Older adds goes above, and the lines in view
// stay where they were: the box scrolls down by what was added (the browser's own scroll anchoring is off for it,
// as it does nothing at the very top, where Older is).
(function () {
  var kept = null;
  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll("[data-scroll-end]").forEach(function (el) { el.scrollTop = el.scrollHeight; });
  });
  document.addEventListener("htmx:beforeSwap", function (e) {
    var box = e.detail.target && e.detail.target.closest && e.detail.target.closest("[data-scroll-end]");
    kept = box ? {box: box, height: box.scrollHeight, top: box.scrollTop} : null;
  });
  document.addEventListener("htmx:afterSwap", function () {
    if (kept) kept.box.scrollTop = kept.top + (kept.box.scrollHeight - kept.height);
    kept = null;
  });
})();

// Following a log ([data-follow] on a log page): a websocket to this app, which relays openrds-api's. Lines arrive
// as binary frames (whole lines, passwords masked by openrds-api), then {"t":"x"} if the log ended, or
// {"t":"e","m":message} if it couldn't start. They go into the page's live <pre> as text, never as HTML; the box
// keeps to the bottom while the reader is there, and only the last 5,000 followed lines are kept.
(function () {
  var MAX_LINES = 5000;
  document.addEventListener("DOMContentLoaded", function () {
    var btn = document.querySelector("[data-follow]");
    var live = document.querySelector("pre[data-live]");
    if (!btn || !live) return;
    var box = live.closest("[data-scroll-end]"), state = document.getElementById("follow-state");
    var ws = null, chunks = [], lines = 0, decoder = null;

    function show(text, cls) { state.hidden = !text; state.textContent = text || ""; state.className = "badge " + (cls || "off"); }
    function add(text) {
      var atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 8;
      var node = document.createTextNode(text), n = (text.match(/\n/g) || []).length;
      live.appendChild(node);
      chunks.push({node: node, n: n});
      lines += n;
      while (lines > MAX_LINES && chunks.length) {   // drop the oldest lines, cutting into a chunk if need be
        var old = chunks[0], excess = lines - MAX_LINES;
        if (old.n <= excess) {
          live.removeChild(old.node);
          chunks.shift();
          lines -= old.n;
        } else {
          var cut = -1;
          for (var k = 0; k < excess; k++) cut = old.node.data.indexOf("\n", cut + 1);
          old.node.data = old.node.data.slice(cut + 1);
          old.n -= excess;
          lines -= excess;
        }
      }
      if (atEnd) box.scrollTop = box.scrollHeight;
    }
    function stop(text, cls, label) {
      if (ws) { ws.onclose = null; ws.close(); ws = null; }
      show(text, cls);
      btn.textContent = label;
    }
    function start() {
      decoder = new TextDecoder();
      var url = (location.protocol === "https:" ? "wss://" : "ws://") + location.host + btn.dataset.follow;
      ws = new WebSocket(url);
      ws.binaryType = "arraybuffer";
      show(t("Connecting…"), "busy");
      btn.textContent = t("Stop following");
      ws.onopen = function () { show(t("Following"), "ok"); box.scrollTop = box.scrollHeight; };
      ws.onmessage = function (e) {
        if (typeof e.data !== "string") { add(decoder.decode(new Uint8Array(e.data), {stream: true})); return; }
        var m = {};
        try { m = JSON.parse(e.data); } catch (err) { return; }
        if (m.t === "x") stop(t("The log ended."), "off", t("Reconnect"));
        if (m.t === "e") stop(m.m, "bad", t("Reconnect"));
      };
      ws.onclose = function () { ws = null; stop(t("The connection ended."), "bad", t("Reconnect")); };
    }
    btn.addEventListener("click", function () {
      if (ws) stop("", "off", t("Follow")); else start();
    });
    if (btn.hasAttribute("data-autofollow")) start();
  });
})();

// Tools -> About OpenRDS: htmx fills base.html's #about-dialog, then it opens over the page (pgAdmin's About box).
// The Tools menu closes behind it; a click on the backdrop closes it, as Esc and its Close buttons do.
document.addEventListener("htmx:afterSwap", function (e) {
  var dlg = e.detail.target;
  if (!dlg || dlg.id !== "about-dialog") return;
  var menu = document.querySelector("details.tools[open]");
  if (menu) menu.open = false;
  if (!dlg.open) dlg.showModal();
});
document.addEventListener("click", function (e) {
  if (e.target.id === "about-dialog") e.target.close();   // the backdrop: the dialog itself, outside its box
});

// The Actions menu on the Databases and Machines lists (app/row_actions.py): only what the picked row's data-can
// lists is offered. The list refreshes itself while something changes; the pick and an open menu survive that.
(function () {
  function picked(form) { return document.querySelector('input[name="selected"][form="' + form.id + '"]:checked'); }
  function refresh(form) {
    var sel = picked(form), can = sel ? (sel.closest("tr").dataset.can || "").split(" ") : [];
    document.querySelectorAll('button[form="' + form.id + '"][data-needs]').forEach(function (b) {
      b.disabled = can.indexOf(b.dataset.needs) < 0;
    });
  }
  function all() { document.querySelectorAll("form[data-row-actions]").forEach(refresh); }
  document.addEventListener("DOMContentLoaded", all);
  document.addEventListener("change", function (e) {
    var f = e.target.form;
    if (e.target.name === "selected" && f && f.hasAttribute("data-row-actions")) refresh(f);
  });
  var kept = null;
  document.addEventListener("htmx:beforeSwap", function () {
    var f = document.querySelector("form[data-row-actions]"), m = document.querySelector("details.row-actions");
    kept = f ? {id: f.id, name: picked(f) && picked(f).value, open: !!(m && m.open)} : null;
  });
  document.addEventListener("htmx:afterSettle", function () {
    if (kept && kept.name) {
      var r = document.querySelector('input[name="selected"][form="' + kept.id + '"][value="' + CSS.escape(kept.name) + '"]');
      if (r) r.checked = true;
    }
    var m = document.querySelector("details.row-actions");
    if (kept && kept.open && m) m.open = true;
    kept = null;
    all();
  });
})();
