/* JS port of Policy.decide (engine/protect/policy.py) plus the offline fallback. Pure. */
(function (root) {
  "use strict";
  var OFFLINE = " (Decided offline: the SentinelTrace server could not be reached.)";

  /* Python fnmatch: * ? [seq] [!seq]; everything else literal. */
  function globToRegExp(pat) {
    var out = "", i = 0, n = pat.length;
    while (i < n) {
      var c = pat[i++];
      if (c === "*") out += "[\\s\\S]*";
      else if (c === "?") out += "[\\s\\S]";
      else if (c === "[") {
        var j = i;
        if (pat[j] === "!") j++;
        if (pat[j] === "]") j++;
        while (j < n && pat[j] !== "]") j++;
        if (j >= n) { out += "\\["; continue; }
        var set = pat.slice(i, j).replace(/\\/g, "\\\\");
        i = j + 1;
        if (set[0] === "!") set = "^" + set.slice(1);
        else if (set[0] === "^") set = "\\" + set;
        out += "[" + set + "]";
      } else out += c.replace(/[.+^${}()|\]\\]/g, "\\$&");
    }
    return new RegExp("^" + out + "$");
  }

  /* policy: {hashes: [sha256], name_patterns: [glob]} */
  function decide(policy, name, sha256) {
    var digest = String(sha256 || "").trim().toLowerCase();
    var hashes = (policy && policy.hashes) || [];
    if (digest && hashes.some(function (h) { return String(h).toLowerCase() === digest; })) {
      return { name: name, allow: false, rule: "hash",
        reason: "Blocked: this file is registered as secret. Renaming does not change that." };
    }
    var base = String(name || "").replace(/\\/g, "/").split("/").pop().toLowerCase();
    var patterns = (policy && policy.name_patterns) || [];
    for (var i = 0; i < patterns.length; i++) {
      if (globToRegExp(String(patterns[i]).toLowerCase()).test(base)) {
        return { name: name, allow: false, rule: "pattern",
          reason: "Blocked: the file name matches the secret-file pattern '" + patterns[i] + "'." };
      }
    }
    return { name: name, allow: true, rule: "", reason: "" };
  }

  /* With an empty cache nothing matches, so everything is allowed: we cannot know. */
  function offlineDecide(cache, files) {
    return files.map(function (f) {
      var d = decide(cache, f.name, f.sha256);
      if (!d.allow) d.reason += OFFLINE;
      return d;
    });
  }

  /* askServer(files) resolves to decisions or rejects (network, timeout, 401, ...). */
  async function resolveDecisions(askServer, cache, files) {
    try {
      var decisions = await askServer(files);
      if (!Array.isArray(decisions) || decisions.length !== files.length ||
          !decisions.every(function (d) { return d && typeof d.allow === "boolean"; })) throw new Error("bad response");
      return { decisions: decisions, offline: false };
    } catch (e) {
      return { decisions: offlineDecide(cache, files), offline: true };
    }
  }

  var lib = { globToRegExp: globToRegExp, decide: decide, offlineDecide: offlineDecide, resolveDecisions: resolveDecisions };
  root.STDecision = lib;
  if (typeof module !== "undefined" && module.exports) module.exports = lib;
})(typeof globalThis !== "undefined" ? globalThis : this);
