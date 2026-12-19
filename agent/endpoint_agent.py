"""SentinelTrace endpoint agent: report REAL USB activity on this laptop.

Watches for removable drives (USB sticks) being plugged in or removed, and for
files appearing on them, and sends those events to your SentinelTrace API,
where the same engine that scores the demo attacks scores them.

    set SENTINEL_AGENT_USER=admin
    set SENTINEL_AGENT_PASSWORD=...          (never put this in code)
    python -m agent.endpoint_agent --user AA0000

What it sends: event kind, timestamp, and file NAMES. Never file contents.
Use --redact-names to send a hash + extension instead of the real name.
Nothing is sent anywhere except the API URL you give (default: localhost).
Use --dry-run to print events without sending. Stop with Ctrl+C.

Standard library only (ctypes for Windows drive detection), light on an
old laptop: one poll every --interval seconds.
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import http.cookiejar
import json
import os
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable

DRIVE_REMOVABLE = 2


def list_removable_drives() -> list[str]:
    """Drive roots like 'E:\\' that Windows reports as removable. Empty list on non-Windows."""
    if os.name != "nt":
        return []
    mask = ctypes.windll.kernel32.GetLogicalDrives()
    out = []
    for i in range(26):
        if mask & (1 << i):
            root = f"{chr(65 + i)}:\\"
            if ctypes.windll.kernel32.GetDriveTypeW(root) == DRIVE_REMOVABLE:
                out.append(root)
    return out


_PS = ("Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -like 'USB*' -and "
       "($_.Class -eq 'WPD' -or $_.Class -eq 'DiskDrive') } | "
       "ForEach-Object { $_.InstanceId + '|' + $_.FriendlyName }")


def list_usb_devices() -> dict[str, str] | None:
    """External USB storage-like devices Windows currently sees: {instance id: name}.
    Covers pen drives (DiskDrive) AND phones/cameras in file-transfer mode (WPD),
    which have no drive letter. None if the query is unavailable (then the agent
    falls back to drive-letter detection only)."""
    if os.name != "nt":
        return None
    import subprocess
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS],
                             capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    devs = {}
    for line in out.splitlines():
        iid, _, name = line.strip().partition("|")
        if iid:
            devs[iid] = name or iid
    return devs


def scan_files(root: str, limit: int = 5000) -> dict[str, tuple[int, float]]:
    """{relative path: (size, mtime)} for files on a drive, capped so a big stick can't stall the poll."""
    found: dict[str, tuple[int, float]] = {}
    stack = [root]
    while stack and len(found) < limit:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            if e.name.lower() not in ("system volume information", "$recycle.bin"):
                                stack.append(e.path)
                        else:
                            st = e.stat()
                            found[os.path.relpath(e.path, root)] = (st.st_size, st.st_mtime)
                    except OSError:
                        continue
        except OSError:
            continue
    return found


def redact(name: str) -> str:
    """Hash the stem, keep the extension (the engine only needs the extension)."""
    stem, ext = os.path.splitext(os.path.basename(name))
    return hashlib.sha256(stem.encode()).hexdigest()[:10] + ext


def _local_now() -> datetime:
    """Laptop clock with its UTC offset, so the server can convert to demo time."""
    return datetime.now().astimezone()


@dataclass
class Watcher:
    """Pure state machine: feed it what is visible now, it returns the events.
    Kept free of I/O so it is unit-testable without a real USB stick."""
    redact_names: bool = False
    batch_quiet_seconds: float = 3.0
    drives: dict[str, dict] = field(default_factory=dict)   # root -> {"files": {...}, "pending": [...], "last_new": ts}
    started: bool = False
    devices: dict[str, str] | None = None        # last seen USB devices; None = not tracked (fallback mode)
    devices_started: bool = False

    def _copy_event(self, root: str, st: dict, wall: Callable[[], datetime]) -> dict:
        names = sorted(set(st["pending"]))
        st["pending"] = []
        return {"kind": "file_copy", "ts": wall().isoformat(timespec="seconds"), "drive": root,
                "filenames": [redact(n) if self.redact_names else os.path.basename(n) for n in names],
                "sizes": [int(st["files"].get(n, (0, 0))[0]) for n in names]}

    def step_devices(self, current: dict[str, str] | None,
                     wall: Callable[[], datetime] = _local_now) -> list[dict]:
        """USB plug-in / removal from the device list (works for phones too)."""
        if current is None:
            return []
        first = not self.devices_started
        self.devices_started = True
        prev = self.devices or {}
        self.devices = dict(current)
        if first:                      # devices already plugged in when the agent started are not new
            return []
        ev = []
        for iid in sorted(set(current) - set(prev)):
            ev.append({"kind": "usb_connect", "ts": wall().isoformat(timespec="seconds"),
                       "drive": current[iid]})
        for iid in sorted(set(prev) - set(current)):
            ev.append({"kind": "usb_disconnect", "ts": wall().isoformat(timespec="seconds"),
                       "drive": prev[iid]})
        return ev

    def step(self, visible: dict[str, dict[str, tuple[int, float]]], now: float,
             wall: Callable[[], datetime] = _local_now) -> list[dict]:
        events: list[dict] = []
        first_poll = not self.started
        self.started = True
        for root, files in visible.items():
            if root not in self.drives:
                # Existing files at plug-in time are NOT copies: only later additions are.
                self.drives[root] = {"files": dict(files), "pending": [], "last_new": 0.0}
                if not first_poll and self.devices is None:   # device list reports the plug-in when tracked
                    events.append({"kind": "usb_connect", "ts": wall().isoformat(timespec="seconds"), "drive": root})
                continue
            st = self.drives[root]
            new = [p for p, meta in files.items() if p not in st["files"] or st["files"][p] != meta]
            if new:
                st["pending"].extend(new)
                st["last_new"] = now
            st["files"] = dict(files)
            # Send the batch once the copy has gone quiet (one burst = one event).
            if st["pending"] and now - st["last_new"] >= self.batch_quiet_seconds:
                events.append(self._copy_event(root, st, wall))
        for root in sorted(set(self.drives) - set(visible)):
            st = self.drives.pop(root)
            if st["pending"]:                                   # unplugged mid-copy: flush what was seen
                events.append(self._copy_event(root, st, wall))
            if self.devices is None:
                events.append({"kind": "usb_disconnect", "ts": wall().isoformat(timespec="seconds"), "drive": root})
        return events


