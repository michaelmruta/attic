"use strict";
/* Labels on keys: point at pictures, press a key, and they move to that label's folder. */
const fsel = new Set();  // single pictures picked in an open collection
let openId = null, sending = 0, sendCount = 0, sendLine = Promise.resolve(), mouse = [-1, -1], picAnchor = null;
document.addEventListener("mousemove", e => { mouse = [e.clientX, e.clientY]; }, true);
document.addEventListener("mouseleave", () => { mouse = [-1, -1]; });
const typingText = () => document.activeElement?.matches("input:not([type=checkbox]):not([type=radio]), textarea, select");

const many = what => what.items || what.files || what.sets;
/** What a key press is about: what is picked, else what is under the mouse. Nothing unless the mouse is over the pictures. */
function underMouse() {
  if ($("look").open) return {items: [fv.look]};  // the picture on screen is what you mean
  const at = mouse[0] < 0 ? null : document.elementFromPoint(...mouse), box = at?.closest("#ph-grid, #big .shots");
  if (!box || view !== "photos" || filter.dupes) return null;
  if (box.id !== "ph-grid") { const f = at.closest("[data-file]"); return {files: fsel.size ? [...fsel] : f ? [+f.dataset.file] : []}; }
  if (finder()) return {items: itemsFor(at.closest("[data-item]")?.dataset.item)};
  const c = at.closest(".card");
  return {sets: psel.size ? [...psel] : c ? [c.dataset.set] : []};
}

