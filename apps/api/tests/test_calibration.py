from types import SimpleNamespace

import pytest
from test_scraper import clean, schema  # noqa: F401
from test_signals import at, observe

import calibration
from db import SessionLocal
from models import OwnSale, Tenant


def test_private_snapshot_calibration():
    for count in range(1, 5):
        observe({str(i): "10" for i in range(count)}, title=str(count), url="https://shop.test")
    with SessionLocal() as db:
        tenant = Tenant(company="Test")
        db.add(tenant)
        db.commit()
        tid = tenant.id
    try:
        with SessionLocal(tenant_id=tid) as db:
            for product, units in enumerate([1, 3, 2, 4], 1):
                db.add(OwnSale(product_external_id=str(product), variant_external_id="0",
                               line_item_id=str(product), quantity=units, revenue=1, ordered_at=at(2)))
            db.flush()
            store = SimpleNamespace(tenant_id=tid, shop_domain="shop.myshopify.com")
            assert calibration.calculate(db, store, at(5), "wrong.test")["sample_size"] == 0
            result = calibration.calculate(db, store, at(5), "shop.test")
            assert result["sample_size"] == 4
            assert result["correlation"] == pytest.approx(0.8)
            lo, hi = result["confidence_interval"]
            assert -1 < lo < 0.8 < hi < 1
            assert result["groups"][1] == dict(confidence="medium", mean_units=3, samples=3)
    finally:
        with SessionLocal(tenant_id=tid) as db:
            db.delete(db.get(Tenant, tid))
            db.commit()


def test_insufficient_variation():
    result = calibration.summarize([(1, 0, "low")] * 6)
    assert result["correlation"] is result["confidence_interval"] is None
