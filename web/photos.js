"use strict";
/* The Photos tab. Collections are the unit: one card is one folder, or one day from a storage folder such as DCIM. */
let ph = null, sets = [], people = [], dupes = null, phVersion = -1, filter = {}, shown = 240, showHidden = false, phTimer, phQuery = "";
const psel = new Set();
const KIND = {person: "Person", year: "Year", event: "Event", category: "Category", source: "App or device", type: "Type"};
const pic = (f, s) => el("img", {src: `/photo?f=${f}&s=${s || 240}`, alt: "", loading: "lazy"});
const face = f => el("img", {src: `/face?f=${f}`, alt: "", loading: "lazy"});
const setName = s => s.whole ? s.where : `${s.where === "." ? "" : s.where + ", "}${s.name}`;
const shortName = s => s.event && !s.whole ? s.event : s.name;
const span = s => { const a = date(s.start), b = date(s.end); return s.why.date === "file dates" ? `About ${b}` : a === b ? a : `${a} to ${b}`; };

function openPhotos() { clearTimeout(phTimer); pollPhotos(); }
async function pollPhotos() {
  if (view !== "photos") return;
  try {
    const before = sendCount;
    ph = await api("/api/photos");
    if (!sending && ph.root && ph.version !== phVersion && !(ph.busy === "read" && sets.length === 0 && ph.files === 0)) {
      const d = await api("/api/photos/sets");
      if (before !== sendCount) { phTimer = setTimeout(pollPhotos, 300); return; }  // something moved meanwhile, ask again
      sets = d.sets; people = d.people; phVersion = d.version;
      const ids = new Set(sets.map(s => s.id));
      for (const i of psel) if (!ids.has(i)) psel.delete(i);
      if (filter.dupes) dupes = (await api("/api/photos/dupes")).dupes;
      drawSide(); drawGrid(); drawPhFoot();
    }
    drawTop(); drawKeys();
  } catch (e) { toast(e.message); }
  clearTimeout(phTimer);
  phTimer = setTimeout(pollPhotos, ph?.busy || ph?.jobs.some(j => j.state !== "done") ? 1200 : 5000);
}
const act = fn => async (...a) => { try { await fn(...a); } catch (e) { toast(e.message); } pollPhotos(); poll(); };
const runStep = (what, extra) => act(() => api("/api/photos/run", {what, ...extra}))();

