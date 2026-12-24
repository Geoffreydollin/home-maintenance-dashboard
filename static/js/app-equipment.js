/* =========================================================================
   Equipment: the big things that wear out, and when to budget for new ones
   -------------------------------------------------------------------------
   Three tabs: the ten-year plan with a card per item, the service history (who
   fixed what, when), and home facts (home-facts.js). Every change is a POST to
   /api/equipment, which answers with the whole new state and does all the sums
   (see equipment.py).
   ========================================================================= */
(function () {
  const ICON = '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" ' +
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<rect x="5" y="2.5" width="14" height="19" rx="2"/><circle cx="12" cy="13.5" r="4"/>' +
    '<path d="M8.5 6h1M12 6h3.5"/></svg>';

  let data = null, root = null, poll = null, tab = "plan";

  const MAX_COST = 500000;   // as in equipment.py
  const money = (n) => "$" + n.toLocaleString("en-US");
  // The plan is a rough guess, so its totals shouldn't look exact.
  const about = (n) => money(n >= 10000 ? Math.round(n / 500) * 500 : Math.round(n / 50) * 50);
  const years = (n) => `${n} year${n === 1 ? "" : "s"}`;

  async function act(action, fields) {
    let out = null;
    try { out = await api("/api/equipment", "POST", { action, ...fields }); } catch (e) { /* backend down */ }
    if (!out || out.error) { toast("That didn't save. Please try again."); return false; }
    data = out;
    render();
    return true;
  }

  /* ---- Rendering --------------------------------------------------------- */
  function render() {
    if (!root || !data) return;
    const main = root.querySelector("main");
    root.querySelectorAll(".navbtn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
    const add = root.querySelector(".eq-add");
    add.textContent = { plan: "+ Add", history: "+ Log work", facts: "+ Add a fact" }[tab];
    add.classList.toggle("hidden", tab === "plan" && !data.items.length);
    if (tab === "facts") return HomeFacts.show(main);
    if (tab === "history") return renderHistory(main);
    if (!data.items.length) {
      main.innerHTML = `<div class="eq-empty"><h2>See big replacements coming</h2>
        <p>Pick what you have, add roughly when each was installed, and this shows
           what's likely to need replacing over the next ten years and what to set aside.</p>
        <button class="btn primary">Choose what you have</button></div>`;
      main.querySelector(".btn").addEventListener("click", choose);
      return;
    }
    const undated = data.items.filter((i) => !i.due), dated = data.items.filter((i) => i.due);
    main.replaceChildren(
      ...(dated.length ? [plan()] : []),
      ...(undated.length ? [heading("When were these installed?", "A guess is fine."), cards(undated)] : []),
      ...(dated.length ? [heading("Everything, soonest first"), cards(dated)] : []));
  }

  const heading = (text, hint = "") =>
    el(`<h2 class="eq-head">${esc(text)} <span>${esc(hint)}</span></h2>`);

  function plan() {
    const byId = Object.fromEntries(data.items.map((i) => [i.id, i]));
    // An average alone would mislead: a costly year can come long before that
    // much has been saved, so name it too.
    const costly = data.years.filter((y) => y.cost).sort((a, b) => b.cost - a.cost);
    const average = !costly.length ? "" : `That averages about ${about(data.per_year)} a year` + (costly.length > 1
      ? `, but ${costly[0].year === data.this_year ? "the most is due now" : `${costly[0].year} is the big one`}.` : ".");
    const box = el(`<section class="eq-plan">
      <div class="eq-sum"><strong>${data.total ? `About ${about(data.total)}` : "Nothing big"}</strong>
        <span>likely over the next ten years. ${average}</span></div>
      <div class="eq-years">${data.years.map((y, n) => `
        <div class="eq-year ${y.items.length ? "" : "none"} ${n === 0 ? "now" : ""}">
          <div class="eq-when">${n === 0 ? "Now" : y.year}</div>
          <div class="eq-cost">${y.cost ? money(y.cost) : ""}</div>
          ${y.items.map((id) => `<button class="eq-chip" data-id="${id}">${esc(byId[id].name)}</button>`).join("")}
        </div>`).join("")}</div>
      <div class="eq-note">Based on how long things usually last in Florida, at today's prices.
        &ldquo;Now&rdquo; means it's reached its usual age, not that it's broken.</div></section>`);
    box.querySelectorAll(".eq-chip").forEach((b) =>
      b.addEventListener("click", () => detail(byId[b.dataset.id])));
    return box;
  }

  const status = (i) => (!i.due ? "Tap to add the year"
    : i.due < data.this_year ? "Past its usual life"
    : i.due === data.this_year ? "At its usual life" : `Likely around ${i.due}`);
  const age = (i) => (i.due ? `${i.year} · ${i.age ? `${years(i.age)} old` : "new"}` : "");

  function cards(items) {
    const grid = el('<div class="eq-grid"></div>');
    for (const i of items) {
      const used = i.due ? Math.max(0.03, Math.min(1, i.age / i.life)) : 0;
      const card = el(`<button class="eq-card ${i.due ? "" : "undated"}">
        <span class="eq-row"><span class="eq-name">${esc(i.name)}</span>
          <span class="eq-price">${i.cost == null ? "" : money(i.cost)}</span></span>
        <span class="eq-row"><span class="eq-status">${status(i)}</span>
          <span>${age(i)}</span></span>
        ${i.due ? `<span class="urgency"><i style="width:${Math.round(used * 100)}%;` +
          `background:hsl(${Math.round(145 * (1 - used))} 72% 55%)"></i></span>` : ""}</button>`);
      card.addEventListener("click", () => (i.due ? detail(i) : edit(i)));
      grid.append(card);
    }
    return grid;
  }

  /* ---- Service history ---------------------------------------------------- */
  const monthName = (m) => parseDate(m + "-01").toLocaleDateString(undefined, { month: "short", year: "numeric" });
  const sum = (list) => list.reduce((n, s) => n + (s.cost || 0), 0);

  // `named` adds which item it was, for lists that mix them.
  function serviceRow(s, named) {
    const title = [named && (s.item_name || s.note), s.work].filter(Boolean).join(": ");
    const sub = [named && !s.item_name ? "" : s.note, s.who].filter(Boolean).join(" · ");
    const row = el(`<button class="fam-row svc"><span class="fam-day">${monthName(s.month)}</span>
      <span class="fam-main"><span class="fam-text"><span class="fam-title">${esc(title)}</span>
        ${sub ? `<span class="fam-sub">${esc(sub)}</span>` : ""}</span></span>
      <span class="svc-cost">${s.cost == null ? "" : money(s.cost)}</span></button>`);
    row.addEventListener("click", () => logWork(s));
    return row;
  }

  function renderHistory(main) {
    if (!data.service.length) {
      main.innerHTML = `<p class="eq-intro">Log repairs and service visits here, so you can see who did what,
        when, and what it cost. Tasks you mark done show on each item's own page.</p>`;
      return;
    }
    const byYear = {};
    data.service.forEach((s) => (byYear["y" + s.month.slice(0, 4)] ??= []).push(s));
    main.replaceChildren(...Object.entries(byYear).flatMap(([y, list]) => [
      heading(y.slice(1), sum(list) ? `${money(sum(list))} spent` : ""),
      ...list.map((s) => serviceRow(s, true))]));
  }

  // One item: its age, what's been done to it, and the tasks that look after it.
  async function detail(i) {
    let state = null;
    if (i.tasks.length) {
      try { state = await (await fetch("/api/state")).json(); } catch (e) { /* skip the tasks */ }
    }
    if (!root) return;                         // left the app meanwhile
    const log = data.service.filter((s) => s.item === i.id);
    openForm(i.name, `
      <div class="eq-facts">${esc(status(i))} · Installed ${age(i)}${i.cost == null ? "" : ` · About ${money(i.cost)} to replace`}</div>
      <div class="detail-actions"><button class="btn primary log">Log work</button>
        <button class="btn edit">Change details</button></div>
      <h3 class="eq-sub">Service history <span>${sum(log) ? `${money(sum(log))} spent` : ""}</span></h3>
      <div class="svc-list"></div>
      ${state ? `<h3 class="eq-sub">Looking after it</h3>${i.tasks.map((id) => taskLine(state, id)).join("")}` : ""}`,
    (form) => {
      form.querySelector(".svc-list").replaceChildren(...(log.length ? log.map((s) => serviceRow(s))
        : [el('<div class="sched-hint">Nothing logged yet.</div>')]));
      form.querySelector(".log").addEventListener("click", () => logWork(null, i));
      form.querySelector(".edit").addEventListener("click", () => edit(i));
    });
  }

  function taskLine(state, id) {
    const task = state.tasks.find((t) => t.id === id);
    if (!task || !task.active) return "";
    const last = state.history.filter((h) => h.task_id === id).map((h) => h.completed_at).sort().pop();
    if (!last && task.frequency === "as_needed") return "";   // no repair is good news
    const next = task.next_due ? `next ${fmtDate(task.next_due)}` : "";
    return `<div class="eq-task"><span>${esc(task.name)}</span><span>${
      [last ? `Done ${fmtDate(last)}` : "No record yet", next].filter(Boolean).join(" · ")}</span></div>`;
  }

  /* ---- Dialogs ------------------------------------------------------------ */
  function whichItem() {
    const items = [...data.items].sort((a, b) => a.name.localeCompare(b.name));
    openForm("What was worked on?", `<div class="sched-row">
      ${items.map((i) => `<button class="chip pick">${esc(i.name)}</button>`).join("")}
      <button class="chip house">Something else in the house</button></div>`,
    (form) => {
      form.querySelectorAll(".pick").forEach((b, n) => b.addEventListener("click", () => logWork(null, items[n])));
      form.querySelector(".house").addEventListener("click", () => logWork(null, null));
    });
  }

  // Edit entry `s`, or log new work on `item` (null = the house in general).
  function logWork(s, item) {
    const itemId = s ? s.item : item && item.id;
    const title = s ? s.item_name || "House" : item ? item.name : "House";
    const kinds = data.work.filter((w) => itemId || w !== "Replaced" || (s && s.work === w));
    const now = new Date();
    let month = s ? parseDate(s.month + "-01") : new Date(now.getFullYear(), now.getMonth(), 1);
    openForm(title, `
      <div class="sched-row work">${kinds.map((w) => `<button class="chip" data-value="${w}">${w}</button>`).join("")}</div>
      <div class="sched-row"><button class="btn sched-step less" aria-label="Month before">&lsaquo;</button>
        <span class="svc-month"></span><button class="btn sched-step more" aria-label="Month after">&rsaquo;</button></div>
      <input class="osk-input text-field note" maxlength="80" value="${esc(s ? s.note : "")}"
        placeholder="${itemId ? "What was done (optional)" : "What was worked on, like: front door lock"}">
      <div class="svc-pair"><input class="osk-input text-field who" maxlength="40" value="${esc(s ? s.who : "")}" placeholder="Who did it (optional)">
        <input class="osk-input text-field cost" maxlength="6" value="${s && s.cost != null ? s.cost : ""}" placeholder="Cost in $"></div>
      ${data.helpers.length ? `<div class="sched-row">${data.helpers.map((h) =>
        `<button class="chip helper">${esc(h)}</button>`).join("")}</div>` : ""}
      <div class="detail-actions"><button class="btn primary save">Save</button>
        ${s ? '<button class="btn danger delete">Remove</button>' : ""}</div>`,
    (form) => {
      const q = (x) => form.querySelector(x);
      const work = pickOne(q(".work"), s ? s.work : data.work[0]);
      const step = (n) => {
        month = new Date(month.getFullYear(), month.getMonth() + n, 1);
        q(".svc-month").textContent = month.toLocaleDateString(undefined, { month: "long", year: "numeric" });
        q(".more").disabled = month.getFullYear() === now.getFullYear() && month.getMonth() === now.getMonth();
      };
      step(0);
      q(".less").addEventListener("click", () => step(-1));
      q(".more").addEventListener("click", () => step(1));
      digitsOnly(q(".cost"));
      form.querySelectorAll(".helper").forEach((b, n) =>
        b.addEventListener("click", () => { q(".who").value = data.helpers[n]; }));

      q(".save").addEventListener("click", async () => {
        const [note, who, cost] = [".note", ".who", ".cost"].map((x) => q(x).value.trim());
        if (!itemId && !note) return toast("Type what was worked on first");
        if (Number(cost) > MAX_COST) return toast(`The most it can hold is ${money(MAX_COST)}`);
        const ok = await act("service_save", { id: s && s.id, item: itemId || null, work: work(), note, who,
          month: `${month.getFullYear()}-${String(month.getMonth() + 1).padStart(2, "0")}`,
          cost: cost ? Number(cost) : null });
        if (ok) { closeOverlay(); toast("Saved"); }
      });
      if (s) q(".delete").addEventListener("click", async () => {
        if (!await act("service_remove", { id: s.id })) return;
        closeOverlay();
        const { item: on, month: m, work: w, note, who, cost } = s;
        toast("Removed", { actionLabel: "Undo", duration: 6000,
          onAction: () => act("service_save", { item: on, month: m, work: w, note, who, cost }) });
      });
    });
  }

  function digitsOnly(input, then = () => {}) {
    input.addEventListener("input", () => {
      const digits = input.value.replace(/\D/g, "");
      if (digits !== input.value) input.value = digits;
      then();
    });
  }

  function choose() {
    const have = {};
    data.items.forEach((i) => { have[i.kind] = (have[i.kind] || 0) + 1; });
    const groups = [...new Set(data.catalog.map((c) => c.group))];
    openForm("What do you have?", `
      ${groups.map((g) => `<div class="sched-hint">${esc(g)}</div><div class="sched-row">${
        data.catalog.filter((c) => c.group === g).map((c) =>
          `<button class="chip kind" data-kind="${c.kind}">${esc(c.name)}${
            have[c.kind] ? ` <small>(${have[c.kind]} added)</small>` : ""}</button>`).join("")}</div>`).join("")}
      <div class="detail-actions"><button class="btn primary save"></button>
        <button class="btn other">Something else</button></div>`,
    (form) => {
      const picked = new Set();
      const save = form.querySelector(".save");
      const label = () => { save.textContent = picked.size ? `Add ${picked.size}` : "Add"; };
      label();
      form.querySelectorAll(".kind").forEach((b) => b.addEventListener("click", () => {
        if (!picked.delete(b.dataset.kind)) picked.add(b.dataset.kind);
        b.classList.toggle("on", picked.has(b.dataset.kind));
        label();
      }));
      save.addEventListener("click", async () => {
        if (!picked.size) return toast("Tap the things you have first");
        if (await act("add", { kinds: [...picked] })) closeOverlay();
      });
      form.querySelector(".other").addEventListener("click", () => edit(null));
    });
  }

  function edit(item) {
    const now = data.this_year;
    let life = item ? item.life : 10;
    const usual = item && item.usual;
    const input = (cls, value, placeholder, max) =>
      `<input class="osk-input text-field ${cls}" maxlength="${max}" value="${esc(String(value ?? ""))}" placeholder="${placeholder}">`;
    openForm(item ? item.name : "Something else", `
      <div class="sched-hint">Name</div>${input("name", item && item.name, "What is it?", 30)}
      <div class="sched-hint">Year installed</div>
      <div class="sched-row">${input("year", item && item.year, "Year", 4)}
        ${[0, 5, 10, 15, 20].map((n) => `<button class="chip ago" data-year="${now - n}">${
          n ? `${n} years ago` : "This year"}</button>`).join("")}</div>
      <div class="sched-hint">How long it lasts${usual ? `. Usually ${usual[0] === usual[1] ? "about " + usual[0]
        : `${usual[0]} to ${usual[1]}`} years in Florida.` : ""}</div>
      <div class="sched-row"><button class="btn sched-step less" aria-label="Fewer years">&minus;</button>
        <span class="sched-num"></span><button class="btn sched-step more" aria-label="More years">+</button>
        <span class="sched-label">years</span></div>
      <div class="sched-hint">Cost to replace, in dollars</div>${input("cost", item && item.cost, "Leave empty if you don't know", 6)}
      <div class="detail-actions"><button class="btn primary save">Save</button>
        ${item ? '<button class="btn danger delete">Remove</button>' : ""}</div>`,
    (form) => {
      const q = (s) => form.querySelector(s);
      const paint = () => {
        q(".sched-num").textContent = life;
        q(".less").disabled = life <= 1;
        q(".more").disabled = life >= 100;
        form.querySelectorAll(".ago").forEach((b) => b.classList.toggle("on", b.dataset.year === q(".year").value));
      };
      q(".less").addEventListener("click", () => { life--; paint(); });
      q(".more").addEventListener("click", () => { life++; paint(); });
      digitsOnly(q(".year"), paint);
      digitsOnly(q(".cost"));
      form.querySelectorAll(".ago").forEach((b) =>
        b.addEventListener("click", () => { q(".year").value = b.dataset.year; paint(); }));
      paint();

      const number = (s) => (q(s).value ? Number(q(s).value) : null);
      q(".save").addEventListener("click", async () => {
        const name = q(".name").value.trim(), year = number(".year"), cost = number(".cost");
        if (!name) return toast("Type a name first");
        if (year !== null && (year < 1900 || year > now)) return toast(`The year should be between 1900 and ${now}`);
        if (cost > MAX_COST) return toast(`The most it can hold is ${money(MAX_COST)}`);
        if (await act("save", { id: item && item.id, name, year, life, cost })) closeOverlay();
      });
      if (item) q(".delete").addEventListener("click", async () => {
        if (!await act("remove", { id: item.id })) return;
        closeOverlay();
        toast(`${item.name} removed`, { actionLabel: "Undo", duration: 6000,
          onAction: () => act("restore", { id: item.id }) });
      });
    });
  }

  /* ---- App ---------------------------------------------------------------- */
  async function refresh() {
    try {
      const res = await fetch("/api/equipment");
      if (!res.ok) throw new Error("HTTP " + res.status);
      data = await res.json();
      render();
    } catch (e) {
      if (root && !data) root.querySelector("main").innerHTML = '<div class="empty-note">Couldn\'t load this right now.</div>';
    }
  }

  function mount(r) {
    root = r;
    data = null;
    tab = "plan";
    root.innerHTML = `
      <header class="topbar">
        <div class="topbar-left"><h1>Equipment</h1></div>
        <div class="eq-nav"><button class="small-btn go eq-add hidden"></button>
          <nav class="topbar-nav">
            <button class="navbtn" data-tab="plan">Plan</button>
            <button class="navbtn" data-tab="history">Service history</button>
            <button class="navbtn" data-tab="facts">Home facts</button>
          </nav></div>
      </header>
      <main class="app-scroll"></main>`;
    root.querySelector(".eq-add").addEventListener("click", () =>
      ({ plan: choose, history: whichItem, facts: () => HomeFacts.edit() })[tab]());
    root.querySelectorAll(".navbtn").forEach((b) => b.addEventListener("click", () => {
      tab = b.dataset.tab;
      root.querySelector("main").scrollTop = 0;
      render();
    }));
    poll = pollEvery(30 * 60 * 1000, refresh);     // only matters at New Year
  }

  function unmount() {
    if (poll) { poll.stop(); poll = null; }
    root = null;
  }

  registerApp({ id: "equipment", label: "Equipment", order: 12, icon: ICON, mount, unmount });
})();
