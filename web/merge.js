"use strict";
/* Merge one folder into another: pick two, compare, look, merge, undo. */
let mg = null, mgWait = null, mgBusy = null, mgDone = null;
function setMerge(change) { remember(change); mg = mgDone = null; put("mg-out"); drawMerge(); }
const pickMerge = which => attempt(async () => { const r = await api("/api/merge/pick", {which}); if (r.path) setMerge({[which === "source" ? "mergeFrom" : "mergeTo"]: r.path}); });

function drawMerge() {
  if (!state || !ui) return;
  const from = ui.mergeFrom, to = ui.mergeTo, busy = !!mgWait || !!mgBusy, look = state.device?.look;
  const end = (label, path, which, hint) => el("div", {class: "picked"}, el("span", {}, el("small", {}, label), el("b", {}, path || "Not chosen"), el("small", {}, hint)), el("button", {class: path ? "" : "primary", disabled: busy, onclick: pickMerge(which)}, path ? "Change" : "Choose a folder"));
  put("mg-body", el("div", {class: "ends"}, end("From", from, "source", "Ends up empty and is removed"), el("button", {class: "swap", disabled: busy || !from && !to, title: "Swap the two folders", onclick: () => setMerge({mergeFrom: to || "", mergeTo: from || ""})}, "Swap"), end("Into", to, "target", "Gets everything. What is already here is not changed")),
    el("label", {class: "opt"}, el("input", {type: "checkbox", checked: !!ui.mergeAll, disabled: busy, onchange: e => setMerge({mergeAll: e.target.checked})}), el("span", {}, "Also look for identical files in other folders", el("small", {}, "Otherwise a file only counts as a duplicate when it is in the same folder. Best for photos and documents, not for code."))),
    el("div", {class: "go"}, el("button", {class: mg ? "" : "primary big", disabled: busy || !from || !to || look, onclick: attempt(async () => { mg = mgDone = null; put("mg-out"); mgWait = (await api("/api/merge/plan", {source: from, target: to, everywhere: !!ui.mergeAll})).job; drawMerge(); })}, mgWait ? "Comparing" : mg ? "Compare again" : "Compare")));
  put("mg-log", state.merges.length ? [el("h2", {}, "Recent"), ...state.merges.map(m => el("div", {}, el("span", {}, `${m.label}, ${count(m.count, "file")}, ${date(m.when)}`), look ? null : el("button", {disabled: !!active(), onclick: undoMerge(m.id)}, "Undo")))] : []);
}
const undoMerge = id => attempt(async () => {
  const r = await api("/api/merge/undo", {id});
  mg = mgDone = null; put("mg-out");
  toast(r.left ? `${count(r.back, "file")} put back. ${r.left} had been moved, changed or emptied from the Trash, so they stayed.` : `${count(r.back, "file")} put back where they were.`, true);
});

function drawMergePlan() {
  const n = mg.move.count + mg.same.count + mg.rename.count, name = mg.source.split("/").pop(), into = mg.target.split("/").pop();
  const set = (k, title, text, line) => mg[k].count ? el("details", {open: k === "rename"}, el("summary", {}, el("b", {}, `${mg[k].count.toLocaleString()} ${title}`), el("span", {class: "n"}, size(mg[k].bytes))), el("p", {class: "note"}, text), el("ul", {}, mg[k].rows.map(r => el("li", {}, el("span", {}, line(r)), el("span", {class: "n"}, size(r[2]))))), mg[k].count > mg[k].rows.length ? el("p", {class: "note"}, `Showing the first ${mg[k].rows.length}.`) : null) : null;
  put("mg-out", !n ? el("div", {class: "result"}, el("p", {}, mg.leftCount ? "Nothing can be merged." : `${name} has no files to merge.`)) : el("div", {class: "result"}, el("p", {}, el("b", {}, `Nothing has moved yet. `), `${name} ends up inside ${into}.${mg.apart ? " They are on different disks, so every file is copied, compared, and then the original goes to the Trash." : ""}`),
      el("button", {class: "primary big", disabled: !!active(), onclick: attempt(async () => { mgBusy = (await api("/api/merge", {id: mg.id})).job; mg = null; put("mg-out"); drawMerge(); })}, `Merge ${count(n, "file")}`)),
    el("div", {class: "plan"}, set("move", mg.move.count === 1 ? "file moves over" : "files move over", "The target has nothing with that name.", r => r[0]), set("same", mg.same.count === 1 ? "is there already" : "are there already", "Identical to one in the target, or twice in the source. These go to the Trash.", r => r[0] === r[1] ? r[0] : `${r[0]}, same as ${r[1]}`),
      set("rename", mg.rename.count === 1 ? "gets a new name" : "get a new name", "The target has a different file with that name. It keeps its name and stays as it is.", r => `${r[0]} becomes ${r[1].split("/").pop()}`)), leftList(mg));
}
const leftList = r => r.leftCount ? el("div", {class: "warn"}, el("b", {}, `${count(r.leftCount, "file")} will stay in the source.`), el("ul", {}, r.left.slice(0, 20).map(([p, why]) => el("li", {}, `${p}: ${why}`)))) : null;

function checkMerge() {
  const at = id => state.jobs.find(j => j.id === id);
  if (mgWait) {
    const j = at(mgWait);
    if (j && j.state !== "done") { put("mg-out", el("div", {class: "result"}, el("p", {}, j.stage || "Comparing"), el("button", {onclick: attempt(() => api("/api/cancel", {id: j.id}))}, "Stop"))); return; }
    mgWait = null; mg = j?.result || null;
    if (mg) drawMergePlan(); else { put("mg-out"); toast(j?.errors[0]?.text || "Comparing stopped."); }
  }
  if (mgBusy && (!at(mgBusy) || at(mgBusy).state === "done")) {
    const r = at(mgBusy)?.result; mgBusy = null;
    if (r) { const c = r.counts; put("mg-out", el("div", {class: "result"}, el("p", {}, el("b", {}, "Merged. "), [c.move ? `${c.move.toLocaleString()} moved` : "", c.rename ? `${c.rename.toLocaleString()} moved under a new name` : "", c.same ? `${c.same.toLocaleString()} already there, now in the Trash` : ""].filter(Boolean).join(", ") + ".", r.gone ? " The empty source folder is gone." : r.leftCount ? "" : " The source folder is empty and stays."), el("button", {onclick: undoMerge(r.id)}, "Undo")), leftList(r)); }
  }
  if (view === "merge") drawMerge();
}
