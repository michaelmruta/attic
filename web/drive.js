"use strict";
/* Your Mac and every drive are places you switch between. This is the page of a drive. */
let space = null, part = "home", dv = null, dvTimer, dvSlice = "projects", dq = "", dcat = "all", dflag = "", freeRows = null, freeOff = new Set(), looseOn = new Map();
const ro = () => !!state.device?.look;
const driveNow = () => state.dests.find(d => d.id === space);

/* ---------- the switcher ---------- */
function drawSpace() {
  if (!state) return;
  const d = driveNow();
  if (space && !d) return go("home");
  put("space", el("i", {class: d ? d.connected ? "on" : "off" : "mac"}), el("span", {}, d ? d.name : "This Mac"), el("i", {class: "chev"}));
}
function closeSpaces(back) { if ($("spaces").hidden) return; $("spaces").hidden = true; $("space").setAttribute("aria-expanded", "false"); if (back) $("space").focus(); }
$("space").onclick = e => {
  e.stopPropagation();
  if (!state || !$("spaces").hidden) return closeSpaces();
  const line = (on, dot, name, note, run) => el("button", {role: "menuitemradio", "aria-checked": String(on), onclick: () => { closeSpaces(); run(); }}, el("i", {class: dot}), el("span", {}, name, el("small", {}, note)));
  put("spaces", line(!space, "mac", "This Mac", `${size(state.disk.free)} free`, () => go(lastIn.home || "home")),
    state.dests.map(d => line(d.id === space, d.connected ? "on" : "off", d.name, d.connected ? `${size(d.free)} free` : "Not connected", () => openSpace(d.id, "home"))),
    ro() ? null : el("button", {role: "menuitem", class: "add", onclick: attempt(async () => { closeSpaces(); const had = new Set(state.dests.map(d => d.id)); if (!(await api("/api/dest", {})).chosen) return; state = await api("/api/state"); const d = state.dests.find(d => !had.has(d.id)) || state.dest; if (d) openSpace(d.id, "home"); })}, "Add a drive or folder"));
  const r = $("space").getBoundingClientRect();
  $("spaces").hidden = false; $("spaces").style.left = r.left + "px"; $("spaces").style.top = r.bottom + 4 + "px";
  $("space").setAttribute("aria-expanded", "true");
  $("spaces").firstChild.focus();
};
$("spaces").addEventListener("keydown", e => {
  const l = [...$("spaces").children], n = l.indexOf(document.activeElement);
  if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); l[(n + (e.key === "ArrowDown" ? 1 : -1) + l.length) % l.length].focus(); }
  if (e.key === "Escape" || e.key === "Tab") { e.preventDefault(); closeSpaces(true); }
});
document.addEventListener("click", e => { if (!e.target.closest?.("#spaces")) closeSpaces(); });

function openSpace(id, p) {
  if (space !== id) { dv = null; freeRows = null; freeOff.clear(); looseOn.clear(); dq = ""; dcat = "all"; dflag = ""; rsel.clear(); }
  space = id; part = NAV[p] ? p : "home";
  remember({view: "drive", space, part});
  show("drive"); $("drive").querySelector(".scroll").scrollTop = 0;
  drawDrive(); loadDrive();
}
async function loadDrive(again) {
  clearTimeout(dvTimer);
  if (!space) return;
  const id = space;
  try {
    const r = await api(`/api/drive?id=${id}${again ? "&again=1" : ""}`);
    if (id !== space) return;
    dv = r;
    if (part === "clean" && dv.connected) freeRows = (await api("/api/drive/free?id=" + id)).rows;
    if (id !== space) return;
  } catch (e) { if (id === space && state.dests.some(d => d.id === id)) toast(e.message); return; }  // a drive that was just retired is not an error
  if (view === "drive") { if (!typing()) drawDrive(); if (dv.looking) dvTimer = setTimeout(loadDrive, 2000); }
}
const typing = () => $("dr-body").contains(document.activeElement) && document.activeElement.matches("input[type=text],input[type=number],select");

