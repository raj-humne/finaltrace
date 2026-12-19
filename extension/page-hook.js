/* Runs in the page's own world. Many upload buttons create a file input that is never added to
   the document; its events would never reach the content script. Attach it (hidden) first. */
(function () {
  "use strict";
  var proto = HTMLInputElement.prototype;
  ["click", "showPicker"].forEach(function (method) {
    var original = proto[method];
    if (!original) return;
    proto[method] = function () {
      try {
        if (this.type === "file" && !this.isConnected && document.documentElement) {
          this.style.display = "none";
          document.documentElement.appendChild(this);
        }
      } catch (e) { /* behave as before */ }
      return original.apply(this, arguments);
    };
  });
})();
