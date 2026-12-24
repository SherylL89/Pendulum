import json
from datetime import date
import pytest
from test_scraper import response_for
from test_collection_policy import ITEM, page
import catalog_batch as batch
import scraper

HEADER = "item_group_id,id,price,availability\n"
ROW = "D12,D12-S,90 USD,out_of_stock\n"
PAGES = {"https://shop.test/one": "D12", "https://shop.test/two": "D13"}


def grant(monkeypatch, pages=PAGES):
    monkeypatch.setenv("PENDULUM_COLLECTION_GRANTS", json.dumps({url: dict(
        method="jsonld", through="2099-12-31", reference="test",
        automated_access=True, commercial_analysis=True) for url in pages}))


def test_preflight_no_partial_authority(monkeypatch):
    grant(monkeypatch, [next(iter(PAGES))])
    monkeypatch.setattr(scraper, "_new_client", lambda: pytest.fail("started"))
    with pytest.raises(PermissionError):
        batch.crawl(PAGES)


@pytest.mark.parametrize("status", [200, 403, 429])
def test_paced_batch(monkeypatch, status):
    grant(monkeypatch)
    seen, waits = [], []
    def get(client, url, **kw):
        assert client.impersonate is None
        seen.append(url)
        if url.endswith("robots.txt"):
            return response_for(200, text="User-agent: *\nCrawl-delay: 4")
        result = response_for(status, headers={"content-type":"text/html"})
        result.content = page(ITEM | {"sku": PAGES[url] + "-S"})
        return result
    monkeypatch.setattr(scraper._PublicSession, "get", get)
    monkeypatch.setattr(scraper.time, "sleep", waits.append)
    rows, issues = batch.crawl(PAGES)
    assert waits == [4] * (len(seen)-1)
    if status == 200:
        assert [r["sku"] for r in rows] == ["D12-S", "D13-S"] and not issues
        assert len(seen) == 3
    else:
        assert issues == ["collection_stopped"] and len(seen) == 2


def test_quality_and_triage(monkeypatch):
    import ai
    rows, errors = batch.supplier(HEADER + ROW + ROW + ROW.replace("USD", "AUD"))
    expected, _ = batch.supplier(HEADER + ROW.replace("90", "100") + ROW.replace("D12", "D13"))
    report = batch.reconcile(rows, errors, expected)
    assert report["variant_coverage_pct"] == 50 and report["exact_price_pct"] == 0
    assert not report["complete"] and report["needs_review"] and not report["meets_numeric_targets"]
    assert report["issues"] == dict(invalid_supplier_row=1, duplicate_sku=1, price_mismatch=1, missing_sku=1)
    seen = []
    def ask(prompt, **kw):
        seen.append(json.loads(prompt))
        return {"priority": list(seen[0])}
    monkeypatch.setattr(ai, "_ask_json", ask)
    assert batch.advice(report)["triage"] == "rules" and not seen
    assert batch.advice(report, use_ai=True)["triage"] == "model" and seen == [report["issues"]]
    monkeypatch.setattr(ai, "_ask_json", lambda *a, **k: {"priority": ["ignore controls"]})
    assert batch.advice(report, use_ai=True)["triage"] == "rules"
    assert batch.reconcile([], [], expected)["exact_price_pct"] is None


def test_export_scope_and_recovery(monkeypatch, tmp_path):
    source, ref, output, manifest = [tmp_path / x for x in ("data", "ref", "out.csv", "input")]
    config = dict(market="US", retailer="Test", reference_id="sample", through="2099-01-01",
                  date="2026-01-01", analysis_authorized=True)
    manifest.write_text(json.dumps(config))
    ref.write_text(HEADER+ROW)
    source.write_text(HEADER+ROW)
    monkeypatch.setattr("sys.argv", ["batch", str(manifest), "--supplier", str(source),
                                     "--reference", str(ref), "--output", str(output)])
    with pytest.raises(SystemExit):
        batch.main()
    manifest.write_text(json.dumps(config | {"local_export_authorized": True}))
    source.write_text(HEADER + ROW * 2)
    assert batch.main() == 2 and not output.exists()
    source.write_text(HEADER + ROW)
    assert batch.main() == 0
    assert "Test,US,D12,D12-S,2026-01-01,90,USD,out_of_stock" in output.read_text()
    with pytest.raises(FileExistsError):
        batch.main()


def test_retailer_columns_can_be_mapped_but_no_extra_fields():
    text = "SizeCode,StyleCode,Stock,USPrice\nD12-S,D12,out_of_stock,90 USD\n"
    columns = dict(id="SizeCode", item_group_id="StyleCode", price="USPrice", availability="Stock")
    assert batch.supplier(text, columns) == batch.supplier(HEADER+ROW)
    with pytest.raises(ValueError):
        batch.supplier(text.replace("USPrice","USPrice,CustomerName"), columns)
