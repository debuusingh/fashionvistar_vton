"""
Phone OTP flow. Generates a 6-digit code, stores only its hash
(never the plain code) with a 10-minute expiry, and rate-limits
verification attempts.

NOTE: This does NOT actually send an SMS yet — that needs a real
provider (Twilio, MSG91, etc.), which costs money per message and
needs its own account setup. For now the OTP is printed to your
server logs so you can test the full flow end-to-end before wiring
up a paid SMS provider. Search for "TODO: send SMS" below.
"""

import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from app.config import settings
from app.db import get_db

logger = logging.getLogger(__name__)

OTP_EXPIRE_MINUTES = 10
MAX_ATTEMPTS = 5


def _hash_otp(otp: str) -> str:
    return hashlib.sha256(otp.encode()).hexdigest()


def send_otp(phone: str) -> None:
    otp = f"{secrets.randbelow(1_000_000):06d}"
    expires_at = (datetime.now(timezone.utc) + timedelta(minutes=OTP_EXPIRE_MINUTES)).strftime("%Y-%m-%d %H:%M:%S")

    with get_db() as cur:
        cur.execute(
            "INSERT INTO otp_verifications (phone, otp_hash, purpose, expires_at) VALUES (%s, %s, %s, %s)",
            (phone, _hash_otp(otp), "login_or_signup", expires_at),
        )

    # TODO: send SMS via Twilio/MSG91/etc. Example (Twilio):
    #   client.messages.create(to=phone, from_=YOUR_NUMBER, body=f"Your FashionVistar code: {otp}")
    if settings.is_production:
        # Never log codes in production; fail loudly until an SMS provider is wired up.
        raise HTTPException(status_code=503, detail="SMS login is not available yet")
    logger.warning("[DEV ONLY] OTP for %s: %s", phone, otp)


def verify_otp(phone: str, otp: str) -> None:
    with get_db() as cur:
        cur.execute(
            """
            SELECT id, otp_hash, attempts FROM otp_verifications
            WHERE phone = %s AND verified_at IS NULL AND expires_at > NOW()
            ORDER BY created_at DESC LIMIT 1
            """,
            (phone,),
        )
        row = cur.fetchone()

        if not row:
            raise HTTPException(status_code=400, detail="No active OTP for this number — request a new one")
        if row["attempts"] >= MAX_ATTEMPTS:
            raise HTTPException(status_code=429, detail="Too many attempts — request a new OTP")

        if row["otp_hash"] != _hash_otp(otp):
            cur.execute("UPDATE otp_verifications SET attempts = attempts + 1 WHERE id = %s", (row["id"],))
            raise HTTPException(status_code=401, detail="Incorrect OTP")

        cur.execute("UPDATE otp_verifications SET verified_at = NOW() WHERE id = %s", (row["id"],))
