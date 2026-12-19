"""HTTP client the standalone prevention processes (mail gateway, DNS filter) use to talk to
the SentinelTrace API: log in once (cookie session, re-login on 401), read a user's current
lane, and post events so blocked attempts still reach the detection engine.

Standard library only. Credentials come from SENTINEL_AGENT_USER / SENTINEL_AGENT_PASSWORD
(or the git-ignored agent/agent.local.env), never from code."""
from __future__ import annotations

import http.cookiejar
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path


def load_local_env() -> None:
    local = Path(__file__).resolve().parents[1] / "agent" / "agent.local.env"
    if local.exists():
        for line in local.read_text(encoding="utf-8").splitlines():
            k, _, v = line.strip().partition("=")
            if k and v:
                os.environ.setdefault(k, v)


class PreventionClient:
    LANE_TTL = 3.0           # seconds a lane lookup is reused

    def __init__(self, base: str, username: str, password: str, timeout: float = 30.0):
        self.base = base.rstrip("/")
        self.username, self.password, self.timeout = username, password, timeout
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.logged_in = False
        self._lanes: dict[str, tuple[float, str]] = {}

    @classmethod
    def from_env(cls, base: str = "http://127.0.0.1:8000") -> "PreventionClient":
        load_local_env()
        return cls(base, os.environ.get("SENTINEL_AGENT_USER", ""), os.environ.get("SENTINEL_AGENT_PASSWORD", ""))

    def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"} if data else {})
        with self.opener.open(req, timeout=self.timeout) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}

    def request(self, method: str, path: str, body: dict | None = None) -> dict:
        try:
            if not self.logged_in:
                self.login()
            return self._call(method, path, body)
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                self.login()
                return self._call(method, path, body)
            raise

    def login(self) -> None:
        self._call("POST", "/api/v1/auth/login", {"username": self.username, "password": self.password})
        self.logged_in = True

    def lane(self, user_id: str) -> str:
        """Current lane for an employee; MONITOR (the least restrictive) if the API cannot say."""
        hit = self._lanes.get(user_id)
        if hit and time.monotonic() - hit[0] < self.LANE_TTL:
            return hit[1]
        try:
            lane = self.request("GET", f"/api/v1/live-demo/lane?user_id={user_id}").get("lane") or "MONITOR"
        except (urllib.error.URLError, OSError, ValueError):
            lane = hit[1] if hit else "MONITOR"
        self._lanes[user_id] = (time.monotonic(), lane)
        return lane

    def post_events(self, user_id: str, events: list[dict], pc_role: str = "own") -> dict:
        return self.request("POST", "/api/v1/live-demo/endpoint-events",
                            {"user_id": user_id, "pc_role": pc_role, "events": events})