/* Pointing at a label, or at a name in the sidebar, and pressing a key gives it that key. */
const asLabel = v => String(v).replace(/\//g, "-").trim();
const labelKey = v => Object.entries(ph?.keys || {}).find(([, l]) => l.toLowerCase() === asLabel(v).toLowerCase())?.[0];
function labelUnderMouse() {
  const at = mouse[0] < 0 ? null : document.elementFromPoint(...mouse)?.closest("#ph-side [data-label]");
  return at ? ph.keys[labelKey(at.dataset.label)] || asLabel(at.dataset.label) : null;
}
async function bindKey(label, k) {
  const keys = {...ph.keys}, old = labelKey(label), other = keys[k];
  if (k && k === old) return toast(`${label} already has ${k.toUpperCase()}.`, true);
  if (old) delete keys[old];
  if (k) keys[k] = old ? ph.keys[old] : label;
  try {
    ph.keys = (await api("/api/photos/keys", {keys})).keys; drawKeys(); drawSide(); drawPhFoot();
    toast(!k ? `${label} no longer has a key. Its folder stays.` : other ? `${label} is now ${k.toUpperCase()}. ${other} no longer has a key.` : `${label} is now ${k.toUpperCase()}.`, true);
  } catch (e) { toast(e.message); }
}

/* One click: every free letter and digit goes to a name Attic already knows. People first, then what there is most of. Keys you chose stay. */
const KEYS = "abcdefghijklmnopqrstuvwxyz1234567890";
function autoKeys() {
  const keys = {...ph.keys}, used = new Set(Object.values(keys).map(v => v.toLowerCase())), names = [];
  for (const kind of ["person", "category", "event", "source"]) {
    const n = new Map();
    for (const s of sets) if (s[kind]) n.set(asLabel(s[kind]), (n.get(asLabel(s[kind])) || 0) + s.count);
    for (const [v] of [...n].sort((a, b) => b[1] - a[1])) if (v && !/^\.|^(attic|library|applications)$/i.test(v) && !used.has(v.toLowerCase())) { used.add(v.toLowerCase()); names.push(v); }
  }
  const chosen = names.slice(0, KEYS.length - Object.keys(keys).length), left = [];
  const give = (v, from) => { const k = [...from].find(c => KEYS.includes(c) && !keys[c]); if (k) keys[k] = v; return !!k; };
  for (const v of chosen) if (!give(v, v.toLowerCase().slice(0, 1))) left.push(v);  // first letters first, so most keys are easy to guess
  for (const v of left) give(v, v.toLowerCase()) || give(v, "1234567890") || give(v, KEYS);
  return {keys, added: chosen.length, over: names.length - chosen.length};
}
async function autoBind() {
  const before = ph.keys, r = autoKeys();
  if (!r.added) return toast(Object.keys(before).length >= KEYS.length ? "Every letter and digit is in use." : "Every name Attic knows already has a key. Name people or edit details to get more.", true);
  try {
    ph.keys = (await api("/api/photos/keys", {keys: r.keys})).keys; drawKeys(); drawSide(); drawPhFoot();
    toast(`${count(r.added, "label")} got a key.${r.over ? ` ${r.over} more did not fit.` : ""} Point at one and press another key to change it.`, true);
  } catch (e) { toast(e.message); }
}

/* The keys live in the sidebar, in front of the names. Labels without a name there get their own lines. */
function keySection(listed) {
  if (state?.device?.look) return null;
  const extra = Object.entries(ph?.keys || {}).filter(([, v]) => !listed.has(v.toLowerCase()));
  return [el("h2", {}, "Labels"), extra.map(([k, v]) => el("button", {"data-label": v, title: `Point at pictures and press ${k.toUpperCase()}`, onclick: () => many(pickedNow()).length ? sendTo(k, pickedNow()) : toast(`Point at pictures and press ${k.toUpperCase()} to move them to ${v}.`, true)}, el("kbd", {}, k.toUpperCase()), el("span", {}, v))),
    el("div", {class: "keytools"}, el("button", {title: "Point at any name below and press a letter or digit to give it that key", onclick: () => editKeys()}, "Edit"), el("button", {title: "Give every free letter and digit to a person, category, event or app found in your photos", onclick: autoBind}, "Autobind"))];
}
/** The same move without a keyboard, for what is picked. */
function moveTo(what) {
  const keys = Object.entries(ph?.keys || {});
  if (!keys.length || state?.device?.look) return null;
  return el("select", {"aria-label": "Move what is picked to a label", disabled: !!ph.busy || !ph.connected, onchange: e => { const k = e.target.value, t = what(); e.target.value = ""; e.target.blur(); many(t).length ? sendTo(k, t) : toast("Pick some pictures first.", true); }},
    el("option", {value: ""}, "Move to"), keys.map(([k, v]) => el("option", {value: k}, `${k.toUpperCase()}  ${v}`)));
}
function drawKeys() {
  const now = JSON.stringify([ph?.keys, ph?.busy, ph?.connected]), at = $("big-move");
  if (at && at.dataset.now !== now) { at.dataset.now = now; at.replaceChildren(...[moveTo(() => ({files: [...fsel]}))].filter(Boolean)); }
}

function sendTo(key, what, label = ph.keys[key], into) {
  const ids = many(what);
  if (!ids.length) return;
  if (ph.busy) return toast("Attic is still working on these photos. Pause it first.");
  const lit = [...document.querySelectorAll("#ph-side [data-label]")].find(x => asLabel(x.dataset.label).toLowerCase() === label?.toLowerCase())?.querySelector("kbd");
  if (lit) { lit.classList.remove("hit-now"); void lit.offsetWidth; lit.classList.add("hit-now"); }
  const inBig = !!what.files, set = inBig && sets.find(s => s.id === openId);
  // They leave the screen at once, so the next ones slide under the mouse. The engine catches up in order.
  const take = el => el?.remove();
  if (what.items) takeItems(ids);
  else if (inBig) { ids.forEach(f => take(document.querySelector(`[data-file="${f}"]`))); ids.forEach(f => fsel.delete(f)); if (set) set.count = Math.max(0, set.count - ids.length); }
  else { ids.forEach(s => take(document.querySelector(`.card[data-set="${CSS.escape(s)}"]`))); sets = sets.filter(s => !ids.includes(s.id)); ids.forEach(s => psel.delete(s)); drawPhFoot(); if (document.querySelectorAll("#ph-grid .card").length < Math.min(24, current().length)) drawGrid(); }
  sending++; sendCount++;
  sendLine = sendLine.then(async () => {
    try {
      const r = await api("/api/photos/send", {...(into === undefined ? {label} : {into}), ...(what.items ? itemParts(ids) : what)});
      r.files.forEach(f => take(document.querySelector(`[data-file="${f}"]`)));  // the other half of a Live Photo
      toast(`${count(r.count, "file")} to ${r.to}.${r.renamed ? ` ${r.renamed === 1 ? "One name was" : r.renamed + " names were"} taken there, so it got a number.` : ""}${r.failed ? ` ${r.failed} could not be moved.` : ""} Command-Z to undo.`, !r.failed);
      if (inBig && !document.querySelector("#big .shots figure") && (!set || set.count <= 0)) $("big").close();
    } catch (e) { toast(e.message); phVersion = -1; if (inBig) $("big").close(); }
    sending--; sendCount++;
    if (!sending && finder()) drawFinder(true);
    if (!sending) { clearTimeout(phTimer); phTimer = setTimeout(pollPhotos, 400); }
  });
}
const stepBack = (path, text) => async () => {
  try { const r = await api(path, {}); toast(`${text} ${count(r.count, "file")}, ${r.label}.${!r.redo ? "" : text === "Put back:" ? " Shift-Command-Z to redo." : ` ${r.redo} more to redo.`}`, true); if ($("big").open) $("big").close(); } catch (e) { return toast(e.message); }
  phVersion = -1; pollPhotos();
};
const undoSend = () => sendLine = sendLine.then(stepBack("/api/photos/unsend", "Put back:")), redoSend = () => sendLine = sendLine.then(stepBack("/api/photos/resend", "Moved again:"));

document.addEventListener("keydown", e => {
  if (view !== "photos" || typingText() || $("find").open || $("dlg").open || $("prefs").open || drag?.on) return;
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "z") { e.preventDefault(); if (!e.repeat) e.shiftKey ? redoSend() : undoSend(); return; }
  if (e.metaKey || e.ctrlKey || e.altKey || e.repeat) return;
  const t = underMouse(), m = /^(?:Key([A-Z])|Digit(\d)|Numpad(\d))$/.exec(e.code || ""), k = /^[0-9a-z]$/i.test(e.key) ? e.key.toLowerCase() : m ? (m[1] || m[2] || m[3]).toLowerCase() : "";
  if (e.key === "Escape" && (psel.size || fsel.size)) { e.preventDefault(); fsel.clear(); psel.clear(); document.querySelectorAll("figure.on").forEach(f => f.classList.remove("on")); if (!$("big").open) { drawGrid(); drawPhFoot(); } return; }
  const label = state.device?.look ? null : labelUnderMouse();
  if (label && (k || (e.key === "Backspace" || e.key === "Delete") && labelKey(label))) { e.preventDefault(); return void bindKey(label, k); }
  if (!t || !k || state.device?.look) return;
  e.preventDefault();
  if (!ph.keys[k]) return toast(`${k.toUpperCase()} has no label yet. Add one with Edit labels.`);
  if (!many(t).length) return toast("Point at a picture, or pick some first.", true);
  sendTo(k, t);
});

