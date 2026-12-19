"""Live-injection demo: a real employee (`DEMO_USER_ID`), a real ~9-week
engine-computed baseline, and a small catalogue of semantic "actions" that
append real rows to the real CSVs the engine reads, then re-run the actual
detection engine end to end.

This is not a second, fake detection path. `inject_and_rescore()` calls the
exact same `engine.run.Pipeline` every other entry point uses - the only
thing special about this dataset is that it is a small, dedicated, clearly-
synthetic corpus (`data/demo_live/`, generated with zero injected scenarios,
so every incident up to the point of live injection is the engine correctly
finding nothing) built specifically so a live demo has a mature baseline to
be anomalous against. Real CERT scoring claims never come from this dataset
(engine.eval.harness's real-data guard has nothing to do with this file, by
design - this is a demo mechanism, not an evaluation source).

Injected events land as real rows in the real CSVs (append-only, in the
exact CERT schema `engine.ingest.loader.CertAdapter` already parses), so a
full engine.run.Pipeline().run() naturally picks them up on the very next
call with zero new ingestion code. Measured at ~5s for a full re-run over
this dataset's size - fast enough to feel live without needing incremental
scoring.

Two laptops: Laptop B runs this API (bound to 0.0.0.0 so it's reachable on
the LAN). Laptop A runs tools/live_demo_inject.py, which authenticates
against Laptop B's API exactly like any other client and calls
POST /live-demo/inject - it has no engine or database code of its own.
"""
from __future__ import annotations

import csv
import datetime as dt
import os
import threading
import uuid
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from api.db.base import Base
from api.db.session import engine as db_engine
from api.models.analyst_feedback import AnalystFeedback, FeatureObservation
from api.models.correlation import Campaign, Incident, IncidentEdge, IncidentEvent
from api.models.detection import ConfigVersion, Signal as SignalRow, UserDayScore
from api.models.explain import Attribution, Narrative
from api.models.feedback import Review, Suppression
from api.models.features import UserDayFeature
from api.models.ingest import Event
from api.models.mitigation import MitigationAction
from engine.core.config import Config, load_config
from engine.run import Pipeline

DEMO_INGEST_RUN_ID = "live_demo"

REPO_ROOT = Path(__file__).resolve().parent.parent
DEMO_RAW_DIR = REPO_ROOT / "data" / "demo_live"
DEMO_USER_ID = "AA0000"      # default attacker when a request names no user
DEMO_OWN_PC = "PC-1000"
DEMO_FOREIGN_PC = "PC-1009"
DEMO_TS = "%m/%d/%Y %H:%M:%S"
SEVERITIES = {
    # low: a worrying-but-not-yet-actionable start (off-hours logon, then an
    # unfamiliar-workstation USB) - lands in MONITOR. high: the full kill chain.
    "low": ["offhours_logon", "usb_connect_foreign"],
    "high": None,   # None = FULL_SCENARIO
}


class Who:
    """The employee an action is performed as: id, their own workstation,
    and a colleague's workstation (the 'someone else's desk')."""
    def __init__(self, user: str, own_pc: str, foreign_pc: str):
        self.user, self.own_pc, self.foreign_pc = user, own_pc, foreign_pc


_ROSTER: dict = {}


