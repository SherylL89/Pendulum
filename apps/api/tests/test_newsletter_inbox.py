"""Offline synthetic inbox. No mailbox, external model or subscription."""
import ssl

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from test_content import clients, clean, schema  # noqa: F401
from db import SessionLocal, tenant_context
from models import User
import newsletter_ingest as intake

STATUS = "/newsletters/inbox/status"
TEST = "/newsletters/inbox/test"
POLL = "/newsletters/poll"
INGEST = "/newsletters/ingest"
MAIL = (b"From: Synthetic Shop <offers@example.test>\r\nSubject: Winter sale\r\n"
        b"Message-ID: <winter@example.test>\r\nContent-Type: text/html; charset=utf-8\r\n\r\n"
        b"<p>Use code WINTER. 20% off dresses.</p>")
HEADER = b'1 (UID 1 INTERNALDATE "23-Dec-2026 20:30:00 -0800" BODY[]<0> {123}'


class FakeInbox:
    def __init__(self):
        self.messages = {b"1": MAIL}
        self.calls = []
        self.validity = b"42"
        self.error = None

    def connect(self, host, *, ssl_context, timeout):
        self.calls.append("connect")
        assert host == "imap.example.test" and 0 < timeout <= 10
        assert ssl_context.check_hostname and ssl_context.verify_mode == ssl.CERT_REQUIRED
        return self

    def login(self, user, password):
        assert (user, password) == ("fake@example.test", "fake-secret")
        if self.error:
            raise self.error
        return "OK", []

    def select(self, folder, readonly):
        assert readonly and folder == "INBOX"
        return "OK", []

    def response(self, name):
        assert name == "UIDVALIDITY"
        return name, [self.validity]

    def uid(self, command, arg, spec):
        self.calls.append(command)
        if command == "SEARCH":
            assert arg is None and spec == "UNSEEN"
            return "OK", [b" ".join(self.messages)]
        assert command == "FETCH" and "BODY.PEEK[]<0." in spec
        raw = self.messages[arg]
        if isinstance(raw, Exception):
            raise raw
        if raw is None:
            return "NO", [b"fake-secret"]
        return "OK", [(HEADER, raw), b")"]

    def logout(self):
        self.calls.append("logout")


@pytest.fixture
def inbox(clients, monkeypatch):
    a, b = clients
    fake = FakeInbox()
    monkeypatch.setenv("IMAP_HOST", "imap.example.test")
    monkeypatch.setenv("IMAP_USER", "fake@example.test")
    monkeypatch.setenv("IMAP_PASSWORD", "fake-secret")
    monkeypatch.setenv("INBOX_TENANT_ID", str(a.tenant_id))
    monkeypatch.setattr(intake.imaplib, "IMAP4_SSL", fake.connect)
    monkeypatch.setattr("ai._ask_json", lambda *args, **kwargs: pytest.fail("unexpected model call"))
    yield fake
    for account in clients:
        with SessionLocal(tenant_id=account.tenant_id) as db:
            db.execute(delete(intake.receipts).where(intake.receipts.c.tenant_id == account.tenant_id))
            db.commit()


def test_admin_only_configuration_and_connection(inbox, clients, monkeypatch):
    a, b = clients
    assert TestClient(a.app).get(STATUS).status_code == 401
    assert a.get(STATUS).json() == {"configured": True, "tenant_id": a.tenant_id}
    assert b.get(STATUS).json() == {"configured": False, "tenant_id": b.tenant_id}
    assert b.post(TEST).status_code == b.post(POLL).status_code == 403
    assert not inbox.calls
    assert a.post(TEST).json() == {"connected": True}
    assert inbox.calls == ["connect", "logout"]
    monkeypatch.delenv("IMAP_PASSWORD")
    assert not a.get(STATUS).json()["configured"]
    assert a.post(POLL).status_code == 503
    for role in ("member", "viewer"):
        with SessionLocal(tenant_id=a.tenant_id) as db:
            db.query(User).one().role = role
            db.commit()
        assert a.get(STATUS).status_code == a.post(TEST).status_code == a.post(POLL).status_code == 403
    assert inbox.calls == ["connect", "logout"]


