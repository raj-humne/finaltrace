const $ = (id) => document.getElementById(id);
const link = (base) => { $("signin").href = base + "/api/v1/live-demo/console"; };

chrome.storage.local.get(["apiBase", "userId", "maxHashMB"]).then((s) => {
  $("apiBase").value = s.apiBase || "http://127.0.0.1:8000";
  $("userId").value = s.userId || "AA0000";
  $("maxHashMB").value = s.maxHashMB || 50;
  link($("apiBase").value);
});

$("f").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    const url = new URL($("apiBase").value);
    if (!/^https?:$/.test(url.protocol)) throw new Error("use an http or https URL");
    // Must be the first await: Chrome only allows the prompt directly after the click.
    const granted = await chrome.permissions.request({ origins: [`${url.protocol}//${url.hostname}/*`] });
    if (!granted) { $("status").textContent = "Not saved: permission for that address was declined."; return; }
    const apiBase = (url.origin + url.pathname).replace(/\/+$/, "");
    await chrome.storage.local.set({ apiBase, userId: $("userId").value.trim(), maxHashMB: Number($("maxHashMB").value) });
    link(apiBase);
    $("status").textContent = "Saved.";
  } catch (err) {
    $("status").textContent = "Not saved: " + err.message;
  }
});
