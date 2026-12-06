def _signup(client, email, password="correct-horse", name="Asha"):
    return client.post("/auth/signup", json={"email": email, "password": password, "name": name})


def test_signup_login_me_refresh_logout(client):
    r = _signup(client, "asha@example.com")
    assert r.status_code == 200
    tokens = r.json()

    me = client.get("/users/me", headers={"Authorization": f"Bearer {tokens['access_token']}"})
    assert me.json()["email"] == "asha@example.com"

    login = client.post("/auth/login", json={"email": "asha@example.com", "password": "correct-horse"})
    assert login.status_code == 200
    assert client.post("/auth/login", json={"email": "asha@example.com", "password": "wrong-pass"}).status_code == 401

    refreshed = client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert refreshed.status_code == 200
    # Refresh tokens rotate: the old one is now revoked.
    assert client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]}).status_code == 401

    new_refresh = refreshed.json()["refresh_token"]
    assert client.post("/auth/logout", json={"refresh_token": new_refresh}).status_code == 200
    assert client.post("/auth/refresh", json={"refresh_token": new_refresh}).status_code == 401


def test_signup_cannot_take_over_existing_account(client):
    assert _signup(client, "ravi@example.com").status_code == 200
    # Same email again with an attacker's password must not return tokens.
    r = _signup(client, "ravi@example.com", password="attacker-pass")
    assert r.status_code == 409
    assert "access_token" not in r.json()


def test_signup_cannot_attach_password_to_social_account(client, db_cursor):
    db_cursor.execute("INSERT INTO users (name, email) VALUES ('G User', 'guser@example.com')")
    db_cursor.execute(
        "INSERT INTO auth_identities (user_id, provider, provider_user_id) VALUES (%s, 'google', 'g-123')",
        (db_cursor.lastrowid,),
    )
    db_cursor.connection.commit()
    assert _signup(client, "guser@example.com").status_code == 409


def test_signup_validation(client):
    assert _signup(client, "short@example.com", password="short").status_code == 422
    assert _signup(client, "not-an-email").status_code == 422


def test_me_requires_token(client):
    assert client.get("/users/me").status_code == 401
    assert client.get("/users/me", headers={"Authorization": "Bearer junk"}).status_code == 401


def test_affiliate_redirect_logs_click(client, db_cursor):
    db_cursor.execute(
        "INSERT INTO products_link (product_id, affiliated_link) VALUES ('37014679', 'https://example.com/aff')"
    )
    db_cursor.connection.commit()

    product = client.get("/products/37014679").json()
    assert product["affiliate_redirect_url"] == "/affiliate/redirect/37014679"

    r = client.get("/affiliate/redirect/37014679", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "https://example.com/aff"
    db_cursor.execute("SELECT COUNT(*) AS n FROM product_clicks WHERE product_id = '37014679'")
    assert db_cursor.fetchone()["n"] == 1

    assert client.get("/affiliate/redirect/FV-M1", follow_redirects=False).status_code == 404


def _fake_google(monkeypatch, claims):
    from app.services import google_auth

    monkeypatch.setattr(google_auth, "GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    calls = []

    def verify(token, request, audience):
        calls.append(audience)
        if token != "good-token":
            raise ValueError("bad token")
        return claims

    monkeypatch.setattr(google_auth.id_token, "verify_oauth2_token", verify)
    return calls


def test_google_login_creates_user_and_checks_audience(client, monkeypatch):
    calls = _fake_google(monkeypatch, {
        "sub": "google-sub-1", "email": "neha@example.com", "email_verified": True,
        "name": "Neha", "picture": "https://example.com/neha.png",
    })
    r = client.post("/auth/google", json={"id_token": "good-token"})
    assert r.status_code == 200
    assert calls == ["test-client-id.apps.googleusercontent.com"]
    me = client.get("/users/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"}).json()
    assert me["email"] == "neha@example.com" and me["name"] == "Neha"
    assert me["avatar_url"] == "https://example.com/neha.png"

    # Same Google account again -> same user, no duplicate.
    again = client.post("/auth/google", json={"id_token": "good-token"}).json()
    me2 = client.get("/users/me", headers={"Authorization": f"Bearer {again['access_token']}"}).json()
    assert me2["id"] == me["id"]


def test_google_login_links_verified_email_to_existing_account(client, monkeypatch):
    signup = _signup(client, "link@example.com").json()
    _fake_google(monkeypatch, {"sub": "google-sub-2", "email": "link@example.com", "email_verified": True})
    r = client.post("/auth/google", json={"id_token": "good-token"}).json()
    ids = [
        client.get("/users/me", headers={"Authorization": f"Bearer {t}"}).json()["id"]
        for t in (signup["access_token"], r["access_token"])
    ]
    assert ids[0] == ids[1]


def test_google_unverified_email_does_not_link(client, monkeypatch):
    signup = _signup(client, "unverified@example.com").json()
    _fake_google(monkeypatch, {"sub": "google-sub-3", "email": "unverified@example.com", "email_verified": False})
    r = client.post("/auth/google", json={"id_token": "good-token"}).json()
    a = client.get("/users/me", headers={"Authorization": f"Bearer {signup['access_token']}"}).json()["id"]
    b = client.get("/users/me", headers={"Authorization": f"Bearer {r['access_token']}"}).json()["id"]
    assert a != b


def test_google_rejects_bad_token_and_missing_config(client, monkeypatch):
    _fake_google(monkeypatch, {})
    assert client.post("/auth/google", json={"id_token": "forged"}).status_code == 401
    from app.services import google_auth

    monkeypatch.setattr(google_auth, "GOOGLE_CLIENT_ID", None)
    assert client.post("/auth/google", json={"id_token": "good-token"}).status_code == 500


class _Resp:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def json(self):
        return self._body


def _fake_facebook(monkeypatch, token_app_id):
    from app.config import settings
    from app.services import facebook_auth

    object.__setattr__(settings, "facebook_app_id", "111")
    object.__setattr__(settings, "facebook_app_secret", "shh")

    def get(url, params, timeout):
        if url.endswith("/debug_token"):
            return _Resp(200, {"data": {"is_valid": True, "app_id": token_app_id, "user_id": "fb-9"}})
        return _Resp(200, {"id": "fb-9", "name": "Fb User", "email": "fb@example.com"})

    monkeypatch.setattr(facebook_auth.requests, "get", get)


def test_facebook_login_requires_token_for_our_app(client, monkeypatch):
    _fake_facebook(monkeypatch, token_app_id="999")  # token issued to some other app
    assert client.post("/auth/facebook", json={"access_token": "t"}).status_code == 401
    _fake_facebook(monkeypatch, token_app_id="111")
    r = client.post("/auth/facebook", json={"access_token": "t"})
    assert r.status_code == 200
    me = client.get("/users/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"}).json()
    assert me["email"] == "fb@example.com"


def test_auth_config_exposes_public_ids_only(client):
    from app.config import settings
    old = settings.google_client_id
    object.__setattr__(settings, "google_client_id", "abc.apps.googleusercontent.com")
    try:
        body = client.get("/auth/config").json()
    finally:
        object.__setattr__(settings, "google_client_id", old)
    assert body["google_client_id"] == "abc.apps.googleusercontent.com"
    assert set(body) == {"google_client_id", "facebook_app_id"}