function drawTop() {
  const pick = path => act(async () => { const r = await api("/api/photos/choose", path ? {path} : {}); if (r.chosen) { sets = []; people = []; phVersion = -1; psel.clear(); filter = {}; drawSide(); drawGrid(); ph = await api("/api/photos"); if (!ph.files) await api("/api/photos/run", {what: "read"}); } });
  document.body.classList.toggle("picfull", !!ui.picFull && !!ph.root);
  $("photos").classList.toggle("bare", !ph.root); $("photos").classList.toggle("noside", ui.picSide === false);
  for (const i of ["ph-side", "ph-grid", "ph-foot"]) $(i).hidden = !ph.root;
  $("photos").style.setProperty("--pic", (ui.picSize || 170) + "px");
  if (document.activeElement?.closest("#ph-top select, #ph-top input[type=range]")) return;  // do not pull a control away while it is used
  if (!ph.root) {
    return put("ph-top", el("h1", {}, "Photos"), el("p", {class: "lead", style: "margin:0"}, "Sort a large collection by person, event, date, category or app. Attic goes by folders, names and dates first, and only looks at pictures when those are not enough. Everything stays on this Mac."),
      el("div", {class: "go", style: "margin:0;flex-wrap:wrap"}, el("button", {class: "primary big", onclick: pick()}, "Choose a folder or drive"), ...state.volumes.map(v => el("button", {onclick: pick(v.path)}, v.name)),
        state.places.filter(p => p[0] !== "Documents").map(([n, path]) => el("button", {onclick: pick(path)}, n))));
  }
  const busy = ph.busy, p = ph.progress || {}, off = !!busy || !ph.connected;
  const bar = what => busy === what ? el("div", {class: "track"}, el("i", {style: `width:${p.total ? Math.min(100, p.done / p.total * 100) : 8}%`})) : null;
  const status = (what, idle) => el("small", {}, busy === what ? `${p.text}${p.done ? `, ${p.done.toLocaleString()}${p.total ? " of " + Math.max(p.total, p.done).toLocaleString() : ""}` : ""}` : idle);
  const go = (what, label, disabled, extra) => busy === what ? el("button", {onclick: act(() => api("/api/photos/stop", {}))}, "Pause") : el("button", {disabled: off || disabled, onclick: () => runStep(what, extra?.())}, label);
  const how = ui.lookHow || "some";
  const step = (what, title, idle, button) => el("li", {class: busy === what ? "now" : "", title: `${title}. ${idle}`}, el("div", {}, status(what, idle), bar(what)), button);
  put("ph-top",
    el("button", {class: "quiet", "aria-pressed": String(ui.picSide !== false), title: "Show or hide the sidebar", "aria-label": "Sidebar", onclick: () => { remember({picSide: ui.picSide === false}); drawTop(); }}, el("span", {class: "sideicon"})),
    el("div", {class: "where"}, el("button", {title: `${ph.root}. Click to change folder`, disabled: !!busy, onclick: pick()}, ph.root.split("/").pop()), el("small", {}, !ph.connected ? "Not connected" : ph.files ? `${ph.files.toLocaleString()} in ${count(ph.collections, "collection")}, ${size(ph.size)}` : busy ? "Reading" : "No photos or videos found"), ph.note ? el("small", {class: "alert"}, ph.note) : null),
    el("ol", {class: "steps"},
      step("read", "Read the clues", "Folders, names, dates, apps and tags", go("read", ph.files ? "Read again" : "Read")),
      step("look", "Look at pictures", ph.unlooked ? `${count(ph.unlooked, "collection")} not looked at yet` : "Faces, scenes and NSFW", [busy === "look" ? null : el("select", {"aria-label": "How many pictures to look at", onchange: e => { remember({lookHow: e.target.value}); e.target.blur(); }},
        [["some", "8 each"], ["more", "30 each"], ["all", "Every one"]].map(([v, t]) => el("option", {value: v, selected: v === how}, t))), go("look", "Look", !ph.files, () => ({how: ui.lookHow || "some"}))]),
      step("ask", "Ask AI about the rest", !ph.ai ? "Needs Ollama or Claude, see Settings" : ph.unclear ? `${count(ph.unclear, "collection")} still unclear, about ${Math.max(1, Math.round(ph.unclear * 6 / 60))} min` : "Nothing unclear right now", busy === "ask" || !CLAUDE[ph.ai] ? go("ask", "Ask AI", !ph.ai || !ph.unclear) : el("button", {disabled: off || !ph.unclear, onclick: askClaude}, "Ask Claude"))),
    viewSwitch(),
    el("input", {type: "range", min: 90, max: 360, step: 10, value: String(ui.picSize || 170), title: "Picture size", "aria-label": "Picture size", oninput: e => $("photos").style.setProperty("--pic", e.target.value + "px"), onchange: e => { remember({picSize: +e.target.value}); e.target.blur(); }}),
    el("button", {class: "quiet change", disabled: !!busy, onclick: pick()}, "Change folder"),
    el("button", {"aria-pressed": String(!!ui.picFull), title: "Hide the menus to see more pictures", onclick: () => { remember({picFull: !ui.picFull}); drawTop(); }}, ui.picFull ? "Show menus" : "Full view"));
}

