"""Send one demo file through the SMTP gateway and show what the server answered.

    python tools/send_test_mail.py --file client_database_export.csv --rename holiday.txt
"""
from __future__ import annotations

import argparse
import smtplib
import sys
from email.message import EmailMessage
from pathlib import Path

DEMO = Path(__file__).resolve().parents[1] / "data" / "demo_files"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Send a demo file through the SentinelTrace SMTP gateway")
    ap.add_argument("--file", required=True, help="file name in data/demo_files")
    ap.add_argument("--rename", help="attach it under another name (shows that renaming does not help)")
    ap.add_argument("--to", default="someone@gmail.com")
    ap.add_argument("--from", dest="sender", default="employee1@dtaa.com")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=2525)
    args = ap.parse_args(argv)

    path = DEMO / args.file
    if not path.is_file():
        ap.error(f"no such demo file: {args.file} (have: {', '.join(sorted(p.name for p in DEMO.iterdir()))})")
    name = args.rename or path.name

    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = args.sender, args.to, f"Demo: {name}"
    msg.set_content("Demo message from tools/send_test_mail.py")
    msg.add_attachment(path.read_bytes(), maintype="application", subtype="octet-stream", filename=name)

    print(f"{args.sender} -> {args.to}, attaching {path.name}" + (f" as {name}" if args.rename else ""))
    try:
        with smtplib.SMTP(args.host, args.port, timeout=60) as smtp:
            smtp.send_message(msg)
    except smtplib.SMTPDataError as exc:
        kind = "DEFERRED (held)" if 400 <= exc.smtp_code < 500 else "REJECTED"
        print(f"{kind}: {exc.smtp_code} {exc.smtp_error.decode(errors='replace')}")
        return 1
    except (smtplib.SMTPException, OSError) as exc:
        print(f"FAILED to send via {args.host}:{args.port}: {exc}")
        return 2
    print("ACCEPTED: 250")
    return 0


if __name__ == "__main__":
    sys.exit(main())
