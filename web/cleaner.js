"use strict";
/* Home folder: what programs left in ~, grouped by how sure Attic is that it can go. */
let hf = null, hfTimer;
const hsel = new Set();
const ABOUT = {"Safe to clear": "Caches and logs that programs make again", "Left behind": "From programs that are no longer installed", Junk: "Empty folders, dead links and stray files", "Old versions": "Older copies next to a newer one",
  "Your call": "In use, or only you know", "Not recognised": "Attic does not know these, so look before removing"};

async function openCleaner() {
  clearTimeout(hfTimer);
  try {
    hf = await api("/api/home");
    if (!hf.finished && !hf.running && !hf.error) { await api("/api/home/scan", {}); hf = await api("/api/home"); }
  } catch (e) { return toast(e.message); }
  const ids = new Set(hf.items.map(i => i.id));
  for (const i of hsel) if (!ids.has(i)) hsel.delete(i);
  drawCleaner();
  if (hf.running && view === "cleaner") hfTimer = setTimeout(openCleaner, 1000);
}
/** Picked items, without those already inside another picked folder. */
function hPicked() {
  const c = hf.items.filter(i => hsel.has(i.id)), inside = new Set(c.flatMap(i => i.holds || []));
  return c.filter(i => !inside.has(i.id));
}
function drawCleaner() {
  const wish = hf.items.filter(i => i.suggest), open = $("cl-body").querySelector("details")?.open;
  put("cl-tools", el("button", {class: wish.length && !hsel.size ? "primary" : "", disabled: !wish.length, onclick: () => { hsel.clear(); toggle(hsel, wish.map(i => i.id), true); drawCleaner(); }}, `Pick suggested (${size(sum(outer(wish), i => i.size))})`),
    el("button", {disabled: hf.running, onclick: act2(() => api("/api/home/scan", {}))}, "Check again"), el("span", {class: "note"}, hf.running ? hf.step : hf.error || (hf.finished ? `Checked ${date(hf.finished)}` : "")));
  const groups = new Map();
  for (const i of hf.items) (groups.get(i.group) || groups.set(i.group, []).get(i.group)).push(i);
  const keep = groups.get("Keep") || [];
  groups.delete("Keep");
  put("cl-body", !hf.items.length ? el("p", {class: "empty"}, hf.running ? "Measuring your hidden folders. This takes a minute or two the first time." : "Nothing found.") : null,
    [...groups].map(([g, rows]) => {
      const box = el("input", {type: "checkbox", checked: rows.every(i => hsel.has(i.id)), "aria-label": `Pick all in ${g}`, onchange: e => { toggle(hsel, rows.map(i => i.id), e.target.checked); drawCleaner(); }});
      box.indeterminate = !box.checked && rows.some(i => hsel.has(i.id));
      return [el("div", {class: "group"}, box, el("span", {}, g, el("small", {}, `. ${ABOUT[g]}`)), el("span", {class: "n"}, size(sum(outer(rows), i => i.size)))),
        rows.map(i => el("label", {class: "row" + (hsel.has(i.id) ? " on" : ""), "data-id": i.id, "data-set": "home"}, el("input", {type: "checkbox", checked: hsel.has(i.id), onchange: e => { toggle(hsel, [i.id], e.target.checked); drawCleaner(); }}),
          el("span", {}, el("b", {}, i.name), i.tags.map(tagEl), el("small", {}, i.why), el("small", {}, i.where)), el("span", {class: "end n"}, size(i.size), i.last ? el("small", {}, `Changed ${date(i.last)}`) : null)))];
    }),
    keep.length ? el("details", {open: !!open}, el("summary", {}, `Locked, ${count(keep.length, "item")} to keep`), keep.map(i => el("div", {class: "row locked"}, el("span", {}), el("span", {}, el("b", {}, i.name), el("small", {}, i.why)), el("span", {class: "end n"}, size(i.size))))) : null);
  const c = hPicked(), busy = !!active();
  put("cl-foot", c.length ? [el("span", {class: "sum"}, el("b", {}, `${count(c.length, "item")}, ${size(sum(c, i => i.size))}`), " ", el("button", {class: "quiet", onclick: () => { hsel.clear(); drawCleaner(); }}, "Clear")),
    c.length === 1 ? el("button", {"data-mac": "", onclick: act2(() => api("/api/home/reveal", {id: c[0].id}))}, "Show in Finder") : null,
    el("button", {disabled: busy || !homeDest()?.connected, title: homeDest()?.connected ? null : "Connect or choose a target drive first", onclick: () => askClean("archive")}, "Move to drive"),
    el("button", {class: "primary", disabled: busy, onclick: () => askClean("trash")}, "Move to Trash")]
    : el("span", {class: "sum"}, "Tick what should go. Nothing is removed until you confirm."));
}
const outer = list => { const inside = new Set(list.flatMap(i => i.holds || [])); return list.filter(i => !inside.has(i.id)); };
const homeDest = () => destOf(hf.items[0]);
const act2 = fn => async () => { try { await fn(); } catch (e) { toast(e.message); } openCleaner(); poll(); };

function askClean(what) {
  const c = hPicked(), signs = c.filter(i => i.tags.includes("May hold sign-ins")), unknown = c.filter(i => i.group === "Not recognised"), bin = what === "trash";
  dialog(el("h2", {}, bin ? `Move ${count(c.length, "item")} to the Trash` : `Move ${count(c.length, "item")} to ${homeDest().name}`),
    el("p", {}, bin ? `Frees about ${size(sum(c, i => i.size))} once you empty the Trash. Hidden items stay hidden there: press Command, Shift and . in Finder to see them.` : "Each copy is checked, then the original goes to the Trash."),
    signs.length ? el("p", {class: "warn"}, `May hold sign-ins or keys: ${signs.map(i => i.name).join(", ")}. You might have to sign in again.`) : null,
    unknown.length ? el("p", {class: "warn"}, `Not recognised: ${unknown.map(i => i.name).join(", ")}.`) : null, listOf(c, i => i.size),
    el("div", {class: "end-row"}, closeBtn(), el("button", {class: "primary", onclick: act2(async () => { $("dlg").close(); await api("/api/home/clean", {ids: c.map(i => i.id), do: what}); hsel.clear(); })}, bin ? "Move to Trash" : "Move to drive")));
}
