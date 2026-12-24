"""Tenant-bound manual intake and read-only IMAP. Never log provider responses."""
import email
import hashlib
import imaplib
import json
import os
import ssl
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from email import policy
from email.message import EmailMessage
from html.parser import HTMLParser

from sqlalchemy import column, select, table
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from db import SessionLocal, tenant_context
from models import Newsletter

KINDS = ["Sales Promotions", "New Product Announcement", "Editorial / Blogs", "Others"]
TIMEOUT = 8
BUDGET = 25
BATCH = 50
MAX_BYTES = 2 * 1024 * 1024
# Private intake ledger. Core statements explicitly include the owner, in addition to RLS.
receipts = table("newsletter_receipts", column("tenant_id"), column("receipt"), column("newsletter_id"))


def classify(subject: str, body: str) -> dict:
    """Offline even when other application features have model credentials."""
    s = (subject + " " + body[:500]).lower()
    if any(w in s for w in ["% off", "sale", "deal", "promo", "flash", "free shipping", "use code"]):
        kind = KINDS[0]
    elif any(w in s for w in ["new arrival", "new collection", "introducing", "just in"]):
        kind = KINDS[1]
    elif any(w in s for w in ["story", "editorial", "journal", "behind"]):
        kind = KINDS[2]
    else:
        kind = KINDS[3]
    return {"brand": subject.split(":")[0][:50] if ":" in subject else "Unknown", "kind": kind}


def _key(*parts):
    return hashlib.sha256(json.dumps(parts, separators=(",", ":")).encode()).hexdigest()


def _owner(tenant_id):
    current = tenant_context.get()
    if tenant_id is None:
        tenant_id = current
    if not tenant_id or (current is not None and tenant_id != current):
        raise ValueError("Missing or mismatched tenant")
    return tenant_id


def _known(db, tenant_id, keys):
    return dict(db.execute(select(receipts.c.receipt, receipts.c.newsletter_id).where(
        receipts.c.tenant_id == tenant_id, receipts.c.receipt.in_(keys))).all())


def _save(tenant_id, brand, subject, body, received_at, keys):
    """Claim UID and message identities in the same transaction as the content."""
    tenant_id = _owner(tenant_id)
    with SessionLocal(tenant_id=tenant_id) as db:
        for attempt in range(2):
            existing = _known(db, tenant_id, keys) if keys else {}
            if existing:
                nid = next(iter(existing.values()))
            else:
                tags = classify(subject, body)
                message = Newsletter(brand=(brand or tags["brand"] or "Unknown")[:120],
                                     subject=subject[:255], kind=tags["kind"],
                                     received_at=received_at, body=body)
                db.add(message)
                db.flush()
                nid = message.id
            try:
                missing = [{"tenant_id": tenant_id, "receipt": key, "newsletter_id": nid}
                           for key in keys if key not in existing]
                if missing:
                    db.execute(receipts.insert(), missing)
                db.commit()
                return nid, not existing
            except IntegrityError:
                # A concurrent poll may have claimed this message. Roll back its twin
                # and re-read the winning transaction before linking any new UID.
                db.rollback()
                if attempt:
                    raise


def ingest_one(brand: str | None, subject: str, body: str, received_at: datetime | None = None,
               *, tenant_id=None, message_id=None) -> int:
    stamp = received_at or datetime.now(timezone.utc)
    if stamp.tzinfo:
        stamp = stamp.astimezone(timezone.utc).replace(tzinfo=None)
    keys = [_key("manual", message_id)] if message_id else []
    if "\0" in (brand or "") + subject + body:
        raise InboxError(422, "Newsletter text cannot contain null characters.")
    try:
        return _save(tenant_id, brand, subject, body, stamp, keys)[0]
    except SQLAlchemyError:
        raise InboxError(503, "Could not save newsletter. Check the database and retry.") from None


class _MessageText(HTMLParser):
    """Read HTML-only mail without embedding remote images, styles or scripts."""

    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script", "head"):
            self.hidden += 1
        elif tag in ("p", "div", "br", "li", "tr", "h1", "h2", "h3"):
            self.parts.append("\n")
        elif tag == "img" and not self.hidden:
            self.parts.append(dict(attrs).get("alt") or "")

    def handle_endtag(self, tag):
        if tag in ("style", "script", "head"):
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def _body(msg: EmailMessage) -> str:
    for kind in ("plain", "html"):
        part = msg.get_body(preferencelist=(kind,))
        if not part:
            continue
        try:
            content = part.get_content()
        except LookupError:
            content = part.get_payload(decode=True).decode("utf-8", "replace")
        if not content.strip():
            continue
        if kind == "plain":
            return content
        parser = _MessageText()
        parser.feed(content)
        parser.close()
        return "\n".join(line.strip() for line in "".join(parser.parts).splitlines() if line.strip())
    return ""


class InboxError(Exception):
    """Only fixed, UI-safe messages may cross the API boundary."""

    def __init__(self, status, message):
        self.status = status
        super().__init__(message)


