"""Private US/USD weekly trade planning. No price or ordering side effects."""
import csv
import io
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D, ROUND_HALF_UP
from math import ceil
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from auth import current_user, Profile
from db import get_db
from models import PlanningEvent as Event

router = APIRouter(prefix="/planning")
Mode = Literal["demo", "team"]
CENT = D(".01")
CONFLICT = "Another edit was saved. Reload the plan and review the latest changes."


def today():
    return datetime.now(timezone.utc).date()


def require(condition, message):
    if not condition:
        raise HTTPException(422, message)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Change(Input):
    revision: int = Field(ge=0)


class Strategy(Input):
    floor: int | None = Field(default=None, ge=0, le=100)
    target: int | None = Field(default=None, ge=1, le=100)
    target_date: date | None = None
    deadline: date | None = None
    budget: D | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)


class PlanChange(Change):
    plan: Strategy


class Upload(Change):
    csv: str = Field(max_length=250000)
    authorized: Literal[True]


class Style(Input):
    sku: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
    name: str = Field(min_length=1, max_length=120)
    as_of: date
    pace: D = Field(ge=0, max_digits=9, decimal_places=2)
    price: D | None = Field(default=None, gt=0, max_digits=9, decimal_places=2)
    cost: D | None = Field(default=None, gt=0, max_digits=9, decimal_places=2)
    opening: int | None = Field(default=None, ge=0, le=10000000)
    receipts: int | None = Field(default=None, ge=0, le=10000000)
    sold: int | None = Field(default=None, ge=0, le=10000000)
    returns: int | None = Field(default=None, ge=0, le=10000000)
    restocked: int | None = Field(default=None, ge=0, le=10000000)
    stock: int | None = Field(default=None, ge=0, le=10000000)
    inbound: int | None = Field(default=None, ge=0, le=10000000)
    lead_days: int | None = Field(default=None, ge=0, le=730)
    pack: int | None = Field(default=None, ge=1, le=1000000)
    minimum: int | None = Field(default=None, ge=1, le=1000000)
    protected: Literal["yes","no"] | None = None
    campaign: Literal["yes","no"] | None = None


class Decision(Change):
    sku: str
    action: Literal["hold", "markdown", "reorder", "defer", "reject", "dispute"]
    value: int = Field(default=0, ge=0, le=10000000)
    owner: str = Field(min_length=1, max_length=90)
    note: str = Field(min_length=1, max_length=500)
    review: date


class Execute(Change):
    executed: bool
    when: date
    actual_price: D | None = Field(default=None, gt=0, max_digits=9, decimal_places=2)
    units: int | None = Field(default=None, gt=0, le=10000000)


class Outcome(Change):
    net_units: int = Field(ge=-10000000, le=10000000)
    revenue: D = Field(max_digits=15, decimal_places=2)
    stock: int = Field(ge=0, le=10000000)
    context: str = Field(min_length=1, max_length=500)


def parse(text):
    rows = []
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")), strict=True)
    try:
        columns = reader.fieldnames or []
        require(len(columns) == len(set(columns)) and set(columns) == set(Style.model_fields),
                "Use the planning template headers exactly once.")
        for i, raw in enumerate(reader, 2):
            require(i <= 201 and None not in raw and None not in raw.values() and
                    all("\0" not in v for v in raw.values()), f"Check row {i}. Limit 200 styles.")
            try:
                r = Style.model_validate({k: v.strip() or None for k, v in raw.items()})
            except ValidationError as e:
                raise HTTPException(422, f"Check {e.errors()[0]['loc'][0]} on row {i}.") from None
            require(r.as_of <= today() and (not rows or rows[0].as_of == r.as_of), "Use one non-future snapshot date.")
            require(all(x.sku != r.sku for x in rows), f"Duplicate SKU on row {i}.")
            if None not in (r.sold, r.returns, r.restocked):
                require(r.restocked <= r.returns <= r.sold, f"Check returns on row {i}.")
            if None not in (r.opening, r.receipts, r.sold, r.restocked, r.stock):
                require(r.opening+r.receipts-r.sold+r.restocked == r.stock, f"Stock does not reconcile on row {i}.")
            rows.append(r)
    except csv.Error:
        raise HTTPException(422, "Malformed CSV.") from None
    require(rows, "Include at least one style.")
    return rows


