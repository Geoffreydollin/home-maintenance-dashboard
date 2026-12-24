/* =========================================================================
   Kiosk shell + shared helpers
   -------------------------------------------------------------------------
   This file owns the top "app switcher" bar and mounts one app at a time into
   #app-root. Each app is a self-registering module (plain <script>, no build
   step) that calls registerApp({ id, label, icon, mount(root), unmount() }).
   Shared DOM / fetch / date helpers live here so every app can use them.
   ========================================================================= */

/* ---- Small DOM / fetch helpers (shared by all apps) --------------------- */
function el(html) {
  const t = document.createElement("template");
  t.innerHTML = html.trim();
  return t.content.firstElementChild;
}
function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function toast(msg, opts) {
  opts = opts || {};
  const t = document.getElementById("toast");
  clearTimeout(toast._t);
  t.classList.remove("hidden");
  t.innerHTML = "";
  const span = document.createElement("span");
  span.className = "toast-msg";
  span.textContent = msg;
  t.appendChild(span);
  if (opts.actionLabel && typeof opts.onAction === "function") {
    const btn = document.createElement("button");
    btn.className = "toast-action";
    btn.textContent = opts.actionLabel;
    btn.addEventListener("click", () => {
      t.classList.add("hidden");
      clearTimeout(toast._t);
      opts.onAction();
    });
    t.appendChild(btn);
  }
  toast._t = setTimeout(() => t.classList.add("hidden"), opts.duration || 2200);
}
async function api(path, method = "POST", body = null) {
  const res = await fetch(path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : null,
  });
  return res.json();
}

/* ---- Date helpers (shared) --------------------------------------------- */
function parseDate(iso) {
  // Treat YYYY-MM-DD as a local date (no timezone shift).
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d);
}
function daysBetween(from, to) {
  const ms = to.setHours(0, 0, 0, 0) - new Date(from).setHours(0, 0, 0, 0);
  return Math.round(ms / 86400000);
}
function fmtDate(iso) {
  const d = iso.length > 10 ? new Date(iso) : parseDate(iso);
  return d.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}
function fmtDateTime(iso) {
  return new Date(iso).toLocaleString(undefined, {
    month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit",
  });
}

/* ---- Shared overlay ----------------------------------------------------- */
// Apps render arbitrary HTML into the overlay card; `afterRender(card)` wires
// up any buttons. Clicking the backdrop (or calling closeOverlay) dismisses it.
function openOverlay(html, afterRender) {
  const card = document.getElementById("overlay-card");
  card.innerHTML = html;
  if (afterRender) afterRender(card);
  document.getElementById("overlay").classList.remove("hidden");
}
function closeOverlay() {
  document.getElementById("overlay").classList.add("hidden");
  // Empty it too, so a how-to video can't keep playing behind the scenes.
  document.getElementById("overlay-card").innerHTML = "";
}

// A dialog with a title, a close button and form fields; `after(form)` wires it up.
function openForm(title, body, after) {
  openOverlay(`
    <div class="detail-head"><h2 class="detail-title">${esc(title)}</h2>
      <button class="btn close" aria-label="Close">&times;</button></div>
    <div class="fam-form">${body}</div>`, (card) => {
    card.scrollTop = 0;
    card.querySelector(".btn.close").addEventListener("click", closeOverlay);
    after(card.querySelector(".fam-form"));
  });
}
// A row of chips (each with data-value) where tapping one selects it. Returns a
// getter for the selected value.
function pickOne(box, selected) {
  const chips = [...box.children];
  const paint = () => chips.forEach((c) => c.classList.toggle("on", c.dataset.value === selected));
  chips.forEach((c) => c.addEventListener("click", () => { selected = c.dataset.value; paint(); }));
  paint();
  return () => selected;
}

/* ---- Polling helper (shared) ------------------------------------------- */
// Call fn() now and every ms; returns a handle with .stop(). Apps use this for
// their own timers and store the handle so unmount() can stop it cleanly.
function pollEvery(ms, fn) {
  let id = null;
  const tick = () => { try { fn(); } catch (e) { console.error("poll failed", e); } };
  tick();
  id = setInterval(tick, ms);
  return { stop() { if (id) { clearInterval(id); id = null; } } };
}

/* ---- App registry / shell ----------------------------------------------
   An app is a self-registering module that calls registerApp() with:
     { id, label, icon, mount(root), unmount(),
       order?,            // sort position in the app bar (default 100)
       badge?(),          // returns {count} or {dot:true} or falsy -> app-bar pill
       onShow?(), onHide?() }  // called around mount / unmount
   All fields but id/label/mount are optional, so older apps keep working.
   ------------------------------------------------------------------------ */
