/* =========================================================================
   Home — at-a-glance overview (the kiosk's default landing app)
   -------------------------------------------------------------------------
   What the wall shows at rest: a big clock + date, and a tile per app with a
   one-line status. Tap a tile to jump into that app. Reads only the existing
   /api/state and /api/network/devices endpoints (the network read is the plain
   local poll — it never triggers an eero refresh). Shared helpers come from
   core.js (el, esc, parseDate, daysBetween, pollEvery, switchApp).
   ========================================================================= */
(function () {
  let clockPoll = null;
  let dataPoll = null;

  /* ---- Ambient photo background ----------------------------------------- *
     Cross-fades through personal photos from data/photos/ (served by the
     backend at /photos/<name>, listed by /api/photos). Two stacked <img>
     layers swap opacity so the next photo is fully loaded before it appears.
     Picks up photos added/removed over the Samba share by re-polling the list;
     no reboot needed. Everything here is torn down in unmount().             */
  const PHOTO_ADVANCE_MS = 18 * 1000;   // dwell per photo
  const PHOTO_LIST_MS = 24 * 60 * 60 * 1000;  // how often to re-scan the folder (daily)
  let photoPool = [];                   // shuffled filenames
  let photoIdx = 0;
  let photoVersion = null;              // last /api/photos version seen
  let photoFront = null, photoBack = null, photoBox = null;
  let advancePoll = null, listPoll = null;

  function shuffle(a) {
    for (let i = a.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [a[i], a[j]] = [a[j], a[i]];
    }
    return a;
  }

  function showPhoto(name) {
    if (!name || !photoBack) return;
    const back = photoBack, front = photoFront;
    back.onload = () => {
      back.classList.add("show");
      if (front) front.classList.remove("show");
      photoFront = back;
      photoBack = front;
    };
    back.onerror = () => { back.onload = null; };
    back.src = "/photos/" + encodeURIComponent(name);
  }

  function advancePhoto() {
    if (photoPool.length < 2) return;
    photoIdx = (photoIdx + 1) % photoPool.length;
    showPhoto(photoPool[photoIdx]);
  }

  async function refreshPhotoList() {
    let data;
    try {
      data = await (await fetch("/api/photos")).json();
    } catch (e) { return; }
    if (data.version === photoVersion) return;   // unchanged folder
    photoVersion = data.version;
    const names = data.photos || [];
    if (!names.length) {                          // folder emptied
      photoPool = [];
      if (photoBox) photoBox.classList.remove("ov-photos");
      if (photoFront) photoFront.classList.remove("show");
      if (photoBack) photoBack.classList.remove("show");
      if (advancePoll) { advancePoll.stop(); advancePoll = null; }
      return;
    }
    if (photoBox) photoBox.classList.add("ov-photos");
    photoPool = shuffle(names.slice());
    photoIdx = 0;
    showPhoto(photoPool[0]);
    if (photoPool.length > 1 && !advancePoll) {
      advancePoll = pollEvery(PHOTO_ADVANCE_MS, advancePhoto);
    } else if (photoPool.length < 2 && advancePoll) {
      advancePoll.stop(); advancePoll = null;
    }
  }

  function startPhotos(box) {
    photoBox = box;
    photoFront = el('<img class="ov-photo" alt="" decoding="async">');
    photoBack = el('<img class="ov-photo" alt="" decoding="async">');
    box.appendChild(photoFront);
    box.appendChild(photoBack);
    refreshPhotoList();
    listPoll = pollEvery(PHOTO_LIST_MS, refreshPhotoList);
  }

  function stopPhotos() {
    if (advancePoll) { advancePoll.stop(); advancePoll = null; }
    if (listPoll) { listPoll.stop(); listPoll = null; }
    photoPool = []; photoIdx = 0; photoVersion = null;
    photoFront = photoBack = photoBox = null;
  }

  /* ---- Tasks tile data (mirrors app-home's due logic, read-only) -------- */
  async function tasksStatus() {
    const res = await fetch("/api/state");
    const data = await res.json();
    const today = parseDate(data.today);
    const histByTask = {};
    for (const h of data.history || []) {
      const cur = histByTask[h.task_id];
      if (!cur || cur < h.completed_at) histByTask[h.task_id] = h.completed_at;
    }
    let dueWeek = [], overdue = 0;
    for (const t of data.tasks) {
      if (!t.active || !t.next_due) continue;
      const last = histByTask[t.id];
      if (last && daysBetween(today, parseDate(last.slice(0, 10))) === 0) continue; // done today
      const days = daysBetween(today, parseDate(t.next_due));
      if (days <= 7) { dueWeek.push({ t, days }); if (days < 0) overdue++; }
    }
    dueWeek.sort((a, b) => a.days - b.days);
    // completions this quarter, for the progress line
    const qStart = new Date(today.getFullYear(), Math.floor(today.getMonth() / 3) * 3, 1);
    const doneQ = (data.history || []).filter((h) => new Date(h.completed_at) >= qStart).length;
    return { count: dueWeek.length, overdue, top: dueWeek[0] || null, doneQ };
  }

  function dueLabel(days) {
    if (days < 0) return `overdue by ${-days} day${-days === 1 ? "" : "s"}`;
    if (days === 0) return "due today";
    if (days === 1) return "due tomorrow";
    return `due in ${days} days`;
  }

  /* ---- Network tile data (local poll only — no eero refresh) ------------ */
  async function networkStatus() {
    const res = await fetch("/api/network/devices");
    const data = await res.json();
    const s = data.summary || {};
    const offline = (data.devices || []).filter((d) => d.status === "offline").length;
    return { total: s.total || 0, active: s.active || 0, offline };
  }

  /* ---- Weather tile data (server-cached; see weather.py) ----------------- */
  async function weatherStatus() {
    const res = await fetch("/api/weather");
    return await res.json();   // { ok, name, current:{...}, daily:[...] } or { ok:false }
  }

  /* ---- Calendar tile: what's next, today and tomorrow -------------------- */
  // Returns null until a calendar is set up, so the tile simply isn't there.
  async function calendarBody() {
    const data = await CalendarData.load();
    if (!data.configured) return null;
    if (data.loading && !data.events.length) return `<div class="ov-tile-note">Loading…</div>`;
    const now = new Date();
    const t = parseDate(data.today);
    const pad = (n) => String(n).padStart(2, "0");
    const tm = new Date(t.getFullYear(), t.getMonth(), t.getDate() + 1);
    const tomorrow = `${tm.getFullYear()}-${pad(tm.getMonth() + 1)}-${pad(tm.getDate())}`;
    const left = CalendarData.eventsOn(data, data.today)
      .filter((e) => e.all_day || new Date(e.end) > now
        || (e.end === e.start && new Date(e.start) > now));
    const day = left.length ? "today" : "tomorrow";
    const list = left.length ? left : CalendarData.eventsOn(data, tomorrow);
    const line = (e) => `<div class="ov-event">
        <span class="cal-dot" style="background:${esc(data.calendars[e.calendar].color)}"></span>
        <span class="ov-event-time">${esc(CalendarData.timeText(e))}</span>
        <span class="ov-event-title">${esc(e.title)}</span></div>`;
    const broken = data.calendars.some((c) => c.error)
      ? `<div class="ov-tile-note dim">A calendar couldn't refresh.</div>` : "";
    if (!list.length) {
      return `<div class="ov-stat">0</div>
        <div class="ov-stat-label">events today or tomorrow</div>${broken}`;
    }
    return `<div class="ov-stat">${list.length}</div>
      <div class="ov-stat-label">${left.length ? "still to come" : "event" +
        (list.length === 1 ? "" : "s")} ${day}</div>
      ${list.slice(0, 3).map(line).join("")}
      ${list.length > 3 ? `<div class="ov-tile-note dim">+${list.length - 3} more</div>` : broken}`;
  }

  /* ---- Family tile: dinner, chores left, shopping ------------------------ */
  // Returns null until the Family app has something in it.
  async function familyBody() {
    const d = await FamilyData.load();
    if (!d.configured) return null;
    const today = d.chores.filter((c) => c.today);
    const left = today.filter((c) => !c.done);
    const buy = d.shopping.filter((i) => !i.bought).length;
    const dinner = d.meals[0].text;
    return `<div class="ov-stat">${left.length}</div>
      <div class="ov-stat-label">${!today.length ? "chores today"
        : left.length ? `chore${left.length === 1 ? "" : "s"} left today` : "chores left, all done"}</div>
      ${dinner ? `<div class="ov-tile-note">Dinner: ${esc(dinner)}</div>` : ""}
      <div class="ov-tile-note dim">${buy ? `${buy} to buy` : "Shopping list is empty"}</div>`;
  }

  /* ---- Render ----------------------------------------------------------- */
  function tickClock() {
    const now = new Date();
    const t = document.getElementById("ov-time");
    const d = document.getElementById("ov-date");
    if (t) t.textContent = now.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
    if (d) d.textContent = now.toLocaleDateString(undefined,
      { weekday: "long", month: "long", day: "numeric" });
    const g = document.getElementById("ov-greet");
    if (g) {
      const h = now.getHours();
      const hello = h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
      g.textContent = `${hello}. ${dailyTip(now)}`;
    }
  }

  async function refreshTiles() {
    const grid = document.getElementById("ov-tiles");
    if (!grid) return;
    let tasks = null, net = null, wx = null, cal = null, fam = null;
    try { cal = await calendarBody(); }
    catch (e) { cal = `<div class="ov-tile-note">Couldn't load the calendar.</div>`; }
    try { fam = await familyBody(); }
    catch (e) { fam = `<div class="ov-tile-note">Couldn't load Family.</div>`; }
    try { tasks = await tasksStatus(); } catch (e) { /* leave null */ }
    try { net = await networkStatus(); } catch (e) { /* leave null */ }
    try { wx = await weatherStatus(); } catch (e) { /* leave null */ }

    const tasksBody = tasks
      ? `<div class="ov-stat ${tasks.overdue ? "warn" : ""}">${tasks.count}</div>
         <div class="ov-stat-label">task${tasks.count === 1 ? "" : "s"} due this week</div>
         <div class="ov-tile-note">${tasks.top
            ? `Next: ${esc(tasks.top.t.name)} — ${esc(dueLabel(tasks.top.days))}`
            : "All clear — nothing due in the next 7 days."}</div>
         <div class="ov-tile-note dim">${tasks.doneQ} done this quarter</div>`
      : `<div class="ov-tile-note">Couldn't load tasks.</div>`;

    const netBody = net
      ? `<div class="ov-stat ${net.offline ? "warn" : ""}">${net.active}</div>
         <div class="ov-stat-label">active of ${net.total} device${net.total === 1 ? "" : "s"}</div>
         <div class="ov-tile-note">${net.offline
            ? `${net.offline} offline`
            : "All seen devices online."}</div>`
      : `<div class="ov-tile-note">Couldn't load network.</div>`;

    // Weather tile — reuses app-weather.js's WX_INFO/WX_ICON globals.
    let wxHeadIcon = NET_ICON, wxBody;
    const alert = ((Notices.weather && Notices.weather.alerts) || [])[0];
    if (wx && wx.ok !== false && wx.current) {
      const info = (typeof WX_INFO === "function")
        ? WX_INFO(wx.current.code, wx.current.is_day) : { label: "", key: "cloud" };
      if (typeof WX_ICON === "function") wxHeadIcon = WX_ICON(info.key, 26);
      const today = (wx.daily || [])[0] || {};
      const hiLo = (today.hi != null && today.lo != null)
        ? `High ${today.hi}° · Low ${today.lo}°` : "";
      const feels = (wx.current.feels != null) ? ` · feels ${wx.current.feels}°` : "";
      const c = wx.current;
      wxBody =
        `<div class="ov-stat">${c.temp != null ? c.temp + "°" : "—"}</div>
         <div class="ov-stat-label">${esc(info.label)}</div>
         <div class="ov-tile-note">${esc(hiLo)}</div>
         ${alert ? `<div class="ov-tile-note alert">${esc(alert.event)}</div>` : ""}
         <div class="ov-tile-note dim">${esc((wx.name || "") + feels)}</div>`;
    } else {
      wxBody = `<div class="ov-tile-note">Weather unavailable.</div>`;
    }

    grid.innerHTML = "";
    if (cal) grid.appendChild(tile("calendar", CalendarData.icon, "Calendar", cal, ""));
    if (fam) grid.appendChild(tile("family", FamilyData.icon, "Family", fam, ""));
    grid.appendChild(tile("weather", wxHeadIcon, "Weather", wxBody,
      alert && alert.tier !== "info" ? "warn" : ""));
    grid.appendChild(tile("home", TASKS_ICON, "Tasks", tasksBody,
      tasks && tasks.overdue ? "warn" : ""));
    grid.appendChild(tile("network", NET_ICON, "Network", netBody,
      net && net.offline ? "warn" : ""));
  }

  function tile(appId, icon, title, bodyHtml, cls) {
    const t = el(`
      <button class="ov-tile ${cls || ""}" data-go="${esc(appId)}">
        <div class="ov-tile-head"><span class="ov-tile-ico">${icon}</span>
          <span class="ov-tile-title">${esc(title)}</span></div>
        <div class="ov-tile-body">${bodyHtml}</div>
      </button>`);
    t.addEventListener("click", () => { if (typeof switchApp === "function") switchApp(appId); });
    return t;
  }

  function mount(root) {
    root.innerHTML = `
      <div id="ov-photos" aria-hidden="true"></div>
      <main class="app-scroll ov-scroll ov-has-photos"><div class="view-wrap ov-wrap">
        <div class="ov-clock">
          <div id="ov-time" class="ov-time"></div>
          <div id="ov-date" class="ov-date"></div>
          <div id="ov-greet" class="ov-greet"></div>
        </div>
        <div id="ov-tiles" class="ov-tiles"></div>
      </div></main>`;
    tickClock();
    refreshTiles();
    startPhotos(document.getElementById("ov-photos"));
    clockPoll = pollEvery(20 * 1000, tickClock);
    dataPoll = pollEvery(60 * 1000, refreshTiles);
  }

  function unmount() {
    if (clockPoll) { clockPoll.stop(); clockPoll = null; }
    if (dataPoll) { dataPoll.stop(); dataPoll = null; }
    stopPhotos();
  }

  const HOME_ICON =
    '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" ' +
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<path d="M3 11.5 12 4l9 7.5"/><path d="M5 10v9h14v-9"/><path d="M9.5 19v-5h5v5"/></svg>';
  const TASKS_ICON =
    '<svg viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" ' +
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<path d="M8 6h12M8 12h12M8 18h12"/><path d="M3.5 6h.01M3.5 12h.01M3.5 18h.01"/></svg>';
  const NET_ICON =
    '<svg viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" ' +
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<path d="M5 12.5a10 10 0 0 1 14 0"/><path d="M8.5 15.5a5 5 0 0 1 7 0"/>' +
    '<path d="M2 9a15 15 0 0 1 20 0"/><circle cx="12" cy="19" r="1.2" fill="currentColor"/></svg>';

  registerApp({ id: "overview", label: "Home", order: 0, icon: HOME_ICON, mount, unmount });
})();
