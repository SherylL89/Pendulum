"""Trend agent: tools, number verification, run limits and /reports. The model is a scripted fake.

Run as described in test_scraper.py; set TEST_DATABASE_URL to cover row-level security."""

import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from test_scraper import Store, clean, product, run, schema  # noqa: F401  (fixtures)
from test_signals import clients, day, no_watchlists, observe, watch  # noqa: F401  (fixtures)

import agent_tools
import ai
import citations
import llm_usage
import reports
import trend_agent
from agent_tools import Toolbox
from citations import Claim, Draft, Section
from db import SessionLocal, engine
from models import LegacyNewsletter, LlmCall, TrendReportV2

WEEK = {"start": "2026-12-01", "end": "2026-12-08"}
SQL_ARGS = {
    "category_aggregation": {}, "demand_signals": {"min_confidence": "low"},
    "cross_brand_comparison": {"metric": "product_count"}, "anomaly_detection": {"metric": "product_count"},
}


def delete_reports():
    with engine.begin() as conn:
        for table in ("llm_calls", "text_embeddings", "trend_reports_v2"):
            conn.execute(text(f"DELETE FROM {table}"))
        conn.execute(text("DELETE FROM v1_newsletters WHERE brand LIKE 'Agent %'"))


@pytest.fixture(autouse=True)
def no_reports(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "AGENT_MAX_TOKENS", "AGENT_MODEL", "LLM_DAILY_SPEND_CAP_USD",
                 "VOYAGE_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    delete_reports()
    yield
    delete_reports()


@pytest.fixture
def shops(clients):
    """Tenant A watches a shop with ten dresses, three marked down and two tops added on day 8. B watches another."""
    a, b = clients
    ids = []
    for i in range(10):
        steady = ["1@100"] * 7
        states = [*steady, "1@80/100"] if i < 3 else [*steady, "1@100"]
        if i == 9:
            states[2] = "0@100"
        ids.append(observe({"S": states}, title=f"Dress {i}")[0])
    for i in range(2):
        source = observe({"S": ["-"] * 7 + ["1@50"]}, title=f"Top {i}", category="Tops")[1]
    secret, other = observe({"S": ["1@999", "0@999", "1@999"]}, url="https://other.test", title="Secret",
                            vendor="Rival")
    watch(a, source)
    watch(b, other)
    return SimpleNamespace(a=a, b=b, source=source, products=ids, other=other, secret=secret)


def row(call, row_id):
    return next(r for r in call["rows"] if r["id"] == row_id)


def newsletter(client, body, received=day(5), subject="Hello"):
    with SessionLocal(tenant_id=client.tenant_id) as db:
        db.add(LegacyNewsletter(tenant_id=client.tenant_id, brand="Agent brand", subject=subject, kind="campaign",
                                received_at=datetime(received.year, received.month, received.day), body=body))
        db.commit()


# ───────────────────────── tools ─────────────────────────

def test_category_values_and_changes_are_computed_with_provenance(shops):
    call = Toolbox(shops.a.tenant_id).run("category_aggregation", {"date_range": WEEK})
    assert "error" not in call
    dresses, tops = row(call, "r1"), row(call, "r2")
    assert (dresses["category"], dresses["products"], dresses["products_change"]) == ("Dresses", 10, 0)
    assert dresses["share_pct"] == 83.3 and dresses["share_change_points"] == -16.7
    assert dresses["marked_down_share_pct"] == 30.0 and dresses["marked_down_share_change_points"] == 30.0
    assert dresses["average_price"] == 94.0 and dresses["currency"] == "USD"
    assert tops["products_change"] == 2 and tops["share_change_points"] == 16.7
    assert row(call, "total")["products"] == 12 and row(call, "total")["groups"] == 2
    assert row(call, "period") == {"id": "period", "first_on": "2026-12-01", "last_on": "2026-12-08", "days": 8}
    assert call["sources"] == [{"id": shops.source, "url": "https://shop.test", "first_on": "2026-12-01",
                                "last_on": "2026-12-08"}]
    assert call["date_range"] == WEEK and call["query"] and call["retrieved_at"]


@pytest.mark.parametrize("group", ["source", "brand", "subcategory", "material", "color", "print"])
def test_every_grouping_runs(shops, group):
    call = Toolbox(shops.a.tenant_id).run("category_aggregation", {"date_range": WEEK, "group_by": group})
    assert "error" not in call and row(call, "r1")["products"] == 12


@pytest.mark.parametrize("metric, field, value", [
    ("product_count", "products", 12), ("average_price", "average_price", 86.67),
    ("markdown_share", "marked_down_share_pct", 25.0), ("sold_out_share", "sold_out_share_pct", 0.0)])
def test_brand_metrics(shops, metric, field, value):
    call = Toolbox(shops.a.tenant_id).run("cross_brand_comparison", {"date_range": WEEK, "metric": metric})
    assert row(call, "r1")["brand"] == "Real Brand"
    assert row(call, "r1")[field] == pytest.approx(value)


def test_brands_are_compared_by_signals_above_low_confidence(shops):
    args = {"date_range": WEEK, "metric": "demand_signals"}
    assert row(Toolbox(shops.a.tenant_id).run("cross_brand_comparison", args), "total")["signals"] == 0
    sold_out = ["1@100", "0@100", *["0@100"] * 6]
    observe({"S": sold_out, "M": sold_out}, title="Sold out in two sizes")
    call = Toolbox(shops.a.tenant_id).run("cross_brand_comparison", args)
    assert (row(call, "r1")["brand"], row(call, "r1")["signals"], row(call, "total")["signals"]) == ("Real Brand", 1, 1)


@pytest.mark.parametrize("metric", ["product_count", "average_price", "markdown_share", "new_products",
                                    "delisted_products"])
def test_anomaly_metrics_run(shops, metric):
    assert "error" not in Toolbox(shops.a.tenant_id).run("anomaly_detection", {"date_range": WEEK, "metric": metric})


def test_a_jump_in_markdowns_is_an_anomaly(shops):
    call = Toolbox(shops.a.tenant_id).run("anomaly_detection", {"date_range": WEEK, "metric": "markdown_share"})
    found = row(call, "r1")
    assert found["observed_on"] == "2026-12-08" and found["marked_down_share_pct"] == 30.0
    assert found["marked_down_share_change_points"] == 30.0


def test_price_history(shops):
    call = Toolbox(shops.a.tenant_id).run("price_history", {"date_range": WEEK, "product_ids": shops.products[:1]})
    r = row(call, "r1")
    assert (r["first_price"], r["last_price"], r["price_change"], r["price_change_pct"]) == (100, 80, -20, -20)
    assert row(call, "d1")["observed_on"] == "2026-12-08" and row(call, "d1")["lowest_price"] == 80


def test_demand_signals(shops):
    call = Toolbox(shops.a.tenant_id).run("demand_signals", {"date_range": WEEK, "min_confidence": "low"})
    assert {r["product"] for r in call["rows"] if r["id"][0] == "r"} == {"Dress 9"}
    assert "not sales" in call["note"]


@pytest.mark.parametrize("tool", SQL_ARGS)
def test_sql_tools_never_reach_unwatched_sources(shops, tool):
    box = Toolbox(shops.a.tenant_id)
    everything = box.run(tool, {"date_range": WEEK, **SQL_ARGS[tool]})
    assert "error" not in everything
    assert "other.test" not in json.dumps(everything) and "Rival" not in json.dumps(everything)
    for ids in ([shops.other], [shops.source, shops.other]):
        call = box.run(tool, {"date_range": WEEK, "source_ids": ids, **SQL_ARGS[tool]})
        assert "Not among the watched sources" in call["error"] and "rows" not in call


def test_price_history_and_overview_never_reach_unwatched_sources(shops):
    box = Toolbox(shops.a.tenant_id)
    call = box.run("price_history", {"date_range": WEEK, "product_ids": [shops.products[0], shops.secret]})
    assert "error" in call and "rows" not in call
    assert [s["id"] for s in box.overview()] == [shops.source]


def test_searches_return_only_the_tenants_own_text(shops):
    newsletter(shops.a, "Our linen dresses are back in stock")
    newsletter(shops.b, "Secret linen launch of the rival")
    call = Toolbox(shops.a.tenant_id).run("search_newsletters", {"query": "linen dresses"})
    assert [r["snippet"] for r in call["rows"]] == ["Our linen dresses are back in stock"]
    assert call["rows"][0]["received_on"] == "2026-12-05"
    outside = {"start": "2026-11-01", "end": "2026-11-30"}
    assert Toolbox(shops.a.tenant_id).run("search_newsletters", {"query": "linen", "date_range": outside})["rows"] == []

    assert generate(shops.b)["status"] == "complete"
    found = {c.tenant_id: Toolbox(c.tenant_id).run("search_reports", {"query": "weekly report products"})["rows"]
             for c in (shops.a, shops.b)}
    assert found[shops.a.tenant_id] == [] and len(found[shops.b.tenant_id]) == 1


@pytest.mark.parametrize("tool", agent_tools.TOOLS)
def test_a_tenant_cannot_be_named(shops, tool):
    call = Toolbox(shops.a.tenant_id).run(tool, {"tenant_id": shops.b.tenant_id, "date_range": WEEK, "query": "dresses",
                                                "product_ids": [1], "metric": "product_count"})
    assert "tenant_id" in call["error"]
    schema_ = next(d for d in agent_tools.definitions() if d["name"] == tool)
    assert "tenant" not in json.dumps(schema_["input_schema"]).lower()


def test_unusable_calls_return_errors():
    box = Toolbox(1)
    assert "No such tool" in box.run("drop_tables", {})["error"]
    assert "error" in box.run("category_aggregation", {"date_range": {"start": "2026-12-08", "end": "2026-12-01"}})
    assert "error" in box.run("category_aggregation", {"date_range": {"start": "2020-12-08", "end": "2026-12-01"}})
    assert [c["id"] for c in box.calls] == ["c1", "c2", "c3"]


# ───────────────────────── number verification ─────────────────────────

CALLS = [
    {"id": "c1", "rows": [{"id": "r1", "category": "Dresses", "products": 1200, "share_change_points": 8.0,
                           "price_change_pct": -12.5, "last_price": 80.0, "currency": "USD", "product_id": 7,
                           "observed_on": "2026-12-03"}, {"id": "r2", "last_price": 5.0}]},
    {"id": "c2", "error": "failed"},
]


def rendered(claim_text, cited=("c1",)):
    draft = Draft(title="Title", summary="Summary", sections=[
        Section(heading="Heading", claims=[Claim(text=claim_text, citations=list(cited))])])
    content, problems = citations.render(draft, CALLS)
    claim = content["sections"][0]["claims"][0]
    return "".join(s["text"] for s in claim["segments"]), claim, content["unverified"], problems


@pytest.mark.parametrize("reference, shown", [
    ("products", "1,200"), ("share_change_points", "+8.0 points"), ("price_change_pct", "-12.5%"),
    ("price_change_pct|abs", "12.5%"), ("last_price", "$80.00"), ("observed_on", "Dec 3, 2026"),
    ("category", "Dresses")])
def test_references_are_replaced_by_tool_values(reference, shown):
    out, claim, unverified, problems = rendered(f"See {{{{c1.r1.{reference}}}}}.")
    assert out == f"See {shown}." and not unverified and not problems
    assert claim["segments"][1]["ref"] == f"c1.r1.{reference.split('|')[0]}"


def test_an_unknown_currency_is_not_guessed():
    assert "currency not known" in rendered("{{c1.r2.last_price}}")[0]


@pytest.mark.parametrize("claim", ["Up 8 points", "About 12.5% fewer", "$80 each", "Prices doubled", "Two brands",
                                   "Half of dresses", "In 2026"])
def test_typed_figures_are_marked_unverified(claim):
    _, claim, unverified, problems = rendered(claim)
    assert unverified == 1 and problems and any(s.get("unverified") for s in claim["segments"])


@pytest.mark.parametrize("claim", ["Double-breasted coats and two-piece sets", "Half-zip tops lead the range"])
def test_garment_names_are_not_figures(claim):
    assert rendered(claim)[2] == 0


@pytest.mark.parametrize("reference", ["{{c9.r1.products}}", "{{c2.r1.products}}", "{{c1.r9.products}}",
                                       "{{c1.r1.sales}}", "{{c1.r1.product_id}}", "{{products}}", "{{c1.r1.products"])
def test_references_that_do_not_resolve_show_no_figure(reference):
    out, _, unverified, problems = rendered(f"There are {reference} now")
    assert "figure unavailable" in out and unverified and problems


def test_a_verb_that_contradicts_the_sign_is_rejected():
    assert rendered("Prices rose by {{c1.r1.price_change_pct|abs}}")[2] == 1
    assert rendered("Prices fell by {{c1.r1.price_change_pct|abs}}")[2] == 0


def test_claims_without_evidence_are_unverified():
    _, claim, unverified, _ = rendered("Linen is popular", cited=())
    assert claim["unverified"] and unverified == 1
    assert rendered("Linen is popular", cited=("c2",))[1]["unverified"]


# ───────────────────────── runs with a scripted model ─────────────────────────

class Model:
    """Replies with `turns` in order, then repeats the last one. A turn is a list of (tool, input) pairs,
    an exception, or a function of the request."""

    def __init__(self, *turns, tokens=(1000, 200), stop_reason="tool_use"):
        self.turns, self.tokens, self.stop_reason, self.requests = turns, tokens, stop_reason, []
        self.messages = self

    def with_options(self, **_):
        return self

    def create(self, **request):
        self.requests.append(json.loads(json.dumps(request, default=lambda o: vars(o))))
        turn = self.turns[min(len(self.requests), len(self.turns)) - 1]
        if callable(turn):
            turn = turn(request)
        if isinstance(turn, Exception):
            raise turn
        forced = request["tool_choice"].get("name")
        assert not forced or all(name == forced for name, _ in turn)
        n = len(self.requests)
        return SimpleNamespace(
            stop_reason=self.stop_reason, usage=SimpleNamespace(input_tokens=self.tokens[0], output_tokens=self.tokens[1]),
            content=[SimpleNamespace(type="tool_use", id=f"t{n}_{i}", name=name, input=args)
                     for i, (name, args) in enumerate(turn)])


LOOK = [("category_aggregation", {"date_range": WEEK})]


def submit(claim="Dresses are {{c1.r1.share_pct}} of the range"):
    return [("submit_report", {"title": "Dresses lead", "summary": "A calm week.", "sections": [
        {"heading": "Mix", "claims": [{"text": claim, "citations": ["c1"]}]}]})]


def explore_until_forced(request):
    return submit("Mostly dresses") if request["tool_choice"]["type"] == "tool" else LOOK


def use(monkeypatch, model):
    monkeypatch.setattr(ai, "_client", lambda: model)
    return model


def generate(client, **body):
    """Generate through the API, in this thread."""
    original, reports.start = reports.start, trend_agent.generate
    try:
        r = client.post("/reports/generate", json=body)
    finally:
        reports.start = original
    assert r.status_code == 202, r.text
    return client.get(f"/reports/{r.json()['job_id']}").json()


def stored(client, report_id):
    with SessionLocal(tenant_id=client.tenant_id) as db:
        r = db.get(TrendReportV2, report_id)
        calls = db.query(LlmCall).filter_by(report_id=report_id).all()
        db.expunge_all()
        return r, calls


def test_agent_report(shops, monkeypatch):
    model = use(monkeypatch, Model(LOOK, submit()))
    report = generate(shops.a)
    assert report["status"] == "complete" and report["content"]["mode"] == "agent"
    assert report["content"]["unverified"] == 0 and report["content"]["notice"] == ""
    segments = report["content"]["sections"][0]["claims"][0]["segments"]
    assert segments[1] == {"text": "83.3%", "ref": "c1.r1.share_pct"}
    assert row(report["tool_calls"][0], "r1")["share_pct"] == 83.3   # the evidence behind it
    first, second = model.requests
    assert first["model"] == "claude-sonnet-4-6" and first["tool_choice"] == {"type": "any"}
    assert "https://shop.test" in json.dumps(first["messages"]) and "other.test" not in json.dumps(second)
    result = second["messages"][-1]["content"][0]
    assert result["tool_use_id"] == "t1_0" and '"share_pct":83.3' in result["content"]

    saved, calls = stored(shops.a, report["id"])
    assert saved.tokens_used == 2400 and saved.model == "claude-sonnet-4-6"
    assert saved.cost == Decimal("0.012") == sum(c.cost for c in calls)   # 2 × (1000 × $3 + 200 × $15) / 1M
    assert {(c.purpose, c.tenant_id, c.input_tokens, c.output_tokens) for c in calls} == {
        ("trend_report", shops.a.tenant_id, 1000, 200)}


def test_complex_reports_use_the_larger_model(shops, monkeypatch):
    model = use(monkeypatch, Model(LOOK, submit()))
    generate(shops.a, depth="complex")
    assert model.requests[0]["model"] == "claude-opus-4-6"


def test_typed_figures_are_sent_back_and_corrected(shops, monkeypatch):
    model = use(monkeypatch, Model(LOOK, submit("Dresses are 90% of the range"), submit()))
    report = generate(shops.a)
    assert report["content"]["unverified"] == 0 and len(model.requests) == 3
    feedback = model.requests[2]["messages"][-1]["content"][0]
    assert feedback["is_error"] and "“90%”" in feedback["content"]


def test_figures_never_corrected_stay_marked(shops, monkeypatch):
    model = use(monkeypatch, Model(LOOK, submit("Dresses are 90% of the range")))
    report = generate(shops.a)
    assert len(model.requests) == 2 + trend_agent.MAX_REVISIONS
    assert {"text": "90%", "unverified": True} in report["content"]["sections"][0]["claims"][0]["segments"]
    assert report["content"]["unverified"] == 1


def test_an_invalid_report_is_sent_back(shops, monkeypatch):
    model = use(monkeypatch, Model(LOOK, [("submit_report", {"title": "x"})], submit()))
    assert generate(shops.a)["content"]["mode"] == "agent"
    assert "Not accepted" in model.requests[2]["messages"][-1]["content"][0]["content"]


def test_turns_are_limited(shops, monkeypatch):
    model = use(monkeypatch, Model(explore_until_forced, tokens=(10, 10)))
    report = generate(shops.a)
    assert len(model.requests) == trend_agent.MAX_TURNS and report["content"]["mode"] == "agent"


def test_tokens_are_limited(shops, monkeypatch):
    monkeypatch.setenv("AGENT_MAX_TOKENS", "60000")
    model = use(monkeypatch, Model(explore_until_forced, tokens=(12_000, 300)))
    report = generate(shops.a)
    saved, _ = stored(shops.a, report["id"])
    assert report["content"]["mode"] == "agent" and 2 <= len(model.requests) < trend_agent.MAX_TURNS
    assert saved.tokens_used <= 60_000
    assert trend_agent.token_caps() == (50_000, 10_000)


def test_wall_clock_is_limited(shops, monkeypatch):
    now = [0.0]
    monkeypatch.setattr(trend_agent, "time", SimpleNamespace(monotonic=lambda: now[0]))

    def slow(request):
        assert request["timeout"] * 2 <= trend_agent.WALL_CLOCK - now[0] or request["timeout"] == 180
        now[0] += 150
        return explore_until_forced(request)
    model = use(monkeypatch, Model(slow, tokens=(10, 10)))
    assert generate(shops.a)["content"]["mode"] == "agent"
    assert now[0] <= trend_agent.WALL_CLOCK and model.requests[-1]["tool_choice"]["name"] == "submit_report"


def test_cached_tokens_count_and_cost_less():
    t = llm_usage.tokens(SimpleNamespace(input_tokens=100, output_tokens=10, cache_read_input_tokens=1000,
                                         cache_creation_input_tokens=200))
    assert llm_usage.cost("claude-sonnet-4-6", t) == Decimal("0.0015")   # (100 + 100 + 250) × $3 + 10 × $15
    assert llm_usage.cost("something-new", t) > llm_usage.cost("claude-opus-4-6", t)


@pytest.mark.parametrize("model", [Model(RuntimeError("overloaded")), Model([]), Model(LOOK, stop_reason="max_tokens")])
def test_rules_take_over_when_the_model_fails(shops, monkeypatch, model):
    use(monkeypatch, model)
    report = generate(shops.a)
    assert report["status"] == "complete" and report["content"]["mode"] == "rules"
    assert "could not finish" in report["content"]["notice"] and report["content"]["unverified"] == 0


def test_rules_report_without_a_key(shops):
    report = generate(shops.a)
    content = report["content"]
    assert content["mode"] == "rules" and content["unverified"] == 0
    whole = agent_tools.report_text(content)
    assert "Dec 1, 2026 to Dec 8, 2026" in whole and "Dresses: 10 products, 83.3% of the assortment (-16.7 points" in whole
    assert "{" not in whole and "unavailable" not in whole
    calls = {c["id"]: c for c in report["tool_calls"]}
    for claim in (c for s in content["sections"] for c in s["claims"]):
        assert set(claim["citations"]) <= set(calls)
        for ref in (s["ref"] for s in claim["segments"] if "ref" in s):
            call_id, row_id, field = ref.split(".")
            assert field in row(calls[call_id], row_id)


# ───────────────────────── /reports ─────────────────────────

def test_reports_belong_to_one_tenant(shops):
    mine = generate(shops.a)
    assert shops.b.get(f"/reports/{mine['id']}").status_code == 404
    assert shops.b.get("/reports").json()["reports"] == []
    listed, = shops.a.get("/reports").json()["reports"]
    assert listed["id"] == mine["id"] and listed["title"].startswith("Weekly report") and listed["created_at"]


def test_a_session_is_required():
    from fastapi.testclient import TestClient
    from main import app
    anonymous = TestClient(app)
    assert anonymous.get("/reports").status_code == anonymous.get("/reports/1").status_code == 401
    assert anonymous.post("/reports/generate").status_code == 401


def test_generation_is_asynchronous_and_one_at_a_time(shops, monkeypatch):
    started = []
    monkeypatch.setattr(reports, "start", lambda *args: started.append(args))
    r = shops.a.post("/reports/generate")
    assert r.status_code == 202 and started == [(shops.a.tenant_id, r.json()["job_id"], "routine")]
    assert shops.a.get(f"/reports/{r.json()['job_id']}").json()["status"] == "queued"
    assert shops.a.post("/reports/generate").status_code == 409
    assert shops.b.post("/reports/generate").status_code == 202

    with SessionLocal(tenant_id=shops.a.tenant_id) as db:
        db.get(TrendReportV2, r.json()["job_id"]).created_at = datetime.now(timezone.utc) - timedelta(hours=1)
        db.commit()
    stale = shops.a.get(f"/reports/{r.json()['job_id']}").json()
    assert stale["status"] == "failed" and "interrupted" in stale["error"]
    assert shops.a.post("/reports/generate").status_code == 202


def test_data_is_required(clients):
    assert clients[0].post("/reports/generate").status_code == 409


def test_free_plan_gets_one_report_a_week(shops, monkeypatch):
    use(monkeypatch, Model(LOOK, submit()))
    report = generate(shops.a)
    refused = shops.a.post("/reports/generate")
    assert refused.status_code == 402 and "1 report per week" in refused.json()["detail"]
    assert shops.a.get("/reports").json()["used"] == shops.a.get("/reports").json()["weekly_limit"] == 1
    with SessionLocal(tenant_id=shops.a.tenant_id) as db:
        db.get(TrendReportV2, report["id"]).created_at = datetime.now(timezone.utc) - timedelta(days=8)
        db.commit()
    use(monkeypatch, Model(LOOK, submit()))
    generate(shops.a)


def test_plans_without_a_limit(shops, monkeypatch):
    monkeypatch.setattr(reports, "_limit", lambda *_: reports.WEEKLY_LIMITS.get("pro"))
    for _ in range(2):
        use(monkeypatch, Model(LOOK, submit()))
        generate(shops.a)


def test_failed_attempts_are_limited_too(shops, monkeypatch):
    for _ in range(reports.EXTRA_ATTEMPTS):
        use(monkeypatch, Model(LOOK, RuntimeError("overloaded")))
        assert generate(shops.a)["content"]["mode"] == "rules"
    assert shops.a.post("/reports/generate").status_code == 429


def test_daily_spend_cap_covers_all_tenants_and_all_model_calls(shops, monkeypatch):
    monkeypatch.setenv("LLM_DAILY_SPEND_CAP_USD", "0.01")
    use(monkeypatch, Model(LOOK, submit()))
    generate(shops.a)
    assert llm_usage.spent_today() == Decimal("0.012")
    model = use(monkeypatch, Model(LOOK, submit()))
    assert shops.b.post("/reports/generate").status_code == 503
    assert ai._ask_json("hi") is None and model.requests == []


def test_a_cap_reached_during_a_run_ends_it_with_a_report(shops, monkeypatch):
    monkeypatch.setenv("LLM_DAILY_SPEND_CAP_USD", "0.005")
    model = use(monkeypatch, Model(explore_until_forced))
    assert generate(shops.a)["content"]["mode"] == "agent"
    assert len(model.requests) == 2


def test_spend_that_cannot_be_checked_blocks_calls(monkeypatch):
    monkeypatch.setattr(llm_usage, "spent_today", lambda: 1 / 0)
    assert llm_usage.over_cap()


def test_a_crash_leaves_the_report_failed(shops, monkeypatch):
    monkeypatch.setattr(trend_agent, "write_by_rules", lambda _: 1 / 0)
    report = generate(shops.a)
    assert report["status"] == "failed" and "division" not in report["error"]


def test_report_prices_exclude_unavailable_and_zero_offers(clients):
    client, _ = clients
    pid, source = observe({"S": ["1@120", "0@12/100"], "M": ["1@100", "1@80"]})
    observe({"One": ["1@100", "1@0/100"]}, title="Zero")
    watch(client, source)
    box = Toolbox(client.tenant_id)
    category = row(box.run("category_aggregation", {"date_range": WEEK}), "r1")
    assert category["average_price"] == 80 and category["marked_down_share_pct"] == 0
    assert category["eligible_products"] == category["missing_compare"] == 1
    prices = row(box.run("price_history", {"date_range": WEEK, "product_ids": [pid]}), "r1")
    assert (prices["first_price"], prices["last_price"], prices["price_change"]) == (100, 80, -20)
