"""Plans, usage limits and Stripe subscriptions.

plans.json defines the plans, from smallest to largest. null means unlimited, and a plan
with a price_env is sold through Stripe. Everything except upgrading works without Stripe.
"""

import json
import os
from pathlib import Path
from typing import Literal

import stripe
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from auth import Profile, allowed_origins, current_user
from db import SessionLocal, get_db
from models import Tenant, User, Watchlist, WatchlistSource

router = APIRouter(prefix="/billing")
PLANS: dict[str, dict] = json.loads((Path(__file__).parent / "plans.json").read_text())
# past_due keeps access while Stripe retries the payment.
ENTITLED = ("active", "trialing", "past_due")
Resource = Literal["sources", "members"]


# ---------- limits ----------

def usage(db: Session, tenant_id: int) -> dict[Resource, int]:
    return {
        "sources": db.scalar(select(func.count(WatchlistSource.source_id.distinct()))
                             .join(Watchlist, Watchlist.id == WatchlistSource.watchlist_id)
                             .where(Watchlist.tenant_id == tenant_id, Watchlist.active)),
        "members": db.scalar(select(func.count(User.id)).where(User.tenant_id == tenant_id)),
    }


def lock_tenant(db: Session, tenant_id: int) -> Tenant:
    """Serialize changes that count towards a limit."""
    return db.get(Tenant, tenant_id, with_for_update=True, populate_existing=True)


def enforce_limit(db: Session, tenant: Tenant, resource: Resource, before: int):
    """Call after flushing a change and before committing it, holding lock_tenant().

    A tenant already over its limit, such as after a downgrade, can still reduce its usage.
    """
    check_limit(tenant, resource, before, usage(db, tenant.id)[resource])


def check_limit(tenant: Tenant, resource: Resource, before: int, now: int):
    plan = PLANS[tenant.plan]
    limit = plan[f"max_{resource}"]
    if limit is None or now <= limit or now <= before:
        return
    ids = list(PLANS)
    larger = PLANS[ids[ids.index(tenant.plan) + 1]]["name"]
    noun = "sources" if resource == "sources" else "team members"
    raise HTTPException(402, f"Your {plan['name']} plan includes {limit} {noun}. "
                             f"Upgrade to {larger} to add more {noun}.")


# ---------- Stripe ----------

def stripe_client() -> stripe.StripeClient | None:
    key = os.getenv("STRIPE_SECRET_KEY")
    return stripe.StripeClient(key, max_network_retries=1,
                               http_client=stripe.RequestsClient(timeout=10)) if key else None


def require_stripe() -> stripe.StripeClient:
    client = stripe_client()
    if client is None:
        raise HTTPException(503, "Online billing is not available yet.")
    return client


def ensure_customer(client: stripe.StripeClient, tenant: Tenant, email: str):
    if not tenant.stripe_customer_id:
        tenant.stripe_customer_id = client.v1.customers.create({
            "email": email, "name": tenant.company or email, "metadata": {"tenant_id": str(tenant.id)}}).id


def register_customer(tenant_id: int, email: str):
    """Runs after signup. Checkout creates the customer if this fails or Stripe is added later."""
    client = stripe_client()
    if client is None:
        return
    try:
        with SessionLocal(tenant_id=tenant_id) as db:
            ensure_customer(client, lock_tenant(db, tenant_id), email)
            db.commit()
    except stripe.StripeError as exc:
        print(f"WARNING: Stripe customer not created for tenant {tenant_id}: {type(exc).__name__}")


def sync_plan(client: stripe.StripeClient, tenant: Tenant):
    """Set the plan from the customer's current subscriptions, so event order does not matter."""
    if tenant.plan != "free" and "price_env" not in PLANS[tenant.plan]:
        return  # assigned by an operator, not bought through Stripe
    prices = {os.getenv(p["price_env"]): plan for plan, p in PLANS.items() if "price_env" in p}
    current = "free"
    for item in client.v1.subscriptions.list(
            {"customer": tenant.stripe_customer_id, "limit": 100}).auto_paging_iter():
        subscription = item.to_dict()
        if subscription["status"] not in ENTITLED:
            continue
        # The metadata keeps existing subscribers on their plan when the configured price changes.
        plan = next((prices[i["price"]["id"]] for i in subscription["items"]["data"]
                     if i["price"]["id"] in prices), subscription["metadata"].get("plan"))
        if plan in PLANS:
            current = plan
    tenant.plan = current


# ---------- endpoints ----------

