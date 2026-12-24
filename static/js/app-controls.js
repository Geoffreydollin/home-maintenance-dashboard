/* =========================================================================
   Lights & Music app: Hue rooms and Sonos speakers
   -------------------------------------------------------------------------
   Both are read from the devices themselves over the home network (hue.py,
   sonos.py), and only while this app is open. A tap updates the screen at once;
   the next reading confirms it.
   ========================================================================= */
(function () {
  const LEVELS = [10, 40, 70, 100];
  const POLL_MS = 4000;
  const PAIR_SECONDS = 120;

  const svg = (body, size) =>
    `<svg viewBox="0 0 24 24" width="${size}" height="${size}" fill="none" stroke="currentColor" ` +
    `stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${body}</svg>`;
  const BULB = '<path d="M9 18h6M10 21.5h4"/><path d="M12 2.5a6.5 6.5 0 0 0-4 11.6c.7.6 1 1.3 1 2.2h6c0-.9.3-1.6 1-2.2a6.5 6.5 0 0 0-4-11.6z"/>';
  const NOTE = '<circle cx="7" cy="18" r="3"/><circle cx="18" cy="16" r="3"/><path d="M10 18V6l11-2v12"/>';
  const PLAY = '<path d="M7 4.5v15l12-7.5z" fill="currentColor"/>';
  const PAUSE = '<path d="M8 5v14M16 5v14" stroke-width="4"/>';
  const NEXT = '<path d="M5 5v14l10-7z" fill="currentColor"/><path d="M19 5v14"/>';
  const PREV = '<path d="M19 5v14L9 12z" fill="currentColor"/><path d="M5 5v14"/>';

  let poll = null, page = null, session = 0;
  let lights = null, music = null;       // latest readings (null = still loading)
  const changes = { lights: 0, music: 0 };   // so a reading from before a tap is ignored
  const busy = { lights: false, music: false };
  const drawn = {};                      // last HTML, so buttons aren't replaced mid-tap

  /* ---- Reading ---------------------------------------------------------- */
  async function read(what) {
    if (busy[what]) return;
    busy[what] = true;
    const mine = session, asked = changes[what];
    let data = null;
    try { data = await (await fetch("/api/" + what)).json(); } catch (e) { data = { status: "offline" }; }
    busy[what] = false;
    if (mine !== session || !page) return;
    if (asked !== changes[what]) return;     // tapped meanwhile; a newer reading is coming
    if (what === "lights") { lights = data; drawLights(); } else { music = data; drawMusic(); }
  }
  const refresh = () => { read("lights"); read("music"); };

  // Send a tap. The devices take a moment to settle, so look again shortly after.
  async function send(what, body) {
    const change = ++changes[what], mine = session;
    let res;
    try { res = await api("/api/" + what, "POST", body); } catch (e) { res = { error: "Something went wrong" }; }
    if (mine !== session) return;
    if (res.error) toast(res.error[0].toUpperCase() + res.error.slice(1));
    setTimeout(() => {
      if (mine !== session || change !== changes[what]) return;
      changes[what]++;
      read(what);
    }, res.error ? 0 : 900);
  }

  function draw(name, html, wire) {
    const box = page.querySelector(".ctl-" + name);
    if (drawn[name] === html) return;
    drawn[name] = html;
    box.innerHTML = html;
    wire(box);
  }

  /* ---- Lights ----------------------------------------------------------- */
  function roomCard(r) {
    const near = r.on && r.level != null
      ? LEVELS.reduce((a, b) => (Math.abs(b - r.level) < Math.abs(a - r.level) ? b : a)) : null;
    const scene = r.on && r.scenes.find((s) => s.active);
    const state = !r.on ? "Off" : [r.level != null ? r.level + "%" : "On", scene && scene.name].filter(Boolean).join(" · ");
    return `
      <div class="ctl-room${r.on ? " on" : ""}" data-id="${esc(r.id)}">
        <button class="ctl-power" role="switch" aria-checked="${r.on}">
          <span class="ctl-bulb">${svg(BULB, 34)}</span>
          <span class="ctl-text"><span class="ctl-name">${esc(r.name)}</span>
            <span class="ctl-state">${esc(state)}</span></span>
          <span class="ctl-switch"></span>
        </button>
        <div class="ctl-levels">
          ${LEVELS.map((n) => `<button class="chip${n === near ? " on" : ""}" data-level="${n}">${n}%</button>`).join("")}
          ${r.scenes.length ? '<button class="chip ctl-scenes">Scenes</button>' : ""}
        </div>
      </div>`;
  }

  const LIGHTS_NOTE = {
    none: "No Hue bridge found on your network. It can take a minute or two to show up after the dashboard restarts.",
    offline: "Can't reach the Hue bridge right now. Still trying.",
  };

  function drawLights() {
    if (!lights || !page) return;
    const rooms = lights.rooms || [];
    page.querySelector(".ctl-off").classList.toggle("hidden", !rooms.some((r) => r.on));
    let html;
    if (lights.status === "unpaired") {
      html = `<div class="ctl-connect"><p>Your Hue bridge is on the network. Connect it once to control the lights from here.</p>
        <button class="btn primary">Connect the Hue bridge</button></div>`;
    } else if (lights.status !== "ok") {
      html = `<div class="empty-note">${LIGHTS_NOTE[lights.status] || LIGHTS_NOTE.offline}</div>`;
    } else if (!rooms.length) {
      html = '<div class="empty-note">The bridge has no rooms yet. Add rooms in the Hue app and they\'ll show up here.</div>';
    } else {
      const zones = rooms.filter((r) => r.kind === "zone");
      html = `<div class="ctl-rooms">${rooms.filter((r) => r.kind !== "zone").map(roomCard).join("")}</div>` +
        (zones.length ? `<h3 class="ctl-sub">Zones</h3><div class="ctl-rooms">${zones.map(roomCard).join("")}</div>` : "");
    }
    draw("lights", html, (box) => {
      const connect = box.querySelector(".ctl-connect .btn");
      if (connect) connect.addEventListener("click", showPairing);
      box.querySelectorAll(".ctl-room").forEach((card) => {
        const room = lights.rooms.find((r) => r.id === card.dataset.id);
        card.querySelector(".ctl-power").addEventListener("click", () => setRoom(room.id, { on: !room.on }));
        card.querySelectorAll("[data-level]").forEach((b) => b.addEventListener("click", () =>
          setRoom(room.id, { on: true, level: Number(b.dataset.level) })));
        const more = card.querySelector(".ctl-scenes");
        if (more) more.addEventListener("click", () => showScenes(room));
      });
    });
  }

  // Zones overlap rooms, so only the tapped card is updated early.
  function setRoom(id, change) {
    const room = lights.rooms.find((r) => r.id === id);
    if (!room) return;
    room.on = change.on;
    room.level = change.level != null ? change.level : null;
    if (change.level != null) room.scenes.forEach((s) => { s.active = false; });
    drawLights();
    send("lights", { action: "set", id, ...change });
  }

  function showScenes(room) {
    openForm(room.name + " scenes",
      `<div class="chips ctl-scene-list">${room.scenes.map((s) =>
        `<button class="chip${s.active && room.on ? " on" : ""}" data-value="${esc(s.id)}">${esc(s.name)}</button>`).join("")}</div>`,
      (form) => form.querySelectorAll(".chip").forEach((b) => b.addEventListener("click", () => {
        closeOverlay();
        const now = lights.rooms.find((r) => r.id === room.id);
        if (now) {
          now.on = true;
          now.level = null;
          now.scenes.forEach((s) => { s.active = s.id === b.dataset.value; });
          drawLights();
        }
        send("lights", { action: "scene", id: b.dataset.value });
      })));
  }

  // The bridge only hands over a key just after its button is pressed, so keep
  // asking while someone walks over to it.
  function showPairing() {
    openForm("Connect the Hue bridge", `
      <p class="ctl-pair-text">Press the round button on top of the Hue bridge. Leave this open while you go; it will notice by itself.</p>
      <p class="ctl-pair-left"></p>`, (form) => {
      const left = form.querySelector(".ctl-pair-left");
      const end = Date.now() + PAIR_SECONDS * 1000;
      (async function ask() {
        if (!form.isConnected) return;         // closed
        const seconds = Math.ceil((end - Date.now()) / 1000);
        if (seconds <= 0) {
          left.textContent = "Time ran out, and nothing was changed. Close this and tap Connect to try again.";
          return;
        }
        left.textContent = `Waiting for the button… ${seconds} seconds left`;
        let res = {};
        try { res = await api("/api/lights", "POST", { action: "pair" }); } catch (e) { /* try again */ }
        if (res.paired) {
          if (form.isConnected) closeOverlay();
          toast("Hue bridge connected");
          changes.lights++;
          read("lights");
          return;
        }
        setTimeout(ask, 1500);
      })();
    });
  }

  /* ---- Music ------------------------------------------------------------ */
  function speakerCard(g) {
    const idle = !g.loaded;
    const button = (action, icon, label, on, size) =>
      `<button class="btn ctl-key${size > 40 ? " main" : ""}" data-do="${action}" aria-label="${label}"${on ? "" : " disabled"}>${svg(icon, size)}</button>`;
    return `
      <div class="ctl-speaker" data-id="${esc(g.id)}">
        <div class="ctl-now">
          <div class="ctl-art">${svg(NOTE, 54)}${g.art ? `<img src="${esc(g.art)}" alt="">` : ""}</div>
          <div class="ctl-text"><span class="ctl-state">${esc(g.name)}</span>
            <span class="ctl-track">${esc(idle ? "Nothing playing" : g.title || (g.playing ? "Playing" : "Paused"))}</span>
            <span class="ctl-artist">${esc(idle ? "Start something from your phone, then control it here." : g.artist)}</span></div>
        </div>
        ${idle ? "" : `<div class="ctl-keys">
          ${button("previous", PREV, "Previous", g.can.previous, 32)}
          ${g.playing ? button("pause", PAUSE, "Pause", g.can.pause, 44) : button("play", PLAY, "Play", g.can.play, 44)}
          ${button("next", NEXT, "Next", g.can.next, 32)}
        </div>`}
        <div class="ctl-volume">
          <button class="btn" data-do="quieter" aria-label="Quieter">&minus;</button>
          <div class="ctl-meter"><span>Volume ${g.volume}</span><i style="width:${g.volume}%"></i></div>
          <button class="btn" data-do="louder" aria-label="Louder">+</button>
        </div>
      </div>`;
  }

  const MUSIC_NOTE = {
    none: "No Sonos speakers found on your network. They can take a minute or two to show up after the dashboard restarts.",
    offline: "Can't reach the Sonos speakers right now. Still trying.",
  };

  function drawMusic() {
    if (!music || !page) return;
    const html = music.status === "ok" ? music.groups.map(speakerCard).join("")
      : `<div class="empty-note">${MUSIC_NOTE[music.status] || MUSIC_NOTE.offline}</div>`;
    draw("music", html, (box) => {
      box.querySelectorAll(".ctl-art img").forEach((img) =>
        img.addEventListener("error", () => img.remove()));
      box.querySelectorAll("[data-do]").forEach((b) => b.addEventListener("click", () =>
        press(b.closest(".ctl-speaker").dataset.id, b.dataset.do)));
    });
  }

  function press(id, action) {
    const g = music.groups.find((x) => x.id === id);
    if (!g) return;
    if (action === "play" || action === "pause") g.playing = action === "play";
    if (action === "louder") g.volume = Math.min(100, g.volume + 5);
    if (action === "quieter") g.volume = Math.max(0, g.volume - 5);
    drawMusic();
    send("music", { action, id });
  }

  /* ---- App -------------------------------------------------------------- */
  function mount(root) {
    session++;
    lights = music = null;
    delete drawn.lights; delete drawn.music;
    busy.lights = busy.music = false;
    root.innerHTML = `
      <header class="topbar">
        <div class="topbar-left"><h1>Lights &amp; Music</h1></div>
        <button class="btn ctl-off hidden">All lights off</button>
      </header>
      <main class="app-scroll"><div class="view-wrap ctl-grid">
        <section><h2 class="ctl-head">Lights</h2><div class="ctl-lights"><div class="empty-note">Loading…</div></div></section>
        <section><h2 class="ctl-head">Music</h2><div class="ctl-music"><div class="empty-note">Loading…</div></div></section>
      </div></main>`;
    page = root;
    root.querySelector(".ctl-off").addEventListener("click", () => {
      lights.rooms.forEach((r) => { r.on = false; });
      drawLights();
      send("lights", { action: "all_off" });
    });
    poll = pollEvery(POLL_MS, refresh);
  }

  function unmount() {
    if (poll) { poll.stop(); poll = null; }
    page = null;
    session++;
  }

  registerApp({ id: "controls", label: "Lights & Music", order: 8, icon: svg(BULB, 22), mount, unmount });
})();
