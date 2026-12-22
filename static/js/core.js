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
function toast(msg) {
  const t = document.getElementById("toast");
  t.textContent = msg;
  t.classList.remove("hidden");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => t.classList.add("hidden"), 2200);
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
}

/* ---- App registry / shell ---------------------------------------------- */
const KioskApps = [];
function registerApp(app) {
  KioskApps.push(app);
}

const Shell = { current: null, root: null };
const LAST_APP_KEY = "kiosk.lastApp";

function switchApp(id) {
  const app = KioskApps.find((a) => a.id === id) || KioskApps[0];
  if (!app) return;
  if (Shell.current && Shell.current.id === app.id) return;
  if (Shell.current) {
    try { Shell.current.unmount && Shell.current.unmount(); }
    catch (e) { console.error("unmount failed", e); }
  }
  closeOverlay();
  Shell.root.innerHTML = "";
  Shell.current = app;
  document.querySelectorAll(".appbtn").forEach((b) =>
    b.classList.toggle("active", b.dataset.app === app.id));
  try { localStorage.setItem(LAST_APP_KEY, app.id); } catch (e) { /* kiosk storage may be off */ }
  app.mount(Shell.root);
}

function renderAppBar() {
  const bar = document.getElementById("appbar");
  bar.innerHTML = "";
  for (const app of KioskApps) {
    const btn = el(`
      <button class="appbtn" data-app="${esc(app.id)}">
        <span class="appbtn-ico">${app.icon || ""}</span>
        <span class="appbtn-label">${esc(app.label)}</span>
      </button>`);
    btn.addEventListener("click", () => switchApp(app.id));
    bar.appendChild(btn);
  }
}

function bootShell() {
  Shell.root = document.getElementById("app-root");
  renderAppBar();
  // Shared overlay: click the dimmed backdrop (not the card) to close.
  document.getElementById("overlay").addEventListener("click", (e) => {
    if (e.target.id === "overlay") closeOverlay();
  });
  let start = null;
  try { start = localStorage.getItem(LAST_APP_KEY); } catch (e) { /* ignore */ }
  if (!start || !KioskApps.some((a) => a.id === start)) {
    start = KioskApps[0] && KioskApps[0].id;
  }
  if (start) switchApp(start);
}

// App modules load after this file and register at parse time; DOMContentLoaded
// fires once all the <script>s at the end of <body> have run.
document.addEventListener("DOMContentLoaded", bootShell);
