/* Holds a file selection / drop until it has been checked, then replays it (allowed) or
   discards it (blocked). The page never sees a blocked file. File contents stay here. */
(function (root) {
  "use strict";
  var DEFAULT_MAX_MB = 50;

  /* deps: check(files) -> {decisions}, hash(file) -> hex, maxBytes() -> number, notify(lines, title) */
  function install(win, deps) {
    var ours = new WeakSet();     // events we replayed ourselves
    var pending = new Map();      // file input -> File[] being checked
    var watched = new WeakSet();  // shadow roots

    function isFileInput(el) { return !!el && el.tagName === "INPUT" && el.type === "file"; }
    function origin(e) { return (e.composedPath && e.composedPath()[0]) || e.target; }
    function stop(e) { e.stopImmediatePropagation(); e.stopPropagation(); }
    function emit(target, event) { ours.add(event); target.dispatchEvent(event); return event; }
    function same(a, b) { return a.length === b.length && a.every(function (f, i) { return f === b[i]; }); }

    async function describe(file) {
      var out = { name: file.name, size: file.size };
      try {
        if (file.size <= await deps.maxBytes()) out.sha256 = await deps.hash(file);
      } catch (e) { /* unreadable: decided by name */ }
      return out;
    }

    /* Returns the blocked decisions; any failure of ours means "allow" (never break the page). */
    async function blockedAmong(files) {
      try {
        var described = [];
        for (var i = 0; i < files.length; i++) described.push(await describe(files[i]));
        var result = await deps.check(described);
        return ((result && result.decisions) || []).filter(function (d) { return d.allow === false; });
      } catch (e) {
        return [];
      }
    }

    function tell(blocked) {
      try {
        deps.notify(blocked.map(function (d) { return d.name + ": " + d.reason; }),
          "SentinelTrace blocked this upload. None of the selected files were passed to the page.");
      } catch (e) { /* the block stands even if the message cannot be drawn */ }
    }

    function replaySelection(input) {
      emit(input, new win.Event("input", { bubbles: true, composed: true }));
      emit(input, new win.Event("change", { bubbles: true }));
    }

    function onSelect(e) {
      try {
        if (ours.has(e)) return;
        var input = origin(e);
        if (!isFileInput(input)) return;
        var files = Array.from(input.files || []);
        if (!files.length) return;
        // "change" does not leave shadow roots, so listen there too.
        var shadow = input.getRootNode && input.getRootNode();
        if (shadow && shadow.host && !watched.has(shadow)) {
          watched.add(shadow);
          shadow.addEventListener("change", onSelect, true);
        }
        stop(e);
        var current = pending.get(input);
        if (current && same(current, files)) return;
        pending.set(input, files);
        blockedAmong(files).then(function (blocked) {
          if (pending.get(input) !== files) return;   // a newer selection replaced this one
          pending.delete(input);
          if (blocked.length) { input.value = ""; tell(blocked); }
          else replaySelection(input);
        }).catch(function () { pending.delete(input); });
      } catch (err) { /* never throw into the page */ }
    }

    function onDrop(e) {
      try {
        if (ours.has(e)) return;
        var data = e.dataTransfer;
        var files = Array.from((data && data.files) || []);
        if (!files.length) return;
        // Folders cannot be rebuilt for the replay, so folder drops pass unchecked (see README).
        var folder = Array.from(data.items || []).some(function (item) {
          var entry = item.webkitGetAsEntry && item.webkitGetAsEntry();
          return entry && entry.isDirectory;
        });
        if (folder) return;
        var replay = new win.DataTransfer();   // build now: the original is emptied after this event
        files.forEach(function (f) { replay.items.add(f); });
        Array.from(data.types || []).forEach(function (t) {
          if (t !== "Files") replay.setData(t, data.getData(t));
        });
        var target = origin(e);
        var init = { bubbles: true, cancelable: true, composed: true, dataTransfer: replay,
          clientX: e.clientX, clientY: e.clientY, screenX: e.screenX, screenY: e.screenY,
          ctrlKey: e.ctrlKey, shiftKey: e.shiftKey, altKey: e.altKey, metaKey: e.metaKey };
        e.preventDefault();
        stop(e);
        blockedAmong(files).then(function (blocked) {
          if (blocked.length) {
            emit(target, new win.DragEvent("dragleave", init));   // let the page clear its drop highlight
            tell(blocked);
            return;
          }
          var replayed = emit(target, new win.DragEvent("drop", init));
          if (!replayed.defaultPrevented && isFileInput(target) && !target.disabled) {
            target.files = replay.files;   // the browser's own default for a drop on a file input
            replaySelection(target);
          }
        }).catch(function () {});
      } catch (err) { /* never throw into the page */ }
    }

    function onSubmit(e) {
      try {
        var waiting = Array.from(pending.keys()).some(function (input) { return input.form === e.target; });
        if (!waiting) return;
        e.preventDefault();
        stop(e);
        deps.notify([], "SentinelTrace is still checking the selected files. Submit again in a moment.");
      } catch (err) { /* never throw into the page */ }
    }

    // window + capture + document_start: runs before the page's own handlers, for inputs added at any time.
    win.addEventListener("input", onSelect, true);
    win.addEventListener("change", onSelect, true);
    win.addEventListener("drop", onDrop, true);
    win.addEventListener("submit", onSubmit, true);
  }

  function toast(lines, title) {
    var doc = document, box = doc.createElement("div");
    box.setAttribute("role", "alert");
    box.style.cssText = "all:initial;position:fixed;z-index:2147483647;top:16px;right:16px;max-width:420px;" +
      "max-height:60vh;overflow:auto;background:#7f1d1d;color:#fff;padding:14px 16px;border-radius:8px;" +
      "font:14px/1.45 system-ui,sans-serif;box-shadow:0 8px 24px rgba(0,0,0,.35);cursor:pointer";
    [title].concat(lines).forEach(function (text, i) {
      var p = doc.createElement("div");
      p.style.cssText = i ? "margin-top:8px;word-break:break-word" : "font-weight:700";
      p.textContent = text;
      box.appendChild(p);
    });
    box.title = "Click to dismiss";
    box.addEventListener("click", function () { box.remove(); });
    (doc.body || doc.documentElement).appendChild(box);
    setTimeout(function () { box.remove(); }, 12000);
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { install: install };
  } else if (root.chrome && root.chrome.runtime) {
    install(window, {
      check: function (files) { return chrome.runtime.sendMessage({ type: "st-check", files: files }); },
      hash: function (file) { return root.STSha256.hashBlob(file, root.crypto && root.crypto.subtle); },
      maxBytes: async function () {
        var s = await chrome.storage.local.get("maxHashMB");
        return (Number(s.maxHashMB) > 0 ? Number(s.maxHashMB) : DEFAULT_MAX_MB) * 1024 * 1024;
      },
      notify: toast
    });
  }
})(typeof globalThis !== "undefined" ? globalThis : this);
