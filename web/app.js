"use strict";
const $ = id => document.getElementById(id);
const CATS = {apps: "Apps", models: "AI models", projects: "Projects", files: "Files", rebuildable: "Rebuildable"};
const GB = 1024 ** 3, DAY = 86400;
let state = null, items = [], archive = [], pairs = [], care = {single: [], bad: [], due: []}, version = 0, cat = "apps", view = "home", listRows = [], listStatus = "all";
let folder = "~/Downloads", plan = null, handled = new Set(), dismissed = new Set(), waiting = null, hits = null, important = false;
const sel = new Set(), rsel = new Set();

/* ---------- small helpers ---------- */
function el(tag, props = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k === "class") e.className = v;
    else if (k === "style") e.style.cssText = v;
    else if (k in e && typeof v !== "string") e[k] = v;
    else if (v !== null && v !== undefined && v !== false) e.setAttribute(k, v);
  }
  e.append(...kids.flat(Infinity).filter(k => k !== null && k !== undefined && k !== false && k !== ""));
  return e;
}
const put = (id, ...kids) => $(id).replaceChildren(...kids.flat(Infinity).filter(Boolean));
function size(n) {
  if (n === null || n === undefined) return "Measuring";
  if (n >= 100 * GB) return Math.round(n / GB) + " GB";
  if (n >= GB) return (n / GB).toFixed(1) + " GB";
  if (n >= 1024 ** 2) return Math.round(n / 1024 ** 2) + " MB";
  return Math.max(n ? 1 : 0, Math.round(n / 1024)) + " KB";
}
const date = t => new Date(t * 1000).toLocaleDateString(undefined, {day: "numeric", month: "short", year: "numeric"});
const count = (n, one, many = one + "s") => `${n.toLocaleString()} ${n === 1 ? one : many}`;
const sum = (a, f) => a.reduce((t, x) => t + (f(x) || 0), 0);

/* Another device cannot open the Mac's folder picker, so it gets one on the page. */
const PICKS_FOLDER = {"/api/dest": b => !b.path && !b.use && !b.drop && "path", "/api/route": b => b.folder && !b.path && "path", "/api/look": b => !b.path && !b.id && "path", "/api/roots": b => !b.path && !b.remove && "path",
  "/api/tidy/plan": b => !b.folder && "folder", "/api/photos/choose": b => !b.path && "path", "/api/merge/pick": b => !b.path && "path", "/api/drive/adopt": b => !b.paths && !b.path && "path"};
async function api(path, body) {
  const key = state?.device && body && PICKS_FOLDER[path]?.(body);
  if (key) { const chosen = await pickFolder(); if (!chosen) return {}; body = {...body, [key]: chosen}; }
  const r = await fetch(path, body === undefined ? {} : {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || "Attic's engine did not answer. Quit and reopen the app.");
  return d;
}
let toastTimer;
function toast(text, ok) {
  $("toast").textContent = text;
  $("toast").className = "show" + (ok ? " ok" : "");
  // In the top layer, or an open dialog would cover it.
  if ($("toast").showPopover) { $("toast").popover = "manual"; if ($("toast").matches(":popover-open")) $("toast").hidePopover(); $("toast").showPopover(); }
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $("toast").className = "", 6000);
}
const attempt = fn => async (...a) => { try { await fn(...a); } catch (e) { toast(e.message); } finally { poll(); } };

/* Choices are kept by the engine, not the browser, because the window's address changes on every launch. */
let ui = null;
function remember(change) {
  if (!ui) return;
  Object.assign(ui, change);
  if (state?.device?.look) return;
  return api("/api/ui", change).catch(e => toast(e.message));
}
function recall(saved) {
  ui = saved;
  paint();
  if (CATS[ui.cat]) cat = ui.cat;
  if (["size", "last", "name"].includes(ui.sort)) $("sort").value = ui.sort;
  if (["maker", "genre"].includes(ui.by)) $("by").value = ui.by;
  for (const c of TABBED) if (typeof ui.groups?.[c] === "string") groupNow[c] = ui.groups[c];
  if (ui.folder) folder = ui.folder;
  if (WHERE[ui.place]) place = ui.place;
  if (ui.view === "drive" && state.dests.some(d => d.id === ui.space)) openSpace(ui.space, ui.part);
  else show(VIEWS.includes(ui.view) ? ui.view : "home");
}

/* ---------- Local or External ---------- */
/** What is on its way where: item id -> {to, job or wait, alone, text}. */
function moving() {
  const m = new Map();
  for (const w of state?.waiting || []) for (const i of w.body.ids) m.set(i, {to: "external", wait: w.id, alone: w.count === 1, text: `Waiting for ${w.name}`});
  for (const j of state?.jobs || []) if (j.state !== "done" && !j.stopping && ["archive", "restore", "sync"].includes(j.kind))
    j.items.forEach((i, n) => { if (n >= j.index) m.set(i, {to: j.goes?.[n] || (j.kind === "archive" ? "external" : "local"), job: j.id, alone: j.items.length === 1, text: j.state === "running" && n === j.index ? j.kind === "sync" ? "Syncing" : "Moving" : "Next in line"}); });
  return m;
}
const destOf = i => state.dests.find(d => d.id === i?.to) || state.dest;
const copyOf = id => archive.filter(a => a.item === id).sort((a, b) => b.created - a.created)[0];

/** Ask whether node_modules and the like go along. true: leave out, false: include or none found, null: cancelled. */
function askRebuildable(id, name, dest) {
  return new Promise(resolve => {
    let answer = null;
    const text = el("p", {}, "Checking for node_modules and other rebuildable folders."), list = el("ul", {hidden: true});
    const end = value => { answer = value; $("dlg").close(); };
    const both = el("button", {disabled: true, class: ui.skip === false ? "primary" : "", onclick: () => { remember({skip: false}); end(false); }}, "Include them");
    const without = el("button", {disabled: true, class: ui.skip === false ? "" : "primary", onclick: () => { remember({skip: true}); end(true); }}, "Leave them out");
    dialog(el("h2", {}, `Move ${name} to ${dest.name}`), text, list, el("div", {class: "end-row"}, closeBtn(), both, without));
    $("dlg").addEventListener("close", () => resolve(answer), {once: true});
    api("/api/look", {id}).then(r => {
      if (!text.isConnected || !$("dlg").open) return;
      if (!r.found.length) return end(false);
      text.textContent = `Include the rebuildable folders? They take ${size(sum(r.found, f => f.size))} of ${size(r.size)}. If you leave them out, you reinstall them after moving the project back.`;
      list.replaceChildren(...r.found.map(f => el("li", {}, el("span", {}, f.count > 1 ? `${f.name} (${f.count})` : f.name), el("span", {class: "n"}, size(f.size)))));
      list.hidden = both.disabled = without.disabled = false;
    }).catch(e => { if (text.isConnected && $("dlg").open) { toast(e.message); end(null); } });
  });
}

const pairOf = id => pairs.find(p => p.item === id);
const TWOWAY = ["projects", "files"];
/** Where an item lives now: local, both or external. Apps and models count as both when a drive has a copy too. */
function homeOf(id, onMac = true) {
  const i = items.find(x => x.id === id);
  if (pairOf(id)) return "both";
  return !onMac ? "external" : i && !TWOWAY.includes(i.category) && copyOf(id) && !copyOf(id).missing ? "both" : "local";
}

/** Ask one yes or no question. */
const confirmBox = (title, text, yes, extra) => new Promise(resolve => {
  let answer = false;
  dialog(el("h2", {}, title), el("p", {}, text), extra, el("div", {class: "end-row"}, closeBtn(), el("button", {class: "primary", onclick: () => { answer = true; $("dlg").close(); }}, yes)));
  $("dlg").addEventListener("close", () => resolve(answer), {once: true});
});

