// Royal Rumble Game web UI. Screens: first run (player names), Home (the
// next Rumble picker), Setup (dealt numbers), Live (scoring), History and Ranking. All rules and
// all scoring live in the Python backend; this file only renders the state
// it returns and sends what the players click.

const THEMES = [
  ["nord", "Nord"],
  ["catppuccin-latte", "Catppuccin Latte"],
  ["catppuccin-frappe", "Catppuccin Frappé"],
  ["catppuccin-macchiato", "Catppuccin Macchiato"],
  ["catppuccin-mocha", "Catppuccin Mocha"],
  ["gruvbox-dark", "Gruvbox Dark"],
  ["gruvbox-light", "Gruvbox Light"],
  ["dracula", "Dracula"],
  ["tokyo-night", "Tokyo Night"],
  ["tokyo-night-storm", "Tokyo Night Storm"],
  ["tokyo-night-day", "Tokyo Night Day"],
];
const THEME_KEY = "royalrumble.theme";
const PICKER_KEY = "royalrumble.picker";
const MUTED_KEY = "royalrumble.spinMuted";
const PICKERS = [["wheel", "🎡 Wheel"], ["slot", "🎰 Slot machine"]];
const SPIN_MS = 7000;                     // how long a spin takes
const SPIN_UP_MS = 750;                   // the part of it spent getting up to speed
const LANDED_MS = 900;                    // then the winner shows before the confirm screen
const REEL_ROWS = 90;                     // how many rows the slot machine rolls
const REEL_ROW_PX = 72;                   // height of .reel-row in style.css
const NAME_SAVE_DELAY = 900; // ms after the last keystroke a name is saved
const LABEL_IDEAS = ["Men's", "Women's"];

// ------------------------------------------------------------------ helpers

