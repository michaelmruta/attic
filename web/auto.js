"use strict";
/* Organise a whole folder with Claude Sonnet: one button, or look at the plan first. */
let au = null, auJob = null, auOff = new Set();
const auFolder = () => ui.autoFolder || "~/Downloads";
function setAuto(f) { remember({autoFolder: f}); au = null; auOff.clear(); put("au-out"); if (view === "auto") drawAuto(); }
function drawAuto() {
  if (!state || !ui) return;
  const now = auFolder(), busy = !!auJob, can = state.claude && !state.device?.look, list = [...new Set(["~/Downloads", "~/Desktop", "~/Documents", ...state.places.filter(p => p[1].startsWith("~/Library/")).map(p => p[1]), now])];
  const start = preview => attempt(async () => { au = null; auOff.clear(); put("au-out"); auJob = {id: (await api("/api/auto", {folder: now, preview})).job, preview}; drawAuto(); });
  put("au-body", el("div", {class: "chips", role: "radiogroup", "aria-label": "Folder"}, list.map(f => el("button", {role: "radio", "aria-checked": String(f === now), disabled: busy, onclick: () => setAuto(f)}, placeName(f))),
      el("button", {disabled: busy, onclick: attempt(async () => { const r = await api("/api/merge/pick", {which: "auto"}); if (r.path) setAuto(r.path); })}, "Another folder")),
    state.claude ? null : el("p", {class: "warn"}, "This needs Claude Code. Install it, run claude once in Terminal to sign in, then reopen Attic."),
    el("div", {class: "go"}, el("button", {class: "primary big", disabled: busy || !can || !!active(), onclick: start(false)}, busy ? "Organising" : `Organise ${placeName(now)}`), el("button", {disabled: busy || !can, onclick: start(true)}, "Show me the plan first")),
    el("p", {class: "note"}, "Sends file and folder names, sizes, dates and download sites to Anthropic through your Claude Code sign-in, and counts towards its limits. Never what is inside your files. Projects, apps and synced folders stay where they are."));
  const mine = state.tidy.filter(t => t.auto);
  put("au-log", mine.length ? [el("h2", {}, "Recent"), ...mine.map(t => el("div", {}, el("span", {}, `${t.label}, ${count(t.count, "thing")}, ${date(t.when)}`), el("button", {disabled: !!active(), onclick: () => { put("au-out"); undo(t.id); }}, "Undo")))] : []);
}
function drawAutoPlan() {
  if (!au.moves.length) return put("au-out", el("div", {class: "result"}, el("p", {}, `${au.label} already looks well organised. Claude found nothing to move.`)));
  const bins = new Map(), on = au.moves.filter(m => !auOff.has(m.rel));
  for (const m of au.moves) (bins.get(m.into) || bins.set(m.into, []).get(m.into)).push(m);
  const open = new Set([...document.querySelectorAll("#au-out details[open]")].map(d => d.dataset.into));
  put("au-out", el("div", {class: "result"}, el("p", {}, el("b", {}, `${count(au.moves.length, "thing")} into ${count(bins.size, "folder")}. `), "Nothing has moved yet. ", au.note),
      el("button", {class: "primary big", disabled: !on.length || !!active(), onclick: attempt(async () => { auJob = {id: (await api("/api/auto", {folder: au.folder, moves: on.map(m => ({rel: m.rel, into: m.into}))})).job}; au = null; put("au-out"); drawAuto(); })}, `Move ${count(on.length, "thing")}`)),
    el("div", {class: "plan"}, [...bins].sort((a, b) => a[0].localeCompare(b[0])).map(([into, ms]) => {
      const all = el("input", {type: "checkbox", checked: ms.every(m => !auOff.has(m.rel)), "aria-label": `All for ${into}`, onclick: e => e.stopPropagation(), onchange: e => { toggle(auOff, ms.map(m => m.rel), !e.target.checked); drawAutoPlan(); }});
      all.indeterminate = !all.checked && ms.some(m => !auOff.has(m.rel));
      return el("details", {open: open.has(into), "data-into": into}, el("summary", {}, all, el("span", {}, el("b", {}, into), au.about[into] ? el("small", {}, au.about[into]) : null), el("span", {class: "n"}, count(ms.length, "thing"))),
        el("ul", {}, ms.map(m => el("li", {}, el("label", {}, el("input", {type: "checkbox", checked: !auOff.has(m.rel), onchange: e => { toggle(auOff, [m.rel], !e.target.checked); drawAutoPlan(); }}), el("span", {}, m.rel + (m.folder ? "/" : ""))), m.folder ? null : el("span", {class: "n"}, size(m.size))))));
    })), au.stay.length ? el("details", {class: "stay"}, el("summary", {}, `${count(au.stay.length, "thing")} left alone`), el("ul", {}, au.stay.map(([n, why]) => el("li", {}, `${n}: ${why}`)))) : null);
}
function checkAuto() {
  if (auJob) {
    const j = state.jobs.find(x => x.id === auJob.id);
    if (j && j.state !== "done") { put("au-out", el("div", {class: "result"}, el("p", {}, el("b", {}, (j.stage || "Starting") + ". "), "This can take a few minutes for a full folder."), auJob.preview ? el("button", {onclick: attempt(() => api("/api/cancel", {id: j.id}))}, "Stop") : null)); }
    else {
      const was = auJob, r = j?.result; auJob = null;
      if (!r) { put("au-out"); toast(j?.errors[0]?.text || "Organising stopped."); }
      else if (was.preview) { au = r; drawAutoPlan(); }
      else put("au-out", el("div", {class: "result"}, el("p", {}, el("b", {}, r.moved ? `${count(r.moved, "thing")} put away in ${count(r.folders, "folder")}. ` : "Nothing needed moving. "), r.note || "", r.leftCount ? ` ${r.leftCount} stayed: ${r.left.slice(0, 3).map(l => l[0]).join(", ")}.` : ""),
        r.id ? el("button", {onclick: () => { put("au-out"); undo(r.id); }}, "Undo") : null));
    }
  }
  if (view === "auto") drawAuto();
}