/** One item's switch. Flipping it starts a checked move; flipping it back before it is done cancels. */
function placeSwitch(id, name, place, busy) {
  const item = items.find(i => i.id === id), copy = copyOf(id), pair = pairOf(id), dest = pair ? state.dests.find(d => d.id === pair.dest) : destOf(item), kind = item?.category || copy?.category || pair?.category, two = TWOWAY.includes(kind);
  const was = homeOf(id, place === "local"), now = busy ? busy.to : was;
  // Another side may need its drive. Without it that side is off, and the row says what to connect.
  const lost = !busy && was === "external" && copy?.connected && copy.missing;
  const need = busy ? null : was === "external" ? (copy?.connected ? null : copy?.drive) : pair ? (pair.connected ? null : pair.drive) : dest && !dest.connected ? dest.name : null;
  const off = v => v !== now && (!!lost || !!need && !(pair && v === "local" && pair.onMac) && !(was === "both" && !pair && v === "external"));
  const flip = to => attempt(async e => {
    e.preventDefault();
    if (to === now) return;
    if (busy) {
      if (!busy.alone) return toast("This is part of a larger job. Stop that job to cancel it.");
      await api(busy.wait ? "/api/wait" : "/api/cancel", {id: busy.wait || busy.job});
      return toast(`${name} stays where it is.`, true);
    }
    if (pair) {
      const keep = el("input", {type: "checkbox"});
      if (to === "local" && !await confirmBox(`Keep ${name} only on this Mac`, pair.connected ? `Edits made on ${pair.drive} come over first. Then syncing stops and the copy there goes to that drive's Trash.` : `${pair.drive} is not connected, so its copy stays there and syncing stops.`, "Only on this Mac",
        pair.connected ? el("label", {}, keep, el("span", {}, "Leave the copy on the drive")) : null)) return;
      if (to === "external" && !await confirmBox(`Keep ${name} only on ${pair.drive}`, "It syncs one last time and is packed and checked there. Then it leaves this Mac and goes to the Trash.", "Move it")) return;
      return void await api("/api/place", {id, to, keepCopy: keep.checked});
    }
    if (was === "external" && (to === "local" || !two)) {
      await api("/api/restore", {ids: [copy.id]});
      return toast(two ? `Bringing ${name} back. The drive keeps its copy.` : `Bringing ${name} back. The drive keeps its copy, so it will show as Both.`, true);
    }
    if (was === "both" && to === "local") return askForget([copy]);
    if (!dest && was !== "external") { toast("Choose a drive first."); return void await api("/api/dest", {}); }
    const skip = kind === "projects" && was !== "external" ? await askRebuildable(id, name, dest) : false;
    if (skip === null) return;
    if (to === "both" && two) {
      await api("/api/place", {id, to, skip});
      return toast(`${name} will be kept the same on this Mac and ${was === "external" ? copy.drive : dest.name}. If both change, this Mac wins.`, true);
    }
    const r = await api("/api/archive", {ids: [id], after: to === "both" ? "keep" : "trash", compress: ui.compress || "auto", format: ui.format || "aar", newest: !!copy || !!ui.newest, skipRebuildable: skip, includeSettings: ui.settings ?? true});
    toast(r.waiting ? `${dest.name} was just disconnected. ${name} will wait for it.` : to === "both" ? `Copying ${name} to ${dest.name}.` : `Moving ${name} to ${dest.name}. The original goes to the Trash once the copy is checked.`, true);
  });
  const HINT = {local: "Only on this Mac", both: two ? "On both, kept the same" : "On this Mac, with a copy on the drive", external: "Only on the drive"};
  const side = (v, t) => el("button", {role: "radio", "data-side": v, title: HINT[v], "aria-checked": String(now === v), class: busy && now === v ? "going" : "", disabled: off(v), onclick: flip(v)}, t);
  return el("span", {class: "place"}, el("span", {class: "sides", role: "radiogroup", "aria-label": `Where ${name} is`}, side("local", "Local"), side("both", "Both"), side("external", "External")),
    busy || need || lost ? el("small", {}, busy ? busy.text : need ? `Connect ${need}` : "Missing from the drive") : null);
}

/** What a synced item needs the person to know, if anything. */
function pairNote(p) {
  const go = (label, more) => el("button", {class: "mini", onclick: attempt(async e => { e.preventDefault(); await api("/api/sync", {id: p.id, ...more}); })}, label);
  if (!p.onMac) return el("small", {class: "alert"}, `Missing on this Mac. ${p.drive} still has it. `, p.connected ? go("Copy it back", {back: true}) : null);
  if (p.state === "ask") return el("small", {class: "alert"}, p.note + " ", go("Sync anyway", {force: true}), " ", go("Put them back", {back: true}));
  if (p.state === "paused" || p.state === "partly") return el("small", {class: "alert"}, p.note + " ", p.connected ? go("Try again") : null);
  const n = p.conflicts.filter(c => c.when > Date.now() / 1000 - 7 * DAY).length;
  return el("small", {}, `Synced with ${p.drive}${p.last ? ", " + ago(p.last) : ""}. `, n ? el("button", {class: "mini", onclick: e => { e.preventDefault(); showConflicts(p); }}, `${count(n, "conflict")}, Mac version kept`) : null);
}
const ago = t => { const m = (Date.now() / 1000 - t) / 60; return m < 1.5 ? "just now" : m < 60 ? `${Math.round(m)} min ago` : m < 1440 ? count(Math.round(m / 60), "hour") + " ago" : date(t); };
function showConflicts(p) {
  dialog(el("h2", {}, "Changed in both places"), el("p", {}, `This Mac's version was kept. The other version is on the drive in Synced/_replaced/${p.name}, and goes to that drive's Trash after 30 days.`),
    el("ul", {}, p.conflicts.map(c => el("li", {}, el("span", {}, c.path || p.name), el("span", {class: "n"}, ago(c.when))))), el("div", {class: "end-row"}, el("button", {class: "primary", onclick: () => $("dlg").close()}, "Done")));
}

/* ---------- this Mac ---------- */
const chosen = () => items.filter(i => sel.has(i.id));
const recoverable = i => i.frees ?? i.size ?? 0;

const PICKS = {
  apps: [["Intel only", i => i.tags.includes("Intel only") && !i.tags.includes("Running")], ["Unused 6+ months", i => i.tags.includes("Unused 6+ months")]],
  models: [["Can go", i => i.verdict === "go"], ["Duplicates", i => i.tags.includes("Duplicate") && i.verdict !== "keep"]],
  projects: [["Important", i => i.important], ["Untouched 6+ months", i => i.tags.includes("Untouched 6+ months")]],
  files: [["Important", i => i.important], ["Installers", i => i.kind === "Installers"], ["Over 1 GB", i => i.size > GB && !i.locked]],
  rebuildable: [["Suggested", i => i.suggest]],
};

function drawBar() {
  const d = state.disk, picked = chosen(), parts = [];
  let known = 0;
  for (const c of ["apps", "projects", "files", "rebuildable", "models"]) {  // this order keeps neighbours easy to tell apart
    // Dependencies live inside projects, so count that space once.
    const list = items.filter(i => i.category === c && !(c === "rebuildable" && i.group === "Project dependencies"));
    const total = sum(list, recoverable), on = sum(list.filter(i => sel.has(i.id)), recoverable);
    known += total;
    parts.push(el("i", {style: `width:${total / d.total * 100}%;background:var(--${c})`, title: `${CATS[c]}: ${size(total)}`},
      el("u", {style: `width:${total ? on / total * 100 : 0}%`})));
  }
  parts.push(el("i", {class: "other", style: `width:${Math.max(0, d.total - d.free - known) / d.total * 100}%`, title: `macOS and everything else: ${size(Math.max(0, d.total - d.free - known))}`}));
  put("bar", parts);
  const gain = freed(picked);
  $("bar").setAttribute("aria-label", `${size(d.total - d.free)} used of ${size(d.total)}`);
  put("mac-free", el("b", {}, size(d.free) + " free"), ` of ${size(d.total)}`, gain ? el("b", {}, `, ${size(d.free + gain)} after this`) : "");
}

/** Space the selection would give back, without counting node_modules twice when its project is also picked. */
function freed(list) {
  const roots = list.filter(i => i.category === "projects").map(i => i.where + "/");
  return sum(list.filter(i => !(i.category === "rebuildable" && roots.some(r => i.where.startsWith(r)))), recoverable);
}

/* Everywhere, only here, both, or on a drive. */
let place = "all";
const WHERE = {all: "All", local: "Local", both: "Both", external: "External"};
function drawPlaces() {
  put("places", Object.entries(WHERE).map(([k, t]) => el("button", {role: "radio", "aria-checked": String(k === place), onclick: () => { place = k; only = null; remember({place}); $("items").scrollTop = 0; drawMac(); }}, t)));
}

/** The drives in one strip: name, room left, and anything waiting for one. */
function drawDrives() {
  if (!state.dests.length) return put("drives", el("div", {class: "setup"}, el("b", {}, "Where should things go?"), state.volumes.map((v, n) => el("button", {class: n ? "" : "primary", onclick: attempt(async () => { await api("/api/dest", {path: v.path}); })}, `${v.name}, ${size(v.free)} free`)),
    el("button", {onclick: attempt(async () => { await api("/api/dest", {}); })}, "Choose a folder"), state.volumes.length ? null : el("span", {class: "note"}, "Plug in a drive and it appears here.")));
  put("drives", state.dests.map(t => el("button", {class: "drive" + (t.connected ? "" : " off"), title: t.connected ? `Open ${t.path}` : "Not connected. Open to see what is on it", onclick: () => openSpace(t.id)}, el("i", {}), t.name, el("small", {}, t.connected ? `${size(t.free)} free${t.same ? ", same disk as your Mac" : ""}` : "not connected"))),
    el("button", {class: "quiet", onclick: attempt(async () => { await api("/api/dest", {}); })}, "Add a drive"),
    state.waiting.map(w => { const on = state.dests.find(x => x.id === w.dest)?.connected; return el("div", {class: "waiting"}, el("span", {}, `${count(w.count, "item")} waiting for ${w.name}`),
      el("button", {class: "quiet", onclick: attempt(() => api("/api/wait", {id: w.id}))}, "Forget"), on ? el("button", {class: "primary", disabled: !!active(), onclick: attempt(() => api("/api/wait", {id: w.id, start: true}))}, "Move now") : null); }));
}

function drawTabs() {
  put("tabs", Object.entries(CATS).map(([c, label]) => {
    const list = items.filter(i => i.category === c), n = list.filter(i => sel.has(i.id)).length;
    return el("button", {role: "tab", "aria-selected": String(c === cat), style: `--c:var(--${c})`, onclick: () => { cat = c; only = null; remember({cat}); $("items").scrollTop = 0; drawMac(); }},
      label, el("span", {class: "n"}, n ? `${n} picked` : size(sum(list, recoverable))));
  }));
}

