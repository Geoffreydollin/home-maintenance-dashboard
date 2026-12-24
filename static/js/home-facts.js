/* =========================================================================
   Home facts: filter sizes, paint colours, where the water shutoff is
   -------------------------------------------------------------------------
   The third tab of the Equipment app. HomeFacts.show(box) draws it into `box`;
   HomeFacts.edit() adds one. State lives in /api/home-facts (home_facts.py).
   ========================================================================= */
(function () {
  let data = null, box = null;

  async function act(action, fields) {
    let out = null;
    try { out = await api("/api/home-facts", "POST", { action, ...fields }); } catch (e) { /* backend down */ }
    if (!out || out.error) { toast("That didn't save. Please try again."); return false; }
    data = out;
    render();
    return true;
  }

  async function show(target) {
    box = target;
    try {
      const res = await fetch("/api/home-facts");
      if (!res.ok) throw new Error("HTTP " + res.status);
      data = await res.json();
      render();
    } catch (e) {
      box.innerHTML = '<div class="empty-note">Couldn\'t load this right now.</div>';
    }
  }

  function render() {
    if (!box || !box.isConnected) return;
    box.innerHTML = `
      ${data.facts.length ? "" : `<p class="eq-intro">Keep the small things here, so nobody has to go and look:
        filter sizes, paint colours, where the water shuts off.</p>`}
      <div class="fact-grid">${data.facts.map((f) => `<button class="eq-card fact">
        <span class="fact-name">${esc(f.name)}</span><span class="fact-value">${esc(f.value)}</span></button>`).join("")}</div>
      ${data.suggestions.length ? `<h2 class="eq-head">Worth adding</h2>
        <div class="sched-row">${data.suggestions.map((s) => `<button class="chip">+ ${esc(s)}</button>`).join("")}</div>` : ""}
      <p class="eq-note">Anyone in the room can read this screen, so leave out alarm codes and passwords.</p>`;
    box.querySelectorAll(".fact").forEach((b, n) => b.addEventListener("click", () => edit(data.facts[n])));
    box.querySelectorAll(".chip").forEach((b, n) =>
      b.addEventListener("click", () => edit({ name: data.suggestions[n], value: "" })));
  }

  // `fact` may be an existing one, a suggestion (no id yet), or missing.
  function edit(fact = { name: "", value: "" }) {
    openForm(fact.name || "Add a home fact", `
      <div class="sched-hint">What is it?</div>
      <input class="osk-input text-field name" maxlength="40" value="${esc(fact.name)}" placeholder="Like: AC filter size">
      <div class="sched-hint">Details</div>
      <input class="osk-input text-field value" maxlength="160" value="${esc(fact.value)}" placeholder="Like: 20x25x1">
      <div class="detail-actions"><button class="btn primary save">Save</button>
        ${fact.id ? '<button class="btn danger delete">Remove</button>' : ""}</div>`,
    (form) => {
      form.querySelector(".save").addEventListener("click", async () => {
        const [name, value] = [".name", ".value"].map((s) => form.querySelector(s).value.trim());
        if (!name || !value) return toast(name ? "Type the details first" : "Type what it is first");
        if (await act("save", { id: fact.id, name, value })) closeOverlay();
      });
      if (fact.id) form.querySelector(".delete").addEventListener("click", async () => {
        if (!await act("remove", { id: fact.id })) return;
        closeOverlay();
        toast(`${fact.name} removed`, { actionLabel: "Undo", duration: 6000,
          onAction: () => act("save", { name: fact.name, value: fact.value }) });
      });
    });
  }

  window.HomeFacts = { show, edit };
})();
