/* =========================================================================
   Notices — how the shell interrupts, in three tiers
   -------------------------------------------------------------------------
     1. toast     (core.js)  routine confirmations; disappears by itself
     2. banner    one line under the app bar; stays until dealt with. Shows the
                  most urgent item, plus how many more are waiting.
     3. takeover  full screen, for act-now weather only (e.g. Tornado Warning).
                  Acknowledging it leaves the banner up.

   Polls /api/notices on localhost (the backend caches NWS; see alerts.py).
   Other modules read `Notices.weather` and call `Notices.showAlert(alert)`;
   `Notices.refresh()` polls right now.
   ========================================================================= */
const Notices = (function () {
  const POLL_MS = 60 * 1000;
  const SYSTEM_SNOOZE_MS = 24 * 60 * 60 * 1000;
  const STORE_KEY = "kiosk.noticeAcks";

  const api = { weather: null, showAlert, refresh: poll };
  let backup = null;
  let failures = 0;        // consecutive failed polls -> backend unreachable
  let acks = {};           // "seen:<key>" / "hide:<key>" -> time acknowledged
  let takeoverKey = null;

  const WARN_ICON =
    '<svg viewBox="0 0 24 24" width="30" height="30" fill="none" stroke="currentColor" ' +
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<path d="M12 3.5 2.5 20h19L12 3.5Z"/><path d="M12 10v4.5M12 17.3v.01"/></svg>';

  /* ---- Acknowledgements -------------------------------------------------- */
  function loadAcks() {
    try { acks = JSON.parse(localStorage.getItem(STORE_KEY)) || {}; } catch (e) { acks = {}; }
  }
  function ack(id) { acks[id] = Date.now(); saveAcks(); }
  function saveAcks() {
    try { localStorage.setItem(STORE_KEY, JSON.stringify(acks)); } catch (e) { /* storage off */ }
  }
  // Forget alerts that have ended, but only on a good answer: an outage must
  // not look like "everything ended" and re-alarm when the feed returns.
  function pruneAcks() {
    if (!api.weather || !api.weather.ok) return;
    const live = new Set(api.weather.alerts.map((a) => a.key));
    for (const id of Object.keys(acks)) {
      if (!id.startsWith("hide:sys-") && !live.has(id.slice(5))) delete acks[id];
    }
    saveAcks();
  }

  /* ---- Formatting -------------------------------------------------------- */
  function untilText(iso) {
    const d = iso ? new Date(iso) : null;
    if (!d || isNaN(d)) return "";
    const time = d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
    if (d.toDateString() === new Date().toDateString()) return `until ${time}`;
    return `until ${d.toLocaleDateString(undefined, { weekday: "short" })} ${time}`;
  }
  const paras = (text) => (text || "").split("\n\n")
    .map((p) => `<p>${esc(p).replace(/\n/g, "<br>")}</p>`).join("");

  function showAlert(a) {
    openOverlay(`
      <div class="detail-head">
        <h2 class="detail-title">${esc(a.event)}</h2>
        <button class="btn close" aria-label="Close">&times;</button>
      </div>
      <div class="alert-when">${esc(untilText(a.until))}</div>
      ${a.instruction ? `<div class="alert-do">${paras(a.instruction)}</div>` : ""}
      <div class="alert-text">${paras(a.description)}</div>
      <div class="alert-src">${esc(a.sender || "National Weather Service")}</div>`,
    (card) => card.querySelector(".close").addEventListener("click", closeOverlay));
  }

  /* ---- Banner ------------------------------------------------------------ */
  function systemNotices() {
    const out = [];
    if (failures >= 3) {
      out.push({ id: "sys-backend", title: "Dashboard isn't responding",
                 body: "Showing the last known information. Reconnecting…", sticky: true });
    }
    if (api.weather && api.weather.available === false) {
      out.push({ id: "sys-alerts", title: "Weather alerts unavailable",
                 body: "Can't reach the National Weather Service. Check your phone for warnings." });
    }
    const problem = backup && backup.problem;
    if (problem) {
      out.push({ id: "sys-backup-" + problem, title: "Backup needs attention",
                 body: problem === "stale"
                   ? "No task backup has been made in the last two days."
                   : "Recent task backups haven't reached the off-device copy." });
    }
    return out.filter((n) => {
      const at = acks["hide:" + n.id];
      return n.sticky || !at || Date.now() - at > SYSTEM_SNOOZE_MS;
    });
  }

  function renderBanner() {
    const bar = document.getElementById("notice-banner");
    const weather = ((api.weather && api.weather.alerts) || [])
      .filter((a) => a.tier !== "info" && !acks["hide:" + a.key])
      .map((a) => ({ id: a.key, title: a.event, body: untilText(a.until), alert: a,
                     level: a.tier === "takeover" ? "critical" : "severe" }));
    const queue = weather.concat(systemNotices());
    if (!queue.length) { bar.className = "notice hidden"; bar.innerHTML = ""; return; }

    const n = queue[0];
    bar.className = "notice " + (n.level || "system");
    bar.innerHTML = `
      <button class="notice-main">
        <span class="notice-ico">${WARN_ICON}</span>
        <span class="notice-title">${esc(n.title)}</span>
        <span class="notice-body">${esc(n.body)}</span>
        ${queue.length > 1 ? `<span class="notice-more">+${queue.length - 1} more</span>` : ""}
      </button>
      ${n.sticky ? "" : `<button class="notice-x">Dismiss</button>`}`;
    bar.querySelector(".notice-main").addEventListener("click", () => {
      if (n.alert) showAlert(n.alert);
    });
    const x = bar.querySelector(".notice-x");
    if (x) x.addEventListener("click", () => { ack("hide:" + n.id); renderBanner(); });
  }

  /* ---- Takeover ---------------------------------------------------------- */
  function renderTakeover() {
    const box = document.getElementById("notice-takeover");
    const a = ((api.weather && api.weather.alerts) || [])
      .find((x) => x.tier === "takeover" && !acks["seen:" + x.key]);
    if (!a) {
      takeoverKey = null;
      box.classList.add("hidden");
      box.innerHTML = "";
      return;
    }
    if (takeoverKey === a.key) return;     // already showing; don't redraw under a finger
    takeoverKey = a.key;
    box.innerHTML = `
      <div class="takeover-ico">${WARN_ICON}</div>
      <div class="takeover-title">${esc(a.event)}</div>
      <div class="takeover-when">${esc(untilText(a.until))}</div>
      <div class="takeover-do">${paras(a.instruction || a.description)}</div>
      <button class="takeover-ok">Got it</button>`;
    box.querySelector(".takeover-ok").addEventListener("click", () => {
      ack("seen:" + a.key);
      renderTakeover();                    // a second one may be waiting
    });
    box.classList.remove("hidden");
  }

  /* ---- Poll -------------------------------------------------------------- */
  async function poll() {
    try {
      const res = await fetch("/api/notices");
      if (!res.ok) throw new Error("HTTP " + res.status);
      const data = await res.json();
      api.weather = data.weather;
      backup = data.backup;
      failures = 0;
      pruneAcks();
      reloadIfDeployed(data.version);
    } catch (e) {
      failures += 1;
      // The backend can't expire alerts for us while it's down.
      if (api.weather) {
        api.weather.alerts = api.weather.alerts.filter(
          (a) => !a.until || new Date(a.until) > new Date());
      }
    }
    const urgent = ((api.weather && api.weather.alerts) || []).some((a) => a.tier !== "info");
    setHealth("weather", urgent ? "warn" : "ok");
    setHealth("system", systemNotices().length ? "warn" : "ok");
    renderTakeover();
    renderBanner();
  }

  document.addEventListener("DOMContentLoaded", () => {
    loadAcks();
    pollEvery(POLL_MS, poll);
  });

  api.untilText = untilText;
  return api;
})();
