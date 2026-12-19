/* SHA-256 in plain JS (incremental), for pages where crypto.subtle is undefined (plain http). */
(function (root) {
  "use strict";
  var K = new Uint32Array([
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2]);

  function create() {
    var H = new Uint32Array([0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19]);
    var W = new Uint32Array(64), block = new Uint8Array(64), used = 0, total = 0;

    function compress(b, off) {
      var i, x, y;
      for (i = 0; i < 16; i++, off += 4) W[i] = (b[off] << 24) | (b[off + 1] << 16) | (b[off + 2] << 8) | b[off + 3];
      for (; i < 64; i++) {
        x = W[i - 15]; y = W[i - 2];
        W[i] = W[i - 16] + W[i - 7] + (((x >>> 7) | (x << 25)) ^ ((x >>> 18) | (x << 14)) ^ (x >>> 3)) +
          (((y >>> 17) | (y << 15)) ^ ((y >>> 19) | (y << 13)) ^ (y >>> 10));
      }
      var a = H[0], bb = H[1], c = H[2], d = H[3], e = H[4], f = H[5], g = H[6], h = H[7];
      for (i = 0; i < 64; i++) {
        var t1 = (h + (((e >>> 6) | (e << 26)) ^ ((e >>> 11) | (e << 21)) ^ ((e >>> 25) | (e << 7))) + ((e & f) ^ (~e & g)) + K[i] + W[i]) | 0;
        var t2 = ((((a >>> 2) | (a << 30)) ^ ((a >>> 13) | (a << 19)) ^ ((a >>> 22) | (a << 10))) + ((a & bb) ^ (a & c) ^ (bb & c))) | 0;
        h = g; g = f; f = e; e = (d + t1) | 0; d = c; c = bb; bb = a; a = (t1 + t2) | 0;
      }
      H[0] += a; H[1] += bb; H[2] += c; H[3] += d; H[4] += e; H[5] += f; H[6] += g; H[7] += h;
    }

    var api = {
      update: function (data) {
        var i = 0, n = data.length;
        total += n;
        if (used) {
          while (used < 64 && i < n) block[used++] = data[i++];
          if (used === 64) { compress(block, 0); used = 0; }
        }
        for (; i + 64 <= n; i += 64) compress(data, i);
        while (i < n) block[used++] = data[i++];
        return api;
      },
      hex: function () {   // call once
        var bitsHi = Math.floor(total / 0x20000000), bitsLo = (total * 8) >>> 0;
        var pad = new Uint8Array((used < 56 ? 64 : 128) - used), v = new DataView(pad.buffer);
        pad[0] = 0x80;
        v.setUint32(pad.length - 8, bitsHi);
        v.setUint32(pad.length - 4, bitsLo);
        api.update(pad);
        return Array.from(H, function (x) { return x.toString(16).padStart(8, "0"); }).join("");
      }
    };
    return api;
  }

  var lib = { create: create, hex: function (bytes) { return create().update(bytes).hex(); } };

  /* Hash a File/Blob: crypto.subtle when present, else pure JS over 1 MB slices. */
  lib.hashBlob = async function (blob, subtle) {
    if (subtle) {
      try {
        var digest = await subtle.digest("SHA-256", await blob.arrayBuffer());
        return Array.from(new Uint8Array(digest), function (x) { return x.toString(16).padStart(2, "0"); }).join("");
      } catch (e) { /* fall through to JS */ }
    }
    var h = create(), STEP = 1 << 20;
    for (var off = 0; off < blob.size; off += STEP) h.update(new Uint8Array(await blob.slice(off, off + STEP).arrayBuffer()));
    return h.hex();
  };

  root.STSha256 = lib;
  if (typeof module !== "undefined" && module.exports) module.exports = lib;
})(typeof globalThis !== "undefined" ? globalThis : this);