/* Dragging: pull a card or a picture onto a name in the sidebar. Names without a key work too.
   Done with the pointer, because web views do not start a native drag from a button. */
let drag = null;
const dropNames = () => [...document.querySelectorAll("#ph-side [data-label]")];
function startDrag() {
  const d = drag, inBig = !!d.what.files, n = many(d.what).length;
  d.on = true; document.body.classList.add("dragging");
  const from = d.el.querySelector("img"), ghost = el("div", {class: "ghost"}, from ? el("img", {src: from.src, alt: ""}) : null, n > 1 ? el("b", {}, String(n)) : null);
  const home = inBig ? $("big") : document.body;
  d.ghost = home.appendChild(ghost);
  if (inBig || ui.picSide === false) {  // the sidebar is covered or hidden, so bring the names here
    const seen = new Set(), rows = dropNames().filter(x => { const l = asLabel(x.dataset.label).toLowerCase(); return !seen.has(l) && seen.add(l); });
    d.names = home.appendChild(el("div", {class: "drops"}, el("h2", {}, "Move to"), rows.map(x => { const k = labelKey(x.dataset.label); return el("div", {"data-label": x.dataset.label}, el("kbd", {class: k ? "" : "none"}, k ? k.toUpperCase() : ""), el("span", {}, x.dataset.label)); })));
  }
  (d.what.items ? d.what.items.map(itemNode) : d.what.files ? d.what.files.map(f => document.querySelector(`#big [data-file="${f}"]`)) : d.what.sets.map(s => document.querySelector(`.card[data-set="${CSS.escape(s)}"]`))).forEach(x => x?.classList.add("lifted"));
  const scroll = () => {
    if (drag !== d) return;
    const box = d.names || $("ph-side"), r = box.getBoundingClientRect(), [x, y] = mouse;
    if (x >= r.left && x <= r.right) box.scrollTop += y < r.top + 40 ? -9 : y > r.bottom - 40 ? 9 : 0;
    requestAnimationFrame(scroll);
  };
  scroll();
}
function moveDrag(x, y) {
  drag.ghost.style.transform = `translate(${x + 12}px, ${y + 12}px)`;
  const over = document.elementFromPoint(x, y)?.closest("#ph-side [data-label], .drops [data-label]") || folderUnder(x, y);
  document.querySelectorAll(".drop-on").forEach(e => e !== over && e.classList.remove("drop-on"));
  over?.classList.add("drop-on");
  drag.into = over && !over.dataset.label ? over.dataset.dir : undefined;
  drag.label = over?.dataset.label ? ph.keys[labelKey(over.dataset.label)] || asLabel(over.dataset.label) : null;
}
function endDrag(drop) {
  const d = drag; drag = null;
  if (!d?.on) return;
  d.ghost.remove(); d.names?.remove(); document.body.classList.remove("dragging");
  document.querySelectorAll(".drop-on, .lifted").forEach(e => e.classList.remove("drop-on", "lifted"));
  // The click that follows letting go must not open or pick anything.
  const eat = e => { e.preventDefault(); e.stopImmediatePropagation(); };
  window.addEventListener("click", eat, {capture: true, once: true}); setTimeout(() => window.removeEventListener("click", eat, true), 50);
  if (drop && (d.label || d.into !== undefined)) sendTo(null, d.what, d.label, d.into);
}
document.addEventListener("pointerdown", e => {
  if (e.button || e.pointerType === "touch" || e.shiftKey || e.metaKey || view !== "photos" || state.device?.look || !ph?.connected || ph.busy || e.target.matches("input")) return;
  const f = e.target.closest("#big [data-file]"), c = e.target.closest("#ph-grid .card"), i = finder() && e.target.closest("#ph-grid [data-item]"), x = f || c || i;
  if (!x) return;
  if (i) { const items = fv.sel.has(i.dataset.item) ? itemsFor(i.dataset.item) : movable([i.dataset.item]); if (items.length) drag = {el: i, at: [e.clientX, e.clientY], what: {items}}; return; }
  const id = f ? +f.dataset.file : c.dataset.set, picked = f ? fsel : psel, ids = picked.has(id) ? [...picked] : [id];
  drag = {el: x, at: [e.clientX, e.clientY], what: f ? {files: ids} : {sets: ids}};
});
document.addEventListener("pointermove", e => {
  if (!drag) return;
  if (!(e.buttons & 1)) return endDrag(false);
  if (!drag.on && Math.hypot(e.clientX - drag.at[0], e.clientY - drag.at[1]) < 7) return;
  if (!drag.on) startDrag();
  mouse = [e.clientX, e.clientY]; moveDrag(...mouse);
});
document.addEventListener("pointerup", e => { if (drag?.on) moveDrag(e.clientX, e.clientY); endDrag(true); });
document.addEventListener("pointercancel", () => endDrag(false));
window.addEventListener("blur", () => endDrag(false));
document.addEventListener("dragstart", e => { if (e.target.closest?.("#ph-grid, #big")) e.preventDefault(); });
document.addEventListener("keydown", e => { if (drag?.on) { e.preventDefault(); e.stopImmediatePropagation(); if (e.key === "Escape") endDrag(false); } }, true);

