"""SMTP gateway: real policy, real demo files. The pure decision is tested without
sockets; one test runs a real aiosmtpd server with a recording stand-in for the API."""
from __future__ import annotations

import pathlib
import smtplib
import socket
from email.message import EmailMessage

import pytest
from aiosmtpd.controller import Controller

from api.smtp_gateway import BODY_NAME, GatewayHandler, evaluate
from engine.protect import load_policy, sha256_bytes
from engine.protect.policy import LANES

DEMO = pathlib.Path(__file__).resolve().parents[1] / "data" / "demo_files"
SECRET = {"client_database_export.csv", "product_roadmap_2027.txt", "signing_keys_backup.txt"}
NORMAL = sorted(p.name for p in DEMO.iterdir() if p.name not in SECRET)
ME, OUT, IN = "employee1@dtaa.com", "someone@gmail.com", "employee2@dtaa.com"
POLICY = load_policy()


def _mail(*files, to=OUT, sender=ME, rename=None) -> EmailMessage:
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = sender, to, "t"
    msg.set_content("hello")
    for f in files:
        msg.add_attachment((DEMO / f).read_bytes(), maintype="application",
                           subtype="octet-stream", filename=rename or f)
    return msg


def _eval(msg, lane="MONITOR", rcpt=None, sender=ME):
    return evaluate(msg.as_bytes(), sender, rcpt or [str(msg["To"])], POLICY, lane)


def test_renamed_secret_is_rejected_by_hash():
    d = _eval(_mail("client_database_export.csv", rename="holiday.txt"))
    assert d.code == 550 and d.reply.startswith("550 5.7.1")
    assert "holiday.txt" in d.reply and "rule: hash" in d.reply
    assert d.user_id == "BA0001"
    assert d.event["hashes"] == [sha256_bytes((DEMO / "client_database_export.csv").read_bytes())]


def test_one_secret_rejects_the_whole_message():
    d = _eval(_mail(NORMAL[0], "signing_keys_backup.txt"))
    assert d.code == 550 and [b.name for b in d.blocked] == ["signing_keys_backup.txt"]


@pytest.mark.parametrize("name", NORMAL)
def test_normal_files_pass(name):
    assert len(NORMAL) == 7
    d = _eval(_mail(name))
    assert d.code == 250 and d.event["filenames"] == [name]
    assert d.event["sizes"] == [(DEMO / name).stat().st_size]


def test_no_attachments_passes():
    d = _eval(_mail())
    assert d.code == 250 and d.event["filenames"] == [] and d.event["external"] is True


@pytest.mark.parametrize("lane,code,action", [("AUTO_FLAG", 450, "hold"), ("ANALYST_REVIEW", 250, "log"),
                                              ("MONITOR", 250, "allow")])
def test_lane_tightening_for_external_mail(lane, code, action):
    d = _eval(_mail(NORMAL[0]), lane)
    assert (d.code, d.action) == (code, action)


def test_internal_only_mail_is_never_held_and_one_external_recipient_is_enough():
    assert _eval(_mail(to=IN), "AUTO_FLAG").code == 250
    d = _eval(_mail(to=IN), "AUTO_FLAG", rcpt=[IN, OUT])          # OUT is a Bcc
    assert d.code == 450 and d.event["to"] == [IN] and d.event["bcc"] == [OUT]


@pytest.mark.parametrize("lane", LANES)
def test_secret_is_blocked_in_every_lane_and_internally(lane):
    assert _eval(_mail("product_roadmap_2027.txt", to=IN), lane).code == 550


def test_unmapped_sender_is_checked_but_not_attributed():
    msg = _mail("signing_keys_backup.txt", sender="x@gmail.com")
    d = _eval(msg, "AUTO_FLAG", sender="x@gmail.com")
    assert d.code == 550 and d.user_id is None


def test_secret_sent_as_inline_text_with_crlf_is_blocked():
    text = (DEMO / "signing_keys_backup.txt").read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    raw = b"From: " + ME.encode() + b"\r\nContent-Type: text/plain\r\n\r\n" + text
    d = evaluate(raw, ME, [OUT], POLICY, "MONITOR")
    assert d.code == 550 and d.event["filenames"] == [BODY_NAME]


def test_secret_inside_a_forwarded_message_is_blocked():
    outer = _mail()
    outer.add_attachment(_mail("client_database_export.csv", rename="a.bin"))
    assert _eval(outer).code == 550


class FakeClient:
    def __init__(self, lane="MONITOR", fail=False):
        self.current, self.fail, self.posted = lane, fail, []

    def lane(self, user_id):
        return self.current

    def post_events(self, user_id, events, pc_role="own"):
        self.posted.append((user_id, events, pc_role))
        if self.fail:
            raise OSError("API down")


def test_real_server_round_trip(tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    client = FakeClient()
    ctl = Controller(GatewayHandler(POLICY, client, tmp_path), hostname="127.0.0.1", port=port)
    ctl.start()

    def send(msg) -> tuple[int, str]:
        try:
            with smtplib.SMTP("127.0.0.1", port, timeout=10) as smtp:
                smtp.send_message(msg)
        except smtplib.SMTPDataError as exc:
            return exc.smtp_code, exc.smtp_error.decode()
        return 250, ""

    def saved(folder):
        return len(list((tmp_path / folder).glob("*.eml")))

    try:
        assert send(_mail(NORMAL[0]))[0] == 250
        assert saved("inbox") == 1

        code, reason = send(_mail("client_database_export.csv", rename="r\u00e9sum\u00e9.txt"))
        assert code == 550 and "5.7.1" in reason and "rule: hash" in reason
        assert saved("inbox") == 1

        client.current = "AUTO_FLAG"
        assert send(_mail())[0] == 450
        assert saved("held") == 1

        client.fail = True                     # API down: the answer does not change
        assert send(_mail("signing_keys_backup.txt"))[0] == 550
        client.current = "MONITOR"
        assert send(_mail())[0] == 250
    finally:
        ctl.stop()

    assert len(client.posted) == 5             # exactly one event per attempt
    user, (event,), pc_role = client.posted[1]
    assert user == "BA0001" and pc_role == "own"
    assert event["kind"] == "email_send" and event["via"] == "smtp" and event["external"] is True
    assert event["hashes"] == [sha256_bytes((DEMO / "client_database_export.csv").read_bytes())]
    assert set(event) == {"kind", "via", "from", "to", "cc", "bcc", "external", "filenames", "hashes", "sizes", "size"}
