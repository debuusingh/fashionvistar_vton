"""
The core multi-provider logic. Every login method (email, Google,
Facebook, phone) funnels through find_or_create_user() so there's
one place that decides: is this a returning user, a new signup, or
someone linking a second login method to an account they already have?
"""

from app.db import get_db


class EmailAlreadyRegistered(Exception):
    pass


def find_or_create_user(
    provider: str,
    provider_user_id: str,
    email: str | None = None,
    name: str | None = None,
    avatar_url: str | None = None,
    credential_hash: str | None = None,
    link_by_email: bool = True,
) -> int:
    """
    link_by_email=False (used by email signup) means "this must be a brand
    new account": it fails if the identity or the email already exists.
    link_by_email=True lets a verified email from Google/Facebook attach the
    new login to an existing account. Email+password signup passes False:
    otherwise anyone could add a password to someone else's Google account
    just by signing up with their email address.
    """
    with get_db() as cur:
        # 1. Exact match on this identity — a returning user via this exact method.
        cur.execute(
            "SELECT user_id FROM auth_identities WHERE provider = %s AND provider_user_id = %s",
            (provider, provider_user_id),
        )
        row = cur.fetchone()
        if row:
            if not link_by_email:
                # Signup must never log someone into an existing account.
                raise EmailAlreadyRegistered(email)
            return row["user_id"]

        # 2. No identity yet. If we have an email (Google/Facebook always give one,
        #    phone signup won't), check if a user already exists with that email —
        #    if so, link this new login method to their EXISTING account instead
        #    of creating a duplicate. This is what lets someone sign up with email,
        #    then later use "Sign in with Google" using the same email, and land
        #    on the same account rather than two separate ones.
        user_id = None
        if email:
            cur.execute("SELECT id FROM users WHERE email = %s", (email,))
            existing = cur.fetchone()
            if existing:
                if not link_by_email:
                    raise EmailAlreadyRegistered(email)
                user_id = existing["id"]

        # 3. Genuinely new person — create the user profile.
        if not user_id:
            cur.execute(
                "INSERT INTO users (name, email, avatar_url) VALUES (%s, %s, %s)",
                (name, email, avatar_url),
            )
            user_id = cur.lastrowid

        # 4. Link this login method to the user (new or existing).
        cur.execute(
            """
            INSERT INTO auth_identities (user_id, provider, provider_user_id, credential_hash)
            VALUES (%s, %s, %s, %s)
            """,
            (user_id, provider, provider_user_id, credential_hash),
        )

        return user_id