/* Picking: click a picture in an open collection, Shift-click for a range. Cards use their tick box. */
document.addEventListener("click", e => {
  const f = e.target.closest?.("#big [data-file]"), c = e.target.closest?.("#ph-grid .card");
  if (f) {
    const all = [...document.querySelectorAll("#big [data-file]")], at = all.indexOf(f), from = all.findIndex(x => x.dataset.file === picAnchor);
    const range = e.shiftKey && from >= 0 ? all.slice(Math.min(at, from), Math.max(at, from) + 1) : [f], on = e.shiftKey || !fsel.has(+f.dataset.file);
    for (const x of range) { on ? fsel.add(+x.dataset.file) : fsel.delete(+x.dataset.file); x.classList.toggle("on", on); }
    picAnchor = f.dataset.file;
  } else if (c && (e.shiftKey || e.metaKey)) {
    e.preventDefault(); e.stopPropagation();
    const all = [...document.querySelectorAll("#ph-grid .card")], at = all.indexOf(c), from = all.findIndex(x => x.dataset.set === picAnchor);
    const range = e.shiftKey && from >= 0 ? all.slice(Math.min(at, from), Math.max(at, from) + 1) : [c], on = e.shiftKey || !psel.has(c.dataset.set);
    for (const x of range) { on ? psel.add(x.dataset.set) : psel.delete(x.dataset.set); x.classList.toggle("on", on); x.querySelector(":scope>input").checked = on; }
    picAnchor = c.dataset.set; drawPhFoot();
  } else if (c) {
    picAnchor = c.dataset.set;
    if (e.detail && !e.target.matches("input")) {  // one click picks, two open: the second click takes the pick back
      const on = !psel.has(c.dataset.set);
      toggle(psel, [c.dataset.set], on); c.classList.toggle("on", on); c.querySelector(":scope>input").checked = on; drawPhFoot();
    }
  }
}, true);
document.addEventListener("mousedown", e => { if (e.shiftKey && e.target.closest?.("#ph-grid, #big .shots")) e.preventDefault(); });

