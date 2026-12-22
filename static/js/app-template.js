/* =========================================================================
   App template — copy me to add a new app to the kiosk
   -------------------------------------------------------------------------
   HOW TO ADD AN APP (no build step):
     1. Copy this file to static/js/app-<yourid>.js
     2. Change the id / label / icon / order and fill in mount().
     3. Add one line to templates/index.html, after the other app scripts:
          <script src="{{ url_for('static', filename='js/app-<yourid>.js') }}"></script>
     That's it — core.js (the shell) renders a button for it in the top bar,
     mounts it into #app-root, and tears it down when you switch away.

   THE APP CONTRACT (registerApp): all fields but id/label/mount are optional.
     id      unique string, used for the active-tab memory and data-app attr
     label   short text on the app-bar button
     icon    inline SVG string (NOT emoji — the Pi image may lack an emoji font)
     order   sort position in the bar (lower = further left; default 100)
     mount(root)   build your UI into `root` (an empty element that fills the
                   area under the app bar). Lay out your own .topbar + an
                   .app-scroll region; see app-home.js / app-network.js.
     unmount()     stop timers / listeners. Called before the next app mounts.
     onShow()/onHide()  optional, called right after mount / before unmount.
     badge()   optional, async. Return {count} (a pill), {dot:true} (a quiet
               dot), or falsy (nothing). Add warn:true to colour it red. The
               shell polls this ~every 60s so the app bar shows status at rest.

   SHARED HELPERS from core.js (no import needed, they're globals):
     el(html), esc(str), toast(msg), api(path, method, body)
     parseDate(iso), daysBetween(from, to), fmtDate(iso), fmtDateTime(iso)
     openOverlay(html, afterRender), closeOverlay()
     pollEvery(ms, fn) -> {stop()}   // self-managing timer; store & stop it in unmount
     setHealth(key, "ok"|"warn")     // contribute to the app-bar health dot
   ========================================================================= */
(function () {
  let poll = null;

  function mount(root) {
    root.innerHTML = `
      <header class="topbar">
        <div class="topbar-left">
          <h1>Template</h1>
          <span class="today">replace me</span>
        </div>
      </header>
      <main class="app-scroll"><div class="view-wrap">
        <div class="empty-note">New app goes here. See the comments at the top of
        static/js/app-template.js.</div>
      </div></main>`;

    // Example of a self-managing poll (remove if your app is static):
    // poll = pollEvery(5000, async () => { /* fetch + re-render */ });
  }

  function unmount() {
    if (poll) { poll.stop(); poll = null; }
  }

  // Optional ambient badge (remove if not needed):
  // async function badge() { return { count: 3 }; }

  // A generic "grid" placeholder icon (inline SVG, not emoji).
  const ICON =
    '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" ' +
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/>' +
    '<rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></svg>';

  // Uncomment to register. (This template is not wired into index.html, so it
  // does nothing until you copy it and add its <script> tag.)
  // registerApp({ id: "template", label: "Template", order: 90, icon: ICON, mount, unmount });
  void ICON; void mount; void unmount;
})();
