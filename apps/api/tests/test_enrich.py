"""Enrichment tests: the real collector and schema, with only the Anthropic client faked.

Run as described in test_scraper.py."""

import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from test_scraper import DAY1, Store, clean, product, rows, run, schema  # noqa: F401  (fixtures)

import ai
import enrich
from db import SessionLocal
from models import ProductV2, RawFeedArchive

GOOD = {"category": "Dresses", "subcategory": "Slip Dresses", "material": "Silk", "color": "Orange", "print": "Solid"}


class Claude:
    """Fake Anthropic client. `reply(items)` returns the results list, or raises."""

    def __init__(self, reply=lambda items: [{"id": i["id"], **GOOD} for i in items], stop_reason="end_turn"):
        self.reply, self.stop_reason, self.calls, self.batches = reply, stop_reason, [], []
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        content = kwargs["messages"][0]["content"]
        if isinstance(content, list):
            body = {"print": "Floral"}
        else:
            self.batches.append(json.loads(content.split("\n\n", 1)[1]))
            body = {"results": self.reply(self.batches[-1])}
        return SimpleNamespace(content=[SimpleNamespace(text=json.dumps(body))], stop_reason=self.stop_reason,
                               usage=SimpleNamespace(input_tokens=1, output_tokens=1))


@pytest.fixture
def claude(monkeypatch):
    def install(client):
        monkeypatch.setattr(ai, "_client", lambda: client)
        return client
    install(None)
    return install


def test_claude_result_is_written_and_kept(run, claude):
    run(Store([product(1, title="Juliette", tags=["color: Tangelo", "silk"], body_html="<p>Bias&nbsp;cut <b>silk</b></p>")]))
    c = claude(Claude())
    out = enrich.run()
    assert (out["claude"], out["keyword_fallback"], out["retryable"]) == (1, 0, 0)
    p, = rows(ProductV2)
    assert (p.normalized_category, p.normalized_subcategory, p.normalized_material, p.normalized_color,
            p.normalized_print) == ("Dresses", "Slip Dresses", "Silk", "Orange", "Solid")
    assert (p.enriched, p.enrichment_source, p.enrichment_model, p.enrichment_version) == (
        True, "claude", ai.MODEL, enrich.ENRICHMENT_VERSION)
    assert (p.title, p.raw_category) == ("Juliette", "Dresses")
    assert p.enrichment_inputs == {
        "title": "Juliette", "vendor": "Real Brand", "raw_category": "Dresses", "colors": ["Red"],
        "tags": ["color: Tangelo", "silk"], "description": "Bias cut silk"}
    assert c.batches == [[{"id": p.id, **p.enrichment_inputs}]]
    assert c.calls[0]["max_tokens"] > 1500

    assert enrich.run()["enriched"] == 0 and len(c.calls) == 1


def test_no_key_falls_back_then_claude_takes_over(run, claude):
    run(Store([product(1, title="Silk Midi Dress")]))
    assert enrich.run()["keyword_fallback"] == 1
    p, = rows(ProductV2)
    assert (p.normalized_category, p.normalized_subcategory, p.normalized_material, p.normalized_color,
            p.normalized_print) == ("Dresses", "Midi Dresses", "Silk", "Red", "Other")
    assert (p.enriched, p.enrichment_source, p.enrichment_model) == (False, "keyword_fallback", None)

    claude(Claude())
    assert enrich.run()["claude"] == 1
    assert rows(ProductV2)[0].enrichment_source == "claude"


def failing(items):
    raise RuntimeError("overloaded")


@pytest.mark.parametrize("client", [
    Claude(stop_reason="max_tokens"),                                       # parseable, but still incomplete
    Claude(failing),
    Claude(lambda items: []),                                               # product left out
    Claude(lambda items: [{"id": items[0]["id"], **GOOD, "category": "Frocks"}]),
    Claude(lambda items: [{"id": 999999, **GOOD}, "junk"]),
])
def test_unusable_replies_stay_retryable(run, claude, client):
    run(Store([product(1)]))
    claude(client)
    assert enrich.run() == {"enriched": 1, "claude": 0, "keyword_fallback": 1, "retryable": 1}
    assert not rows(ProductV2)[0].enriched


def test_values_outside_the_vocabularies_are_dropped(run, claude):
    run(Store([product(1)]))
    claude(Claude(lambda items: [{"id": items[0]["id"], "category": "dresses", "subcategory": "Other",
                                  "material": None, "color": "Tangelo", "print": "stripes"}]))
    enrich.run()
    p, = rows(ProductV2)
    assert (p.enrichment_source, p.normalized_category, p.normalized_subcategory, p.normalized_material,
            p.normalized_color, p.normalized_print) == ("claude", "Dresses", "Dresses", None, None, "Stripes")