let only = null;  // the quick pick being shown, if any
const onlyTest = () => PICKS[cat].find(([label]) => label === only)?.[1];

/* Apps are split into one tab per category, Projects and Files into one tab per folder, so only one short list shows at a time. */
const TABBED = ["apps", "projects", "files"];
const keyOf = i => i.category === "apps" ? i.genre || "No category stated" : i.group;
const groupNow = {};
function groupTabs() {
  const map = new Map();
  for (const i of items) if (i.category === cat) (map.get(keyOf(i)) || map.set(keyOf(i), []).get(keyOf(i))).push(i);
  return [...map].sort((a, b) => sum(b[1], recoverable) - sum(a[1], recoverable));
}
/** The folder tab being shown. "" means all of them. A search always looks through every folder. */
function groupShown() {
  if (!TABBED.includes(cat) || $("q").value.trim()) return "";
  const all = groupTabs().map(g => g[0]), now = groupNow[cat];
  return now === "" || all.includes(now) ? now : cat === "apps" ? "" : all[0] || "";
}
function setGroup(g) {
  groupNow[cat] = g; only = null;
  remember({groups: {...groupNow}});
}
function drawGroups() {
  const tabs = TABBED.includes(cat) ? groupTabs() : [], now = groupShown(), names = tabs.map(t => cat === "apps" ? t[0] : t[0].split("/").pop());
  $("groups").hidden = tabs.length < 2;
  const tab = (g, label, list) => {
    const n = list.filter(i => sel.has(i.id)).length;
    return el("button", {role: "tab", "aria-selected": String(g === now), title: g, onclick: () => { $("q").value = ""; setGroup(g); $("items").scrollTop = 0; drawMac(); }},
      label, el("span", {class: "n" + (n ? " has" : "")}, n ? `${n} picked` : size(sum(list, recoverable))));
  };
  const everything = tab("", "All", items.filter(i => i.category === cat));
  $("groups").setAttribute("aria-label", cat === "apps" ? "App categories" : "Folders");
  put("groups", cat === "apps" ? everything : null, tabs.map(([g, list], k) => tab(g, names.filter(n => n === names[k]).length > 1 ? g.split("/").slice(-2).join("/") : names[k], list)), cat === "apps" ? null : everything);
}

/** What the current folder tab and search leave in view, before any quick pick. */
function inScope() {
  const q = $("q").value.trim().toLowerCase(), g = groupShown();
  return items.filter(i => i.category === cat && (!g || keyOf(i) === g) && (!q || [i.name, i.where, i.maker, i.genre].join(" ").toLowerCase().includes(q)) && (place === "all" || place === homeOf(i.id)));
}

function visible() {
  const test = onlyTest(), by = $("sort").value;
  const list = inScope().filter(i => !test || (!i.locked && test(i)));
  const cmp = {size: (a, b) => (b.size || 0) - (a.size || 0), last: (a, b) => (a.last || Infinity) - (b.last || Infinity),
    name: (a, b) => a.name.localeCompare(b.name)}[by];
  return list.sort(cmp);
}

function tagEl(t) {
  const c = {"Can go": "cango", "Intel only": "intel", Keep: "keep"}[t] || "";
  return el("span", {class: "tag " + c}, t);
}

function toggle(set, ids, on) {
  for (const i of ids) on ? set.add(i) : set.delete(i);
}

function drawItems() {
  const list = visible(), groups = new Map(), busy = moving(), away = awayRows(busy), inside = insideRows();
  const by = cat === "apps" ? $("by").value : "group";
  $("by-l").hidden = cat !== "apps";
  for (const i of list) {
    const g = i[by] || {maker: "Company not stated", genre: "Category not stated"}[by] || "";
    (groups.get(g) || groups.set(g, []).get(g)).push(i);
  }
  const order = [...groups].sort((a, b) => sum(b[1], recoverable) - sum(a[1], recoverable));
  if (!list.length && !away.length && !inside.length) {
    return put("items", el("p", {class: "empty"}, state.scan.running ? "Still looking. Items appear here as they are found."
      : $("q").value ? "Nothing here matches that name." : only ? `Nothing left under ${only}. Click it again to see everything.` : place === "external" ? "Nothing of this kind is on a drive yet. Flip an item to External to move it." : place === "both" ? "Nothing of this kind is in both places yet. Flip an item to Both to keep a copy in step." : "Nothing found in this category."));
  }
  put("items", order.flatMap(([g, rows]) => {
    const free = rows.filter(i => !i.locked), all = free.length && free.every(i => sel.has(i.id));
    const box = el("input", {type: "checkbox", checked: !!all, "aria-label": `Pick all in ${g}`, onchange: e => { important = false; toggle(sel, free.map(i => i.id), e.target.checked); drawMac(); }});
    box.indeterminate = !all && free.some(i => sel.has(i.id));
    return [el("div", {class: "group"}, box, el("span", {}, g || "Other"), targetOf(g, rows), el("span", {class: "n"}, `${rows.length}, ${size(sum(rows, recoverable))}`)), ...rows.map(i => row(i, busy.get(i.id)))];
  }), away, inside);
}

/** Which drive a folder's things go to. With several drives it can be changed right here. */
function targetOf(g, rows) {
  const ds = new Set(rows.map(destOf)), d = [...ds][0];
  if (!d) return null;
  const folder = /^[~/]/.test(g) && rows[0].category !== "rebuildable";
  if (!folder || state.dests.length < 2) return rows[0].category === "rebuildable" ? null : el("span", {class: "goes"}, ds.size > 1 ? "Different drives" : `Drive: ${d.name}`);
  return el("label", {class: "goes"}, "Drive: ", el("select", {"aria-label": `Drive for ${g}`, onchange: attempt(async e => { await api("/api/route", {key: "folder:" + g, dest: e.target.value || null}); })},
    ds.size > 1 ? el("option", {value: d.id, selected: true}, "Different drives") : null, state.dests.map(t => el("option", {value: t.id, selected: ds.size === 1 && t === d}, t.name))));
}

/** Copies on drives, in the same list. By default only what is no longer on this Mac; under External every copy. */
function awayRows(busy) {
  if (place === "local" || only) return [];
  const q = $("q").value.trim().toLowerCase(), g = groupShown(), seen = new Set(), fits = a => a.category === cat && (!g || a.group === g) && (!q || (a.name + " " + a.where).toLowerCase().includes(q));
  const lost = pairs.filter(p => !p.onMac && fits(p)).map(p => el("div", {class: "row acts away"}, el("span", {}), el("span", {}, el("b", {}, p.name), pairNote(p), el("small", {}, p.where)), el("span", {}), el("span", {class: "do"}, placeSwitch(p.item, p.name, "external", busy.get(p.item)))));
  const list = place === "both" ? [] : archive.filter(a => fits(a) && !pairOf(a.item) && (place === "external" || !a.onMac) && (place === "external" || !seen.has(a.item) && seen.add(a.item)));
  if (!list.length) return lost;
  const ids = list.map(a => a.id), all = el("input", {type: "checkbox", checked: ids.every(i => rsel.has(i)), "aria-label": "Pick all on drives", onchange: e => { toggle(rsel, ids, e.target.checked); drawMac(); }});
  return [...lost, el("div", {class: "group"}, all, el("span", {}, "On a drive"), el("span", {class: "n"}, `${list.length}, ${size(sum(list, a => a.stored))}`)),
    ...list.map(a => el("label", {class: "row acts away" + (rsel.has(a.id) ? " on" : ""), "data-id": a.id, "data-set": "drive"}, box(a.id),
      el("span", {}, el("b", {}, a.name), el("span", {class: "tag arch"}, a.connected ? a.drive : `${a.drive}, not connected`), a.missing ? el("span", {class: "tag intel"}, "Missing from the drive") : a.bad ? el("span", {class: "tag intel"}, "Damaged") : null, el("small", {}, `From ${a.where}${a.onMac ? ". Also on this Mac" : ""}`)),
      el("span", {class: "end n"}, size(a.stored), el("small", {}, `${a.onMac ? "Copied" : "Moved"} ${date(a.created)}`)), el("span", {class: "do"}, a.onMac ? null : placeSwitch(a.item, a.name, "external", busy.get(a.item)), more())))];
}
const box = id => el("input", {type: "checkbox", checked: rsel.has(id), onchange: e => { toggle(rsel, [id], e.target.checked); drawMac(); }});
const more = () => el("button", {class: "more", "aria-label": "More actions", "aria-haspopup": "menu"}, "\u22ef");

/** Files found inside packed items while typing in the filter. */
function insideRows() {
  const q = $("q").value.trim().toLowerCase();
  if (place === "local" || hits?.q !== q || !hits.list.length) return [];
  return [el("div", {class: "group"}, el("span", {}, "Files inside things on a drive"), el("span", {class: "n"}, hits.list.length + (hits.list.length === 200 ? "+" : ""))),
    ...hits.list.map(h => el("label", {class: "row" + (rsel.has(h.id) ? " on" : "")}, box(h.id), el("span", {}, el("b", {}, h.path.split("/").pop()), el("small", {}, `${h.in}: ${h.path}`)), el("span", {class: "end n"}, size(h.bytes))))];
}

