"use strict";
/* The folders themselves, the way Finder shows them: icons, a list with details, or columns. */
const PHOTO_VIEWS = {sets: "Collections", icons: "Icons", list: "List", columns: "Columns"};
const fv = {dir: "", root: "", version: null, dirs: new Map(), map: new Map(), sel: new Set(), cur: null, anchor: null, look: null, turn: 0};
const finder = () => !!ph?.root && !filter.dupes && ["icons", "list", "columns"].includes(ui?.phView);
const keyFor = i => i.id ? "f:" + i.id : i.dir !== undefined ? "d:" + i.dir : "o:" + i.name;
const folderOf = d => d.split("/").slice(0, -1).join("/");
const itemNode = k => document.querySelector(`#ph-grid [data-item="${CSS.escape(k)}"]`);
/** Files Attic does not know, and folders without photos, can be seen here but not moved. */
const movable = keys => keys.filter(k => k.startsWith("f:") || k.startsWith("d:") && fv.map.get(k)?.item.count);
const itemParts = keys => ({files: keys.filter(k => k[0] === "f").map(k => +k.slice(2)), folders: keys.filter(k => k[0] === "d").map(k => k.slice(2))});
const pickedNow = () => finder() ? {items: movable([...fv.sel])} : {sets: [...psel]};
/** One picked thing gives way to the one under the mouse. Several picked things are meant together. */
const itemsFor = k => movable(fv.sel.size > 1 || !k || fv.sel.has(k) ? k || fv.sel.size > 1 ? [...fv.sel] : [] : [k]);

const GLYPH = {sets: ["M1 1h6v6H1z", "M9 1h6v6H9z", "M1 9h14v6H1z"], icons: ["M1 1h6v6H1z", "M9 1h6v6H9z", "M1 9h6v6H1z", "M9 9h6v6H9z"], list: ["M1 2.5h14", "M1 6.2h14", "M1 9.8h14", "M1 13.5h14"], columns: ["M1 1.5h14v13H1z", "M5.7 1.5v13", "M10.3 1.5v13"],
  folder: ["M2 11a4 4 0 0 1 4-4h14l5 6h33a4 4 0 0 1 4 4v31a4 4 0 0 1-4 4H6a4 4 0 0 1-4-4z"]};
function glyph(name) {
  const s = svg("svg", {viewBox: name === "folder" ? "0 0 64 58" : "0 0 16 16", class: "glyph g-" + name, "aria-hidden": "true"});
  for (const d of GLYPH[name]) s.append(svg("path", {d}));
  return s;
}
function viewSwitch() {
  const now = finder() ? ui.phView : "sets";
  return el("div", {class: "views", role: "group", "aria-label": "View"}, Object.entries(PHOTO_VIEWS).map(([k, t]) => el("button", {"aria-pressed": String(k === now), title: t, "aria-label": t, onclick: () => setView(k)}, glyph(k))));
}
function setView(v) {
  psel.clear(); fv.sel.clear();
  if (filter.dupes) filter = {};
  remember({phView: v});
  $("ph-grid").replaceChildren(); $("ph-grid").scrollTop = 0;
  drawTop(); drawSide(); drawGrid(); drawPhFoot();
}

/* ---------- reading folders ---------- */
async function readDir(dir) {
  if (!fv.dirs.has(dir)) {
    const r = await api("/api/photos/browse?dir=" + encodeURIComponent(dir));
    fv.dirs.set(r.dir, r.items);
    return r.dir;
  }
  return dir;
}
const chain = dir => dir ? dir.split("/").map((_, i, a) => a.slice(0, i + 1).join("/")) : [];
function sorted(items) {
  const by = (ui.phSort || "name").replace("-", ""), down = (ui.phSort || "").startsWith("-") ? -1 : 1, q = phQuery.trim().toLowerCase();
  const kind = i => kindOf(i), name = (a, b) => a.name.localeCompare(b.name, undefined, {numeric: true, sensitivity: "base"});
  return items.filter(i => !q || i.name.toLowerCase().includes(q)).sort((a, b) => (a.dir === undefined) - (b.dir === undefined) || down * (by === "date" ? a.date - b.date : by === "size" ? a.size - b.size : by === "kind" ? kind(a).localeCompare(kind(b)) : name(a, b)) || name(a, b));
}
const kindOf = i => i.dir !== undefined ? "Folder" : i.id ? {photo: "Photo", video: "Video", raw: "Raw photo", gif: "Animation"}[i.kind] : i.name.includes(".") ? i.name.split(".").pop().toUpperCase() : "File";