/* ---------- things that need attention ---------- */
function careLines(dest) {
  const here = x => !dest || x.dest === dest, one = care.single.filter(here), bad = care.bad.filter(here), due = care.due.filter(d => !dest || d === dest), out = [];
  const line = (text, label, run) => out.push(el("div", {class: "careline"}, el("span", {}, text), ro() ? null : el("button", {disabled: !!active(), onclick: attempt(async () => { await run(); })}, label)));
  for (const d of new Set(bad.map(b => b.dest))) { const l = bad.filter(b => b.dest === d); line(`${l.length === 1 ? l[0].name + " is" : count(l.length, "copy", "copies") + " are"} damaged or changed on ${nameOf(d)}.`, "Show", () => { openSpace(d, "stuff"); dflag = "bad"; drawDrive(); }); }
  if (one.length) line(`${one.length === 1 ? one[0].name + " has" : count(one.length, "thing") + " you want in two places have"} only one good copy.`, "Make a second", () => secondCopy(one));
  for (const d of due) { const t = state.dests.find(x => x.id === d); line(`The copies on ${nameOf(d)} have not been checked for 3 months.`, t?.connected ? "Check now" : "Not connected", () => t?.connected ? checkAll(d) : toast(`Connect ${nameOf(d)} first.`)); }
  return out;
}
const nameOf = id => state.dests.find(d => d.id === id)?.name || "another drive";
function drawCare(box) { const l = careLines(); box.replaceChildren(...l); }
const checkAll = id => api("/api/drive/verify", {id});

/** Ask for another drive. Resolves to its id, or null. */
function pickDrive(title, text, not, yes) {
  return new Promise(resolve => {
    let answer = null;
    const l = state.dests.filter(d => d.id !== not);
    dialog(el("h2", {}, title), el("p", {}, l.length ? text : "You need a second drive for this. Add one from the menu at the top left."),
      el("div", {class: "stack"}, l.map(d => el("button", {disabled: !d.connected, onclick: () => { answer = d.id; $("dlg").close(); }}, d.name, el("small", {}, d.connected ? ` ${size(d.free)} free${d.only ? `, takes only ${d.only.map(k => (KINDS[k] || k).toLowerCase()).join(", ")}` : ""}` : " not connected")))), el("div", {class: "end-row"}, closeBtn()));
    $("dlg").addEventListener("close", () => resolve(answer), {once: true});
  });
}
async function secondCopy(list) {
  const mac = list.filter(x => items.some(i => i.id === x.item)), away = list.filter(x => !mac.includes(x) && x.rec);
  if (mac.length) {
    if (!state.dests.length) return toast("Add a drive first.");
    await api("/api/archive", {ids: mac.map(x => x.item), after: "keep", compress: ui.compress || "auto", format: ui.format || "aar", skipRebuildable: !!ui.skip, includeSettings: ui.settings ?? true});
  }
  if (away.length) {
    const to = await pickDrive(`Copy ${count(away.length, "item")} to a second drive`, "Each copy is read back and compared.", away[0].dest);
    if (to) await api("/api/drive/transfer", {ids: away.map(x => x.rec), to, move: false});
  }
}
async function keepTwo(item, name, on) {
  await api("/api/two", {items: [item], on});
  await load();
  const short = care.single.find(s => s.item === item);
  if (!on) return toast(`${name} no longer needs two copies.`, true);
  if (!short) return toast(`${name} is in two places already. Attic warns you if that changes.`, true);
  if (await confirmBox(`Keep two copies of ${name}`, "There is only one good copy now. Make a second one on a drive?", "Make a copy")) await secondCopy([short]);
}
/** What can be done with a copy on a drive, for its menu. */
function copyActions(a) {
  const ok = a.connected && !a.missing, ids = [a.id];
  return [["Look inside", () => peek(a)], ok && !ro() && ["Check now", () => api("/api/drive/verify", {ids})], ok && !ro() && state.dests.length > 1 && ["Copy to another drive", () => toOther([a], false)], ok && !ro() && state.dests.length > 1 && ["Move to another drive", () => toOther([a], true)],
    !ro() && [a.two ? "Stop keeping two copies" : "Keep two copies", () => keepTwo(a.item, a.name, !a.two)], a.adopted && a.bad && ok && !ro() && ["Accept as it is now", () => api("/api/drive/accept", {ids})],
    a.adopted && a.connected && !ro() && ["Take off the list", () => api("/api/drive/unlist", {ids})]];
}
async function toOther(list, move) {
  const n = list.length === 1 ? list[0].name : count(list.length, "item");
  const to = await pickDrive(`${move ? "Move" : "Copy"} ${n}`, `${size(sum(list, a => a.stored))}. ${move ? "The old copy goes to its drive's Trash once the new one has been checked." : "The new copy is read back and compared."}`, list[0].dest);
  if (to) { await api("/api/drive/transfer", {ids: list.map(a => a.id), to, move}); rsel.clear(); }
}