function row(i, busy) {
  const on = sel.has(i.id), when = i.last ? `${{apps: "Opened", models: "Read"}[i.category] || "Changed"} ${date(i.last)}` : "";
  const less = i.category === "models" && i.frees < i.size * .9;
  const pair = pairOf(i.id);
  return el("label", {class: "row acts" + (on ? " on" : "") + (i.locked ? " locked" : ""), "data-id": i.id, "data-set": "mac"},
    el("input", {type: "checkbox", checked: on, disabled: !!i.locked, onchange: e => {
      important = false; toggle(sel, [i.id], e.target.checked);
      e.target.closest(".row").classList.toggle("on", e.target.checked); drawBar(); drawTabs(); drawGroups(); drawFoot();
    }}),
    el("span", {}, el("b", {}, i.name), i.tags.map(tagEl), i.archived && !pair ? el("span", {class: "tag arch"}, `Copy on ${copyOf(i.id)?.drive || "a drive"}`) : "", i.two ? el("span", {class: "tag"}, "Keep two copies") : "",
      i.maker || i.genre ? el("small", {class: "about"}, [i.maker, i.genre].filter(Boolean).join(", ")) : "",
      i.why ? el("small", {}, i.why) : "", el("small", {}, [i.detail, i.category === "models" ? "" : i.where].filter(Boolean).join(", ")), pair ? pairNote(pair) : null),
    el("span", {class: "end n"}, size(i.size), el("small", {}, less ? `Frees ${size(i.frees)}` : when)),
    el("span", {class: "do"}, i.category !== "rebuildable" && !i.locked ? placeSwitch(i.id, i.name, "local", busy) : null,
      i.locked ? null : binButton(i, pair), i.locked ? null : more()));
}

function drawFoot() {
  const c = chosen(), a = archive.filter(x => rsel.has(x.id)), busy = !!active(), ready = a.length && a.every(x => x.connected && !x.missing);
  const canBin = c.length && c.every(i => i.canTrash || i.archived), onlyBin = c.length && c.every(i => i.category === "rebuildable");
  const one = state.device?.look, allApps = c.length && c.every(i => i.category === "apps");
  put("mac-foot", c.length || a.length ? [
    el("span", {class: "sum"}, el("b", {}, `${count(c.length + a.length, "item")}, ${size(sum(c, i => i.size) + sum(a, x => x.stored))}`), " ", el("button", {class: "quiet", onclick: () => { sel.clear(); rsel.clear(); important = false; drawMac(); }}, "Clear")),
    a.length ? el("button", {disabled: !a.every(x => x.connected) || busy || one, onclick: () => askForget(a)}, c.length ? `Delete ${count(a.length, "copy", "copies")}` : "Delete from drive") : null,
    a.length ? el("button", {class: c.length ? "" : "primary", disabled: !ready || busy || one, onclick: () => restore(a)}, c.length ? `Bring back ${a.length}` : "Bring back to this Mac") : null,
    c.length ? el("button", {disabled: !canBin || busy || one, class: onlyBin ? "primary" : "", title: canBin ? null : "Projects and files need a copy on a drive before they can go to the Trash", onclick: () => allApps ? askUninstall(c) : askTrash()}, allApps ? "Uninstall" : "Move to Trash") : null,
    c.length && !onlyBin ? el("button", {class: "primary", disabled: busy || one, onclick: askArchive}, "Move to drive") : null,
  ] : [
    el("span", {class: "sum"}, "Flip a switch to move one item, or tick several."),
    el("button", {onclick: pickImportant, disabled: !items.length}, "Pick everything important"),
  ]);
}

function pickImportant() {
  const list = items.filter(i => i.important && !i.archived && !i.locked && !pairOf(i.id));
  if (!list.length) return toast("Everything important already has a copy on a drive.", true);
  sel.clear(); toggle(sel, list.map(i => i.id), true); important = true; only = null;
  place = "all";
  for (const c of TABBED) groupNow[c] = "";
  if (!list.some(i => i.category === cat)) cat = list[0].category;
  drawMac();
}

function drawMac() {
  if (!state) return;
  drawBar(); drawDrives(); drawPlaces(); drawTabs(); drawGroups();
  $("picks").hidden = place === "external";
  const scope = inScope();
  put("picks", PICKS[cat].map(([label, test]) => {
    const list = scope.filter(i => !i.locked && test(i));
    const on = only === label;
    return el("button", {disabled: !list.length && !on, "aria-pressed": String(on), onclick: () => {
      only = on ? null : label;
      if (!on) {
        // Start from exactly what is shown, so nothing hidden in this view stays ticked.
        toggle(sel, scope.map(i => i.id), false);
        toggle(sel, list.map(i => i.id), true);
        important = label === "Important" && chosen().every(i => i.important);
      }
      $("items").scrollTop = 0;
      drawMac();
    }}, `${label} (${list.length})`);
  }));
  drawItems(); drawFoot();
}

/* ---------- dialogs ---------- */
function dialog(...kids) {
  put("dlg", kids);
  $("dlg").showModal();
}
const closeBtn = () => el("button", {onclick: () => $("dlg").close()}, "Cancel");
const listOf = (c, f) => el("ul", {}, c.slice(0, 200).map(i => el("li", {}, el("span", {}, i.name), el("span", {class: "n"}, size(f(i))))));
const radio = (name, value, on, title, text) => el("label", {}, el("input", {type: "radio", name, value, checked: on}), el("span", {}, title, el("small", {}, text)));
const check = (id, on, title, text) => el("label", {}, el("input", {type: "checkbox", id, checked: on}), el("span", {}, title, el("small", {}, text)));

function askArchive(one) {
  one = one?.id ? one : null;  // from one row's button, or everything ticked
  const all = one ? [one] : chosen(), c = all.filter(i => i.category !== "rebuildable" && !pairOf(i.id)), synced = all.filter(i => pairOf(i.id)).length;
  if (!state.dest) return toast("Choose a drive first, at the top of My stuff.");
  if (!c.length) return toast("These are kept in sync already. Use their switch to change that.");
  // Each item goes to the drive set for its folder or type, unless one is picked here.
  const split = new Map();
  for (const i of c) { const d = destOf(i); (split.get(d) || split.set(d, []).get(d)).push(i); }
  const picked = state.dests.find(t => t.id === askArchive.to), own = !picked && split.size > 1, to = picked || [...split.keys()][0];
  const off = own ? [...split.keys()].filter(d => !d.connected) : to.connected ? [] : [to];
  const keep = important && !one || ui.after === "keep";
  const n = count(c.length, "item"), has = k => c.some(i => i.category === k);
  dialog(el("h2", {}, own ? `Move ${n} to ${split.size} drives` : `Move ${n} to ${to.name}`),
    el("p", {}, `${size(sum(c, i => i.size))} before compression${!own && to.connected ? `, ${size(to.free)} free there` : ""}.`),
    own ? el("ul", {}, [...split].map(([d, l]) => el("li", {}, el("span", {}, `${count(l.length, "item")} to ${d.name}${d.connected ? "" : " (not connected)"}`), el("span", {class: "n"}, size(sum(l, i => i.size)))))) : null,
    state.dests.length > 1 ? el("label", {class: "to"}, "Move to", el("select", {onchange: e => { askArchive.to = e.target.value; $("dlg").close(); askArchive(one); }},
      el("option", {value: "", selected: !picked}, own ? "Each item's own drive" : `${[...split.keys()].map(d => d.name).join(", ")} (set in Settings)`),
      state.dests.map(t => el("option", {value: t.id, selected: t.id === picked?.id}, t.connected ? t.name : `${t.name} (not connected)`)))) : null,
    off.length ? el("p", {class: "warn"}, `${off.map(d => d.name).join(" and ")} ${off.length === 1 ? "is" : "are"} not connected. Those items will wait, and nothing of them moves until you plug it in and press Move now.`) : null,
    synced ? el("p", {class: "warn"}, `${count(synced, "synced item")} will be left as is.`) : null,
    all.length > c.length + synced ? el("p", {class: "warn"}, `${count(all.length - c.length - synced, "rebuildable item")} will be left out. Those can go to the Trash instead.`) : null,
    to.same ? el("p", {class: "warn"}, "This folder is on the same disk as your Mac. You only gain what compression saves, and it will not survive a disk failure. An external drive is better.") : null,
    listOf(c, i => i.size),
    el("fieldset", {}, el("legend", {}, "When a copy has been checked"),
      radio("after", "trash", !keep, "Move the original to the Trash", "Space comes back when you empty the Trash."),
      radio("after", "keep", keep, "Only copy it", "The original stays. Frees no space.")),
    el("fieldset", {}, el("legend", {}, "Packing"),
      el("label", {}, el("select", {id: "compress"}, el("option", {value: "auto", selected: ui.compress === "auto"}, "Compress apps and projects"), el("option", {value: "always", selected: ui.compress === "always"}, "Compress everything"), el("option", {value: "never", selected: ui.compress === "never"}, "Do not compress")),
        has("projects") || has("files") ? formatSelect("format", ui.format || "aar", true) : null),
      has("projects") ? check("skip", ui.skip ?? false, "Leave out node_modules and other rebuildable folders", "Much smaller and faster. After restoring you reinstall them.") : null,
      has("apps") ? check("settings", ui.settings ?? true, "Include app settings", "Copies each app's settings too. The originals stay on this Mac.") : null),
    el("div", {class: "end-row"}, closeBtn(), el("button", {class: "primary", onclick: attempt(async () => {
      const body = {dest: picked?.id || null, ids: c.map(i => i.id), after: document.querySelector("[name=after]:checked").value, compress: $("compress").value, format: $("format")?.value || "aar", newest: !!ui.newest,
        skipRebuildable: !!$("skip")?.checked, includeSettings: $("settings")?.checked ?? true};
      const choice = {compress: body.compress};
      if (!important) choice.after = body.after;
      if ($("format")) choice.format = body.format;
      if ($("skip")) choice.skip = body.skipRebuildable;
      if ($("settings")) choice.settings = body.includeSettings;
      remember(choice);
      $("dlg").close();
      const r = await api("/api/archive", body);
      askArchive.to = null;
      if (r.waiting) toast(`Saved. Some items will wait for ${off.map(d => d.name).join(" and ") || to.name}.`, true);
      if (!one) { sel.clear(); important = false; }
      drawMac();
    })}, own || to.connected ? `Move ${n}` : `Wait for ${to.name}`)));
}

