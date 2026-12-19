"""Endpoint agent: the pure watcher state machine (no real USB needed) and the
real API path it feeds (real engine, scratch DB, same approach as test_rings_api)."""
from __future__ import annotations

import shutil
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

import api.live_demo as live_demo
from agent.endpoint_agent import Watcher, redact

API = "/api/v1"
WALL = lambda: datetime(2026, 1, 1, 12, 0, 0)  # noqa: E731


def _files(*names):
    return {n: (10, 1.0) for n in names}


# ------------------------------------------------------------------ watcher
def test_drive_present_at_start_is_not_a_plug_in():
    w = Watcher()
    assert w.step({"E:\\": _files("old.txt")}, now=0.0, wall=WALL) == []


def test_plug_in_then_copy_then_unplug_emits_real_sequence():
    w = Watcher(batch_quiet_seconds=3.0)
    assert w.step({}, 0.0, WALL) == []                                     # agent starts, nothing plugged
    ev = w.step({"E:\\": _files("existing.txt")}, 1.0, WALL)
    assert [e["kind"] for e in ev] == ["usb_connect"]
    # files that were already on the stick are NOT reported as copies
    assert w.step({"E:\\": _files("existing.txt")}, 2.0, WALL) == []
    # copy starts; batch is held until things go quiet
    assert w.step({"E:\\": _files("existing.txt", "a.xlsx", "b.pdf")}, 3.0, WALL) == []
    assert w.step({"E:\\": _files("existing.txt", "a.xlsx", "b.pdf", "c.zip")}, 4.0, WALL) == []
    ev = w.step({"E:\\": _files("existing.txt", "a.xlsx", "b.pdf", "c.zip")}, 8.0, WALL)
    assert [e["kind"] for e in ev] == ["file_copy"]
    assert ev[0]["filenames"] == ["a.xlsx", "b.pdf", "c.zip"]              # one burst = one event
    ev = w.step({}, 9.0, WALL)
    assert [e["kind"] for e in ev] == ["usb_disconnect"]


def test_unplug_mid_copy_flushes_what_was_seen():
    w = Watcher()
    w.step({}, 0.0, WALL)
    w.step({"E:\\": {}}, 1.0, WALL)
    w.step({"E:\\": _files("x.docx")}, 2.0, WALL)
    ev = w.step({}, 3.0, WALL)
    assert [e["kind"] for e in ev] == ["file_copy", "usb_disconnect"]


def test_redaction_keeps_only_extension_and_a_hash():
    assert redact("Payroll_2026.xlsx").endswith(".xlsx")
    assert "Payroll" not in redact("Payroll_2026.xlsx")
    w = Watcher(redact_names=True, batch_quiet_seconds=0.0)
    w.step({}, 0.0, WALL)
    w.step({"E:\\": {}}, 1.0, WALL)
    ev = w.step({"E:\\": _files("Payroll_2026.xlsx")}, 2.0, WALL)
    assert ev and "Payroll" not in ev[0]["filenames"][0] and ev[0]["filenames"][0].endswith(".xlsx")


# ---------------------------------------------------------------------- API
@pytest.fixture(autouse=True)
def _restore_demo_csvs():
    backup = live_demo.DEMO_RAW_DIR / "_original"
    files = ["logon.csv", "device.csv", "file.csv", "http.csv", "email.csv"]

    def restore():
        for name in files:
            src, dst = backup / name, live_demo.DEMO_RAW_DIR / name
            if src.exists():
                shutil.copyfile(src, dst)
        shutil.rmtree(live_demo.INJECTED_DIR, ignore_errors=True)
        live_demo._LIVE_INCIDENTS.clear()

    restore()
    yield
    restore()


@pytest.fixture
def auth_client():
    from api.db.base import Base
    from api.db.session import SessionLocal, engine
    from api.main import app
    from api.models.identity import Account
    from api.security.passwords import hash_password

    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        if not db.query(Account).filter(Account.username == "agent_test").first():
            db.add(Account(username="agent_test", display_name="Agent Test", role="detection_engineer",
                           password_hash=hash_password("AgentTest!2026")))
            db.commit()
    c = TestClient(app)
    assert c.post(f"{API}/auth/login", json={"username": "agent_test", "password": "AgentTest!2026"}).status_code == 200
    return c


def test_endpoint_events_require_a_session():
    from api.main import app
    r = TestClient(app).post(f"{API}/live-demo/endpoint-events", json={"events": [{"kind": "usb_connect"}]})
    assert r.status_code == 401


