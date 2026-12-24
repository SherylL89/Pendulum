import pytest
from fastapi.testclient import TestClient

from test_signals import clean, observe, schema, watch  # noqa: F401
from db import SessionLocal
from models import BenchmarkData, BenchmarkUpload, Newsletter, Tenant, User, Watchlist, WatchlistSource

HEADER = "product_name,sku,quantity_sold,revenue,date\n"


@pytest.fixture
def clients():
    from main import app

    accounts = []
    for name in ("content-a", "content-b"):
        client = TestClient(app)
        credentials = {"email": f"{name}@example.com", "password": "very long password"}
        client.tenant_id = client.post("/auth/register", json=credentials).json()["tenant_id"]
        client.headers["Authorization"] = client.post("/auth/login", json=credentials).headers["Authorization"]
        accounts.append(client)
    yield accounts
    for client in accounts:
        with SessionLocal(tenant_id=client.tenant_id) as db:
            db.query(WatchlistSource).filter(WatchlistSource.watchlist_id.in_(db.query(Watchlist.id))).delete(
                synchronize_session=False)
            for model in (Watchlist, BenchmarkData, BenchmarkUpload, Newsletter, User, Tenant):
                db.query(model).delete()
            db.commit()


def test_benchmark(clients):
    a, b = clients
    _, source = observe({"S": "10"})
    observe({"S": "11"}, title="Silk Top")
    watch(a, source)
    rows = ('"Real Brand, Slip Dres",A,9,90.50,2026-12-02\n'
            'Slip Dress,B,1,9,2026-12-02\nSilk Top,C,0,0,2026-12-02\nHat,D,1,1,2026-12-02\n')
    def upload(data):
        return a.post("/benchmark/upload", files={"file": ("sales.csv", HEADER + data)})
    assert upload(rows).status_code == 201
    assert upload(rows + "Bad,E,-1,1,2026-02-30").status_code == 422
    comparison = a.get("/benchmark/compare").json()
    assert comparison["unmatched"] == 1
    assert comparison["accuracy"] == 100
    assert comparison["correlation"] == 1
    assert [(i["signal_days"], i["actual_sales"]) for i in comparison["items"]] == [(1, 10), (0, 0)]
    assert b.get("/benchmark/compare").json()["upload"] is None
    assert upload("Slip Dress,A,3,1,2026-12-01").status_code == 201
    result = a.get("/benchmark/compare").json()
    assert result["items"][0]["signal_days"] == 0
    assert result["accuracy"] is result["correlation"] is None


def test_newsletter_search_and_detail(clients, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    a, b = clients
    body = "Winter offer 15% off"
    nid = a.post("/newsletters/ingest", json={"brand": "ABC", "subject": "Launch", "body": body}).json()["id"]
    path = f"/newsletters/{nid}"
    assert b.get(path).status_code == 404
    detail = a.get(path).json()
    assert detail["body"] == body
    day = detail["received_at"][:10]
    query = dict(search="OFFER 15%", brand="ABC", kind="Sales Promotions", start=day, end=day)
    assert a.get("/newsletters", params=query).json()["items"][0]["id"] == nid
    assert b.get("/newsletters", params=query).json()["items"] == []
    assert a.get("/newsletters", params={**query, "end": "2000-01-01"}).json()["items"] == []


def test_html_only_newsletter():
    from email.message import EmailMessage
    from newsletter_ingest import _body

    msg = EmailMessage()
    msg.set_content('<style>hidden</style><h1>New &amp; back</h1><p>Sale<img alt=" today"></p>', subtype="html")
    assert _body(msg) == "New & back\nSale today"