async function openDir(dir, pick) {
  fv.dir = dir; fv.sel = new Set(pick ? [pick] : []); fv.cur = fv.anchor = pick || null;
  if (ui.phView !== "columns") $("ph-grid").scrollTop = 0;
  remember({phDir: dir});
  await drawFinder();
}
async function drawFinder(again) {
  const turn = ++fv.turn;
  if (fv.root !== ph.root) { const first = !fv.root; fv.root = ph.root; fv.dir = first ? ui.phDir || "" : ""; fv.sel.clear(); again = true; }
  if (again || fv.version !== phVersion) { fv.dirs = new Map(); fv.version = phVersion; }
  try {
    fv.dir = await readDir(fv.dir);
    if (ui.phView === "columns") await Promise.all(["", ...chain(fv.dir)].map(readDir));
  } catch (e) { if (turn === fv.turn) put("ph-grid", el("p", {class: "empty"}, e.message)); return; }
  if (turn !== fv.turn || !finder()) return;  // something newer is being drawn
  fv.map = new Map();
  for (const [dir, items] of fv.dirs) for (const item of items) fv.map.set(keyFor(item), {item, dir});
  for (const k of fv.sel) if (!fv.map.has(k)) fv.sel.delete(k);
  const g = $("ph-grid"), top = g.scrollTop, left = g.scrollLeft, tops = new Map([...g.querySelectorAll(".col")].map(c => [c.dataset.dir, c.scrollTop])), had = tops.size;
  g.classList.toggle("incolumns", ui.phView === "columns");
  ({icons: drawIcons, list: drawLines, columns: drawColumns})[ui.phView]();
  g.querySelectorAll(".col").forEach(c => { fillTo(c, tops.get(c.dataset.dir) || 0); });
  if (ui.phView === "columns") g.scrollLeft = had && tops.has(fv.dir) ? left : g.scrollWidth; else fillTo(g, top);
  finderFoot();
}

/* Thousands of pictures in one folder are added as they come into view. */
const growWatch = new IntersectionObserver(es => { for (const e of es) if (e.isIntersecting) e.target.grow?.(); }, {rootMargin: "800px"});
function fill(box, items, make) {
  let at = 0;
  const end = el("div", {class: "grow"});
  end.grow = () => { end.before(...items.slice(at, at + 200).map(make)); at += 200; if (at >= items.length) { growWatch.unobserve(end); end.remove(); return; } growWatch.unobserve(end); growWatch.observe(end); };
  box.append(end); end.grow();
  return box;
}
function fillTo(box, top) { for (let n = 0, e; top > box.scrollHeight - box.clientHeight && n < 100 && (e = box.querySelector(".grow")); n++) e.grow(); box.scrollTop = top; }

