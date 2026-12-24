"""Shared monitoring query for the API and the external watchdog."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from models import Source, SourceRun


MAX_AGE = timedelta(hours=26)
TRACKING_WINDOW = 28  # days; alert threshold is 27 of 28 runs


def as_utc(at: datetime | None) -> datetime | None:
    """SQLite returns naive timestamps. The collector writes UTC."""
    return at.replace(tzinfo=timezone.utc) if at and at.tzinfo is None else at


def is_overdue(last_run: datetime | None, created_at: datetime, now: datetime | None = None) -> bool:
    """A source nobody has collected yet gets as long as any other before it counts as overdue."""
    return as_utc(last_run or created_at) < (now or datetime.now(timezone.utc)) - MAX_AGE


def source_freshness(db: Session, now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    cutoff_date = (now - timedelta(days=TRACKING_WINDOW - 1)).date()

    # Latest complete successful run timestamp per source (for overdue check)
    latest_q = (
        select(Source.id, Source.canonical_url, Source.created_at,
               func.max(SourceRun.completed_at).label("last_success_at"))
        .outerjoin(SourceRun, and_(
            SourceRun.source_id == Source.id,
            SourceRun.status == "success",
            SourceRun.complete.is_(True),
        ))
        .where(Source.status == "active")
        .group_by(Source.id, Source.canonical_url, Source.created_at)
        .order_by(Source.canonical_url)
    )

    # Recent runs in date-desc order to compute consecutive misses
    recent_q = (
        select(SourceRun.source_id, SourceRun.observed_on, SourceRun.status, SourceRun.complete)
        .join(Source, Source.id == SourceRun.source_id)
        .where(Source.status == "active", SourceRun.observed_on.between(cutoff_date, now.date()))
        .order_by(SourceRun.source_id, SourceRun.observed_on.desc())
    )
    recent_by_id: dict[int, list] = {}
    for row in db.execute(recent_q):
        recent_by_id.setdefault(row.source_id, []).append(row)

    rows = []
    for source_id, source_url, created_at, last_run in db.execute(latest_q):
        recent = recent_by_id.get(source_id, [])
        # Include skipped calendar days, even when the scheduler wrote no row.
        # Today only counts once an attempt has been recorded.
        by_date = {r.observed_on: r for r in recent}
        end = now.date() if now.date() in by_date else now.date() - timedelta(days=1)
        start = max(cutoff_date, as_utc(created_at).date())
        days = [by_date.get(end - timedelta(days=i)) for i in range((end - start).days + 1)]
        rows.append({
            "source": source_url,
            "last_run": as_utc(last_run),
            "overdue": is_overdue(last_run, created_at, now),
            "consecutive_misses": _consecutive_misses(days),
            "runs_last_28d": sum(1 for r in recent if r.complete and r.status == "success"),
        })
    return rows


def _consecutive_misses(runs: list) -> int:
    """Count recent days ending without a complete successful run before the first success."""
    for i, run in enumerate(runs):
        if getattr(run, "complete", False) and getattr(run, "status", "") == "success":
            return i
    return len(runs)
