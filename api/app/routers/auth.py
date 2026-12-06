"""
Auth & user routes. Every login method ends the same way: call
find_or_create_user(), then issue_tokens(). That's the payoff of the
auth_identities design — signup, Google, Facebook, and phone all
share the exact same "get me a user_id and hand back tokens" ending.
"""

import pymysql
from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel, EmailStr, Field

from app.config import settings
from app.db import get_db
from app.services.security import (
    hash_password, verify_password,
    create_access_token, create_refresh_token,
    verify_refresh_token, revoke_refresh_token,
    get_current_user_id,
)
from app.services.identity import EmailAlreadyRegistered, find_or_create_user
from app.services.google_auth import verify_google_token
from app.services.facebook_auth import verify_facebook_token
from app.services.otp import send_otp, verify_otp

router = APIRouter(tags=["auth"])


# ============================================================
# Request/response shapes
# ============================================================
class SignupRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)
    name: str = Field(min_length=1, max_length=150)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class GoogleLoginRequest(BaseModel):
    id_token: str


class FacebookLoginRequest(BaseModel):
    access_token: str


class SendOtpRequest(BaseModel):
    phone: str


class VerifyOtpRequest(BaseModel):
    phone: str
    otp: str


class RefreshRequest(BaseModel):
    refresh_token: str


class LogoutRequest(BaseModel):
    refresh_token: str


class UpdateUserRequest(BaseModel):
    name: str | None = None
    phone: str | None = None


def issue_tokens(user_id: int) -> dict:
    return {
        "access_token": create_access_token(user_id),
        "refresh_token": create_refresh_token(user_id),
        "token_type": "bearer",
    }


def user_to_dict(row: dict) -> dict:
    return {
        "id": row["id"],
        "email": row["email"],
        "name": row["name"],
        "phone": row["phone"],
        "avatar_url": row["avatar_url"],
        "created_at": row["created_at"],
    }


# ============================================================
# GET /auth/config  (public settings the website needs for sign-in)
# ============================================================
@router.get("/auth/config")
def auth_config():
    # The Google client ID is public by design (it appears in every Google
    # sign-in page). Serving it here means it is set in one place: Render.
    return {
        "google_client_id": settings.google_client_id or None,
        "facebook_app_id": settings.facebook_app_id or None,
    }


# ============================================================
# POST /auth/signup  (email + password)
# ============================================================
@router.post("/auth/signup")
def signup(body: SignupRequest):
    if len(body.password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")

    try:
        user_id = find_or_create_user(
            provider="email",
            provider_user_id=body.email,
            email=body.email,
            name=body.name,
            credential_hash=hash_password(body.password),
            link_by_email=False,
        )
    except (pymysql.err.IntegrityError, EmailAlreadyRegistered):
        raise HTTPException(status_code=409, detail="An account with this email already exists")

    return issue_tokens(user_id)


# ============================================================
# POST /auth/login  (email + password)
# ============================================================
@router.post("/auth/login")
def login(body: LoginRequest):
    with get_db() as cur:
        cur.execute(
            "SELECT user_id, credential_hash FROM auth_identities WHERE provider = 'email' AND provider_user_id = %s",
            (body.email,),
        )
        row = cur.fetchone()

    # Same error whether the email doesn't exist or the password is wrong —
    # don't give attackers a way to tell which one it was.
    if not row or not row["credential_hash"] or not verify_password(body.password, row["credential_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email or password")

    return issue_tokens(row["user_id"])


# ============================================================
# POST /auth/google
# Frontend flow: Google Sign-In SDK (web or Flutter) returns an
# id_token to your app — send that token here as-is.
# ============================================================
@router.post("/auth/google")
def login_with_google(body: GoogleLoginRequest):
    info = verify_google_token(body.id_token)
    user_id = find_or_create_user(
        provider="google",
        provider_user_id=info["provider_user_id"],
        email=info["email"],
        name=info["name"],
        avatar_url=info["avatar_url"],
    )
    return issue_tokens(user_id)


# ============================================================
# POST /auth/facebook
# ============================================================
@router.post("/auth/facebook")
def login_with_facebook(body: FacebookLoginRequest):
    info = verify_facebook_token(body.access_token)
    user_id = find_or_create_user(
        provider="facebook",
        provider_user_id=info["provider_user_id"],
        email=info["email"],
        name=info["name"],
        avatar_url=info["avatar_url"],
    )
    return issue_tokens(user_id)


# ============================================================
# POST /auth/phone/otp/send
# ============================================================
@router.post("/auth/phone/otp/send")
def phone_send_otp(body: SendOtpRequest):
    send_otp(body.phone)
    return {"status": "sent"}


# ============================================================
# POST /auth/phone/otp/verify
# ============================================================
@router.post("/auth/phone/otp/verify")
def phone_verify_otp(body: VerifyOtpRequest):
    verify_otp(body.phone, body.otp)  # raises 400/401/429 on failure

    user_id = find_or_create_user(provider="phone", provider_user_id=body.phone)

    # Backfill the phone number onto the profile if it's not set yet
    with get_db() as cur:
        cur.execute(
            "UPDATE users SET phone = %s WHERE id = %s AND phone IS NULL",
            (body.phone, user_id),
        )

    return issue_tokens(user_id)


# ============================================================
# POST /auth/refresh
# ============================================================
@router.post("/auth/refresh")
def refresh(body: RefreshRequest):
    user_id = verify_refresh_token(body.refresh_token)
    revoke_refresh_token(body.refresh_token)  # rotate on every use
    return issue_tokens(user_id)


# ============================================================
# POST /auth/logout
# ============================================================
@router.post("/auth/logout")
def logout(body: LogoutRequest):
    revoke_refresh_token(body.refresh_token)
    return {"status": "logged out"}


# ============================================================
# GET /users/me
# ============================================================
@router.get("/users/me")
def get_me(user_id: int = Depends(get_current_user_id)):
    with get_db() as cur:
        cur.execute(
            "SELECT id, email, name, phone, avatar_url, created_at FROM users WHERE id = %s",
            (user_id,),
        )
        row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="User not found")
    return user_to_dict(row)


# ============================================================
# PATCH /users/me
# ============================================================
@router.patch("/users/me")
def update_me(body: UpdateUserRequest, user_id: int = Depends(get_current_user_id)):
    updates, params = [], {}
    if body.name is not None:
        updates.append("name = %(name)s")
        params["name"] = body.name
    if body.phone is not None:
        updates.append("phone = %(phone)s")
        params["phone"] = body.phone

    if not updates:
        raise HTTPException(status_code=400, detail="Nothing to update")

    params["user_id"] = user_id
    with get_db() as cur:
        cur.execute(f"UPDATE users SET {', '.join(updates)} WHERE id = %(user_id)s", params)
        cur.execute(
            "SELECT id, email, name, phone, avatar_url, created_at FROM users WHERE id = %(user_id)s",
            params,
        )
        row = cur.fetchone()

    return user_to_dict(row)