def demo(day):
    plan = Strategy(floor=55, target=80, target_date=day+timedelta(days=35),
                    deadline=day+timedelta(days=63), budget=2000)
    def row(sku, name, price, cost, sold, returns, stock, pace):
        return Style(sku=sku, name=name, as_of=day, price=price, cost=cost, opening=0, receipts=180,
                     sold=sold, returns=returns, restocked=returns, stock=stock, pace=pace,
                     inbound=0, lead_days=14, pack=12, minimum=12, campaign="no", protected="no")
    return plan, [row("SK01","Stretch crepe midi skirt",168,62,88,11,103,6),
                  row("SH02","Linen camp shirt",120,40,156,6,30,10),
                  row("DR03","Cotton poplin dress",198,72,111,4,73,8),
                  Style(sku="JK04", name="Cropped jacket", pace=3, as_of=day)]


def analyze(s, plan, budget):
    # Pace is already net of returns. Inbound is due before the next possible delivery.
    days = (plan.deadline-s.as_of).days if plan.deadline else None
    missing = [k for k in ("price","cost","opening","receipts","sold","returns","restocked","stock",
                            "inbound","protected","campaign") if getattr(s,k) is None]
    if plan.floor is None:
        missing.append("margin floor")
    if not days or days < 0 or plan.deadline <= today():
        missing.append("future clearance date")
    if (today()-s.as_of).days > 7:
        missing.append("fresh snapshot")
    result = dict(style=s, missing=missing, options=[], reorder=None, required=None, sell_through=None,
                  end_stock=None, status="Data needed", priority=1, days=days)
    if None not in (s.opening, s.receipts, s.sold, s.returns) and s.opening+s.receipts:
        units = s.sold-s.returns
        total = s.opening+s.receipts
        result["sell_through"] = round(units*100/total, 1)
        if plan.target and plan.target_date:
            gap = max(0, ceil(D(total)*plan.target/100)-units)
            weeks = (plan.target_date-s.as_of).days
            result["required"] = round(7*gap/weeks, 2) if weeks > 0 else None
            result["gap"] = gap
    if missing:
        return result
    supply = s.stock+s.inbound
    demand = ceil(s.pace*days/7)
    held = min(supply, demand)
    profit = held*(s.price-s.cost)
    result.update(end_stock=supply-held, status="On track", priority=0)
    if supply < demand:
        result.update(status="Shortage risk", priority=3)
    elif supply > demand or (result.get("gap") and (result["required"] is None or s.pace < D(str(result["required"])))):
        result.update(status="Review sell-through", priority=2)
    for cut in (0, 10, 15, 20, 25, 30):
        ticket = (s.price*(100-cut)/100).quantize(CENT, ROUND_HALF_UP)
        unit = ticket-s.cost
        required = ceil(profit/unit) if unit > 0 and profit >= 0 else None
        reason = None
        if cut:
            if s.protected == "yes":
                reason = "Protected style"
            elif unit <= 0 or unit*100 < plan.floor*ticket:
                reason = "Below margin floor"
            elif not held:
                reason = "No baseline sales"
            elif required > supply:
                reason = "Insufficient supply to break even"
        result["options"].append(dict(cut=cut, price=ticket, margin=round(unit*100/ticket, 2) if ticket else None,
                                      units=required, profit=held*unit, blocked=reason))
    if None in (s.lead_days, s.pack, s.minimum, budget):
        result["order_reason"] = "Add lead time, pack size, minimum order and remaining budget."
    elif s.lead_days >= days:
        result["order_reason"] = "Delivery after selling window."
    else:
        at_delivery = max(0, supply-ceil(s.pace*s.lead_days/7))
        need = max(0, ceil(s.pace*(days-s.lead_days)/7)-at_delivery)
        packs = ceil(max(need,s.minimum)/s.pack) if need else 0
        requested = packs*s.pack
        affordable = min(requested, int(budget//(s.cost*s.pack))*s.pack)
        qty = affordable if affordable >= s.minimum else 0
        if qty > 10000000:
            qty = (10000000 // s.pack)*s.pack
        result["reorder"] = dict(at_delivery=at_delivery, requested=requested, units=qty,
                                 spend=qty*s.cost, overage=max(D(0), requested*s.cost-budget),
                                 remaining=budget-qty*s.cost)
    return result


def state(db, user, mode):
    query = select(Event).where(Event.tenant_id == user.tenant_id, Event.mode == mode)
    version = db.scalar(query.with_only_columns(Event.revision).order_by(Event.revision.desc()).limit(1)) or 0
    query = query.where(Event.revision <= version)
    latest = db.scalar(query.where(Event.kind == "upload").order_by(Event.revision.desc()).limit(1))
    events = db.scalars(query.where(Event.kind != "upload").order_by(Event.revision)).all()
    # The synthetic snapshot rolls forward. Saved decisions keep their original evidence.
    plan, rows = demo(today()) if mode == "demo" else (Strategy(), [])
    if latest:
        rows = [Style.model_validate(r) for r in latest.payload["rows"]]
    decisions = {}
    plan_version = 0
    reserved = D(0)
    for event in events:
        data = event.payload
        if event.kind == "strategy":
            plan = Strategy.model_validate(data["plan"])
            plan_version = event.revision
        elif event.kind == "decision":
            decisions[event.revision] = dict(data, id=event.revision, execution=None, outcome=None)
        else:
            decisions[data["id"]][event.kind] = data
    for item in decisions.values():
        if item["action"] == "reorder":
            execution = item["execution"]
            qty = item["value"] if not execution else (execution["units"] if execution["executed"] else 0)
            reserved += qty*D(item["evidence"]["style"]["cost"])
    remaining = plan.budget-reserved if plan.budget is not None else None
    items = [analyze(s, plan, max(D(0), remaining) if remaining is not None else None) for s in rows]
    for item in items:
        previous = next((d for d in reversed(decisions.values()) if d["sku"] == item["style"].sku), None)
        item["last_id"] = previous["id"] if previous else None
        item["reviewed"] = bool(previous and previous["plan_version"] == plan_version
                                and (mode == "demo" or previous["evidence"]["style"] == jsonable_encoder(item["style"]))
                                and previous["review"] > today().isoformat())
    items.sort(key=lambda i: (i["reviewed"], -i["priority"], i["style"].sku))
    return dict(revision=version, mode=mode, today=today(), plan=plan, plan_version=plan_version,
                reserved=reserved, remaining=remaining, items=items, history=list(reversed(decisions.values())),
                columns=list(Style.model_fields))


def context(mode: Mode, response: Response, db: Session = Depends(get_db), user: Profile = Depends(current_user)):
    response.headers["Cache-Control"] = "private, no-store"
    return db, user, state(db, user, mode)


def check(ctx, body):
    if ctx[2]["revision"] != body.revision:
        raise HTTPException(409, CONFLICT)


def save(ctx, kind, payload):
    db, user, current = ctx
    mode = current["mode"]
    stamp = datetime.now(timezone.utc).isoformat()
    db.add(Event(tenant_id=user.tenant_id, mode=mode, revision=current["revision"]+1, kind=kind,
                 payload=jsonable_encoder(dict(payload, stamp=stamp, actor=user.name or user.email), custom_encoder={D: str})))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, CONFLICT) from None
    return state(db, user, mode)


@router.get("/{mode}")
def read(ctx=Depends(context)):
    return ctx[2]


@router.post("/{mode}/strategy")
def strategy(body: PlanChange, ctx=Depends(context)):
    check(ctx, body)
    p = body.plan
    require(bool(p.target) == bool(p.target_date), "Enter a target and milestone date together.")
    require(not (p.deadline and p.target_date and p.target_date > p.deadline), "Target must precede clearance.")
    require(p.budget is None or p.budget >= ctx[2]["reserved"], "Budget is below committed spend.")
    return save(ctx, "strategy", {"plan": p})


@router.post("/{mode}/upload")
def upload(body: Upload, ctx=Depends(context)):
    check(ctx, body)
    require(ctx[2]["mode"] == "team", "Use the team workspace for imports.")
    rows = parse(body.csv)
    if ctx[2]["items"]:
        require(rows[0].as_of >= ctx[2]["items"][0]["style"].as_of, "Cannot replace a newer snapshot.")
    return save(ctx, "upload", {"rows": rows, "authorized": True})


@router.post("/{mode}/decide")
def decide(body: Decision, ctx=Depends(context)):
    check(ctx, body)
    current = ctx[2]
    item = next((i for i in current["items"] if i["style"].sku == body.sku), None)
    require(item, "Style unavailable.")
    require(body.review >= today(), "Review date is in the past.")
    choice = None
    if body.action in ("hold","markdown","reorder"):
        require(not item["missing"], "Complete the missing inputs before deciding.")
        require(not any(d["sku"] == body.sku and d["action"] in ("hold","markdown","reorder")
                        and not d["execution"] for d in current["history"]), "Resolve the prior decision first.")
        if body.action == "reorder":
            require(not any(d["sku"] == body.sku and d["action"] == "reorder" and d["execution"]
                            and d["execution"]["executed"] and d["execution"]["when"] >= item["style"].as_of.isoformat()
                            for d in current["history"]), "Upload a later snapshot reflecting the order first.")
            order, s = item["reorder"], item["style"]
            require(order and s.minimum <= body.value <= order["units"] and body.value % s.pack == 0,
                    "Check budget, pack size and minimum order.")
            choice = dict(units=body.value, spend=s.cost*body.value)
        else:
            require((body.action == "hold") == (body.value == 0), "Choose a valid price step.")
            choice = next((o for o in item["options"] if o["cut"] == body.value and not o["blocked"]), None)
            require(choice, "Price step is unavailable.")
    return save(ctx, "decision", dict(body.model_dump(), evidence=item, plan=current["plan"],
                                      plan_version=current["plan_version"], choice=choice))


def prior(ctx, number):
    result = next((i for i in ctx[2]["history"] if i["id"] == number), None)
    if not result:
        raise HTTPException(404, "Unknown decision.")
    return result


@router.post("/{mode}/execute/{number}")
def execute(number: int, body: Execute, ctx=Depends(context)):
    check(ctx, body)
    d = prior(ctx, number)
    require(not d["execution"] and d["choice"], "This decision cannot be executed.")
    require(date.fromisoformat(d["stamp"][:10]) <= body.when <= today(), "Check execution date.")
    if body.executed:
        require(body.when <= date.fromisoformat(d["review"]), "Execution after review. Cancel and revise.")
        if d["action"] == "reorder":
            require(body.units == d["value"], "Record the approved units or cancel and revise.")
        else:
            require(body.actual_price == D(str(d["choice"]["price"])), "Record the approved price or cancel and revise.")
    return save(ctx, "execution", dict(body.model_dump(), id=number))


@router.post("/{mode}/outcome/{number}")
def outcome(number: int, body: Outcome, ctx=Depends(context)):
    check(ctx, body)
    d = prior(ctx, number)
    require(d["execution"] and d["execution"]["executed"] and not d["outcome"], "Execution required or already reviewed.")
    start, end = date.fromisoformat(d["execution"]["when"]), date.fromisoformat(d["review"])
    require(start <= end <= today(), "Review window is incomplete or predates execution.")
    style = d["evidence"]["style"]
    baseline = D(style["pace"])*((end-start).days+1)/7
    return save(ctx, "outcome", dict(body.model_dump(), id=number,
        baseline_units=round(baseline, 2), unit_variance=round(body.net_units-baseline, 2),
        gross_profit=body.revenue-D(style["cost"])*body.net_units))
