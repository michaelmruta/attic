"use strict";
/* Simulators: pick what to keep, see everything else, remove it in one go. */
let sims = null, simKeep = new Set(), simsBusy = false, simOpen = null, simJob = false;

async function openSims(fresh) {
  if (simsBusy) return;
  if (sims && !fresh) return drawSims();
  simsBusy = true; drawSims();
  try {
    sims = await api("/api/sims");
    const ids = new Set([...sims.devices, ...sims.systems].map(x => x.id)), saved = (ui?.simKeep || []).filter(i => ids.has(i));
    simKeep = new Set(saved.length ? saved : sims.keep);
    needSystems();
  } catch (e) { toast(e.message); }
  simsBusy = false; drawSims();
}
/** A kept simulator needs its system. */
function needSystems() {
  for (const d of sims.devices) if (simKeep.has(d.id)) for (const s of sims.systems) if (s.runtime === d.runtime) simKeep.add(s.id);
}
function keepSim(change) {
  change(); needSystems();
  remember({simKeep: [...simKeep]});
  drawSims();
}

function drawSims() {
  if (!sims || simsBusy) return put("sims-body", el("p", {class: "note"}, simsBusy ? "Asking Xcode what is installed. This can take a minute." : "Xcode did not answer."), simsBusy ? null : el("button", {onclick: () => openSims(true)}, "Try again"));
  if (!sims.devices.length) return put("sims-body", el("p", {class: "empty"}, "No simulators on this Mac."));
  const go = [...sims.devices, ...sims.systems].filter(x => !simKeep.has(x.id) && !x.running && x.deletable !== false);
  const devices = go.filter(x => x.model), systems = go.filter(x => !x.model), bytes = sum(go, x => x.size);
  const choose = (fam, label) => {
    const list = sims.devices.filter(d => d.family === fam && d.os === sims.newest), kept = list.filter(d => simKeep.has(d.id));
    return el("label", {}, label, el("select", {onchange: e => keepSim(() => { list.forEach(d => simKeep.delete(d.id)); if (e.target.value) simKeep.add(e.target.value); })},
      kept.length > 1 ? el("option", {value: kept[0].id, selected: true}, `${kept.length} kept, see below`) : null,
      list.map(d => el("option", {value: d.id, selected: kept.length === 1 && kept[0] === d}, d.renamed ? `${d.name} (${d.model})` : d.name)), el("option", {value: "", selected: !kept.length}, "None")));
  };
  const groups = new Map();
  for (const d of sims.devices) (groups.get(d.os) || groups.set(d.os, []).get(d.os)).push(d);
  const order = [...groups].sort((a, b) => b[1].some(d => d.usable) - a[1].some(d => d.usable) || b[0].localeCompare(a[0], undefined, {numeric: true}));
  simOpen ||= new Set([sims.newest]);
  const tick = (x, name) => el("input", {type: "checkbox", checked: simKeep.has(x.id), "aria-label": `Keep ${name}`, disabled: x.running || x.deletable === false || (!x.model && sims.devices.some(d => d.runtime === x.runtime && simKeep.has(d.id))),
    onchange: e => keepSim(() => toggle(simKeep, [x.id], e.target.checked))});
  put("sims-body",
    el("div", {class: "keepers"}, choose("iPhone", `iPhone on ${sims.newest}`), choose("iPad", `iPad on ${sims.newest}`)),
    el("div", {class: "sim-go"}, el("p", {}, go.length ? [el("b", {}, `About ${size(bytes)} can go. `), `${count(devices.length, "simulator")}${systems.length ? ` and ${systems.map(s => s.os).join(", ")}` : ""}. Ticked ones stay.`] : "Nothing to remove. Only what you keep is left."),
      el("button", {disabled: !!active(), onclick: () => openSims(true)}, "Check again"), el("button", {class: "primary", disabled: !go.length || !!active(), onclick: () => askSims(devices, systems)}, go.length ? `Remove ${go.length}` : "Remove")),
    order.map(([os, list]) => {
      const system = sims.systems.filter(s => s.os === os), dead = !list.some(d => d.usable);
      return el("details", {open: simOpen.has(os), ontoggle: e => { e.target.open ? simOpen.add(os) : simOpen.delete(os); }},
        el("summary", {}, el("b", {}, os), el("span", {}, dead ? "No longer installed, so these cannot start" : count(list.length, "simulator")), el("span", {class: "n"}, size(sum([...list, ...system], x => x.size)))),
        system.map(s => el("label", {class: "row" + (simKeep.has(s.id) ? " on" : "")}, tick(s, s.os), el("span", {}, el("b", {}, `${s.os} itself`), el("small", {}, "The system every simulator in this group runs on")), el("span", {class: "end n"}, size(s.size)))),
        [...list].sort((a, b) => simKeep.has(b.id) - simKeep.has(a.id) || b.size - a.size).map(d => el("label", {class: "row" + (simKeep.has(d.id) ? " on" : "")}, tick(d, d.name),
          el("span", {}, el("b", {}, d.name), d.running ? el("span", {class: "tag"}, "Running") : null, d.renamed ? el("span", {class: "tag"}, "Named by you") : null, d.renamed ? el("small", {}, d.model) : null),
          el("span", {class: "end n"}, size(d.size), el("small", {}, d.last ? `Used ${date(d.last)}` : "Never used")))));
    }));
}

function askSims(devices, systems) {
  const mine = devices.filter(d => d.renamed && d.usable), week = devices.filter(d => d.last > Date.now() / 1000 - 7 * DAY);
  dialog(el("h2", {}, `Remove ${count(devices.length, "simulator")}${systems.length ? ` and ${count(systems.length, "system")}` : ""}`),
    el("p", {}, "Apps and data inside the simulators go to the Trash, so that space comes back when you empty it."),
    systems.length ? el("p", {class: "warn"}, `${systems.map(s => s.os).join(" and ")} cannot go to the Trash. ${size(sum(systems, s => s.size))} is freed at once, and Xcode can download it again.`) : null,
    mine.length ? el("p", {class: "warn"}, `You named ${mine.length === 1 ? "this one" : "these"} yourself: ${mine.map(d => d.name).join(", ")}.`) : null,
    week.length ? el("p", {class: "warn"}, `Used in the last 7 days: ${week.map(d => `${d.name} (${d.os})`).join(", ")}.`) : null,
    el("ul", {}, [...systems, ...devices].map(x => el("li", {}, el("span", {}, x.model ? `${x.name}, ${x.os}` : x.os), el("span", {class: "n"}, size(x.size))))),
    el("div", {class: "end-row"}, closeBtn(), el("button", {class: "primary", onclick: attempt(async () => {
      $("dlg").close();
      await api("/api/sims/remove", {ids: [...devices, ...systems].map(x => x.id), keep: [...simKeep]});
      simJob = true; watchSims();
    })}, "Remove")));
}
function watchSims() {
  setTimeout(() => active() || state.jobs.some(j => j.kind === "sims" && j.state !== "done") ? watchSims() : (simJob = false, view === "sims" ? openSims(true) : sims = null), 1500);
}
