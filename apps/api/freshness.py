"""Shared monitoring query for the API and the external watchdog."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from models import Source, SourceRun


def source_freshness(db: Session, now: datetime | None = None) -> list[dict]:
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(hours=26)
    query = (
        select(Source.canonical_url, func.max(SourceRun.completed_at))
        .outerjoin(SourceRun, and_(
            SourceRun.source_id == Source.id,
            SourceRun.status == "success",
            SourceRun.complete.is_(True),
        ))
        .where(Source.status == "active")
        .group_by(Source.canonical_url)
        .order_by(Source.canonical_url)
    )
    rows = []
    for source, last_run in db.execute(query):
        # SQLite returns naive timestamps. The collector writes UTC.
        if last_run is not None and last_run.tzinfo is None:
            last_run = last_run.replace(tzinfo=timezone.utc)
        rows.append({"source": source, "last_run": last_run,
                     "overdue": last_run is None or last_run < cutoff})
    return rows
