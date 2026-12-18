"""Run the real engine once over real CERT r4.2 and cache its output.

Ring evaluation (engine/rings/evaluate.py) and the forecast's negative set
(engine/forecast/dataset.py) both need SentinelTrace's own incidents on real
CERT. The full pipeline takes minutes, so it runs once here and the result is
cached under data/artifacts/<name>/ (gitignored):

    incidents.pkl   list[engine.correlate.incident.Incident]
    features.parquet  per user-day features (maturity, completeness, anomaly)
    run_meta.json   raw dir, config version, counts, timings

Usage:
    python -m tools.run_real_cert --raw-dir data/raw/r4.2_reduced
"""
from __future__ import annotations

import argparse
import json
import pickle
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from engine.core.config import load_config  # noqa: E402
from engine.run import Pipeline  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--raw-dir", type=Path, default=REPO_ROOT / "data" / "raw" / "r4.2_reduced")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args(argv)
    out = args.out or REPO_ROOT / "data" / "artifacts" / f"real_{args.raw_dir.name}"
    out.mkdir(parents=True, exist_ok=True)

    cfg = load_config()
    t0 = time.time()
    p = Pipeline(cfg).run(args.raw_dir)
    elapsed = time.time() - t0

    keep = [c for c in ("user_id", "date", "cohort_key", "department", "role",
                        "data_completeness", "baseline_maturity", "anomaly_percentile")
            if c in p.features.columns]
    p.features[keep].to_parquet(out / "features.parquet", index=False)
    with (out / "incidents.pkl").open("wb") as fh:
        pickle.dump(p.incidents, fh)
    meta = {
        "raw_dir": str(args.raw_dir), "config_version": cfg.version,
        "users": int(p.events["user_id"].nunique()), "events": int(len(p.events)),
        "user_days": int(len(p.features)), "incidents": len(p.incidents),
        "date_range": [str(p.events["ts"].min()), str(p.events["ts"].max())],
        "pipeline_seconds": round(elapsed, 1),
    }
    (out / "run_meta.json").write_text(json.dumps(meta, indent=2))
    print(json.dumps(meta, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
