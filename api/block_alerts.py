"""Alerts for the admin portal: "someone tried to send a secret file".

One row per attempt in the append-only audit log, written the moment an exit refuses a
file (before any re-scoring), so the analyst sees it within one refresh. Names, account,
employee, exit and site only; never contents."""
from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.models.identity import AuditLog
from api.security.audit import write_audit

ACTION = "secret_blocked"
WINDOW = dt.timedelta(hours=24)


def record(db: Session, *, account: str, user_id: str, via: str, names: list[str], site: str = "") -> None:
    if not names:
        return
    write_audit(db, actor=account or "(unknown)", action=ACTION, object_type="file", object_id=user_id,
                after={"files": [str(n)[:240] for n in names][:20], "count": len(names),
                       "via": str(via)[:20], "site": str(site)[:120]})
    db.commit()


def recent(db: Session, limit: int = 20) -> list[dict]:
    since = dt.datetime.now(dt.timezone.utc) - WINDOW
    rows = db.scalars(select(AuditLog).where(AuditLog.action == ACTION, AuditLog.at >= since)
                      .order_by(AuditLog.audit_id.desc()).limit(limit)).all()
    out = []
    for r in rows:
        at = r.at if r.at.tzinfo else r.at.replace(tzinfo=dt.timezone.utc)
        out.append({"id": r.audit_id, "at": at.isoformat(), "account": r.actor, "user_id": r.object_id,
                    **(r.after or {})})
    return out