def test_uid_retry_duplicate_delivery_and_tenant_isolation(inbox, clients):
    a, b = clients
    inbox.messages.update({b"2": None, b"3": MAIL})
    assert a.post(POLL).json() == {"ingested": 1, "failed": 1, "duplicates": 1, "oversized": 0, "remaining": 0}
    item, = a.get("/newsletters").json()["items"]
    assert item["received_at"] == "2026-12-24T04:30:00"
    assert item["brand"] == "Synthetic Shop" and item["kind"] == "Sales Promotions"
    assert not item["read"]
    assert a.get(f"/newsletters/{item['id']}").json()["body"] == "Use code WINTER. 20% off dresses."
    assert not b.get("/newsletters").json()["items"]
    inbox.messages[b"2"] = MAIL.replace(b"Message-ID:", b"X-Original:")
    assert a.post(POLL).json()["ingested"] == 1
    assert inbox.calls.count("FETCH") == 4
    assert a.post(POLL).json()["ingested"] == 0
    assert inbox.calls.count("FETCH") == 4
    inbox.validity = b"43"
    assert a.post(POLL).json()["duplicates"] == 3
    assert len(a.get("/newsletters").json()["items"]) == 2


def test_sanitized_errors_partial_commit_and_limits(inbox, clients, monkeypatch):
    a, _ = clients
    inbox.error = intake.imaplib.IMAP4.error("fake-secret")
    result = a.post(TEST)
    assert result.status_code == 502 and "fake-secret" not in result.text
    assert inbox.calls[-1] == "logout"
    inbox.error = None
    inbox.messages[b"2"] = TimeoutError("fake-secret")
    result = a.post(POLL)
    assert result.status_code == 504 and "fake-secret" not in result.text
    inbox.messages[b"2"] = MAIL + b"oversized"
    inbox.messages[b"3"] = b"\r\n"
    monkeypatch.setattr(intake, "MAX_BYTES", len(MAIL))
    report = a.post(POLL).json()
    assert report["ingested"] == 0 and report["oversized"] == report["failed"] == 1
    assert len(a.get("/newsletters").json()["items"]) == 1
    inbox.validity = None
    assert a.post(POLL).status_code == 502


def test_manual_intake_uses_request_tenant_without_imap(inbox, clients):
    a, b = clients
    payload = {"subject": "Editorial", "message_id": "delivery-42", "tenant_id": b.tenant_id}
    nid = a.post(INGEST, json=payload).json()["id"]
    assert a.post(INGEST, json=payload).json()["id"] == nid
    assert b.get(f"/newsletters/{nid}").status_code == 404
    assert b.post(INGEST, json=payload).json()["id"] != nid
    assert not inbox.calls
    token = tenant_context.set(b.tenant_id)
    try:
        with pytest.raises(ValueError):
            intake.ingest_one(None, "test", "", tenant_id=a.tenant_id)
        with pytest.raises(intake.InboxError):
            intake.poll_imap()
    finally:
        tenant_context.reset(token)


def test_batch_limit_and_receipt_rollback(inbox, clients, monkeypatch):
    from sqlalchemy.exc import OperationalError
    from sqlalchemy.orm import Session

    a, _ = clients
    inbox.messages[b"2"] = MAIL.replace(b"winter@", b"another@")
    real_execute = Session.execute

    def unavailable(self, statement, *args, **kwargs):
        if getattr(statement, "is_insert", False) and statement.table.name == "newsletter_receipts":
            raise OperationalError("private statement", {}, RuntimeError("fake-secret"))
        return real_execute(self, statement, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Session, "execute", unavailable)
        response = a.post(POLL)
        assert response.status_code == 503 and "fake-secret" not in response.text
        assert not a.get("/newsletters").json()["items"]
    monkeypatch.setattr(intake, "BATCH", 1)
    assert a.post(POLL).json()["remaining"] == 1
    assert a.post(POLL).json()["remaining"] == 0
    assert len(a.get("/newsletters").json()["items"]) == 2
