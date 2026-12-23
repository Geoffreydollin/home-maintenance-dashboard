/* =========================================================================
   Network Monitor app
   -------------------------------------------------------------------------
   A live list of devices on the home network with a presence/activity signal
   (active / idle / offline), plus per-device data usage over the last 24h when
   signed in to eero. Presence/activity comes from passive local scans polled
   every few seconds; the eero figures (names, wired/wifi, node, data usage) are
   pulled from eero's cloud only when this app is opened or Refresh is tapped --
   never on a background timer. Shared helpers come from core.js.
   ========================================================================= */
(function () {
  const POLL_MS = 4000;          // local-only poll (in-memory; never hits eero)
  let timer = null;
  let devices = [];
  let summary = { total: 0, active: 0, online: 0, sample: false, eero: false, eero_window_h: 24 };
  let inFlight = false;

  const STATUS_LABEL = { active: "Active", idle: "Idle", offline: "Offline" };

  const WIFI_ICON =
    '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" ' +
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<path d="M5 12.5a10 10 0 0 1 14 0"/><path d="M8.5 15.5a5 5 0 0 1 7 0"/>' +
    '<path d="M2 9a15 15 0 0 1 20 0"/><circle cx="12" cy="19" r="1.2" fill="currentColor"/></svg>';

  async function load(opts) {
    if (inFlight) return;
    inFlight = true;
    try {
      const q = opts && opts.refresh ? "?refresh=1" : "";
      const res = await fetch("/api/network/devices" + q);
      const data = await res.json();
      devices = data.devices || [];
      summary = data.summary || summary;
      render();
    } catch (e) {
      console.error("network load failed", e);
    } finally {
      inFlight = false;
    }
  }

  function statusPill(dev) {
    return `<span class="netstatus ${dev.status}">
      <span class="netdot"></span>${STATUS_LABEL[dev.status] || dev.status}</span>`;
  }

  function subtitle(dev) {
    // Prefer the most specific identity we have under the display name.
    const bits = [];
    if (dev.vendor && dev.vendor !== dev.name) bits.push(dev.vendor);
    if (dev.ip) bits.push(dev.ip);
    return bits.join(" · ");
  }

  function fmtTime(iso) {
    try {
      return new Date(iso).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
    } catch (e) {
      return "";
    }
  }

  function fmtBytes(b) {
    b = b || 0;
    if (b >= 1e9) return (b / 1e9).toFixed(b >= 1e10 ? 0 : 1) + " GB";
    if (b >= 1e6) return Math.round(b / 1e6) + " MB";
    if (b >= 1e3) return Math.round(b / 1e3) + " KB";
    return b + " B";
  }

  function connChip(dev) {
    if (dev.conn === "wifi") return `<span class="net-conn">Wi\u2011Fi</span>`;
    if (dev.conn === "wired") return `<span class="net-conn wired">Wired</span>`;
    return "";
  }

  function usage(dev) {
    if (!summary.eero) return "";
    const d = dev.dl_bytes || 0;
    const u = dev.ul_bytes || 0;
    if (d + u <= 0) return "";
    return `<span class="net-traffic" title="data used, last ${summary.eero_window_h || 24}h">` +
      `<span class="rate down">\u2193 ${fmtBytes(d)}</span>` +
      `<span class="rate up">\u2191 ${fmtBytes(u)}</span></span>`;
  }

  // "New" = unlabelled and first seen within the last 48h (worth a glance; a
  // device you haven't named that just appeared).
  function isNew(dev) {
    if (dev.label || !dev.first_seen) return false;
    const t = new Date(dev.first_seen).getTime();
    return isFinite(t) && (Date.now() - t) < 48 * 3600 * 1000;
  }

  function deviceCard(dev) {
    const activity = (!summary.eero && dev.activity > 0)
      ? `<span class="netsignals" title="recent announcements">${dev.activity} signal${dev.activity === 1 ? "" : "s"}</span>`
      : "";
    const newTag = isNew(dev) ? `<span class="net-new">New</span>` : "";
    const card = el(`
      <div class="net-card status-${dev.status} ${isNew(dev) ? "is-new" : ""}">
        <div class="net-main">
          <div class="net-name">${esc(dev.name)}${newTag}</div>
          <div class="net-sub">${esc(subtitle(dev))}</div>
          <div class="net-meta">
            <span class="net-kind">${esc(dev.kind)}</span>
            ${connChip(dev)}
            ${activity}
          </div>
        </div>
        <div class="net-side">${statusPill(dev)}${usage(dev)}</div>
      </div>`);
    card.addEventListener("click", () => openDeviceDetail(dev.mac));
    return card;
  }

  /* ---- Health strip + top-talkers leaderboard --------------------------- */
  function topTalker() {
    if (!summary.eero) return null;
    let best = null;
    for (const d of devices) {
      const tot = (d.dl_bytes || 0) + (d.ul_bytes || 0);
      if (tot > 0 && (!best || tot > best.tot)) best = { dev: d, tot };
    }
    return best;
  }

  function healthStrip(offlineCount) {
    const active = devices.filter((d) => d.status === "active").length;
    const totalData = summary.eero
      ? devices.reduce((s, d) => s + (d.dl_bytes || 0) + (d.ul_bytes || 0), 0) : 0;
    const dataHtml = (summary.eero && totalData > 0)
      ? `<div class="net-stat"><div class="net-stat-n">${fmtBytes(totalData)}</div><div class="net-stat-l">24h total</div></div>`
      : "";
    const top = topTalker();
    const topHtml = top
      ? `<div class="net-top">
           <div class="net-stat-l">Top talker · 24h</div>
           <div class="net-top-name">${esc(top.dev.name)}</div>
           <div class="net-top-val">${fmtBytes(top.tot)}</div>
         </div>`
      : "";
    return el(`<div class="net-health">
      <div class="net-stat"><div class="net-stat-n">${summary.total}</div><div class="net-stat-l">devices</div></div>
      <div class="net-stat"><div class="net-stat-n good">${active}</div><div class="net-stat-l">active</div></div>
      <div class="net-stat"><div class="net-stat-n ${offlineCount ? "warn" : ""}">${offlineCount}</div><div class="net-stat-l">offline</div></div>
      ${dataHtml}
      ${topHtml}
    </div>`);
  }

  // Ordering for the online list: unknown/new gear first (worth a look), then
  // the heaviest data users (when eero data is present), then active before
  // idle, then by name. Reuses data already loaded — no new network calls.
  function onlineSort(a, b) {
    const na = isNew(a) ? 0 : 1, nb = isNew(b) ? 0 : 1;
    if (na !== nb) return na - nb;
    if (summary.eero) {
      const ta = (a.dl_bytes || 0) + (a.ul_bytes || 0);
      const tb = (b.dl_bytes || 0) + (b.ul_bytes || 0);
      if (tb !== ta) return tb - ta;
    }
    const rank = { active: 0, idle: 1, offline: 2 };
    const ra = rank[a.status] ?? 3, rb = rank[b.status] ?? 3;
    if (ra !== rb) return ra - rb;
    return (a.name || "").localeCompare(b.name || "");
  }

  function leaderboard() {
    if (!summary.eero) return null;
    const used = devices
      .map((d) => ({ d, tot: (d.dl_bytes || 0) + (d.ul_bytes || 0) }))
      .filter((x) => x.tot > 0)
      .sort((a, b) => b.tot - a.tot)
      .slice(0, 5);
    if (!used.length) return null;
    const max = used[0].tot;
    const rows = used.map((x) => {
      const pct = Math.max(4, Math.round((x.tot / max) * 100));
      return `<div class="lb-row">
        <div class="lb-name">${esc(x.d.name)}</div>
        <div class="lb-bar"><div class="lb-fill" style="width:${pct}%"></div></div>
        <div class="lb-val">${fmtBytes(x.tot)}</div>
      </div>`;
    }).join("");
    return el(`<div class="net-lb">
      <div class="section-head">Top data users · last ${summary.eero_window_h || 24}h</div>
      ${rows}
    </div>`);
  }

  function offlineSection(offline) {
    const det = el(`<details class="net-offline">
      <summary class="net-offline-head">Offline<span class="count">${offline.length}</span></summary>
    </details>`);
    const grid = el(`<div class="cards net-grid net-offline-grid"></div>`);
    for (const dev of offline) grid.appendChild(deviceCard(dev));
    det.appendChild(grid);
    return det;
  }

  function render() {
    const scroll = document.getElementById("net-scroll");
    if (!scroll) return; // unmounted
    const prevTop = scroll.scrollTop;

    const sum = document.getElementById("net-summary");
    if (sum) {
      const bits = [`${summary.total} device${summary.total === 1 ? "" : "s"}`,
                    `${summary.active} active`];
      if (summary.eero) bits.push(`data via eero · last ${summary.eero_window_h || 24}h`);
      sum.textContent = bits.join(" · ");
    }

    scroll.innerHTML = "";
    const wrap = el(`<div class="view-wrap"></div>`);

    if (summary.sample) {
      wrap.appendChild(el(`<div class="net-banner">Showing sample data (no <code>ip</code> command on this host) — real devices appear when running on the Pi.</div>`));
    }

    if (!devices.length) {
      wrap.appendChild(el(`<div class="empty-note">Scanning the network… devices will appear here as they're seen.</div>`));
    } else {
      const online = devices.filter((d) => d.status !== "offline").slice().sort(onlineSort);
      const offline = devices.filter((d) => d.status === "offline");

      wrap.appendChild(healthStrip(offline.length));

      const lb = leaderboard();
      if (lb) wrap.appendChild(lb);

      if (online.length) {
        const grid = el(`<div class="cards net-grid"></div>`);
        for (const dev of online) grid.appendChild(deviceCard(dev));
        wrap.appendChild(grid);
      }
      if (offline.length) wrap.appendChild(offlineSection(offline));
    }

    const updated = summary.eero_ts ? ` (updated ${fmtTime(summary.eero_ts)})` : "";
    const foot = summary.eero
      ? `<b>↓/↑</b> = data this device used in the last ${summary.eero_window_h || 24}h${updated},
         from eero. <b>Active</b> = announced itself recently (mDNS/SSDP); <b>Idle</b> = online
         but quiet. eero only updates when you open this screen or tap Refresh — eero doesn't
         expose a live per-device speed to anything but its phone app.`
      : `<b>Active</b> = announced itself recently (mDNS/SSDP). An online-but-quiet device
         shows as <b>Idle</b> — we can see it's present, not how much data it's using.
         Sign in to eero (run <code>eero_login.py</code> on the Pi) for per-device data usage.`;
    wrap.appendChild(el(`<div class="net-foot">${foot}</div>`));

    scroll.appendChild(wrap);
    scroll.scrollTop = prevTop;
  }

  function row(label, value) {
    if (!value) return "";
    return `<div class="detail-row"><span class="label">${esc(label)}</span><span>${esc(value)}</span></div>`;
  }

  function openDeviceDetail(mac) {
    const dev = devices.find((d) => d.mac === mac);
    if (!dev) return;
    const services = (dev.services || [])
      .map((s) => s.replace(/\._(tcp|udp)\.local\.$/, "").replace(/^_/, ""))
      .join(", ");

    openOverlay(`
      <div class="detail-head">
        <h2 class="detail-title">${esc(dev.name)}</h2>
        <button class="btn close" id="net-close" aria-label="Close">&times;</button>
      </div>
      <div class="detail-meta">${statusPill(dev)}
        <span class="badge">${esc(dev.kind)}</span></div>
      <div class="net-label-edit">
        <input id="net-label" type="text" maxlength="60" placeholder="Add a friendly name"
               class="osk-input" value="${esc(dev.label || "")}" aria-label="Device label">
        <button class="btn primary" id="net-save">Save name</button>
      </div>
      ${row("Connection", dev.conn === "wifi" ? "Wi\u2011Fi" : dev.conn === "wired" ? "Wired" : "")}
      ${row("eero node", dev.node)}
      ${summary.eero && (dev.dl_bytes + dev.ul_bytes) > 0
        ? row(`Data (last ${summary.eero_window_h || 24}h)`, `\u2193 ${fmtBytes(dev.dl_bytes)} · \u2191 ${fmtBytes(dev.ul_bytes)}`)
        : ""}
      ${row("Vendor", dev.vendor)}
      ${row("IP address", dev.ip)}
      ${row("MAC address", dev.mac)}
      ${row("Hostname", dev.hostname)}
      ${row("Services", services)}
      ${row("First seen", dev.first_seen ? fmtDateTime(dev.first_seen) : "")}
      ${row("Last seen", dev.last_seen ? fmtDateTime(dev.last_seen) : "")}
      ${row("Last active", dev.last_active ? fmtDateTime(dev.last_active) : "—")}`,
    (card) => {
      card.querySelector("#net-close").addEventListener("click", closeOverlay);
      card.querySelector("#net-save").addEventListener("click", async () => {
        const val = card.querySelector("#net-label").value;
        await api(`/api/network/devices/${encodeURIComponent(dev.mac)}`, "PATCH", { label: val });
        closeOverlay();
        toast("Name saved");
        await load();
      });
    });
  }

  /* ---- App-bar badge: devices that have gone offline --------------------
     Reads the in-memory local state only (no ?refresh=1), so it never contacts
     eero. Offline count is bounded and meaningful ("was here, now gone");
     unlabelled devices are deliberately NOT counted (every new device is
     unlabelled, so that would show a permanent large number). Phase 5 adds real
     new-device detection. */
  async function badge() {
    try {
      const res = await fetch("/api/network/devices");
      const data = await res.json();
      const offline = (data.devices || []).filter((d) => d.status === "offline").length;
      if (typeof setHealth === "function") setHealth("network", offline > 0 ? "warn" : "ok");
      if (!offline) return null;
      return { count: offline, warn: true };
    } catch (e) { return null; }
  }

  function mount(root) {
    root.innerHTML = `
      <header class="topbar">
        <div class="topbar-left">
          <h1>Network</h1>
          <span id="net-summary" class="today"></span>
        </div>
        <div class="topbar-right">
          <button id="net-refresh" class="btn" aria-label="Refresh from eero">Refresh</button>
        </div>
      </header>
      <main id="net-scroll" class="app-scroll"></main>`;
    devices = [];
    render();
    const refreshBtn = document.getElementById("net-refresh");
    if (refreshBtn) {
      refreshBtn.addEventListener("click", () => {
        if (summary.eero) toast("Refreshing from eero…");
        load({ refresh: true });
      });
    }

    // Pull-to-refresh: a downward drag from the top triggers an eero refresh
    // (same as the button). Touch only; still on-demand, no background timer.
    const scrollEl = document.getElementById("net-scroll");
    if (scrollEl) {
      let startY = null, armed = false;
      scrollEl.addEventListener("touchstart", (e) => {
        startY = scrollEl.scrollTop <= 0 ? e.touches[0].clientY : null;
        armed = false;
      }, { passive: true });
      scrollEl.addEventListener("touchmove", (e) => {
        if (startY == null) return;
        if (e.touches[0].clientY - startY > 70) armed = true;
      }, { passive: true });
      scrollEl.addEventListener("touchend", () => {
        if (armed) {
          if (summary.eero) toast("Refreshing from eero…");
          load({ refresh: true });
        }
        startY = null; armed = false;
      }, { passive: true });
    }

    load({ refresh: true });        // contact eero once, now that the app is open
    timer = setInterval(load, POLL_MS);   // thereafter poll local state only
  }

  function unmount() {
    if (timer) { clearInterval(timer); timer = null; }
  }

  registerApp({ id: "network", label: "Network", order: 20, icon: WIFI_ICON, mount, unmount, badge });
})();
