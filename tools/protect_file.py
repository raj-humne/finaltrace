"""Register files as secret: adds each file's SHA-256 to config/protection.yaml.

    python tools/protect_file.py "C:/path/plan.pdf" [more files...]

Only the hash and a short label are written; the file itself is never copied or read
anywhere else. The label is taken from the file name (it is visible to anyone who can
read the config, so rename the file first if the name itself is sensitive)."""
from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.protect import load_policy  # noqa: E402

CONFIG = ROOT / "config" / "protection.yaml"


def register(path: Path, config: Path = CONFIG) -> str:
    """Add one file's hash. Returns a line saying what happened."""
    if not path.is_file():
        return f"not a file, skipped: {path}"
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    h = digest.hexdigest()
    known = load_policy(config).hashes
    if h in known:
        return f"already registered as '{known[h]}': {path.name}"
    label = re.sub(r"[^A-Za-z0-9_-]+", "_", path.stem).strip("_")[:40] or "file"
    taken = set(known.values())
    if label in taken:
        label = f"{label}_{h[:6]}"
    text = config.read_text(encoding="utf-8")
    new, n = re.subn(r"(?m)^  hashes:[ \t]*\r?\n", lambda m: m.group(0) + f"    {label}: {h}\n", text, count=1)
    if not n:
        raise SystemExit("config has no 'secret_files: hashes:' section")
    config.write_text(new, encoding="utf-8")
    return f"protected: {path.name} (label '{label}')"


def main(argv: list[str] | None = None) -> int:
    paths = sys.argv[1:] if argv is None else argv
    if not paths:
        print(__doc__)
        return 2
    for p in paths:
        print(register(Path(p)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
