/* =========================================================================
   Network Monitor app
   -------------------------------------------------------------------------
   A live list of devices on the home network with a presence/activity signal
   (active / idle / offline). Polls /api/network/devices every few seconds.
   "Activity" here is presence + mDNS/SSDP announcements + reachability -- not
   per-device bandwidth (that's a separate future step). Shared helpers come
   from core.js.
   ========================================================================= */
(function () {
  const POLL_MS = 4000;
  let timer = null;
  let devices = [];
  let summary = { total: 0, active: 0, online: 0, sample: false };
  let inFlight = false;

  const STATUS_LABEL = { active: "Active", idle: "Idle", offline: "Offline" };

  const WIFI_ICON =
    '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" ' +
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<path d="M5 12.5a10 10 0 0 1 14 0"/><path d="M8.5 15.5a5 5 0 0 1 7 0"/>' +
    '<path d="M2 9a15 15 0 0 1 20 0"/><circle cx="12" cy="19" r="1.2" fill="currentColor"/></svg>';

  async function load() {
    if (inFlight) return;
    inFlight = true;
    try {
      const res = await fetch("/api/network/devices");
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

  function fmtRate(v) {
    return (v || 0).toFixed(1);
  }

  function connChip(dev) {
    if (dev.conn === "wifi") return `<span class="net-conn">Wi\u2011Fi</span>`;
    if (dev.conn === "wired") return `<span class="net-conn wired">Wired</span>`;
    return "";
  }

  function traffic(dev) {
    const d = dev.down_mbps || 0;
    const u = dev.up_mbps || 0;
    if (dev.status === "offline" || d + u < 0.05) return "";
    return `<span class="net-traffic" title="live data rate (from eero)">` +
      `<span class="rate down">\u2193 ${fmtRate(d)}</span>` +
      `<span class="rate up">\u2191 ${fmtRate(u)}</span>` +
      `<span class="unit">Mbps</span></span>`;
  }

  function deviceCard(dev) {
    const activity = (!summary.eero && dev.activity > 0)
      ? `<span class="netsignals" title="recent announcements">${dev.activity} signal${dev.activity === 1 ? "" : "s"}</span>`
      : "";
    const card = el(`
      <div class="net-card status-${dev.status}">
        <div class="net-main">
          <div class="net-name">${esc(dev.name)}</div>
          <div class="net-sub">${esc(subtitle(dev))}</div>
          <div class="net-meta">
            <span class="net-kind">${esc(dev.kind)}</span>
            ${connChip(dev)}
            ${activity}
          </div>
        </div>
        <div class="net-side">${statusPill(dev)}${traffic(dev)}</div>
      </div>`);
    card.addEventListener("click", () => openDeviceDetail(dev.mac));
    return card;
  }

  function render() {
    const scroll = document.getElementById("net-scroll");
    if (!scroll) return; // unmounted
    const prevTop = scroll.scrollTop;

    const sum = document.getElementById("net-summary");
    if (sum) {
      const bits = [`${summary.total} device${summary.total === 1 ? "" : "s"}`,
                    `${summary.active} active`];
      if (summary.eero) bits.push("live via eero");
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
      const grid = el(`<div class="cards net-grid"></div>`);
      for (const dev of devices) grid.appendChild(deviceCard(dev));
      wrap.appendChild(grid);
    }

    const foot = summary.eero
      ? `<b>Active</b> = moving data right now (live rate from eero). <b>Idle</b> = online
         but quiet. Rates are eero's live per-device usage; daily/monthly history
         needs an eero Plus subscription.`
      : `<b>Active</b> = announced itself recently (mDNS/SSDP). An online-but-quiet device
         shows as <b>Idle</b> — we can see it's present, not how much data it's using.
         Sign in to eero (run <code>eero_login.py</code> on the Pi) for live per-device traffic.`;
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
               value="${esc(dev.label || "")}" aria-label="Device label">
        <button class="btn primary" id="net-save">Save name</button>
      </div>
      ${row("Connection", dev.conn === "wifi" ? "Wi\u2011Fi" : dev.conn === "wired" ? "Wired" : "")}
      ${row("eero node", dev.node)}
      ${dev.status !== "offline" && (dev.down_mbps + dev.up_mbps) >= 0.05
        ? row("Live traffic", `\u2193 ${fmtRate(dev.down_mbps)} · \u2191 ${fmtRate(dev.up_mbps)} Mbps`)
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

  function mount(root) {
    root.innerHTML = `
      <header class="topbar">
        <div class="topbar-left">
          <h1>Network</h1>
          <span id="net-summary" class="today"></span>
        </div>
      </header>
      <main id="net-scroll" class="app-scroll"></main>`;
    devices = [];
    render();
    load();
    timer = setInterval(load, POLL_MS);
  }

  function unmount() {
    if (timer) { clearInterval(timer); timer = null; }
  }

  registerApp({ id: "network", label: "Network", icon: WIFI_ICON, mount, unmount });
})();