@pytest.mark.parametrize("body", [
    {"events": []},
    {"events": [{"kind": "launch_missiles"}]},
    {"events": [{"kind": "file_copy", "filenames": []}]},
    {"events": [{"kind": "usb_connect", "ts": "not-a-time"}]},
    {"events": [{"kind": "usb_connect"}], "pc_role": "elsewhere"},
    {"events": [{"kind": "usb_connect"}], "user_id": "NOBODY"},
])
def test_bad_endpoint_events_are_400(auth_client, body):
    assert auth_client.post(f"{API}/live-demo/endpoint-events", json=body).status_code == 400


def test_real_usb_events_become_real_engine_rows(auth_client):
    files = [f"Q{i:02d}.xlsx" for i in range(45)]
    r = auth_client.post(f"{API}/live-demo/endpoint-events", json={
        "user_id": "AA0000", "pc_role": "foreign",
        "events": [{"kind": "usb_connect"}, {"kind": "file_copy", "filenames": files},
                   {"kind": "usb_disconnect"}]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["accepted"] == 3 and body["source"] == "endpoint_agent"
    assert body["incidents_today"], "real USB activity should surface as an incident"
    inc = body["incidents_today"][0]
    assert inc["risk"] > 0 and inc["signal_count"] >= 1
    rows = (live_demo.INJECTED_DIR / "file.csv").read_text(encoding="utf-8")
    assert "Q00.xlsx" in rows and rows.count("True") == 45
    assert "Connect" in (live_demo.INJECTED_DIR / "device.csv").read_text(encoding="utf-8")


def test_employee_page_and_status_show_real_events(auth_client):
    assert "Employee Workspace" in auth_client.get(f"{API}/live-demo/laptop").text      # page is public, like the console
    empty = auth_client.get(f"{API}/live-demo/endpoint-status?user_id=AA0000").json()
    assert empty["events"] == [] and empty["verdict"] is None
    auth_client.post(f"{API}/live-demo/endpoint-events", json={
        "user_id": "AA0000", "events": [{"kind": "usb_connect"},
                                        {"kind": "file_copy", "filenames": [f"f{i}.xlsx" for i in range(45)]}]})
    s = auth_client.get(f"{API}/live-demo/endpoint-status?user_id=AA0000").json()
    kinds = {e["kind"]: e["count"] for e in s["events"]}
    assert kinds == {"usb_connect": 1, "file_copy": 45}
    assert s["verdict"] and s["verdict"]["risk"] > 0
    assert auth_client.get(f"{API}/live-demo/endpoint-status?user_id=NOBODY").status_code == 400


def test_phone_style_device_without_a_drive_letter_is_reported():
    w = Watcher()
    w.devices = {}
    assert w.step_devices({"USB\\VID_1": "Redmi 13C 5G"}, WALL) == []           # present at start: not new
    assert w.step_devices({"USB\\VID_1": "Redmi 13C 5G"}, WALL) == []
    ev = w.step_devices({"USB\\VID_1": "Redmi 13C 5G", "USB\\VID_2": "Pen drive"}, WALL)
    assert [(e["kind"], e["drive"]) for e in ev] == [("usb_connect", "Pen drive")]
    ev = w.step_devices({"USB\\VID_2": "Pen drive"}, WALL)
    assert [(e["kind"], e["drive"]) for e in ev] == [("usb_disconnect", "Redmi 13C 5G")]
    # when devices are tracked, a drive letter appearing does not send a second connect
    w.step({}, 0.0, WALL)
    assert w.step({"E:\\": {}}, 1.0, WALL) == []


def test_portal_share_to_phone_logs_names_sizes_device_and_scores(monkeypatch, auth_client):
    import api.live_demo_endpoint as ep
    monkeypatch.setattr(ep, "_DEV_CACHE", {"t": 1e18, "devs": {"USB\\VID_1": "Redmi 13C 5G"}})
    assert auth_client.get(f"{API}/live-demo/endpoint-devices").json() == {"devices": ["Redmi 13C 5G"]}
    names = [f"payroll_{i:02d}.xlsx" for i in range(45)]
    r = auth_client.post(f"{API}/live-demo/endpoint-events", json={"user_id": "AA0000", "events": [{
        "kind": "file_copy", "device": "Redmi 13C 5G", "via": "portal", "filenames": names,
        "sizes": [1000 + i for i in range(45)]}]})
    assert r.status_code == 200, r.text
    act = auth_client.get(f"{API}/live-demo/endpoint-status?user_id=AA0000").json()["activity"]
    assert act[0]["device"] == "Redmi 13C 5G" and act[0]["via"] == "portal"
    assert act[0]["files"][0] == {"name": "payroll_00.xlsx", "size": 1000} and len(act[0]["files"]) == 45
    bad = auth_client.post(f"{API}/live-demo/endpoint-events", json={"events": [
        {"kind": "file_copy", "filenames": ["a.txt"], "sizes": [1, 2]}]})
    assert bad.status_code == 400


def test_admin_can_see_which_account_reported_the_live_activity(auth_client):
    auth_client.post(f"{API}/live-demo/endpoint-events", json={"user_id": "AA0000", "events": [
        {"kind": "file_copy", "device": "Redmi 13C 5G", "via": "portal", "filenames": ["a.xlsx", "b.pdf"], "sizes": [1, 2]}]})
    rep = auth_client.get(f"{API}/live-demo/endpoint-sources?user_id=AA0000").json()["reporters"]
    assert len(rep) == 1 and rep[0]["account"] == "agent_test"            # the logged-in username, not a guess
    assert rep[0]["files"] == 2 and rep[0]["via"] == ["portal"] and rep[0]["devices"] == ["Redmi 13C 5G"]


def test_portal_external_link_visit_is_recorded_and_scored_as_a_web_event(auth_client):
    bad = auth_client.post(f"{API}/live-demo/endpoint-events", json={"events": [{"kind": "web_visit", "url": "javascript:alert(1)"}]})
    assert bad.status_code == 400
    r = auth_client.post(f"{API}/live-demo/endpoint-events", json={"user_id": "AA0000", "pc_role": "own", "events": [
        {"kind": "web_visit", "url": "https://pastebin.com/upload?doc=x", "via": "portal"}] * 3})
    assert r.status_code == 200, r.text
    assert "pastebin.com" in (live_demo.INJECTED_DIR / "http.csv").read_text(encoding="utf-8")
    act = auth_client.get(f"{API}/live-demo/endpoint-status?user_id=AA0000").json()["activity"]
    assert act[0]["kind"] == "web_visit" and act[0]["domain"] == "pastebin.com"


def test_agent_reported_devices_are_listed_by_a_server_with_no_usb_port(auth_client, monkeypatch):
    """A hosted server cannot see the employee's phone; the laptop agent tells it."""
    import time

    from api import live_demo_endpoint as ep
    monkeypatch.setattr(ep, "_DEV_CACHE", {"t": 1e18, "devs": {}})         # the server itself sees nothing
    monkeypatch.setattr(ep, "_AGENT_DEVS", {"t": 0.0, "devs": []})
    assert auth_client.get(f"{API}/live-demo/endpoint-devices").json() == {"devices": []}
    r = auth_client.post(f"{API}/live-demo/endpoint-devices", json={"devices": ["Redmi 13C 5G", " ", "Redmi 13C 5G"]})
    assert r.status_code == 200 and r.json() == {"devices": ["Redmi 13C 5G"]}
    assert auth_client.get(f"{API}/live-demo/endpoint-devices").json() == {"devices": ["Redmi 13C 5G"]}
    monkeypatch.setitem(ep._AGENT_DEVS, "t", time.monotonic() - ep.AGENT_REPORT_TTL - 1)   # agent went quiet
    assert auth_client.get(f"{API}/live-demo/endpoint-devices").json() == {"devices": []}


def test_demo_clock_is_india_time_whatever_the_server_zone():
    """Render runs on UTC; the demo must still stamp events in Indian time (UTC+05:30)."""
    import datetime as dt

    from api import live_demo as ld
    from api import live_demo_endpoint as ep
    assert ld.DEMO_TZ.utcoffset(None) == dt.timedelta(hours=5, minutes=30)
    utc_now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    assert abs((ld.demo_now() - utc_now) - dt.timedelta(hours=5, minutes=30)) < dt.timedelta(seconds=5)
    now = dt.datetime(2026, 12, 19, 18, 0, 0)
    # an agent on a UTC laptop and one on an IST laptop report the same instant -> same demo time
    a = ep._ts("2026-12-19T12:30:00+00:00", now)
    b = ep._ts("2026-12-19T18:00:00+05:30", now)
    assert a == b == dt.datetime(2026, 12, 19, 18, 0, 0)