@router.get("/status")
def status(user: Profile = Depends(current_user), db: Session = Depends(get_db)):
    tenant = db.get(Tenant, user.tenant_id)
    plan = PLANS[tenant.plan]
    configured = stripe_client() is not None
    return {
        "plan": {"id": tenant.plan, **{k: v for k, v in plan.items() if k != "price_env"}},
        "usage": usage(db, tenant.id),
        "can_upgrade": configured and tenant.plan == "free" and bool(os.getenv(PLANS["pro"]["price_env"])),
        "can_manage": configured and "price_env" in plan and bool(tenant.stripe_customer_id),
    }


def billing_page(request: Request) -> str:
    origins = allowed_origins()
    origin = request.headers.get("origin")
    if origin not in origins:
        if not origins:
            raise HTTPException(503, "Online billing is not available yet.")
        origin = origins[0]
    return f"{origin}/settings/billing"


@router.post("/checkout")
def checkout(user: Profile = Depends(current_user), db: Session = Depends(get_db),
             client: stripe.StripeClient = Depends(require_stripe), page: str = Depends(billing_page)):
    price = os.getenv(PLANS["pro"]["price_env"])
    if not price:
        raise HTTPException(503, "Online billing is not available yet.")
    tenant = lock_tenant(db, user.tenant_id)
    try:
        ensure_customer(client, tenant, user.email)
        sync_plan(client, tenant)  # a webhook may be late; never sell a second subscription
        db.commit()
        if tenant.plan != "free":
            raise HTTPException(409, f"You are already on the {PLANS[tenant.plan]['name']} plan.")
        session = client.v1.checkout.sessions.create({
            "mode": "subscription", "customer": tenant.stripe_customer_id,
            "line_items": [{"price": price, "quantity": 1}],
            "subscription_data": {"metadata": {"tenant_id": str(tenant.id), "plan": "pro"}},
            "success_url": f"{page}?checkout=success", "cancel_url": page,
        })
    except stripe.StripeError as exc:
        print(f"ERROR: Stripe checkout failed: {type(exc).__name__}: {exc}")
        raise HTTPException(503, "Checkout is unavailable. Please try again.") from None
    return {"url": session.url}


@router.post("/portal")
def portal(user: Profile = Depends(current_user), db: Session = Depends(get_db),
           client: stripe.StripeClient = Depends(require_stripe), page: str = Depends(billing_page)):
    customer = db.get(Tenant, user.tenant_id).stripe_customer_id
    if not customer:
        raise HTTPException(409, "You don’t have a subscription to manage.")
    try:
        session = client.v1.billing_portal.sessions.create({"customer": customer, "return_url": page})
    except stripe.StripeError as exc:
        print(f"ERROR: Stripe portal failed: {type(exc).__name__}: {exc}")
        raise HTTPException(503, "The billing portal is unavailable. Please try again.") from None
    return {"url": session.url}


async def raw_body(request: Request) -> bytes:
    return await request.body()  # the signature covers the exact bytes


@router.post("/webhook")
def webhook(request: Request, payload: bytes = Depends(raw_body),
            client: stripe.StripeClient = Depends(require_stripe)):
    secret = os.getenv("STRIPE_WEBHOOK_SECRET")
    if not secret:
        raise HTTPException(503, "Webhook is not configured")
    try:
        stripe.WebhookSignature.verify_header(
            payload.decode(), request.headers.get("stripe-signature"), secret, stripe.Webhook.DEFAULT_TOLERANCE)
        event = json.loads(payload)
    except (ValueError, stripe.SignatureVerificationError):
        raise HTTPException(400, "Invalid webhook") from None
    if not event["type"].startswith("customer.subscription."):
        return {"received": True}
    subscription = event["data"]["object"]
    try:
        # Subscriptions created in the Stripe dashboard only have the customer's metadata.
        tenant_id = subscription["metadata"].get("tenant_id")
        if not tenant_id:
            customer = client.v1.customers.retrieve(subscription["customer"]).to_dict()
            tenant_id = customer.get("metadata", {}).get("tenant_id", "")
        if tenant_id.isdecimal():
            with SessionLocal(tenant_id=int(tenant_id)) as db:
                tenant = lock_tenant(db, int(tenant_id))
                # Another environment may share the Stripe account and reuse tenant IDs.
                if tenant and tenant.stripe_customer_id == subscription["customer"]:
                    sync_plan(client, tenant)
                    db.commit()
    except stripe.StripeError as exc:
        print(f"ERROR: Stripe webhook failed: {type(exc).__name__}: {exc}")
        raise HTTPException(503, "Stripe is unavailable") from None  # Stripe retries the event
    return {"received": True}
