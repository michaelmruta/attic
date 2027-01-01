"use strict";
/* Clean up: one list, one button. Either everything that is safe, or just enough to free the space you ask for. */
let ez = null, ezOff = new Set(), ezTimer, ezAsk = 0;
const GOALS = [20, 50, 100, 200];
const TIERS = {safe: "", again: "Needed to reach your goal", drive: "Needed to reach your goal"};

async function loadEasy(goal) {
  const mine = ++ezAsk, r = await api("/api/easy?goal=" + Math.round(goal * GB));
  if (mine === ezAsk) ez = r;
  return mine === ezAsk;
}
async function openEasy() {
  clearTimeout(ezTimer);
  try { if (!await loadEasy(ui?.goal || 0)) return; } catch (e) { return toast(e.message); }
  const keys = new Set(ez.items.map(i => i.key));
  for (const k of ezOff) if (!keys.has(k)) ezOff.delete(k);
  for (const k of keys) if (byHand(k) && !ezSeen.has(k)) { ezSeen.add(k); ezOff.add(k); }
  drawEasy();
  if (ez.looking && view === "clean") ezTimer = setTimeout(openEasy, 2000);
}
const byHand = k => k.startsWith("sim:"), ezSeen = new Set();  // no Undo for these, so they start unticked
const ezPicked = () => ez.items.filter(i => !ezOff.has(i.key));
function setGoal(g) { remember({goal: g}); ezOff.clear(); ezSeen.clear(); openEasy(); }

function drawEasy() {
  const goal = ui.goal || 0, own = el("input", {type: "number", min: 1, max: 9999, placeholder: "Other", "aria-label": "Gigabytes to free", value: goal && !GOALS.includes(goal) ? String(goal) : "", onchange: e => setGoal(Math.max(0, Math.round(+e.target.value || 0)))});
  put("ez-goal", el("div", {class: "seg", role: "radiogroup", "aria-label": "How much to free"}, el("button", {role: "radio", "aria-checked": String(!goal), onclick: () => setGoal(0)}, "Everything safe"),
    GOALS.map(g => el("button", {role: "radio", "aria-checked": String(goal === g), onclick: () => setGoal(g)}, `${g} GB`))), el("label", {class: "own"}, own, "GB"), ez.looking ? el("span", {class: "note"}, "Still looking, so this may grow.") : null);
  const groups = new Map();
  for (const i of ez.items) (groups.get(i.kind) || groups.set(i.kind, []).get(i.kind)).push(i);
  put("ez-body",
    goal && ez.short > 0 && !ez.looking ? el("p", {class: "warn"}, `This frees ${size(ez.total)}, which is ${size(ez.short)} short.` + (ez.away ? ` Connect an external drive to also move ${size(ez.away)} of things you have not used for 6 months.` : " Simulators and the Home folder tab may have more.")) : null,
    !ez.items.length ? el("p", {class: "empty"}, ez.looking ? "Looking for things that are safe to remove." : "Nothing to clean up. Your Mac is tidy.") : null,
    [...groups].map(([g, rows]) => {
      const all = el("input", {type: "checkbox", checked: rows.every(i => !ezOff.has(i.key)), "aria-label": `Pick all: ${g}`, onchange: e => { toggle(ezOff, rows.map(i => i.key), !e.target.checked); drawEasy(); }});
      all.indeterminate = !all.checked && rows.some(i => !ezOff.has(i.key));
      return [el("div", {class: "group"}, all, el("span", {}, g, byHand(rows[0].key) ? el("small", {}, ". Cannot be undone with one click, so tick them yourself") : null), el("span", {class: "n"}, size(sum(rows, i => i.size)))),
        rows.map(i => el("label", {class: "row" + (ezOff.has(i.key) ? "" : " on")}, el("input", {type: "checkbox", checked: !ezOff.has(i.key), onchange: e => { toggle(ezOff, [i.key], !e.target.checked); drawEasy(); }}),
          el("span", {}, el("b", {}, i.name), el("small", {}, i.why), el("small", {}, i.where)), el("span", {class: "end n"}, size(i.size), i.last && i.tier !== "safe" ? el("small", {}, `Used ${date(i.last)}`) : null)))];
    }));
  const c = ezPicked(), bytes = sum(c, i => i.size);
  put("ez-foot", el("span", {class: "sum"}, c.length ? el("b", {}, `${count(c.length, "item")}, ${size(bytes)}`) : "Nothing picked."),
    el("button", {class: "primary big", disabled: !c.length || !!active() || state.device?.look, onclick: askEasy}, c.length ? `Clean up ${size(bytes)}` : "Clean up"));
}
function askEasy() {
  const c = ezPicked(), bin = c.filter(i => i.do === "trash"), away = c.filter(i => i.do === "archive");
  dialog(el("h2", {}, `Clean up ${size(sum(c, i => i.size))}?`),
    el("p", {}, [bin.length ? `${count(bin.length, "item")} ${bin.length === 1 ? "goes" : "go"} to the Trash.` : "", away.length ? `${count(away.length, "item")} ${away.length === 1 ? "moves" : "move"} to a drive, checked first.` : "", "The space is free once you empty the Trash. Until then you can undo it."].filter(Boolean).join(" ")),
    bin.some(i => i.key.startsWith("sim:")) ? el("p", {class: "warn"}, "Removed simulators cannot be undone with one click. Their data stays in the Trash.") : null,
    el("div", {class: "end-row"}, closeBtn(), el("button", {class: "primary", onclick: attempt(async () => { $("dlg").close(); await api("/api/clean", {items: c.map(i => ({key: i.key, do: i.do}))}); ezOff.clear(); ezSeen.clear(); })}, "Clean up")));
}

