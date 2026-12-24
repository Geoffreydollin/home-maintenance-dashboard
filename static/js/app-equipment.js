/* =========================================================================
   Equipment: the big things that wear out, and when to budget for new ones
   -------------------------------------------------------------------------
   A ten-year plan across the top (what's likely due each year, and the cost),
   then a card per item. Every change is a POST to /api/equipment, which answers
   with the whole new state and does all the sums (see equipment.py).
   ========================================================================= */
(function () {
  const ICON = '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" ' +
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<rect x="5" y="2.5" width="14" height="19" rx="2"/><circle cx="12" cy="13.5" r="4"/>' +
    '<path d="M8.5 6h1M12 6h3.5"/></svg>';

  let data = null, root = null, poll = null;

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
    root.querySelector(".eq-add").classList.toggle("hidden", !data.items.length);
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
      b.addEventListener("click", () => edit(byId[b.dataset.id])));
    return box;
  }

  function cards(items) {
    const grid = el('<div class="eq-grid"></div>');
    for (const i of items) {
      const used = i.due ? Math.max(0.03, Math.min(1, i.age / i.life)) : 0;
      const status = !i.due ? "Tap to add the year"
        : i.due < data.this_year ? "Past its usual life"
        : i.due === data.this_year ? "At its usual life" : `Likely around ${i.due}`;
      const card = el(`<button class="eq-card ${i.due ? "" : "undated"}">
        <span class="eq-row"><span class="eq-name">${esc(i.name)}</span>
          <span class="eq-price">${i.cost == null ? "" : money(i.cost)}</span></span>
        <span class="eq-row"><span class="eq-status">${status}</span>
          <span>${i.due ? `${i.year} · ${i.age ? `${years(i.age)} old` : "new"}` : ""}</span></span>
        ${i.due ? `<span class="urgency"><i style="width:${Math.round(used * 100)}%;` +
          `background:hsl(${Math.round(145 * (1 - used))} 72% 55%)"></i></span>` : ""}</button>`);
      card.addEventListener("click", () => edit(i));
      grid.append(card);
    }
    return grid;
  }

  /* ---- Dialogs ------------------------------------------------------------ */
  function dialog(title, body, after) {
    openOverlay(`
      <div class="detail-head"><h2 class="detail-title">${esc(title)}</h2>
        <button class="btn close" aria-label="Close">&times;</button></div>
      <div class="fam-form">${body}</div>`, (card) => {
      card.querySelector(".btn.close").addEventListener("click", closeOverlay);
      after(card.querySelector(".fam-form"));
    });
  }

  function choose() {
    const have = {};
    data.items.forEach((i) => { have[i.kind] = (have[i.kind] || 0) + 1; });
    const groups = [...new Set(data.catalog.map((c) => c.group))];
    dialog("What do you have?", `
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
    dialog(item ? item.name : "Something else", `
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
      for (const f of [q(".year"), q(".cost")]) {
        f.addEventListener("input", () => {
          const digits = f.value.replace(/\D/g, "");
          if (digits !== f.value) f.value = digits;
          paint();
        });
      }
      form.querySelectorAll(".ago").forEach((b) =>
        b.addEventListener("click", () => { q(".year").value = b.dataset.year; paint(); }));
      paint();

      const number = (s) => (q(s).value ? Number(q(s).value) : null);
      q(".save").addEventListener("click", async () => {
        const name = q(".name").value.trim(), year = number(".year"), cost = number(".cost");
        if (!name) return toast("Type a name first");
        if (year !== null && (year < 1900 || year > now)) return toast(`The year should be between 1900 and ${now}`);
        if (cost > 500000) return toast("The most it can hold is $500,000");
        if (await act("save", { id: item && item.id, name, year, life, cost })) closeOverlay();
      });
      if (item) q(".delete").addEventListener("click", async () => {
        if (!await act("remove", { id: item.id })) return;
        closeOverlay();
        const { kind, name, year, life: was, cost } = item;
        toast(`${item.name} removed`, { actionLabel: "Undo", duration: 6000,
          onAction: () => act("save", { kind, name, year, life: was, cost }) });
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
    root.innerHTML = `
      <header class="topbar">
        <div class="topbar-left"><h1>Equipment</h1></div>
        <button class="small-btn go eq-add hidden">+ Add</button>
      </header>
      <main class="app-scroll"></main>`;
    root.querySelector(".eq-add").addEventListener("click", choose);
    poll = pollEvery(30 * 60 * 1000, refresh);     // only matters at New Year
  }

  function unmount() {
    if (poll) { poll.stop(); poll = null; }
    root = null;
  }

  registerApp({ id: "equipment", label: "Equipment", order: 12, icon: ICON, mount, unmount });
})();