/* ---------- choosing the keys ---------- */
function editKeys() {
  const big = $("big").open;
  const rows = Object.entries(ph.keys).map(([k, v]) => ({k, v}));
  const names = [...people.map(p => p.name), ...sets.flatMap(s => [s.person, s.category]), "Screenshots", "Games", "Family", "Memes", "Work"];
  const free = v => [...(v.toLowerCase().replace(/[^a-z0-9]/g, "")), ..."1234567890abcdefghijklmnopqrstuvwxyz"].find(c => !rows.some(r => r.k === c)) || "";
  const draw = focus => {
    put("dlg", el("h2", {}, "Labels and their keys"), el("p", {}, `Each label is a folder inside ${ph.root}. Point at pictures, or pick several, and press the key to move them there. Use a slash for a folder in a folder, such as Family/Rosa.`),
      el("div", {class: "keyrows"}, rows.map((r, n) => el("div", {}, el("input", {type: "text", class: "key", maxlength: "1", value: r.k.toUpperCase(), "aria-label": `Key for ${r.v || "new label"}`, onfocus: e => e.target.select(), oninput: e => { r.k = e.target.value.toLowerCase(); rows.forEach((o, i) => { if (o !== r && r.k && o.k === r.k) { o.k = ""; $("dlg").querySelectorAll(".key")[i].value = ""; } }); }}),
        el("input", {type: "text", class: "label", list: "l-k", value: r.v, placeholder: "Label", "aria-label": "Label", oninput: e => { r.v = e.target.value; }, onchange: () => { if (!r.k && r.v.trim()) { r.k = free(r.v); draw(); } }, onkeydown: e => { if (e.key === "Enter") { e.preventDefault(); e.target.blur(); rows.push({k: "", v: ""}); draw(rows.length - 1); } }}),
        el("button", {class: "quiet", "aria-label": `Remove ${r.v}`, onclick: () => { rows.splice(n, 1); draw(); }}, "Remove")))), suggest("l-k", names),
      el("button", {onclick: () => { rows.push({k: "", v: ""}); draw(rows.length - 1); }}, "Add a label"), rows.length > 1 ? el("button", {class: "quiet", onclick: () => { rows.length = 0; draw(); }}, "Remove all") : null,
      el("div", {class: "end-row"}, closeBtn(), el("button", {class: "primary", onclick: async () => {
        const full = rows.filter(r => r.v.trim()), keys = {};
        for (const r of full) { if (!r.k) r.k = free(r.v); if (!/^[0-9a-z]$/.test(r.k)) return toast("Use one letter or digit for each label."); if (keys[r.k]) return toast(`${r.k.toUpperCase()} is used twice. Each label needs its own key.`); keys[r.k] = r.v; }
        try { ph.keys = (await api("/api/photos/keys", {keys})).keys; $("dlg").close(); drawKeys(); drawSide(); drawPhFoot(); } catch (e) { toast(e.message); }
      }}, "Save")));
    if (focus !== undefined) $("dlg").querySelectorAll(".label")[focus]?.focus();
  };
  if (!rows.length) rows.push({k: "", v: ""});
  draw(rows.length === 1 && !rows[0].v ? 0 : undefined);
  $("dlg").showModal();
}
