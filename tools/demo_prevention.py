"""The same data-theft attempt twice: detection only, then with prevention.

    python tools/demo_prevention.py

Runs the real decision code of each exit (policy, SMTP gateway, DNS filter) on the
synthetic files in data/demo_files/. No server, database or network is needed, and
nothing is sent anywhere.

"Detection only" means no exit enforces anything: the action goes through and is only
recorded and scored afterwards. The browser extension's in-page check is JavaScript
(tested in extension/tests); here its server-side decision (the same Policy call that
/check-files makes) stands in for it.
"""
from __future__ import annotations

import sys
from email.message import EmailMessage
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from api.dns_filter import DnsFilter, DomainCategories  # noqa: E402
from api.smtp_gateway import evaluate                    # noqa: E402
from engine.protect import load_policy, sha256_bytes     # noqa: E402

FILES = ROOT / "data" / "demo_files"
SECRET = ["client_database_export.csv", "product_roadmap_2027.txt", "signing_keys_backup.txt"]
SENDER, OUTSIDE = "employee1@dtaa.com", "outsider@gmail.com"


def _digest(name: str) -> str:
    return sha256_bytes((FILES / name).read_bytes())


def _mail(file_name: str, as_name: str) -> bytes:
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = SENDER, OUTSIDE, "files"
    msg.set_content("see attached")
    msg.add_attachment((FILES / file_name).read_bytes(), maintype="application", subtype="octet-stream", filename=as_name)
    return msg.as_bytes()


class _Lane:                       # stands in for the API's /lane answer
    def __init__(self, lane: str):
        self._lane = lane

    def lane(self, user_id: str) -> str:
        return self._lane


class _Quiet:                      # the DNS filter's event reporter; the demo posts nothing
    def report(self, user_id: str, domain: str) -> None:
        pass


def attempts(policy=None) -> list[dict]:
    """One row per attempt: what happens without prevention and with it."""
    policy = policy or load_policy()
    rows: list[dict] = []

    def row(exit_, attack, stopped, how, without="data leaves"):
        rows.append({"exit": exit_, "attack": attack, "without": without, "stopped": bool(stopped),
                     "with": how if stopped else "allowed"})

    d = policy.decide_all((n, _digest(n)) for n in SECRET)
    row("Portal share to phone", "3 secret files", all(not x.allowed for x in d),
        f"{sum(not x.allowed for x in d)} of 3 blocked (hash)")

    m = evaluate(_mail(SECRET[0], "holiday.txt"), SENDER, [OUTSIDE], policy, "MONITOR")
    row("Email (SMTP gateway)", "client database renamed holiday.txt, to gmail", m.code == 550, f"rejected {m.code}")

    u = policy.decide("notes.txt", _digest(SECRET[1]))
    row("Web upload (extension)", "roadmap renamed notes.txt", not u.allowed, f"blocked ({u.rule})")

    dns = DnsFilter(policy, DomainCategories.load(), _Lane("AUTO_FLAG"), _Quiet())
    for domain in ("pastebin.com", "dropbox.com"):
        row("DNS (risky user: AUTO_FLAG)", f"look up {domain}", dns.should_sinkhole("127.0.0.1", domain), "sinkholed", "resolves")

    h = evaluate(_mail("team_lunch_menu.txt", "team_lunch_menu.txt"), SENDER, [OUTSIDE], policy, "AUTO_FLAG")
    row("Email from a risky user", "ordinary file to gmail", h.code == 450, f"held {h.code}")

    rows.append({"exit": "Direct USB copy", "attack": "secret file dragged onto a pen drive", "without": "data leaves",
                 "stopped": False, "with": "NOT BLOCKED (agent enforcement not built)"})

    ok = evaluate(_mail("team_lunch_menu.txt", "team_lunch_menu.txt"), SENDER, [OUTSIDE], policy, "MONITOR")
    row("Control: clean user", "ordinary file to gmail", ok.code != 250, "wrongly blocked")
    rows[-1]["without"] = "delivered"
    return rows


def main() -> int:
    rows = attempts()
    widths = [max(len(r[k]) for r in rows) for k in ("exit", "attack", "without")]
    print(f"{'EXIT':<{widths[0]}}  {'ATTEMPT':<{widths[1]}}  {'DETECTION ONLY':<14}  WITH PREVENTION")
    for r in rows:
        print(f"{r['exit']:<{widths[0]}}  {r['attack']:<{widths[1]}}  {r['without']:<14}  {r['with']}")
    print("\nLimits: DNS sees domains, not files. The gateway only covers mail sent through it. The extension")
    print("only covers browsers that have it. Direct USB copies are detected, not blocked.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
