"use strict";
/* Find anything with Command K, plus keyboard and right-click for the lists. */
let fAt = 0, fRows = [], fHits = {q: "", list: []}, fTimer;
function jump(i) {
  cat = i.category; only = null; place = "all"; $("q").value = i.name; sel.clear(); rsel.clear();
  go("move"); drawMac(); $("items").scrollTop = 0;
}
const COMMANDS = () => [["Clean up everything safe", () => { remember({goal: 0}); go("clean"); }], ["Free up 100 GB", () => { remember({goal: 100}); go("clean"); }], ["Scan this Mac again", attempt(() => api("/api/scan", {}))], ["Settings", () => $("open-settings").click()],
  ...state.dests.map(d => [`Open ${d.name}`, () => openSpace(d.id, "home")]), ...Object.values(PLACES).flat().map(([v, t]) => [`Go to ${t}`, () => go(v)])];
function finds(q) {
  const words = q.toLowerCase().split(/\s+/).filter(Boolean), fits = t => words.every(w => t.toLowerCase().includes(w)), first = t => t.toLowerCase().startsWith(q.toLowerCase()) ? 0 : 1;
  if (!words.length) return COMMANDS().slice(0, 4).map(([name, run]) => ({name, what: "", run}));
  const mac = items.filter(i => fits([i.name, i.where, i.maker || ""].join(" "))).sort((a, b) => first(a.name) - first(b.name) || (b.size || 0) - (a.size || 0)).slice(0, 12).map(i => ({name: i.name, what: `${CATS[i.category]}, ${pairOf(i.id) ? "on both" : "on this Mac"}`, where: i.where, size: i.size, run: () => jump(i),
    act: i.locked || i.category === "rebuildable" || pairOf(i.id) ? null : ["Move to drive", () => askArchive(i)]}));
  const away = archive.filter(a => !a.onMac && fits(a.name + " " + a.where)).slice(0, 8).map(a => ({name: a.name, what: `${CATS[a.category] || "Files"}, on ${a.drive}`, where: a.where, size: a.stored, run: () => jump(a), act: a.connected && !a.missing ? ["Bring back", () => restore([a])] : null}));
  const inner = fHits.q === q ? fHits.list.slice(0, 8).map(h => ({name: h.path.split("/").pop(), what: `Inside ${h.in}`, where: h.path, size: h.bytes, run: () => { const a = archive.find(x => x.id === h.id); if (a) jump(a); }})) : [];
  return [...mac, ...away, ...inner, ...COMMANDS().filter(c => fits(c[0])).map(([name, run]) => ({name, what: "", run}))];
}
function drawFind() {
  const q = $("find-q").value.trim();
  fRows = finds(q); fAt = Math.max(0, Math.min(fAt, fRows.length - 1));
  const end = fn => () => { $("find").close(); fn(); };
  $("find-list").replaceChildren(...fRows.length ? fRows.map((r, n) => el("div", {class: "hit", role: "option", id: "hit" + n, "aria-selected": String(n === fAt), onclick: end(r.run), onmousemove: () => { if (fAt !== n) { fAt = n; mark(); } }},
    el("span", {}, el("b", {}, r.name), r.what ? el("small", {}, r.what + (r.where ? `. ${r.where}` : "")) : null), r.size ? el("span", {class: "n"}, size(r.size)) : null,
    r.act && !state.device?.look ? el("button", {class: "mini", disabled: !!active(), onclick: e => { e.stopPropagation(); end(r.act[1])(); }}, r.act[0]) : null)) : [el("p", {class: "empty"}, "Nothing with that name.")]);
  mark();
}
function mark() {
  [...$("find-list").children].forEach((e, n) => e.setAttribute("aria-selected", String(n === fAt)));
  $("find-q").setAttribute("aria-activedescendant", "hit" + fAt);
  $("hit" + fAt)?.scrollIntoView({block: "nearest"});
}
function openFind() {
  if (!state || document.querySelector("dialog[open]")) return;
  fAt = 0;
  put("find", el("input", {id: "find-q", type: "search", placeholder: "An app, project, model, file or command", "aria-label": "Find anything", role: "combobox", "aria-controls": "find-list", "aria-expanded": "true", autocomplete: "off",
    oninput: () => {
      fAt = 0; drawFind(); clearTimeout(fTimer);
      const q = $("find-q").value.trim();
      if (q.length > 1 && archive.length) fTimer = setTimeout(async () => { try { fHits = {q, list: (await api("/api/search?q=" + encodeURIComponent(q.toLowerCase()))).hits}; if ($("find").open) drawFind(); } catch { /* names still work */ } }, 200);
    },
    onkeydown: e => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); fAt = (fAt + (e.key === "ArrowDown" ? 1 : -1) + fRows.length) % (fRows.length || 1); mark(); }
      if (e.key === "Enter" && fRows[fAt]) { e.preventDefault(); $("find").close(); fRows[fAt].run(); }
    }}), el("div", {id: "find-list", role: "listbox", "aria-label": "Results"}));
  $("find").showModal(); $("find-q").focus(); drawFind();
}
$("find-open").onclick = openFind;
$("find").addEventListener("click", e => { if (e.target === $("find")) $("find").close(); });
document.addEventListener("keydown", e => { if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); $("find").open ? $("find").close() : openFind(); } });

