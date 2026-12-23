/* =========================================================================
   Home Maintenance app
   -------------------------------------------------------------------------
   The original single-purpose dashboard, now packaged as a kiosk app that the
   shell (core.js) mounts into #app-root. Behavior is unchanged: Due Soon /
   Upcoming / Log / Settings, complete / trigger / patch, detail overlay with
   how-to videos. Shared helpers (el, esc, toast, api, date fns, overlay) come
   from core.js.
   ========================================================================= */
(function () {
  const PRIORITY_ORDER = { critical: 0, high: 1, medium: 2, low: 3 };
  const DIY_LABEL = { diy: "DIY", hire: "HIRE", either: "EITHER" };

  const state = {
    today: null, // Date (local midnight)
    tasks: [],
    history: [],
    view: "dashboard",
    upcomingMode: "buckets", // "buckets" | "month"
  };
  let refreshTimer = null;

  /* ---- Due-date logic --------------------------------------------------- */
  function dueInfo(task) {
    if (!task.next_due) return { days: null, label: "No date set", cls: "normal" };
    const due = parseDate(task.next_due);
    const days = daysBetween(state.today, due);
    let label, cls;
    if (days < 0) { label = `Overdue by ${-days} day${-days === 1 ? "" : "s"}`; cls = "overdue"; }
    else if (days === 0) { label = "Due today"; cls = "soon"; }
    else if (days === 1) { label = "Due tomorrow"; cls = "soon"; }
    else if (days <= 7) { label = `Due in ${days} days`; cls = "soon"; }
    else { label = `Due in ${days} days`; cls = "normal"; }
    return { days, label, cls };
  }
  function lastDone(taskId) {
    const entries = state.history.filter((h) => h.task_id === taskId);
    if (!entries.length) return null;
    return entries.reduce((a, b) => (a.completed_at > b.completed_at ? a : b)).completed_at;
  }
  function completedToday(task) {
    // True if the task's most recent completion was today. Such tasks are
    // "handled for now" and drop off the Due Soon dashboard until they next
    // come due -- without this, a weekly / twice-weekly task reschedules to
    // within 7 days and never leaves "Due this week".
    const last = lastDone(task.id);
    if (!last) return false;
    return daysBetween(state.today, parseDate(last.slice(0, 10))) === 0;
  }

  /* ---- Date + ring helpers ---------------------------------------------- */
  function isoFromDate(d) {
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    return `${y}-${m}-${day}`;
  }
  function snoozeTarget(task, kind) {
    // Defer from the task's own due date, but from today if it's already overdue
    // (so a snooze always moves it into the future).
    const info = dueInfo(task);
    const base = (info.days !== null && info.days < 0) || !task.next_due
      ? new Date(state.today) : parseDate(task.next_due);
    if (kind === "week") base.setDate(base.getDate() + 7);
    else base.setMonth(base.getMonth() + 1);
    return isoFromDate(base);
  }
  function completionsSince(fromDate) {
    return state.history.filter((h) => new Date(h.completed_at) >= fromDate).length;
  }
  function ringSvg(fraction, centerText) {
    const f = Math.max(0, Math.min(1, fraction || 0));
    const r = 26, c = 2 * Math.PI * r;
    const off = c * (1 - f);
    return `<svg class="ring" viewBox="0 0 64 64" width="64" height="64" aria-hidden="true">
      <circle cx="32" cy="32" r="${r}" class="ring-track"/>
      <circle cx="32" cy="32" r="${r}" class="ring-fill"
        stroke-dasharray="${c.toFixed(1)}" stroke-dashoffset="${off.toFixed(1)}"/>
      <text x="32" y="32" class="ring-text">${esc(centerText)}</text></svg>`;
  }

  /* ---- API -------------------------------------------------------------- */
  async function loadState() {
    const res = await fetch("/api/state");
    const data = await res.json();
    state.today = parseDate(data.today);
    state.tasks = data.tasks;
    state.history = data.history;
  }

  /* ---- Badges / chips --------------------------------------------------- */
  function badges(task) {
    let html = `<span class="badge prio-${task.priority}">${esc(task.priority)}</span>`;
    html += `<span class="badge ${task.diy_status}">${DIY_LABEL[task.diy_status]}</span>`;
    if (task.florida_specific) html += `<span class="badge fl">FL</span>`;
    return html;
  }

  // Small clock glyph (inline SVG so it doesn't depend on an emoji font being
  // installed on the Pi's minimal image).
  const CLOCK_SVG =
    '<svg class="time-ico" viewBox="0 0 24 24" width="13" height="13" fill="none" ' +
    'stroke="currentColor" stroke-width="2.2" stroke-linecap="round" ' +
    'stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/>' +
    '<path d="M12 7.5v4.8l3 1.8"/></svg>';

  // How far through its interval a task is: empty and green just after it was
  // done, full and red once it's due.
  function urgencyBar(task) {
    const { days } = dueInfo(task);
    if (days === null || !task.interval_days || task.paused) return "";
    const used = Math.max(0.03, Math.min(1, 1 - days / task.interval_days));
    return `<div class="urgency" aria-hidden="true"><i style="width:${Math.round(used * 100)}%;` +
      `background:hsl(${Math.round(145 * (1 - used))} 72% 55%)"></i></div>`;
  }

  function pausedChip(task) {
    return task.paused ? `<span class="badge paused">Paused for the season</span>` : "";
  }

  function timeChip(task) {
    if (!task.time_estimate) return "";
    return `<span class="time" title="Estimated time">${CLOCK_SVG}${esc(task.time_estimate)}</span>`;
  }

  /* ---- Task card -------------------------------------------------------- */
  function taskCard(task) {
    const info = dueInfo(task);
    const overdue = info.days !== null && info.days < 0;
    const card = el(`
      <div class="card prio-${task.priority} ${overdue ? "is-overdue" : ""}">
        <div class="card-body">
          <div class="card-title">${esc(task.name)}</div>
          <div class="card-meta">
            <span class="due ${info.cls}">${overdue ? "OVERDUE · " : ""}${esc(info.label)}</span>
            ${timeChip(task)}
            <span class="cat">${esc(task.category)}</span>
            ${badges(task)}${pausedChip(task)}
          </div>
          ${urgencyBar(task)}
        </div>
        <button class="card-complete" aria-label="Mark complete">
          <span class="check">&#10003;</span>Done
        </button>
      </div>`);
    card.querySelector(".card-body").addEventListener("click", () => openDetail(task.id));
    card.querySelector(".card-complete").addEventListener("click", (e) => {
      e.stopPropagation();
      // Optimistic: fade the card out at once so the tap feels instant; the
      // server round-trip + re-render (which drops the completed task) follows.
      card.classList.add("is-completing");
      completeTask(task.id);
    });
    return card;
  }

  /* ---- Sorting / grouping ----------------------------------------------- */
  function sortByDueThenPriority(a, b) {
    const da = dueInfo(a).days, db = dueInfo(b).days;
    if (da !== db) return da - db;
    return PRIORITY_ORDER[a.priority] - PRIORITY_ORDER[b.priority];
  }
  function activeDated() {
    return state.tasks.filter((t) => t.active && t.next_due);
  }

  /* ---- Views ------------------------------------------------------------ */
  function renderDashboard(main) {
    document.getElementById("home-view-title").textContent = "Due Soon";
    const dated = activeDated().filter((t) => !completedToday(t));
    const week = dated.filter((t) => dueInfo(t).days <= 7).sort(sortByDueThenPriority);
    const month = dated
      .filter((t) => { const d = dueInfo(t).days; return d >= 8 && d <= 30; })
      .sort(sortByDueThenPriority);

    // Spotlight the single most urgent task actually due within 7 days. If
    // nothing is due that soon, show a positive "all caught up" banner instead
    // of promoting a far-off task. Either way, drop the hero from the lists.
    const caughtUp = week.length === 0;
    const hero = week[0] || null;
    if (hero) main.appendChild(heroCard(hero));
    else if (caughtUp) main.appendChild(caughtUpCard());
    const notHero = (t) => !hero || t.id !== hero.id;

    const overdue = week.filter((t) => dueInfo(t).days < 0 && notHero(t));
    const thisWeek = week.filter((t) => dueInfo(t).days >= 0 && notHero(t));
    const monthRest = month.filter(notHero);

    if (overdue.length) {
      main.appendChild(sectionHead("Overdue", overdue.length, true));
      main.appendChild(cardList(overdue));
    }
    if (!caughtUp) {
      main.appendChild(sectionHead("Due this week", thisWeek.length));
      if (thisWeek.length) main.appendChild(cardList(thisWeek));
      else main.appendChild(el(`<div class="empty-note">Nothing else due in the next 7 days.</div>`));
    }

    main.appendChild(sectionHead("Due within 30 days", monthRest.length));
    if (monthRest.length) main.appendChild(cardList(monthRest));
    else main.appendChild(el(`<div class="empty-note">Nothing due in 8–30 days.</div>`));
  }

  /* ---- "Next up" hero (the single most urgent task) --------------------- */
  function heroCard(task) {
    const info = dueInfo(task);
    const overdue = info.days !== null && info.days < 0;
    const card = el(`
      <div class="hero-card prio-${task.priority} ${overdue ? "is-overdue" : ""}">
        <div class="hero-main">
          <div class="hero-eyebrow">Next up</div>
          <div class="hero-title">${esc(task.name)}</div>
          <div class="hero-meta">
            <span class="due ${info.cls}">${overdue ? "OVERDUE · " : ""}${esc(info.label)}</span>
            ${timeChip(task)}
            <span class="cat">${esc(task.category)}</span>
            ${badges(task)}
          </div>
          ${urgencyBar(task)}
        </div>
        <button class="card-complete hero-complete" aria-label="Mark complete">
          <span class="check">&#10003;</span>Done
        </button>
      </div>`);
    card.querySelector(".hero-main").addEventListener("click", () => openDetail(task.id));
    card.querySelector(".hero-complete").addEventListener("click", (e) => {
      e.stopPropagation();
      card.classList.add("is-completing");
      completeTask(task.id);
    });
    return card;
  }

  // A big circled check for the "all caught up" banner (inline SVG, not emoji).
  const CHECK_SVG =
    '<svg viewBox="0 0 24 24" width="54" height="54" fill="none" stroke="currentColor" ' +
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<circle cx="12" cy="12" r="9"/><path d="M8.5 12.5l2.4 2.4 4.6-5"/></svg>';

  function caughtUpCard() {
    return el(`
      <div class="hero-card caught-up">
        <div class="hero-main">
          <div class="hero-eyebrow">All caught up</div>
          <div class="hero-title">Nothing due in the next 7 days</div>
          <div class="hero-meta"><span class="due normal">Enjoy the quiet — anything coming up is listed below.</span></div>
        </div>
        <div class="caught-check">${CHECK_SVG}</div>
      </div>`);
  }

  function renderUpcoming(main) {
    document.getElementById("home-view-title").textContent = "Upcoming (30+ days)";
    const upcoming = activeDated().filter((t) => dueInfo(t).days > 30);

    main.appendChild(upcomingToggle());

    if (!upcoming.length) {
      main.appendChild(sectionHead("Upcoming (more than 30 days out)", 0));
      main.appendChild(el(`<div class="empty-note">Nothing scheduled beyond 30 days.</div>`));
      return;
    }

    if (state.upcomingMode === "month") renderUpcomingByMonth(main, upcoming);
    else renderUpcomingByBucket(main, upcoming);
  }

  function upcomingToggle() {
    const wrap = el(`<div class="subtoggle" role="group" aria-label="Group upcoming by">
      <button class="subtoggle-btn" data-mode="buckets">By timeframe</button>
      <button class="subtoggle-btn" data-mode="month">By month</button>
    </div>`);
    wrap.querySelectorAll(".subtoggle-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.mode === state.upcomingMode);
      b.addEventListener("click", () => {
        if (state.upcomingMode === b.dataset.mode) return;
        state.upcomingMode = b.dataset.mode;
        render();
      });
    });
    return wrap;
  }

  function renderUpcomingByBucket(main, upcoming) {
    const buckets = [
      { label: "Due in 31–60 days", test: (d) => d > 30 && d <= 60 },
      { label: "Due in 61–90 days", test: (d) => d > 60 && d <= 90 },
      { label: "Due in 90+ days",   test: (d) => d > 90 },
    ];
    for (const b of buckets) {
      const items = upcoming
        .filter((t) => b.test(dueInfo(t).days))
        .sort(sortByDueThenPriority);
      main.appendChild(sectionHead(b.label, items.length));
      if (items.length) main.appendChild(cardList(items));
      else main.appendChild(el(`<div class="empty-note">Nothing in this window.</div>`));
    }
  }

  function renderUpcomingByMonth(main, upcoming) {
    // Group by the calendar month of next_due, in chronological order.
    const groups = new Map(); // "YYYY-MM" -> { label, items }
    for (const t of [...upcoming].sort(sortByDueThenPriority)) {
      const d = parseDate(t.next_due);
      const key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
      if (!groups.has(key)) {
        groups.set(key, {
          label: d.toLocaleDateString(undefined, { month: "long", year: "numeric" }),
          items: [],
        });
      }
      groups.get(key).items.push(t);
    }
    for (const key of [...groups.keys()].sort()) {
      const g = groups.get(key);
      main.appendChild(sectionHead(g.label, g.items.length));
      main.appendChild(cardList(g.items));
    }
  }

  function progressStrip() {
    const today = state.today;
    const qStart = new Date(today.getFullYear(), Math.floor(today.getMonth() / 3) * 3, 1);
    const yStart = new Date(today.getFullYear(), 0, 1);
    const doneQ = completionsSince(qStart);
    const doneY = completionsSince(yStart);
    const overdueCount = activeDated()
      .filter((t) => !completedToday(t) && dueInfo(t).days < 0).length;
    // "Caught-up" rate: completed vs completed+still-overdue this quarter.
    const frac = (doneQ + overdueCount) > 0 ? doneQ / (doneQ + overdueCount) : (doneQ > 0 ? 1 : 0);
    return el(`<div class="progress-strip">
      ${ringSvg(frac, String(doneQ))}
      <div class="progress-text">
        <div class="progress-head">${doneQ} done this quarter</div>
        <div class="progress-sub">${doneY} this year · ${overdueCount} overdue now</div>
      </div></div>`);
  }

  function renderHistory(main) {
    document.getElementById("home-view-title").textContent = "Completion Log";
    const names = Object.fromEntries(state.tasks.map((t) => [t.id, t.name]));
    const entries = [...state.history].sort((a, b) =>
      a.completed_at < b.completed_at ? 1 : -1);
    main.appendChild(progressStrip());
    main.appendChild(sectionHead("Completed tasks", entries.length));
    if (!entries.length) {
      main.appendChild(el(`<div class="empty-note">No tasks completed yet.</div>`));
      return;
    }
    const wrap = el(`<div class="cards loglist"></div>`);
    for (const h of entries) {
      wrap.appendChild(el(`
        <div class="log-row">
          <span class="log-name">${esc(names[h.task_id] || h.task_id)}</span>
          <span class="log-date">${esc(fmtDateTime(h.completed_at))}</span>
        </div>`));
    }
    main.appendChild(wrap);
  }

  function renderSettings(main) {
    document.getElementById("home-view-title").textContent = "Settings";

    const byCat = {};
    for (const t of [...state.tasks].sort((a, b) => a.name.localeCompare(b.name))) {
      (byCat[t.category] ||= []).push(t);
    }

    main.appendChild(el(`<div class="empty-note">
      Manage every task here — change DIY/Hire, priority or schedule, remove
      tasks from the plan, or trigger an as-needed task onto the dashboard.
    </div>`));

    const add = el(`<button class="btn primary add-task">+ Add a task</button>`);
    add.addEventListener("click", () => TaskSchedule.edit(null, {
      categories: Object.keys(byCat).sort(),
      onSave: async (body) => {
        const task = await api("/api/tasks", "POST", body);
        await refresh();
        toast(task.next_due ? `Added · first due ${fmtDate(task.next_due)}` : "Added");
      },
    }));
    main.appendChild(add);

    for (const cat of Object.keys(byCat).sort()) {
      const block = el(`<div class="settings-cat"><h3>${esc(cat)}</h3></div>`);
      for (const t of byCat[cat]) block.appendChild(settingRow(t));
      main.appendChild(block);
    }
  }

  function settingRow(task) {
    const row = el(`
      <div class="setting-row ${task.active ? "" : "inactive"}">
        <span class="name">${esc(task.name)}${task.active ? "" : " (removed)"}</span>
        <div class="controls"></div>
      </div>`);
    const controls = row.querySelector(".controls");

    if (task.active) {
      controls.appendChild(selectField(task, "diy_status",
        { diy: "DIY", hire: "Hire", either: "Either" }));
      controls.appendChild(selectField(task, "priority",
        { critical: "Critical", high: "High", medium: "Medium", low: "Low" }));
      const when = el(`<button class="small-btn sched-btn">${esc(TaskSchedule.label(task))}</button>`);
      when.addEventListener("click", () => editSchedule(task));
      controls.appendChild(when);

      if (task.frequency === "as_needed" && !task.next_due) {
        const go = el(`<button class="small-btn go">Add to dashboard</button>`);
        go.addEventListener("click", async () => {
          await api(`/api/tasks/${task.id}/trigger`);
          await refresh();
          toast("Added to dashboard");
        });
        controls.appendChild(go);
      }

      const rm = el(`<button class="small-btn danger">Remove</button>`);
      rm.addEventListener("click", () => patchTask(task.id, { active: false }, "Removed from plan"));
      controls.appendChild(rm);
    } else {
      const restore = el(`<button class="small-btn go">Restore</button>`);
      restore.addEventListener("click", () => patchTask(task.id, { active: true }, "Restored"));
      controls.appendChild(restore);
    }
    return row;
  }

  function editSchedule(task) {
    TaskSchedule.edit(task, {
      onSave: async (body) => {
        const t = await api(`/api/tasks/${task.id}`, "PATCH", body);
        await refresh();
        toast(t.next_due ? `Schedule saved · next due ${fmtDate(t.next_due)}` : "Schedule saved");
      },
    });
  }

  function selectField(task, field, options) {
    const sel = el(`<select class="field" aria-label="${field}"></select>`);
    for (const [val, label] of Object.entries(options)) {
      const opt = document.createElement("option");
      opt.value = val;
      opt.textContent = label;
      if (task[field] === val) opt.selected = true;
      sel.appendChild(opt);
    }
    sel.addEventListener("change", () => patchTask(task.id, { [field]: sel.value }, "Updated"));
    return sel;
  }

  /* ---- Shared render bits ----------------------------------------------- */
  function sectionHead(label, count, overdue = false) {
    return el(`<div class="section-head ${overdue ? "overdue-head" : ""}">
      ${esc(label)}<span class="count">${count}</span></div>`);
  }
  function cardList(tasks) {
    const wrap = el(`<div class="cards"></div>`);
    for (const t of tasks) wrap.appendChild(taskCard(t));
    return wrap;
  }

  /* ---- Detail overlay --------------------------------------------------- */
  function openDetail(taskId) {
    const task = state.tasks.find((t) => t.id === taskId);
    if (!task) return;
    const info = dueInfo(task);
    const done = lastDone(taskId);

    openOverlay(`
      <div class="detail-head">
        <h2 class="detail-title">${esc(task.name)}</h2>
        <button class="btn close" id="detail-close" aria-label="Close">&times;</button>
      </div>
      <div class="detail-meta">${badges(task)}</div>
      ${task.description ? `<div class="detail-desc">${esc(task.description)}</div>` : ""}
      <div class="detail-row"><span class="label">Category</span><span>${esc(task.category)}</span></div>
      <div class="detail-row"><span class="label">Schedule</span><span>${esc(TaskSchedule.label(task))}</span></div>
      ${task.time_estimate ? `<div class="detail-row"><span class="label">Time estimate</span><span>${esc(task.time_estimate)}</span></div>` : ""}
      <div class="detail-row"><span class="label">Next due</span><span class="due ${info.cls}">${task.next_due ? esc(fmtDate(task.next_due)) + " · " : ""}${esc(info.label)}</span>${pausedChip(task)}</div>
      <div class="detail-row"><span class="label">Last done</span><span>${done ? esc(fmtDateTime(done)) : "Never recorded"}</span></div>
      <div class="detail-actions" id="detail-actions"></div>`,
    (card) => {
      const actions = card.querySelector("#detail-actions");

      if (task.video_url) {
        const v = el(`<button class="btn video">▶ Watch how-to video</button>`);
        v.addEventListener("click", () => {
          const idMatch = task.video_url.match(/(?:v=|youtu\.be\/)([\w-]+)/);
          const embedId = idMatch ? idMatch[1] : null;
          if (!embedId) { window.open(task.video_url, "_blank", "noopener"); return; }
          const wrap = el(`<div class="video-embed"></div>`);
          const frame = document.createElement("iframe");
          frame.src = `https://www.youtube.com/embed/${embedId}?autoplay=1`;
          frame.allow = "autoplay; encrypted-media; picture-in-picture";
          frame.allowFullscreen = true;
          wrap.appendChild(frame);
          const closeBtn = el(`<button class="btn ghost video-embed-close">&larr; Back to task</button>`);
          closeBtn.addEventListener("click", () => { wrap.remove(); closeBtn.remove(); });
          actions.parentElement.appendChild(wrap);
          actions.parentElement.appendChild(closeBtn);
        });
        actions.appendChild(v);
      }

      if (task.next_due) {
        const c = el(`<button class="btn primary">&#10003; Mark complete</button>`);
        c.addEventListener("click", () => { closeOverlay(); completeTask(task.id); });
        actions.appendChild(c);
      } else if (task.frequency === "as_needed") {
        const g = el(`<button class="btn primary">+ Add to dashboard</button>`);
        g.addEventListener("click", async () => {
          closeOverlay();
          await api(`/api/tasks/${task.id}/trigger`);
          await refresh();
          toast("Added to dashboard");
        });
        actions.appendChild(g);
      }
      const when = el(`<button class="btn">Change schedule</button>`);
      when.addEventListener("click", () => editSchedule(task));
      actions.appendChild(when);

      // One-tap snooze / reschedule (no keyboard needed).
      if (task.next_due) {
        const row = el(`<div class="snooze-row"><span class="snooze-label">Snooze</span></div>`);
        for (const [kind, label] of [["week", "+1 week"], ["month", "+1 month"]]) {
          const b = el(`<button class="btn ghost snooze-btn">${label}</button>`);
          b.addEventListener("click", async () => {
            const target = snoozeTarget(task, kind);
            closeOverlay();
            await patchTask(task.id, { next_due: target }, `Snoozed to ${fmtDate(target)}`);
          });
          row.appendChild(b);
        }
        actions.parentElement.appendChild(row);
      }

      card.querySelector("#detail-close").addEventListener("click", closeOverlay);
    });
  }

  /* ---- Mutations -------------------------------------------------------- */
  async function completeTask(taskId) {
    const task = state.tasks.find((t) => t.id === taskId);
    const prevDue = task ? (task.next_due || null) : null; // for Undo
    await api(`/api/tasks/${taskId}/complete`);
    await refresh();
    const updated = state.tasks.find((t) => t.id === taskId);
    const msg = (task && task.frequency !== "as_needed" && updated && updated.next_due)
      ? `Done · next due ${fmtDate(updated.next_due)}`
      : "Marked complete";
    // Offer a brief Undo — easy to mis-tap "Done" on a finger-operated kiosk.
    toast(msg, {
      actionLabel: "Undo",
      duration: 6000,
      onAction: async () => {
        await api(`/api/tasks/${taskId}/uncomplete`, "POST", { next_due: prevDue });
        await refresh();
        toast("Completion undone");
      },
    });
  }
  async function patchTask(taskId, body, msg) {
    await api(`/api/tasks/${taskId}`, "PATCH", body);
    await refresh();
    toast(msg);
  }

  /* ---- Router / refresh ------------------------------------------------- */
  function render() {
    const main = document.getElementById("home-main");
    if (!main) return; // unmounted
    main.innerHTML = "";
    main.scrollTop = 0;
    document.querySelectorAll(".navbtn").forEach((b) =>
      b.classList.toggle("active", b.dataset.view === state.view));
    const wrap = el(`<div class="view-wrap"></div>`);
    main.appendChild(wrap);
    ({
      dashboard: renderDashboard,
      upcoming: renderUpcoming,
      history: renderHistory,
      settings: renderSettings,
    }[state.view] || renderDashboard)(wrap);
  }
  async function refresh() {
    await loadState();
    render();
  }
  function setView(view) {
    state.view = view;
    render();
  }

  /* ---- App lifecycle (shell hooks) -------------------------------------- */
  function mount(root) {
    root.innerHTML = `
      <header class="topbar">
        <div class="topbar-left">
          <h1 id="home-view-title">Home Maintenance</h1>
          <span id="home-today-label" class="today"></span>
        </div>
        <nav class="topbar-nav">
          <button class="navbtn" data-view="dashboard">Due Soon</button>
          <button class="navbtn" data-view="upcoming">Upcoming</button>
          <button class="navbtn" data-view="history">Log</button>
          <button class="navbtn icon" data-view="settings" aria-label="Settings">&#9881;</button>
        </nav>
      </header>
      <main id="home-main" class="app-scroll"></main>`;
    root.querySelectorAll(".navbtn").forEach((b) =>
      b.addEventListener("click", () => setView(b.dataset.view)));

    state.view = "dashboard";
    (async function init() {
      await loadState();
      const label = document.getElementById("home-today-label");
      if (label) {
        label.textContent = state.today.toLocaleDateString(undefined,
          { weekday: "long", month: "long", day: "numeric" });
      }
      render();
    })();

    // The kiosk runs 24/7; re-fetch hourly so the day rolls over on its own.
    refreshTimer = setInterval(refresh, 60 * 60 * 1000);
  }

  function unmount() {
    if (refreshTimer) { clearInterval(refreshTimer); refreshTimer = null; }
  }

  /* ---- App-bar badge: how many tasks are due within 7 days -------------- */
  // Lightweight, independent of mount state: fetch /api/state and count. Any
  // overdue task flips the badge to the warn colour.
  async function badge() {
    try {
      const res = await fetch("/api/state");
      const data = await res.json();
      const today = parseDate(data.today);
      let count = 0, overdue = false;
      for (const t of data.tasks) {
        if (!t.active || !t.next_due) continue;
        const days = daysBetween(today, parseDate(t.next_due));
        // mirror completedToday(): drop tasks finished today
        const last = (data.history || [])
          .filter((h) => h.task_id === t.id)
          .reduce((a, b) => (a && a.completed_at > b.completed_at ? a : b), null);
        const doneToday = last && daysBetween(today, parseDate(last.completed_at.slice(0, 10))) === 0;
        if (doneToday) continue;
        if (days <= 7) { count++; if (days < 0) overdue = true; }
      }
      if (typeof setHealth === "function") setHealth("tasks", overdue ? "warn" : "ok");
      return { count, warn: overdue };
    } catch (e) { return null; }
  }

  // List icon for the app-switcher bar.
  const ICON =
    '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" ' +
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<path d="M8 6h12M8 12h12M8 18h12"/><path d="M3.5 6h.01M3.5 12h.01M3.5 18h.01"/></svg>';

  registerApp({ id: "home", label: "Tasks", order: 10, icon: ICON, mount, unmount, badge });
})();