/* ---------- the page ---------- */
const DORDER = [["models", "AI models"], ["synced", "Kept in sync"], ["apps", "Apps"], ["projects", "Projects"], ["files", "Files"], ["aside", "Set aside while syncing"], ["other", "Other things on this disk"], ["free", "Free"]];
const copies = () => archive.filter(a => a.dest === space);
function drawDrive() {
  if (!state || !space || view !== "drive") return;
  const d = driveNow();
  if (!d) return;
  $("dr-foot").hidden = true;
  if (!dv) return put("dr-body", el("h1", {}, d.name), el("p", {class: "lead"}, "One moment"));
  const at = $("drive").querySelector(".scroll").scrollTop, find = document.activeElement?.id === "dq" ? document.activeElement.selectionStart : null;
  ({home: drawDriveHome, stuff: drawDriveList, clean: drawDriveFree, organise: drawDriveOrganise})[part](d);
  $("drive").querySelector(".scroll").scrollTop = at;
  if (find !== null && $("dq")) { $("dq").focus(); $("dq").setSelectionRange(find, find); }
}
const offline = d => d.connected ? null : el("p", {class: "warn"}, `${d.name} is not connected. This is what was on it${dv.seen ? ` on ${date(dv.seen)}` : ""}. Plug it in to check, move or bring things back.`);

