"""Updates run under the source row lock shared by collection and discovery."""
from datetime import datetime
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from models import DiscoveryCandidate, Source


def record_attempt(source: Source, status: str, now: datetime):
    if source.status != "active":
        return
    if status == "success":
        source.consecutive_failures = 0
        source.last_success = now
        source.blocked_since = None
    else:
        source.consecutive_failures += 1
        source.last_failure = now
        if source.consecutive_failures >= 7:
            source.status = "blocked"
            source.blocked_since = now


def discover_vendors(db: Session, source_id: int, vendors: Iterable[str | None]) -> int:
    names = {}
    for vendor in vendors:
        if isinstance(vendor, str):
            name = " ".join(vendor.replace("\x00", "").split())
            if 0 < len(name) <= 255:
                names.setdefault(name.casefold(), name)
    if len(names) < 2:
        return 0
    known = set(db.scalars(select(DiscoveryCandidate.vendor_key).filter_by(discovered_from=source_id)))
    new = names.keys() - known
    db.add_all(DiscoveryCandidate(discovered_from=source_id, vendor_name=names[key], vendor_key=key)
               for key in sorted(new))
    return len(new)
