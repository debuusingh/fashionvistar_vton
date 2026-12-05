"""
Verifies the Google ID token your frontend gets from Google Sign-In
(web: Google Identity Services JS SDK; mobile: google_sign_in package
for Flutter). The frontend does the actual Google login UI — your
backend's only job is to verify the token Google issued is genuine.
"""

from fastapi import HTTPException
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token

from app.config import settings

GOOGLE_CLIENT_ID = settings.google_client_id


def verify_google_token(token: str) -> dict:
    if not GOOGLE_CLIENT_ID:
        raise HTTPException(status_code=500, detail="GOOGLE_CLIENT_ID not configured on server")
    try:
        info = id_token.verify_oauth2_token(token, google_requests.Request(), GOOGLE_CLIENT_ID)
    except ValueError:
        raise HTTPException(status_code=401, detail="Invalid Google token")

    return {
        "provider_user_id": info["sub"],       # Google's stable unique user ID
        # Only trust the email for account linking if Google verified it.
        "email": info.get("email") if info.get("email_verified") else None,
        "name": info.get("name"),
        "avatar_url": info.get("picture"),
    }