function drawDriveHome(d) {
  const r = dv.room, v = {...dv.cats, synced: dv.synced, aside: dv.aside, other: dv.other, free: r?.free || 0}, busy = !!active() || ro();
  const only = new Set(dv.only), alone = copies().filter(a => only.has(a.id)), todo = careLines(space);
  const pie = svg("svg", {id: "dpie", class: "pie", viewBox: "-205 -190 410 380", role: "group", "aria-label": `Pie chart of ${d.name}`}), legend = el("tbody", {}), inside = el("div", {class: "inside"});
  put("dr-body", el("h1", {}, r ? `${d.name} is ${Math.round((r.total - r.free) / r.total * 100)}% full` : d.name),
    el("p", {class: "lead"}, [r ? `${size(r.free)} free of ${size(r.total)}.` : "", `Attic keeps ${count(dv.count, "thing")} here.`, d.same ? "This folder is on the same disk as your Mac, so it does not protect against a disk failure." : d.connected && d.name !== d.label ? d.label + "." : ""].filter(Boolean).join(" ")),
    offline(d), todo,
    el("section", {class: "health"}, el("div", {}, el("h2", {}, dv.check.bad.length ? `${count(dv.check.bad.length, "copy needs", "copies need")} a look` : dv.check.oldest ? "All copies were fine when last checked" : "Nothing to check yet"),
      el("p", {}, dv.check.oldest ? `Checked ${ago(dv.check.oldest)}. Checking reads every copy back and compares it with the original's fingerprints.` : "Once things are here, Attic can read them back to make sure they are still good.")),
      el("button", {class: dv.check.due.length ? "primary big" : "big", disabled: busy || !d.connected || !dv.count, onclick: attempt(() => checkAll(space))}, "Check every copy")),
    alone.length ? el("section", {class: "health"}, el("div", {}, el("h2", {}, `${count(alone.length, "thing exists", "things exist")} only here`), el("p", {}, `${size(sum(alone, a => a.stored))}. If this drive fails, they are gone. A second drive solves that.`)),
      el("button", {class: "big", onclick: () => { openSpace(space, "stuff"); dflag = "only"; drawDrive(); }}, "See them"), state.dests.length > 1 ? el("button", {class: "big", disabled: busy || !d.connected, onclick: attempt(() => toOther(alone, false))}, "Copy to another drive") : null) : null,
    r ? el("section", {class: "chart"}, pie, el("table", {}, el("thead", {}, el("tr", {}, el("th", {}, "Category"), el("th", {class: "n"}, "Size"), el("th", {class: "n"}, "Share"))), legend), inside) : null,
    dv.looking ? el("p", {class: "note"}, "Still measuring, so the slices may change.") : null,
    drawDriveConf(d));
  if (!r) return;
  const shown = DORDER.filter(([k]) => v[k] > 0).map(x => x[0]);
  if (!shown.includes(dvSlice)) dvSlice = shown.find(k => k !== "other" && k !== "free") || shown[0];
  drawPie(pie, legend, DORDER, v, r.total, dvSlice, k => { dvSlice = k; drawDrive(); });
  const open = (q, c) => () => { openSpace(space, "stuff"); dq = q; dcat = c; drawDrive(); };
  let rows = dvSlice === "synced" ? pairs.filter(p => p.dest === space).map(p => [p.name, null, open(p.name, "all")]) : dvSlice === "aside" ? [["Older versions, removed after 30 days", dv.aside, () => openSpace(space, "clean")]]
    : dvSlice === "other" ? dv.loose.map(l => [l.name, l.size, () => openSpace(space, "organise")]) : dvSlice === "free" ? [] : copies().filter(a => a.category === dvSlice).map(a => [a.name, a.stored, open(a.name, dvSlice)]);
  rows = rows.sort((a, b) => (b[1] || 0) - (a[1] || 0)).slice(0, 10);
  inside.replaceChildren(el("h2", {}, dvSlice === "free" ? "Free" : `Inside ${DORDER.find(x => x[0] === dvSlice)[1]}`), el("p", {}, dvSlice === "free" ? "Older copies and duplicates can go under Clean up." : rows.length ? "The largest. Click one to open it." : d.same ? "This folder shares its disk with your Mac, so the rest is not listed here." : "Nothing listed."),
    ...rows.map(([name, bytes, run]) => el("button", {class: "hbar", onclick: run}, el("span", {}, name), el("i", {}, bytes ? el("b", {style: `width:${bytes / (rows[0][1] || 1) * 100}%;background:${fillOf(dvSlice)}`}) : null), el("span", {class: "n"}, bytes ? gb(bytes) : ""))));
}

