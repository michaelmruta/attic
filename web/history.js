"use strict";
/* What was archived, removed and restored: a running graph in Overview, and the dated list in History. */
let hist = null, didOnly = "";
const DID = {archived: "Moved to drive", trashed: "Moved to Trash", deleted: "Deleted for good", restored: "Brought back", synced: "Synced", forgotten: "Deleted from drive", packed: "Compressed", transferred: "Moved between drives", copied: "Copied to another drive", adopted: "Added from a drive", merged: "Merged folders", organised: "Organised"};
const KINDS = {...CATS, home: "Home folder", sims: "Simulators"};
const BANDS = [["archived", "Moved to drive", "#2f74e0"], ["trashed", "Moved to Trash", "#dd5d33"], ["deleted", "Deleted for good", "#8b55d9"]];
const byWhat = () => ui?.histBy === "session" ? "session" : "day";
const clock = t => new Date(t * 1000).toLocaleTimeString(undefined, {hour: "numeric", minute: "2-digit"});
const stepName = s => byWhat() === "day" ? date(s.start) : `${date(s.start)}, ${clock(s.start)}${s.end - s.start > 59 ? " to " + clock(s.end) : ""}`;
const bySwitch = redraw => el("div", {class: "seg", role: "radiogroup", "aria-label": "Show by"}, [["day", "By day"], ["session", "By session"]].map(([v, t]) => el("button", {role: "radio", "aria-checked": String(byWhat() === v), onclick: () => { remember({histBy: v}); redraw(); }}, t)));

