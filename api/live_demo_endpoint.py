"""Real-endpoint events (agent/endpoint_agent.py) -> the live detection engine.

A tiny agent on a real laptop reports what it actually saw: a USB drive
plugged in or removed, and files appearing on that drive. Those become the
same device/file rows the engine already scores (so the dashboard shows real
activity, not a script). Nothing here invents events: if the agent sends
nothing, nothing is injected.

Privacy: only the event kind, a timestamp and file *names* are accepted. No
file contents, ever. A redacting agent sends hashed names and the engine only
needs the extension.
"""
from __future__ import annotations

import datetime as dt
import json
from urllib.parse import urlparse
import time
import uuid

from sqlalchemy.orm import Session

from api import block_alerts
from api import live_demo as ld
from engine.core.config import Config, load_config
from engine.protect import Policy, load_policy

KINDS = ("usb_connect", "usb_disconnect", "file_copy", "logon", "web_visit", "email_send")
MAX_EVENTS = 500
MAX_FUTURE = dt.timedelta(seconds=90)    # an agent clock a little ahead is tolerated, not a day ahead


class BadEndpointEvent(ValueError):
    pass


ACTIVITY_LOG = "endpoint_activity.jsonl"      # lives in INJECTED_DIR, so reset wipes it with the injected rows


def _log_activity(events: list[dict], who: "ld.Who", now: dt.datetime, account: str = "") -> None:
    """What the employee page lists: one line per reported action (names, sizes,
    device, time). Names and sizes only; never contents."""
    ld.INJECTED_DIR.mkdir(exist_ok=True)
    with (ld.INJECTED_DIR / ACTIVITY_LOG).open("a", encoding="utf-8") as fh:
        for ev in events:
            ts = _ts(ev.get("ts"), now)
            sizes = ev.get("sizes") or []
            files = [{"name": n, "size": (sizes[i] if i < len(sizes) and isinstance(sizes[i], int) else None)}
                     for i, n in enumerate(ev.get("filenames") or [])]
            fh.write(json.dumps({"ts": ld._fmt(ts), "kind": ev["kind"], "device": str(ev.get("device") or "")[:80],
                                 "via": str(ev.get("via") or "agent")[:20], "user": who.user,
                                 "account": account[:64],
                                 "domain": (urlparse(str(ev.get("url") or "")).hostname or "") if ev["kind"] == "web_visit" else "", "files": files,
                                 "blocked": ev.get("_blocked", []),
                                 "recipients": len(ev.get("to") or []) + len(ev.get("cc") or []) + len(ev.get("bcc") or []) if ev["kind"] == "email_send" else 0,
                                 "external": bool(ev.get("external")) if ev["kind"] == "email_send" else False}) + "\n")


_DEV_CACHE: dict = {"t": 0.0, "devs": {}}


_AGENT_DEVS: dict = {"t": 0.0, "devs": []}
AGENT_REPORT_TTL = 15.0      # seconds a laptop agent's device report stays valid


def report_agent_devices(devices: list) -> list[str]:
    """A laptop agent tells the server which USB devices it can see. This is how a
    hosted server (which has no USB port of its own) learns about the employee's
    phone. Names only; the report expires if the agent stops sending."""
    names = sorted({str(d).strip()[:80] for d in (devices or []) if str(d).strip()})[:20]
    _AGENT_DEVS.update(t=time.monotonic(), devs=names)
    return names


def connected_devices(max_age: float = 3.0) -> list[str]:
    """USB storage-like devices (pen drives, phones in file-transfer mode): those
    the server's own machine sees, plus whatever a laptop agent reported in the
    last AGENT_REPORT_TTL seconds. Local query cached briefly: it takes ~1 s."""
    if time.monotonic() - _DEV_CACHE["t"] > max_age:
        from agent.endpoint_agent import list_usb_devices
        devs = list_usb_devices()
        _DEV_CACHE.update(t=time.monotonic(), devs=devs or {})
    names = set(_DEV_CACHE["devs"].values())
    if time.monotonic() - _AGENT_DEVS["t"] <= AGENT_REPORT_TTL:
        names |= set(_AGENT_DEVS["devs"])
    return sorted(names)