const face2 = (i, s) => i.dir !== undefined ? glyph("folder") : i.id ? pic(i.id, s) : el("span", {class: "paper"}, kindOf(i).slice(0, 5));
function item(i, cls, ...kids) {
  const k = keyFor(i);
  return el("div", {class: `${cls}${fv.sel.has(k) ? " on" : ""}${i.hush ? " hush" : ""}${movable([k]).length ? "" : " still"}`, role: "option", "aria-selected": String(fv.sel.has(k)), "data-item": k, ...(i.dir !== undefined ? {"data-dir": i.dir} : {}), title: i.name}, ...kids);
}
const nothing = () => el("p", {class: "empty"}, phQuery ? "Nothing here has that name." : "This folder is empty.");
function drawIcons() {
  const list = sorted(fv.dirs.get(fv.dir)), s = (ui.picSize || 170) > 240 ? 600 : 300;
  put("ph-grid", list.length ? fill(el("div", {class: "icons", role: "listbox", "aria-multiselectable": "true"}), list, i => item(i, "icon", el("span", {class: "pic"}, face2(i, s)), el("b", {}, i.name), i.count ? el("small", {}, count(i.count, "picture")) : i.kind === "video" && i.seconds ? el("small", {}, playTime(i.seconds)) : null)) : nothing());
}
const playTime = s => `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}`;
const details = i => i.dir !== undefined ? i.count ? count(i.count, "picture") : "No pictures" : [i.w && i.h ? `${i.w} × ${i.h}` : "", i.seconds ? playTime(i.seconds) : ""].filter(Boolean).join(", ");
function drawLines() {
  const list = sorted(fv.dirs.get(fv.dir)), now = ui.phSort || "name";
  const head = (k, t) => el("button", {"aria-pressed": String(now.replace("-", "") === k), onclick: () => { remember({phSort: now === k ? "-" + k : k}); drawFinder(); }}, t, now.replace("-", "") === k ? el("span", {class: "sort" + (now[0] === "-" ? " down" : "")}) : null);
  put("ph-grid", el("div", {class: "line head"}, el("span", {}), head("name", "Name"), head("date", "Date"), head("size", "Size"), head("kind", "Kind"), el("span", {}, "Details")),
    list.length ? fill(el("div", {class: "lines", role: "listbox", "aria-multiselectable": "true"}), list, i => item(i, "line", el("span", {class: "pic"}, face2(i, 240)), el("b", {}, i.name), el("span", {}, date(i.date)), el("span", {class: "num"}, i.dir !== undefined && !i.count ? "" : size(i.size)), el("span", {}, kindOf(i)), el("span", {}, details(i)))) : nothing());
}
function drawColumns() {
  const open = new Set(chain(fv.dir));
  put("ph-grid", ["", ...chain(fv.dir)].map(dir => fill(el("div", {class: "col", role: "listbox", "aria-multiselectable": "true", "data-dir": dir}), sorted(fv.dirs.get(dir) || []), i => { const e = item(i, "cell", el("span", {class: "pic"}, face2(i, 240)), el("b", {}, i.name), i.dir !== undefined ? el("span", {class: "into"}) : null); if (open.has(i.dir)) e.classList.add("open"); return e; })), el("div", {id: "col-look"}));
  drawColLook();
}
function drawColLook() {
  const k = fv.sel.size === 1 ? [...fv.sel][0] : null, i = k && fv.map.get(k)?.item, box = $("col-look");
  if (!box) return;
  box.hidden = !i || i.dir !== undefined;
  if (!box.hidden) box.replaceChildren(el("div", {class: "pic" + (i.hush ? " hush" : "")}, face2(i, 900)), el("b", {}, i.name), el("small", {}, `${kindOf(i)}, ${size(i.size)}`), el("small", {}, date(i.date)), el("small", {}, details(i)));
}

/* ---------- the line at the bottom ---------- */
function finderFoot() {
  const picked = [...fv.sel].map(k => fv.map.get(k)?.item).filter(Boolean), here = fv.dirs.get(fv.dir) || [], last = ph.history[0];
  const one = picked.length === 1 ? picked[0] : null, target = one?.id ? {file: one.id} : {dir: one?.dir ?? fv.dir};
  put("ph-foot", el("span", {class: "crumbs"}, ["", ...chain(fv.dir)].map((d, n) => [n ? el("span", {class: "into"}) : null, el("button", {class: "quiet", "data-dir": d, onclick: () => openDir(d)}, d ? d.split("/").pop() : ph.root.split("/").pop())])),
    el("span", {class: "sum"}, picked.length ? `${picked.length.toLocaleString()} of ${here.length.toLocaleString()} picked, ${size(sum(picked, i => i.size))}` : count(here.length, "item")),
    picked.length ? moveTo(pickedNow) : null,
    sets.some(s => s.nsfw || s.private || s.unsure) ? el("button", {class: "quiet", onclick: () => { showHidden = !showHidden; $("ph-grid").classList.toggle("show-hidden", showHidden); finderFoot(); }}, showHidden ? "Blur private" : "Show blurred") : null,
    last?.label && !state.device?.look ? el("button", {disabled: !!ph.busy || !ph.connected, onclick: undoSend}, `Undo move to ${last.label}`) : null,
    el("button", {"data-mac": "", onclick: attempt(() => api("/api/photos/reveal", target))}, "Show in Finder"));
}