def test_batches_of_20_and_partial_results(run, claude):
    run(Store([product(i) for i in range(1, 46)]))
    c = claude(Claude(lambda items: [{"id": i["id"], **GOOD} for i in items[1:]]))
    out = enrich.run()
    assert [len(b) for b in c.batches] == [20, 20, 5]
    assert (out["claude"], out["keyword_fallback"], out["retryable"]) == (42, 3, 3)


def test_stops_calling_claude_after_repeated_failures(run, claude):
    run(Store([product(i) for i in range(1, 121)]))
    c = claude(Claude(failing))
    assert enrich.run()["keyword_fallback"] == 120
    assert len(c.calls) == enrich.MAX_FAILED_BATCHES


def test_new_products_come_before_fallbacks(run, claude):
    run(Store([product(1)]))
    enrich.run()
    run(Store([product(1), product(2)]), at=DAY1 + timedelta(days=1))
    with SessionLocal() as db:
        assert [p.external_id for p in enrich.find_pending(db)] == ["2", "1"]
        assert [p.external_id for p in enrich.find_pending(db, limit=1)] == ["2"]


def test_changed_inputs_are_redone_only_on_request(run, claude):
    c = claude(Claude())
    run(Store([product(1), product(2)]))
    enrich.run()
    run(Store([product(1, product_type="Gowns"), product(2)]), at=DAY1 + timedelta(days=1))
    p = rows(ProductV2)[0]
    assert (p.raw_category, p.normalized_category) == ("Gowns", "Dresses")
    assert enrich.run()["enriched"] == 0
    assert enrich.run(changed=True)["claude"] == 1
    assert [i["title"] for i in c.batches[-1]] == ["Dress 1"]
    assert enrich.run(changed=True)["enriched"] == 0


def test_fallback_never_replaces_a_claude_result(run, claude):
    run(Store([product(1)]))
    claude(Claude())
    enrich.run()
    claude(Claude(failing))
    assert enrich.run(force=True)["enriched"] == 0
    claude(None)
    assert enrich.run(force=True)["enriched"] == 0
    p, = rows(ProductV2)
    assert (p.enrichment_source, p.normalized_material) == ("claude", "Silk")


def test_archive_missing_or_unreadable(run, claude):
    c = claude(Claude())
    run(Store([product(1)]))
    with SessionLocal() as db:
        db.scalars(select(RawFeedArchive)).one().response_body = b"garbage"
        db.commit()
    enrich.run()
    assert "tags" not in c.batches[0][0] and "tags" not in rows(ProductV2)[0].enrichment_inputs
    with SessionLocal() as db:
        db.query(RawFeedArchive).delete()
        db.commit()
    assert enrich.run(changed=True)["enriched"] == 0


def test_product_missing_from_the_latest_retry_is_found_in_the_earlier_archive(run, claude):
    c = claude(Claude())
    run(Store([product(1), product(2, tags=["linen"])]))
    run(Store([product(1)]), at=DAY1 + timedelta(hours=2))
    enrich.run()
    assert [i["tags"] for i in c.batches[0]] == [["color: Red"], ["linen"]]


def test_vision_only_when_asked_and_text_is_inconclusive(run, claude):
    c = claude(Claude(lambda items: [{"id": i["id"], **GOOD, "print": "Other"} for i in items]))
    run(Store([product(1)]))
    enrich.run()
    assert len(c.calls) == 1
    enrich.run(force=True, use_vision=True)
    p, = rows(ProductV2)
    assert (len(c.calls), p.normalized_print, p.enrichment_inputs["image_url"]) == (3, "Floral", "https://cdn/1.jpg")
    assert enrich.run(changed=True)["enriched"] == 0


@pytest.mark.parametrize("title, raw_category, expected", [
    ("Shirt Dress", None, ("Dresses", "Shirt Dresses")),
    ("Dress Shirt", None, ("Tops", "Shirts")),
    ("Boots with Dress Heel", "Clothing", ("Shoes", "Boots")),
    ("Juliette", "Woman - Accessories - Bag", ("Bags", "Woman - Accessories - Bag")),
    ("Mini Hobo Bag", "Bags", ("Bags", "Hobos")),
    ("Juliette", None, (None, None)),
])
def test_keyword_category(title, raw_category, expected):
    out = enrich._fallback({"title": title, "raw_category": raw_category, "colors": []})
    assert (out["category"], out["subcategory"]) == expected


@pytest.mark.parametrize("colors, title, color, print_", [
    (["Butter Yellow", "Black"], "Tee", "Yellow", "Other"),
    (["Tangelo"], "Tee", "Orange", "Other"),
    (["Villa Plaid"], "Navy Tee", "Blue", "Checks"),
])
def test_keyword_color_and_print(colors, title, color, print_):
    out = enrich._fallback({"title": title, "raw_category": None, "colors": colors,
                            "description": "Spot clean only"})
    assert (out["color"], out["print"]) == (color, print_)
