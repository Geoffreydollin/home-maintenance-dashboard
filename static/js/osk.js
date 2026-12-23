/* =========================================================================
   On-screen keyboard (OSK)
   -------------------------------------------------------------------------
   The kiosk is finger-operated with no physical keyboard, so text <input>s
   need an on-screen one. Any input with class "osk-input" opens this keyboard
   on focus; keys insert at the caret, "Done" or tapping outside closes it.
   Dependency-free, appended to <body> on first use. Loaded globally by the
   shell so every app can reuse it (add class "osk-input" to your field).
   ========================================================================= */
(function () {
  let panel = null;
  let target = null;
  let shift = false;
  let symbols = false;
  let openedAt = 0;

  const LETTERS = [
    ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0"],
    ["q", "w", "e", "r", "t", "y", "u", "i", "o", "p"],
    ["a", "s", "d", "f", "g", "h", "j", "k", "l"],
    ["shift", "z", "x", "c", "v", "b", "n", "m", "back"],
  ];
  const SYMBOLS = [
    ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0"],
    ["-", "_", "/", ":", ";", "(", ")", "&", "@", "."],
    ["#", "%", "+", "*", "\"", "'", "?", "!", ","],
    ["abc", ".", ",", "'", "-", " ", "back"],
  ];

  function build() {
    panel = document.createElement("div");
    panel.className = "osk hidden";
    panel.addEventListener("mousedown", (e) => e.preventDefault()); // keep input focus
    document.body.appendChild(panel);
  }

  function render() {
    const rows = symbols ? SYMBOLS : LETTERS;
    panel.innerHTML = "";
    for (const row of rows) {
      const r = document.createElement("div");
      r.className = "osk-row";
      for (const key of row) r.appendChild(keyBtn(key));
      panel.appendChild(r);
    }
    // Action row: layer toggle, space, done
    const action = document.createElement("div");
    action.className = "osk-row osk-actions";
    action.appendChild(keyBtn(symbols ? "abc" : "123"));
    action.appendChild(keyBtn(" "));
    action.appendChild(keyBtn("done"));
    panel.appendChild(action);
  }

  function keyBtn(key) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "osk-key";
    let label = key;
    if (key === "shift") { b.className += " osk-wide" + (shift ? " active" : ""); label = "\u21E7"; }
    else if (key === "back") { b.className += " osk-wide"; label = "\u232B"; }
    else if (key === "done") { b.className += " osk-wide osk-done"; label = "Done"; }
    else if (key === " ") { b.className += " osk-space"; label = "space"; }
    else if (key === "123" || key === "abc") { b.className += " osk-wide"; }
    else label = shift && !symbols ? key.toUpperCase() : key;
    b.textContent = label;
    b.addEventListener("click", () => press(key));
    return b;
  }

  function press(key) {
    if (!target) return;
    if (key === "shift") { shift = !shift; render(); return; }
    if (key === "123") { symbols = true; render(); return; }
    if (key === "abc") { symbols = false; render(); return; }
    if (key === "back") { backspace(); return; }
    if (key === "done") {
      const input = target;
      close();
      input.dispatchEvent(new Event("osk-done"));   // fields may treat it as Enter
      return;
    }
    const ch = (shift && !symbols) ? key.toUpperCase() : key;
    insert(ch);
    if (shift && !symbols) { shift = false; render(); } // one-shot shift
  }

  function insert(text) {
    const max = target.maxLength;
    const s = target.selectionStart ?? target.value.length;
    const e = target.selectionEnd ?? target.value.length;
    let next = target.value.slice(0, s) + text + target.value.slice(e);
    if (max && max > 0 && next.length > max) next = next.slice(0, max);
    target.value = next;
    const pos = Math.min(s + text.length, target.value.length);
    try { target.setSelectionRange(pos, pos); } catch (e2) { /* number inputs */ }
    target.dispatchEvent(new Event("input", { bubbles: true }));
  }

  function backspace() {
    const s = target.selectionStart ?? target.value.length;
    const e = target.selectionEnd ?? target.value.length;
    if (s === e && s === 0) return;
    if (s === e) {
      target.value = target.value.slice(0, s - 1) + target.value.slice(e);
      const pos = s - 1;
      try { target.setSelectionRange(pos, pos); } catch (e2) { /* ignore */ }
    } else {
      target.value = target.value.slice(0, s) + target.value.slice(e);
      try { target.setSelectionRange(s, s); } catch (e2) { /* ignore */ }
    }
    target.dispatchEvent(new Event("input", { bubbles: true }));
  }

  function open(input) {
    if (!panel) build();
    if (target !== input) openedAt = Date.now();
    target = input;
    shift = !input.value; symbols = false;   // start with a capital
    render();
    panel.classList.remove("hidden");
    document.body.classList.add("osk-open");
  }

  function close() {
    if (panel) panel.classList.add("hidden");
    document.body.classList.remove("osk-open");
    if (target) { try { target.blur(); } catch (e) { /* ignore */ } }
    target = null;
  }

  function isOskInput(t) { return t && t.classList && t.classList.contains("osk-input"); }

  // Open on first focus of an opted-in input (covers tab / programmatic focus).
  document.addEventListener("focusin", (e) => { if (isOskInput(e.target)) open(e.target); });

  // Tapping an osk-input opens the keyboard even when the field already has
  // focus (after "Done" the field stays focused, so focusin won't re-fire).
  // Tapping anywhere else that isn't the keyboard closes it.
  document.addEventListener("click", (e) => {
    if (isOskInput(e.target)) { open(e.target); return; }
    if (!target) return;
    // (composedPath, not contains: Shift redraws the keys, detaching e.target.)
    if (panel && e.composedPath().includes(panel)) return;
    // Opening shifts the dialog up (body.osk-open), so the very tap that opened
    // the keyboard can end outside the field. Don't let it close it again.
    if (Date.now() - openedAt < 500) return;
    close();
  });

  window.OSK = { open, close };
})();
