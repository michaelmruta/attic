"use strict";
/* Using Attic from an iPad, and the folder picker shown there. */
let devs = null, devTimer, qr = null;
async function loadDevices(change) {
  clearTimeout(devTimer);
  if (state.device) return;
  try {
    const before = JSON.stringify([devs?.on, devs?.code?.code, devs?.devices.length]);
    devs = await api("/api/remote", change);
    if (!devs.code) qr = null; else if (qr?.code !== devs.code.code) { try { qr = {code: devs.code.code, rows: (await api("/api/qr")).rows}; } catch { qr = null; } }
    if (change || before !== JSON.stringify([devs.on, devs.code?.code, devs.devices.length])) drawPrefs();
  } catch (e) { toast(e.message); }
  if (devs?.code && $("prefs").open) devTimer = setTimeout(loadDevices, 2000);  // notice when the device is in
}
function drawQr(rows) {
  const n = rows.length, s = svg("svg", {viewBox: `-2 -2 ${n + 4} ${n + 4}`, class: "qr", role: "img", "aria-label": "QR code with the address and code", "shape-rendering": "crispEdges"});
  s.append(svg("rect", {x: -2, y: -2, width: n + 4, height: n + 4, fill: "#fff"}), svg("path", {fill: "#000", d: rows.map((r, y) => [...r].map((c, x) => c === "1" ? `M${x} ${y}h1v1h-1z` : "").join("")).join("")}));
  return s;
}
function devicesSection() {
  if (state.device) return el("section", {}, el("h3", {}, "This device"), el("p", {}, `Connected as ${state.device.name}. ${state.device.look ? "It may look but not change anything." : "It can do everything the Mac can."} Devices are managed in Attic on the Mac.`));
  const d = devs, set = body => () => loadDevices(body);
  return el("section", {}, el("h3", {}, "Use it from an iPad"), el("p", {}, "Opens Attic in Safari on another device on the same network. Encrypted, and only devices you add here get in."),
    !d ? el("p", {class: "note"}, "One moment") : !d.on ? el("button", {onclick: set({do: "on"})}, "Turn on") : [
      d.code ? el("div", {class: "pairing"}, qr ? drawQr(qr.rows) : null, el("div", {}, el("p", {}, "Point the iPad's camera at this, or open ", el("b", {class: "sel"}, d.address), " in Safari and type the code."), el("b", {class: "code"}, d.code.code.slice(0, 4) + " " + d.code.code.slice(4)),
        el("p", {class: "note"}, "Safari warns once that it does not know this Mac. Choose Show Details, then visit this website. The code works once, for 10 minutes."),
        el("label", {}, el("input", {type: "checkbox", checked: d.code.look, onchange: e => loadDevices({do: "code", look: e.target.checked})}), el("span", {}, "May look but not change anything")),
        el("details", {}, el("summary", {}, "It does not open"), el("p", {}, d.others.length ? `Try ${d.others.join(" or ")}. ` : "This Mac is not on a network. ", "Both need the same Wi-Fi, and guest networks often block this. Keep Attic open and the Mac awake."), el("p", {class: "print"}, "Certificate fingerprint, if you want to compare it in Safari: ", d.fingerprint)))) : null,
      d.devices.map(x => el("div", {class: "pair"}, el("span", {}, x.name, el("small", {}, `${x.look ? "May only look. " : ""}Last here ${ago(x.seen)}`)), el("button", {class: "quiet", onclick: set({do: "look", id: x.id, look: !x.look})}, x.look ? "Allow changes" : "Only look"), el("button", {onclick: set({do: "remove", id: x.id})}, "Remove"))),
      el("div", {class: "pair"}, el("button", {class: d.devices.length || d.code ? "" : "primary", onclick: set({do: "code"})}, d.code ? "New code" : "Add a device"), el("button", {class: "quiet", onclick: set({do: "off"})}, "Turn off"))]);
}

/** A folder picker on the page. Resolves to a path, or null. */
function pickFolder() {
  return new Promise(resolve => {
    let answer = null;
    const open = async path => {
      let r;
      try { r = await api("/api/browse?path=" + encodeURIComponent(path)); } catch (e) { return toast(e.message); }
      put("folder", el("h2", {}, r.path ? r.path.split("/").pop().replace("~", "Home folder") : "Choose a folder"), r.path ? el("p", {class: "note"}, r.path) : null,
        el("div", {class: "folders"}, r.up !== null ? el("button", {onclick: () => open(r.up)}, "Back") : null, r.folders.map(([n, p]) => el("button", {onclick: () => open(p)}, n)), r.folders.length ? null : el("p", {class: "empty"}, "No folders in here.")),
        el("div", {class: "end-row"}, el("button", {onclick: () => $("folder").close()}, "Cancel"), el("button", {class: "primary", disabled: !r.path, onclick: () => { answer = r.path; $("folder").close(); }}, "Use this folder")));
      if (!$("folder").open) $("folder").showModal();
    };
    $("folder").addEventListener("close", () => resolve(answer), {once: true});
    open("");
  });
}
