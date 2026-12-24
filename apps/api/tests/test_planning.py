from test_scraper import schema, clean
from test_1b_collection import _signup

URL = "/planning/demo"


def test_decisions(clean):
    c = _signup()
    data = c.get(URL).json()
    items = {i["style"]["sku"]: i for i in data["items"]}
    skirt = items["SK01"]
    assert (skirt["end_stock"], skirt["gap"], skirt["required"]) == (49, 67, 13.4)
    assert skirt["options"][3]["blocked"]
    body = dict(revision=0, sku="SK01", action="markdown", value=20, owner="Ana", note="test", review=data["today"])
    assert c.post(URL+"/decide", json=body).status_code == 422
    body["value"] = 10
    assert c.post(URL+"/decide", json=body).status_code == 200
    assert c.post(URL+"/decide", json=body).status_code == 409
    assert not _signup().get(URL).json()["history"]
    assert not c.get("/planning/team").json()["history"]
    executed = dict(revision=1, executed=True, when=data["today"], actual_price="151.20")
    assert c.post(URL+"/execute/1", json=executed).status_code == 200
    out = dict(revision=2, net_units=2, revenue="302.40", stock=101, context="promo")
    result = c.post(URL+"/outcome/1", json=out).json()
    assert float(result["history"][0]["outcome"]["gross_profit"]) == 178.4
    assert c.post(URL+"/strategy", json={"revision":3, "plan":{"floor":65}}).json()["history"][0]["plan"]["floor"] == 55


def test_budget(clean):
    c = _signup()
    data = c.get(URL).json()
    order = next(i for i in data["items"] if i["style"]["sku"] == "SH02")["reorder"]
    assert (order["units"],order["requested"],float(order["overage"])) == (48,60,400)
    body = dict(revision=0, sku="SH02", action="reorder", value=49, owner="Ana", note="test", review=data["today"])
    assert c.post(URL+"/decide", json=body).status_code == 422
    body["value"] = 48
    assert float(c.post(URL+"/decide",json=body).json()["remaining"]) == 80
    assert float(c.post(URL+"/execute/1",json=dict(revision=1, executed=False, when=data["today"])).json()["remaining"]) == 2000


def test_import(clean):
    c = _signup()
    url = "/planning/team"
    data = c.get(url).json()
    cols = data["columns"]
    row = dict(sku="A", name="Shirt", as_of=data["today"], pace="3")
    def upload():
        csv = ",".join(cols)+"\n"+",".join(row.get(k,"") for k in cols)
        return c.post(url+"/upload",json=dict(csv=csv, revision=0, authorized=True))
    row.update(opening="0",receipts="2",stock="2",sold="1",restocked="0")
    assert upload().status_code == 422
    row["stock"]="1"
    item = upload().json()["items"][0]
    assert "cost" in item["missing"] and not item["options"]


def test_viewer_read_only(clean):
    from db import SessionLocal
    from models import User
    c = _signup()
    with SessionLocal(tenant_id=c.tenant_id) as db:
        db.query(User).filter_by(tenant_id=c.tenant_id).one().role = "viewer"
        db.commit()
    assert c.get(URL).status_code == 200
    assert c.post(URL+"/strategy", json=dict(revision=0, plan={"floor":42})).status_code == 403


def test_demo_refresh_preserves_past_decision(clean, monkeypatch):
    import planning
    from datetime import timedelta
    c = _signup()
    day = planning.today()
    body = dict(revision=0, sku="SK01", action="defer", owner="Ana", note="campaign", review=str(day))
    assert c.post(URL+"/decide", json=body).status_code == 200
    monkeypatch.setattr(planning, "today", lambda: day + timedelta(days=9))
    state = c.get(URL).json()
    assert state["history"][0]["evidence"]["style"]["as_of"] == str(day)
    assert next(i for i in state["items"] if i["style"]["sku"] == "SK01")["options"]
