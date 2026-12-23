/* =========================================================================
   Weather — current conditions + a short forecast
   -------------------------------------------------------------------------
   Reads /api/weather (served from localhost; the Flask backend fetches
   Open-Meteo on a ~20 min server-side cache — see weather.py). Location is set
   in data/weather_config.json on the Pi.

   Exposes two globals so the Home overview's weather tile reuses one source of
   truth for icons/labels:
     window.WX_INFO(code, isDay) -> { label, key }
     window.WX_ICON(key, size)   -> inline SVG string
   ========================================================================= */
(function () {
  let poll = null;

  /* ---- WMO weather-code -> label + icon key ----------------------------- */
  function WX_INFO(code, isDay) {
    const d = isDay !== false;
    const M = {
      0:  ["Clear", d ? "sun" : "moon"],
      1:  ["Mainly clear", d ? "sun" : "moon"],
      2:  ["Partly cloudy", d ? "cloud-sun" : "cloud-moon"],
      3:  ["Overcast", "cloud"],
      45: ["Fog", "fog"], 48: ["Freezing fog", "fog"],
      51: ["Light drizzle", "drizzle"], 53: ["Drizzle", "drizzle"], 55: ["Heavy drizzle", "drizzle"],
      56: ["Freezing drizzle", "drizzle"], 57: ["Freezing drizzle", "drizzle"],
      61: ["Light rain", "rain"], 63: ["Rain", "rain"], 65: ["Heavy rain", "rain"],
      66: ["Freezing rain", "rain"], 67: ["Freezing rain", "rain"],
      71: ["Light snow", "snow"], 73: ["Snow", "snow"], 75: ["Heavy snow", "snow"], 77: ["Snow grains", "snow"],
      80: ["Light showers", "rain"], 81: ["Showers", "rain"], 82: ["Heavy showers", "rain"],
      85: ["Snow showers", "snow"], 86: ["Snow showers", "snow"],
      95: ["Thunderstorm", "thunder"], 96: ["Thunderstorm", "thunder"], 99: ["Thunderstorm", "thunder"],
    };
    const hit = M[code];
    return hit ? { label: hit[0], key: hit[1] } : { label: "—", key: "cloud" };
  }

  /* ---- Inline SVG icons (stroke-based, no emoji) ------------------------- */
  const PARTS = {
    sun: '<circle cx="12" cy="12" r="4.2"/><path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5 5l1.5 1.5M17.5 17.5 19 19M19 5l-1.5 1.5M6.5 17.5 5 19"/>',
    moon: '<path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5Z"/>',
    cloud: '<path d="M7 18h10a3.5 3.5 0 0 0 .3-7A5 5 0 0 0 7.6 9.5 3.75 3.75 0 0 0 7 18Z"/>',
    "cloud-sun": '<circle cx="8" cy="7.5" r="2.6"/><path d="M8 2.6v1.4M8 11v1.4M3.4 7.5h1.4M11.2 7.5h1.4M4.8 4.3l1 1M11.2 4.3l-1 1"/><path d="M9 19h8a3 3 0 0 0 .3-6A4.3 4.3 0 0 0 9.3 11.6 3.25 3.25 0 0 0 9 19Z"/>',
    "cloud-moon": '<path d="M12.5 7.2A3.4 3.4 0 1 1 8.4 3.1a2.8 2.8 0 0 0 4.1 4.1Z"/><path d="M9 19h8a3 3 0 0 0 .3-6A4.3 4.3 0 0 0 9.3 11.6 3.25 3.25 0 0 0 9 19Z"/>',
    fog: '<path d="M7 13h10a3.3 3.3 0 0 0 .3-6.6A4.8 4.8 0 0 0 7.6 5 3.5 3.5 0 0 0 7 13Z"/><path d="M5 16.5h14M7 20h10"/>',
    drizzle: '<path d="M7 14h10a3.5 3.5 0 0 0 .3-7A5 5 0 0 0 7.6 5.5 3.75 3.75 0 0 0 7 14Z"/><path d="M9 17.5v2M15 17.5v2"/>',
    rain: '<path d="M7 14h10a3.5 3.5 0 0 0 .3-7A5 5 0 0 0 7.6 5.5 3.75 3.75 0 0 0 7 14Z"/><path d="M8.5 17l-1 3M12 17l-1 3M15.5 17l-1 3"/>',
    snow: '<path d="M7 14h10a3.5 3.5 0 0 0 .3-7A5 5 0 0 0 7.6 5.5 3.75 3.75 0 0 0 7 14Z"/><path d="M9 18h.01M12 20h.01M15 18h.01M12 17h.01"/>',
    thunder: '<path d="M7 13h10a3.5 3.5 0 0 0 .3-7A5 5 0 0 0 7.6 4.5 3.75 3.75 0 0 0 7 13Z"/><path d="M13 14l-3 4h2.5l-1 3 3.5-4.5H11.5Z"/>',
  };
  function WX_ICON(key, size) {
    const s = size || 24;
    const inner = PARTS[key] || PARTS.cloud;
    return '<svg viewBox="0 0 24 24" width="' + s + '" height="' + s + '" fill="none" ' +
      'stroke="currentColor" stroke-width="1.6" stroke-linecap="round" ' +
      'stroke-linejoin="round" aria-hidden="true">' + inner + '</svg>';
  }

  /* ---- Render ----------------------------------------------------------- */
  function dayLabel(iso, i) {
    if (i === 0) return "Today";
    const dt = parseDate(iso);
    return dt ? dt.toLocaleDateString(undefined, { weekday: "short" }) : "";
  }

  function render(root, w) {
    const place = root.querySelector(".wx-place-top");
    const body = root.querySelector(".wx-body");
    if (!w || w.ok === false) {
      if (place) place.textContent = "";
      body.innerHTML = `<div class="empty-note">${esc(
        w && w.error === "no_location"
          ? "No location set yet — add data/weather_config.json on the Pi."
          : "Couldn't reach the weather service. It'll retry shortly."
      )}</div>`;
      return;
    }
    const c = w.current || {};
    const info = WX_INFO(c.code, c.is_day);
    if (place) place.textContent = w.name || "";

    const metric = (label, val) =>
      `<div class="wx-metric"><div class="wx-metric-v">${esc(val)}</div>
         <div class="wx-metric-l">${esc(label)}</div></div>`;

    const metricIf = (label, val) => (val == null ? "" : metric(label, val));

    const today = (w.daily || [])[0] || {};
    const hiLo = (today.hi != null && today.lo != null)
      ? `${today.hi}° / ${today.lo}°` : "—";

    const forecast = (w.daily || []).map((day, i) => {
      const di = WX_INFO(day.code, true);
      const precip = (day.precip != null && day.precip > 0)
        ? `<div class="wx-fc-precip">${day.precip}%</div>` : `<div class="wx-fc-precip"></div>`;
      return `<div class="wx-fc-day${i === 0 ? " now" : ""}">
          <div class="wx-fc-name">${esc(dayLabel(day.date, i))}</div>
          <div class="wx-fc-ico">${WX_ICON(di.key, 34)}</div>
          ${precip}
          <div class="wx-fc-temps"><span class="hi">${day.hi != null ? day.hi + "°" : "—"}</span>
            <span class="lo">${day.lo != null ? day.lo + "°" : "—"}</span></div>
        </div>`;
    }).join("");

    body.innerHTML = `
      <div class="wx-alerts"></div>
      <div class="wx-now">
        <div class="wx-now-ico">${WX_ICON(info.key, 110)}</div>
        <div class="wx-now-main">
          <div class="wx-temp">${c.temp != null ? c.temp + "°" : "—"}</div>
          <div class="wx-cond">${esc(info.label)}</div>
          <div class="wx-feels">${c.feels != null ? "Feels like " + c.feels + "°" : ""}</div>
        </div>
      </div>
      <div class="wx-metrics">
        ${metric("Humidity", c.humidity != null ? c.humidity + "%" : "—")}
        ${metric("Wind", c.wind != null ? c.wind + " " + ((w.units && w.units.wind) || "mph") : "—")}
        ${metric("High / Low", hiLo)}
        ${metricIf("UV index", today.uv == null ? null
          : `${c.uv != null ? c.uv : "—"} · peak ${today.uv}`)}
        ${metricIf("Air quality", c.aqi == null ? null : `${c.aqi} · ${aqiLabel(c.aqi)}`)}
        ${metricIf("Sunrise / Sunset", !today.sunrise || !today.sunset ? null
          : `${clock(today.sunrise)} / ${clock(today.sunset)}`)}
      </div>
      <div class="wx-forecast">${forecast}</div>
      <div class="wx-updated">${w.stale ? "Showing last update · " : ""}Updated ${fmtUpdated(w.updated)}</div>`;
    renderAlerts(body.querySelector(".wx-alerts"));
  }

  // Every active alert, including the minor ones that never raise a banner.
  function renderAlerts(box) {
    const state = Notices.weather;
    if (!state) return;
    if (state.available === false) {
      box.appendChild(el(`<div class="wx-alert-note">Weather alerts are unavailable right now.</div>`));
    }
    for (const a of state.alerts) {
      const row = el(`<button class="wx-alert tier-${esc(a.tier)}">
          <span class="wx-alert-name">${esc(a.event)}</span>
          <span class="wx-alert-until">${esc(Notices.untilText(a.until))}</span></button>`);
      row.addEventListener("click", () => Notices.showAlert(a));
      box.appendChild(row);
    }
  }

  // US EPA category names for the AQI number.
  function aqiLabel(v) {
    if (v <= 50) return "Good";
    if (v <= 100) return "Moderate";
    if (v <= 150) return "Sensitive groups";
    if (v <= 200) return "Unhealthy";
    if (v <= 300) return "Very unhealthy";
    return "Hazardous";
  }

  // "2026-12-23T07:17" (already local to the location) -> "7:17 AM"
  function clock(iso) {
    return new Date(iso).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
  }

  function fmtUpdated(iso) {
    const dt = iso ? new Date(iso) : null;
    return dt && !isNaN(dt)
      ? dt.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })
      : "just now";
  }

  async function load(root) {
    let w = null;
    try { w = await (await fetch("/api/weather")).json(); } catch (e) { w = null; }
    render(root, w);
  }

  function mount(root) {
    root.innerHTML = `
      <header class="topbar">
        <div class="topbar-left">
          <h1>Weather</h1>
          <span class="today wx-place-top"></span>
        </div>
      </header>
      <main class="app-scroll"><div class="view-wrap wx-wrap">
        <div class="wx-body"><div class="empty-note">Loading…</div></div>
      </div></main>`;
    poll = pollEvery(2 * 60 * 1000, () => load(root));   // cached server-side
  }

  function unmount() {
    if (poll) { poll.stop(); poll = null; }
  }

  // Dot on the app button while any alert is active, however minor.
  function badge() {
    const list = (Notices.weather && Notices.weather.alerts) || [];
    return list.length ? { count: list.length, warn: list.some((a) => a.tier !== "info") } : null;
  }

  const BAR_ICON = WX_ICON("cloud-sun", 22);

  // Share the code->icon/label logic with the Home overview tile.
  window.WX_INFO = WX_INFO;
  window.WX_ICON = WX_ICON;

  registerApp({ id: "weather", label: "Weather", order: 15, icon: BAR_ICON, mount, unmount, badge });
})();