/** h("div", {class: "x", onclick: fn}, "text", childNode, [more]) */
function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (k === "value") el.value = v;
    else if (k === "checked") el.checked = !!v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat(Infinity)) {
    if (c == null || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

/** h() for SVG elements; attributes only. */
function svg(tag, attrs = {}, ...children) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  el.append(...children.flat());
  return el;
}

const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** "30 entrants · 5 numbers each" */
const rumbleSize = (r) => `${r.entrants} entrants · ${plural(r.numbers_per_player, "number")} each`;

function fmtDate(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso || "";
  return d.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

async function api(method, url, json) {
  const init = { method, headers: { Accept: "application/json" } };
  if (json !== undefined) {
    init.body = JSON.stringify(json);
    init.headers["Content-Type"] = "application/json";
  }
  let res;
  try {
    res = await fetch(url, init);
  } catch {
    throw Object.assign(new Error("Can't reach the Royal Rumble Game server. Is it still running?"), { offline: true });
  }
  let body = null;
  try { body = await res.json(); } catch { /* empty body */ }
  if (!res.ok) {
    const detail = body && body.detail;
    const err = new Error(typeof detail === "string" ? detail : `Request failed (HTTP ${res.status})`);
    err.state = body && body.state;
    throw err;
  }
  return body;
}

// -------------------------------------------------------------------- state

let S = null;                   // last state from the server
const ui = {
  tab: "rumble",                // rumble | history | ranking (kept in the URL hash)
  historyOpen: null,            // id of the past Rumble shown in History
  history: null,                // last /api/history reply
  detail: null,                 // last /api/rumbles/{id} reply for historyOpen
  historyStale: true,
  ranking: null,                // last ranking list from the server
  rankingStale: true,
  placing: null,                // id of the Rumble waiting to be placed (#ranking/place/{id})
  placeRumble: null,            // last /api/rumbles/{id} reply for placing
  placePos: null,               // position typed for it
  rankAdd: { event: "", label: "", position: "" },  // the "add an unplayed Rumble" form
  rankMoved: null,              // id of the entry just added or moved (highlighted)
  drag: null,                   // {id, from} while a ranking row is dragged; {place: true, from} for the placeholder
  names: {},                    // "player:number" -> wrestler name being typed
  nameTimers: {},
  playerDraft: null,            // [a, b] while the player names form is open
  pool: null,                   // last pool from the server (the Rumbles still to watch)
  poolStale: true,
  poolOpen: false,              // whether "Manage pool" is unfolded
  poolAdd: { event: "", label: "" },  // its add form
  picker: "wheel",              // wheel | slot (remembered in the browser)
  spin: null,                   // the spin going on: {waiting: true}, then see spinPool()
  pick: null,                   // the pool entry it picked, waiting for a yes
  sound: null,                  // the players' own spin sound (an Audio), if there is one
  muted: false,                 // its mute button (remembered in the browser)
  wheelAngle: 0,                // where the wheel stopped, in degrees
  reel: null,                   // the three rows the slot machine stopped on
  setupEntrants: null,          // entrant count typed on the Setup screen
  meta: {},                     // "id:event" / "id:label" -> text being typed
  confirm: null,                // "discard" | "start-over" | "quit" | "reopen" | "finish" | "remove:{id}" | "pool:{id}"
  celebrate: null,              // id of the Rumble just finished (result card)
  celebrateSaved: true,         // whether finishing it was saved
  dismissed: new Set(),
  stopped: false,
};
let flashTimer = null;
let confirmFor = null;          // the Rumble (id:status) a discard/reopen confirm is for
let pointerHeld = false;        // a mouse button or finger is down
let renderDeferred = false;
let queue = Promise.resolve();  // changes are sent one at a time, in order
let pending = 0;

function flash(text, kind = "ok") {
  const el = document.getElementById("flash");
  el.replaceChildren(h("div", { class: `flash-msg ${kind}` }, text));
  clearTimeout(flashTimer);
  flashTimer = setTimeout(() => el.replaceChildren(), kind === "error" ? 7000 : 3000);
}

/** Send one change. Changes queue up rather than being dropped, so quick
 *  taps on a counter all count. Resolves to the reply, or null on error. */
function act(method, url, json, okText) {
  if (ui.stopped) return Promise.resolve(null);
  pending += 1;
  document.body.classList.add("busy");
  const run = async () => {
    try {
      const out = await api(method, url, json);
      if (out && out.state) setState(out.state);
      if (out && out.saved === false) flash(`Not saved! ${out.save_error || ""}`, "error");
      else if (okText) flash(typeof okText === "function" ? okText(out) : okText);
      return out;
    } catch (e) {
      if (e.state) setState(e.state); else render();
      flash(e.message, "error");
      return null;
    } finally {
      pending -= 1;
      if (!pending) document.body.classList.remove("busy");
    }
  };
  const p = queue.then(run);
  queue = p.catch(() => null);
  return p;
}

function setState(state) {
  S = state;
  ui.historyStale = true;
  ui.rankingStale = true;
  ui.poolStale = true;
  const r = S.current;
  // A discard or reopen question belongs to one Rumble in one state;
  // don't carry it over to the next Rumble.
  const now = r ? `${r.id}:${r.status}` : null;
  if (now !== confirmFor) {
    if (ui.confirm === "discard" || ui.confirm === "finish") ui.confirm = null;
    confirmFor = now;
  }
  if (!r || r.status !== "setup") ui.setupEntrants = null;
  // Forget typed names that are saved now (or whose Rumble is gone).
  for (const key of Object.keys(ui.names)) {
    const w = r && r.wrestlers.find((x) => wkey(x) === key);
    if (!w || (w.name === ui.names[key].trim() && !ui.nameTimers[key])) delete ui.names[key];
  }
  render();
}

const wkey = (w) => `${w.player}:${w.number}`;
const rumbleUrl = (r) => `/api/rumbles/${r.id}`;
const wrestlerUrl = (r, w) => `/api/rumbles/${r.id}/wrestlers/${w.player}/${w.number}`;
const otherPlayer = (p) => 1 - p;

// ------------------------------------------------------------------- themes

function setupThemes() {
  const select = document.getElementById("theme");
  for (const [key, name] of THEMES) select.append(h("option", { value: key }, name));
  let current = null;
  try { current = localStorage.getItem(THEME_KEY); } catch { /* storage blocked */ }
  if (!THEMES.some(([k]) => k === current)) current = "nord";
  document.documentElement.dataset.theme = current;
  select.value = current;
  select.addEventListener("change", () => {
    document.documentElement.dataset.theme = select.value;
    try { localStorage.setItem(THEME_KEY, select.value); } catch { /* ignore */ }
  });
}

// ------------------------------------------------------------------ routing

function readHash() {
  const [tab, id, placeId] = location.hash.replace(/^#/, "").split("/");
  ui.tab = ["history", "ranking"].includes(tab) ? tab : "rumble";
  const placing = ui.tab === "ranking" && id === "place" && /^\d+$/.test(placeId || "") ? Number(placeId) : null;
  if (placing !== ui.placing) { ui.placeRumble = null; ui.placePos = null; }
  ui.placing = placing;
  if (ui.tab === "ranking") ui.rankingStale = true; else ui.rankMoved = null;
  const open = ui.tab === "history" && /^\d+$/.test(id || "") ? Number(id) : null;
  if (open !== ui.historyOpen) {
    ui.detail = null;
    if (ui.confirm === "reopen") ui.confirm = null;
  }
  ui.historyOpen = open;
  if (ui.tab === "history") ui.historyStale = true;
  if (ui.tab === "rumble") ui.poolStale = true;
}

function go(hash) {
  if (location.hash === hash) { readHash(); render(); } else location.hash = hash;
}

async function loadHistory() {
  ui.historyStale = false;
  try {
    ui.history = await api("GET", "/api/history");
    if (ui.historyOpen != null) ui.detail = await api("GET", `/api/rumbles/${ui.historyOpen}`);
  } catch (e) {
    flash(e.message, "error");
    if (ui.historyOpen != null) ui.detail = { error: e.message };
  }
  render();
}

async function loadRanking() {
  ui.rankingStale = false;
  try {
    ui.ranking = (await api("GET", "/api/ranking")).ranking;
    if (ui.placing != null) ui.placeRumble = await api("GET", `/api/rumbles/${ui.placing}`);
  } catch (e) {
    flash(e.message, "error");
    if (ui.placing != null && !ui.placeRumble) ui.placeRumble = { error: e.message };
  }
  render();
}

// ------------------------------------------------------------------- render

// Re-rendering replaces the nodes. A click needs its press and release on
// the same node, so a reply arriving between them would drop a fast tap.
// While a pointer is down, wait and render right after the release (the
// click fires first, on the nodes that were pressed).
function holdRendering() {
  document.addEventListener("pointerdown", () => { pointerHeld = true; }, true);
  const release = () => {
    pointerHeld = false;
    if (renderDeferred) { renderDeferred = false; setTimeout(render, 0); }
  };
  for (const type of ["pointerup", "pointercancel"]) document.addEventListener(type, release, true);
  window.addEventListener("blur", release);
}

function render() {
  if (ui.stopped || !S) return;
  // A drag (ranking rows) needs its nodes to stay put until the drop too.
  if (pointerHeld || ui.drag) { renderDeferred = true; return; }
  const st = S.status;
  document.getElementById("data-file").textContent = st.data_file;
  document.getElementById("quit").hidden = !st.can_quit;
  const pill = document.getElementById("save-pill");
  const saving = st.ready && !st.load_failed;
  pill.hidden = !st.ready;
  pill.className = `pill ${saving ? "good" : "bad"}`;
  pill.textContent = saving ? "Saving on" : "Not saving";
  pill.title = saving ? `Saving to ${st.data_file}` : "Saving is disabled: the data file could not be loaded";

  const tabs = document.getElementById("tabs");
  tabs.hidden = !st.ready || !S.players.length;
  for (const a of tabs.querySelectorAll(".tab")) {
    const on = a.dataset.tab === ui.tab;
    a.classList.toggle("active", on);
    if (on) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  }
  renderBanners();

  // Keep focus (and the caret) across re-renders, e.g. while typing a name.
  const active = document.activeElement;
  const key = active && active.dataset ? active.dataset.key : null;
  const caret = key && typeof active.selectionStart === "number" ? [active.selectionStart, active.selectionEnd] : null;

  const app = document.getElementById("app");
  let view;
  if (!st.ready) view = renderBlocked();
  else if (!S.players.length) view = renderFirstRun();
  else if (ui.tab === "history") view = renderHistory();
  else if (ui.tab === "ranking") view = renderRanking();
  else if (!S.current) view = renderHome();
  else if (S.current.status === "setup") view = renderSetup(S.current);
  else view = renderLive(S.current);
  app.dataset.view = !st.ready ? "blocked" : !S.players.length ? "first-run"
    : ui.tab !== "rumble" ? ui.tab : S.current ? S.current.status : "home";
  if (!pickerShown()) stopSpinSound();
  app.replaceChildren(...[view].flat().filter(Boolean));  // null would show as text

  if (key) {
    const el = app.querySelector(`[data-key="${CSS.escape(key)}"]`);
    if (el) {
      el.focus({ preventScroll: true });
      if (caret && el.setSelectionRange) try { el.setSelectionRange(...caret); } catch { /* not text */ }
    }
  }
}

function banner(key, kind, title, body, actions = [], dismissable = true) {
  if (dismissable && ui.dismissed.has(key)) return null;
  return h("section", { class: `banner ${kind}`, role: kind === "bad" ? "alert" : null },
    h("div", { class: "banner-text" }, h("strong", {}, title), ...body),
    h("div", { class: "banner-actions" },
      ...actions,
      dismissable ? h("button", {
        class: "icon-btn", type: "button", title: "Dismiss", "aria-label": "Dismiss",
        onclick: () => { ui.dismissed.add(key); renderBanners(); },
      }, "✕") : null));
}

function renderBanners() {
  if (ui.stopped || !S) return;
  const st = S.status;
  const out = [];
  if (ui.confirm === "quit" && st.can_quit) {
    out.push(banner("quit", "info", "Stop Royal Rumble Game?", [
      h("p", {}, "Everything is saved. The page stops working until you start the app again."),
    ], [
      h("button", { class: "btn danger", type: "button", onclick: quit }, "Quit"),
      h("button", { class: "btn", type: "button", onclick: () => { ui.confirm = null; renderBanners(); } }, "Keep playing"),
    ], false));
  }
  if (st.ready && st.load_failed) {
    const body = [
      h("p", {}, "The data file could not be loaded:"),
      h("p", {}, h("code", {}, st.data_file)),
      h("p", { class: "detail" }, st.load_error),
    ];
    const actions = [];
    if (st.can_start_over) {
      body.push(h("p", {}, "A copy of the file was saved as: ", h("code", {}, st.corrupt_backup)));
      body.push(h("p", {}, "Nothing can be changed or saved until you choose to start over."));
      if (ui.confirm !== "start-over") {
        actions.push(h("button", { class: "btn danger", type: "button",
          onclick: () => { ui.confirm = "start-over"; renderBanners(); } }, "Start over…"));
      } else {
        body.push(h("p", { class: "confirm-text" },
          "Start with no players and no Rumbles, and allow saving? The next save replaces the data file (the copy above is kept)."));
        actions.push(
          h("button", { class: "btn danger", type: "button", onclick: async () => {
            const ok = await act("POST", "/api/session/start-over", { confirm: true }, "Started over. Saving is on.");
            if (ok) { ui.confirm = null; render(); }
          } }, "Yes, start over"),
          h("button", { class: "btn", type: "button", onclick: () => { ui.confirm = null; renderBanners(); } }, "Keep file as is"));
      }
    } else {
      body.push(h("p", {}, h("strong", {}, "A backup copy could NOT be made"),
        ", so saving stays disabled and starting over is not offered. Close the app, copy the data file somewhere safe (or fix it), move it out of the way, then restart."));
    }
    out.push(banner("load-failed", "bad", "Could not load your data", body, actions, false));
  }
  if (st.ready && !st.load_failed && st.last_save_error) {
    out.push(banner(`save:${st.last_save_error}`, "bad", "Could not save",
      [h("p", {}, "Your changes are kept on this page and saved with the next change, but they may be lost if the app stops now."),
        h("p", { class: "detail" }, st.last_save_error)]));
  }
  document.getElementById("banners").replaceChildren(...out.filter(Boolean));
}

function renderBlocked() {
  const st = S.status;
  const locked = !!st.lock_error;
  return h("section", { class: "card blocked" },
    h("div", { class: "blocked-icon", "aria-hidden": "true" }, locked ? "🔒" : "⚠️"),
    h("h2", {}, locked ? "Royal Rumble Game is already running" : "Royal Rumble Game could not start"),
    h("p", {}, locked
      ? "Another copy is using this data file. Only one copy can use it at a time, so the two don't overwrite each other's scores."
      : "The data file could not be opened."),
    h("p", { class: "detail" }, st.lock_error || st.startup_error),
    h("p", {}, "Data file: ", h("code", {}, st.data_file)),
    locked ? h("p", { class: "muted" }, "Quit the other copy (its Quit button, or Ctrl+C in its terminal), then try again.") : null,
    h("button", { class: "btn primary", type: "button", onclick: async () => {
      const o = await act("POST", "/api/session/retry", undefined, (x) => x.state.status.ready ? "Data file opened." : null);
      if (o && !o.state.status.ready) flash(locked ? "Still in use by another copy." : "Still can't open the data file.", "error");
    } }, "Try again"));
}

// ---------------------------------------------------------------- first run

function playersForm(submitText, onDone) {
  const d = ui.playerDraft || (ui.playerDraft = [...(S.players.length ? S.players : ["", ""])]);
  const max = S.limits.max_player_name;
  const submit = async (e) => {
    e.preventDefault();
    const out = await act("POST", "/api/players", { names: d.map((n) => n.trim()) }, "Players saved.");
    if (out) { ui.playerDraft = null; if (onDone) onDone(); render(); }
  };
  return h("form", { class: "players-form", onsubmit: submit },
    [0, 1].map((p) => h("label", { class: `field p${p}` },
      h("span", {}, `Player ${p + 1}`),
      h("input", { type: "text", value: d[p], maxlength: max, required: true, autocomplete: "off",
        "data-key": `player:${p}`, placeholder: p ? "e.g. Sam" : "e.g. Eric",
        oninput: (e) => { d[p] = e.target.value; } }))),
    h("div", { class: "row-end" },
      onDone ? h("button", { class: "btn", type: "button", onclick: () => { ui.playerDraft = null; onDone(); render(); } }, "Cancel") : null,
      h("button", { class: "btn primary big", type: "submit" }, submitText)));
}

function renderFirstRun() {
  return h("section", { class: "card hero" },
    h("div", { class: "hero-icon", "aria-hidden": "true" }, "👑"),
    h("h2", { class: "hero-title" }, "Who's playing?"),
    h("p", { class: "muted" }, "Two players, each dealt their own entry numbers for every Rumble. The names are kept for every Rumble you play."),
    playersForm("Save players"));
}

// ------------------------------------------------------- next Rumble picker

// The server draws the pick before anything moves; the wheel and the slot
// machine only reveal it. An animation is a plain description in ui.spin
// (where it starts, where it ends, when it began), so any frame, or a
// re-render in the middle, can work out where everything is right now.

const reducedMotion = () => !!window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Short enough for a slice of the wheel: "2018 Men's". */
function shortName(e, max = 26) {
  const name = `${e.event.replace(/^royal rumble\s+(?=\S)/i, "")} ${e.label}`.trim();
  const chars = [...name];
  return chars.length > max ? `${chars.slice(0, max - 1).join("").trimEnd()}…` : name;
}

function setPool(pool) {
  ui.pool = pool;
  ui.poolStale = false;
  if (ui.pick && !pool.some((e) => e.id === ui.pick.id)) ui.pick = null;
}

async function loadPool() {
  ui.poolStale = false;
  try {
    setPool((await api("GET", "/api/pool")).pool);
  } catch (e) {
    flash(e.message, "error");
  }
  render();
}

/** A pool change; the reply carries the new list. */
function poolAct(method, url, json, okText) {
  return act(method, url, json, okText).then((out) => {
    if (out && out.pool) { setPool(out.pool); render(); }
    return out;
  });
}

function setPicker(kind) {
  ui.picker = kind;
  try { localStorage.setItem(PICKER_KEY, kind); } catch { /* ignore */ }
  render();
}

// The spin sound is the players' own file (sounds/spin.mp3 next to the data
// file). Without one there is no sound and no mute button.

async function loadSpinSound() {
  try {
    const res = await fetch("/api/spin-sound");
    if (!res.ok) return;
    // Kept in memory, so it starts together with the spin.
    const sound = new Audio(URL.createObjectURL(await res.blob()));
    sound.muted = ui.muted;
    // Not something the browser can play: the same as no file.
    sound.addEventListener("error", () => { ui.sound = null; render(); });
    ui.sound = sound;
    render();
  } catch { /* no sound then */ }
}

/** Play it from the beginning, for a spin that starts now. */
function startSpinSound() {
  if (!ui.sound || document.hidden || !pickerShown()) return;
  ui.sound.currentTime = 0;
  ui.sound.play().catch(() => { /* paused again, or blocked by the browser */ });
}

/** The sound only plays where its mute button is: render() stops it once the
 *  picker is left. */
const pickerShown = () => document.getElementById("app").dataset.view === "home";

function stopSpinSound() {
  if (ui.sound) ui.sound.pause();
}

/** Muting only silences it, so unmuting during a spin is still in step. */
function toggleMuted() {
  ui.muted = !ui.muted;
  if (ui.sound) ui.sound.muted = ui.muted;
  try { localStorage.setItem(MUTED_KEY, ui.muted ? "1" : "0"); } catch { /* ignore */ }
  render();
}

async function spinPool() {
  if (ui.spin) return;
  stopSpinSound();
  ui.spin = { waiting: true };
  ui.pick = null;
  ui.confirm = null;
  render();
  const out = await act("POST", "/api/pool/spin");
  if (!out) { ui.spin = null; render(); return; }
  setPool(out.pool);
  const s = { kind: ui.picker, entry: out.entry, pool: out.pool, start: performance.now(), landed: false };
  if (s.kind === "wheel") planWheel(s); else planReel(s);
  if (reducedMotion()) {
    settle(s);
    ui.spin = null;
    ui.pick = s.entry;
    render();
    return;
  }
  ui.spin = s;
  startSpinSound();
  render();
  requestAnimationFrame(spinFrame);
}

/** Leave the wheel or the reel where the spin ended. */
function settle(s) {
  if (s.kind === "wheel") ui.wheelAngle = s.to % 360;
  else ui.reel = s.strip.slice(0, 3);
}

function spinFrame() {
  const s = ui.spin;
  if (!s || s.waiting || ui.stopped) return;
  const t = performance.now() - s.start;
  if (t >= SPIN_MS + LANDED_MS) {
    ui.spin = null;
    // Unless it was ranked (so left the pool) on another tab meanwhile.
    ui.pick = ui.pool.some((e) => e.id === s.entry.id) ? s.entry : null;
    render();
    return;
  }
  const rotor = document.querySelector(".wheel-rotor");
  if (rotor && s.kind === "wheel") rotor.style.transform = `rotate(${wheelAngleAt(s, t)}deg)`;
  const strip = document.querySelector(".reel-strip");
  if (strip && s.kind === "slot") strip.style.transform = `translateY(${reelOffsetAt(s, t)}px)`;
  if (t >= SPIN_MS && !s.landed) {
    s.landed = true;
    settle(s);
    render();                                   // marks the winner
  }
  requestAnimationFrame(spinFrame);
}

// How a spin runs down from full speed: the distance covered at a share u of
// the time left. The speed falls fast at first, as (1 - u²)⁶, but a part of
// it (CREEP) lasts to the end as 1 - u, so the last few names creep past and
// keep you guessing. The reel's names are taller than the wheel's slices, so
// it needs more of it.
const CREEP = { wheel: 0.1, slot: 0.2 };
const coast = (u, creep) => creep * (u - u ** 2 / 2) + (1 - creep)
  * (u - 2 * u ** 3 + 3 * u ** 5 - (20 * u ** 7) / 7 + (5 * u ** 9) / 3 - (6 * u ** 11) / 11 + u ** 13 / 13);

/** How far spin s is (0 to 1) after t ms. It moves like something heavy:
 *  the speed builds up from nothing during SPIN_UP_MS (as sin², so the push
 *  is smooth too), then it coasts. This is the area under that speed. */
function spinEase(s, t) {
  const a = SPIN_UP_MS / SPIN_MS;
  const up = (y) => y / 2 - (a / (2 * Math.PI)) * Math.sin((Math.PI * y) / a);
  const down = (u) => (1 - a) * coast(u, CREEP[s.kind]);
  const x = Math.min(1, Math.max(0, t / SPIN_MS));
  return (x < a ? up(x) : up(a) + down((x - a) / (1 - a))) / (up(a) + down(1));
}

// The pointer is on the right, where the winning name reads level. Slice i
// is centred (i + 0.5) slices clockwise from there.
function planWheel(s) {
  const slice = 360 / s.pool.length;
  const i = s.pool.findIndex((e) => e.id === s.entry.id);
  // Stop anywhere in the slice, even close to its edge.
  const target = -(i + 0.5 + (Math.random() - 0.5) * 0.86) * slice;
  s.from = ui.wheelAngle;
  s.to = s.from + 360 * 4 + ((((target - s.from) % 360) + 360) % 360);
}

const wheelAngleAt = (s, t) => s.from + (s.to - s.from) * spinEase(s, t);

// The strip starts with the rows it ends on (the pick in the middle of
// three) and ends with the rows showing now, so it rolls downwards from now
// to then.
function planReel(s) {
  const other = (not) => {
    const choices = s.pool.filter((e) => e.id !== not.id);
    return choices.length ? choices[Math.floor(Math.random() * choices.length)] : not;
  };
  const strip = [other(s.entry), s.entry];
  while (strip.length < REEL_ROWS) strip.push(other(strip[strip.length - 1]));
  s.strip = [...strip, ...idleReel(s.pool)];
}

function reelOffsetAt(s, t) {
  return -(s.strip.length - 3) * REEL_ROW_PX * (1 - spinEase(s, t));
}

function idleReel(pool) {
  const known = new Set(pool.map((e) => e.id));
  if (!ui.reel || !ui.reel.every((e) => known.has(e.id))) ui.reel = [0, 1, 2].map((k) => pool[k % pool.length]);
  return ui.reel;
}

function renderWheel(pool, s) {
  const n = pool.length;
  const R = 290;
  const point = (turn, r) => {
    const a = turn * 2 * Math.PI;
    return `${(r * Math.cos(a)).toFixed(2)} ${(r * Math.sin(a)).toFixed(2)}`;
  };
  const size = Math.min(15, ((2 * Math.PI * 230) / n) * 0.62);
  const slices = pool.map((e, i) => {
    // Four colours in turn; the last slice must not match the first.
    const colour = i === n - 1 && i > 0 && i % 4 === 0 ? 2 : i % 4;
    const won = s && s.landed && e.id === s.entry.id;
    return svg("g", { class: `slice c${colour}${won ? " won" : ""}` },
      n === 1 ? svg("circle", { r: R })
        : svg("path", { d: `M0 0L${point(i / n, R)}A${R} ${R} 0 0 1 ${point((i + 1) / n, R)}Z` }),
      svg("text", { x: R - 14, y: 0, "font-size": size.toFixed(1), transform: `rotate(${((i + 0.5) * 360) / n})` }, shortName(e)));
  });
  const angle = s ? wheelAngleAt(s, performance.now() - s.start) : ui.wheelAngle;
  return h("div", { class: "wheel", "aria-hidden": "true" },
    h("div", { class: "wheel-rotor", style: `transform: rotate(${angle}deg)` },
      svg("svg", { viewBox: "-300 -300 600 600" }, slices, svg("circle", { class: "rim", r: R }))),
    h("div", { class: "wheel-hub" }, "👑"),
    h("div", { class: "wheel-pointer" }));
}

function renderSlot(pool, s) {
  const strip = s ? s.strip : idleReel(pool);
  const offset = s ? reelOffsetAt(s, performance.now() - s.start) : 0;
  return h("div", { class: `slot${s && s.landed ? " landed" : ""}`, "aria-hidden": "true" },
    h("div", { class: "reel" },
      h("div", { class: "reel-strip", style: `transform: translateY(${offset}px)` },
        strip.map((e) => h("div", { class: "reel-row" },
          h("span", { class: "reel-event" }, e.event),
          e.label ? h("span", { class: "label-tag" }, e.label) : null)))),
    h("div", { class: "payline" }));
}

/** The pick, waiting for a yes: start it, or spin again. */
function renderPick(e) {
  const start = async () => {
    if (ui.pick !== e) return;                  // a second click while it is sent
    ui.pick = null;
    stopSpinSound();
    const out = await act("POST", "/api/rumbles",
      { event: e.event, label: e.label, entrants: e.entrants }, "Numbers dealt!");
    ui.pick = out ? null : e;                   // also drops one made while it was sent
    if (!out) render();
  };
  return h("div", { class: "pick", role: "status" },
    h("div", { class: "result-event" }, "Your next Rumble"),
    h("h2", { class: "pick-title" }, e.event),
    e.label ? h("div", { class: "label-tag pick-label" }, e.label) : null,
    h("p", { class: "muted" }, `${e.entrants} entrants`),
    h("div", { class: "pick-actions" },
      h("button", { class: "btn primary big", type: "button", "data-key": "pick-start", onclick: start }, "🤼 Start this Rumble"),
      h("button", { class: "btn big", type: "button", "data-key": "pick-again", onclick: spinPool }, "🔁 Spin again")));
}

/** Pick from the Manage pool list: from here on the same as a spin that
 *  landed on it. Nothing is sent, so the pool stays as it is. */
function pickFromPool(e) {
  if (ui.spin) return;
  stopSpinSound();
  ui.confirm = null;
  ui.pick = e;
  render();
  // The pick shows at the top, often a screen or more above the list.
  window.scrollTo(0, 0);
}

function renderPicker() {
  const s = ui.spin && !ui.spin.waiting ? ui.spin : null;
  const pool = s ? s.pool : ui.pool;
  const kind = s ? s.kind : ui.picker;
  let stage;
  if (ui.pick) stage = renderPick(ui.pick);
  else if (!pool.length) {
    stage = h("div", { class: "pool-empty" },
      h("div", { class: "hero-icon", "aria-hidden": "true" }, "🏁"),
      h("h2", { class: "hero-title" }, "The pool is empty"),
      h("p", { class: "muted" }, "There is no Rumble left to pick. Add one below, then spin for it."));
  } else {
    stage = [
      kind === "wheel" ? renderWheel(pool, s) : renderSlot(pool, s),
      h("div", { class: "spin-row" },
        h("button", { class: "btn primary big", type: "button", "data-key": "spin", disabled: !!ui.spin, onclick: spinPool },
          ui.spin ? "Spinning…" : "🎲 Spin")),
    ];
  }
  return h("section", { class: "card picker-card" },
    h("div", { class: "card-head" }, h("h2", {}, "Next Rumble"),
      h("div", { class: "picker-switch", role: "group", "aria-label": "Picker" },
        PICKERS.map(([k, name]) => h("button", { type: "button", class: `chip${ui.picker === k ? " on" : ""}`,
          "aria-pressed": String(ui.picker === k), "data-key": `picker:${k}`, disabled: !!ui.spin,
          onclick: () => setPicker(k) }, name))),
      ui.sound ? h("button", { class: "icon-btn mute-btn", type: "button", "data-key": "mute",
        "aria-label": "Mute the spin sound", "aria-pressed": String(ui.muted),
        title: ui.muted ? "Spin sound is off" : "Spin sound is on", onclick: toggleMuted }, ui.muted ? "🔇" : "🔊") : null),
    stage);
}

function renderManagePool() {
  const lim = S.limits;
  const a = ui.poolAdd;
  const busy = !!ui.spin;                       // the list on the wheel stays as it is
  const add = async (ev) => {
    ev.preventDefault();
    if (!a.event.trim()) { flash("Please enter the event name, e.g. Royal Rumble 1997.", "error"); return; }
    const out = await poolAct("POST", "/api/pool", { event: a.event.trim(), label: a.label.trim() },
      (o) => `Added ${entryName(o.entry)} to the pool.`);
    if (out) { ui.poolAdd = { event: "", label: "" }; render(); }
  };
  const row = (e) => h("li", { class: "pool-row", "data-pool": e.id },
    ui.confirm === `pool:${e.id}`
      ? h("div", { class: "confirm-inline" },
        h("span", { class: "confirm-text" }, `Remove ${shortName(e)}?`),
        h("button", { class: "btn small danger", type: "button", disabled: busy,
          onclick: () => poolAct("DELETE", `/api/pool/${e.id}`, undefined, `Removed ${entryName(e)} from the pool.`)
            .then(() => { ui.confirm = null; render(); }) }, "Remove"),
        h("button", { class: "btn small", type: "button", onclick: () => { ui.confirm = null; render(); } }, "Keep"))
      : [
        h("span", { class: "pool-name" }, e.event),
        e.label ? h("span", { class: "label-tag" }, e.label) : null,
        h("span", { class: "muted small-text" }, `${e.entrants} entrants`),
        h("button", { class: "btn small", type: "button", disabled: busy, "data-key": `pool-pick:${e.id}`,
          title: "Make this your next Rumble", "aria-label": `Pick ${entryName(e)}`,
          onclick: () => pickFromPool(e) }, "Pick"),
        h("button", { class: "icon-btn", type: "button", disabled: busy, title: "Remove from the pool",
          "aria-label": `Remove ${entryName(e)} from the pool`,
          onclick: () => { ui.confirm = `pool:${e.id}`; render(); } }, "✕"),
      ]);
  const sorted = [...ui.pool].sort((x, y) => entryName(x).localeCompare(entryName(y), undefined, { numeric: true }));
  return h("details", { class: "card pool-card", open: ui.poolOpen || !ui.pool.length,
    ontoggle: (e) => { ui.poolOpen = e.target.open; } },
  h("summary", {}, h("h2", {}, "Manage pool"), h("span", { class: "count" }, plural(ui.pool.length, "Rumble"))),
  h("form", { class: "rank-add", onsubmit: add },
    h("input", { type: "text", class: "event-input", value: a.event, maxlength: lim.max_event, required: true,
      "data-key": "pool-event", placeholder: "Event, e.g. Royal Rumble 1999", autocomplete: "off",
      "aria-label": "Event name", oninput: (e) => { a.event = e.target.value; } }),
    h("input", { type: "text", class: "label-input", value: a.label, maxlength: lim.max_label, "data-key": "pool-label",
      placeholder: "Label (optional)", autocomplete: "off", "aria-label": "Label",
      oninput: (e) => { a.label = e.target.value; } }),
    LABEL_IDEAS.map((l) => h("button", { type: "button", class: `chip${a.label === l ? " on" : ""}`,
      onclick: () => { a.label = a.label === l ? "" : l; render(); } }, l)),
    h("button", { class: "btn primary", type: "submit", disabled: busy }, "Add")),
  h("p", { class: "muted hint" }, "The Rumbles you still want to watch. Pick one to play it next without a spin. One leaves the pool by itself when you finish or rank it."),
  sorted.length ? h("ul", { class: "pool-list" }, sorted.map(row)) : null);
}

// --------------------------------------------------------------------- home

function renderHome() {
  if (ui.poolStale) loadPool();
  const t = S.totals;
  return [
    h("div", { class: "home-main" }, ui.pool ? [renderPicker(), renderManagePool()]
      : h("section", { class: "card" }, "Loading…")),
    h("section", { class: "card side-card" },
      h("div", { class: "card-head" }, h("h2", {}, "Players"),
        ui.playerDraft ? null : h("button", { class: "btn small ghost", type: "button",
          onclick: () => { ui.playerDraft = [...S.players]; render(); } }, "Rename")),
      ui.playerDraft ? playersForm("Save names", () => {}) : h("div", { class: "totals-mini" },
        [0, 1].map((p) => h("div", { class: `mini p${p}` },
          h("div", { class: "mini-name" }, S.players[p]),
          h("div", { class: "mini-stats muted" },
            t.rumbles ? `${plural(t.players[p].games_won, "win")} · ${t.players[p].total_points} pts · avg ${t.players[p].average}` : "No Rumbles yet")))),
      t.rumbles ? h("p", { class: "hint" }, h("a", { href: "#history" }, `See all ${plural(t.rumbles, "Rumble")} in History →`)) : null),
  ];
}

// -------------------------------------------------------------------- setup

/** An inline editor for a Rumble's event name or label; saves on Enter or
 *  when the field is left. ``after`` runs once the change is saved. */
function metaEditor(r, field, after) {
  const event = field === "event";
  const key = `${r.id}:${field}`;
  const save = () => {
    if (!(key in ui.meta)) return;
    const value = ui.meta[key].trim();
    if (value === r[field]) { delete ui.meta[key]; render(); return; }
    if (event && !value) {
      flash("The event name can't be empty.", "error");
      delete ui.meta[key];
      render();
      return;
    }
    act("PATCH", rumbleUrl(r), { [field]: value }, event ? "Event name saved." : "Label saved.").then((out) => {
      delete ui.meta[key];
      render();
      if (out && after) after();
    });
  };
  return h("label", { class: `meta-field ${field}` },
    h("span", { class: "muted" }, event ? "Event" : "Label"),
    h("input", { type: "text", class: `${field}-input`, value: ui.meta[key] ?? r[field],
      maxlength: event ? S.limits.max_event : S.limits.max_label,
      placeholder: event ? "Royal Rumble 1997" : "e.g. Men's (optional)",
      "aria-label": event ? "Event name" : "Rumble label", "data-key": `meta:${key}`, autocomplete: "off",
      oninput: (e) => { ui.meta[key] = e.target.value; },
      onchange: save,
      onkeydown: (e) => {
        if (e.key === "Enter") { e.preventDefault(); e.target.blur(); }
        else if (e.key === "Escape") { delete ui.meta[key]; render(); }
      } }));
}

function rumbleTitle(r) {
  return h("div", { class: "title-block" },
    h("h2", { class: "rumble-title" }, r.event),
    r.label ? h("span", { class: "label-tag" }, r.label) : null);
}

function renderSetup(r) {
  const lim = S.limits;
  const entrants = ui.setupEntrants ?? String(r.entrants);
  const changeEntrants = () => {
    const n = Number(entrants);
    if (!Number.isInteger(n) || n < lim.min_entrants || n > lim.max_entrants) {
      flash(`The number of entrants must be a whole number from ${lim.min_entrants} to ${lim.max_entrants}.`, "error");
      return;
    }
    const dealt = (o) => {
      const each = o.rumble.numbers_per_player;
      return `Dealt again from 1 to ${n}${each < r.numbers_per_player ? `, now ${plural(each, "number")} each` : ""}.`;
    };
    act("PATCH", rumbleUrl(r), { entrants: n }, dealt).then(() => { ui.setupEntrants = null; render(); });
  };
  const each = r.numbers_per_player;
  const counts = [];
  for (let n = lim.min_numbers; n <= lim.max_numbers; n++) {
    counts.push(h("button", { type: "button", class: `chip${n === each ? " on" : ""}`, "data-key": `setup-numbers:${n}`,
      "aria-pressed": String(n === each), disabled: n > r.max_numbers,
      title: n > r.max_numbers ? `${r.entrants} entrants are enough for ${r.max_numbers} each` : null,
      onclick: () => {
        if (n !== each) act("PATCH", rumbleUrl(r), { numbers_per_player: n }, `Dealt again: ${plural(n, "number")} each.`);
      } }, String(n)));
  }
  const panels = [0, 1].map((p) => h("section", { class: `card player-panel p${p}` },
    h("div", { class: "panel-head" }, h("h2", { class: "player-name" }, S.players[p])),
    h("div", { class: `numbers${each > 5 ? " many" : ""}`, style: `--cols: ${Math.min(each, 5)}` },
      r.wrestlers.filter((w) => w.player === p).map((w) => h("div", { class: "number-chip", "data-number": w.number }, `#${w.number}`)))));
  return [
    h("section", { class: "card rumble-head" },
      h("div", { class: "head-main" },
        h("div", {},
          h("div", { class: "status-tag setup" }, "Setup"),
          rumbleTitle(r)),
        h("div", { class: "head-fields" },
          metaEditor(r, "event"),
          metaEditor(r, "label"),
          h("label", { class: "inline-field" }, h("span", { class: "muted" }, "Entrants"),
            h("input", { type: "number", class: "entrants", min: lim.min_entrants, max: lim.max_entrants, step: 1,
              value: entrants, "data-key": "setup-entrants", "aria-label": "Number of entrants",
              oninput: (e) => { ui.setupEntrants = e.target.value; render(); },
              onkeydown: (e) => { if (e.key === "Enter") { e.preventDefault(); changeEntrants(); } } })),
          Number(entrants) !== r.entrants ? h("button", { class: "btn", type: "button", onclick: changeEntrants }, "Apply and re-deal") : null)),
      h("div", { class: "numbers-pick", role: "group", "aria-label": "Numbers per player" },
        h("span", { class: "muted" }, "Numbers per player"), counts),
      h("p", { class: "muted" }, `Each player has ${plural(each, "number")} from 1 to ${r.entrants}. Changing either deals again. Re-deal as often as you like; starting the Rumble locks everything.`)),
    h("div", { class: "panels" }, panels),
    h("div", { class: "actions-bar" },
      ui.confirm === "discard"
        ? h("div", { class: "confirm-inline" }, h("span", { class: "confirm-text" }, "Discard this Rumble?"),
          h("button", { class: "btn danger", type: "button", onclick: () => act("DELETE", rumbleUrl(r), undefined, "Rumble discarded.").then(() => { ui.confirm = null; render(); }) }, "Yes, discard"),
          h("button", { class: "btn", type: "button", onclick: () => { ui.confirm = null; render(); } }, "Keep it"))
        : h("button", { class: "btn ghost", type: "button", onclick: () => { ui.confirm = "discard"; render(); } }, "Discard"),
      h("span", { class: "spacer" }),
      h("button", { class: "btn big", type: "button", onclick: () => act("POST", `${rumbleUrl(r)}/redeal`, undefined, "Dealt again.") }, "🎲 Re-deal"),
      h("button", { class: "btn primary big", type: "button", onclick: () => act("POST", `${rumbleUrl(r)}/start`, undefined, "The Rumble is on!") }, "🔔 Start Rumble")),
  ];
}

// --------------------------------------------------------------------- live

function scoreboard(r) {
  return h("div", { class: "scoreboard" },
    [0, 1].map((p) => h("div", { class: `score p${p}${r.leader === p ? " leading" : ""}` },
      h("span", { class: "score-name" }, r.players[p]),
      h("span", { class: "score-num", "data-score": p }, String(r.scores[p])),
      r.leader === p ? h("span", { class: "lead-tag" }, r.status === "finished" ? "Won" : "Leading") : null)),
    r.leader == null && r.wrestlers.some((w) => w.points.total) ? h("span", { class: "tie-tag" }, "Tied") : null);
}

function saveName(r, w) {
  const key = wkey(w);
  clearTimeout(ui.nameTimers[key]);
  delete ui.nameTimers[key];
  if (!(key in ui.names)) return;
  const name = ui.names[key].trim();
  // Compare with the latest state, not the one this card was drawn from.
  const now = S.current && S.current.id === r.id ? S.current.wrestlers.find((x) => wkey(x) === key) : null;
  if (!now || now.name === name) { delete ui.names[key]; return; }
  act("PATCH", wrestlerUrl(r, w), { name }).then((out) => {
    if (!out) return; // kept as typed; the error was shown
    if (key in ui.names && ui.names[key].trim() === name && !ui.nameTimers[key]) delete ui.names[key];
  });
}

function counter(r, w, kind, readOnly) {
  const opp = kind === "opponent";
  const count = opp ? w.opponent_eliminations : w.eliminations;
  const other = r.players[otherPlayer(w.player)];
  const send = (delta) => act("POST", `${wrestlerUrl(r, w)}/eliminations`, { kind, delta });
  const minusDisabled = opp ? count === 0 : w.eliminations <= w.opponent_eliminations;
  return h("div", { class: `counter ${kind}` },
    h("div", { class: "counter-label" }, opp ? `of ${other}'s` : "Eliminations"),
    h("div", { class: "counter-row" },
      readOnly ? null : h("button", {
        class: "btn minus", type: "button", disabled: minusDisabled,
        title: opp ? `Take back an elimination of ${other}'s wrestler` : "Take back an elimination",
        "aria-label": `Minus one ${opp ? `elimination of ${other}'s wrestler` : "elimination"} for #${w.number}`,
        onclick: () => send(-1) }, "−"),
      h("span", { class: "w-count", "data-count": kind }, String(count)),
      readOnly ? null : h("button", {
        class: `btn plus ${opp ? "opp" : ""}`, type: "button",
        title: opp ? `Eliminated one of ${other}'s wrestlers: counts as an elimination, +2 points` : "Eliminated someone: +1 point",
        "aria-label": `Plus one ${opp ? `elimination of ${other}'s wrestler` : "elimination"} for #${w.number}`,
        onclick: () => send(1) },
      // The stylesheet shows the short text when the card is narrow.
      h("span", { class: "full" }, opp ? `+ ${other}'s wrestler` : "+ Elimination"),
      h("span", { class: "short" }, opp ? `+ ${other}'s` : "+ Elim"))));
}

function toggle(r, w, field, label, readOnly, title) {
  return h("label", { class: `toggle ${field}${w[field] ? " on" : ""}${readOnly ? " ro" : ""}`, title },
    h("input", { type: "checkbox", checked: w[field], disabled: readOnly, "data-key": `${field}:${wkey(w)}`,
      onchange: (e) => {
        // The server's answer decides; a refused change is re-rendered back.
        // Send the box's own state, not the last render's: a quick double
        // click then sends true and false, and the second undoes the first.
        act("PATCH", wrestlerUrl(r, w), { [field]: e.target.checked });
      } }),
    h("span", {}, label));
}

function pointsTitle(p) {
  const parts = [];
  if (p.eliminations) parts.push(`${p.eliminations} for eliminations`);
  if (p.opponent_bonus) parts.push(`${p.opponent_bonus} opponent bonus`);
  if (p.final_four) parts.push(`${p.final_four} final four`);
  if (p.winner) parts.push(`${p.winner} winner`);
  if (p.non_roster) parts.push(`${p.non_roster} non-roster`);
  return parts.length ? parts.join(" + ") : "No points yet";
}

function wrestlerCard(r, w, readOnly) {
  const key = wkey(w);
  const typed = ui.names[key];
  const pts = S.points;
  // "Eliminated" only greys the card out, to see who is still in the ring;
  // it never changes the points.
  return h("article", { class: `wrestler${w.winner ? " is-winner" : w.final_four ? " is-ff" : ""}${w.out ? " is-out" : ""}`,
    "data-wrestler": key },
    h("div", { class: "w-top" },
      h("div", { class: "w-number", "aria-label": `Entry number ${w.number}` }, `#${w.number}`),
      readOnly
        ? h("div", { class: "w-name ro" }, w.name || h("span", { class: "muted" }, "(no name)"))
        : h("input", { type: "text", class: "w-name", value: typed ?? w.name, maxlength: S.limits.max_wrestler_name,
          placeholder: "Wrestler name", autocomplete: "off", spellcheck: "false", "data-key": `name:${key}`,
          "aria-label": `Name of wrestler #${w.number}`,
          oninput: (e) => {
            ui.names[key] = e.target.value;
            clearTimeout(ui.nameTimers[key]);
            ui.nameTimers[key] = setTimeout(() => { delete ui.nameTimers[key]; saveName(r, w); }, NAME_SAVE_DELAY);
          },
          onchange: () => saveName(r, w),
          onkeydown: (e) => { if (e.key === "Enter") { e.preventDefault(); saveName(r, w); } } }),
      h("div", { class: "toggles" },
        toggle(r, w, "final_four", "Final four", readOnly, `+${pts.final_four} points`),
        toggle(r, w, "winner", "🏆 Winner", readOnly, `+${pts.winner} points (also final four)`),
        toggle(r, w, "non_roster", "Non-roster", readOnly, `Celebrity, announcer and so on: +${pts.non_roster} points once`),
        toggle(r, w, "out", "❌ Eliminated", readOnly, "Grey this wrestler out once they're eliminated (no effect on points)"))),
    h("div", { class: "w-bottom" },
      counter(r, w, "plain", readOnly),
      counter(r, w, "opponent", readOnly),
      h("div", { class: "w-points", title: pointsTitle(w.points) },
        h("span", { class: "w-points-num" }, String(w.points.total)), h("span", { class: "muted" }, " pts"))));
}

function playerPanels(r, readOnly) {
  return h("div", { class: "panels" },
    [0, 1].map((p) => h("section", { class: `card player-panel p${p}${r.leader === p ? " leading" : ""}` },
      h("div", { class: "panel-head" },
        h("h2", { class: "player-name" }, r.players[p]),
        h("div", { class: "panel-total" }, h("span", { "data-total": p }, String(r.scores[p])), h("span", { class: "muted" }, " pts"))),
      h("div", { class: "wrestlers" }, r.wrestlers.filter((w) => w.player === p).map((w) => wrestlerCard(r, w, readOnly))))));
}

function finishRumble(r) {
  return act("POST", `${rumbleUrl(r)}/finish`, undefined, "Rumble finished and saved to History.").then((out) => {
    ui.confirm = null;
    if (out) {
      ui.celebrate = r.id;
      ui.celebrateSaved = out.saved !== false;
      go(`#history/${r.id}`);
      confetti();
    } else render();
  });
}

/** Finish Rumble. With no winner ticked it asks first, so a stray tap
 *  doesn't end the match; the winner may simply be none of ours. */
function finishUi(r, winner) {
  if (winner && ui.confirm === "finish") ui.confirm = null;
  if (ui.confirm === "finish") {
    return h("div", { class: "confirm-inline finish-confirm" },
      h("span", { class: "confirm-text" }, "Finish without a winner? Only do this if neither of you has the winner."),
      h("button", { class: "btn primary", type: "button", onclick: () => finishRumble(r) }, "Finish"),
      h("button", { class: "btn", type: "button", onclick: () => { ui.confirm = null; render(); } }, "Cancel"));
  }
  return [
    h("button", { class: "btn primary big", type: "button", title: "Save the final result",
      onclick: () => {
        if (winner) finishRumble(r);
        else { ui.confirm = "finish"; render(); }
      } },
    "🏁 Finish Rumble"),
    winner ? h("small", { class: "muted" }, `Winner: #${winner.number}${winner.name ? ` ${winner.name}` : ""} (${r.players[winner.player]})`) : null,
  ];
}

function renderLive(r) {
  const winner = r.winner != null ? r.wrestlers.find((w) => w.winner) : null;
  return [
    h("section", { class: "card rumble-head" },
      h("div", { class: "head-main" },
        h("div", {},
          h("div", { class: "status-tag live" }, "● Live"),
          rumbleTitle(r),
          h("div", { class: "muted small-text" }, rumbleSize(r))),
        scoreboard(r),
        h("div", { class: "head-actions" },
          metaEditor(r, "event"),
          metaEditor(r, "label"),
          finishUi(r, winner)))),
    playerPanels(r, false),
  ];
}

// ------------------------------------------------------------------ history

function renderHistory() {
  if (ui.historyStale || !ui.history) {
    if (!ui.historyStale && !ui.history) return h("section", { class: "card" }, "Loading…");
    loadHistory();
    if (!ui.history) return h("section", { class: "card" }, "Loading…");
  }
  if (ui.historyOpen != null) return renderHistoryDetail();
  const hist = ui.history;
  const t = hist.totals;
  const players = S.players;
  const stats = h("section", { class: "card totals" },
    h("div", { class: "card-head" }, h("h2", {}, "All time"), h("span", { class: "count" }, plural(t.rumbles, "Rumble"))),
    h("div", { class: "totals-grid" },
      [0, 1].map((p) => {
        const s = t.players[p];
        return h("div", { class: `total-card p${p}` },
          h("div", { class: "total-name" }, players[p]),
          h("div", { class: "total-stats" },
            stat("Rumbles won", s.games_won),
            stat("Total points", s.total_points),
            stat("Average", s.average),
            stat("Rumble winners", s.rumble_winners, "Times their wrestler won the Rumble")));
      })),
    t.ties ? h("p", { class: "muted hint" }, `${plural(t.ties, "tie")} (counted for neither).`) : null);
  const byId = new Map(hist.rumbles.map((r) => [r.id, r]));
  const rumbleRow = (r) => {
    const winnerName = r.winner ? `#${r.winner.number}${r.winner_name ? ` ${r.winner_name}` : ""}` : "";
    return h("tr", { class: "row-link", tabindex: 0, "data-rumble": r.id,
      onclick: () => go(`#history/${r.id}`),
      onkeydown: (e) => { if (e.key === "Enter") go(`#history/${r.id}`); } },
      h("td", { class: "rumble-cell" }, r.label || h("span", { class: "muted" }, "Rumble")),
      h("td", {}, fmtDate(r.created)),
      h("td", { class: "num" }, String(r.entrants)),
      h("td", { class: "num", "data-numbers": "" }, String(r.numbers_per_player)),
      h("td", { class: `num${r.leader === 0 ? " win" : ""}` }, String(r.scores[0])),
      h("td", { class: `num${r.leader === 1 ? " win" : ""}` }, String(r.scores[1])),
      h("td", {}, r.leader == null ? "Tie" : players[r.leader]),
      h("td", {}, r.winner ? `${winnerName} (${players[r.winner.player]})` : ""));
  };
  // Events are the main identifier: each with both players' points for the
  // whole event, then its Rumbles (e.g. the men's and the women's).
  const groups = hist.events.map((ev) => {
    const lead = ev.points[0] === ev.points[1] ? null : ev.points[0] > ev.points[1] ? 0 : 1;
    return h("tbody", { class: "event-group", "data-event": ev.event },
      h("tr", { class: "event-row" },
        h("th", { colspan: 4, scope: "rowgroup" },
          h("span", { class: "event-name" }, ev.event),
          ev.rumbles.length > 1 ? h("span", { class: "muted event-count" }, ` · ${plural(ev.rumbles.length, "Rumble")}`) : null),
        h("td", { class: `num event-points${lead === 0 ? " win" : ""}` }, String(ev.points[0])),
        h("td", { class: `num event-points${lead === 1 ? " win" : ""}` }, String(ev.points[1])),
        h("td", { class: "event-lead" }, lead == null ? "Even" : `${players[lead]} +${Math.abs(ev.points[0] - ev.points[1])}`),
        h("td", {})),
      ev.rumbles.map((id) => byId.get(id)).filter(Boolean).map(rumbleRow));
  });
  const list = h("section", { class: "card" },
    h("div", { class: "card-head" }, h("h2", {}, "By event"),
      groups.length ? h("a", { class: "btn small", href: "/api/export.csv", download: "royal-rumble-history.csv",
        title: "One row per wrestler of every finished Rumble, for spreadsheets" }, "⬇ CSV") : null,
      groups.length ? h("a", { class: "btn small", href: "/api/export.json", download: "royal-rumble-history.json",
        title: "Everything, with scores and totals" }, "⬇ JSON") : null),
    groups.length ? h("table", { class: "history-table" },
      h("thead", {}, h("tr", {},
        h("th", {}, "Event / Rumble"), h("th", {}, "Date"), h("th", { class: "num" }, "Entrants"),
        h("th", { class: "num", title: "Entry numbers per player" }, "Numbers each"),
        h("th", { class: "num" }, players[0]), h("th", { class: "num" }, players[1]),
        h("th", {}, "Won by"), h("th", {}, "Rumble winner"))),
      groups)
      : h("p", { class: "muted" }, "No finished Rumbles yet. Finish one and it shows up here."));
  return [stats, list];
}

function resultCard(r) {
  const w = r.wrestlers.find((x) => x.winner);
  const lead = r.leader;
  const headline = lead == null
    ? `It's a tie, ${r.scores[0]} to ${r.scores[1]}!`
    : `${r.players[lead]} wins, ${r.scores[lead]} to ${r.scores[1 - lead]}!`;
  return h("section", { class: "card result", role: "status" },
    h("div", { class: "result-trophy", "aria-hidden": "true" }, "🏆"),
    h("div", { class: "result-text" },
      h("div", { class: "result-event" }, r.label ? `${r.event} · ${r.label}` : r.event),
      h("h2", { class: "result-title" }, headline),
      w ? h("p", {}, `#${w.number}${w.name ? ` ${w.name}` : ""} won the Rumble for ${r.players[w.player]}.`) : null,
      // Every save writes everything, so a later save that works saves
      // this result too.
      ui.celebrateSaved || !S.status.last_save_error
        ? h("p", { class: "muted", "data-saved": "yes" }, "Saved to History. Reopen it below if something needs fixing.")
        : h("p", { class: "result-unsaved", "data-saved": "no" },
          h("strong", {}, "Not saved yet! "),
          "The result is kept while the app runs and is saved with the next change that works. See the message above.")),
    h("div", { class: "result-actions" },
      (S.ranked_rumbles || []).includes(r.id)
        ? h("a", { class: "btn", href: "#ranking", "data-rank": "view" }, "🏅 View ranking")
        : h("a", { class: "btn", href: `#ranking/place/${r.id}`, "data-rank": "rank",
          title: "Put it in your shared ranking of Rumbles" }, "🏅 Rank this Rumble"),
      h("a", { class: "btn primary big", href: "#rumble" }, "New Rumble"),
      h("a", { class: "btn", href: "#history" }, "All Rumbles")));
}

/** A short burst of confetti in the theme's colours (skipped when the
 *  system asks for reduced motion). */
function confetti() {
  if (reducedMotion()) return;
  const layer = h("div", { class: "confetti", "aria-hidden": "true" });
  const colours = ["--p0", "--p1", "--gold", "--good", "--bad"];
  for (let i = 0; i < 90; i++) {
    const piece = h("i");
    piece.style.left = `${Math.random() * 100}%`;
    piece.style.background = `var(${colours[i % colours.length]})`;
    piece.style.animationDelay = `${Math.random() * 0.6}s`;
    piece.style.animationDuration = `${2.2 + Math.random() * 1.6}s`;
    piece.style.setProperty("--drift", `${(Math.random() - 0.5) * 240}px`);
    piece.style.setProperty("--spin", `${(Math.random() - 0.5) * 1440}deg`);
    layer.append(piece);
  }
  document.body.append(layer);
  setTimeout(() => layer.remove(), 4500);
}

function stat(label, value, title) {
  return h("div", { class: "stat", title },
    h("div", { class: "stat-value" }, String(value)),
    h("div", { class: "stat-label" }, label));
}

function renderHistoryDetail() {
  const r = ui.detail;
  const back = h("a", { class: "btn small ghost", href: "#history" }, "← All Rumbles");
  if (!r) return h("section", { class: "card" }, back, h("p", {}, "Loading…"));
  if (r.error) return h("section", { class: "card" }, back, h("p", { class: "detail" }, r.error));
  const busyElsewhere = S.current && S.current.id !== r.id;
  const reopen = async () => {
    const out = await act("POST", `${rumbleUrl(r)}/reopen`, undefined, "Reopened. It is live again.");
    if (out) { ui.confirm = null; go("#rumble"); }
  };
  let reopenUi;
  if (r.status !== "finished") reopenUi = h("a", { class: "btn", href: "#rumble" }, "Go to this Rumble");
  else if (busyElsewhere) reopenUi = h("small", { class: "muted" }, "Finish or discard the current Rumble to reopen this one.");
  else if (ui.confirm === "reopen") {
    reopenUi = h("div", { class: "confirm-inline" },
      h("span", { class: "confirm-text" }, "Reopen to fix it? It leaves History until finished again."),
      h("button", { class: "btn primary", type: "button", onclick: reopen }, "Reopen"),
      h("button", { class: "btn", type: "button", onclick: () => { ui.confirm = null; render(); } }, "Cancel"));
  } else reopenUi = h("button", { class: "btn", type: "button", onclick: () => { ui.confirm = "reopen"; render(); } }, "Reopen…");
  return [
    ui.celebrate === r.id && r.status === "finished" ? resultCard(r) : null,
    h("section", { class: "card rumble-head" },
      h("div", { class: "head-main" },
        h("div", {},
          back,
          rumbleTitle(r),
          h("div", { class: "muted small-text" }, `${fmtDate(r.created)} · ${rumbleSize(r)} · ${r.status}`)),
        scoreboard(r),
        h("div", { class: "head-actions" },
          r.status === "finished" ? metaEditor(r, "event") : null,
          r.status === "finished" ? metaEditor(r, "label") : null,
          reopenUi))),
    playerPanels(r, true),
  ];
}

// ------------------------------------------------------------------ ranking

const entryName = (e) => (e.label ? `${e.event} · ${e.label}` : e.event);

/** A ranking change; the reply carries the new list, and the pool, which a
 *  ranked Rumble leaves. */
function rankingAct(method, url, json, okText) {
  return act(method, url, json, okText).then((out) => {
    if (out && out.ranking) { ui.ranking = out.ranking; ui.rankingStale = false; setPool(out.pool); render(); }
    return out;
  });
}

function positionProblem(text, last) {
  const n = Number(text);
  return Number.isInteger(n) && n >= 1 && n <= last ? null : `The position must be a whole number from 1 to ${last}.`;
}

/** The Rumble from "Rank this Rumble", waiting for its position. */
function renderPlacing(list) {
  const r = ui.placeRumble;
  const cancel = h("a", { class: "btn", href: "#ranking" }, "Cancel");
  if (!r) return h("section", { class: "card place-card" }, "Loading…");
  if (r.error) return h("section", { class: "card place-card" }, h("p", { class: "detail" }, r.error), cancel);
  const ranked = list.find((e) => e.rumble_id === r.id);
  if (ranked) {
    return h("section", { class: "card place-card" },
      h("p", {}, h("strong", {}, entryName(r)), ` is ranked #${ranked.position}.`),
      h("a", { class: "btn", href: "#ranking" }, "OK"));
  }
  if (r.status !== "finished") {
    return h("section", { class: "card place-card" },
      h("p", {}, "Only a finished Rumble can be ranked. Finish it first."), cancel);
  }
  const last = list.length + 1;
  const pos = ui.placePos ?? String(last);
  const place = async () => {
    const problem = positionProblem(pos, last);
    if (problem) { flash(problem, "error"); return; }
    const out = await rankingAct("POST", "/api/ranking", { rumble_id: r.id, position: Number(pos) }, `Ranked #${pos}.`);
    if (out) {
      const e = out.ranking.find((x) => x.rumble_id === r.id);
      ui.rankMoved = e ? e.id : null;
      go("#ranking");
    }
  };
  return h("section", { class: "card place-card" },
    h("div", { class: "place-text" },
      h("div", { class: "result-event" }, "Rank this Rumble"),
      h("h2", { class: "place-title" }, entryName(r)),
      h("p", { class: "muted" }, list.length
        ? "Pick its place: 1 is the best of all time. The ones from there down move down one."
        : "It is the first one in your ranking.")),
    h("div", { class: "place-actions" },
      h("label", { class: "inline-field" }, h("span", { class: "muted" }, "Position"),
        h("input", { type: "number", class: "entrants", min: 1, max: last, step: 1, value: pos,
          "data-key": "place-position", "aria-label": "Position in the ranking",
          oninput: (e) => { ui.placePos = e.target.value; render(); },
          onkeydown: (e) => { if (e.key === "Enter") { e.preventDefault(); place(); } } })),
      list.length ? h("button", { type: "button", class: `chip${pos === "1" ? " on" : ""}`,
        onclick: () => { ui.placePos = "1"; render(); } }, "Top") : null,
      list.length ? h("button", { type: "button", class: `chip${pos === String(last) ? " on" : ""}`,
        onclick: () => { ui.placePos = String(last); render(); } }, "Bottom") : null,
      h("button", { class: "btn primary big", type: "button", "data-place": "", onclick: place }, `Place at #${positionProblem(pos, last) ? "?" : Number(pos)}`),
      cancel));
}

// ------------------------------------------------------- ranking drag and drop

/** Where a drop lands: the gap before (or after) the row under the mouse,
 *  as the position the dragged entry gets (1 is the top). */
function dropTarget(ev, row) {
  const rect = row.getBoundingClientRect();
  const over = Number(row.dataset.position);
  const after = ev.clientY > rect.top + rect.height / 2;
  const gap = after ? over : over - 1;            // entries above the gap
  // The placeholder of a Rumble being placed is not in the list yet.
  if (ui.drag.place) return { after, position: gap + 1 };
  const from = ui.drag.from;
  return { after, position: gap >= from ? gap : gap + 1 };
}

function clearDropMarks() {
  for (const el of document.querySelectorAll(".rank-row.drop-before, .rank-row.drop-after")) {
    el.classList.remove("drop-before", "drop-after");
  }
}

/** Native drag and drop for one ranking row. The DOM is only marked while
 *  dragging (rendering waits, see render()); the drop sends one move. */
function dragHandlers(e) {
  return {
    draggable: "true",
    ondragstart: (ev) => {
      if (ev.target.closest && ev.target.closest("button, a, input")) { ev.preventDefault(); return; }
      ui.drag = { id: e.id, from: e.position };
      ev.dataTransfer.effectAllowed = "move";
      ev.dataTransfer.setData("text/plain", String(e.id));
      ev.currentTarget.classList.add("dragging");
    },
    ondragover: (ev) => {
      if (!ui.drag) return;
      ev.preventDefault();
      ev.dataTransfer.dropEffect = "move";
      const row = ev.currentTarget;
      const { after, position } = dropTarget(ev, row);
      clearDropMarks();
      if (position !== ui.drag.from) row.classList.add(after ? "drop-after" : "drop-before");
    },
    ondragleave: (ev) => {
      if (!ev.currentTarget.contains(ev.relatedTarget)) ev.currentTarget.classList.remove("drop-before", "drop-after");
    },
    ondrop: (ev) => {
      if (!ui.drag) return;
      ev.preventDefault();
      const { position } = dropTarget(ev, ev.currentTarget);
      const { id, from } = ui.drag;
      endDrag();
      if (position === from) return;              // dropped where it was: nothing to do
      ui.rankMoved = id;
      rankingAct("POST", `/api/ranking/${id}/move`, { position }, `Moved to #${position}.`);
    },
    ondragend: () => endDrag(),
  };
}

/** The placing screen's placeholder row ("... goes here") can be dragged
 *  among the ranked rows. While dragging, the Position box and the Place
 *  button follow along (in the DOM only); the drop sets the position.
 *  Nothing is saved until Place is pressed. */
function placeDragHandlers(previewAt) {
  return {
    draggable: "true",
    title: "Drag to pick its place",
    ondragstart: (ev) => {
      ui.drag = { place: true, from: previewAt };
      ev.dataTransfer.effectAllowed = "move";
      ev.dataTransfer.setData("text/plain", "placeholder");
      ev.currentTarget.classList.add("dragging");
    },
    // Back over itself: it stays where it was.
    ondragover: (ev) => {
      if (!ui.drag || !ui.drag.place) return;
      ev.preventDefault();
      clearDropMarks();
      showPlacePosition(ui.drag.from);
    },
    ondrop: (ev) => { ev.preventDefault(); endDrag(); },
    ondragend: () => endDrag(),
  };
}

function showPlacePosition(position) {
  const input = document.querySelector('[data-key="place-position"]');
  if (input) input.value = String(position);
  const button = document.querySelector("[data-place]");
  if (button) button.textContent = `Place at #${position}`;
}

/** Drop targets for the placeholder: the ranked rows. */
function placeDropHandlers() {
  return {
    ondragover: (ev) => {
      if (!ui.drag || !ui.drag.place) return;
      ev.preventDefault();
      ev.dataTransfer.dropEffect = "move";
      const row = ev.currentTarget;
      const { after, position } = dropTarget(ev, row);
      clearDropMarks();
      if (position !== ui.drag.from) row.classList.add(after ? "drop-after" : "drop-before");
      showPlacePosition(position);
    },
    ondragleave: (ev) => {
      if (!ev.currentTarget.contains(ev.relatedTarget)) ev.currentTarget.classList.remove("drop-before", "drop-after");
    },
    ondrop: (ev) => {
      if (!ui.drag || !ui.drag.place) return;
      ev.preventDefault();
      const { position } = dropTarget(ev, ev.currentTarget);
      ui.placePos = String(position);           // saved only by "Place at #N"
      endDrag();
      render();
    },
  };
}

function endDrag() {
  if (!ui.drag) return;
  const place = ui.drag.place;
  ui.drag = null;
  // A placeholder drag dropped outside the rows: put the box and button back.
  if (place) { renderDeferred = false; setTimeout(render, 0); }
  clearDropMarks();
  for (const el of document.querySelectorAll(".rank-row.dragging")) el.classList.remove("dragging");
  if (renderDeferred) { renderDeferred = false; setTimeout(render, 0); }
}

function renderRanking() {
  if (ui.rankingStale || !ui.ranking) {
    if (ui.rankingStale) loadRanking();
    if (!ui.ranking) return h("section", { class: "card" }, "Loading…");
  }
  const list = ui.ranking;
  const players = S.players;
  const placingOk = ui.placing != null && ui.placeRumble && !ui.placeRumble.error
    && ui.placeRumble.status === "finished" && !list.some((e) => e.rumble_id === ui.placing);
  const previewAt = placingOk && !positionProblem(ui.placePos ?? String(list.length + 1), list.length + 1)
    ? Number(ui.placePos ?? list.length + 1) : null;
  const previewRow = () => h("tr", { class: "rank-preview", "aria-hidden": "true", ...placeDragHandlers(previewAt) },
    h("td", { class: "drag-handle" }, "⠿"),
    h("td", { class: "rank-pos" }, `#${previewAt}`),
    h("td", { colspan: 6 }, `${entryName(ui.placeRumble)} goes here`));

  const row = (e) => {
    const r = e.rumble;
    const open = r ? () => go(`#history/${e.rumble_id}`) : null;
    const stop = (fn) => (ev) => { ev.stopPropagation(); fn(); };
    const confirming = ui.confirm === `remove:${e.id}`;
    let result;
    if (!r) result = [h("td", { colspan: 3, class: "muted" }, "not played in app")];
    else if (r.status !== "finished") result = [h("td", { colspan: 3, class: "muted" }, "reopened, not finished yet")];
    else {
      const win = r.winner ? `#${r.winner.number}${r.winner_name ? ` ${r.winner_name}` : ""} (${players[r.winner.player]})` : h("span", { class: "muted" }, "neither player's wrestler");
      result = [
        h("td", {}, win),
        h("td", { class: `num${r.leader === 0 ? " win" : ""}` }, String(r.scores[0])),
        h("td", { class: `num${r.leader === 1 ? " win" : ""}` }, String(r.scores[1])),
      ];
    }
    return h("tr", {
      class: `rank-row${open ? " row-link" : ""}${ui.rankMoved === e.id ? " just-moved" : ""}${e.position <= 3 ? ` podium podium-${e.position}` : ""}`,
      "data-entry": e.id, "data-position": e.position, tabindex: open ? 0 : null, title: open ? "Open its final card" : null,
      onclick: open, onkeydown: open ? (ev) => { if (ev.key === "Enter" && ev.target === ev.currentTarget) open(); } : null,
      ...(canDrag ? dragHandlers(e) : previewAt != null ? placeDropHandlers() : {}) },
      h("td", { class: "drag-handle", title: canDrag ? "Drag to move" : null, "aria-hidden": "true" }, canDrag ? "⠿" : ""),
      // While placing, the rows below the new one show where they will be.
      h("td", { class: "rank-pos" }, `#${previewAt != null && e.position >= previewAt ? e.position + 1 : e.position}`),
      h("td", { class: "rank-event" }, h("span", { class: "event-name" }, e.event)),
      h("td", {}, e.label ? h("span", { class: "label-tag" }, e.label) : null),
      result,
      h("td", { class: "rank-actions" }, confirming
        ? h("div", { class: "confirm-inline" },
          h("span", { class: "confirm-text" }, "Remove?"),
          h("button", { class: "btn small danger", type: "button",
            onclick: stop(() => rankingAct("DELETE", `/api/ranking/${e.id}`, undefined, `Removed ${entryName(e)}.`)
              .then(() => { ui.confirm = null; render(); })) }, "Remove"),
          h("button", { class: "btn small", type: "button", onclick: stop(() => { ui.confirm = null; render(); }) }, "Keep"))
        : [
          h("button", { class: "icon-btn", type: "button", disabled: e.position === 1, title: "Move up",
            "aria-label": `Move ${entryName(e)} up`,
            onclick: stop(() => { ui.rankMoved = e.id; rankingAct("POST", `/api/ranking/${e.id}/move`, { direction: "up" }); }) }, "▲"),
          h("button", { class: "icon-btn", type: "button", disabled: e.position === list.length, title: "Move down",
            "aria-label": `Move ${entryName(e)} down`,
            onclick: stop(() => { ui.rankMoved = e.id; rankingAct("POST", `/api/ranking/${e.id}/move`, { direction: "down" }); }) }, "▼"),
          h("button", { class: "icon-btn", type: "button", title: "Remove from the ranking",
            "aria-label": `Remove ${entryName(e)} from the ranking`,
            onclick: stop(() => { ui.confirm = `remove:${e.id}`; render(); }) }, "✕"),
        ]));
  };
  const rows = [];
  // Rows can be dragged to a new place, except while a Rumble is being
  // placed (the preview row shifts the numbers) or a removal is asked.
  const canDrag = list.length > 1 && previewAt == null && !(ui.confirm || "").startsWith("remove:");
  for (const e of list) {
    if (previewAt === e.position) rows.push(previewRow());
    rows.push(row(e));
  }
  if (previewAt === list.length + 1) rows.push(previewRow());

  const table = h("section", { class: "card" },
    h("div", { class: "card-head" }, h("h2", {}, "Best Rumbles of all time"),
      h("span", { class: "count" }, plural(list.length, "Rumble")),
      list.length ? h("a", { class: "btn small", href: "/api/ranking.csv", download: "royal-rumble-ranking.csv",
        title: "The ranking, best first, for spreadsheets" }, "⬇ Ranking CSV") : null),
    rows.length ? h("table", { class: "history-table ranking-table" },
      h("thead", {}, h("tr", {},
        h("th", { class: "drag-handle" }), h("th", { class: "rank-pos" }, "#"), h("th", {}, "Event"), h("th", {}, "Label"),
        h("th", {}, "Rumble winner"), h("th", { class: "num" }, players[0]), h("th", { class: "num" }, players[1]),
        h("th", { class: "rank-actions" }, h("span", { class: "sr-only" }, "Actions")))),
      h("tbody", {}, rows))
      : h("p", { class: "muted" }, "The ranking is empty. Rank a Rumble from its result card when you finish it, or add one below."));

  const a = ui.rankAdd;
  const add = async (ev) => {
    ev.preventDefault();
    if (!a.event.trim()) { flash("Please enter the event name, e.g. Royal Rumble 1997.", "error"); return; }
    const body = { event: a.event.trim(), label: a.label.trim() };
    if (a.position.trim()) {
      const problem = positionProblem(a.position.trim(), list.length + 1);
      if (problem) { flash(problem, "error"); return; }
      body.position = Number(a.position);
    }
    // The reply names the new entry, so no name matching (case rules) here.
    const added = (o) => o.entry && o.ranking.find((x) => x.id === o.entry.id);
    const out = await rankingAct("POST", "/api/ranking", body, (o) => {
      const e = added(o);
      return e ? `Added at #${e.position}.` : "Added.";
    });
    if (out) {
      const e = added(out);
      ui.rankMoved = e ? e.id : null;
      ui.rankAdd = { event: "", label: "", position: "" };
      render();
    }
  };
  const lim = S.limits;
  const addForm = h("section", { class: "card" },
    h("div", { class: "card-head" }, h("h2", {}, "Add a Rumble")),
    h("form", { class: "rank-add", onsubmit: add },
      h("input", { type: "text", class: "event-input", value: a.event, maxlength: lim.max_event, required: true,
        "data-key": "rank-event", placeholder: "Event, e.g. Royal Rumble 1992", autocomplete: "off",
        "aria-label": "Event name", oninput: (e) => { a.event = e.target.value; } }),
      h("input", { type: "text", class: "label-input", value: a.label, maxlength: lim.max_label, "data-key": "rank-label",
        placeholder: "Label (optional)", autocomplete: "off", "aria-label": "Label",
        oninput: (e) => { a.label = e.target.value; } }),
      LABEL_IDEAS.map((l) => h("button", {
        type: "button", class: `chip${a.label === l ? " on" : ""}`,
        onclick: () => { a.label = a.label === l ? "" : l; render(); } }, l)),
      h("input", { type: "number", class: "entrants", min: 1, max: list.length + 1, step: 1, value: a.position,
        "data-key": "rank-position", placeholder: "last", "aria-label": "Position (optional, default last)",
        title: "Position (optional; empty puts it last)", oninput: (e) => { a.position = e.target.value; } }),
      h("button", { class: "btn primary", type: "submit" }, "Add")),
    h("p", { class: "muted hint" }, "For Rumbles you watched outside the app. One you finish in the app with the same event and label is linked to it."));

  return [ui.placing != null ? renderPlacing(list) : null, table, addForm];
}

// ----------------------------------------------------------------- presence

// While this page is open it holds one connection to the server, which
// stops by itself a minute after the last page closes. A page left in a
// background tab keeps its connection, and the browser reconnects after a
// reload or a short network hiccup well within that minute.
let presence = null;
function startPresence() {
  if (typeof EventSource === "undefined") return;
  presence = new EventSource("/api/presence");
}

// --------------------------------------------------------------------- quit

async function quit() {
  // Names still waiting for their save delay go out now, and the quit
  // waits in the same queue behind every change, so nothing sent after
  // the server stops and "Everything is saved" is true.
  const r = S && S.current;
  if (r) {
    for (const key of Object.keys(ui.nameTimers)) {
      const w = r.wrestlers.find((x) => wkey(x) === key);
      if (w) saveName(r, w);
    }
  }
  const p = queue.then(() => {
    if (S && S.status.last_save_error) {
      throw new Error("The last change could not be saved, so the app was not stopped. Fix the problem shown above first.");
    }
    return api("POST", "/api/quit");
  });
  queue = p.catch(() => null);
  try {
    await p;
  } catch (e) {
    flash(e.message, "error");
    return;
  }
  ui.stopped = true;
  stopSpinSound();
  if (presence) presence.close();
  document.getElementById("banners").replaceChildren();
  document.getElementById("tabs").hidden = true;
  document.getElementById("quit").hidden = true;
  document.getElementById("save-pill").hidden = true;
  document.getElementById("app").replaceChildren(h("section", { class: "card blocked" },
    h("div", { class: "blocked-icon", "aria-hidden": "true" }, "👋"),
    h("h2", {}, "Royal Rumble Game has stopped"),
    h("p", {}, "Everything is saved. You can close this tab.")));
}

// --------------------------------------------------------------------- boot

async function boot() {
  setupThemes();
  try { if (localStorage.getItem(PICKER_KEY) === "slot") ui.picker = "slot"; } catch { /* storage blocked */ }
  try { ui.muted = localStorage.getItem(MUTED_KEY) === "1"; } catch { /* storage blocked */ }
  holdRendering();
  readHash();
  window.addEventListener("hashchange", () => {
    ui.confirm = null;
    readHash();
    if (ui.historyOpen !== ui.celebrate) ui.celebrate = null;
    render();
  });
  document.getElementById("quit").addEventListener("click", () => { ui.confirm = "quit"; renderBanners(); });
  // Unsaved typed names go out before the page closes.
  window.addEventListener("beforeunload", () => {
    const r = S && S.current;
    if (!r) return;
    for (const w of r.wrestlers) {
      const key = wkey(w);
      if (key in ui.names && ui.names[key].trim() !== w.name) {
        fetch(wrestlerUrl(r, w), { method: "PATCH", keepalive: true, headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name: ui.names[key].trim() }) });
      }
    }
  });
  // Leaving the page (another browser tab, a reload) ends the spin sound.
  document.addEventListener("visibilitychange", () => { if (document.hidden) stopSpinSound(); });
  window.addEventListener("pagehide", stopSpinSound);
  startPresence();
  try {
    setState(await api("GET", "/api/state"));
    if (S.spin_sound) loadSpinSound();
  } catch (e) {
    document.getElementById("app").replaceChildren(h("section", { class: "card blocked" },
      h("h2", {}, "Can't load the game"), h("p", { class: "detail" }, e.message)));
  }
}

boot();