function askClaude() {
  dialog(el("h2", {}, `Ask Claude about ${count(ph.unclear, "collection")}`), el("p", {}, "This sends up to 4 small pictures from each, with its folder name and date, to Anthropic through your Claude Code sign-in. It counts towards your Claude limits."),
    el("p", {}, "Collections marked private, NSFW or possibly NSFW are never sent. To keep everything on this Mac, choose an Ollama model in Settings."),
    el("div", {class: "end-row"}, closeBtn(), el("button", {class: "primary", onclick: () => { $("dlg").close(); runStep("ask"); }}, "Send and ask")));
}

/* ---------- filters ---------- */
const TESTS = {
  person: v => s => v === null ? !s.person : s.person === v, year: v => s => s.year === v, event: v => s => s.event === v, category: v => s => v === null ? !s.category : s.category === v,
  source: v => s => s.source === v, type: v => s => s.type === v, nsfw: () => s => s.nsfw, private: () => s => s.private, unsure: () => s => s.unsure,
};
function current() {
  const q = phQuery.toLowerCase(), t = Object.entries(filter).filter(([k]) => TESTS[k]).map(([k, v]) => TESTS[k](v));
  return sets.filter(s => t.every(f => f(s)) && (!q || [s.where, s.name, s.person, s.event, s.category, s.source, s.year].join(" ").toLowerCase().includes(q)));
}
function setFilter(k, v) {
  if (k !== "dupes" && finder()) remember({phView: "sets"});  // names in the sidebar are about collections, not folders
  const same = k in filter && filter[k] === v;
  filter = same || k === "" ? {} : {[k]: v};
  shown = 240; $("ph-grid").scrollTop = 0;
  if (k === "dupes" && !same) return act(async () => { dupes = (await api("/api/photos/dupes")).dupes; drawSide(); drawGrid(); drawPhFoot(); })();
  drawSide(); drawGrid(); drawPhFoot();
}
function drawSide() {
  const top = $("ph-side").scrollTop;
  const listed = new Set(), line = (k, v, label, n, img) => { if (k in KIND && v) listed.add(asLabel(v).toLowerCase()); return el("button", {...(k in KIND && v ? {"data-label": v, title: "Point here and press a letter or digit to give it that key"} : {}), "aria-pressed": String(k in filter && filter[k] === v), onclick: () => setFilter(k, v)}, ((c = k in KIND && v && labelKey(v)) => el("kbd", {class: c ? "" : "none"}, c ? c.toUpperCase() : ""))(), img, el("span", {}, label), el("span", {class: "n"}, n.toLocaleString())); };
  const tally = k => { const m = new Map(); for (const s of sets) if (s[k]) m.set(s[k], (m.get(s[k]) || 0) + 1); return [...m]; };
  const block = (title, k, rows, max = 12) => rows.length ? [el("h2", {}, title), ...rows.slice(0, filter["more_" + k] ? 999 : max).map(([v, n]) => line(k, v, v, n)),
    rows.length > max && !filter["more_" + k] ? el("button", {onclick: () => { filter["more_" + k] = true; drawSide(); }}, el("span", {}, `${rows.length - max} more`)) : null] : [];
  const byCount = k => tally(k).sort((a, b) => b[1] - a[1]), who = new Map(people.filter(p => p.name).map(p => [p.name, p])), strangers = people.filter(p => !p.name);
  const n = f => sets.filter(f).length;
  const top3 = [el("input", {type: "search", placeholder: "Filter", value: phQuery, "aria-label": "Filter collections", style: "width:100%;margin-bottom:10px", oninput: e => { phQuery = e.target.value; shown = 240; drawGrid(); drawPhFoot(); }}),
    line("", "", "All collections", sets.length), line("dupes", true, "Duplicates", 0), n(s => s.nsfw) ? line("nsfw", true, "NSFW", n(s => s.nsfw)) : null, n(s => s.private) ? line("private", true, "Private", n(s => s.private)) : null,
    n(s => s.unsure) ? line("unsure", true, "Possibly NSFW", n(s => s.unsure)) : null,
  ], rest = [el("h2", {}, "People"), byCount("person").map(([v, c]) => line("person", v, v, c, who.has(v) ? face(who.get(v).face) : null)), line("person", null, "Nobody in particular", n(s => !s.person)),
    strangers.length ? [el("h2", {}, "Who is this?"), el("div", {class: "faces"}, strangers.slice(0, 24).map(p => el("button", {title: `In ${count(p.pictures, "picture")}`, "aria-label": `Name this person, in ${p.pictures} pictures`, onclick: () => askName(p)}, face(p.face))))] : null,
    block("Year", "year", tally("year").sort((a, b) => b[0] - a[0])), block("Category", "category", byCount("category")), block("App or device", "source", byCount("source")),
    block("Event", "event", byCount("event")), block("Type", "type", byCount("type"))];
  put("ph-side", top3, keySection(listed), rest);
  $("ph-side").querySelectorAll("button .n").forEach(x => { if (x.textContent === "0") x.textContent = ""; });
  $("ph-side").scrollTop = top;
}