def inbox_status(tenant_id):
    bound = str(_owner(tenant_id)) == os.getenv("INBOX_TENANT_ID")
    configured = bound and all(os.getenv(k, "").strip() for k in ("IMAP_HOST", "IMAP_USER", "IMAP_PASSWORD"))
    return {"configured": configured, "tenant_id": tenant_id}


@contextmanager
def _inbox(tenant_id):
    if not inbox_status(tenant_id)["configured"]:
        if str(tenant_id) != os.getenv("INBOX_TENANT_ID"):
            raise InboxError(403, "No inbox configured for this team.")
        raise InboxError(503, "Inbox settings are incomplete. Check the API environment.")
    connection = None
    try:
        connection = imaplib.IMAP4_SSL(os.environ["IMAP_HOST"], ssl_context=ssl.create_default_context(),
                                       timeout=TIMEOUT)
        if connection.login(os.environ["IMAP_USER"], os.environ["IMAP_PASSWORD"])[0] != "OK":
            raise InboxError(502, "Inbox sign-in failed. Check the mailbox settings.")
        if connection.select("INBOX", readonly=True)[0] != "OK":
            raise InboxError(502, "Unable to open INBOX in read-only mode.")
        yield connection
    except InboxError:
        raise
    except TimeoutError:
        raise InboxError(504, "Inbox request timed out. Retry safely.") from None
    except SQLAlchemyError:
        raise InboxError(503, "Could not save inbox progress. Check database migrations and retry.") from None
    except Exception:
        raise InboxError(502, "Inbox request failed. Check TLS, sign-in and IMAP access, then retry.") from None
    finally:
        if connection is not None:
            try:
                connection.logout()
            except Exception:
                try:
                    connection.shutdown()
                except Exception:
                    # Cleanup cannot undo an already committed import.
                    pass


def test_inbox(tenant_id):
    with _inbox(tenant_id):
        return {"connected": True}


def _pending(connection, tenant_id):
    _, validity = connection.response("UIDVALIDITY")
    if not validity or not validity[0] or not validity[0].isdigit():
        raise InboxError(502, "The inbox did not provide a stable mailbox identity.")
    status, data = connection.uid("SEARCH", None, "UNSEEN")
    if status != "OK" or not data or not isinstance(data[0], bytes):
        raise InboxError(502, "Inbox search failed. Retry later.")
    uids = data[0].split()
    if any(not uid.isdigit() for uid in uids):
        raise InboxError(502, "Inbox search returned invalid message identifiers.")
    scope = _key("INBOX", os.environ["IMAP_HOST"], os.environ["IMAP_USER"], validity[0].decode())
    pending = []
    with SessionLocal(tenant_id=tenant_id) as db:
        for start in range(0, len(uids), 500):
            candidates = [(_key(scope, uid.decode()), uid) for uid in uids[start:start + 500]]
            known = _known(db, tenant_id, [key for key, _ in candidates])
            pending.extend((key, uid) for key, uid in candidates if key not in known)
    return pending


def _fetch(connection, tenant_id, uid_key, uid):
    status, parts = connection.uid("FETCH", uid, f"(INTERNALDATE BODY.PEEK[]<0.{MAX_BYTES + 1}>)")
    if status != "OK" or not parts or not isinstance(parts[0], tuple):
        return "failed"
    header, raw = parts[0]
    if not raw or len(raw) > MAX_BYTES:
        return "oversized" if raw else "failed"
    try:
        stamp = imaplib.Internaldate2tuple(header)
        if not stamp:
            return "failed"
        received = datetime(*stamp[:6]).astimezone(timezone.utc).replace(tzinfo=None)
        msg = email.message_from_bytes(raw, policy=policy.default)
        sender = msg.get("From")
        address = sender.addresses[0] if sender and sender.addresses else None
        brand = (address.display_name or address.addr_spec) if address else None
        subject, body = str(msg.get("Subject", "")), _body(msg)
        if not (subject.strip() or body.strip()) or "\0" in (brand or "") + subject + body:
            return "failed"
        mid = str(msg.get("Message-ID", "")).strip()
        identity = (_key("imap", address.addr_spec if address else brand, mid) if mid
                    else _key("bytes", hashlib.sha256(raw).hexdigest()))
    except Exception:
        # Malformed MIME must not block the other deliveries in a batch.
        return "failed"
    _, created = _save(tenant_id, brand, subject, body, received, [uid_key, identity])
    return "ingested" if created else "duplicates"


def poll_report(tenant_id):
    started = time.monotonic()
    counts = {"ingested": 0, "duplicates": 0, "failed": 0, "oversized": 0}
    with _inbox(tenant_id) as connection:
        pending = _pending(connection, tenant_id)
        for key, uid in pending[:BATCH]:
            if time.monotonic() - started >= BUDGET:
                break
            counts[_fetch(connection, tenant_id, key, uid)] += 1
        return {**counts, "remaining": len(pending) - sum(counts.values())}


def poll_imap() -> int:
    """Compatibility entry point for a tenant-scoped job. The web UI uses poll_report."""
    report = poll_report(_owner(None))
    if report["failed"] or report["oversized"]:
        raise InboxError(502, "Some newsletters could not be imported. Review the inbox and retry.")
    return report["ingested"]