function drawDriveConf(d) {
  const save = change => attempt(async () => { await api("/api/drive/conf", {id: space, ...change}); state = await api("/api/state"); await loadDrive(); drawDrive(); })();
  const kinds = {apps: "Apps", models: "AI models", projects: "Projects", files: "Files", home: "Home folder"}, now = d.only || Object.keys(kinds), off = ro();
  return el("section", {class: "conf"}, el("h2", {}, "This drive"),
    el("label", {class: "line"}, el("span", {}, "Name"), el("input", {type: "text", value: d.nick || "", placeholder: d.label, maxlength: "40", disabled: off, onchange: e => { const nick = e.target.value; e.target.blur(); save({nick}); }})),
    el("label", {class: "line"}, el("span", {}, "Always keep free"), el("span", {}, el("input", {type: "number", min: 0, max: 100000, value: String(d.spare || 0), disabled: off, "aria-label": "Gigabytes to keep free", onchange: e => { const spare = +e.target.value || 0; e.target.blur(); save({spare}); }}), " GB")),
    el("fieldset", {disabled: off}, el("legend", {}, "What may go here"), el("div", {class: "checks"}, Object.entries(kinds).map(([k, t]) => el("label", {}, el("input", {type: "checkbox", checked: now.includes(k), onchange: e => save({only: Object.keys(kinds).filter(x => x === k ? e.target.checked : now.includes(x))})}), t)))),
    off ? null : el("div", {class: "go"}, el("button", {disabled: !!active() || !d.connected, onclick: askRetire}, "Move everything to another drive"), el("button", {"data-mac": "", disabled: !d.connected, onclick: attempt(() => api("/api/reveal", {dest: space}))}, "Show in Finder"),
      dv.count ? null : el("button", {onclick: attempt(async () => { await api("/api/dest", {drop: space}); go("home"); })}, "Remove from Attic")));
}
const askRetire = attempt(async () => {
  const d = driveNow(), to = await pickDrive(`Move everything off ${d.name}`, `For when this drive is full or being replaced. All ${count(dv.count, "thing")} that Attic keeps here move over, each one checked before the old copy goes to this drive's Trash. Then ${d.name} leaves the list. Files Attic does not know about stay.`, space);
  if (to) await api("/api/drive/retire", {id: space, to});
});