const KioskApps = [];
function registerApp(app) {
  KioskApps.push(app);
}
function appsInOrder() {
  return [...KioskApps].sort(
    (a, b) => (a.order ?? 100) - (b.order ?? 100));
}

const Shell = { current: null, root: null };
const LAST_APP_KEY = "kiosk.lastApp";

function mountFallback(app, err) {
  // One broken app must never blank the whole kiosk.
  console.error("mount failed for app", app && app.id, err);
  Shell.root.innerHTML = "";
  Shell.root.appendChild(el(`
    <div class="app-scroll"><div class="view-wrap">
      <div class="mount-error">
        <div class="mount-error-title">This app couldn't load</div>
        <div class="mount-error-sub">Pick another app above, or restart the dashboard.</div>
      </div>
    </div></div>`));
}

function switchApp(id) {
  const app = appsInOrder().find((a) => a.id === id) || appsInOrder()[0];
  if (!app) return;
  if (Shell.current && Shell.current.id === app.id) return;
  if (Shell.current) {
    try { Shell.current.onHide && Shell.current.onHide(); } catch (e) { console.error("onHide failed", e); }
    try { Shell.current.unmount && Shell.current.unmount(); } catch (e) { console.error("unmount failed", e); }
  }
  closeOverlay();
  Shell.root.innerHTML = "";
  Shell.current = app;
  document.querySelectorAll(".appbtn").forEach((b) =>
    b.classList.toggle("active", b.dataset.app === app.id));
  try { localStorage.setItem(LAST_APP_KEY, app.id); } catch (e) { /* kiosk storage may be off */ }
  try {
    app.mount(Shell.root);
    try { app.onShow && app.onShow(); } catch (e) { console.error("onShow failed", e); }
  } catch (e) {
    mountFallback(app, e);
  }
}

function renderAppBar() {
  const bar = document.getElementById("appbar");
  bar.innerHTML = "";
  const strip = el(`<div class="appbar-apps"></div>`);
  for (const app of appsInOrder()) {
    const btn = el(`
      <button class="appbtn" data-app="${esc(app.id)}">
        <span class="appbtn-ico">${app.icon || ""}</span>
        <span class="appbtn-label">${esc(app.label)}</span>
        <span class="appbtn-badge hidden"></span>
      </button>`);
    btn.addEventListener("click", () => switchApp(app.id));
    strip.appendChild(btn);
  }
  bar.appendChild(strip);
  bar.appendChild(renderStatusZone());
}

/* ---- Ambient status zone (clock + overall health) ---------------------- */
// Lives in the app bar, always visible regardless of which app is open.
const Health = {};   // apps publish a status here for the overall dot
function setHealth(key, level) {   // level: "ok" | "warn"
  Health[key] = level;
  updateHealthDot();
}
function updateHealthDot() {
  const dot = document.getElementById("health-dot");
  if (!dot) return;
  const warn = Object.values(Health).some((v) => v === "warn");
  dot.classList.toggle("warn", warn);
  dot.classList.toggle("ok", !warn);
}
function renderStatusZone() {
  const zone = el(`
    <div class="appbar-status">
      <button id="theme-toggle" class="status-btn" aria-label="Toggle brightness"></button>
      <span id="health-dot" class="health-dot ok" aria-hidden="true"></span>
      <div class="status-clock">
        <span id="status-time" class="status-time"></span>
        <span id="status-date" class="status-date"></span>
      </div>
    </div>`);
  zone.querySelector("#theme-toggle").addEventListener("click", cycleThemeOverride);
  zone.querySelector("#theme-toggle").innerHTML = THEME_ICON;
  return zone;
}
function tickClock() {
  const now = new Date();
  const t = document.getElementById("status-time");
  const d = document.getElementById("status-date");
  if (t) t.textContent = now.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
  if (d) d.textContent = now.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
  applyTimeOfDayTheme(now);
  driftChrome(now);
}

// Protects the always-on panel: shifts the app bar and clock by a pixel or so
// every few minutes, around a small loop. See "Burn-in mitigation" in style.css.
const DRIFT_PATH = [[0, 0], [1, 0], [2, 0], [3, 0], [3, 1], [3, 2], [2, 2], [1, 2], [0, 2], [0, 1]];
const DRIFT_MS = 3 * 60 * 1000;
function driftChrome(now) {
  const [x, y] = DRIFT_PATH[Math.floor(now / DRIFT_MS) % DRIFT_PATH.length];
  const style = document.documentElement.style;
  style.setProperty("--drift-x", x + "px");
  style.setProperty("--drift-y", y + "px");
}