/* ---------- lists: arrows, Shift-click, menu ---------- */
const SETS = {mac: [sel, () => drawMac()], drive: [rsel, () => view === "drive" ? drawDrive() : drawMac()], home: [hsel, () => drawCleaner()]};
const rowsNow = () => [...document.querySelectorAll(".view:not([hidden]) .row>input:not(:disabled)")];
document.addEventListener("keydown", e => {
  if (!["ArrowDown", "ArrowUp"].includes(e.key) || document.querySelector("dialog[open]") || !$("menu").hidden) return;
  const f = document.activeElement;
  if (f && f !== document.body && !f.matches(".row>input, .row button:not([role=radio])")) return;
  const list = rowsNow(), at = list.indexOf(f.closest?.(".row")?.querySelector(":scope>input"));
  const next = list[at < 0 ? 0 : at + (e.key === "ArrowDown" ? 1 : -1)];
  if (!next) return;
  e.preventDefault(); next.focus({focusVisible: true}); next.closest(".row").scrollIntoView({block: "nearest"});
});
let lastRow = null;
/* A redraw replaces the row, so focus goes back to the same item. */
new MutationObserver(() => { if (lastRow?.focus && document.activeElement === document.body && !document.querySelector("dialog[open]")) document.querySelector(`.view:not([hidden]) [data-id="${CSS.escape(lastRow.id)}"]>input`)?.focus({preventScroll: true}); }).observe(document.body, {childList: true, subtree: true});
document.addEventListener("focusin", e => { const r = e.target.closest(".row[data-id]"); if (lastRow) lastRow.focus = false; if (r && e.target.matches("input")) lastRow = {id: r.dataset.id, set: r.dataset.set, focus: true}; });
let anchor = null;
document.addEventListener("click", e => {
  const r = e.target.closest?.(".row[data-id]");
  if (!r || e.target.closest("button, select")) return;
  const key = {id: r.dataset.id, set: r.dataset.set};
  if (e.shiftKey && anchor?.set === key.set) {
    const all = [...document.querySelectorAll(`.view:not([hidden]) .row[data-set=${key.set}]`)].filter(x => !x.querySelector("input")?.disabled), a = all.findIndex(x => x.dataset.id === anchor.id), b = all.indexOf(r);
    if (a >= 0 && b >= 0) { e.preventDefault(); important = false; toggle(SETS[key.set][0], all.slice(Math.min(a, b), Math.max(a, b) + 1).map(x => x.dataset.id), true); SETS[key.set][1](); getSelection().removeAllRanges(); }
  }
  anchor = key;
}, true);
document.addEventListener("mousedown", e => { if (e.shiftKey && e.target.closest?.(".row[data-id]")) e.preventDefault(); });