/** The same, as one button on Home. */
async function drawQuick() {
  const paint = () => {
    const c = ez?.items.filter(i => i.tier === "safe" && !byHand(i.key)) || [], bytes = sum(c, i => i.size), low = state.disk.free < state.disk.total * .1;
    put("quick", el("div", {}, el("h2", {}, !ez || ez.looking && !c.length ? "Looking for things you can remove" : c.length ? `${size(bytes)} is safe to remove` : "Nothing needs cleaning up"),
      el("p", {}, c.length ? "Caches, leftovers and dependencies that come back when needed." : low ? "Your disk is nearly full. Move big things you rarely use to a drive." : "Your Mac is tidy.")),
      el("button", {class: "primary big", disabled: !c.length, onclick: () => { remember({goal: 0}); go("clean"); }}, "Review and clean up"),
      el("button", {class: "big", onclick: () => { remember({goal: 100}); go("clean"); }}, "I need more space"));
  };
  paint();
  try { if (await loadEasy(0) && view === "home") { paint(); if (ez.looking) { clearTimeout(ezTimer); ezTimer = setTimeout(() => view === "home" && drawQuick(), 4000); } } } catch { /* the rest of Home still works */ }
}

/* ---------- a drive came back ---------- */
const offered = new Set();
function offerWaiting() {
  const w = state.waiting.find(w => state.dests.find(d => d.id === w.dest)?.connected && !offered.has(w.id));
  for (const id of offered) if (!state.waiting.some(w => w.id === id && state.dests.find(d => d.id === w.dest)?.connected)) offered.delete(id);
  if (!w || active() || state.device?.look || document.querySelector("dialog[open]")) return;
  offered.add(w.id);
  dialog(el("h2", {}, `${w.name} is connected`), el("p", {}, `${count(w.count, "item")} ${w.count === 1 ? "was" : "were"} waiting to move there.`),
    el("div", {class: "end-row"}, el("button", {onclick: () => $("dlg").close()}, "Not now"), el("button", {class: "primary", onclick: attempt(async () => { $("dlg").close(); await api("/api/wait", {id: w.id, start: true}); })}, "Move now")));
}

/* ---------- the first time ---------- */
function firstRun() {
  if (ui.setup || state.dests.length || state.device) return;
  let step = 0;
  const next = () => { step++; draw(); }, done = () => { remember({setup: true}); $("dlg").close(); };
  const use = path => attempt(async () => { const r = await api("/api/dest", path ? {path} : {}); if (r.chosen) next(); });
  const draw = () => put("dlg", el("p", {class: "note"}, `Step ${step + 1} of 3`), [
    () => [el("h2", {}, "Where should things go?"), el("p", {}, state.volumes.length ? "Pick a drive. Attic makes one folder on it and leaves the rest alone." : "Plug in an external drive, or choose a folder. You can also do this later."),
      el("div", {class: "stack"}, state.volumes.map(v => el("button", {onclick: use(v.path)}, `${v.name}, ${size(v.free)} free`)), el("button", {onclick: use()}, "Choose a folder")), el("div", {class: "end-row"}, el("button", {onclick: next}, "Later"))],
    () => [el("h2", {}, "Let Attic see your files"), el("p", {}, "In System Settings, turn on Attic under Full Disk Access. Without it macOS hides some folders and Undo may need your help. Attic starts seeing them after you reopen it."),
      el("div", {class: "end-row"}, el("button", {onclick: next}, "Skip"), el("button", {onclick: attempt(() => api("/api/access", {}))}, "Open System Settings"), el("button", {class: "primary", onclick: next}, "Next"))],
    () => [el("h2", {}, "That is all"), el("p", {}, state.scan.running ? "Attic is looking through your Mac now. This takes a few minutes the first time, and you can start using what it has found." : "Your Mac has been scanned. Nothing moves until you say so."),
      el("div", {class: "end-row"}, el("button", {class: "primary", onclick: done}, "Start"))]][step]());
  draw();
  $("dlg").showModal();
  $("dlg").addEventListener("close", () => remember({setup: true}), {once: true});
}