def roster() -> list[dict]:
    """Every employee in the demo dataset that can play the insider, from the
    baseline (not the live copy): id, name, role, department, own PC."""
    from collections import Counter, defaultdict
    from engine.ingest.loader import load_org

    backup = DEMO_RAW_DIR / "_original"
    key = _dir_signature(backup)
    if _ROSTER.get("key") != key:
        pcs: dict = defaultdict(Counter)
        with (backup / "logon.csv").open(newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                pcs[row["user"]][row["pc"]] += 1
        org = load_org(DEMO_RAW_DIR).drop_duplicates("user_id").set_index("user_id")
        users = sorted(pcs)
        out = []
        for u in users:
            o = org.loc[u] if u in org.index else None
            out.append({
                "user_id": u, "own_pc": pcs[u].most_common(1)[0][0],
                "name": str(o["employee_name"]) if o is not None else u,
                "role": str(o["role"]) if o is not None else "",
                "department": str(o["department"]) if o is not None else "",
            })
        _ROSTER.update(key=key, users=out)
    return _ROSTER["users"]


def _who(user_id: str) -> Who:
    r = roster()
    ids = [x["user_id"] for x in r]
    if user_id not in ids:
        raise UnknownDemoAction(f"unknown demo user: {user_id!r}")
    i = ids.index(user_id)
    return Who(user_id, r[i]["own_pc"], r[(i + 9) % len(r)]["own_pc"])
INJECTED_DIR = DEMO_RAW_DIR / "_injected"   # just the injected rows, so a rescore never re-parses the baseline
# Injected events are stamped with the real wall-clock time, so the dashboard
# shows the attack happening "now". That only scores properly if the
# baseline is recent (the 30-day trailing baseline and every z_self/z_peer
# feature are relative to event dates) - tools/shift_demo_live_dates.py
# moves the baseline, in whole days, to end yesterday.


def _compute_base_anchor() -> dt.datetime:
    backup_dir = REPO_ROOT / "data" / "demo_live" / "_original"
    latest = None
    for name in ("logon", "device", "file", "http", "email"):
        path = backup_dir / f"{name}.csv"
        if not path.exists():
            continue
        with path.open(newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                try:
                    ts = dt.datetime.strptime(row["date"], DEMO_TS)
                except (KeyError, ValueError):
                    continue
                if latest is None or ts > latest:
                    latest = ts
    if latest is None:
        return dt.datetime(2010, 3, 8, 21, 47, 0)  # fallback: _original missing entirely
    # Everything strictly after the baseline's last event is injected. The
    # injection time itself is the real wall clock (see _injection_anchor);
    # tools/shift_demo_live_dates.py keeps the baseline ending yesterday so
    # "now" is always inside the 30-day trailing-baseline window.
    return latest + dt.timedelta(seconds=1)


DEMO_BASE_ANCHOR = _compute_base_anchor()
# First midnight after the baseline: every injected event lands on or after
# it, so everything earlier is identical on every run and can be cached
# (scores) or left in place (DB rows) instead of recomputed per click.
LIVE_START = dt.datetime.combine(DEMO_BASE_ANCHOR.date() + dt.timedelta(days=1), dt.time())

# The one write lock for this demo's CSVs + the DB rows this endpoint owns.
# A live demo is one operator at a time by nature; this only guards against
# two requests racing on the same append.
_LOCK = threading.Lock()


class UnknownDemoAction(ValueError):
    pass


def _next_ids() -> dict[str, int]:
    """Highest numeric suffix already used per source, so appended ids never
    collide with the generated dataset's own {X-0000001} scheme."""
    def max_ids(directory: Path) -> dict[str, int]:
        counts: dict[str, int] = {}
        for prefix, name in (("L", "logon"), ("D", "device"), ("F", "file"),
                            ("H", "http"), ("E", "email")):
            path = directory / f"{name}.csv"
            n = 0
            if path.exists():
                with path.open(newline="", encoding="utf-8") as fh:
                    for row in csv.DictReader(fh):
                        rid = row.get("id", "")
                        digits = "".join(c for c in rid if c.isdigit())
                        if digits:
                            n = max(n, int(digits))
            counts[prefix] = n
        return counts

    backup = DEMO_RAW_DIR / "_original"
    key = _dir_signature(backup)
    if _ID_CACHE.get("key") != key:
        _ID_CACHE.update(key=key, ids=max_ids(backup))
    injected = max_ids(INJECTED_DIR)
    return {p: max(_ID_CACHE["ids"][p], injected[p]) for p in _ID_CACHE["ids"]}


_ID_CACHE: dict = {}


def _dir_signature(directory: Path) -> tuple:
    """Cheap change detector for a CSV directory: (name, size, mtime) per file."""
    if not directory.is_dir():
        return ()
    return tuple(sorted((p.name, p.stat().st_size, p.stat().st_mtime_ns)
                        for p in directory.glob("*.csv")))


STEP_GAP = dt.timedelta(minutes=1)
SCENARIO_SPAN = dt.timedelta(minutes=30)   # FULL_SCENARIO's last offset (29 min) plus its 45-file burst


def _latest_injected_ts(user_id: str | None = None) -> dt.datetime | None:
    """Timestamp of the most recent injected event (for `user_id` if given),
    or None on a clean baseline. Reads only INJECTED_DIR - a handful of rows."""
    latest = None
    for name in ("logon", "device", "file", "http", "email"):
        path = INJECTED_DIR / f"{name}.csv"
        if not path.exists():
            continue
        with path.open(newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                if user_id is not None and row.get("user") != user_id:
                    continue
                try:
                    ts = dt.datetime.strptime(row["date"], DEMO_TS)
                except (KeyError, ValueError):
                    continue
                if latest is None or ts > latest:
                    latest = ts
    return latest


def _injected_users() -> set[str]:
    users: set[str] = set()
    for name in ("logon", "device", "file", "http", "email"):
        path = INJECTED_DIR / f"{name}.csv"
        if path.exists():
            with path.open(newline="", encoding="utf-8") as fh:
                users.update(r["user"] for r in csv.DictReader(fh) if r.get("user"))
    return users


def _injection_anchor(user_id: str, span: dt.timedelta = dt.timedelta(0)) -> dt.datetime:
    """Real wall-clock time, so the attack shows up on the dashboard as
    happening right now. `span` back-dates the start so a multi-step
    scenario *ends* at now. Never earlier than just after this employee's
    last injected event (their steps stay in order and join one incident)
    or the baseline's end. Other employees' attacks do not push it."""
    now = demo_now()
    candidates = [now - span, LIVE_START]
    latest = _latest_injected_ts(user_id)
    if latest is not None:
        candidates.append(latest + STEP_GAP)
    return max(candidates)


def _append_rows(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    """Append to the live CSV the engine reads, and mirror into INJECTED_DIR
    so a rescore can combine a cached baseline with just these rows."""
    INJECTED_DIR.mkdir(exist_ok=True)
    for target in (path, INJECTED_DIR / path.name):
        new = not target.exists()
        with target.open("a", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=fieldnames)
            if new:
                w.writeheader()
            for row in rows:
                w.writerow(row)


# Every time the demo writes (attack console, employee page, USB agent) is Indian
# Standard Time, whatever time zone the server runs in (Render is UTC). India has no
# daylight saving, so a fixed offset is exact. Override: SENTINEL_DEMO_UTC_OFFSET_MIN.
DEMO_TZ = dt.timezone(dt.timedelta(minutes=int(os.environ.get("SENTINEL_DEMO_UTC_OFFSET_MIN", "330"))))


def demo_now() -> dt.datetime:
    """Current demo time: naive India time, the same shape as the CSV timestamps."""
    return dt.datetime.now(DEMO_TZ).replace(tzinfo=None, microsecond=0)


def _fmt(ts: dt.datetime) -> str:
    return ts.strftime(DEMO_TS)


# ------------------------------------------------------------- action catalogue
# Each macro is a small, named, pre-built chunk of a real insider sequence -
# Laptop A's script sends the name, not raw CERT columns, so it needs no
# knowledge of the engine's internal schema. `anchor` is when the macro
# starts; each returns the list of (source, row-dict) pairs to append.
def _macro_offhours_logon(anchor: dt.datetime, seq: dict[str, int], who: "Who") -> list[tuple[str, dict]]:
    seq["L"] += 1
    return [("logon", {"id": f"{{L-{seq['L']:07d}}}", "date": _fmt(anchor),
                       "user": who.user, "pc": who.own_pc, "activity": "Logon"})]


def _macro_usb_connect_foreign(anchor: dt.datetime, seq: dict[str, int], who: "Who") -> list[tuple[str, dict]]:
    seq["D"] += 1
    return [("device", {"id": f"{{D-{seq['D']:07d}}}", "date": _fmt(anchor),
                        "user": who.user, "pc": who.foreign_pc, "activity": "Connect"})]


def _macro_file_copy_burst(anchor: dt.datetime, seq: dict[str, int], who: "Who",
                           count: int = 45) -> list[tuple[str, dict]]:
    """count=45 (not a rounder, smaller number) is deliberate: both
    exfil.file_copy_to_usb (log strength scale, lo=10/hi=200) and
    collect.file_burst (gte 25 within any 10-min window, log scale
    lo=25/hi=300) sit right at their threshold floor with a small count and
    contribute strength ~0 despite technically firing - a real trap this
    macro fell into originally. 45 in an 8-second cadence (352s total, safely
    under the 10-minute window) clears both floors with real strength."""
    out = []
    exts = ["xlsx", "pdf", "zip", "csv", "docx"]
    for i in range(count):
        seq["F"] += 1
        ts = anchor + dt.timedelta(seconds=i * 8)
        out.append(("file", {
            "id": f"{{F-{seq['F']:07d}}}", "date": _fmt(ts), "user": who.user,
            "pc": who.foreign_pc, "filename": f"Q{i:02d}_{uuid.uuid4().hex[:8].upper()}.{exts[i % len(exts)]}",
            "to_removable_media": "True", "content": "",
        }))
    return out


def _macro_usb_disconnect(anchor: dt.datetime, seq: dict[str, int], who: "Who") -> list[tuple[str, dict]]:
    seq["D"] += 1
    return [("device", {"id": f"{{D-{seq['D']:07d}}}", "date": _fmt(anchor),
                        "user": who.user, "pc": who.foreign_pc, "activity": "Disconnect"})]


def _macro_leak_upload(anchor: dt.datetime, seq: dict[str, int], who: "Who") -> list[tuple[str, dict]]:
    """3 visits, not 1: exfil.leak_platform_visit's strength scale is
    log(lo=1, hi=10) - at exactly leak_platform_visits=1 that is
    log(1/1)/log(10/1) = 0, so a single visit "fires" the rule (it clears
    the >=1 threshold) but contributes literally zero risk. This is a real,
    generalizable property of every log-scale rule in the catalogue: firing
    and contributing are different things at the floor value."""
    out = []
    docs = ["quarterly-financials", "client-contracts", "engineering-roadmap"]
    for i, doc in enumerate(docs):
        seq["H"] += 1
        ts = anchor + dt.timedelta(seconds=i * 20)
        out.append(("http", {"id": f"{{H-{seq['H']:07d}}}", "date": _fmt(ts),
                             "user": who.user, "pc": who.foreign_pc,
                             "url": f"http://pastebin.com/upload?doc={doc}",
                             "content": ""}))
    return out


ACTIONS: dict[str, Any] = {
    "offhours_logon": _macro_offhours_logon,
    "usb_connect_foreign": _macro_usb_connect_foreign,
    "file_copy_burst": _macro_file_copy_burst,
    "usb_disconnect": _macro_usb_disconnect,
    "leak_upload": _macro_leak_upload,
}

# The full staged sequence in one call, each macro offset a realistic number
# of minutes from the last - the PRD's own opening scenario, replayed live.
FULL_SCENARIO: list[tuple[str, int]] = [
    ("offhours_logon", 0),
    ("usb_connect_foreign", 12),
    ("file_copy_burst", 17),   # runs ~6 minutes (45 files, 8s apart) -> ends ~23
    ("usb_disconnect", 24),
    ("leak_upload", 29),
]

_FILE_SPECS = {
    "logon": ["id", "date", "user", "pc", "activity"],
    "device": ["id", "date", "user", "pc", "activity"],
    "file": ["id", "date", "user", "pc", "filename", "to_removable_media", "content"],
    "http": ["id", "date", "user", "pc", "url", "content"],
    "email": ["id", "date", "user", "pc", "to", "cc", "bcc", "from", "size", "attachments", "content"],
}


def append_actions(action_names: list[str], start_at: dt.datetime | None = None,
                   continue_attack: bool = False, user_id: str = DEMO_USER_ID) -> dt.datetime:
    """Append rows for each named action as `user_id`, a few minutes apart,
    starting now (or just after that employee's last injected event). Returns
    the timestamp of the last appended event."""
    who = _who(user_id)
    for name in action_names:
        if name not in ACTIONS:
            raise UnknownDemoAction(f"unknown demo action: {name!r} (known: {sorted(ACTIONS)})")
    with _LOCK:
        seq = _next_ids()
        anchor = start_at or _injection_anchor(user_id)
        by_source: dict[str, list[dict]] = {"logon": [], "device": [], "file": [], "http": [], "email": []}
        cursor = anchor
        last_ts = anchor
        for name in action_names:
            for source, row in ACTIONS[name](cursor, seq, who):
                by_source[source].append(row)
                last_ts = max(last_ts, dt.datetime.strptime(row["date"], DEMO_TS))
            cursor = cursor + dt.timedelta(minutes=3)
        for source, rows in by_source.items():
            if rows:
                _append_rows(DEMO_RAW_DIR / f"{source}.csv", _FILE_SPECS[source], rows)
        return last_ts


def append_full_scenario(start_at: dt.datetime | None = None,
                         user_id: str = DEMO_USER_ID) -> dt.datetime:
    """The staged 5-step sequence in one shot, with the PRD's own timing
    offsets (12/17/22/27 minutes) rather than the flat 3-minute spacing
    `append_actions` uses for arbitrary action lists."""
    who = _who(user_id)
    with _LOCK:
        seq = _next_ids()
        anchor = start_at or _injection_anchor(user_id, SCENARIO_SPAN)
        by_source: dict[str, list[dict]] = {"logon": [], "device": [], "file": [], "http": [], "email": []}
        last_ts = anchor
        for name, offset_min in FULL_SCENARIO:
            ts = anchor + dt.timedelta(minutes=offset_min)
            for source, row in ACTIONS[name](ts, seq, who):
                by_source[source].append(row)
                last_ts = max(last_ts, dt.datetime.strptime(row["date"], DEMO_TS))
        for source, rows in by_source.items():
            if rows:
                _append_rows(DEMO_RAW_DIR / f"{source}.csv", _FILE_SPECS[source], rows)
        return last_ts


def reset_demo_events(db: Session, cfg: Config | None = None) -> None:
    """Restore every source CSV to the clean baseline, drop the injected-rows
    mirror, and re-persist each previously-attacked employee from that clean
    baseline - so their incidents, signals and injected events disappear from
    the dashboard, and their normal history is untouched."""
    import shutil
    cfg = cfg or load_config()
    attacked = sorted(_injected_users())
    backup_dir = DEMO_RAW_DIR / "_original"
    with _LOCK:
        for source in _FILE_SPECS:
            src = backup_dir / f"{source}.csv"
            dst = DEMO_RAW_DIR / f"{source}.csv"
            if src.exists():
                shutil.copyfile(src, dst)
        shutil.rmtree(INJECTED_DIR, ignore_errors=True)
    for u in attacked:
        persist_demo_result(db, rescore(cfg, u), cfg, u)
    for u in attacked:
        _LIVE_INCIDENTS.pop(u, None)


# Each rescored employee's live-window incidents (engine objects); the employee
# workspace page reads the current verdict from here without rescoring.
_LIVE_INCIDENTS: dict[str, list] = {}


_CATEGORY_COLS = ("source", "action", "pc_id", "user_id", "a_domain", "a_category", "a_extension")
_BASELINE: dict = {}
_BASELINE_LOCK = threading.RLock()


def _combine_events(frames: list) -> "pd.DataFrame":
    """Concatenate load_events() outputs and redo its own finishing steps
    (dedupe, sort, categorical compaction), which a plain concat of
    differently-categorised frames would otherwise undo."""
    import pandas as pd
    frames = [f for f in frames if f is not None and not f.empty]
    if len(frames) == 1:
        return frames[0]
    frames = [f.astype({c: object for c in _CATEGORY_COLS if c in f.columns}) for f in frames]
    df = pd.concat(frames, ignore_index=True).drop_duplicates(subset="event_id", keep="first")
    df = df.sort_values(["user_id", "ts"], kind="stable").reset_index(drop=True)
    for col in _CATEGORY_COLS:
        if col in df.columns:
            df[col] = df[col].astype("category")
    return df


def _baseline_cache(cfg: Config) -> dict:
    """Events + features for EVERY employee, and the org table, from
    _original. Rebuilt only when _original changes (e.g. after
    tools/shift_demo_live_dates.py)."""
    from engine.features.extract import build_features
    from engine.ingest.loader import load_events, load_org

    backup = DEMO_RAW_DIR / "_original"
    key = (_dir_signature(backup), cfg.version)
    with _BASELINE_LOCK:
        if _BASELINE.get("key") != key:
            from engine.detect.anomaly import score_anomaly
            from engine.features.baseline import add_baselines

            events, _ = load_events(backup, cfg)
            org = load_org(DEMO_RAW_DIR)
            features = build_features(events, org, cfg)
            scored = score_anomaly(add_baselines(features, cfg), cfg)
            _BASELINE.clear()
            _BASELINE.update(key=key, org=org, events=events, features=features,
                             feature_dates=pd.to_datetime(features["date"]),
                             scored=scored, models={})
        return _BASELINE


def _period_models(base: dict, cfg: Config, period, cols: list[str]) -> dict | None:
    """score_anomaly()'s per-month training state for `period`, fitted once
    from the cached baseline and reused by every click. Training only ever
    sees days before the month starts, so injected live-day rows can never
    change it - caching it gives the exact same model the full run fits."""
    from engine.detect.anomaly import _group_labels

    key = (str(period), tuple(cols))
    with _BASELINE_LOCK:
        if key not in base["models"]:
            scored = base["scored"]
            month_start = period.start_time
            pool = scored[(scored["date"] >= month_start - pd.Timedelta(days=90))
                          & (scored["date"] < month_start)]
            entry = None
            if not pool.empty:
                cohort_n = pool.groupby("cohort_key", observed=True)["user_id"].nunique()
                dept_n = pool.groupby("department", observed=True)["user_id"].nunique()
                entry = {"cohort_n": cohort_n, "dept_n": dept_n, "pool": pool,
                         "labels": _group_labels(pool, cohort_n, dept_n,
                                                 cfg.anomaly["min_cohort_size"]),
                         "groups": {}}
            base["models"][key] = entry
        return base["models"][key]


def _score_live_rows(frame: "pd.DataFrame", base: dict, cfg: Config) -> "pd.DataFrame":
    """score_anomaly() for just these rows, using cached per-month models."""
    import numpy as np
    from sklearn.ensemble import IsolationForest

    from engine.detect.anomaly import (
        _feature_matrix_columns, _group_labels, _percentile_of_abnormality, _rank_transform,
    )

    out = frame.copy()
    out["anomaly_percentile"] = np.nan
    if out.empty:
        return out
    a = cfg.anomaly
    cols = [c for c in _feature_matrix_columns(cfg) if c in out.columns]
    periods = out["date"].dt.to_period("M")
    for period in sorted(periods.unique()):
        m = _period_models(base, cfg, period, cols)
        if m is None:
            continue
        sub = out[periods == period]
        labels = _group_labels(sub, m["cohort_n"], m["dept_n"], a["min_cohort_size"])
        for group_key in sorted(set(labels)):
            with _BASELINE_LOCK:
                if group_key not in m["groups"]:
                    tr = m["pool"].loc[m["labels"] == group_key]
                    fit = None
                    if len(tr) >= a["min_training_rows"]:
                        x_raw = tr[cols].fillna(0.0).to_numpy(dtype=float)
                        x_train, _ = _rank_transform(x_raw, x_raw[:0])
                        model = IsolationForest(
                            n_estimators=a["n_estimators"],
                            max_samples=min(a["max_samples"], len(x_train)),
                            contamination=a["contamination"],
                            random_state=a["random_state"],
                        ).fit(x_train)
                        fit = (x_raw, model, model.score_samples(x_train))
                    m["groups"][group_key] = fit
                fit = m["groups"][group_key]
            if fit is None:
                continue
            x_raw, model, train_scores = fit
            idx = sub.index[labels == group_key]
            _, x_score = _rank_transform(
                x_raw, out.loc[idx, cols].fillna(0.0).to_numpy(dtype=float))
            out.loc[idx, "anomaly_percentile"] = _percentile_of_abnormality(
                train_scores, model.score_samples(x_score))
    return out


def warm_up() -> None:
    """Build the baseline cache ahead of the first click (server startup)."""
    cfg = load_config()
    base = _baseline_cache(cfg)
    # Fit the live month's anomaly models now too, by scoring that month's
    # baseline rows (result discarded).
    scored = base["scored"]
    _score_live_rows(scored[scored["date"].dt.to_period("M")
                            == pd.Timestamp(LIVE_START).to_period("M")], base, cfg)


def rescore(cfg: Config | None = None, user_id: str = DEMO_USER_ID) -> Pipeline:
    """Re-run the real engine for one employee's attack.

    Same stages and code as Pipeline.run_from_frames, with one scoping
    difference: everyone else's events/features come from the cached
    baseline, and rules, correlation and incident assembly run for `user_id`
    only - the one employee whose results are persisted or returned. Peer
    baselines and the anomaly model still see the whole population."""
    import pandas as pd

    from engine.correlate.graph import build_graph
    from engine.correlate.incident import build_incidents, link_campaigns
    from engine.detect.rules import detect_signals
    from engine.features.baseline import add_baselines
    from engine.features.extract import build_features
    from engine.ingest.loader import load_events
    from engine.route.triage import route

    cfg = cfg or load_config()
    p = Pipeline(cfg)
    base = _baseline_cache(cfg)
    p.org = base["org"]

    injected = pd.DataFrame()
    if INJECTED_DIR.is_dir():
        injected, _ = load_events(INJECTED_DIR, cfg)
        injected = injected[injected["user_id"] == user_id]
    base_ev = base["events"]
    is_u = base_ev["user_id"] == user_id
    user_events = _combine_events([base_ev[is_u], injected])
    p.events = _combine_events([base_ev[~is_u], user_events])

    # Only this employee's days from LIVE_START on can differ from the cached
    # full-population run. Self baselines are per-user (so the user's whole
    # history goes in), peer baselines are per-date (so everyone's live-day
    # rows go in), and the anomaly model for a month trains only on earlier
    # days (cached). Everything before LIVE_START comes from the cache.
    live = pd.Timestamp(LIVE_START)
    bf = base["features"]
    others_live = bf[(bf["user_id"] != user_id) & (base["feature_dates"] >= live)]
    feats = pd.concat([others_live, build_features(user_events, p.org, cfg)],
                      ignore_index=True)
    # The one cross-user column build_features computes: recompute it over
    # the combined frame so it matches a single full-population call.
    feats["peer_cohort_size"] = (
        feats.groupby(["cohort_key", "date"], observed=True)["user_id"].transform("nunique"))
    feats = add_baselines(feats, cfg)
    user_live = feats[(feats["user_id"] == user_id) & (feats["date"] >= live)]
    scored = base["scored"]
    user_past = scored[(scored["user_id"] == user_id) & (scored["date"] < live)]
    user_feats = pd.concat([user_past, _score_live_rows(user_live, base, cfg)],
                           ignore_index=True)
    # Downstream (rules, narratives, persistence) only reads this employee.
    p.features = user_feats
    p.signals_by_day = detect_signals(user_feats, p.events, cfg)
    p.graph = build_graph(p.events, p.signals_by_day, cfg)

    anomaly_by_ud: dict = {}
    completeness_by_ud: dict = {}
    maturity_by_ud: dict = {}
    for row in user_feats.itertuples(index=False):
        key = (row.user_id, pd.Timestamp(row.date).date())
        anomaly_by_ud[key] = getattr(row, "anomaly_percentile", None)
        completeness_by_ud[key] = row.data_completeness
        maturity_by_ud[key] = row.baseline_maturity

    p.incidents = build_incidents(p.events, p.graph, anomaly_by_ud,
                                  completeness_by_ud, maturity_by_ud, cfg)
    p.campaigns = link_campaigns(p.incidents, cfg)
    for inc in p.incidents:
        inc.triage_lane = route(inc.risk, inc.confidence, cfg).lane
    _LIVE_INCIDENTS[user_id] = [
        i for i in p.incidents if i.window_start.to_pydatetime().replace(tzinfo=None) >= LIVE_START]
    return p


def _wipe_demo_rows(db: Session, user_id: str, keep_event_ids: set[str]) -> set[str]:
    """Delete only this demo user's previously-persisted rows, in FK-safe
    order - never touches any other user's data, unlike load_pipeline.py's
    full-corpus _wipe(). Scoped to LIVE_START onwards, matching what
    persist_demo_result() re-inserts (plus campaigns, rebuilt whole).

    Note: build_incidents() assigns an incident's `user_id` to whichever
    participant has the most events in that connected component (docs/04
    section 6.3). Every incident this demo can plausibly produce is
    overwhelmingly dominated by user_id's own injected burst, so this
    filter is correct in practice; it is not a hard guarantee against every
    conceivable component shape.
    """
    # Only the live window (LIVE_START on) is rewritten: everything before
    # it is byte-identical on every run, so re-saving the ~9-week history
    # (dozens of incidents, thousands of rows) per click was pure waste.
    live_date = LIVE_START.date()
    incident_ids = [
        iid for iid, start in db.query(Incident.incident_id, Incident.window_start)
        .filter(Incident.user_id == user_id).all()
        if start.replace(tzinfo=None) >= LIVE_START
    ]
    if incident_ids:
        # Two features landed after this function was first written (the
        # mitigation pipeline and the analyst feedback loop) and both added
        # tables with a non-cascading FK to incidents.incident_id - without
        # deleting these first, a demo incident that was ever dismissed via
        # POST /incidents/{id}/feedback or reviewed via POST .../review (both
        # real, ordinary things to do to a live-demo incident) makes every
        # subsequent injection fail with sqlite3.IntegrityError: FOREIGN KEY
        # constraint failed on the DELETE FROM incidents below.
        review_ids = [
            r[0] for r in db.query(Review.review_id)
            .filter(Review.incident_id.in_(incident_ids)).all()
        ]
        if review_ids:
            db.execute(delete(Suppression).where(Suppression.source_review.in_(review_ids)))
        db.execute(delete(Review).where(Review.incident_id.in_(incident_ids)))
        db.execute(delete(AnalystFeedback).where(AnalystFeedback.incident_id.in_(incident_ids)))
        db.execute(delete(FeatureObservation).where(
            FeatureObservation.source_incident_id.in_(incident_ids)))
        db.execute(delete(MitigationAction).where(MitigationAction.incident_id.in_(incident_ids)))
        db.execute(delete(Attribution).where(Attribution.incident_id.in_(incident_ids)))
        db.execute(delete(Narrative).where(Narrative.incident_id.in_(incident_ids)))
        db.execute(delete(IncidentEdge).where(IncidentEdge.incident_id.in_(incident_ids)))
        db.execute(delete(IncidentEvent).where(IncidentEvent.incident_id.in_(incident_ids)))
        db.execute(delete(Incident).where(Incident.incident_id.in_(incident_ids)))
    # A live incident can join a campaign with older ones, so campaigns are
    # rebuilt whole: detach the kept incidents, drop, re-insert, re-attach.
    db.execute(Incident.__table__.update().where(Incident.user_id == user_id)
               .values(campaign_id=None))
    db.execute(delete(Campaign).where(Campaign.user_id == user_id))
    db.execute(delete(SignalRow).where(SignalRow.user_id == user_id,
                                       SignalRow.event_date >= live_date))
    db.execute(delete(UserDayScore).where(UserDayScore.user_id == user_id,
                                          UserDayScore.event_date >= live_date))
    db.execute(delete(UserDayFeature).where(UserDayFeature.user_id == user_id,
                                            UserDayFeature.event_date >= live_date))
    # Rescore path: events are content-addressed, so the ~9-week baseline's
    # rows are byte-identical on every call. Deleting and re-inserting all of
    # them each time was most of the persist cost; only drop rows that are no
    # longer in the dataset, and report what's already stored so the caller
    # inserts just the new ones.
    existing = {r[0] for r in db.execute(
        select(Event.event_id).where(Event.user_id == user_id)).all()}
    stale = list(existing - keep_event_ids)
    for i in range(0, len(stale), 500):
        db.execute(delete(Event).where(Event.event_id.in_(stale[i:i + 500])))
    db.commit()
    return existing & keep_event_ids


def persist_demo_result(db: Session, pipeline: Pipeline, cfg: Config,
                        user_id: str = DEMO_USER_ID) -> list[Incident]:
    """Write only user_id's incidents (and their signals/attributions/
    narratives/scores) from a fresh pipeline run into the real database,
    reusing api.load_pipeline's exact row-mapping logic so a demo incident is
    stored identically to one loaded from the real corpus."""
    from api.load_pipeline import (
        _persist_events, _persist_features, _persist_incidents,
        _persist_user_day_scores, _persist_users_and_org,
    )

    Base.metadata.create_all(db_engine)
    if not db.get(ConfigVersion, cfg.version):
        db.add(ConfigVersion(config_version=cfg.version, payload={}, note="live_demo"))
        db.commit()

    demo_events = pipeline.events[pipeline.events["user_id"] == user_id]
    already_stored = _wipe_demo_rows(db, user_id, set(demo_events["event_id"]))
    new_events = demo_events[~demo_events["event_id"].isin(already_stored)]
    feats = pipeline.features
    demo_features = feats[(feats["user_id"] == user_id)
                          & (pd.to_datetime(feats["date"]) >= pd.Timestamp(LIVE_START))]
    demo_incidents_only = [i for i in pipeline.incidents if i.user_id == user_id]
    live_incidents = [i for i in demo_incidents_only
                      if i.window_start.to_pydatetime().replace(tzinfo=None) >= LIVE_START]

    # users/org for every user (cheap, and other demo-cohort users need to
    # exist for FK integrity on shared_pc/shared_file cross-user edges).
    _persist_users_and_org(db, pipeline.org, pipeline.events)

    
    _persist_events(db, new_events, cfg.version, run_id=DEMO_INGEST_RUN_ID)
    _persist_features(db, demo_features, cfg.version, cfg.features["baselined_features"])

    class _DemoPipelineView:
        """A tiny stand-in so _persist_user_day_scores/_persist_incidents -
        which read pipeline.features/.incidents/.campaigns/.graph/.signals_by_day/
        .feature_row() - see only this user's slice, without needing those
        functions to grow a user filter of their own."""
        def __init__(self, features, incidents, campaigns, graph, signals_by_day, feature_row_fn):
            self.features = features
            self.incidents = incidents
            self.campaigns = campaigns
            self.graph = graph
            self.signals_by_day = signals_by_day
            self.feature_row = feature_row_fn

    demo_campaigns = [c for c in pipeline.campaigns if c.user_id == user_id]
    demo_signals_by_day = {k: v for k, v in pipeline.signals_by_day.items() if k[0] == user_id}
    view = _DemoPipelineView(demo_features, live_incidents, demo_campaigns,
                             pipeline.graph, demo_signals_by_day, pipeline.feature_row)

    _persist_user_day_scores(db, view, cfg, cfg.version)
    _persist_incidents(db, view, cfg.version, cfg)

    # Re-attach the kept (pre-live) incidents to their campaigns.
    live_ids = {i.incident_id for i in live_incidents}
    for inc in demo_incidents_only:
        if inc.incident_id not in live_ids and inc.campaign_id:
            db.execute(Incident.__table__.update()
                       .where(Incident.incident_id == inc.incident_id)
                       .values(campaign_id=inc.campaign_id))
    _fix_risk_ewma(db, cfg, user_id)
    db.commit()
    return demo_incidents_only


def _fix_risk_ewma(db: Session, cfg: Config, user_id: str) -> None:
    """_persist_user_day_scores seeded the trailing risk from the live rows
    alone; carry it on from the stored history instead, as a full load would."""
    half_life = cfg.detection.get("risk_decay", {}).get("half_life_days")
    if not half_life:
        return
    rows = db.execute(select(UserDayScore.event_date, UserDayScore.risk)
                      .where(UserDayScore.user_id == user_id)
                      .order_by(UserDayScore.event_date)).all()
    ewma = prev = None
    live_date = LIVE_START.date()
    for date, risk in rows:
        if ewma is None:
            ewma = risk
        else:
            decay = 0.5 ** ((date - prev).days / float(half_life))
            ewma = decay * ewma + (1 - decay) * risk
        if date >= live_date:
            db.execute(UserDayScore.__table__.update()
                       .where(UserDayScore.user_id == user_id, UserDayScore.event_date == date)
                       .values(risk_ewma=ewma))
        prev = date


def inject_and_rescore(action_names: list[str] | None, use_full_scenario: bool,
                       db: Session, cfg: Config | None = None,
                       continue_attack: bool = False, user_id: str = DEMO_USER_ID) -> dict:
    """The one call the API endpoint makes: append, rescore, persist, and
    return a summary of what the demo employee's live incident looks like."""
    cfg = cfg or load_config()

    if use_full_scenario:
        last_ts = append_full_scenario(user_id=user_id)
    else:
        last_ts = append_actions(action_names or [], continue_attack=continue_attack, user_id=user_id)

    pipeline = rescore(cfg, user_id)
    demo_incidents = persist_demo_result(db, pipeline, cfg, user_id)

    # Automated mitigation (Challenge 1) already ran as part of incident
    # finalization inside persist_demo_result -> api.load_pipeline._persist_
    # incidents (the one shared integration point for both this live-demo
    # path and the full bulk corpus bridge). Read back whatever it recorded
    # for these incidents, for display in this response - never re-evaluate
    # here, since evaluate_and_mitigate is only meant to run once per
    # incident at finalization time.
    mitigation_by_incident: dict[str, dict] = {}
    incident_ids = [i.incident_id for i in demo_incidents]
    if incident_ids:
        for row in db.scalars(
            select(MitigationAction).where(MitigationAction.incident_id.in_(incident_ids))
        ).all():
            mitigation_by_incident[row.incident_id] = {
                "mitigation_action_id": row.mitigation_action_id,
                "threat_weight": row.threat_weight,
                "threshold": row.threshold,
                "status": row.status,
                "isolation_status": row.isolation_status,
                "target_type": row.target_type,
                "target_value": row.target_value,
            }

    live_day = last_ts.date()
    todays = [i for i in demo_incidents if i.window_start.date() <= live_day <= i.window_end.date()]

    return {
        "user_id": user_id,
        "injected_through": last_ts.isoformat(),
        "incidents_today": [
            {
                "incident_id": i.incident_id, "risk": round(i.risk, 1),
                "confidence": round(i.confidence, 2), "triage_lane": i.triage_lane,
                "signal_count": i.signal_count, "event_count": i.event_count,
                "categories": list(i.categories), "stages": list(i.stages),
                "mitigation": mitigation_by_incident.get(i.incident_id),
            }
            for i in todays
        ],
        "total_incidents_for_user": len(demo_incidents),
    }
