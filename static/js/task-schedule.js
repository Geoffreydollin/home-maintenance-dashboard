/* =========================================================================
   Task schedules: describing one in words, and the touch editor for it
   -------------------------------------------------------------------------
   Used by app-home.js. The rules themselves live in scheduler.py; this only
   collects { interval, days_of_week, months } or { frequency: "as_needed" }.
   ========================================================================= */
(function () {
  const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const NAMED = {
    weekly: [1, "weeks"], twice_weekly: [1, "weeks"], monthly: [1, "months"],
    quarterly: [3, "months"], biannual: [6, "months"], annual: [12, "months"],
  };
  const MAX = { days: 365, weeks: 104, months: 60 };
  const DAYS_IN = { days: 1, weeks: 7, months: 30.4 };

  // A task's schedule in the editor's terms.
  function read(task) {
    const custom = task.frequency === "custom" && task.interval;
    const [every, unit] = custom ? [task.interval.every, task.interval.unit]
      : NAMED[task.frequency] || [1, "months"];
    const s = task.schedule || {};
    return {
      asNeeded: task.frequency === "as_needed", every, unit,
      days: (s.days_of_week || [s.day_of_week]).filter((d) => DAYS.includes(d)),
      months: [...(task.months || [])],
    };
  }

  // Six months or more: months are the right time of year, not a season.
  const isLong = (v) => v.every * DAYS_IN[v.unit] >= 180;

  // [3,4,5,10] -> "Mar–May, Oct"; a run may cross New Year.
  function monthText(months) {
    const on = new Set(months);
    const runs = [];
    for (let m = 1; m <= 12; m++) {
      if (!on.has(m) || on.has(m === 1 ? 12 : m - 1)) continue;
      let end = m;
      while (on.has((end % 12) + 1)) end = (end % 12) + 1;
      runs.push(m === end ? MONTHS[m - 1] : `${MONTHS[m - 1]}–${MONTHS[end - 1]}`);
    }
    return runs.join(", ");
  }

  function describe(v) {
    if (v.asNeeded) return "As needed";
    let text;
    if (v.unit === "months" && v.every === 12) text = "Yearly";
    else if (v.unit === "months" && v.every % 12 === 0) text = `Every ${v.every / 12} years`;
    else if (v.every === 1) text = { days: "Daily", weeks: "Weekly", months: "Monthly" }[v.unit];
    else text = `Every ${v.every} ${v.unit}`;
    if (v.unit === "weeks" && v.days.length) {
      text += " on " + DAYS.filter((d) => v.days.includes(d)).map((d) => d.slice(0, 3)).join(" & ");
    }
    if (v.months.length && v.months.length < 12) text += ` · ${monthText(v.months)}`;
    return text;
  }

  /* Open the editor. `task` is an existing task, or null to add one (then
     `categories` fills the category list). onSave(body) gets the API fields. */
  function edit(task, { categories = [], onSave }) {
    const v = task ? read(task)
      : { asNeeded: false, every: 1, unit: "months", days: [], months: [] };
    const chip = (kind, value, label) =>
      `<button class="chip" data-kind="${kind}" data-value="${value}">${label}</button>`;
    openOverlay(`
      <div class="detail-head">
        <h2 class="detail-title">${task ? esc(task.name) : "Add a task"}</h2>
        <button class="btn close" aria-label="Close">&times;</button>
      </div>
      ${task ? "" : `
        <div class="sched-new">
          <input class="osk-input text-field" maxlength="80" placeholder="What needs doing?" aria-label="Task name">
          <select class="field" aria-label="Category">${categories.map((c) =>
            `<option>${esc(c)}</option>`).join("")}</select>
        </div>`}
      <div class="sched-row">
        <span class="sched-label">Every</span>
        <button class="btn sched-step" data-step="-1" aria-label="Less often by one">&minus;</button>
        <span class="sched-num"></span>
        <button class="btn sched-step" data-step="1" aria-label="More by one">+</button>
        ${chip("unit", "days", "Days")}${chip("unit", "weeks", "Weeks")}${chip("unit", "months", "Months")}
        ${chip("unit", "needed", "Only when needed")}
      </div>
      <div class="sched-days">
        <div class="sched-hint">On these days (optional)</div>
        <div class="sched-row">${DAYS.map((d) => chip("day", d, d.slice(0, 3))).join("")}</div>
      </div>
      <div class="sched-months">
        <div class="sched-hint"></div>
        <div class="sched-grid">${MONTHS.map((m, i) => chip("month", i + 1, m)).join("")}</div>
      </div>
      <div class="sched-summary"></div>
      <div class="detail-actions">
        <button class="btn primary sched-save">${task ? "Save schedule" : "Add task"}</button>
        <button class="btn ghost sched-cancel">Cancel</button>
      </div>`,
    (card) => {
      const q = (s) => card.querySelector(s);
      const flip = (list, x) => (list.includes(x) ? list.filter((y) => y !== x) : [...list, x]);

      function paint() {
        q(".sched-num").textContent = v.asNeeded ? "–" : v.every;
        card.querySelectorAll(".sched-step").forEach((b) => { b.disabled = v.asNeeded; });
        card.querySelectorAll(".chip").forEach((c) => {
          const x = c.dataset.value;
          c.classList.toggle("on", {
            unit: x === "needed" ? v.asNeeded : !v.asNeeded && v.unit === x,
            day: v.days.includes(x),
            month: v.months.includes(Number(x)),
          }[c.dataset.kind]);
        });
        q(".sched-days").classList.toggle("hidden", v.asNeeded || v.unit !== "weeks");
        q(".sched-months").classList.toggle("hidden", v.asNeeded);
        q(".sched-months .sched-hint").textContent = isLong(v)
          ? "Best time of year: due mid-month in the months you pick (none = any time)"
          : "Season: paused outside the months you pick (none = all year)";
        q(".sched-summary").textContent = describe(v);
      }

      card.querySelectorAll(".sched-step").forEach((b) => b.addEventListener("click", () => {
        v.every = Math.min(MAX[v.unit], Math.max(1, v.every + Number(b.dataset.step)));
        paint();
      }));
      card.querySelectorAll(".chip").forEach((c) => c.addEventListener("click", () => {
        const x = c.dataset.value;
        if (c.dataset.kind === "day") v.days = flip(v.days, x);
        else if (c.dataset.kind === "month") v.months = flip(v.months, Number(x));
        else {
          v.asNeeded = x === "needed";
          if (!v.asNeeded) { v.unit = x; v.every = Math.min(v.every, MAX[x]); }
        }
        paint();
      }));
      q(".sched-cancel").addEventListener("click", closeOverlay);
      q(".btn.close").addEventListener("click", closeOverlay);
      q(".sched-save").addEventListener("click", () => {
        const body = v.asNeeded ? { frequency: "as_needed" } : {
          interval: { every: v.every, unit: v.unit },
          days_of_week: v.unit === "weeks" ? v.days : [],
          months: v.months.length ? v.months : null,
        };
        if (!task) {
          body.name = q(".text-field").value.trim();
          body.category = q("select.field").value;
          if (!body.name) { toast("Give the task a name first"); return; }
        }
        closeOverlay();
        onSave(body);
      });
      paint();
    });
  }

  window.TaskSchedule = { edit, label: (task) => describe(read(task)) };
})();
