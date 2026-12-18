from __future__ import annotations

from typing import Any

from api.schemas.common import ApiModel


class LiveDemoInjectRequest(ApiModel):
    actions: list[str] | None = None   # named steps, e.g. ["offhours_logon", "usb_connect_foreign"]
    scenario: bool = False             # True: run the full staged 5-step PRD scenario instead
    # True: land these actions a few minutes after the most recently injected
    # event (same day, same correlation window) instead of starting a fresh
    # day - what makes a step-by-step demo build ONE incident whose risk
    # climbs, rather than five unrelated single-signal days.
    continue_attack: bool = False
    user_id: str | None = None         # which employee plays the insider (default AA0000)
    severity: str | None = None        # "low" (logon + USB) or "high" (full kill chain); overrides actions/scenario


class LiveDemoIncidentOut(ApiModel):
    incident_id: str
    risk: float
    confidence: float
    triage_lane: str
    signal_count: int
    event_count: int
    categories: list[str]
    stages: list[int]
    mitigation: dict[str, Any] | None = None


class LiveDemoInjectResponse(ApiModel):
    user_id: str
    injected_through: str
    incidents_today: list[LiveDemoIncidentOut]
    total_incidents_for_user: int