class Api:
    def __init__(self, base: str, username: str, password: str):
        self.base = base.rstrip("/")
        self.cj = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cj))
        self.username, self.password = username, password
        self.logged_in = False

    def _post(self, path: str, body: dict) -> dict:
        req = urllib.request.Request(self.base + path, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with self.opener.open(req, timeout=60) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}

    def login(self) -> None:
        self._post("/api/v1/auth/login", {"username": self.username, "password": self.password})
        self.logged_in = True

    def report_devices(self, names: list[str]) -> dict:
        path = "/api/v1/live-demo/endpoint-devices"
        try:
            if not self.logged_in:
                self.login()
            return self._post(path, {"devices": names})
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                self.login()
                return self._post(path, {"devices": names})
            raise

    def send(self, events: list[dict], user: str, pc_role: str) -> dict:
        payload = {"user_id": user, "pc_role": pc_role,
                   "events": [{**{k: v for k, v in e.items() if k != "drive"}, "device": e.get("drive", ""), "via": "agent"}
                              for e in events]}
        try:
            if not self.logged_in:
                self.login()
            return self._post("/api/v1/live-demo/endpoint-events", payload)
        except urllib.error.HTTPError as exc:
            if exc.code == 401:                                  # session expired: log in once and retry
                self.login()
                return self._post("/api/v1/live-demo/endpoint-events", payload)
            raise


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Report real USB activity to SentinelTrace.")
    ap.add_argument("--api", default="http://127.0.0.1:8000", help="SentinelTrace API base URL")
    ap.add_argument("--user", default="AA0000", help="employee id this laptop plays in the demo dataset")
    ap.add_argument("--pc-role", choices=["foreign", "own"], default="foreign",
                    help="'foreign' = USB used on a colleague's PC (scores higher); 'own' = on the user's own PC")
    ap.add_argument("--interval", type=float, default=2.0, help="seconds between polls")
    ap.add_argument("--redact-names", action="store_true", help="send hashed file names + extension only")
    ap.add_argument("--dry-run", action="store_true", help="print events, send nothing")
    args = ap.parse_args(argv)

    local = os.path.join(os.path.dirname(os.path.abspath(__file__)), "agent.local.env")
    if os.path.exists(local):                       # optional gitignored file; real env vars win
        for line in open(local, encoding="utf-8"):
            k, _, v = line.strip().partition("=")
            if k and v:
                os.environ.setdefault(k, v)
    username = os.environ.get("SENTINEL_AGENT_USER", "")
    password = os.environ.get("SENTINEL_AGENT_PASSWORD", "")
    if not args.dry_run and not (username and password):
        print("Set SENTINEL_AGENT_USER and SENTINEL_AGENT_PASSWORD (environment variables), or use --dry-run.")
        return 2
    if os.name != "nt":
        print("Note: removable-drive detection is Windows-only in this version; nothing will be detected here.")

    api = None if args.dry_run else Api(args.api, username, password)
    watcher = Watcher(redact_names=args.redact_names)
    devs = list_usb_devices()
    print("USB devices seen now: " + (", ".join(sorted(devs.values())) if devs else "none") +
          ("" if devs is not None else " (device query unavailable: drive-letter detection only)"))
    print(f"Watching removable drives as {args.user} ({args.pc_role} PC)"
          f"{' [dry run]' if args.dry_run else ' -> ' + args.api}. Ctrl+C to stop.")
    next_dev_poll = 0.0
    try:
        while True:
            events = []
            if time.monotonic() >= next_dev_poll:        # PowerShell query is ~1 s on an old laptop: poll it less often
                found = list_usb_devices()
                events += watcher.step_devices(found)
                if api is not None and found is not None:    # let a hosted server list this laptop's devices
                    try:
                        api.report_devices(sorted(found.values()))
                    except (urllib.error.URLError, OSError) as exc:
                        print(f"  could not report devices ({exc})")
                next_dev_poll = time.monotonic() + max(args.interval, 4.0)
            visible = {root: scan_files(root) for root in list_removable_drives()}
            events += watcher.step(visible, time.monotonic())
            if events:
                for e in events:
                    extra = f" ({len(e['filenames'])} files)" if e["kind"] == "file_copy" else ""
                    print(f"{e['ts']}  {e['kind']}{extra}  {e['drive']}")
                if api is not None:
                    try:
                        res = api.send(events, args.user, args.pc_role)
                        for inc in res.get("incidents_today", []):
                            print(f"  -> risk {inc['risk']}, {inc['triage_lane']}, confidence {inc['confidence']}")
                    except (urllib.error.URLError, OSError) as exc:
                        print(f"  could not reach the API ({exc}); events dropped, will keep watching")
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("Stopped.")
        return 0


if __name__ == "__main__":
    sys.exit(main())
