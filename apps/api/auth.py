"""Bearer sessions. Only login returns a credential, via the Authorization header."""

import os
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr, field_validator
from sqlalchemy import select, text
from sqlalchemy.orm import undefer
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool
from starlette._utils import get_route_path

from db import SessionLocal, engine, tenant_context
from models import Tenant, User

router = APIRouter(prefix="/auth")
PUBLIC = {("GET", "/store/callback"), ("GET", "/health"), ("GET", "/docs"), ("GET", "/openapi.json"),
          ("GET", "/digest/unsubscribe"), ("POST", "/digest/unsubscribe"),
          ("POST", "/auth/login"), ("POST", "/auth/register"), ("POST", "/team/accept"),
          ("POST", "/billing/webhook")}  # verifies the Stripe signature
DUMMY_HASH = bcrypt.hashpw(os.urandom(32), bcrypt.gensalt())


def allowed_origins() -> list[str]:
    return [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "http://localhost:3000").split(",")
            if o.strip() and "*" not in o]


class PasswordIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: SecretStr

    @field_validator("password")
    @classmethod
    def validate_password(cls, value):
        raw = value.get_secret_value()
        if len(raw.strip()) < 12 or len(raw.encode()) > 72:
            raise ValueError("Password must have at least 12 non-padding characters and at most 72 bytes")
        return value


class Credentials(PasswordIn):
    email: EmailStr

    @field_validator("email")
    @classmethod
    def normalize(cls, value):
        return value.lower()


class Registration(Credentials):
    company: str = Field(default="", max_length=120)


class Profile(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    tenant_id: int
    email: str
    name: str
    role: str


def signing_key():
    key = os.getenv("JWT_SECRET", "")
    if len(key.encode()) < 32:
        raise HTTPException(503, "Authentication unavailable")
    return key


def authenticate(header: str) -> Profile:
    scheme, _, token = header.partition(" ")
    if scheme.lower() == "bearer":
        try:
            claims = jwt.decode(token, signing_key(), algorithms=["HS256"],
                                options={"require": ["sub", "exp", "iat", "tenant_id"]})
            with SessionLocal(tenant_id=claims["tenant_id"]) as db:
                user = db.get(User, int(claims["sub"]), options=[undefer(User.password_hash)])
                if user and user.password_hash and user.role in ("admin", "member", "viewer"):
                    return Profile.model_validate(user)
        except (jwt.InvalidTokenError, TypeError, ValueError):
            pass
    raise HTTPException(401, "Invalid or missing session", headers={"WWW-Authenticate": "Bearer"})


def is_operator(user: Profile) -> bool:
    """Signups administer their own team. Shared market data takes an admin of the operator's tenant."""
    return user.role == "admin" and str(user.tenant_id) == os.getenv("OPERATOR_TENANT_ID")


async def require_session(request: Request, call_next):
    path = get_route_path(request.scope)
    if (request.method, path) in PUBLIC:
        return await call_next(request)
    try:
        user = await run_in_threadpool(authenticate, request.headers.get("authorization", ""))
    except HTTPException as exc:
        return JSONResponse({"detail": exc.detail}, exc.status_code, headers=exc.headers)
    operator_only = path.startswith(("/admin/", "/discovery/")) or path.rstrip("/") in (
        "/admin", "/health/db", "/health/freshness", "/sources/health")
    if ((operator_only and not is_operator(user))
            or (request.method not in ("GET", "HEAD") and user.role == "viewer")):
        return JSONResponse({"detail": "Insufficient permissions"}, 403)
    request.state.user = user
    scope = tenant_context.set(user.tenant_id)
    try:
        return await call_next(request)
    finally:
        tenant_context.reset(scope)


def current_user(request: Request) -> Profile:
    return request.state.user


def current_tenant(user: Profile = Depends(current_user)) -> int:
    return user.tenant_id


def require_admin(user: Profile = Depends(current_user)) -> Profile:
    if user.role != "admin":
        raise HTTPException(403, "Only team admins can do this.")
    return user


async def validation_error(request: Request, exc: RequestValidationError):
    # FastAPI includes raw input (including passwords) in default validation errors.
    return JSONResponse({"detail": [{"loc": e["loc"], "type": e["type"]}
                                    for e in exc.errors()]}, 422)


@router.post("/register", status_code=201)
def register(body: Registration, tasks: BackgroundTasks) -> Profile:
    from billing import register_customer  # billing imports this module

    signing_key()
    hashed = bcrypt.hashpw(body.password.get_secret_value().encode(), bcrypt.gensalt()).decode()
    # Reserve the tenant ID before INSERT so even the initial write satisfies RLS.
    with engine.begin() as conn:
        if conn.dialect.name == "postgresql":
            tid = conn.scalar(text("SELECT nextval(pg_get_serial_sequence('tenants','id'))"))
            conn.execute(text("SELECT set_config('app.tenant_id', :id, true)"), {"id": str(tid)})
            conn.execute(Tenant.__table__.insert().values(id=tid, company=body.company.strip()))
        else:
            tid = conn.execute(Tenant.__table__.insert().values(
                company=body.company.strip())).inserted_primary_key[0]
        values = dict(tenant_id=tid, email=body.email, name=body.email.split("@")[0][:120],
                      role="admin")
        try:
            uid = conn.execute(User.__table__.insert().values(**values, password_hash=hashed)
                               ).inserted_primary_key[0]
        except IntegrityError:
            raise HTTPException(409, "Email unavailable") from None
        tasks.add_task(register_customer, tid, body.email)
        return Profile(id=uid, **values)


@router.post("/login")
def login(body: Credentials, response: Response) -> Profile:
    key = signing_key()
    with engine.begin() as conn:
        if conn.dialect.name == "postgresql":
            conn.execute(text("SELECT set_config('app.login_email', :email, true)"), {"email": body.email})
        row = conn.execute(select(User.__table__).where(User.email == body.email)).mappings().first()
    valid = bcrypt.checkpw(body.password.get_secret_value().encode(),
                           row["password_hash"].encode() if row and row["password_hash"] else DUMMY_HASH)
    if not valid or not row or not row["password_hash"]:
        raise HTTPException(401, "Invalid credentials")
    now = datetime.now(timezone.utc)
    token = jwt.encode({"sub": str(row["id"]), "tenant_id": row["tenant_id"],
                        "iat": now, "exp": now + timedelta(days=7)}, key, algorithm="HS256")
    response.headers["Authorization"] = f"Bearer {token}"
    response.headers["Cache-Control"] = "no-store"
    return Profile.model_validate(row)


@router.get("/me")
def me(user: Profile = Depends(current_user)):
    return {**user.model_dump(), "operator": is_operator(user)}
