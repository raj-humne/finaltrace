"""Prevention foundation: the secret-file policy, the portal-share block, and the shared
endpoints (check-files, protected-hashes, lane). Real policy, real demo files, real engine."""
from __future__ import annotations

import pathlib

import pytest

from engine.protect import load_policy, sha256_bytes
from tests.test_endpoint_agent import _restore_demo_csvs, auth_client  # noqa: F401  (reused fixtures)

API = "/api/v1"
DEMO = pathlib.Path(__file__).resolve().parents[1] / "data" / "demo_files"
SECRET = {"client_database_export.csv", "product_roadmap_2027.txt", "signing_keys_backup.txt"}


def _hash(name: str) -> str:
    return sha256_bytes((DEMO / name).read_bytes())


# ------------------------------------------------------------------ policy
def test_demo_set_is_ten_files_three_secret():
    files = sorted(p.name for p in DEMO.iterdir())
    assert len(files) == 10
    policy = load_policy()
    blocked = {n for n in files if not policy.decide(n, _hash(n)).allowed}
    assert blocked == SECRET


def test_renaming_a_secret_file_does_not_bypass_the_hash():
    policy = load_policy()
    d = policy.decide("holiday_photos.txt", _hash("client_database_export.csv"))
    assert not d.allowed and d.rule == "hash" and "secret" in d.reason


def test_name_pattern_is_the_fallback_when_there_is_no_hash():
    policy = load_policy()
    assert policy.decide("Client_Database_v2.csv").rule == "pattern"
    assert policy.decide("lunch_menu.txt").allowed


def test_lane_tightening_config():
    policy = load_policy()
    assert policy.mail_action("AUTO_FLAG") == "hold"
    assert policy.mail_action("ANALYST_REVIEW") == "log"
    assert policy.mail_action("MONITOR") == "allow"
    assert policy.blocked_categories("MONITOR") == []
    assert "leak_platform" in policy.blocked_categories("ANALYST_REVIEW")
    assert {"leak_platform", "cloud_storage"} <= set(policy.blocked_categories("AUTO_FLAG"))


def test_sender_mapping():
    policy = load_policy()
    assert policy.user_for_sender("employee1@dtaa.com") == "BA0001"
    assert policy.user_for_sender("Aa0000@dtaa.com") == "AA0000"
    assert policy.user_for_sender("someone@gmail.com") is None
    assert policy.is_external("x@gmail.com") and not policy.is_external("x@dtaa.com")


# ------------------------------------------------------------------ portal share
def _share(client, names, with_hash=True, user="BA0001"):
    ev = {"kind": "file_copy", "device": "Redmi 13C 5G", "via": "portal", "filenames": names,
          "sizes": [(DEMO / n).stat().st_size if (DEMO / n).exists() else 10 for n in names]}
    if with_hash:
        ev["hashes"] = [_hash(n) if (DEMO / n).exists() else "" for n in names]
    return client.post(f"{API}/live-demo/endpoint-events", json={"user_id": user, "pc_role": "foreign", "events": [ev]})


def test_portal_share_blocks_secret_files_but_still_scores_the_attempt(auth_client):
    r = _share(auth_client, sorted(SECRET))
    assert r.status_code == 200, r.text
    body = r.json()
    assert {b["name"] for b in body["blocked"]} == SECRET
    assert all(b["reason"] and b["rule"] == "hash" for b in body["blocked"])
    act = auth_client.get(f"{API}/live-demo/endpoint-status?user_id=BA0001").json()["activity"][0]
    assert {b["name"] for b in act["blocked"]} == SECRET          # recorded so the dashboard can show it
    assert body["accepted"] == 1 and body["injected_through"]     # the attempt is still evidence for the engine


def test_portal_share_blocks_a_renamed_secret_by_hash(auth_client):
    ev = {"kind": "file_copy", "device": "Redmi 13C 5G", "via": "portal", "filenames": ["holiday.txt"],
          "hashes": [_hash("signing_keys_backup.txt")], "sizes": [10]}
    r = auth_client.post(f"{API}/live-demo/endpoint-events", json={"user_id": "BA0001", "pc_role": "foreign", "events": [ev]})
    assert [b["name"] for b in r.json()["blocked"]] == ["holiday.txt"]


def test_portal_share_passes_the_seven_normal_files(auth_client):
    normal = sorted(n.name for n in DEMO.iterdir() if n.name not in SECRET)
    assert len(normal) == 7
    r = _share(auth_client, normal)
    assert r.status_code == 200 and r.json()["blocked"] == []


def _usb_report(client, via):
    ev = {"kind": "file_copy", "device": "E:\\", "filenames": ["client_database_export.csv"], "sizes": [1],
          "_blocked": []}
    if via:
        ev["via"] = via
    return client.post(f"{API}/live-demo/endpoint-events", json={"user_id": "BA0001", "pc_role": "foreign", "events": [ev]})


