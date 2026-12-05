def test_blank_cors_origins_allows_all(monkeypatch):
    from app.config import Settings

    monkeypatch.setenv("CORS_ORIGINS", "")
    assert Settings().cors_origins == ["*"]
    monkeypatch.setenv("CORS_ORIGINS", "https://a.com, https://b.com")
    assert Settings().cors_origins == ["https://a.com", "https://b.com"]