/* ---------- cards ---------- */
function card(s) {
  const on = psel.has(s.id), about = [s.person, s.event && shortName(s) !== s.event ? s.event : null, s.category !== s.type ? s.category : null, s.source && s.source !== s.category ? s.source : null].filter(Boolean);
  return el("article", {"data-set": s.id, ondblclick: e => { if (!e.target.matches("input")) openSet(s); }, class: "card" + (on ? " on" : "") + (s.nsfw || s.private || s.unsure ? " hush" : "")},
    el("input", {type: "checkbox", checked: on, "aria-label": `Pick ${s.name}`, onchange: e => { toggle(psel, [s.id], e.target.checked); e.target.parentNode.classList.toggle("on", e.target.checked); drawPhFoot(); }}),
    el("button", {class: "pics" + (s.cover.length < 3 ? " one" : s.cover.length === 3 ? " three" : ""), "aria-label": `Open ${s.name}`, title: "Double-click to open", onclick: e => { if (!e.detail) openSet(s); }}, s.cover.slice(0, s.cover.length < 3 ? 1 : 4).map(f => pic(f))),
    el("span", {class: "text", title: [setName(s), span(s), count(s.count, "file"), ...about].join("\n")}, el("b", {}, shortName(s)), el("small", {}, `${span(s)}, ${s.count.toLocaleString()}`),
      about.length || s.nsfw || s.private ? el("small", {class: "about"}, [s.nsfw ? "NSFW" : "", s.private ? "Private" : "", ...about].filter(Boolean).join(", ")) : null));
}
function drawGrid() {
  $("ph-grid").classList.toggle("show-hidden", showHidden);
  $("ph-grid").classList.toggle("finder", finder());
  if (filter.dupes) return drawDupes();
  if (finder()) return drawFinder();
  const list = current();
  put("ph-grid", list.length ? el("div", {class: "cards"}, list.slice(0, shown).map(card)) : el("p", {class: "empty"}, sets.length ? "No collection matches." : ph?.busy ? "Collections appear when the clues have been read." : "Nothing here yet."),
    list.length > shown ? el("button", {style: "margin-top:16px", onclick: () => { shown += 240; drawGrid(); }}, `Show more (${list.length - shown} left)`) : null);
}
function drawPhFoot() {
  if (filter.dupes) return put("ph-foot", el("span", {class: "sum"}, "Each extra is compared byte for byte with the copy that stays before it goes to the Trash."));
  if (finder()) return finderFoot();
  const c = sets.filter(s => psel.has(s.id)), list = current(), last = ph?.history[0];
  const hidden = sets.some(s => s.nsfw || s.private || s.unsure) ? el("button", {class: "quiet", onclick: () => { showHidden = !showHidden; drawGrid(); drawPhFoot(); }}, showHidden ? "Blur private" : "Show blurred") : null;
  put("ph-foot", c.length ? [el("span", {class: "sum"}, el("b", {}, `${count(c.length, "collection")}, ${count(sum(c, s => s.count), "file")}, ${size(sum(c, s => s.size))}`), " ", el("button", {class: "quiet", onclick: () => { psel.clear(); drawGrid(); drawPhFoot(); }}, "Clear")),
    moveTo(() => ({sets: [...psel]})), hidden, el("button", {disabled: !!ph.busy || !ph.connected, onclick: () => runStep("look", {ids: c.map(s => s.id)})}, "Look at every picture"), el("button", {onclick: () => askEdit(c)}, "Edit details"), el("button", {class: "primary", disabled: !ph.connected || !!ph.busy, onclick: () => askSort(c)}, "Sort these")]
    : [el("span", {class: "sum"}, `${count(list.length, "collection")} shown. `, el("button", {class: "quiet", disabled: !list.length, onclick: () => { toggle(psel, list.map(s => s.id), true); drawGrid(); drawPhFoot(); }}, "Pick all shown")),
      hidden, last ? el("button", {disabled: !!ph.busy || !ph.connected, onclick: last.label ? undoSend : act(() => api("/api/photos/undo", {id: last.id}))}, last.label ? `Undo move to ${last.label}` : `Undo last sort (${count(last.collections, "collection")})`) : null,
      el("button", {class: "primary", disabled: !sets.length || !ph.connected || !!ph.busy, onclick: () => askSort()}, "Sort into folders")]);
}