/* ---- App-bar badges ----------------------------------------------------- */
// Poll each app's badge() so the bar doubles as an ambient status strip.
async function refreshBadges() {
  for (const app of KioskApps) {
    if (!app.badge) continue;
    let res = null;
    try { res = await app.badge(); } catch (e) { res = null; }
    const btn = document.querySelector(`.appbtn[data-app="${CSS.escape(app.id)}"]`);
    if (!btn) continue;
    const pill = btn.querySelector(".appbtn-badge");
    if (!pill) continue;
    if (res && (res.count > 0 || res.dot)) {
      pill.classList.remove("hidden", "dot");
      if (res.dot && !(res.count > 0)) { pill.classList.add("dot"); pill.textContent = ""; }
      else pill.textContent = res.count > 99 ? "99+" : String(res.count);
      pill.classList.toggle("warn", !!res.warn);
    } else {
      pill.classList.add("hidden");
    }
  }
}

/* ---- Time-of-day theming (day / dim / night) --------------------------- */
// The shell sets data-mode on <html>; style.css maps it to the palette. A manual
// override (status-zone button) wins until the next automatic boundary.
const THEME_OVERRIDE_KEY = "kiosk.themeOverride";
const THEME_ICON =
  '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" ' +
  'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
  '<circle cx="12" cy="12" r="4.5"/><path d="M12 2v2.5M12 19.5V22M2 12h2.5M19.5 12H22' +
  'M4.9 4.9l1.8 1.8M17.3 17.3l1.8 1.8M19.1 4.9l-1.8 1.8M6.7 17.3l-1.8 1.8"/></svg>';
let themeOverride = null;   // null = auto, else "day" | "dim" | "night"
// Follows the real sunrise/sunset (minutes since midnight), taken from the
// weather data; these defaults apply until it arrives or if it's unavailable.
const Sun = { rise: 7 * 60, set: 18 * 60, known: false };
const BEDTIME = 22 * 60;
async function refreshSun() {
  try {
    const w = await (await fetch("/api/weather")).json();
    const mins = (iso) => {           // "2026-12-23T07:17" -> 437
      const m = /T(\d\d):(\d\d)/.exec(iso || "");
      return m ? Number(m[1]) * 60 + Number(m[2]) : null;
    };
    const today = (w.daily || [])[0] || {};
    const rise = mins(today.sunrise), set = mins(today.sunset);
    if (rise == null || set == null) return;
    Sun.rise = rise; Sun.set = set; Sun.known = true;
    applyTimeOfDayTheme(new Date());
  } catch (e) { /* keep the last known times */ }
}
function autoModeFor(date) {
  const m = date.getHours() * 60 + date.getMinutes();
  if (m >= Sun.rise && m < Sun.set) return "day";
  if (m >= Sun.rise - 45 && m < Sun.rise) return "dim";     // first light
  if (m >= Sun.set && m < BEDTIME) return "dim";
  return "night";
}
function applyTimeOfDayTheme(date) {
  date = date || new Date();
  const root = document.documentElement;
  root.setAttribute("data-mode", themeOverride || autoModeFor(date));
  // A warm tint around sunrise and sunset (see html.golden in style.css).
  const m = date.getHours() * 60 + date.getMinutes();
  root.classList.toggle("golden", Sun.known &&
    (Math.abs(m - Sun.rise) <= 40 || Math.abs(m - Sun.set) <= 40));
}
function cycleThemeOverride() {
  const order = [null, "day", "dim", "night"];
  const i = order.indexOf(themeOverride);
  themeOverride = order[(i + 1) % order.length];
  try {
    if (themeOverride) localStorage.setItem(THEME_OVERRIDE_KEY, themeOverride);
    else localStorage.removeItem(THEME_OVERRIDE_KEY);
  } catch (e) { /* kiosk storage may be off */ }
  applyTimeOfDayTheme(new Date());
  toast(themeOverride ? `Brightness: ${themeOverride}` : "Brightness: auto");
}