/* One project, folder or file, straight from its row. */
function askCompress(i) {
  const mine = destOf(i), dest = mine?.connected, to = dest && ui.packTo === "attic" ? "attic" : "here";
  const note = el("small", {}, "Looking for node_modules and others"), skip = el("input", {type: "checkbox", checked: ui.packSkip ?? true, disabled: true}), go = el("button", {class: "primary", disabled: !!active()}, "Compress");
  const where = el("select", {"aria-label": "Save to"}, el("option", {value: "here", selected: to === "here"}, "Next to the original"), el("option", {value: "attic", selected: to === "attic", disabled: !dest}, dest ? mine.name : "Your drive (not connected)"));
  const remove = el("input", {type: "checkbox", checked: ui.packRemove ?? false});
  let out = 0;
  go.onclick = attempt(async () => {
    const choice = {packFormat: $("one-format").value, packTo: where.value, packRemove: remove.checked};
    if (out) choice.packSkip = skip.checked;
    remember(choice); $("dlg").close();
    await api("/api/pack", {id: i.id, format: choice.packFormat, to: where.value, skip: !skip.disabled && skip.checked, remove: remove.checked, newest: !!ui.newest});
  });
  dialog(el("h2", {}, `Compress ${i.name}`), el("p", {}, `${size(i.size)} before compression.`),
    el("fieldset", {}, el("label", {class: "pick"}, el("span", {}, "Format"), formatSelect("one-format", ui.packFormat || "zip", false)), el("label", {class: "pick"}, el("span", {}, "Save to"), where),
      el("label", {}, skip, el("span", {}, "Leave out node_modules and other rebuildable folders", note)),
      el("label", {}, remove, el("span", {}, "Move the original to the Trash", el("small", {}, "Only after the compressed copy has been checked.")))),
    el("div", {class: "end-row"}, closeBtn(), go));
  api("/api/look", {id: i.id}).then(r => {
    out = r.found.length; skip.disabled = !out; if (!out) skip.checked = false;
    note.textContent = out ? `Saves ${size(sum(r.found, f => f.size))}: ${r.found.map(f => f.count > 1 ? `${f.name} (${f.count})` : f.name).join(", ")}. You reinstall them after unpacking.` : "There are none in this one.";
  }).catch(e => { note.textContent = e.message; go.disabled = true; });
}

/* ---------- appearance and AI names ---------- */
function paint() {
  const t = ui?.theme || "system";
  document.documentElement.dataset.theme = t;
  window.webkit?.messageHandlers?.theme?.postMessage(t);  // the window's own title bar
}
const CLAUDE = {"claude:haiku": "Claude Haiku (online, fastest)", "claude:sonnet": "Claude Sonnet (online)", "claude:opus": "Claude Opus (online)"};
const aiName = m => CLAUDE[m] || m;
const aiOptions = () => [...state.ai.models.map(m => el("option", {value: m, selected: m === state.ai.model}, aiName(m))), el("option", {value: "rules", selected: !state.ai.model}, "No AI")];
const aiNote = () => CLAUDE[state.ai.model] ? "Uses your Claude Code sign-in and counts towards its limits. Tidy sends file names, dates, sizes and download sites to Anthropic. Photos sends a few small pictures, but never from collections marked private, NSFW or possibly NSFW."
  : state.ai.model ? "Runs on this Mac. Nothing is sent anywhere." : state.ai.models.length ? "" : "Start Ollama, or install Claude Code, to sort by meaning.";

const formatSelect = (id, now, apple, change) => el("select", {id, "aria-label": "File format", onchange: change || (() => {})},
  [apple ? ["aar", "Apple Archive (fastest)"] : null, ["zip", "Zip (opens anywhere)"], ["tar.gz", "Tar (.tar.gz)"]].filter(Boolean).map(([value, t]) => el("option", {value, selected: value === now}, t)));

/* ---------- settings ---------- */
const routePick = (key, again) => el("select", {"aria-label": `Target for ${key.replace("folder:", "")}`, onchange: e => { const dest = e.target.value || null; again(() => api("/api/route", {key, dest}))(); }},
  el("option", {value: "", selected: !state.routes[key]}, key.startsWith("folder:") ? "Remove this rule" : `Preferred${state.dest ? ` (${state.dest.name})` : ""}`),
  state.dests.map(t => el("option", {value: t.id, selected: state.routes[key] === t.id}, t.connected ? t.name : `${t.name} (not connected)`)));
let advanced = false;
function drawPrefs() {
  const d = state.dest, set = k => e => remember({[k]: e.target.type === "checkbox" ? e.target.checked : e.target.value});
  const pickOne = (label, k, now, options) => el("label", {class: "pair"}, el("span", {}, label), el("select", {onchange: set(k)}, options.map(([v, t]) => el("option", {value: v, selected: v === now}, t))));
  const tick = (k, now, title, text) => el("label", {}, el("input", {type: "checkbox", checked: now, onchange: set(k)}), el("span", {}, title, el("small", {}, text)));
  const names = ui.rebuild || state.rebuildable;
  const again = fn => attempt(async () => { await fn(); state = await api("/api/state"); drawPrefs(); });
  const top = $("prefs").querySelector(".body")?.scrollTop || 0;
  put("prefs", el("div", {class: "body"}, el("h2", {}, "Settings"),
    el("section", {}, el("h3", {}, "Target drives and folders"), el("p", {}, "Where your things go. Add as many as you like; they do not all have to be connected. The ticked one is used unless you pick another."),
      state.dests.map(t => el("div", {class: "pair"}, el("label", {style: "flex:1"}, el("input", {type: "radio", name: "dest", checked: t.id === d?.id, onchange: again(() => api("/api/dest", {use: t.id}))}),
        el("span", {}, t.name, el("small", {}, t.connected ? `${t.path}, ${size(t.free)} free` : "Not connected"))), el("button", {class: "quiet", onclick: () => { $("prefs").close(); openSpace(t.id, "home"); }}, "Open"), el("button", {class: "quiet", onclick: again(() => api("/api/dest", {drop: t.id}))}, "Remove"))),
      el("div", {class: "pair"}, el("button", {class: state.dests.length ? "" : "primary", onclick: again(() => api("/api/dest", {}))}, state.dests.length ? "Add another" : "Choose a drive or folder"),
        d?.connected ? el("button", {"data-mac": "", onclick: attempt(() => api("/api/reveal", {dest: true}))}, "Show in Finder") : null)),
    state.dests.length ? el("section", {}, el("h3", {}, "Which drive for what"), el("p", {}, "Give a type or a folder its own target. A folder's choice wins over its type's. Everything else goes to the ticked target above."),
      Object.entries({apps: "Apps", models: "AI models", projects: "Projects", files: "Files", home: "Home folder"}).map(([k, t]) => el("label", {class: "pair"}, el("span", {}, t), routePick(k, again))),
      Object.keys(state.routes).filter(k => k.startsWith("folder:")).sort().map(k => el("div", {class: "pair"}, el("span", {}, k.slice(7)), routePick(k, again))),
      el("button", {onclick: again(() => api("/api/route", {folder: true, dest: d?.id || state.dests[0].id}))}, "Add a folder")) : null,
    devicesSection(),
    el("section", {}, el("h3", {}, "Appearance"), el("div", {class: "seg", role: "radiogroup", "aria-label": "Appearance"}, [["system", "Match my Mac"], ["light", "Light"], ["dark", "Dark"]].map(([v, t]) =>
      el("button", {role: "radio", "aria-checked": String((ui.theme || "system") === v), onclick: () => { remember({theme: v}); paint(); drawPrefs(); }}, t))),
      state.device ? null : tick("stay", ui.stay ?? true, "Stay in the menu bar when the window is closed", "Keeps syncing, and keeps your other devices connected.")),
    el("details", {open: advanced, ontoggle: e => { advanced = e.target.open; }}, el("summary", {}, "More options"),
    el("section", {}, el("h3", {}, "Moving to a drive"), el("p", {}, "What the box starts with. You can still change it each time."),
      pickOne("Original, once its copy is checked", "after", ui.after || "trash", [["trash", "Move to the Trash"], ["keep", "Leave on this Mac"]]),
      pickOne("Compression", "compress", ui.compress || "auto", [["auto", "Apps and projects"], ["always", "Everything"], ["never", "None"]]),
      el("label", {class: "pair"}, el("span", {}, "Format for projects and folders"), formatSelect("pref-format", ui.format || "aar", true, set("format"))),
      tick("skip", ui.skip ?? false, "Leave out rebuildable folders", "Projects are stored without node_modules and the others ticked below."),
      tick("newest", ui.newest ?? false, "Keep only the newest copy", "Moving something again sends its older copy to the drive's Trash."),
      tick("settings", ui.settings ?? true, "Include app settings", "Each app's settings are stored with it.")),
    el("section", {}, el("h3", {}, "Rebuildable folders"), el("p", {}, "Left out or removed when you ask for it. A folder that only shares one of these names is kept."),
      el("div", {class: "checks"}, state.rebuildable.map(n => el("label", {}, el("input", {type: "checkbox", checked: names.includes(n), onchange: e => {
        const now = ui.rebuild || state.rebuildable;
        remember({rebuild: state.rebuildable.filter(x => x === n ? e.target.checked : now.includes(x))});
        look = null;
      }}), n)))),
    el("section", {}, el("h3", {}, "Project folders"), el("p", {}, "Desktop, Sites, Projects, Developer and Code are always checked. Press Scan again after adding one."),
      state.roots.map(r => el("div", {class: "pair"}, el("span", {}, r), el("button", {onclick: again(() => api("/api/roots", {remove: r}))}, "Remove"))),
      el("button", {onclick: again(() => api("/api/roots", {}))}, "Add a folder")),
    el("section", {}, el("h3", {}, "AI"), el("p", {}, aiNote()),
      el("label", {class: "pair"}, el("span", {}, "Tidy and Photos use"), el("select", {onchange: e => { const model = e.target.value; again(() => api("/api/model", {model}))(); }}, aiOptions()))),
      state.device ? null : el("section", {}, el("h3", {}, "Access to your files"), el("p", {}, "For a complete scan, turn on Attic under Full Disk Access."), el("button", {onclick: attempt(() => api("/api/access", {}))}, "Open System Settings")))),
    el("div", {class: "end-row"}, el("button", {class: "primary", onclick: () => $("prefs").close()}, "Done")));
  $("prefs").querySelector(".body").scrollTop = top;
}
$("open-settings").onclick = () => { if (!ui) return; drawPrefs(); $("prefs").showModal(); loadDevices(); };
$("prefs").addEventListener("close", () => { drawMac(); if (view === "pack") openPack(); });