/* ---------- what is on it ---------- */
const OLD_CHECK = 90 * DAY, FLAGS = {only: ["Only copy", a => dv.only.includes(a.id)], bad: ["Needs a look", a => a.bad || a.missing], due: ["Not checked lately", a => !a.checked || a.checked < Date.now() / 1000 - OLD_CHECK], two: ["Keep two copies", a => a.two]};
function drawDriveList(d) {
  const all = copies(), mine = pairs.filter(p => p.dest === space), q = dq.trim().toLowerCase(), fits = a => (dcat === "all" || a.category === dcat) && (!q || (a.name + " " + a.where).toLowerCase().includes(q));
  const list = all.filter(a => fits(a) && (!dflag || FLAGS[dflag][1](a))).sort((a, b) => b.stored - a.stored), syn = dflag ? [] : mine.filter(fits), ids = list.map(a => a.id);
  for (const i of rsel) if (!ids.includes(i)) rsel.delete(i);
  const tab = (k, t, n) => el("button", {role: "tab", "aria-selected": String(dcat === k), style: k === "all" ? "--c:var(--ink2)" : `--c:var(--${k})`, onclick: () => { dcat = k; drawDrive(); }}, t, el("span", {class: "n"}, n));
  const every = el("input", {type: "checkbox", checked: ids.length && ids.every(i => rsel.has(i)), "aria-label": "Pick all", onchange: e => { toggle(rsel, ids, e.target.checked); drawDrive(); }});
  put("dr-body", el("h1", {}, `On ${d.name}`), offline(d),
    el("div", {class: "tabs dtabs", role: "tablist", "aria-label": "Categories"}, tab("all", "All", size(sum(all, a => a.stored) + dv.synced)), Object.entries(CATS).filter(([k]) => all.some(a => a.category === k) || mine.some(p => p.category === k)).map(([k, t]) => tab(k, t, size(sum(all.filter(a => a.category === k), a => a.stored))))),
    el("div", {class: "tools"}, el("input", {id: "dq", type: "search", placeholder: "Filter by name", "aria-label": "Filter by name or place", value: dq, oninput: e => { dq = e.target.value; drawDrive(); }}),
      el("span", {class: "flags"}, Object.entries(FLAGS).map(([k, [t, f]]) => { const n = all.filter(a => fits(a) && f(a)).length; return el("button", {"aria-pressed": String(dflag === k), disabled: !n && dflag !== k, onclick: () => { dflag = dflag === k ? "" : k; drawDrive(); }}, `${t} (${n})`); }))),
    !list.length && !syn.length ? el("p", {class: "empty"}, all.length || mine.length ? "Nothing matches." : "Nothing of Attic's is here yet. Switch to This Mac and flip something to External, or add what is already on the drive under Organise.") : null,
    syn.length ? [el("div", {class: "group"}, el("span", {}, "Kept in sync"), el("span", {class: "n"}, String(syn.length))), syn.map(p => el("div", {class: "row acts away"}, el("span", {}), el("span", {}, el("b", {}, p.name), p.bad ? el("small", {class: "alert"}, p.bad) : null, pairNote(p), el("small", {}, p.where)), el("span", {}), el("span", {class: "do"}, placeSwitch(p.item, p.name, p.onMac ? "local" : "external", moving().get(p.item)))))] : null,
    list.length ? [el("div", {class: "group"}, every, el("span", {}, "Copies"), el("span", {class: "n"}, `${list.length}, ${size(sum(list, a => a.stored))}`)), list.slice(0, 500).map(copyRow)] : null,
    list.length > 500 ? el("p", {class: "empty"}, `Showing the largest 500 of ${list.length}. Filter by name to see others.`) : null);
  drawDriveFoot(list.filter(a => rsel.has(a.id)));
}
function copyRow(a) {
  const lone = dv.only.includes(a.id);
  return el("label", {class: "row acts away" + (rsel.has(a.id) ? " on" : ""), "data-id": a.id, "data-set": "drive"}, el("input", {type: "checkbox", checked: rsel.has(a.id), onchange: e => { toggle(rsel, [a.id], e.target.checked); drawDrive(); }}),
    el("span", {}, el("b", {}, a.name), lone ? el("span", {class: "tag"}, "Only copy") : null, a.two ? el("span", {class: "tag " + (a.spots > 1 ? "arch" : "intel")}, a.spots > 1 ? "Two copies" : "Needs a second copy") : null,
      a.missing ? el("small", {class: "alert"}, "It is missing from the drive.") : a.bad ? el("small", {class: "alert"}, a.bad) : null,
      el("small", {}, a.adopted ? "Was on the drive already" : `From ${a.where}${a.onMac ? ". Also on this Mac" : ""}`)),
    el("span", {class: "end n"}, size(a.stored), el("small", {}, a.checked ? `Checked ${ago(a.checked)}` : "Never checked")), el("span", {class: "do"}, el("button", {class: "mini", onclick: e => { e.preventDefault(); peek(a); }}, "Look inside"), more()));
}
function drawDriveFoot(c) {
  if (!c.length || ro()) return;
  const off = !!active() || c.some(a => !a.connected || a.missing);
  $("dr-foot").hidden = false;
  put("dr-foot", el("span", {class: "sum"}, el("b", {}, `${count(c.length, "item")}, ${size(sum(c, a => a.stored))}`), " ", el("button", {class: "quiet", onclick: () => { rsel.clear(); drawDrive(); }}, "Clear")),
    el("button", {disabled: !!active() || c.some(a => !a.connected), onclick: () => askForget(c)}, "Delete from drive"), el("button", {disabled: off, onclick: attempt(() => api("/api/drive/verify", {ids: c.map(a => a.id)}))}, "Check"),
    state.dests.length > 1 ? [el("button", {disabled: off, onclick: attempt(() => toOther(c, false))}, "Copy to a drive"), el("button", {disabled: off, onclick: attempt(() => toOther(c, true))}, "Move to a drive")] : null,
    el("button", {class: "primary", disabled: off, onclick: () => restore(c)}, "Bring back to this Mac"));
}

