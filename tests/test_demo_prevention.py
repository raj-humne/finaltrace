"""The scripted before/after demo must keep telling the truth about each exit."""
from tools.demo_prevention import attempts


def test_demo_rows_match_what_the_exits_really_do():
    rows = {(r["exit"], r["attack"]): r for r in attempts()}
    stopped = [r for r in rows.values() if r["stopped"]]
    assert len(stopped) == 6                       # portal, mail, upload, 2 domains, held mail
    usb = next(r for r in rows.values() if r["exit"] == "Direct USB copy")
    assert not usb["stopped"] and "NOT BLOCKED" in usb["with"]
    control = next(r for r in rows.values() if r["exit"].startswith("Control"))
    assert control["with"] == "allowed"