/* ---------- picking and opening ---------- */
function showPicks() {
  document.querySelectorAll("#ph-grid [data-item]").forEach(e => { const on = fv.sel.has(e.dataset.item); e.classList.toggle("on", on); e.setAttribute("aria-selected", String(on)); });
  drawColLook(); finderFoot();
}
const beside = k => sorted(fv.dirs.get(fv.map.get(k)?.dir ?? fv.dir) || []).map(keyFor);
function pickItem(k, e = {}) {
  if (e.shiftKey && fv.anchor && beside(k).includes(fv.anchor)) {
    const all = beside(k), a = all.indexOf(fv.anchor), b = all.indexOf(k);
    for (const x of all.slice(Math.min(a, b), Math.max(a, b) + 1)) fv.sel.add(x);
  } else if (e.metaKey || e.ctrlKey) { fv.sel.has(k) ? fv.sel.delete(k) : fv.sel.add(k); fv.anchor = k; } else { fv.sel = new Set([k]); fv.anchor = k; }
  fv.cur = k; showPicks();
}
function openItem(k) {
  const i = fv.map.get(k)?.item;
  if (i?.dir !== undefined) return openDir(i.dir);
  if (i?.id) preview(k);
}
$("ph-grid").tabIndex = -1;
$("ph-grid").addEventListener("click", e => {
  if (!finder() || e.target.closest("button")) return;
  const k = e.target.closest("[data-item]")?.dataset.item, i = k && fv.map.get(k)?.item;
  $("ph-grid").focus({preventScroll: true});
  if (!i) { const c = e.target.closest(".col"); if (c && c.dataset.dir !== fv.dir) return void openDir(c.dataset.dir); fv.sel.clear(); return showPicks(); }
  if (ui.phView === "columns" && i.dir !== undefined && !(e.shiftKey || e.metaKey || e.ctrlKey)) return void openDir(i.dir);
  const col = fv.map.get(k).dir;
  if (ui.phView === "columns" && col !== fv.dir && !(e.shiftKey || e.metaKey || e.ctrlKey)) return void openDir(col, k);
  pickItem(k, e);
});
$("ph-grid").addEventListener("dblclick", e => { const k = finder() && e.target.closest("[data-item]")?.dataset.item; if (k && !(e.shiftKey || e.metaKey) && !(ui.phView === "columns" && k[0] === "d")) openItem(k); });
$("ph-grid").addEventListener("mousedown", e => { if (finder() && !e.target.closest("button")) e.preventDefault(); });  // no text selection

function walk(key) {
  const inCols = ui.phView === "columns", now = itemNode(fv.cur || "");
  if (inCols && key === "ArrowLeft") { if (fv.dir) openDir(folderOf(fv.dir), "d:" + fv.dir).then(reach); return; }
  if (inCols && key === "ArrowRight") { const i = fv.map.get(fv.cur)?.item; if (i?.dir !== undefined && fv.sel.has(fv.cur)) openDir(i.dir).then(() => { const f = sorted(fv.dirs.get(fv.dir) || [])[0]; if (f) { pickItem(keyFor(f)); reach(); } }); return; }
  const box = now?.parentNode || (inCols ? [...document.querySelectorAll("#ph-grid .col")].find(c => c.dataset.dir === fv.dir) : document.querySelector("#ph-grid .icons, #ph-grid .lines"));
  const all = [...(box?.querySelectorAll("[data-item]") || [])];
  if (!all.length) return;
  const wide = ui.phView === "icons" ? Math.max(1, all.findIndex(x => x.offsetTop > all[0].offsetTop)) : 1;
  const step = {ArrowUp: -wide, ArrowDown: all.length <= wide || all.every(x => x.offsetTop === all[0].offsetTop) ? 0 : wide, ArrowLeft: ui.phView === "icons" ? -1 : 0, ArrowRight: ui.phView === "icons" ? 1 : 0}[key];
  const at = all.indexOf(now), to = at < 0 ? 0 : at + step < 0 || at + step >= all.length ? (Math.abs(step) > 1 ? at : Math.max(0, Math.min(all.length - 1, at + step))) : at + step;
  pickItem(all[to].dataset.item); reach();
}
const reach = () => itemNode(fv.cur || "")?.scrollIntoView({block: "nearest", inline: "nearest"});
document.addEventListener("keydown", e => {
  if (view !== "photos" || !finder() || typingText() || document.querySelector("dialog[open]") || drag?.on) return;
  const meta = e.metaKey || e.ctrlKey, onButton = document.activeElement?.closest("button, a");
  const hit = fn => { e.preventDefault(); e.stopImmediatePropagation(); fn(); };
  if (meta && e.key.toLowerCase() === "a") return hit(() => { fv.sel = new Set(sorted(fv.dirs.get(fv.dir) || []).map(keyFor)); showPicks(); });
  if (meta && e.key === "ArrowUp") return hit(() => fv.dir && openDir(folderOf(fv.dir), "d:" + fv.dir));
  if (meta && e.key === "ArrowDown") return hit(() => fv.cur && openItem(fv.cur));
  if (meta || e.altKey) return;
  if (e.key.startsWith("Arrow")) return hit(() => walk(e.key));
  if (e.key === "Escape" && fv.sel.size) return hit(() => { fv.sel.clear(); showPicks(); });
  if (onButton || !fv.cur || !fv.sel.has(fv.cur)) return;
  if (e.key === "Enter") return hit(() => openItem(fv.cur));
  if (e.key === " ") return hit(() => fv.cur[0] === "f" && preview(fv.cur));
}, true);

