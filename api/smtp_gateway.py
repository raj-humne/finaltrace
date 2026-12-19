"""Demo SMTP gateway: secret-attachment blocking and lane-aware holding of external mail.

    python -m api.smtp_gateway [--host 127.0.0.1] [--port 2525] [--api http://127.0.0.1:8000]

Content-blind: attachments are decoded only to hash and count them. Only names,
sizes, hashes and addresses are reported to the API. The one place message bytes
are written is the demo mailbox (inbox/ for accepted mail, held/ for held mail).

Limits, stated plainly:
  * it only covers mail that is actually sent through it (webmail or another
    server is invisible to it);
  * it does not authenticate senders: attribution trusts the sender address;
  * it does not open archives or encrypted files, so a zipped or edited secret has
    a different hash and is caught only if its name matches a secret pattern;
  * it is a demo relay: accepted mail is stored locally, never forwarded;
  * if the API cannot say what lane a sender is in, MONITOR is assumed (secret
    files are still blocked).
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import re
import time
import uuid
from dataclasses import dataclass, field
from email import message_from_bytes
from email import policy as email_policy
from email.utils import getaddresses
from pathlib import Path
from typing import Callable

from aiosmtpd.controller import Controller

from api.prevention_client import PreventionClient
from engine.protect import Policy, load_policy, sha256_bytes

log = logging.getLogger("smtp_gateway")
ROOT = Path(__file__).resolve().parents[1]
BODY_NAME = "(message body)"


@dataclass(frozen=True)
class Decision:
    code: int                     # 250 accepted, 450 held, 550 blocked
    reply: str                    # full SMTP reply line
    status: str                   # "sent" | "held" | "blocked"
    action: str                   # "allow" | "log" | "hold" | "block"
    user_id: str | None           # None: sender cannot be attributed, nothing is posted
    event: dict
    blocked: list = field(default_factory=list)     # FileDecision per refused file


def _reply_text(text: str) -> str:
    """File names are attacker-controlled: keep the SMTP reply one ASCII line."""
    text = text.encode("ascii", "replace").decode()
    return re.sub(r"[\x00-\x1f\x7f]+", " ", text)[:450]


def _attachments(msg, policy: Policy) -> list[tuple[str, str, int]]:
    """(name, sha256, size) for every attached file. Body text is hashed too, but
    listed only if it is a registered secret (a file pasted or sent inline)."""
    found = []
    for part in msg.walk():
        if part.is_multipart():
            continue
        data = part.get_payload(decode=True) or b""
        digest = sha256_bytes(data)
        if digest not in policy.hashes:
            # text sent 7bit/quoted-printable arrives with CRLF line endings
            unix = sha256_bytes(data.replace(b"\r\n", b"\n"))
            if unix in policy.hashes:
                digest = unix
        name = part.get_filename()
        is_body = (not name and part.get_content_disposition() != "attachment"
                   and part.get_content_maintype() == "text")
        if is_body and digest not in policy.hashes:
            continue
        found.append((name or (BODY_NAME if is_body else "unnamed"), digest, len(data)))
    # a named forwarded message (.eml) is a container: its parts are walked above,
    # its own name still has to face the name patterns
    for part in msg.walk():
        if part.is_multipart() and part.get_filename():
            data = b"".join(p.as_bytes() for p in part.get_payload())
            found.append((part.get_filename(), sha256_bytes(data), len(data)))
    return found


def evaluate(raw_bytes: bytes, mail_from: str, rcpt_tos: list[str], policy: Policy,
             lane: str | Callable[[str], str] | None = None) -> Decision:
    """Pure decision: no sockets, no disk, no API. `lane` is the sender's lane, or a
    function returning it for a user id (only called when the lane matters)."""
    msg = message_from_bytes(raw_bytes, policy=email_policy.default)

    header_from = [a for _, a in getaddresses([str(v) for v in msg.get_all("from", [])]) if a]
    sender = (mail_from or "").strip().strip("<>")
    user_id = None
    # envelope sender first; the From header is the fallback so that a foreign
    # envelope address does not hide an employee's From
    for candidate in [sender, *header_from]:
        user_id = policy.user_for_sender(candidate) if candidate else None
        if user_id:
            sender = candidate
            break

    # the envelope is what gets delivered; anything not named in To/Cc is Bcc
    remaining = {r.strip().strip("<>").lower(): r.strip().strip("<>") for r in rcpt_tos}

    def take(header: str) -> list[str]:
        addrs = getaddresses([str(v) for v in msg.get_all(header, [])])
        return [remaining.pop(a.lower()) for _, a in addrs if a.lower() in remaining]

    to, cc = take("to"), take("cc")
    bcc = list(remaining.values())
    external = any(policy.is_external(a) for a in [*to, *cc, *bcc])

    files = _attachments(msg, policy)
    event = {"kind": "email_send", "via": "smtp", "from": sender, "to": to, "cc": cc, "bcc": bcc,
             "external": external, "filenames": [f[0] for f in files], "hashes": [f[1] for f in files],
             "sizes": [f[2] for f in files], "size": len(raw_bytes)}

    blocked = [d for d in policy.decide_all((n, h) for n, h, _ in files) if not d.allowed]
    if blocked:
        why = "; ".join(f"{d.name} (rule: {d.rule})" for d in blocked)
        return Decision(550, _reply_text(f"550 5.7.1 Rejected, secret file attached: {why}"),
                        "blocked", "block", user_id, event, blocked)

    action = "allow"
    if external and user_id:
        current = lane(user_id) if callable(lane) else lane
        action = policy.mail_action(current)
        if action == "hold":
            return Decision(450, _reply_text(f"450 4.7.1 Deferred: external mail is held while the sender is in lane {current}"),
                            "held", action, user_id, event)
    return Decision(250, "250 2.0.0 Message accepted", "sent", action, user_id, event)


class GatewayHandler:
    def __init__(self, policy: Policy, client, mailbox_dir: Path | str):
        self.policy, self.client = policy, client
        self.mailbox = Path(mailbox_dir)

    def _lane(self, user_id: str) -> str:
        try:
            return self.client.lane(user_id)
        except Exception as exc:                      # never let the API break mail
            log.warning("lane lookup failed for %s, assuming MONITOR: %s", user_id, exc)
            return "MONITOR"

    def _save(self, folder: str, raw: bytes) -> None:
        target = self.mailbox / folder
        target.mkdir(parents=True, exist_ok=True)
        (target / f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:8]}.eml").write_bytes(raw)

    def _process(self, raw: bytes, mail_from: str, rcpt_tos: list[str]) -> str:
        try:
            d = evaluate(raw, mail_from, rcpt_tos, self.policy, self._lane)
            if d.status != "blocked":
                self._save("inbox" if d.status == "sent" else "held", raw)
        except Exception:
            log.exception("could not process message; deferring it")     # fail closed
            return "451 4.3.0 Gateway could not process the message"
        log.info("%s from=%s user=%s lane_action=%s files=%s",
                 d.status.upper(), d.event["from"], d.user_id, d.action, d.event["filenames"])
        if d.user_id:
            try:
                self.client.post_events(d.user_id, [d.event], pc_role="own")
            except Exception as exc:
                log.warning("could not report the attempt to the API: %s", exc)
        return d.reply

    async def handle_DATA(self, server, session, envelope):
        return await asyncio.to_thread(self._process, envelope.original_content,
                                       envelope.mail_from, list(envelope.rcpt_tos))


def main(argv: list[str] | None = None) -> None:
    policy = load_policy()
    smtp = policy.raw.get("smtp", {})
    ap = argparse.ArgumentParser(description="SentinelTrace demo SMTP gateway")
    ap.add_argument("--host", default=smtp.get("host", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=smtp.get("port", 2525))
    ap.add_argument("--api", default="http://127.0.0.1:8000")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    logging.getLogger("mail.log").setLevel(logging.WARNING)

    client = PreventionClient.from_env(args.api)
    if not client.username:
        log.warning("no SENTINEL_AGENT_USER set: lanes default to MONITOR and attempts are not recorded")
    mailbox = ROOT / smtp.get("mailbox_dir", "data/demo_mailbox")
    controller = Controller(GatewayHandler(policy, client, mailbox), hostname=args.host, port=args.port)
    controller.start()
    log.info("listening on %s:%s, API %s, mailbox %s", args.host, args.port, args.api, mailbox)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        controller.stop()


if __name__ == "__main__":
    main()
