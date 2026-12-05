"""
Verifies the Facebook access token your frontend gets from the
Facebook Login SDK.

Two checks, both required:
1. debug_token (signed with our app secret) proves the token was issued
   for OUR Facebook app. Without it, a token any other app obtained for a
   user could be replayed here to log in as them.
2. /me returns who the token belongs to.
"""

import requests
from fastapi import HTTPException

from app.config import settings

GRAPH = "https://graph.facebook.com"


def verify_facebook_token(access_token: str) -> dict:
    app_id, app_secret = settings.facebook_app_id, settings.facebook_app_secret
    if not app_id or not app_secret:
        raise HTTPException(status_code=500, detail="Facebook login is not configured on server")

    try:
        debug = requests.get(
            f"{GRAPH}/debug_token",
            params={"input_token": access_token, "access_token": f"{app_id}|{app_secret}"},
            timeout=10,
        )
        info = debug.json().get("data", {}) if debug.status_code == 200 else {}
        if not info.get("is_valid") or str(info.get("app_id")) != str(app_id):
            raise HTTPException(status_code=401, detail="Invalid Facebook token")

        resp = requests.get(
            f"{GRAPH}/me",
            params={"fields": "id,name,email,picture", "access_token": access_token},
            timeout=10,
        )
    except requests.RequestException:
        raise HTTPException(status_code=502, detail="Could not reach Facebook")

    if resp.status_code != 200:
        raise HTTPException(status_code=401, detail="Invalid Facebook token")

    data = resp.json()
    if str(data.get("id")) != str(info.get("user_id")):
        raise HTTPException(status_code=401, detail="Invalid Facebook token")
    return {
        "provider_user_id": data["id"],
        "email": data.get("email"),  # Facebook only returns confirmed emails, or none
        "name": data.get("name"),
        "avatar_url": data.get("picture", {}).get("data", {}).get("url"),
    }