function actionsFor(set, id) {
  const look = state.device?.look, mac = !state.device, [picked, redraw] = SETS[set], on = picked.has(id);
  const pick = [on ? "Untick" : "Tick", () => { toggle(picked, [id], !on); redraw(); }];
  if (set === "drive") {
    const a = archive.find(x => x.id === id);
    return a && [pick, a.connected && !a.missing && !look && ["Bring back to this Mac", () => restore([a])], mac && a.connected && !a.missing && ["Show in Finder", () => api("/api/reveal", {archive: id})], ...copyActions(a), a.connected && !look && ["Delete from drive", () => askForget([a])]];
  }
  if (set === "home") return [pick, mac && ["Show in Finder", () => api("/api/home/reveal", {id})], !look && ["Move to Trash", () => { hsel.clear(); hsel.add(id); drawCleaner(); askClean("trash"); }]];
  const i = items.find(x => x.id === id), p = pairOf(id), old = copyOf(id);
  if (!i) return null;
  return [pick, mac && ["Show in Finder", () => api("/api/reveal", {id})], !look && p?.connected && ["Sync now", () => api("/api/sync", {id: p.id})], !look && !p && i.category !== "rebuildable" && ["Move to drive, with options", () => askArchive(i)],
    !look && ["projects", "files"].includes(i.category) && ["Compress", () => askCompress(i)], !look && !p && old?.connected && ["Delete the copy on " + old.drive, () => askForget([old])],
    !look && i.category !== "rebuildable" && [i.two ? "Stop keeping two copies" : "Keep two copies", () => keepTwo(id, i.name, !i.two)], !look && i.kind === "Folders" && !p && ["Merge into another folder", () => { remember({mergeFrom: i.where}); go("merge"); }],
    !look && !p && (i.canTrash || i.archived) && (i.category === "apps" ? ["Uninstall", () => askUninstall([i])] : ["Move to Trash", () => askTrash([i])])];
}
let menuFrom = null;
function openMenu(r, x, y) {
  const list = actionsFor(r.dataset.set, r.dataset.id)?.filter(Boolean);
  if (!list || r.classList.contains("locked")) return;
  const m = $("menu");
  menuFrom = r.dataset.id;
  put("menu", list.map(([t, fn]) => el("button", {role: "menuitem", disabled: !!active() && !["Tick", "Untick", "Show in Finder", "Look inside", "Keep two copies", "Stop keeping two copies"].includes(t), onclick: () => { closeMenu(); attempt(async () => { await fn(); })(); }}, t)));
  m.hidden = false;
  m.style.left = Math.max(8, Math.min(x, innerWidth - m.offsetWidth - 8)) + "px"; m.style.top = Math.max(8, Math.min(y, innerHeight - m.offsetHeight - 8)) + "px";
  m.firstChild.focus({preventScroll: true});
}
function closeMenu(back) { if ($("menu").hidden) return; $("menu").hidden = true; if (back) document.querySelector(`[data-id="${CSS.escape(menuFrom)}"]>input`)?.focus(); }
document.addEventListener("contextmenu", e => { const r = e.target.closest?.(".row[data-id]"); if (r) { e.preventDefault(); openMenu(r, e.clientX, e.clientY); } });
document.addEventListener("click", e => {
  const b = e.target.closest?.(".more");
  if (b) { e.preventDefault(); const q = b.getBoundingClientRect(), was = !$("menu").hidden && menuFrom === b.closest(".row").dataset.id; closeMenu(); if (!was) openMenu(b.closest(".row"), q.right - 210, q.bottom + 4); }
  else if (!e.target.closest?.("#menu")) closeMenu();
});
$("menu").addEventListener("keydown", e => {
  const l = [...$("menu").children].filter(b => !b.disabled), n = l.indexOf(document.activeElement);
  if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); l[(n + (e.key === "ArrowDown" ? 1 : -1) + l.length) % l.length].focus(); }
  if (e.key === "Escape" || e.key === "Tab") { e.preventDefault(); closeMenu(true); }
});
document.addEventListener("scroll", () => closeMenu(), true);
