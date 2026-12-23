"""Shared monitoring query for the API and the external watchdog."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from models import Source, SourceRun


MAX_AGE = timedelta(hours=26)


def as_utc(at: datetime | None) -> datetime | None:
    """SQLite returns naive timestamps. The collector writes UTC."""
    return at.replace(tzinfo=timezone.utc) if at and at.tzinfo is None else at


def is_overdue(last_run: datetime | None, created_at: datetime, now: datetime | None = None) -> bool:
    """A source nobody has collected yet gets as long as any other before it counts as overdue."""
    return as_utc(last_run or created_at) < (now or datetime.now(timezone.utc)) - MAX_AGE


def source_freshness(db: Session, now: datetime | None = None) -> list[dict]:
    query = (
        select(Source.canonical_url, Source.created_at, func.max(SourceRun.completed_at))
        .outerjoin(SourceRun, and_(
            SourceRun.source_id == Source.id,
            SourceRun.status == "success",
            SourceRun.complete.is_(True),
        ))
        .where(Source.status == "active")
        .group_by(Source.canonical_url, Source.created_at)
        .order_by(Source.canonical_url)
    )
    rows = []
    for source, created_at, last_run in db.execute(query):
        rows.append({"source": source, "last_run": as_utc(last_run),
                     "overdue": is_overdue(last_run, created_at, now)})
    return rows