/* ---------- pack a folder ---------- */
let look = null, looking = false;
async function lookAt(path, quiet) {
  looking = true; drawPack();
  try {
    const r = await api("/api/look", path ? {path} : {});
    if (r.path) { look = r; remember({packFolder: r.path}); }
  } catch (e) { if (path) { look = null; remember({packFolder: ""}); } if (!quiet) toast(e.message); }
  looking = false; drawPack();
}
function openPack() { !look && ui?.packFolder ? lookAt(ui.packFolder, true) : drawPack(); }

function drawPack() {
  if (!state || !ui) return;
  if (looking || !look) {
    return put("pack-body", looking ? el("p", {class: "note"}, "Looking through the folder") : el("div", {class: "go"}, el("button", {class: "primary big", onclick: () => lookAt()}, "Choose a folder")));
  }
  const busy = !!active(), extra = sum(look.found, f => f.size), out = look.found.length, dest = state.dest?.connected;
  const to = dest && ui.packTo === "attic" ? "attic" : "here", skip = !!out && (ui.packSkip ?? true), remove = ui.packRemove ?? false;
  const set = k => e => { remember({[k]: e.target.type === "checkbox" ? e.target.checked : e.target.value}); drawPack(); };
  const body = {path: look.path};
  put("pack-body",
    el("div", {class: "picked"}, el("span", {}, el("b", {}, look.path), el("small", {}, size(look.size) + (out ? `, of which ${size(extra)} can be rebuilt: ${look.found.map(f => f.count > 1 ? `${f.name} (${f.count})` : f.name).join(", ")}` : ". Nothing rebuildable inside."))),
      el("button", {disabled: busy, onclick: () => lookAt()}, "Change")),
    el("fieldset", {},
      el("label", {class: "line"}, el("span", {}, "Format"), formatSelect("pack-format", ui.packFormat || "zip", false, set("packFormat"))),
      el("label", {class: "line"}, el("span", {}, "Save to"), el("select", {onchange: set("packTo")}, el("option", {value: "here", selected: to === "here"}, "Next to the folder"),
        el("option", {value: "attic", selected: to === "attic", disabled: !dest}, dest ? `Target folder (${state.dest.name})` : "Target folder (set it in Settings)"))),
      el("label", {}, el("input", {type: "checkbox", checked: skip, disabled: !out, onchange: set("packSkip")}), el("span", {}, "Leave out rebuildable folders", el("small", {}, out ? `Saves ${size(extra)}. You reinstall them after unpacking.` : "There are none in this folder."))),
      el("label", {}, el("input", {type: "checkbox", checked: remove, onchange: set("packRemove")}), el("span", {}, "Move the original folder to the Trash", el("small", {}, "Only after the packed copy has been checked.")))),
    el("div", {class: "go"},
      el("button", {class: "primary big", disabled: busy, onclick: attempt(async () => {
        await api("/api/pack", {...body, format: ui.packFormat || "zip", to, skip, remove, newest: !!ui.newest}); packing = true;
      })}, `Pack ${look.path.split("/").pop()}`),
      out ? el("button", {disabled: busy, onclick: () => askClear(body, extra)}, "Only remove rebuildable folders") : null));
}
let packing = false;
function askClear(body, extra) {
  dialog(el("h2", {}, "Remove rebuildable folders"),
    el("p", {}, `Moves these out of ${look.path} and into the Trash. The rest of the folder stays as it is.`),
    el("ul", {}, look.found.map(f => el("li", {}, el("span", {}, f.count > 1 ? `${f.name} (${f.count})` : f.name), el("span", {class: "n"}, size(f.size))))),
    el("div", {class: "end-row"}, closeBtn(), el("button", {class: "primary", onclick: attempt(async () => { $("dlg").close(); await api("/api/clear", body); packing = true; })}, `Remove ${size(extra)}`)));
}

/** The button on each row. Projects and files only get it once there is a copy on a drive. */
function binButton(i, pair) {
  if (pair || state.device?.look || !(i.canTrash || i.archived)) return null;
  const app = i.category === "apps";
  return el("button", {class: "toss", disabled: !!active(), "aria-label": `${app ? "Uninstall" : "Move to Trash:"} ${i.name}`, onclick: () => app ? askUninstall([i]) : askTrash([i])}, app ? "Uninstall" : "Trash");
}

const askUninstall = attempt(async c => {
  dialog(el("h2", {}, `Uninstall ${c.length === 1 ? c[0].name : count(c.length, "app")}`), el("p", {}, "Looking for the files it keeps in your Library\u2026"), el("div", {class: "end-row"}, closeBtn()));
  const waiting = $("dlg").firstChild, {apps} = await api("/api/uninstall?ids=" + c.map(i => i.id).join(","));
  if (!$("dlg").open || $("dlg").firstChild !== waiting) return;  // closed meanwhile
  const off = new Set(apps.flatMap(a => a.files.filter(f => f.documents).map(f => f.path))), every = apps.flatMap(a => a.files), run = apps.filter(a => a.running);
  const total = () => sum(apps, a => a.size) + sum(every.filter(f => !off.has(f.path)), f => f.size);
  const line = el("p", {}), all = el("input", {type: "checkbox", onchange: e => { every.forEach(f => e.target.checked ? off.delete(f.path) : off.add(f.path)); draw(); }}), list = el("ul", {class: "left"});
  const draw = () => {
    all.checked = !off.size; all.indeterminate = off.size > 0 && off.size < every.length;
    line.textContent = `Everything ticked goes to the Trash, ${size(total())} in all. You can undo it until you empty the Trash.`;
    list.replaceChildren(...apps.flatMap(a => [el("li", {class: "app"}, el("b", {}, a.name), el("span", {class: "n"}, size(a.size))),
      ...a.files.map(f => el("li", {}, el("label", {}, el("input", {type: "checkbox", checked: !off.has(f.path), onchange: e => { e.target.checked ? off.delete(f.path) : off.add(f.path); draw(); }}),
        el("span", {}, f.kind, el("small", {}, f.where), f.documents ? el("small", {class: "alert"}, "Has documents in it, so it stays unless you tick it") : null)), el("span", {class: "n"}, size(f.size))))]));
  };
  draw();
  const own = apps.filter(a => a.own), system = apps.flatMap(a => a.system);
  dialog(el("h2", {}, `Uninstall ${c.length === 1 ? c[0].name : count(c.length, "app")}`), line,
    run.length ? el("p", {class: "warn"}, `${run.map(a => a.name).join(", ")} ${run.length === 1 ? "is" : "are"} running. Quit ${run.length === 1 ? "it" : "them"} first.`) : null,
    own.map(a => el("p", {class: "warn"}, `${a.name} comes with its own uninstaller, \u201c${a.own}\u201d. Use that instead if you can, because it also removes parts outside the Library.`)),
    every.length ? el("label", {class: "left-all"}, all, "Also remove settings, caches and data") : el("p", {}, "Nothing of it was found in your Library."), list,
    system.length ? el("p", {class: "note"}, `These need an administrator, so Attic leaves them: ${system.join(", ")}`) : null,
    el("div", {class: "end-row"}, closeBtn(), el("button", {class: "primary", disabled: run.length > 0, onclick: attempt(async () => {
      $("dlg").close();
      await api("/api/uninstall", {ids: c.map(i => i.id), files: every.filter(f => !off.has(f.path)).map(f => f.path)});
      c.forEach(i => sel.delete(i.id)); drawMac();
    })}, "Uninstall")));
});