def _ts(raw: str | None, now: dt.datetime) -> dt.datetime:
    if not raw:
        return now
    try:
        ts = dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise BadEndpointEvent(f"bad timestamp: {raw!r}") from exc
    if ts.tzinfo is not None:          # agent sends its local time with offset; convert to demo (India) time, naive like the CSVs
        ts = ts.astimezone(ld.DEMO_TZ).replace(tzinfo=None)
    return max(min(ts, now + MAX_FUTURE), ld.LIVE_START)


def build_rows(events: list[dict], who: "ld.Who", pc_role: str, now: dt.datetime,
               seq: dict[str, int]) -> tuple[dict[str, list[dict]], dt.datetime]:
    """Turn validated agent events into CERT-shaped rows, grouped by source."""
    pc = who.foreign_pc if pc_role == "foreign" else who.own_pc
    by_source: dict[str, list[dict]] = {"logon": [], "device": [], "file": [], "http": [], "email": []}
    last = ld.LIVE_START
    for ev in events:
        kind = ev.get("kind")
        if kind not in KINDS:
            raise BadEndpointEvent(f"unknown event kind {kind!r} (known: {list(KINDS)})")
        ts = _ts(ev.get("ts"), now)
        last = max(last, ts)
        if kind == "logon":
            seq["L"] += 1
            by_source["logon"].append({"id": f"{{L-{seq['L']:07d}}}", "date": ld._fmt(ts),
                                       "user": who.user, "pc": pc, "activity": "Logon"})
        elif kind in ("usb_connect", "usb_disconnect"):
            seq["D"] += 1
            by_source["device"].append({
                "id": f"{{D-{seq['D']:07d}}}", "date": ld._fmt(ts), "user": who.user, "pc": pc,
                "activity": "Connect" if kind == "usb_connect" else "Disconnect"})
        elif kind == "email_send":
            seq["E"] += 1
            sizes = [x for x in (ev.get("sizes") or []) if isinstance(x, int)]
            by_source["email"].append({
                "id": f"{{E-{seq['E']:07d}}}", "date": ld._fmt(ts), "user": who.user, "pc": pc,
                "to": ";".join(ev.get("to") or []), "cc": ";".join(ev.get("cc") or []),
                "bcc": ";".join(ev.get("bcc") or []), "from": str(ev.get("from") or f"{who.user}@dtaa.com"),
                "size": int(ev.get("size") or sum(sizes) or 0), "attachments": len(ev.get("filenames") or []), "content": ""})
        elif kind == "web_visit":
            url = str(ev.get("url") or "").strip()
            if not url.lower().startswith(("http://", "https://")) or len(url) > 500 or not urlparse(url).hostname:
                raise BadEndpointEvent("web_visit needs a full http(s) URL (max 500 characters)")
            seq["H"] += 1
            by_source["http"].append({"id": f"{{H-{seq['H']:07d}}}", "date": ld._fmt(ts), "user": who.user,
                                      "pc": pc, "url": url, "content": ""})
        else:  # file_copy
            names = ev.get("filenames") or []
            if not names or not all(isinstance(n, str) and n for n in names):
                raise BadEndpointEvent("file_copy needs a non-empty list of file names")
            sizes = ev.get("sizes")
            if sizes is not None and (not isinstance(sizes, list) or len(sizes) != len(names)):
                raise BadEndpointEvent("sizes must be a list with one entry per file name")
            for name in names:
                seq["F"] += 1
                by_source["file"].append({
                    "id": f"{{F-{seq['F']:07d}}}", "date": ld._fmt(ts), "user": who.user, "pc": pc,
                    "filename": name[:240], "to_removable_media": "True", "content": ""})
    return by_source, last




def _clean_hashes(ev: dict) -> list[str | None]:
    names = ev.get("filenames") or []
    raw = ev.get("hashes") or []
    out: list[str | None] = []
    for i in range(len(names)):
        h = raw[i] if i < len(raw) else None
        out.append(h.lower() if isinstance(h, str) and len(h) == 64 and all(c in "0123456789abcdefABCDEF" for c in h) else None)
    return out


