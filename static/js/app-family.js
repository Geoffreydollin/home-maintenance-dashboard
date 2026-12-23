/* =========================================================================
   Family: today's chores, the shopping list, and dinners
   -------------------------------------------------------------------------
   One screen, three columns, no menus: the point is a two-second tap in
   passing. Every change is a POST to /api/family, which answers with the whole
   new state (see family.py). window.FamilyData feeds the Home tile.
   ========================================================================= */
(function () {
  const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
  const svg = (body, size = 22) =>
    `<svg viewBox="0 0 24 24" width="${size}" height="${size}" fill="none" stroke="currentColor" ` +
    `stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${body}</svg>`;
  const ICON = svg('<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0"/>' +
    '<path d="M16 4.8a3.5 3.5 0 0 1 0 6.4M18.5 14.4a6.5 6.5 0 0 1 3 5.6"/>');
  const CHECK = svg('<path d="M5 12.5l4.5 4.5L19 7.5"/>', 30);
  const STAR = '<svg class="star" viewBox="0 0 24 24" width="1em" height="1em" fill="currentColor" ' +
    'aria-hidden="true"><path d="M12 2.6l2.9 6 6.6.9-4.8 4.6 1.2 6.5L12 17.5l-5.9 3.1 1.2-6.5L2.5 9.5l6.6-.9z"/></svg>';

  let data = null, root = null, poll = null, showAll = false;

  async function load() {
    const res = await fetch("/api/family");
    if (!res.ok) throw new Error("HTTP " + res.status);
    return res.json();
  }

  // Run one action, repaint, and return true if it was accepted.
  async function act(action, fields = {}) {
    let out = null;
    try { out = await api("/api/family", "POST", { action, ...fields }); } catch (e) { /* backend down */ }
    if (!out || out.error) { toast("That didn't save. Please try again."); return false; }
    data = out;
    render();
    refreshBadges();
    return true;
  }

  const person = (id) => data.people.find((p) => p.id === id);
  const dot = (p) => `<span class="cal-dot" style="background:${p ? esc(p.color) : "var(--text-faint)"}"></span>`;
  const starsHtml = (n) => `<span class="stars">${STAR.repeat(n)}</span>`;

  /* ---- Rendering --------------------------------------------------------- */
  function render() {
    if (!root || !data) return;
    const q = (s) => root.querySelector(s);
    const fill = (sel, nodes) => q(sel).replaceChildren(...nodes);

    fill(".fam-people", [
      ...data.people.map((p) => {
        const b = el(`<button class="cal-person">${dot(p)}${esc(p.name)}
          <span class="fam-stars">${STAR}${p.stars}</span></button>`);
        b.addEventListener("click", () => editPerson(p));
        return b;
      }),
      button("cal-person add", "+ Person", () => editPerson(null)),
    ]);

    const chores = data.chores.filter((c) => showAll || c.today);
    chores.sort((a, b) => a.done - b.done || a.title.localeCompare(b.title));
    q(".fam-all").textContent = showAll ? "Today only" : "Show all";
    q(".fam-all").classList.toggle("hidden", !showAll && data.chores.every((c) => c.today));
    fill(".fam-chores", chores.length ? chores.map(choreRow) : [note(data.chores.length
      ? "No chores today." : "Add everyday jobs here, like dishes or feeding the cat. Whoever does one gets the stars.")]);

    const items = [...data.shopping].sort((a, b) => a.bought - b.bought);
    fill(".fam-shopping", items.length ? items.map(itemRow) : [note("Nothing on the list.")]);
    q(".fam-clear").classList.toggle("hidden", !items.some((i) => i.bought));
    fill(".fam-often", data.often_bought.map((t) =>
      button("chip", `+ ${esc(t)}`, () => act("item_add", { text: t }))));

    fill(".fam-meals", data.meals.map((m, i) => {
      const d = parseDate(m.date);
      const day = i === 0 ? "Tonight" : d.toLocaleDateString(undefined, { weekday: "long" });
      const b = el(`<button class="fam-row fam-meal ${i === 0 ? "tonight" : ""}">
        <span class="fam-day">${day}</span>
        <span class="fam-main ${m.text ? "" : "dim"}">${m.text ? esc(m.text) : "Tap to plan"}</span></button>`);
      b.addEventListener("click", () => editMeal(m, day));
      return b;
    }));
  }

  const note = (text) => el(`<div class="empty-note">${esc(text)}</div>`);
  function button(cls, html, onClick) {
    const b = el(`<button class="${cls}">${html}</button>`);
    b.addEventListener("click", onClick);
    return b;
  }

  function choreRow(c) {
    const who = person(c.done ? c.done_by : c.person);
    const sub = c.done ? (who ? `Done by ${who.name}` : "Done") : (who ? who.name : "Anyone");
    const when = c.today ? "" : ` · ${c.days.map((d) => d.slice(0, 3)).join(", ")}`;
    const row = el(`<div class="fam-row ${c.done ? "done" : ""}">
      <button class="fam-main">${dot(who)}<span class="fam-text">
        <span class="fam-title">${esc(c.title)}</span>
        <span class="fam-sub">${esc(sub + when)} ${starsHtml(c.stars)}</span></span></button>
      <button class="fam-check" aria-label="${c.done ? "Not done" : "Done"}">${CHECK}</button></div>`);
    row.querySelector(".fam-main").addEventListener("click", () => editChore(c));
    row.querySelector(".fam-check").addEventListener("click", () => {
      if (c.done) act("chore_undo", { id: c.id });
      else if (c.person || data.people.length < 2) finish(c, c.person || (data.people[0] || {}).id);
      else askWho(c);
    });
    return row;
  }

  async function finish(c, personId) {
    if (!await act("chore_done", { id: c.id, person: personId || null })) return;
    const p = person(personId);
    toast(p ? `Thanks, ${p.name}! +${c.stars} star${c.stars === 1 ? "" : "s"}` : "Done", {
      actionLabel: "Undo", duration: 6000, onAction: () => act("chore_undo", { id: c.id }) });
  }

  function itemRow(i) {
    const row = el(`<button class="fam-row ${i.bought ? "done" : ""}">
      <span class="fam-main"><span class="fam-title">${esc(i.text)}</span></span>
      <span class="fam-check">${CHECK}</span></button>`);
    row.addEventListener("click", () => act("item_toggle", { id: i.id }));
    return row;
  }

  /* ---- Dialogs ------------------------------------------------------------ */
  function dialog(title, body, after) {
    openOverlay(`
      <div class="detail-head"><h2 class="detail-title">${esc(title)}</h2>
        <button class="btn close" aria-label="Close">&times;</button></div>
      <div class="fam-form">${body}</div>`, (card) => {
      card.querySelector(".btn.close").addEventListener("click", closeOverlay);
      after(card.querySelector(".fam-form"), async (action, fields) => {
        if (await act(action, fields)) closeOverlay();
      });
    });
  }
  const field = (value, placeholder, max) =>
    `<input class="osk-input text-field" maxlength="${max}" value="${esc(value)}" placeholder="${esc(placeholder)}">`;
  const actions = (canDelete, save = "Save") => `<div class="detail-actions">
    <button class="btn primary save">${save}</button>
    ${canDelete ? '<button class="btn danger delete">Remove</button>' : ""}</div>`;

  // A row of chips where tapping one selects it. Returns a getter.
  function pickOne(box, selected) {
    const chips = [...box.children];
    const paint = () => chips.forEach((c) => c.classList.toggle("on", c.dataset.value === selected));
    chips.forEach((c) => c.addEventListener("click", () => { selected = c.dataset.value; paint(); }));
    paint();
    return () => selected;
  }

  function askWho(c) {
    dialog("Who did it?", `<div class="sched-row">${data.people.map((p) =>
      `<button class="btn who" data-id="${p.id}">${dot(p)} ${esc(p.name)}</button>`).join("")}</div>`,
    (form) => form.querySelectorAll(".who").forEach((b) =>
      b.addEventListener("click", () => { closeOverlay(); finish(c, b.dataset.id); })));
  }

  function editPerson(p) {
    const used = data.people.map((x) => x.color);
    const color = p ? p.color : data.palette.find((c) => !used.includes(c)) || data.palette[0];
    const known = p ? [] : data.suggested_people;
    dialog(p ? p.name : "Add a person", `
      ${known.map((k) => `<button class="chip known">${dot(k)} ${esc(k.name)}</button>`).join("")}
      ${field(p ? p.name : "", "Name", 20)}
      <div class="sched-row colors">${data.palette.map((c) =>
        `<button class="chip color" data-value="${c}" style="background:${c}" aria-label="Colour"></button>`).join("")}</div>
      ${actions(p)}`,
    (form, submit) => {
      const chosen = pickOne(form.querySelector(".colors"), color);
      form.querySelectorAll(".known").forEach((b, i) => b.addEventListener("click", () => submit("person_save", known[i])));
      form.querySelector(".save").addEventListener("click", () => {
        const name = form.querySelector(".text-field").value.trim();
        if (!name) return toast("Type a name first");
        submit("person_save", { id: p && p.id, name, color: chosen() });
      });
      if (p) form.querySelector(".delete").addEventListener("click", () => submit("person_delete", { id: p.id }));
    });
  }

  function editChore(c) {
    const others = c && !c.done ? data.people.filter((p) => p.id !== c.person) : [];
    dialog(c ? c.title : "Add a chore", `
      ${others.length && c.person ? `<div class="sched-hint">Did someone else do it today?</div>
        <div class="sched-row">${others.map((p) => `<button class="chip did" data-id="${p.id}">${dot(p)} ${esc(p.name)} did it</button>`).join("")}</div>` : ""}
      ${field(c ? c.title : "", "What's the chore?", 60)}
      <div class="sched-hint">Whose job is it?</div>
      <div class="sched-row whose"><button class="chip" data-value="">Anyone</button>${data.people.map((p) =>
        `<button class="chip" data-value="${p.id}">${esc(p.name)}</button>`).join("")}</div>
      <div class="sched-hint">Which days? (none = every day)</div>
      <div class="sched-row days">${DAYS.map((d) =>
        `<button class="chip" data-value="${d}">${d.slice(0, 3)}</button>`).join("")}</div>
      <div class="sched-hint">Worth</div>
      <div class="sched-row worth">${[1, 2, 3].map((n) =>
        `<button class="chip" data-value="${n}">${starsHtml(n)}</button>`).join("")}</div>
      ${actions(c, c ? "Save" : "Add chore")}`,
    (form, submit) => {
      const whose = pickOne(form.querySelector(".whose"), (c && c.person) || "");
      const worth = pickOne(form.querySelector(".worth"), String(c ? c.stars : 1));
      const days = new Set(c ? c.days : []);
      form.querySelectorAll(".days .chip").forEach((b) => {
        b.classList.toggle("on", days.has(b.dataset.value));
        b.addEventListener("click", () => {
          if (!days.delete(b.dataset.value)) days.add(b.dataset.value);
          b.classList.toggle("on", days.has(b.dataset.value));
        });
      });
      form.querySelectorAll(".did").forEach((b) =>
        b.addEventListener("click", () => { closeOverlay(); finish(c, b.dataset.id); }));
      form.querySelector(".save").addEventListener("click", () => {
        const title = form.querySelector(".text-field").value.trim();
        if (!title) return toast("Type the chore first");
        submit("chore_save", { id: c && c.id, title, person: whose() || null,
          days: DAYS.filter((d) => days.has(d)), stars: Number(worth()) });
      });
      if (c) form.querySelector(".delete").addEventListener("click", () => submit("chore_delete", { id: c.id }));
    });
  }

  function editMeal(m, day) {
    dialog(day === "Tonight" ? "Tonight's dinner" : `${day}'s dinner`, `
      ${field(m.text, "What's for dinner?", 60)}
      ${data.meal_ideas.length ? `<div class="sched-hint">Had recently</div>
        <div class="sched-row">${data.meal_ideas.map((t) => `<button class="chip idea">${esc(t)}</button>`).join("")}</div>` : ""}
      ${actions(m.text)}`,
    (form, submit) => {
      const set = (text) => submit("meal_set", { date: m.date, text });
      form.querySelectorAll(".idea").forEach((b, i) => b.addEventListener("click", () => set(data.meal_ideas[i])));
      form.querySelector(".save").addEventListener("click", () => set(form.querySelector(".text-field").value));
      if (m.text) form.querySelector(".delete").addEventListener("click", () => set(""));
    });
  }

  /* ---- App ---------------------------------------------------------------- */
  async function refresh() {
    try { data = await load(); render(); }
    catch (e) { if (root && !data) root.querySelector(".fam-chores").replaceChildren(note("Couldn't load this right now.")); }
  }

  function mount(r) {
    root = r;
    showAll = false;
    root.innerHTML = `
      <header class="topbar">
        <div class="topbar-left"><h1>Family</h1><span class="today">Stars this week</span></div>
        <div class="fam-people cal-people"></div>
      </header>
      <main class="app-scroll"><div class="fam-grid">
        <section class="fam-col"><div class="fam-head"><h2>Chores</h2>
          <button class="small-btn fam-all"></button><button class="small-btn go fam-add">+ Chore</button></div>
          <div class="fam-chores"></div></section>
        <section class="fam-col"><div class="fam-head"><h2>Shopping</h2>
          <button class="small-btn fam-clear hidden">Clear bought</button></div>
          <div class="fam-new"><input class="osk-input text-field" maxlength="60" placeholder="Add an item" aria-label="Add an item">
            <button class="btn primary">Add</button></div>
          <div class="fam-shopping"></div><div class="fam-often sched-row"></div></section>
        <section class="fam-col"><div class="fam-head"><h2>Dinners</h2></div>
          <div class="fam-meals"></div></section>
      </div></main>`;
    root.querySelector(".fam-all").addEventListener("click", () => { showAll = !showAll; render(); });
    root.querySelector(".fam-add").addEventListener("click", () => { if (data) editChore(null); });
    root.querySelector(".fam-clear").addEventListener("click", () => act("items_clear"));

    const input = root.querySelector(".fam-new input");
    const add = async () => {
      const text = input.value.trim();
      if (text && await act("item_add", { text })) input.value = "";
    };
    root.querySelector(".fam-new .btn").addEventListener("click", async () => {
      await add();
      input.focus();        // straight on to the next item
      OSK.open(input);
    });
    input.addEventListener("osk-done", add);
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") add(); });

    poll = pollEvery(60 * 1000, refresh);   // also rolls the day over
  }

  function unmount() {
    if (poll) { poll.stop(); poll = null; }
    root = null;
  }

  async function badge() {
    const d = await load();
    return { count: d.chores.filter((c) => c.today && !c.done).length };
  }

  window.FamilyData = { load, icon: ICON };
  registerApp({ id: "family", label: "Family", order: 7, icon: ICON, mount, unmount, badge });
})();
