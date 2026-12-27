import pytest

from app.config import load_settings


def test_health_and_readiness(client):
    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get("/readyz").json() == {"status": "ready"}


def test_frontend_is_served_with_security_headers(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "<title>Shop</title>" in resp.text
    assert "default-src 'self'" in resp.headers["content-security-policy"]
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/styles.css").status_code == 200


def test_frontend_never_uses_innerhtml(client):
    script = client.get("/static/app.js").text
    assert ".innerHTML" not in script
    assert ".outerHTML" not in script
    assert "insertAdjacentHTML" not in script


def test_metrics_exposed(client, products):
    client.get("/api/products")
    assert "shop_http_requests_total" in client.get("/metrics").text


def test_production_requires_a_strong_secret(monkeypatch):
    monkeypatch.setenv("SHOP_ENV", "production")
    monkeypatch.setenv("SHOP_SECRET_KEY", "short")
    with pytest.raises(RuntimeError):
        load_settings()
    monkeypatch.setenv("SHOP_SECRET_KEY", "x" * 32)
    assert load_settings().is_production


def test_seed_is_idempotent(db):
    from app.seed import SAMPLE_PRODUCTS, seed

    assert seed() == len(SAMPLE_PRODUCTS)
    assert seed() == 0
