/* =========================================================================
   Network Monitor app (placeholder)
   -------------------------------------------------------------------------
   Registered so the app-switcher shows it; the real device list + activity
   view is built in Part B.
   ========================================================================= */
(function () {
  function mount(root) {
    root.innerHTML = `
      <header class="topbar">
        <div class="topbar-left"><h1>Network</h1></div>
      </header>
      <main class="app-scroll">
        <div class="view-wrap">
          <div class="empty-note">Network Monitor — coming up next.</div>
        </div>
      </main>`;
  }
  function unmount() {}

  const ICON =
    '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" ' +
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<path d="M5 12.5a10 10 0 0 1 14 0"/><path d="M8.5 15.5a5 5 0 0 1 7 0"/>' +
    '<path d="M2 9a15 15 0 0 1 20 0"/><circle cx="12" cy="19" r="1.2" fill="currentColor"/></svg>';

  registerApp({ id: "network", label: "Network", icon: ICON, mount, unmount });
})();