/* ---------- moving ---------- */
/** They leave the screen at once. What the engine says afterwards is drawn when the last move is done. */
function takeItems(keys) {
  const inLook = $("look").open && keys.includes(fv.look), files = inLook ? beside(fv.look).filter(k => k[0] === "f") : [], at = files.indexOf(fv.look);
  const next = inLook ? files.slice(at + 1).concat(files.slice(0, at).reverse()).find(k => !keys.includes(k)) : null;
  for (const k of keys) { itemNode(k)?.remove(); fv.sel.delete(k); const d = fv.map.get(k)?.dir; if (fv.dirs.has(d)) fv.dirs.set(d, fv.dirs.get(d).filter(i => keyFor(i) !== k)); }
  const lost = keys.find(k => k[0] === "d" && (fv.dir + "/").startsWith(k.slice(2) + "/"));
  if (lost) fv.dir = folderOf(lost.slice(2));
  drawColLook(); finderFoot();
  if (inLook) next ? preview(next) : $("look").close();
}
/** A folder under the pointer that what is being dragged could go into. */
function folderUnder(x, y) {
  const items = drag.what.items, e = items && document.elementFromPoint(x, y)?.closest("#ph-grid [data-dir], #ph-foot [data-dir]");
  if (!e) return null;
  const into = e.dataset.dir;
  return items.some(k => k[0] === "d" && (into + "/").startsWith(k.slice(2) + "/")) || items.every(k => fv.map.get(k)?.dir === into) ? null : e;
}

/* ---------- a closer look ---------- */
function preview(k) {
  const i = fv.map.get(k)?.item;
  if (!i?.id) return;
  const files = beside(k).filter(x => x[0] === "f"), at = files.indexOf(k);
  fv.look = k;
  put("look", el("div", {class: "pic" + (i.hush && !showHidden ? " hush" : "")}, pic(i.id, 1600)),
    el("div", {class: "about"}, el("b", {}, i.name), el("small", {}, [`${at + 1} of ${files.length}`, date(i.date), size(i.size), details(i), i.kind === "video" ? "a still from the video" : ""].filter(Boolean).join(", ")),
      el("button", {"aria-label": "Previous", disabled: at < 1, onclick: () => preview(files[at - 1])}, "Previous"), el("button", {"aria-label": "Next", disabled: at >= files.length - 1, onclick: () => preview(files[at + 1])}, "Next"),
      el("button", {"data-mac": "", onclick: attempt(() => api("/api/photos/reveal", {file: i.id}))}, "Show in Finder"), el("button", {class: "primary", onclick: () => $("look").close()}, "Done")));
  if (!$("look").open) $("look").showModal();
}
document.addEventListener("keydown", e => {
  if (!$("look").open || e.metaKey || e.ctrlKey || e.altKey) return;
  const files = beside(fv.look).filter(x => x[0] === "f"), to = files[files.indexOf(fv.look) + ({ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1}[e.key] || 0)];
  if (e.key.startsWith("Arrow")) { e.preventDefault(); if (to) preview(to); } else if (e.key === " ") { e.preventDefault(); $("look").close(); }
}, true);
$("look").addEventListener("close", () => { if (finder() && fv.map.has(fv.look)) { pickItem(fv.look); reach(); } });
$("look").addEventListener("click", e => { if (e.target === $("look")) $("look").close(); });
