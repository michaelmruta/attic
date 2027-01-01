"use strict";
/* Overview: the pie of the whole disk, and bars for what is inside the chosen slice. */
const ORDER = [["models", "AI models"], ["sims", "Simulators"], ["apps", "Apps"], ["projects", "Projects"], ["files", "Files"], ["rebuildable", "Rebuildable"], ["other", "macOS and everything else"], ["free", "Free"]];
const FILL = {other: "var(--ink2)", free: "var(--line)", synced: "var(--sims)", aside: "var(--rebuildable)"}, fillOf = k => FILL[k] || `var(--${k})`;
let slice = "models", askedSims = false;
const svg = (tag, attrs) => { const e = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const k in attrs) e.setAttribute(k, attrs[k]); return e; };

function openHome() {
  drawHome(); drawQuick(); drawCare($("care")); drawProgress();
  if (askedSims || sims) return;
  askedSims = true;
  api("/api/sims").then(r => { if (!sims && !simsBusy) { sims = r; simKeep = new Set(ui?.simKeep?.length ? ui.simKeep : r.keep); needSystems(); } if (view === "home") drawHome(); }).catch(() => {});
}

const inProject = i => i.category === "rebuildable" && i.group === "Project dependencies";
function parts() {
  const v = {}, d = state.disk;
  for (const c in CATS) v[c] = sum(items.filter(i => i.category === c && !inProject(i)), recoverable);
  v.sims = sims ? sum([...sims.devices, ...sims.systems], x => x.size) : 0;
  v.free = d.free;
  v.other = Math.max(0, d.total - sum(Object.values(v), x => x));
  return v;
}

/** [label, bytes, what a click opens] for the bars, largest first, with the tail folded into one. */
function insides(k) {
  const mine = items.filter(i => i.category === k), go = (group, q = "") => () => {
    cat = k; only = null; $("q").value = q;
    if (TABBED.includes(k)) setGroup(group);
    remember({cat, view: "move"}); show("move"); drawMac(); $("items").scrollTop = 0;
  };
  const by = (list, key, open) => { const m = new Map(); for (const i of list) m.set(key(i), (m.get(key(i)) || 0) + (recoverable(i) || 0)); return [...m].map(([n, b]) => [n, b, open(n)]); };
  let rows = k === "sims" ? by([...sims?.devices || [], ...sims?.systems || []], x => x.os, () => () => { show("sims"); remember({view}); })
    : k === "models" ? by(mine, i => i.group, g => go("", ["Ollama"].includes(g) ? g : ""))
    : k === "rebuildable" ? by(mine.filter(i => !inProject(i)), i => i.group, () => go(""))
    : by(mine, keyOf, g => go(g));
  rows = rows.filter(r => r[1] > 0).sort((a, b) => b[1] - a[1]);
  if (rows.length > 10) { const rest = rows.slice(9); rows = [...rows.slice(0, 9), [`${rest.length} smaller ones`, sum(rest, r => r[1]), go("")]]; }
  return rows;
}

/** The pie with its table. order: [key, name], v: bytes per key, now: the chosen one, pick: called with a key. */
function drawPie(pie, legend, order, v, total, now, pick) {
  const focus = document.activeElement?.dataset?.slice;
  const R = 130, placed = [], shown = order.filter(([k]) => v[k] > 0);
  pie.replaceChildren(); legend.replaceChildren();
  let a = -Math.PI / 2;
  for (const [k, name] of shown) {
    const share = v[k] / total, b = a + share * 2 * Math.PI, m = (a + b) / 2, pull = k === now ? 10 : 0, x = pull * Math.cos(m), y = pull * Math.sin(m), at = t => `${x + R * Math.cos(t)} ${y + R * Math.sin(t)}`;
    const text = `${name}: ${gb(v[k])} (${(share * 100).toFixed(1)}%)`;
    const p = svg("path", {d: `M${x} ${y}L${at(a)}A${R} ${R} 0 ${b - a > Math.PI ? 1 : 0} 1 ${at(b)}Z`, style: `fill:${fillOf(k)}`, tabindex: 0, role: "button", "aria-pressed": k === now, "aria-label": text, "data-slice": k});
    const row = el("tr", {class: k === now ? "sel" : ""}, el("td", {}, el("button", {"aria-pressed": String(k === now)}, el("span", {class: "sw", style: `background:${fillOf(k)}`}), name)), el("td", {class: "n"}, gb(v[k])), el("td", {class: "n"}, (share * 100).toFixed(1) + "%"));
    const hot = on => () => { pie.classList.toggle("dim", on); p.classList.toggle("hot", on); row.classList.toggle("hot", on); if (!on) $("tip").hidden = true; };
    for (const e of [p, row]) { e.addEventListener("mouseenter", hot(true)); e.addEventListener("mouseleave", hot(false)); e.addEventListener("click", () => { $("tip").hidden = true; pie.classList.remove("dim"); pick(k); }); }
    p.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(k); } });
    p.addEventListener("mousemove", e => { const t = $("tip"); t.hidden = false; t.textContent = text; t.style.left = Math.min(e.clientX + 14, innerWidth - t.offsetWidth - 8) + "px"; t.style.top = e.clientY + 14 + "px"; });
    pie.append(p); legend.append(row);
    if (share >= .015) {
      let lx = x + 165 * Math.cos(m); const ly = y + 156 * Math.sin(m) + 5;
      while (placed.some(q => Math.abs(q[0] - lx) < 56 && Math.abs(q[1] - ly) < 16) && Math.abs(lx) < 176) lx += Math.cos(m) < 0 ? -3 : 3;
      placed.push([lx, ly]);
      const t = svg("text", {x: lx, y: ly}); t.textContent = gb(v[k]); pie.append(t);
    }
    a = b;
  }
  if (focus) pie.querySelector(`[data-slice="${focus}"]`)?.focus();
}

const gb = n => n >= 100 * GB || n < GB ? size(n) : (n / GB).toFixed(n < 10 * GB ? 1 : 0) + " GB";
function drawHome() {
  if (!state) return;
  const v = parts(), total = state.disk.total;
  $("home-h").textContent = `Your Mac is ${Math.round((total - state.disk.free) / total * 100)}% full`;
  $("home-sub").textContent = `${size(state.disk.free)} free of ${size(total)}. ` + (state.scan.running ? "Still looking, so the slices will grow." : state.scan.finished ? `Checked ${date(state.scan.finished)}.` : "");
  drawPie($("pie"), $("legend"), ORDER, v, total, slice, k => { slice = k; drawHome(); });
  const name = ORDER.find(([k]) => k === slice)[1];
  if (slice === "other" || slice === "free") {
    return put("inside", el("h2", {}, name), el("p", {}, slice === "free" ? "Archive or remove things and this slice grows once you empty the Trash." : "What remains after the other slices. Attic does not break this part down or touch it."));
  }
  const rows = insides(slice), deps = slice === "rebuildable" ? sum(items.filter(inProject), recoverable) : 0;
  put("inside", el("h2", {}, `Inside ${name}`), el("p", {}, rows.length ? "Click a bar to open it." + (deps ? ` Another ${size(deps)} of node_modules and similar is counted under Projects.` : "") : "Nothing found here yet."),
    rows.map(([label, bytes, open]) => el("button", {class: "hbar", onclick: open}, el("span", {}, label), el("i", {}, el("b", {style: `width:${bytes / rows[0][1] * 100}%;background:${fillOf(slice)}`})), el("span", {class: "n"}, gb(bytes)))));
}