/* ---------- one collection ---------- */
function openSet(s) {
  let from = 0;
  fsel.clear(); openId = s.id;
  const shots = el("div", {class: "shots" + (s.nsfw || s.private || s.unsure ? " hush" : "")}), more = el("button", {style: "margin-top:12px"}, "Show more");
  const next = act(async () => {
    const d = (await api(`/api/photos/files?id=${s.id}&from=${shots.children.length}`)).files;
    shots.append(...d.map(f => el("figure", {title: f.name, "data-file": f.id, class: fsel.has(f.id) ? "on" : ""}, pic(f.id, 260), el("figcaption", {}, f.kind === "video" ? `Video${f.seconds ? ", " + Math.round(f.seconds) + " s" : ""}` : f.name))));
    from = shots.children.length; more.hidden = from >= (sets.find(x => x.id === s.id)?.count ?? 0) || !d.length;
  });
  more.onclick = next;
  const why = Object.entries(s.why).map(([k, v]) => k === "date" ? `Date from ${v}` : `${KIND[k] || (k === "nsfw" ? "NSFW" : "Private")} from ${v === "you" ? "you" : v}`).join(". ");
  put("big", el("div", {class: "headline", title: why}, el("h2", {}, shortName(s)), el("small", {}, `${setName(s)}. ${span(s)}, ${count(s.count, "file")}, ${size(s.size)}`)),
    el("div", {class: showHidden ? "show-hidden" : ""}, shots), more,
    el("div", {class: "end-row"}, el("span", {id: "big-move"}), el("button", {"data-mac": "", onclick: act(() => api("/api/photos/reveal", {id: s.id}))}, "Show in Finder"), el("button", {onclick: () => { $("big").close(); askEdit([s]); }}, "Edit details"), el("button", {class: "primary", onclick: () => $("big").close()}, "Done")));
  $("big").style.setProperty("--pic", (ui.picSize || 170) + "px");
  $("big").showModal(); drawKeys(); next();
}