/* ---------- looking inside a copy ---------- */
async function peek(a, path = "") {
  let r;
  try { r = await api(`/api/inside?id=${a.id}&path=${encodeURIComponent(path)}`); } catch (e) { return toast(e.message); }
  const can = r.connected && !a.missing && !ro();
  put("peek", el("h2", {}, r.path ? r.path.split("/").pop() : r.name), el("p", {class: "note"}, r.path || `On ${r.drive}. ${r.connected ? "Take out a single file or folder; it goes to Downloads." : "Connect the drive to take something out."}`),
    el("div", {class: "peek"}, r.up !== null ? el("button", {class: "quiet", onclick: () => peek(a, r.up)}, "Back") : null,
      r.rows.map(f => el("div", {}, f.folder ? el("button", {class: "quiet", onclick: () => peek(a, f.path)}, f.name + " \u203a") : el("span", {}, f.name), el("span", {class: "n"}, f.folder ? `${count(f.count, "file")}, ${size(f.size)}` : size(f.size)),
        can ? el("button", {class: "mini", disabled: !!active(), "aria-label": `Take out ${f.name}`, onclick: attempt(async () => { $("peek").close(); await api("/api/takeout", {id: a.id, path: f.path}); })}, "Take out") : null))),
    r.total > r.rows.length ? el("p", {class: "note"}, `Showing the first ${r.rows.length} of ${r.total}.`) : null, el("div", {class: "end-row"}, el("button", {class: "primary", onclick: () => $("peek").close()}, "Done")));
  if (!$("peek").open) $("peek").showModal();
  $("peek").querySelector(".peek").scrollTop = 0;
}

/* ---------- freeing up a drive ---------- */
const FREE = {older: ["Older copies", "A newer copy of the same thing stays on this drive."], same: ["Identical copies", "The same contents under another name. One of them stays."], aside: ["Set aside while syncing", "Versions that lost a conflict or were replaced."],
  mac: ["Also on your Mac", "These are your backups. Remove one only if you no longer need it."]};
function drawDriveFree(d) {
  const rows = freeRows;
  put("dr-body", el("h1", {}, `Clean up ${d.name}`), el("p", {class: "lead"}, "Things this drive can lose. They go to the drive's own Trash, and the space comes back when you empty the Trash with the drive connected."), offline(d),
    !d.connected ? null : !rows ? el("p", {class: "empty"}, "Looking.") : !rows.length ? el("p", {class: "empty"}, "Nothing to clean up here. There are no older or identical copies.") : Object.entries(FREE).map(([g, [title, text]]) => {
      const list = rows.filter(r => r.group === g).sort((a, b) => b.size - a.size);
      if (!list.length) return null;
      const on = r => freeOff.has(r.key) !== r.tick;
      const all = el("input", {type: "checkbox", checked: list.every(on), "aria-label": `Pick all: ${title}`, onchange: e => { for (const r of list) if (on(r) !== e.target.checked) freeOff.has(r.key) ? freeOff.delete(r.key) : freeOff.add(r.key); drawDrive(); }});
      all.indeterminate = !all.checked && list.some(on);
      return [el("div", {class: "group"}, all, el("span", {}, title, el("small", {}, ". " + text)), el("span", {class: "n"}, size(sum(list, r => r.size)))), list.map(r => el("label", {class: "row" + (on(r) ? " on" : "")}, el("input", {type: "checkbox", checked: on(r), onchange: () => { freeOff.has(r.key) ? freeOff.delete(r.key) : freeOff.add(r.key); drawDrive(); }}),
        el("span", {}, el("b", {}, r.name), r.two ? el("span", {class: "tag"}, "Keep two copies") : null, el("small", {}, r.why + ".")), el("span", {class: "end n"}, size(r.size), r.when ? el("small", {}, date(r.when)) : null)))];
    }));
  const c = (rows || []).filter(r => freeOff.has(r.key) !== r.tick), lone = c.filter(r => r.group === "mac");
  $("dr-foot").hidden = !d.connected || !rows?.length;
  put("dr-foot", el("span", {class: "sum"}, c.length ? el("b", {}, `${count(c.length, "item")}, ${size(sum(c, r => r.size))}`) : "Nothing picked."), el("button", {class: "primary big", disabled: !c.length || !!active() || ro(), onclick: attempt(async () => {
    if (lone.length && !await confirmBox(`Remove ${count(lone.length, "backup")}?`, `${lone.length === 1 ? lone[0].name + " is" : "These are"} on your Mac too, and that will be the only copy on this drive gone.${lone.some(r => r.two) ? " Some are marked to have two copies." : ""}`, "Remove")) return;
    await api("/api/drive/free", {id: space, keys: c.map(r => r.key)}); freeOff.clear();
  })}, c.length ? `Free up ${size(sum(c, r => r.size))}` : "Free up"));
}