/* ---- Return to Home when nobody's touching it -------------------------- */
// The Home overview (photos, clock, tiles) is what the wall should show at rest.
// Kiosk only, so a development browser is left where you put it.
const IDLE_MS = 5 * 60 * 1000;
const IDLE_VIDEO_MS = 45 * 60 * 1000;   // touches inside a video don't reach us
let lastTouch = Date.now();
function startIdleReturn() {
  if (!document.documentElement.classList.contains("kiosk")) return;
  for (const type of ["pointerdown", "touchmove", "wheel", "keydown"]) {
    document.addEventListener(type, () => { lastTouch = Date.now(); },
      { passive: true, capture: true });
  }
  setInterval(() => {
    const watching = document.querySelector("#overlay:not(.hidden) iframe");
    if (Date.now() - lastTouch < (watching ? IDLE_VIDEO_MS : IDLE_MS)) return;
    if (window.OSK) OSK.close();
    closeOverlay();
    switchApp(appsInOrder()[0].id);     // no-op if already there
  }, 15 * 1000);
}

/* ---- Offline fallback and self-update (kiosk only) ---------------------- */
function registerServiceWorker() {
  if (!document.documentElement.classList.contains("kiosk")) return;
  if (!("serviceWorker" in navigator)) return;
  navigator.serviceWorker.register("/sw.js").catch((e) => console.error("sw failed", e));
}
// Called with the backend's front-end version on every notices poll. If this
// page is older, reload it once nobody is using the screen.
function reloadIfDeployed(version) {
  const mine = document.documentElement.dataset.version;
  if (!version || !mine || version === mine) return;
  if (!document.documentElement.classList.contains("kiosk")) return;
  if (Date.now() - lastTouch < 60 * 1000) return;
  if (document.querySelector("#overlay:not(.hidden)")) return;
  try {                                       // never reload twice for one version
    if (sessionStorage.getItem("kiosk.reloadedFor") === version) return;
    sessionStorage.setItem("kiosk.reloadedFor", version);
  } catch (e) { return; }
  location.reload();
}

/* ---- Swipe left / right between apps ------------------------------------ */
// The app-bar buttons do the same thing; this is just quicker by hand.
function startSwipeNav(area) {
  let from = null;
  area.addEventListener("touchstart", (e) => {
    const t = e.touches[0];
    // Leave sliders, text fields and anything that scrolls sideways alone.
    let n = e.target, own = e.touches.length > 1 || !!e.target.closest("input, select, textarea");
    for (; n && n !== area && !own; n = n.parentElement) {
      own = n.scrollWidth > n.clientWidth + 4 && /auto|scroll/.test(getComputedStyle(n).overflowX);
    }
    from = own ? null : { x: t.clientX, y: t.clientY, at: Date.now() };
  }, { passive: true });
  area.addEventListener("touchcancel", () => { from = null; }, { passive: true });
  area.addEventListener("touchend", (e) => {
    if (!from || !Shell.current) return;
    const t = e.changedTouches[0], dx = t.clientX - from.x, dy = t.clientY - from.y;
    const quick = Date.now() - from.at < 800;
    from = null;
    if (!quick || Math.abs(dx) < 120 || Math.abs(dx) < 2.5 * Math.abs(dy)) return;
    const apps = appsInOrder();
    const next = apps[apps.findIndex((a) => a.id === Shell.current.id) + (dx < 0 ? 1 : -1)];
    if (next) switchApp(next.id);
  }, { passive: true });
}

function bootShell() {
  Shell.root = document.getElementById("app-root");
  try { themeOverride = localStorage.getItem(THEME_OVERRIDE_KEY) || null; } catch (e) { /* ignore */ }
  renderAppBar();
  // Shared overlay: tap the dimmed backdrop (not the card) to close. The tap has
  // to start there too: focusing a field opens the keyboard, which moves the card
  // out from under the finger, so that tap can end on the backdrop.
  const overlay = document.getElementById("overlay");
  let startedOn = null;
  overlay.addEventListener("pointerdown", (e) => { startedOn = e.target; });
  overlay.addEventListener("click", (e) => {
    if (e.target === overlay && startedOn === overlay) closeOverlay();
  });
  tickClock();
  pollEvery(30 * 1000, tickClock);
  refreshBadges();
  pollEvery(60 * 1000, refreshBadges);
  pollEvery(30 * 60 * 1000, refreshSun);
  startIdleReturn();
  startSwipeNav(Shell.root);
  registerServiceWorker();

  // Always cold-boot to the first app (the Home overview, order 0) so the wall
  // returns to the glance screen after every reboot / deploy, regardless of
  // which app was last open. switchApp still records the last app for anything
  // that wants it, but boot no longer restores it.
  const first = appsInOrder()[0];
  if (first) switchApp(first.id);
}

// App modules load after this file and register at parse time; DOMContentLoaded
// fires once all the <script>s at the end of <body> have run.
document.addEventListener("DOMContentLoaded", bootShell);