const suggest = (id, values) => el("datalist", {id}, [...new Set(values.filter(Boolean))].sort().map(v => el("option", {value: v})));
function askEdit(c) {
  const same = k => c.every(s => s[k] === c[0][k]) ? c[0][k] || "" : null, was = {};
  const text = (k, list) => { was[k] = same(k); return el("label", {class: "field"}, KIND[k], el("input", {type: "text", id: "e-" + k, list, value: was[k] ?? "", placeholder: was[k] === null ? "Mixed, leave as they are" : "None"})); };
  const flag = k => { was[k] = c.every(s => s[k] === c[0][k]) ? !!c[0][k] : null; const b = el("input", {type: "checkbox", id: "e-" + k, checked: !!was[k]}); b.indeterminate = was[k] === null; return el("label", {style: "margin:10px 0"}, b, k === "nsfw" ? "NSFW" : "Private"); };
  dialog(el("h2", {}, c.length === 1 ? shortName(c[0]) : count(c.length, "collection")), el("p", {}, "What you enter here always wins over what Attic worked out."),
    text("person", "l-p"), text("event", "l-e"), text("category", "l-c"), flag("nsfw"), flag("private"),
    suggest("l-p", [...people.map(p => p.name), ...sets.map(s => s.person)]), suggest("l-e", sets.map(s => s.event)), suggest("l-c", [...sets.map(s => s.category), "Family", "Work", "Travel", "Memes", "Wallpapers"]),
    el("div", {class: "end-row"}, closeBtn(), el("button", {class: "primary", onclick: act(async () => {
      const change = {};
      for (const k of ["person", "event", "category"]) { const v = $("e-" + k).value.trim(); if (v !== (was[k] ?? "")) change[k] = v; }
      for (const k of ["nsfw", "private"]) { const b = $("e-" + k); if (!b.indeterminate && b.checked !== was[k]) change[k] = b.checked; }
      $("dlg").close();
      if (Object.keys(change).length) await api("/api/photos/edit", {ids: c.map(s => s.id), change});
      psel.clear();
    })}, "Save")));
}
function askName(p) {
  const save = (body) => act(async () => { $("dlg").close(); await api("/api/photos/person", {id: p.id, ...body}); });
  const input = el("input", {type: "text", list: "l-p", value: p.name || "", placeholder: "Name", "aria-label": "Name"});
  dialog(el("h2", {}, "Who is this?"), el("p", {}, `Seen in ${count(p.pictures, "picture")}. Using a name you already have joins the two.`), el("img", {class: "face-big", src: `/face?f=${p.face}`, alt: "Face to name"}), input, suggest("l-p", [...people.map(x => x.name), ...sets.map(s => s.person)]),
    el("div", {class: "end-row"}, el("button", {class: "quiet", onclick: save({hide: true})}, "Not someone I track"), closeBtn(), el("button", {class: "primary", onclick: () => input.value.trim() ? save({name: input.value})() : input.focus()}, "Save")));
}

/* ---------- sorting ---------- */
function askSort(only) {
  const levels = ui.sortBy || ["person"], ids = only?.map(s => s.id);
  const sel = n => el("select", {id: "sort" + n, "aria-label": `Level ${n + 1}`, onchange: redo}, n ? el("option", {value: ""}, "Nothing more") : el("option", {value: ""}, "Nothing"), Object.entries(KIND).map(([v, t]) => el("option", {value: v, selected: levels[n] === v}, t)));
  const out = el("div", {}), button = el("button", {class: "primary", disabled: true}, "Move");
  async function redo() {
    const by = [0, 1, 2].map(n => $("sort" + n).value).filter(Boolean), nsfw = $("s-nsfw").checked, priv = $("s-private").checked;
    remember({sortBy: by, sortNsfw: nsfw, sortPrivate: priv}); button.disabled = true;
    try {
      const p = await api("/api/photos/plan", {levels: by, nsfw, private: priv, ids}), groups = new Map();
      for (const m of p.moves) { const g = m.to.split("/")[0]; (groups.get(g) || groups.set(g, []).get(g)).push(m); }
      button.textContent = p.total ? `Move ${count(p.total, "folder")}` : "Nothing to move"; button.disabled = !p.total;
      button.onclick = act(async () => { $("dlg").close(); await api("/api/photos/sort", {id: p.id}); psel.clear(); });
      out.replaceChildren(el("p", {}, p.total ? `${count(p.count, "file")} move. ${count(p.stay, "collection")} stay where they are, because they are already in place or not enough is known.` : "Everything is already in place, or not enough is known to move it."),
        el("ul", {class: "moves"}, [...groups].sort((a, b) => b[1].length - a[1].length).flatMap(([g, ms]) => ms.slice(0, 40).map(m => el("li", {}, m.to, el("small", {}, `From ${m.from || "the top folder"}, ${count(m.count, "file")}`)))).slice(0, 300)));
    } catch (e) { out.replaceChildren(el("p", {class: "warn"}, e.message)); }
  }
  dialog(el("h2", {}, only ? `Sort ${count(only.length, "collection")}` : "Sort into folders"), el("p", {}, "Collections move whole, keep their names, and stay on this drive. You can undo it."),
    el("fieldset", {}, el("label", {style: "align-items:center;flex-wrap:wrap"}, "By", sel(0), "then", sel(1), "then", sel(2))),
    el("fieldset", {}, check("s-nsfw", ui.sortNsfw ?? true, "Put NSFW in its own folder", ""), check("s-private", ui.sortPrivate ?? true, "Put private things in their own folder", "Not locked. Anyone using this Mac can open it.")), out,
    el("div", {class: "end-row"}, closeBtn(), button));
  $("s-nsfw").onchange = $("s-private").onchange = redo;
  redo();
}