/* ---------- what was there already, and sorting ---------- */
function drawDriveOrganise(d) {
  const list = [...dv.loose].sort((a, b) => (b.size || 0) - (a.size || 0)), picked = list.filter(l => looseOn.has(l.path)), busy = !!active() || ro(), at = l => dv.base + "/" + l.name;
  put("dr-body", el("h1", {}, `Organise ${d.name}`), offline(d),
    el("div", {class: "go wrap"}, el("button", {class: "primary", disabled: busy || !dv.base, onclick: () => { setAuto(dv.base); go("auto"); }}, "Organise it for me"), el("button", {disabled: busy || !dv.base, onclick: () => { folder = dv.base; remember({folder}); plan = null; put("tidy-out"); go("tidy"); }}, "Tidy its loose files"), el("button", {disabled: busy || !d.connected, onclick: attempt(async () => { if ((await api("/api/photos/choose", {})).chosen) go("photos"); })}, "Sort photos on it"),
      el("button", {disabled: busy || !d.connected, onclick: () => go("merge")}, "Merge two folders")),
    el("h2", {}, "Already on this drive"), el("p", {class: "lead"}, "Folders you copied here yourself. Add them to Attic's list to find them, check them and bring them back like everything else. They stay exactly where they are."),
    !list.length ? el("p", {class: "empty"}, dv.looking ? "Looking." : !d.connected ? "Plug the drive in to see them." : !dv.around ? "This target is a folder on your Mac's own disk, so its neighbours are already under This Mac." : "Everything here is on the list, or there is nothing else.") : list.map(l => el("label", {class: "row acts" + (looseOn.has(l.path) ? " on" : "")},
      el("input", {type: "checkbox", checked: looseOn.has(l.path), disabled: l.part || busy, onchange: e => { e.target.checked ? looseOn.set(l.path, l.category) : looseOn.delete(l.path); drawDrive(); }}),
      el("span", {}, el("b", {}, l.name), l.part ? el("small", {}, "Something inside is on the list already.") : null), el("span", {class: "end n"}, size(l.size)),
      el("span", {class: "do"}, l.part ? null : el("select", {"aria-label": `Type of ${l.name}`, disabled: busy, onchange: e => { l.category = e.target.value; if (looseOn.has(l.path)) looseOn.set(l.path, l.category); }}, ["projects", "files", "apps"].map(k => el("option", {value: k, selected: k === l.category}, CATS[k]))),
        l.folder ? el("button", {class: "mini", disabled: busy, onclick: e => { e.preventDefault(); remember({mergeFrom: at(l)}); go("merge"); }}, "Merge") : null))),
    dv.around ? el("div", {class: "go"}, el("button", {disabled: busy, onclick: attempt(() => api("/api/drive/adopt", {id: space}))}, "Add a folder deeper inside"), el("button", {class: "quiet", onclick: () => loadDrive(true)}, "Look again")) : null);
  if (!picked.length || ro()) return;
  $("dr-foot").hidden = false;
  put("dr-foot", el("span", {class: "sum"}, el("b", {}, `${count(picked.length, "item")}, ${size(sum(picked, l => l.size))}`)), el("button", {class: "primary big", disabled: busy, onclick: attempt(async () => { await api("/api/drive/adopt", {id: space, paths: picked.map(l => l.path), kinds: Object.fromEntries(looseOn)}); looseOn.clear(); })}, `Add ${count(picked.length, "item")}`));
}