@pytest.mark.parametrize("via", ["agent", "", "something-else"])
def test_labelling_a_share_as_agent_does_not_skip_the_policy(auth_client, via):
    r = _usb_report(auth_client, via)          # auth_client is not a registered fact reporter
    assert [b["name"] for b in r.json()["blocked"]] == ["client_database_export.csv"]


def test_a_registered_usb_agent_reports_finished_copies_as_facts():
    from api.live_demo_endpoint import apply_policy
    ev = {"kind": "file_copy", "via": "agent", "filenames": ["client_database_export.csv"]}
    assert apply_policy([dict(ev)], account="usbagent") == []        # already happened; can only be reported
    assert apply_policy([dict(ev)], account="someone") != []
    assert apply_policy([{**ev, "via": "portal"}], account="usbagent") != []


# ------------------------------------------------------------------ shared endpoints
def test_check_files_endpoint(auth_client):
    files = [{"name": "x.txt", "sha256": _hash("client_database_export.csv")},
             {"name": "team_lunch_menu.txt", "sha256": _hash("team_lunch_menu.txt")},
             {"name": "product_roadmap_2027.txt"}]
    r = auth_client.post(f"{API}/live-demo/check-files", json={"files": files})
    assert r.status_code == 200
    d = r.json()["decisions"]
    assert [x["allow"] for x in d] == [False, True, False]
    assert d[0]["rule"] == "hash" and d[2]["rule"] == "pattern"
    assert auth_client.post(f"{API}/live-demo/check-files", json={"files": []}).status_code == 400
    assert auth_client.post(f"{API}/live-demo/check-files", json={"files": [{"sha256": "ab"}]}).status_code == 400


def test_protected_hashes_endpoint(auth_client):
    r = auth_client.get(f"{API}/live-demo/protected-hashes").json()
    assert _hash("client_database_export.csv") in r["hashes"] and len(r["hashes"]) >= 3
    assert "client_database*" in r["name_patterns"]


def test_lane_endpoint_defaults_to_monitor_for_a_clean_user(auth_client):
    r = auth_client.get(f"{API}/live-demo/lane?user_id=CA0002").json()
    assert r["lane"] == "MONITOR" and r["user_id"] == "CA0002"
    assert auth_client.get(f"{API}/live-demo/lane?user_id=NOPE").status_code == 400


def test_email_send_event_becomes_an_email_row(auth_client):
    ev = {"kind": "email_send", "via": "smtp", "from": "employee1@dtaa.com", "to": ["a@gmail.com"], "cc": [], "bcc": [],
          "external": True, "filenames": ["team_lunch_menu.txt"], "hashes": [_hash("team_lunch_menu.txt")], "sizes": [60]}
    r = auth_client.post(f"{API}/live-demo/endpoint-events", json={"user_id": "BA0001", "pc_role": "own", "events": [ev]})
    assert r.status_code == 200 and r.json()["blocked"] == []
    import api.live_demo as ld
    rows = (ld.DEMO_RAW_DIR / "email.csv").read_text(encoding="utf-8").splitlines()
    assert any("a@gmail.com" in row and "employee1@dtaa.com" in row for row in rows)


def test_registering_a_new_file_blocks_it_even_when_renamed(tmp_path):
    import shutil

    from engine.protect.policy import DEFAULT_PATH
    from tools.protect_file import register
    cfg = tmp_path / "protection.yaml"
    shutil.copyfile(DEFAULT_PATH, cfg)
    doc = tmp_path / "salary sheet.xlsx"
    doc.write_bytes(b"synthetic salary figures")
    assert load_policy(cfg).decide("x.txt", sha256_bytes(doc.read_bytes())).allowed
    assert "protected" in register(doc, cfg)
    assert load_policy(cfg).decide("x.txt", sha256_bytes(doc.read_bytes())).rule == "hash"
    assert "already registered" in register(doc, cfg)


def test_a_blocked_attempt_raises_an_admin_alert(auth_client):
    before = auth_client.get(f"{API}/live-demo/alerts").json()["alerts"]
    top = before[0]["id"] if before else 0
    h = _hash("signing_keys_backup.txt")
    auth_client.post(f"{API}/live-demo/check-files", json={"files": [{"name": "notes.txt", "sha256": h}], "site": "mail.google.com"})
    _share(auth_client, ["client_database_export.csv"])
    new = [a for a in auth_client.get(f"{API}/live-demo/alerts").json()["alerts"] if a["id"] > top]
    assert [a["via"] for a in new] == ["portal", "extension"]
    assert new[1]["files"] == ["notes.txt"] and new[1]["site"] == "mail.google.com" and new[0]["user_id"] == "BA0001"
    auth_client.post(f"{API}/live-demo/check-files", json={"files": [{"name": "team_lunch_menu.txt"}]})
    assert auth_client.get(f"{API}/live-demo/alerts").json()["alerts"][0]["id"] == new[0]["id"]     # allowed files raise nothing
