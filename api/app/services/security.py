"""
Password hashing, JWT creation/verification, and the dependency
that protects routes needing a logged-in user.
"""

import secrets
import hashlib
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Header, HTTPException

from app.config import settings
from app.db import get_db

JWT_SECRET = settings.jwt_secret
JWT_ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_HOURS = 24
REFRESH_TOKEN_EXPIRE_DAYS = 30


# ============================================================
# Passwords
# ============================================================
def hash_password(plain_password: str) -> str:
    return bcrypt.hashpw(plain_password.encode(), bcrypt.gensalt()).decode()


def verify_password(plain_password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(plain_password.encode(), password_hash.encode())


# ============================================================
# Access tokens (JWT — short-lived, sent on every request)
# ============================================================
def create_access_token(user_id: int) -> str:
    payload = {
        "sub": str(user_id),
        "exp": datetime.now(timezone.utc) + timedelta(hours=ACCESS_TOKEN_EXPIRE_HOURS),
        "iat": datetime.now(timezone.utc),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> int:
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        return int(payload["sub"])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Access token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid access token")


# ============================================================
# Refresh tokens (random string — stored hashed in DB so you can
# revoke them on logout, unlike a stateless JWT)
# ============================================================
def create_refresh_token(user_id: int) -> str:
    raw_token = secrets.token_urlsafe(48)
    token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
    expires_at = datetime.now(timezone.utc) + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS)

    with get_db() as cur:
        cur.execute(
            "INSERT INTO refresh_tokens (user_id, token_hash, expires_at) VALUES (%s, %s, %s)",
            (user_id, token_hash, expires_at.strftime("%Y-%m-%d %H:%M:%S")),
        )
    return raw_token


def verify_refresh_token(raw_token: str) -> int:
    token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
    with get_db() as cur:
        cur.execute(
            """
            SELECT user_id FROM refresh_tokens
            WHERE token_hash = %s AND revoked_at IS NULL AND expires_at > NOW()
            """,
            (token_hash,),
        )
        row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=401, detail="Invalid or expired refresh token")
    return row["user_id"]


def revoke_refresh_token(raw_token: str) -> None:
    token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
    with get_db() as cur:
        cur.execute(
            "UPDATE refresh_tokens SET revoked_at = NOW() WHERE token_hash = %s",
            (token_hash,),
        )


# ============================================================
# Dependency: protects any route that needs a logged-in user.
# Usage: def my_route(user_id: int = Depends(get_current_user_id)):
# ============================================================
def get_current_user_id(authorization: str = Header(None)) -> int:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or malformed Authorization header")
    token = authorization.removeprefix("Bearer ").strip()
    return decode_access_token(token)