function askTrash(only) {
  const c = Array.isArray(only) ? only : chosen(), n = count(c.length, "item"), lone = c.filter(i => !i.archived && i.category !== "rebuildable").length;
  dialog(el("h2", {}, `Move ${n} to the Trash`),
    el("p", {}, `Frees about ${size(freed(c))} once you empty the Trash. Until then you can put things back.`),
    lone ? el("p", {class: "warn"}, `${count(lone, "of these has", "of these have")} no copy on a drive. You would need to download or install again.`) : null,
    listOf(c, recoverable),
    el("div", {class: "end-row"}, closeBtn(), el("button", {class: "primary", onclick: attempt(async () => {
      $("dlg").close();
      await api("/api/trash", {ids: c.map(i => i.id)});
      c.forEach(i => sel.delete(i.id)); drawMac();
    })}, "Move to Trash")));
}

function askForget(c) {
  const only = c.filter(a => !a.onMac);
  dialog(el("h2", {}, `Remove ${count(c.length, "item")} from ${c[0].drive}`),
    el("p", {}, "The copies move to that drive's Trash."), c.some(a => a.adopted) ? el("p", {class: "warn"}, "Some of these were on the drive before Attic. To keep the files and only forget them here, choose Take off the list instead.") : null,
    only.length ? el("p", {class: "warn"}, `${only.length === 1 ? only[0].name + " is" : only.length + " of these are"} no longer on this Mac. This may be the only copy.`) : null,
    listOf(c, a => a.stored),
    el("div", {class: "end-row"}, closeBtn(), el("button", {class: "primary", onclick: attempt(async () => {
      $("dlg").close();
      await api("/api/forget", {ids: c.map(a => a.id)});
      rsel.clear();
    })}, "Remove")));
}

const restore = attempt(async c => { await api("/api/restore", {ids: c.map(a => a.id)}); rsel.clear(); drawMac(); });

/* ---------- running work ---------- */
const active = () => state?.jobs.find(j => j.state !== "done" && j.kind !== "plan" && !j.quiet);
const DONE = {archive: "Moved to the drive", uninstall: "Uninstalled", clean: "Cleaned up", verify: "Checked and fine", transfer: "Put on the other drive", retire: "Moved to the other drive", free: "Moved to the drive's Trash", adopt: "Added to the list", takeout: "Taken out", merge: "Merged", auto: "Organised", sync: "Synced", restore: "Brought back", trash: "Moved to the Trash", forget: "Deleted from the drive", sort: "Photos sorted", unsort: "Photos put back", dupes: "Duplicates moved to the Trash", sims: "Simulators removed", home: "Moved to the Trash", pack: "Packed", clear: "Rebuildable folders moved to the Trash"};

function drawJob() {
  const ended = [...state.jobs].reverse().filter(x => x.state === "done" && x.kind !== "plan" && !x.quiet && !dismissed.has(x.id));
  const j = active() || ended.find(x => x.errors.length) || ended[0];  // a problem is never hidden behind a later success
  $("job").hidden = !j || view === "photos" && j.state === "done" && !j.errors.length;  // good news does not take room from the pictures
  if (!j) return;
  const done = j.state === "done";
  put("job", el("div", {class: "top"},
    el("div", {}, done ? el("b", {}, j.done ? `${DONE[j.kind]}: ${count(j.done, "item")}` : j.errors.length && j.errors.every(e => e.text.startsWith("Stopped")) ? "Stopped" : j.errors.length ? "Finished with a problem" : "Nothing was changed") : el("b", {}, `${j.label}: ${j.current}`),
      el("small", {}, done ? (j.kind === "pack" && j.result ? `${j.result.label}, ${size(j.result.after)} from ${size(j.result.before)}. ` : j.kind === "takeout" && j.result ? `${j.result.label}. ` : j.kind === "free" && j.done ? "The space is free once you empty the Trash with the drive connected. " : "") + (j.freed ? `Empty the Trash to get about ${size(j.freed)} back.` : "") : `${j.stage}. Item ${j.index + 1} of ${j.total}.`)),
    done && ["pack", "takeout"].includes(j.kind) && j.result ? el("button", {"data-mac": "", onclick: attempt(() => api("/api/reveal", {job: j.id}))}, "Show in Finder") : null,
    done && j.undo && !state.device?.look ? el("button", {class: "undo", onclick: attempt(async () => { const r = await api("/api/putback", {job: j.id}); dismissed.add(j.id); toast(`${count(r.back, "item")} put back.${r.left.length ? " Not put back: " + r.left.join("; ") + "." : ""}${j.kind === "archive" ? " The copy on the drive stays." : ""}`, true); })}, "Undo") : null,
    done && j.freed ? el("button", {"data-mac": "", onclick: attempt(() => api("/api/reveal", {trash: true}))}, "Open Trash") : null,
    done ? el("button", {onclick: () => { dismissed.add(j.id); drawJob(); }}, "Close") : el("button", {onclick: attempt(() => api("/api/cancel", {id: j.id}))}, "Stop")),
    done ? null : el("div", {class: "track" + (j.kind === "restore" ? " back" : ""), role: "progressbar", "aria-valuenow": Math.round(j.progress * 100), "aria-valuemin": "0", "aria-valuemax": "100"}, el("i", {style: `width:${j.progress * 100}%`})),
    j.errors.length ? el("ul", {}, j.errors.map(e => el("li", {}, el("b", {}, e.name + ". "), e.text))) : null);
}

/* ---------- tidy ---------- */
const placeName = f => state.places.find(p => p[1] === f)?.[0] || f.split("/").pop();
const short = () => placeName(folder);
function drawTidy() {
  const base = ["~/Downloads", "~/Desktop", "~/Documents", ...state.places.filter(p => p[1].startsWith("~/Library/")).map(p => p[1])], busy = !!waiting;
  put("tidy-folders", [...new Set([...base, ...(ui.folders || []), folder])].map(f => el("button", {role: "radio", "aria-checked": String(f === folder), disabled: busy, onclick: () => { folder = f; remember({folder}); plan = null; put("tidy-out"); drawTidy(); }}, placeName(f))),
    el("button", {disabled: busy, onclick: () => startTidy(false, true)}, "Another folder"));
  $("tidy-go").textContent = busy ? "Sorting" : `Tidy ${short()}`;
  $("tidy-go").disabled = $("tidy-preview").disabled = busy;
  const ai = state.ai, s = $("ai");
  if (document.activeElement !== s) {
    s.replaceChildren(...aiOptions());
    s.value = ai.model || "rules";
  }
  $("ai-note").textContent = aiNote();
  put("tidy-log", state.tidy.length ? [el("h2", {}, "Recent"), ...state.tidy.map(t => el("div", {}, el("span", {}, `${t.label}, ${count(t.count, "file")}, ${date(t.when)}`),
    el("button", {onclick: () => undo(t.id)}, "Undo")))] : []);
}
const undo = attempt(async id => {
  const r = await api("/api/tidy/undo", {id});
  put("tidy-out");
  toast(r.left ? `${r.back} files put back. ${r.left} had been moved or renamed since, so they stayed.` : `${count(r.back, "file")} put back where they were.`, true);
});

const startTidy = attempt(async (now, pick) => {
  const r = await api("/api/tidy/plan", pick ? {} : {folder});
  if (!r.job) return;
  plan = null; waiting = {id: r.job, now};
  put("tidy-out", el("div", {class: "result"}, el("p", {id: "tidy-stage"}, "Reading file names")));
  drawTidy();
});

const applyPlan = attempt(async () => {
  const r = await api("/api/tidy/apply", {folder: plan.folder, moves: plan.moves.map(m => ({name: m.name, to: m.to}))});
  const note = plan.note;
  plan = null;
  put("tidy-out", el("div", {class: "result"}, el("p", {}, el("b", {}, `${count(r.moved, "file")} put away in ${count(r.folders, "folder")}.`), note ? " " + note : "", r.failed ? ` ${r.failed} could not be moved.` : ""),
    r.id ? el("button", {onclick: () => undo(r.id)}, "Undo") : null));
});