def _is_reported_fact(ev: dict, policy: Policy, account: str) -> bool:
    """True only for a USB agent reporting a copy that already happened. The `via` label is
    written by the client, so it is believed only from a registered reporter account
    (config/protection.yaml `fact_reporters`); everyone else is policy-checked.
    An empty account means an in-process caller, not an HTTP request."""
    if str(ev.get("via") or "agent") != "agent":
        return False
    return not account or account in (policy.raw.get("fact_reporters") or [])


def apply_policy(events: list[dict], policy: Policy | None = None, account: str = "") -> list[dict]:
    """Run the secret-file policy over every file-carrying event except a registered USB
    agent's report of a finished copy. Blocked attempts stay in `events` (they are still evidence for the
    detection engine); each blocked file gets a reason, recorded on the event as
    `_blocked` and written to the activity log. Returns the flat list of blocks."""
    policy = policy or load_policy()
    blocks: list[dict] = []
    for ev in events:
        ev.pop("_blocked", None)          # never trust a client-supplied verdict
        if ev.get("kind") not in ("file_copy", "email_send") or _is_reported_fact(ev, policy, account):
            continue
        names = [str(n) for n in (ev.get("filenames") or [])]
        decisions = policy.decide_all(zip(names, _clean_hashes(ev)))
        ev["_blocked"] = [{"name": d.name, "reason": d.reason, "rule": d.rule} for d in decisions if not d.allowed]
        blocks += [{**b, "via": str(ev.get("via")), "kind": ev["kind"]} for b in ev["_blocked"]]
    return blocks


def current_lane(user_id: str) -> dict:
    """The employee's current live lane (what lane-aware tightening reads)."""
    ld._who(user_id)
    best = max(ld._LIVE_INCIDENTS.get(user_id, []), key=lambda i: i.risk, default=None)
    if best is None:
        return {"user_id": user_id, "lane": "MONITOR", "risk": 0.0, "confidence": 0.0}
    return {"user_id": user_id, "lane": best.triage_lane, "risk": round(best.risk, 1), "confidence": round(best.confidence, 2)}


def ingest(events: list[dict], user_id: str, pc_role: str, db: Session,
           cfg: Config | None = None, now: dt.datetime | None = None, account: str = "") -> dict:
    if not events:
        raise BadEndpointEvent("no events")
    if len(events) > MAX_EVENTS:
        raise BadEndpointEvent(f"too many events in one request (max {MAX_EVENTS})")
    if pc_role not in ("foreign", "own"):
        raise BadEndpointEvent("pc_role must be 'foreign' or 'own'")
    cfg = cfg or load_config()
    now = now or ld.demo_now()
    who = ld._who(user_id)             # UnknownDemoAction if the employee is not in the dataset
    blocked = apply_policy(events, account=account)
    # Alert the admin portal at once, before the slow re-score. The browser extension's
    # blocks are already recorded by /check-files, so they are not recorded twice.
    for ev in events:
        if ev.get("_blocked") and ev.get("via") != "extension":
            block_alerts.record(db, account=account, user_id=user_id, via=str(ev.get("via") or "agent"),
                                names=[b["name"] for b in ev["_blocked"]], site=str(ev.get("device") or ""))
    with ld._LOCK:
        seq = ld._next_ids()
        by_source, last_ts = build_rows(events, who, pc_role, now, seq)
        for source, rows in by_source.items():
            if rows:
                ld._append_rows(ld.DEMO_RAW_DIR / f"{source}.csv", ld._FILE_SPECS[source], rows)
        _log_activity(events, who, now, account)

    pipeline = ld.rescore(cfg, user_id)
    incidents = ld.persist_demo_result(db, pipeline, cfg, user_id)
    day = last_ts.date()
    todays = [i for i in incidents if i.window_start.date() <= day <= i.window_end.date()]
    return {
        "user_id": user_id,
        "accepted": len(events),
        "source": "endpoint_agent",
        "blocked": blocked,
        "injected_through": last_ts.isoformat(),
        "incidents_today": [
            {"incident_id": i.incident_id, "risk": round(i.risk, 1), "confidence": round(i.confidence, 2),
             "triage_lane": i.triage_lane, "signal_count": i.signal_count, "event_count": i.event_count,
             "categories": list(i.categories), "stages": list(i.stages)} for i in todays],
        "request_id": uuid.uuid4().hex[:8],
    }