/* ---------- duplicates ---------- */
function drawDupes() {
  const d = dupes, find = el("button", {class: d ? "" : "primary", disabled: !!ph.busy || !ph.connected, onclick: () => runStep("duplicates")}, d ? "Check again" : "Find duplicates");
  if (ph.busy === "find_duplicates") return put("ph-grid", el("p", {class: "empty"}, "Comparing files. Large collections take a while, and you can keep browsing."));
  if (!d) return put("ph-grid", el("p", {class: "empty"}, "Finds files that are exactly the same, and folders that are a complete copy of another."), find);
  const drop = (body, n, bytes) => () => dialog(el("h2", {}, `Move ${n} to the Trash`), el("p", {}, `Frees ${size(bytes)} once you empty the Trash. The matching copies stay.`),
    el("div", {class: "end-row"}, closeBtn(), el("button", {class: "primary", onclick: act(async () => { $("dlg").close(); await api("/api/photos/drop", body); })}, "Move to Trash")));
  put("ph-grid", el("div", {class: "go", style: "margin:0 0 16px"}, find),
    d.copies.length ? [el("div", {class: "group"}, el("span", {}, "Folders that are complete copies"), el("span", {class: "n"}, size(d.copySize)), el("button", {onclick: drop({copies: d.copies.map(c => c.set)}, count(d.copies.length, "folder copy", "folder copies"), d.copySize)}, "Remove all")),
      d.copies.map(c => el("div", {class: "row", style: "cursor:default"}, el("span", {}), el("span", {}, el("b", {}, c.name), el("small", {}, `Everything in it is also in ${c.keepName}`)), el("span", {class: "end n"}, size(c.size), " ", el("button", {onclick: drop({copies: [c.set]}, "1 folder copy", c.size)}, "Remove"))))] : null,
    d.loose.length ? [el("div", {class: "group"}, el("span", {}, `Single files, ${count(d.looseCount, "extra")}`), el("span", {class: "n"}, size(d.looseSize)), el("button", {onclick: drop({loose: true}, count(d.looseCount, "extra file"), d.looseSize)}, "Remove all extras")),
      d.loose.slice(0, 200).map(c => el("div", {class: "row", style: "cursor:default"}, el("span", {}), el("span", {}, el("b", {}, c.extraNames.join(", ")), el("small", {}, `Keeps ${c.name}`)), el("span", {class: "end n"}, size(c.size))))] : null,
    !d.copies.length && !d.loose.length ? el("p", {class: "empty"}, "No duplicates.") : null);
}
