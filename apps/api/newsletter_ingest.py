"""Newsletter ingestion.

Two paths:
1. IMAP poll — point IMAP_HOST/IMAP_USER/IMAP_PASSWORD at a dedicated inbox subscribed
   to competitor newsletters; each poll classifies new mail with Claude.
2. POST /newsletters/ingest — webhook for services like Mailgun/CloudMailin, or manual adds.
"""

import email
import imaplib
import os
from datetime import datetime, timezone
from email import policy
from email.message import EmailMessage
from html.parser import HTMLParser

import ai
from db import SessionLocal
from models import Newsletter

KINDS = ["Sales Promotions", "New Product Announcement", "Editorial / Blogs", "Others"]


def classify(subject: str, body: str) -> dict:
    """Claude classifies brand + kind; keyword fallback keeps it functional keyless."""
    result = ai._ask_json(
        'Classify this fashion marketing email. JSON: {"brand":str,"kind":'
        f'{KINDS}' + '}\n\nSubject: ' + subject + "\n\nBody:\n" + body[:4000],
        purpose="classify_newsletter",
        model="claude-haiku-4-5",
    )
    if isinstance(result, dict) and result.get("kind") in KINDS:
        return result
    s = (subject + " " + body[:500]).lower()
    if any(w in s for w in ["% off", "sale", "deal", "promo", "flash"]):
        kind = "Sales Promotions"
    elif any(w in s for w in ["new arrival", "new collection", "introducing", "just in"]):
        kind = "New Product Announcement"
    elif any(w in s for w in ["story", "editorial", "journal", "behind"]):
        kind = "Editorial / Blogs"
    else:
        kind = "Others"
    return {"brand": subject.split(":")[0][:50] if ":" in subject else "Unknown", "kind": kind}


def ingest_one(brand: str | None, subject: str, body: str, received_at: datetime | None = None) -> int:
    tags = classify(subject, body)
    db = SessionLocal()
    try:
        n = Newsletter(
            brand=(brand or str(tags.get("brand") or "Unknown"))[:120],
            subject=subject[:255], kind=tags["kind"],
            received_at=received_at or datetime.now(timezone.utc).replace(tzinfo=None), body=body,
        )
        db.add(n)
        db.commit()
        return n.id
    finally:
        db.close()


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


def poll_imap() -> int:
    """Fetch unseen messages from the configured inbox. Returns count ingested."""
    host = os.environ.get("IMAP_HOST")
    user = os.environ.get("IMAP_USER")
    password = os.environ.get("IMAP_PASSWORD")
    if not (host and user and password):
        return 0
    count = 0
    try:
        m = imaplib.IMAP4_SSL(host)
        m.login(user, password)
        m.select("INBOX")
        _, data = m.search(None, "UNSEEN")
        for num in data[0].split()[:50]:
            _, msg_data = m.fetch(num, "(INTERNALDATE RFC822)")
            msg = email.message_from_bytes(msg_data[0][1], policy=policy.default)
            sender = msg.get("From")
            address = sender.addresses[0] if sender and sender.addresses else None
            brand = (address.display_name or address.addr_spec) if address else None
            stamp = imaplib.Internaldate2tuple(msg_data[0][0])
            received = datetime(*stamp[:6]).astimezone(timezone.utc).replace(tzinfo=None) if stamp else None
            ingest_one(brand, str(msg.get("Subject", "")), _body(msg), received)
            count += 1
        m.logout()
    except Exception:
        pass
    return count