/* ---------- the graph in Overview ---------- */
let progressAsked = 0;
async function drawProgress() {
  const mine = ++progressAsked;
  try { hist = await api("/api/history"); } catch { return; }
  if (mine === progressAsked) paintProgress();
}
function paintProgress() {
  const steps = (byWhat() === "day" ? hist.days : hist.sessions).filter(s => s.archived || s.trashed || s.deleted || s.restored);
  const head = el("div", {class: "head"}, el("h2", {}, "Cleaned up over time"), steps.length ? bySwitch(paintProgress) : null, hist.total ? el("button", {onclick: () => go("history")}, "See every item") : null);
  if (!steps.length) return put("progress", head, el("p", {style: "margin-bottom:0"}, "Nothing yet. The graph starts with the first thing you move or remove."));
  put("progress", head, el("p", {}, `${size(hist.cleaned)} since ${date(hist.since)}. Bringing something back takes it off the blue part.`),
    el("div", {class: "totals"}, ["archived", "trashed", "deleted", "restored"].filter(k => hist.totals[k]).map(k => el("div", {}, el("span", {}, DID[k]), el("b", {class: "n"}, size(hist.totals[k].bytes)), el("small", {}, count(hist.totals[k].count, "item"))))),
    areaChart(steps), el("div", {class: "key"}, BANDS.filter(([k]) => hist.totals[k]).map(([, t, c]) => el("span", {}, el("span", {class: "sw", style: `background:${c}`}), t))));
}
function areaChart(steps) {
  const W = 960, H = 260, L = 64, R = 12, T = 12, B = 28, run = {archived: 0, trashed: 0, deleted: 0};
  // Each point is the running total; the climb between two points is what that day or session changed.
  const pts = [{...run}, ...steps.map(s => { run.archived = Math.max(0, run.archived + s.archived - s.restored); run.trashed += s.trashed; run.deleted += s.deleted; return {...run, step: s}; })];
  const t0 = steps[0].start, t1 = steps.at(-1).start, timed = byWhat() === "day" && t1 > t0;
  const first = timed ? t0 - Math.max(DAY, (t1 - t0) * .06) : 0;
  const x = i => L + (W - L - R) * (timed ? ((i ? pts[i].step.start : first) - first) / (t1 - first) : i / (pts.length - 1));
  const top = Math.max(...pts.map(p => p.archived + p.trashed + p.deleted), 1), unit = 1024 ** Math.floor(Math.log(top) / Math.log(1024));
  const raw = top / unit / 4, mag = 10 ** Math.floor(Math.log10(raw)), tick = [1, 2, 2.5, 5, 10].map(m => m * mag).find(m => m >= raw) * unit, max = Math.ceil(top / tick) * tick;
  const y = v => T + (H - T - B) * (1 - v / max);
  const chart = svg("svg", {id: "area", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `Running total of cleaned up space, now ${size(top)}. The same numbers are listed in History.`});
  for (let v = 0; v <= max + 1; v += tick) { chart.append(svg("line", {class: "grid", x1: L, x2: W - R, y1: y(v), y2: y(v)})); const t = svg("text", {x: L - 8, y: y(v) + 4, "text-anchor": "end"}); t.textContent = v ? size(v) : "0"; chart.append(t); }
  const base = pts.map(() => 0);
  for (const [k, , c] of BANDS) {
    if (!pts.some(p => p[k])) continue;
    const low = base.map((b, i) => `${x(i)},${y(b)}`), high = pts.map((p, i) => `${x(i)},${y(base[i] += p[k])}`);
    chart.append(svg("polygon", {class: "band", points: [...high, ...low.reverse()].join(" "), style: `fill:${c}`}), svg("polyline", {class: "edge", points: high.join(" "), style: `stroke:${c}`}));
  }
  const ends = pts.length === 2 ? [1] : [1, pts.length - 1];
  for (const i of ends) { const t = svg("text", {x: x(i), y: H - 8, "text-anchor": i === pts.length - 1 ? "end" : "middle"}); t.textContent = date(pts[i].step.start); chart.append(t); }
  const cross = svg("line", {class: "cross", y1: T, y2: H - B, visibility: "hidden"}), dot = svg("circle", {class: "dot", r: 5, visibility: "hidden", style: "fill:var(--ink)"});
  chart.append(cross, dot);
  chart.addEventListener("mousemove", e => {
    const at = (e.clientX - chart.getBoundingClientRect().left) * W / chart.getBoundingClientRect().width;
    let i = 1; for (let n = 2; n < pts.length; n++) if (Math.abs(x(n) - at) < Math.abs(x(i) - at)) i = n;
    const s = pts[i].step, tip = $("tip");
    for (const [a, v] of [["x1", x(i)], ["x2", x(i)], ["visibility", "visible"]]) cross.setAttribute(a, v);
    for (const [a, v] of [["cx", x(i)], ["cy", y(base[i])], ["visibility", "visible"]]) dot.setAttribute(a, v);
    tip.textContent = [stepName(s), ...BANDS.filter(([k]) => s[k]).map(([k, t]) => `${t}: +${size(s[k])}`), s.restored ? `Restored: \u2212${size(s.restored)}` : "", `Total so far: ${size(base[i])}`].filter(Boolean).join("\n");
    tip.hidden = false; tip.style.left = Math.min(e.clientX + 14, innerWidth - tip.offsetWidth - 8) + "px"; tip.style.top = Math.min(e.clientY + 14, innerHeight - tip.offsetHeight - 8) + "px";
  });
  chart.addEventListener("mouseleave", () => { $("tip").hidden = true; cross.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden"); });
  return chart;
}

/* ---------- the list ---------- */
async function openHistory() { try { hist = await api("/api/history"); drawHistory(); } catch (e) { toast(e.message); } }
function drawHistory() {
  const t = hist.totals;
  $("hi-lead").textContent = hist.total ? `${size(hist.cleaned)} cleaned up since ${date(hist.since)}. Space from the Trash comes back once you empty it.` : "Everything you move, remove or bring back is listed here with its date, starting now.";
  if (!hist.total) return put("hi-body");
  const rows = hist.entries.filter(e => !didOnly || e.did === didOnly).slice(0, 400), steps = [...byWhat() === "day" ? hist.days : hist.sessions].reverse();
  const sets = steps.map(s => [s, rows.filter(e => e.t >= s.start && e.t <= s.end)]).filter(([, es]) => es.length);
  put("hi-body",
    el("div", {class: "totals"}, Object.entries(DID).filter(([k]) => t[k]).map(([k, label]) => el("button", {"aria-pressed": String(didOnly === k), onclick: () => { didOnly = didOnly === k ? "" : k; drawHistory(); }},
      el("span", {}, label), el("b", {class: "n"}, t[k].bytes ? size(t[k].bytes) : t[k].count.toLocaleString()), el("small", {}, t[k].bytes ? count(t[k].count, "item") : t[k].count === 1 ? "time" : "times")))),
    bySwitch(drawHistory),
    sets.map(([s, es]) => { const up = s.archived + s.trashed + s.deleted; return [el("h2", {class: "day"}, stepName(s), el("span", {class: "note", style: "font-weight:400"}, [up ? ` ${size(up)} cleaned up` : "", s.restored ? ` ${size(s.restored)} restored` : ""].filter(Boolean).join(","))),
      el("table", {style: "margin:0"}, el("tbody", {}, es.map(e => el("tr", {}, el("td", {style: "width:90px"}, clock(e.t)), el("td", {style: "width:160px"}, DID[e.did] || e.did),
        el("td", {}, e.name, el("small", {}, [KINDS[e.category], e.from ? `from ${e.from} to ${e.drive}` : e.drive ? `${e.did === "restored" ? "from" : "on"} ${e.drive}` : "", e.count ? count(e.count, "file") : ""].filter(Boolean).join(", "))), el("td", {class: "n"}, e.bytes ? size(e.bytes) : "", e.undone ? el("small", {}, "Put back") : e.canUndo && !state.device?.look ? el("button", {class: "mini", onclick: attempt(async () => { await api("/api/putback", {entry: e.u}); toast(`${e.name} is back where it was.`, true); openHistory(); })}, "Undo") : null)))))]; }),
    hist.total > rows.length && !didOnly ? el("p", {class: "empty"}, `Showing the latest ${rows.length} of ${hist.total}.`) : null);
}
