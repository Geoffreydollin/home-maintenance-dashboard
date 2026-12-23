/* =========================================================================
   Calendar — the household's week, colour-coded per person
   -------------------------------------------------------------------------
   Reads /api/calendar on localhost (the backend fetches each person's private
   ICS link; see calendar_feed.py). Read-only: events are edited in the calendar
   they came from. Seven day-columns starting today; Earlier / Later step a week
   at a time, and tapping a name hides or shows that person.

   Shares with the Home overview tile:
     window.CalendarData = { load(start?, days?), eventsOn(data, iso), timeText(e) }
   ========================================================================= */
(function () {
  const DAYS = 7;
  let poll = null;
  let offset = 0;                 // weeks from today
  let hidden = new Set();         // names of people switched off (until you leave)
  let data = null;

  const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${
    String(d.getDate()).padStart(2, "0")}`;
  const addDays = (d, n) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);

  /* ---- Data (shared with the overview tile) ------------------------------ */
  async function load(start, days) {
    const query = start ? `?start=${start}&days=${days}` : "";
    const res = await fetch("/api/calendar" + query);
    if (!res.ok) throw new Error("HTTP " + res.status);
    return res.json();
  }
  // The last local day an event touches. Ending exactly at midnight doesn't
  // count as touching the next day.
  function lastDay(e) {
    if (e.all_day || e.end === e.start) return e.end.slice(0, 10);
    return iso(new Date(new Date(e.end).getTime() - 1000));
  }
  const eventsOn = (d, day) =>
    d.events.filter((e) => e.start.slice(0, 10) <= day && lastDay(e) >= day);
  const clock = (s) => new Date(s).toLocaleTimeString(undefined,
    { hour: "numeric", minute: "2-digit" });
  const timeText = (e) => (e.all_day ? "All day" : clock(e.start));

  window.CalendarData = { load, eventsOn, timeText };

  /* ---- Detail overlay ---------------------------------------------------- */
  function whenText(e) {
    const long = { weekday: "long", month: "long", day: "numeric" };
    const from = parseDate(e.start.slice(0, 10)).toLocaleDateString(undefined, long);
    const to = parseDate(lastDay(e)).toLocaleDateString(undefined, long);
    if (e.all_day) return from === to ? `${from}, all day` : `${from} to ${to}`;
    if (e.end === e.start) return `${from}, ${clock(e.start)}`;
    return from === to ? `${from}, ${clock(e.start)} to ${clock(e.end)}`
      : `${from}, ${clock(e.start)} to ${to}, ${clock(e.end)}`;
  }
  function showEvent(e) {
    const who = data.calendars[e.calendar];
    openOverlay(`
      <div class="detail-head">
        <h2 class="detail-title">${esc(e.title)}</h2>
        <button class="btn close" aria-label="Close">&times;</button>
      </div>
      <div class="cal-detail">${esc(whenText(e))}</div>
      ${e.location ? `<div class="cal-detail dim">${esc(e.location)}</div>` : ""}
      <div class="cal-detail"><span class="cal-dot" style="background:${esc(who.color)}"></span>${
        esc(who.name)}</div>`,
    (card) => card.querySelector(".close").addEventListener("click", closeOverlay));
  }

  /* ---- Render ------------------------------------------------------------ */
  function render(root) {
    const people = root.querySelector(".cal-people");
    const grid = root.querySelector(".cal-grid");
    const note = root.querySelector(".cal-note");
    people.innerHTML = ""; grid.innerHTML = ""; note.textContent = "";

    if (!data) { note.textContent = "Couldn't load the calendar. It'll retry shortly."; return; }
    root.querySelector(".cal-nav").classList.toggle("hidden", !data.configured);
    if (!data.configured) {
      note.innerHTML = `No calendars yet. On the Pi, run <code>add_calendar.py</code>
        once for each person (see the README).`;
      return;
    }
    const first = parseDate(data.start), last = addDays(first, data.days - 1);
    const short = { month: "short", day: "numeric" };
    root.querySelector(".cal-range").textContent =
      `${first.toLocaleDateString(undefined, short)} – ${last.toLocaleDateString(undefined, short)}`;
    root.querySelector(".cal-today").disabled = offset === 0;

    for (const who of data.calendars) {
      const chip = el(`<button class="cal-person${hidden.has(who.name) ? " off" : ""}">
        <span class="cal-dot" style="background:${esc(who.color)}"></span>${esc(who.name)}</button>`);
      chip.addEventListener("click", () => {
        if (!hidden.delete(who.name)) hidden.add(who.name);
        render(root);
      });
      people.appendChild(chip);
    }
    const failing = data.calendars.filter((c) => c.error).map((c) => c.name);
    if (failing.length) {
      note.textContent = `Couldn't refresh ${failing.join(", ")}. Showing the last copy, if there is one.`;
    } else if (data.loading) note.textContent = "Loading calendars…";

    for (let i = 0; i < data.days; i++) {
      const day = addDays(first, i), key = iso(day);
      const col = el(`<section class="cal-day${key === data.today ? " is-today" : ""}">
          <div class="cal-day-head"><span class="cal-dow">${key === data.today ? "Today"
            : esc(day.toLocaleDateString(undefined, { weekday: "short" }))}</span>
            <span class="cal-num">${day.getDate()}</span></div>
          <div class="cal-events"></div></section>`);
      const box = col.querySelector(".cal-events");
      for (const e of eventsOn(data, key)) {
        const who = data.calendars[e.calendar];
        if (hidden.has(who.name)) continue;
        const past = !e.all_day && new Date(e.end) < new Date();
        const startsToday = e.start.slice(0, 10) === key;
        const b = el(`<button class="cal-event${past ? " past" : ""}" style="--who:${esc(who.color)}">
            <span class="cal-time">${esc(startsToday || e.all_day ? timeText(e) : "Continues")}</span>
            <span class="cal-title">${esc(e.title)}</span></button>`);
        b.addEventListener("click", () => showEvent(e));
        box.appendChild(b);
      }
      grid.appendChild(col);
    }
  }

  async function refresh(root) {
    const want = offset;
    let next = null;
    try { next = await load(iso(addDays(new Date(), want * 7)), DAYS); } catch (e) { /* null */ }
    if (want !== offset || !root.querySelector(".cal-grid")) return;   // moved on meanwhile
    // Keep showing this week if one refresh fails; never mislabel another week.
    if (next || !data || data.offset !== want) data = next && { ...next, offset: want };
    render(root);
    if (next && next.loading) {
      setTimeout(() => { if (poll && want === offset) refresh(root); }, 3000);
    }
  }

  function mount(root) {
    offset = 0; hidden = new Set(); data = null;
    root.innerHTML = `
      <header class="topbar">
        <div class="topbar-left"><h1>Calendar</h1><span class="today cal-range"></span></div>
        <div class="cal-people"></div>
        <div class="cal-nav">
          <button class="btn cal-prev">Earlier</button>
          <button class="btn cal-today">Today</button>
          <button class="btn cal-next">Later</button>
        </div>
      </header>
      <main class="app-scroll cal-scroll">
        <div class="cal-note"></div><div class="cal-grid"></div>
      </main>`;
    const go = (n) => { offset = n; refresh(root); };
    root.querySelector(".cal-prev").addEventListener("click", () => go(offset - 1));
    root.querySelector(".cal-today").addEventListener("click", () => go(0));
    root.querySelector(".cal-next").addEventListener("click", () => go(offset + 1));
    poll = pollEvery(60 * 1000, () => refresh(root));   // cached server-side
  }
  function unmount() { if (poll) { poll.stop(); poll = null; } }

  const ICON =
    '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" ' +
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<rect x="3.5" y="5" width="17" height="15.5" rx="2"/><path d="M3.5 10h17M8 2.8V7M16 2.8V7"/></svg>';
  window.CalendarData.icon = ICON;

  registerApp({ id: "calendar", label: "Calendar", order: 5, icon: ICON, mount, unmount });
})();
