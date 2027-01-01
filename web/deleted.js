"use strict";
/* Everything Attic took away, where it was, and where it is now. */
const GONE_NOW = {trash: "In the Trash", drive: "On a drive", gone: "Deleted for good", back: "Put back", unknown: "Attic cannot look in the Trash"};
let goneRows = [], goneNow = "", goneCat = "", goneText = "", goneSort = "t", goneShown = 300;
async function openGone() { try { goneRows = (await api("/api/deleted")).rows; drawGone(); } catch (e) { toast(e.message); } }
function goneList(skip) {
  const q = goneText.trim().toLowerCase();
  return goneRows.filter(r => (skip === "now" || !goneNow || r.now === goneNow) && (!goneCat || r.category === goneCat) && (!q || [r.name, ...r.paths, r.copy || ""].join(" ").toLowerCase().includes(q)))
    .sort((a, b) => goneSort === "name" ? a.name.localeCompare(b.name, undefined, {numeric: true}) : b[goneSort] - a[goneSort]);
}
function drawGone() {
  const left = goneRows.filter(r => r.now !== "back"), redraw = () => { goneShown = 300; drawGone(); };
  $("gone-lead").textContent = left.length ? `${count(left.length, "item")}, ${size(sum(left, r => r.size))}, since ${date(Math.min(...goneRows.map(r => r.t)))}. Only what Attic deleted; things you delete in Finder are not listed.` : "Nothing yet. Whatever Attic deletes is listed here, with where it was.";
  if (!goneRows.length) { put("gone-tools"); return put("gone-body"); }
  if (!$("gone-q")) put("gone-tools", el("input", {id: "gone-q", type: "search", placeholder: "Name or folder", "aria-label": "Search deleted files", oninput: e => { goneText = e.target.value; redraw(); }}), el("span", {id: "gone-pills", class: "pills"}), el("select", {id: "gone-cat", "aria-label": "Category", onchange: e => { goneCat = e.target.value; redraw(); }}));
  const near = goneList("now"), kinds = [...new Set(goneRows.map(r => r.category))];
  put("gone-pills", [["", "All"], ...Object.entries(GONE_NOW)].map(([k, t]) => [k, t, near.filter(r => !k || r.now === k).length]).filter(([k, , n]) => !k || n || k === goneNow).map(([k, t, n]) => el("button", {"aria-pressed": String(goneNow === k), onclick: () => { goneNow = k; redraw(); }}, `${t} (${n.toLocaleString()})`)));
  put("gone-cat", [["", "All categories"], ...kinds.map(k => [k, KINDS[k] || k])].map(([v, t]) => el("option", {value: v, selected: v === goneCat}, t)));
  const list = goneList(), head = (k, t, cls) => el("th", {class: cls || "", "aria-sort": goneSort === k ? (k === "name" ? "ascending" : "descending") : "none"}, el("button", {class: "quiet", onclick: () => { goneSort = k; redraw(); }}, t, goneSort === k ? el("span", {class: "sort" + (k === "name" ? "" : " down")}) : null));
  put("gone-body", list.length ? el("table", {}, el("thead", {}, el("tr", {}, head("t", "When"), head("name", "Item"), el("th", {}, "Where it is now"), head("size", "Size", "n"))),
    el("tbody", {}, list.slice(0, goneShown).map(goneRow))) : el("p", {class: "empty"}, "Nothing matches."),
    list.length > goneShown ? el("button", {style: "margin-top:14px", onclick: () => { goneShown += 600; drawGone(); }}, `Show more (${(list.length - goneShown).toLocaleString()} left)`) : null);
}
function goneRow(r) {
  const copy = r.copy && archive.find(a => a.drive === r.copy && a.name === r.name), look = state.device?.look;
  const paths = r.paths.length > 1 ? el("details", {}, el("summary", {}, `${count(r.paths.length + r.more, "file or folder", "files and folders")}, from ${r.paths[0]}`), el("ul", {}, r.paths.map(p => el("li", {}, p)), r.more ? el("li", {}, `and ${r.more.toLocaleString()} more`) : null)) : el("small", {}, r.paths[0] || (r.did === "forgotten" ? `The copy on ${r.copy_of || "a drive"}` : ""));
  return el("tr", {}, el("td", {class: "when"}, date(r.t), el("small", {}, clock(r.t))), el("td", {}, r.name, paths),
    el("td", {class: "now"}, el("span", {class: "tag now-" + r.now}, r.now === "drive" ? `On ${r.copy}` : GONE_NOW[r.now]), r.now === "trash" && r.copy ? el("small", {}, `Also on ${r.copy}`) : null, r.again ? el("small", {}, "There is something at that place again") : null,
      !look && r.canUndo ? el("button", {class: "mini", onclick: attempt(async () => { await api("/api/putback", {entry: r.u}); toast(`${r.name} is back where it was.`, true); openGone(); })}, "Put back") : null,
      !look && r.now === "drive" && copy?.connected && !copy.missing ? el("button", {class: "mini", onclick: attempt(() => restore([copy]))}, "Bring back to this Mac") : null),
    el("td", {class: "n"}, r.size ? size(r.size) : ""));
}
