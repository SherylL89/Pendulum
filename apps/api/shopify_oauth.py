"""Shopify authorization code grant. The browser carries only a short-lived installation intent."""
import hmac
import json
import os
import re
import secrets
from datetime import timezone
from urllib.parse import urlencode

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

import auth
from db import SessionLocal, get_db
from models import ConnectedStore, OwnSale, User

router = APIRouter(prefix="/store")
SCOPES = "read_products,read_orders,read_inventory"
COOKIE = "shopify_install"


def cipher():
    try:
        return Fernet(os.environ["ENCRYPTION_KEY"])
    except (KeyError, ValueError):
        raise HTTPException(503, "Store encryption is not configured.") from None


def domain(shop):
    shop = shop.strip().lower()
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.myshopify\.com", shop):
        raise HTTPException(400, "Enter your store’s myshopify.com domain.")
    return shop


def token_headers(store):
    return {"X-Shopify-Access-Token": cipher().decrypt(store.access_token_encrypted).decode()}


@router.get("/connect")
def connect(shop: str, as_json: bool = False, user: auth.Profile = Depends(auth.current_user),
            db: Session = Depends(get_db)):
    if user.role == "viewer":
        raise HTTPException(403, "Insufficient permissions")
    shop = domain(shop)
    if db.scalar(select(ConnectedStore)):
        raise HTTPException(409, "Disconnect your current store first.")
    if not all(os.getenv(k) for k in ("SHOPIFY_CLIENT_ID", "SHOPIFY_CLIENT_SECRET", "PUBLIC_API_URL")):
        raise HTTPException(503, "Shopify is not configured.")
    callback = os.environ["PUBLIC_API_URL"].rstrip("/") + "/store/callback"
    state = secrets.token_urlsafe(32)
    intent = cipher().encrypt(json.dumps([user.tenant_id, user.id, shop, state]).encode())
    query = urlencode(dict(client_id=os.environ["SHOPIFY_CLIENT_ID"], scope=SCOPES,
                           redirect_uri=callback, state=state))
    url = f"https://{shop}/admin/oauth/authorize?{query}"
    # Bearer-authenticated fetch cannot follow a cross-origin Shopify redirect.
    response = JSONResponse({"url": url}) if as_json else RedirectResponse(url, 302)
    response.headers["Cache-Control"] = "no-store"
    response.set_cookie(COOKIE, intent.decode(), max_age=600, httponly=True, samesite="lax",
                        secure=callback.startswith("https://"), path="/store/callback")
    return response


@router.get("/callback")
def callback(request: Request):
    invalid = HTTPException(400, "Invalid or expired Shopify authorization.")
    params = dict(request.query_params)
    if len(params) != len(request.query_params.multi_items()):
        raise invalid
    signature = params.pop("hmac", "")
    secret = os.getenv("SHOPIFY_CLIENT_SECRET")
    if not secret or not params.get("code"):
        raise invalid
    expected = hmac.digest(secret.encode(), urlencode(sorted(params.items())).encode(), "sha256").hex()
    if not hmac.compare_digest(signature.encode(), expected.encode()):
        raise invalid
    try:
        tid, uid, shop, state = json.loads(cipher().decrypt(request.cookies.get(COOKIE, "").encode(), ttl=600))
    except (InvalidToken, ValueError):
        raise invalid from None
    if shop != domain(params.get("shop", "")) or not secrets.compare_digest(state, params.get("state", "")):
        raise invalid
    with SessionLocal(tenant_id=tid) as db:
        user = db.get(User, uid)
        if not user or user.role == "viewer" or db.scalar(select(ConnectedStore)):
            raise invalid
        try:
            result = httpx.post(f"https://{shop}/admin/oauth/access_token", timeout=15, data={
                "client_id": os.environ["SHOPIFY_CLIENT_ID"], "client_secret": secret, "code": params["code"],
            }).raise_for_status().json()
            if not set(SCOPES.split(",")).issubset(result["scope"].split(",")):
                raise HTTPException(403, "Shopify did not grant the required permissions.")
            encrypted = cipher().encrypt(result["access_token"].encode())
        except (httpx.HTTPError, KeyError, ValueError):
            raise HTTPException(502, "Shopify authorization failed.") from None
        db.add(ConnectedStore(shop_domain=shop, access_token_encrypted=encrypted, scopes=result["scope"]))
        db.commit()
    web = os.getenv("ALLOWED_ORIGINS", "http://localhost:3000").split(",")[0].strip()
    response = RedirectResponse(web.rstrip("/") + "/settings/store", 303)
    response.delete_cookie(COOKIE, path="/store/callback")
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@router.get("/status")
def status(db: Session = Depends(get_db)):
    store = db.scalar(select(ConnectedStore))
    if not store:
        return {"connected": False}
    synced = store.last_synced_at
    if synced and not synced.tzinfo:  # SQLite drops the UTC offset
        synced = synced.replace(tzinfo=timezone.utc)
    return {"connected": True, "shop_domain": store.shop_domain, "status": store.status,
            "last_synced_at": synced}


@router.delete("/disconnect")
def disconnect(db: Session = Depends(get_db)):
    store = db.scalar(select(ConnectedStore).with_for_update())
    if store:
        try:
            response = httpx.delete(f"https://{domain(store.shop_domain)}/admin/api_permissions/current.json",
                                    headers=token_headers(store), timeout=15)
            if response.status_code != 401:  # already revoked
                response.raise_for_status()
        except (httpx.HTTPError, InvalidToken):
            raise HTTPException(502, "Could not revoke Shopify access. Please retry.") from None
        db.execute(delete(OwnSale).where(OwnSale.tenant_id == store.tenant_id))
        db.delete(store)
        db.commit()
    return {"connected": False}
