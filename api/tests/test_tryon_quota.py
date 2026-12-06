import pytest

from app.config import settings
from app.services import fashn


def _token(client, email):
    r = client.post("/auth/signup", json={"email": email, "password": "correct-horse", "name": "Tess"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def fast_on(monkeypatch):
    object.__setattr__(settings, "fashn_api_key", "test-key")
    object.__setattr__(settings, "fast_tryon_daily_limit", 2)
    calls = []

    def fake_run(model_image, garment_image, **_):
        calls.append((model_image, garment_image))
        if "fail" in garment_image:
            raise fashn.FashnError("boom")
        return "https://cdn.fashn.ai/x/output_0.jpg"

    monkeypatch.setattr(fashn, "run_tryon", fake_run)
    yield calls
    object.__setattr__(settings, "fashn_api_key", "")
    object.__setattr__(settings, "fast_tryon_daily_limit", 5)


def test_fast_tryon_disabled_without_key(client):
    h = _token(client, "nokey@example.com")
    assert client.get("/tryon/quota", headers=h).json()["fast_enabled"] is False
    r = client.post("/tryon/fast", data={"product_id": "FV-W1", "model_id": "1"}, headers=h)
    assert r.status_code == 503 and r.json()["error"] == "FAST_TRYON_DISABLED"


def test_fast_tryon_requires_sign_in(client):
    assert client.post("/tryon/fast", data={"product_id": "FV-W1"}).status_code == 401
    assert client.get("/tryon/quota").status_code == 401


def test_daily_allowance_is_counted_and_enforced(client, fast_on, db_cursor):
    h = _token(client, "quota@example.com")
    model_id = client.get("/tryon-models").json()["data"][0]["id"]
    for remaining in (1, 0):
        r = client.post("/tryon/fast", data={"product_id": "FV-W1", "model_id": str(model_id)}, headers=h)
        assert r.status_code == 200, r.text
        assert r.json()["image_url"].startswith("https://cdn.fashn.ai/")
        assert r.json()["fast_remaining"] == remaining
    r = client.post("/tryon/fast", data={"product_id": "FV-W1", "model_id": str(model_id)}, headers=h)
    assert r.status_code == 429 and r.json()["error"] == "FAST_QUOTA_USED"
    assert len(fast_on) == 2  # the third call never reached the provider
    # model and garment are passed as URLs, not uploaded
    assert fast_on[0][0].startswith("http") and fast_on[0][1].startswith("http")
    db_cursor.execute("SELECT COUNT(*) AS n FROM tryon_log t JOIN users u ON u.id = t.user_id "
                      "WHERE u.email = 'quota@example.com' AND provider = 'fast' AND status = 'success'")
    assert db_cursor.fetchone()["n"] == 2


def test_failed_fast_tryon_is_refunded(client, fast_on, monkeypatch):
    h = _token(client, "refund@example.com")
    monkeypatch.setattr(fashn, "run_tryon", lambda *a, **k: (_ for _ in ()).throw(fashn.FashnError("down")))
    r = client.post("/tryon/fast", data={"product_id": "FV-W1", "model_id": "1"}, headers=h)
    assert r.status_code == 502 and r.json()["error"] == "FAST_TRYON_FAILED"
    assert r.json()["fast_used"] == 0


def test_uploaded_photo_is_sent_as_data_uri(client, fast_on):
    h = _token(client, "upload@example.com")
    jpeg = b"\xff\xd8\xff\xe0" + b"0" * 100
    r = client.post("/tryon/fast", data={"product_id": "FV-W1"},
                    files={"person": ("me.jpg", jpeg, "image/jpeg")}, headers=h)
    assert r.status_code == 200, r.text
    assert fast_on[-1][0].startswith("data:image/jpeg;base64,")
    r = client.post("/tryon/fast", data={"product_id": "FV-W1"},
                    files={"person": ("x.txt", b"hello", "text/plain")}, headers=h)
    assert r.status_code == 400 and r.json()["error"] == "INVALID_IMAGE"


def test_log_and_pro_interest(client, db_cursor):
    h = _token(client, "logger@example.com")
    assert client.post("/tryon/log", json={"product_id": "FV-W1", "status": "success"}, headers=h).status_code == 200
    assert client.post("/pro/interest", headers=h).status_code == 200
    assert client.post("/pro/interest", headers=h).status_code == 200  # idempotent
    db_cursor.execute("SELECT COUNT(*) AS n FROM pro_interest p JOIN users u ON u.id = p.user_id "
                      "WHERE u.email = 'logger@example.com'")
    assert db_cursor.fetchone()["n"] == 1


def test_fashn_client_polls_until_done(monkeypatch):
    object.__setattr__(settings, "fashn_api_key", "k")
    monkeypatch.setattr(fashn, "POLL_SECONDS", 0)

    class R:
        def __init__(self, status, body):
            self.status_code, self._b = status, body

        def json(self):
            return self._b

    states = iter([{"status": "processing"}, {"status": "completed", "output": ["https://cdn.fashn.ai/a.jpg"]}])

    class S:
        def post(self, url, json, headers, timeout):
            assert url.endswith("/run") and json["model_name"] == "tryon-v1.6"
            assert headers["Authorization"] == "Bearer k"
            return R(200, {"id": "job1", "error": None})

        def get(self, url, headers, timeout):
            assert url.endswith("/status/job1")
            return R(200, next(states))

    try:
        assert fashn.run_tryon("https://m", "https://g", session=S()) == "https://cdn.fashn.ai/a.jpg"
    finally:
        object.__setattr__(settings, "fashn_api_key", "")


def test_fal_client_queues_and_polls(monkeypatch):
    object.__setattr__(settings, "fal_key", "fk")
    monkeypatch.setattr(fashn, "POLL_SECONDS", 0)

    class R:
        def __init__(self, status, body):
            self.status_code, self._b = status, body

        def json(self):
            return self._b

    states = iter([{"status": "IN_QUEUE"}, {"status": "IN_PROGRESS"}, {"status": "COMPLETED"}])
    seen = {}

    class S:
        def post(self, url, json, headers, timeout):
            assert url == "https://queue.fal.run/fal-ai/fashn/tryon/v1.6"
            assert headers["Authorization"] == "Key fk"
            seen["body"] = json
            return R(200, {"request_id": "r1", "status_url": "https://queue.fal.run/s/r1",
                           "response_url": "https://queue.fal.run/r/r1"})

        def get(self, url, headers, timeout):
            if url.endswith("/s/r1"):
                return R(200, next(states))
            assert url.endswith("/r/r1")
            return R(200, {"images": [{"url": "https://v3b.fal.media/files/out.jpg"}]})

    try:
        assert fashn.is_enabled()
        assert fashn.run_tryon("https://m", "https://g", session=S()) == "https://v3b.fal.media/files/out.jpg"
        assert seen["body"]["model_image"] == "https://m"
        assert seen["body"]["garment_image"] == "https://g"
        assert seen["body"]["category"] == "auto"
        # The FLUX LoRA model takes [person, garment] and a prompt instead
        old = settings.fal_tryon_model
        object.__setattr__(settings, "fal_tryon_model", "fal-ai/flux-2-lora-gallery/virtual-tryon")
        try:
            body = fashn._fal_body("https://m", "https://g")
        finally:
            object.__setattr__(settings, "fal_tryon_model", old)
        assert body["image_urls"] == ["https://m", "https://g"] and body["prompt"]
    finally:
        object.__setattr__(settings, "fal_key", "")
