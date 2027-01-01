"use strict";
const $ = id => document.getElementById(id);
$("code").value = decodeURIComponent(location.hash.slice(1));
history.replaceState(null, "", "/pair");  // the code does not stay in the address bar
$("name").value = /iPad/.test(navigator.userAgent) || navigator.maxTouchPoints > 1 && /Mac/.test(navigator.userAgent) ? "iPad" : /iPhone/.test(navigator.userAgent) ? "iPhone" : /Mac/.test(navigator.userAgent) ? "Mac" : "My device";
$("f").onsubmit = async e => {
  e.preventDefault();
  $("msg").textContent = "";
  try {
    const r = await fetch("/api/pair", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({code: $("code").value, name: $("name").value})});
    const d = await r.json();
    if (!r.ok) throw new Error(d.error);
    location.replace("/");
  } catch (x) { $("msg").textContent = x.message; }
};