def status(user_id: str) -> dict:
    """What the employee page shows: who this laptop is, the activity the
    agent reported (newest first, file copies grouped per burst), and the
    engine's current live verdict for them."""
    who = ld._who(user_id)
    person = next((r for r in ld.roster() if r["user_id"] == user_id), {})
    import csv as _csv
    items: list[dict] = []
    dev = ld.INJECTED_DIR / "device.csv"
    if dev.exists():
        with dev.open(newline="", encoding="utf-8") as fh:
            for r in _csv.DictReader(fh):
                if r.get("user") == user_id:
                    items.append({"ts": r["date"], "kind": "usb_" + r["activity"].lower(), "count": 1})
    fil = ld.INJECTED_DIR / "file.csv"
    bursts: dict[str, int] = {}
    if fil.exists():
        with fil.open(newline="", encoding="utf-8") as fh:
            for r in _csv.DictReader(fh):
                if r.get("user") == user_id:
                    bursts[r["date"]] = bursts.get(r["date"], 0) + 1
    items += [{"ts": t, "kind": "file_copy", "count": n} for t, n in bursts.items()]
    items.sort(key=lambda x: dt.datetime.strptime(x["ts"], ld.DEMO_TS), reverse=True)
    live = ld._LIVE_INCIDENTS.get(user_id, [])
    best = max(live, key=lambda i: i.risk, default=None)
    verdict = None if best is None else {
        "risk": round(best.risk, 1), "confidence": round(best.confidence, 2),
        "triage_lane": best.triage_lane, "stages": list(best.stages),
        "signal_count": best.signal_count, "incident_id": best.incident_id}
    activity: list[dict] = []
    log = ld.INJECTED_DIR / ACTIVITY_LOG
    if log.exists():
        for line in log.read_text(encoding="utf-8").splitlines():
            try:
                a = json.loads(line)
            except ValueError:
                continue
            if a.get("user") == user_id:
                activity.append(a)
    activity.reverse()
    return {"user_id": user_id, "person": person, "pc": who.foreign_pc, "events": items[:40],
            "activity": activity[:60],
            "event_total": sum(i["count"] for i in items), "verdict": verdict}


def sources(user_id: str) -> dict:
    """Which logged-in accounts reported live activity for this employee, so an
    analyst can confirm the activity came from the account that signed in on the
    employee workspace (same username)."""
    ld._who(user_id)
    log = ld.INJECTED_DIR / ACTIVITY_LOG
    by_acct: dict[str, dict] = {}
    if log.exists():
        for line in log.read_text(encoding="utf-8").splitlines():
            try:
                a = json.loads(line)
            except ValueError:
                continue
            if a.get("user") != user_id:
                continue
            r = by_acct.setdefault(a.get("account") or "(unknown)", {"account": a.get("account") or "(unknown)",
                                   "events": 0, "files": 0, "blocked": 0, "last_ts": "", "via": set(), "devices": set()})
            r["events"] += 1
            r["files"] += len(a.get("files") or [])
            r["blocked"] += len(a.get("blocked") or [])
            r["last_ts"] = max(r["last_ts"], a["ts"]) if r["last_ts"] else a["ts"]
            r["via"].add(a.get("via") or "agent")
            if a.get("device"):
                r["devices"].add(a["device"])
    out = [{**r, "via": sorted(r["via"]), "devices": sorted(r["devices"])} for r in by_acct.values()]
    out.sort(key=lambda r: r["last_ts"], reverse=True)
    return {"user_id": user_id, "reporters": out}