function drawPlan() {
  if (!plan.moves.length) return put("tidy-out", el("div", {class: "result"}, el("p", {}, `${plan.label} is already tidy. There are no loose files to put away.`)));
  const bins = new Map();
  for (const m of plan.moves) (bins.get(m.to) || bins.set(m.to, []).get(m.to)).push(m);
  const options = [...new Set([...plan.existing, ...bins.keys()])].sort();
  put("tidy-out", el("div", {class: "result"}, el("p", {}, el("b", {}, `${count(plan.moves.length, "file")} into ${count(bins.size, "folder")}.`), " Nothing has moved yet. ", plan.note),
    el("button", {class: "primary", onclick: applyPlan}, `Move ${count(plan.moves.length, "file")}`)),
    ...[...bins].map(([to, ms]) => el("section", {class: "bin"}, el("h2", {}, to, plan.existing.includes(to) ? "" : el("span", {class: "tag"}, "New folder")),
      ms.map(m => el("div", {}, el("span", {}, m.name), el("span", {class: "n"}, size(m.size)),
        el("select", {"aria-label": `Folder for ${m.name}`, onchange: e => { if (e.target.value === "\0") plan.moves.splice(plan.moves.indexOf(m), 1); else m.to = e.target.value; drawPlan(); }},
          options.map(o => el("option", {value: o, selected: o === m.to}, o)), el("option", {value: "\0"}, "Leave it here")))))));
}

function checkPlan() {
  if (!waiting) return;
  const j = state.jobs.find(x => x.id === waiting.id);
  if (j && j.state !== "done") { if ($("tidy-stage")) $("tidy-stage").textContent = j.stage; return; }
  const now = waiting.now;
  waiting = null;
  if (!j || !j.result) { put("tidy-out"); toast(j?.errors[0]?.text || "Sorting stopped."); return; }
  plan = j.result; folder = plan.label;
  remember({folder, folders: [...new Set([folder, ...(ui.folders || [])])].filter(f => !["~/Downloads", "~/Desktop", "~/Documents"].includes(f)).slice(0, 6)});
  now && plan.moves.length ? applyPlan() : drawPlan();
}

/* ---------- checklist ---------- */
const STATUS = {all: "All", mac: "Local", both: "Both", archived: "External", gone: "Gone, no copy"};
async function loadList() { listRows = (await api("/api/checklist")).rows; drawList(); }
function drawList() {
  const q = $("lq").value.trim().toLowerCase();
  put("lstatus", Object.entries(STATUS).map(([k, v]) => el("button", {"aria-pressed": String(k === listStatus), onclick: () => { listStatus = k; drawList(); }},
    `${v} (${k === "all" ? listRows.length : listRows.filter(r => r.status === k).length})`)));
  const busy = moving(), here = new Set(items.map(i => i.id));
  const rows = listRows.filter(r => (listStatus === "all" || r.status === listStatus) && (!q || (r.name + " " + r.where).toLowerCase().includes(q))).sort((a, b) => (b.size || 0) - (a.size || 0));
  put("rows", rows.length ? el("table", {}, el("thead", {}, el("tr", {}, el("th", {}, "Item"), el("th", {}, "Category"), el("th", {}, "Where"), el("th", {class: "n"}, "Size"))),
    el("tbody", {}, rows.slice(0, 600).map(r => el("tr", {}, el("td", {}, r.name, el("small", {}, r.where)), el("td", {class: "n", style: "text-align:left"}, CATS[r.category] || r.category),
      el("td", {class: "n", style: "text-align:left"}, r.category !== "rebuildable" && (r.status === "archived" || here.has(r.id)) ? placeSwitch(r.id, r.name, r.status === "archived" ? "external" : "local", busy.get(r.id)) : STATUS[r.status],
        r.archived ? el("small", {}, `${r.status === "both" ? "Also on " : "On "}${r.drive}, ${date(r.archived)}`) : ""), el("td", {class: "n"}, size(r.size))))))
    : el("p", {class: "empty"}, listRows.length ? "Nothing matches." : "The checklist fills in after the first scan finishes."),
    rows.length > 600 ? el("p", {class: "empty"}, `Showing the largest 600 of ${rows.length}. The CSV has all of them.`) : null);
}

/* ---------- keeping up to date ---------- */
async function load(force) {
  const d = await api("/api/items");
  items = d.items; archive = d.archive; pairs = d.pairs; care = d.care; version = d.version;
  const ids = new Set(items.map(i => i.id)), a = new Set(archive.map(x => x.id));
  for (const i of sel) if (!ids.has(i)) sel.delete(i);
  for (const i of rsel) if (!a.has(i)) rsel.delete(i);
  drawMac();
  if (view === "clean") openEasy();
  if (view === "drive") await loadDrive();
  if (view === "home") openHome();
  if (view === "list") await loadList();
  if (view === "history") await openHistory();
  if (view === "gone") await openGone();
  if (view === "cleaner") await openCleaner();
}
let lastMoving = "[]", polling = false, again = false, timer, last = "";
async function poll() {
  if (polling) { again = true; return; }
  polling = true;
  clearTimeout(timer);
  try {
    const before = state;
    state = await api("/api/state");
    $("scan").textContent = state.scan.running ? state.scan.step : state.scan.errors[0] || (state.scan.finished ? `Scanned ${date(state.scan.finished)}` : "");
    $("rescan").disabled = state.scan.running;
    if (!ui) { recall(state.ui); firstRun(); }
    const drive = JSON.stringify([state.dest?.id, state.dests.map(t => t.connected), state.waiting.length, state.volumes.map(v => v.path), !!active()]);
    if (!before || state.version !== version || drive !== last) await load();
    last = drive;
    const now = JSON.stringify([...moving()]);
    if (now !== lastMoving) { lastMoving = now; drawItems(); if (view === "list") drawList(); }
    drawSpace(); drawJob(); checkPlan(); checkMerge(); checkAuto(); offerWaiting();
    if (view === "tidy") drawTidy();
    if (packing && !active()) { packing = false; look = null; lookAt(ui.packFolder, true); }
  } catch (e) {
    $("scan").textContent = e.message;
  }
  polling = false;
  const busy = state && (state.scan.running || state.jobs.some(j => j.state !== "done"));
  timer = setTimeout(poll, again ? 50 : busy ? 900 : 4000);
  again = false;
}

const PLACES = {home: [["home", "Overview"], ["history", "What you have done"], ["gone", "Deleted files"], ["list", "Checklist"]], stuff: [["move", "My stuff"]], clean: [["clean", "Safe to remove"], ["cleaner", "Home folder"], ["sims", "Simulators"]],
  organise: [["auto", "Auto"], ["photos", "Photos"], ["tidy", "Tidy a folder"], ["merge", "Merge folders"], ["pack", "Pack a folder"]]};
const VIEWS = Object.values(PLACES).flat().map(p => p[0]), lastIn = {}, NAV = {home: "Home", stuff: "My stuff", clean: "Clean up", organise: "Organise"};
function show(v) {
  view = v;
  for (const m of [...VIEWS, "drive"]) $(m).hidden = m !== v;
  document.querySelectorAll("[data-place]").forEach(b => { b.textContent = v === "drive" && b.dataset.place === "stuff" ? "On this drive" : NAV[b.dataset.place]; });
  if (v === "drive") {
    $("sub").hidden = true;
    document.querySelectorAll("[data-place]").forEach(b => b.dataset.place === part ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current"));
    return drawSpace();
  }
  space = null; drawSpace();
  const [group, subs] = Object.entries(PLACES).find(([, l]) => l.some(p => p[0] === v));
  lastIn[group] = v;
  document.querySelectorAll("[data-place]").forEach(b => b.dataset.place === group ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current"));
  $("sub").hidden = subs.length < 2;
  put("sub", subs.map(([k, t]) => el("button", {role: "tab", "aria-selected": String(k === v), "data-view": k, onclick: () => go(k)}, t)));
  if (v === "clean") openEasy();
  if (v === "tidy" && state) drawTidy();
  if (v === "pack") openPack();
  if (v === "merge") drawMerge();
  if (v === "auto") drawAuto();
  if (v === "home" && state) openHome();
  if (v === "photos") openPhotos();
  if (v === "sims") openSims();
  if (v === "cleaner") openCleaner();
  if (v === "history") openHistory();
  if (v === "gone") openGone();
  if (v === "list") loadList().catch(e => toast(e.message));
}
const go = v => { show(v); remember({view: v}); };
document.querySelectorAll("[data-place]").forEach(b => b.onclick = () => space ? openSpace(space, b.dataset.place) : go(view !== PLACES[b.dataset.place][0][0] && lastIn[b.dataset.place] === view ? PLACES[b.dataset.place][0][0] : lastIn[b.dataset.place] || PLACES[b.dataset.place][0][0]));
$("rescan").onclick = attempt(() => api("/api/scan", {}));
let searchTimer;
$("q").oninput = () => {
  drawMac();
  clearTimeout(searchTimer);
  const q = $("q").value.trim().toLowerCase();
  if (q.length > 1 && archive.length) searchTimer = setTimeout(async () => { try { hits = {q, list: (await api("/api/search?q=" + encodeURIComponent(q))).hits}; drawItems(); } catch { /* the item list still works */ } }, 250);
};
$("by").onchange = () => { remember({by: $("by").value}); $("items").scrollTop = 0; drawItems(); };
$("sort").onchange = () => { remember({sort: $("sort").value}); drawItems(); };
$("lq").oninput = drawList;
$("tidy-go").onclick = () => startTidy(true);
$("tidy-preview").onclick = () => startTidy(false);
$("ai").onchange = attempt(async e => { await api("/api/model", {model: e.target.value}); });
window.addEventListener("load", poll);
