"""Team management. An invited user has no password until they accept the emailed link."""

import os
from datetime import datetime, timedelta, timezone
from html import escape
from typing import Literal

import bcrypt
import jwt
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import auth
import digest_email
from db import SessionLocal, get_db
from models import Collection, Preference, Tenant, User

router = APIRouter(prefix="/team")
MAX_MEMBERS = 10
INVITE_DAYS = 7


class Invite(BaseModel):
    email: EmailStr
    name: str = Field(default="", max_length=120)


class Acceptance(auth.PasswordIn):
    token: str


class RoleIn(BaseModel):
    role: Literal["admin", "member", "viewer"]


def _send_invite(tenant_id: int, user_id: int, email: str, inviter: str, company: str) -> bool:
    try:
        token = jwt.encode({"aud": "invite", "tid": tenant_id, "uid": user_id, "email": email,
                            "exp": datetime.now(timezone.utc) + timedelta(days=INVITE_DAYS)},
                           auth.signing_key(), algorithm="HS256")
        # In the fragment, so the token never reaches server logs or Referer headers.
        link = f"{os.environ['PUBLIC_WEB_URL'].rstrip('/')}/invite#token={token}"
        team = f"{company} on Pendulum" if company else "their Pendulum team"
        digest_email.send_html(email, "You’re invited to Pendulum", (
            '<main style="max-width:600px;margin:auto;padding:28px;color:#242622;font:15px/1.6 Arial,sans-serif">'
            f"<strong>PENDULUM</strong><p>{escape(inviter)} invited you to join {escape(team)}.</p>"
            f'<p><a href="{escape(link)}">Accept the invitation</a></p>'
            f"<p>The link works for {INVITE_DAYS} days.</p></main>"))
        return True
    except (KeyError, ValueError, OSError) as exc:  # not configured, or delivery failed
        print(f"WARNING: invite email not sent: {type(exc).__name__}")
        return False


@router.get("")
def team(db: Session = Depends(get_db)):
    rows = db.execute(select(User.id, User.name, User.email, User.role,
                             User.password_hash.is_(None).label("pending")).order_by(User.id))
    return [dict(row) for row in rows.mappings()]


@router.post("/invite")
def invite(body: Invite, user: auth.Profile = Depends(auth.current_user), db: Session = Depends(get_db)):
    """Inviting someone who has not accepted yet sends the email again."""
    email = body.email.lower()
    tenant = db.get(Tenant, user.tenant_id, with_for_update=True)  # serialises the seat count
    member = db.scalar(select(User).filter_by(email=email))
    if member and member.password_hash:
        raise HTTPException(409, "This person is already on your team.")
    if not member:
        if db.scalar(select(func.count(User.id))) >= MAX_MEMBERS:
            raise HTTPException(400, f"Your team has reached its limit of {MAX_MEMBERS} members.")
        member = User(name=body.name.strip() or email.split("@")[0][:120], email=email, role="member")
        db.add(member)
        try:
            db.flush()
        except IntegrityError:  # emails are unique across tenants
            raise HTTPException(409, "This email already belongs to another Pendulum account.") from None
    user_id, company = member.id, tenant.company
    db.commit()
    return {"id": user_id, "email": email,
            "email_sent": _send_invite(user.tenant_id, user_id, email, user.email, company)}


@router.post("/accept")
def accept(body: Acceptance) -> auth.Profile:
    """Public. The signed link is the credential, and works once."""
    invalid = HTTPException(400, "This invitation has expired or was already used. Log in or ask for a new one.")
    try:
        claims = jwt.decode(body.token, auth.signing_key(), algorithms=["HS256"], audience="invite",
                            options={"require": ["exp", "tid", "uid", "email"]})
    except jwt.InvalidTokenError:
        raise invalid from None
    hashed = bcrypt.hashpw(body.password.get_secret_value().encode(), bcrypt.gensalt()).decode()
    with SessionLocal(tenant_id=claims["tid"]) as db:
        accepted = db.execute(update(User).where(
            User.id == claims["uid"], User.email == claims["email"], User.password_hash.is_(None),
        ).values(password_hash=hashed).execution_options(synchronize_session=False)).rowcount
        if not accepted:
            raise invalid
        db.commit()
        return auth.Profile.model_validate(db.get(User, claims["uid"]))


def _member(db: Session, tenant_id: int, user_id: int, *, stays_admin: bool) -> User:
    """Load a member for a change that must leave the team with an admin who can log in."""
    db.get(Tenant, tenant_id, with_for_update=True)  # two admins must not demote each other at once
    member = db.scalar(select(User).filter_by(id=user_id))
    if not member:
        raise HTTPException(404, "Team member not found.")
    if not stays_admin and not db.scalar(select(func.count(User.id)).where(
            User.role == "admin", User.password_hash.is_not(None), User.id != user_id)):
        raise HTTPException(409, "Your team needs at least one admin.")
    return member


@router.put("/{user_id}/role")
def change_role(user_id: int, body: RoleIn, admin: auth.Profile = Depends(auth.require_admin),
                db: Session = Depends(get_db)):
    member = _member(db, admin.tenant_id, user_id, stays_admin=body.role == "admin")
    member.role = body.role
    db.commit()
    return {"id": user_id, "role": body.role}


@router.delete("/{user_id}")
def remove(user_id: int, admin: auth.Profile = Depends(auth.require_admin), db: Session = Depends(get_db)):
    """The team keeps the member's collections; they pass to the admin who removed them."""
    member = _member(db, admin.tenant_id, user_id, stays_admin=False)
    if user_id == admin.id:
        raise HTTPException(409, "Ask another admin to remove you.")
    for collection in db.scalars(select(Collection)):
        if collection.owner_id == user_id:
            collection.owner_id = admin.id
        if user_id in (collection.shared_with or []):
            collection.shared_with = [uid for uid in collection.shared_with if uid != user_id]
    db.flush()
    db.execute(delete(Preference).where(Preference.user_id == user_id))
    db.delete(member)
    db.commit()
    return {"ok": True}
