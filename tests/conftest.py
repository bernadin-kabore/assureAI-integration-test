"""Test setup. Uses a throwaway SQLite file unless SHOP_TEST_DATABASE_URL points at a (disposable) database."""

import os
import tempfile

_fd, _path = tempfile.mkstemp(suffix=".db")
os.close(_fd)
TEST_DATABASE_URL = os.environ.get("SHOP_TEST_DATABASE_URL", f"sqlite:///{_path}")
os.environ["SHOP_DATABASE_URL"] = TEST_DATABASE_URL
os.environ.setdefault("SHOP_ENV", "test")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import models  # noqa: E402
from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.payments import routes as payment_routes  # noqa: E402
from app.payments.provider import MockPaymentProvider  # noqa: E402


def reset_schema() -> None:
    Base.metadata.drop_all(engine)
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS alembic_version"))
    Base.metadata.create_all(engine)


@pytest.fixture()
def db():
    reset_schema()
    with SessionLocal() as session:
        yield session


@pytest.fixture()
def products(db):
    items = [
        models.Product(sku="BOOK", name="Book", description="A book", category="books", price_cents=1000, stock=3),
        models.Product(sku="LAMP", name="Lamp", description="A lamp", category="home", price_cents=4000, stock=1),
        models.Product(sku="GONE", name="Sold out", description="", category="home", price_cents=500, stock=0),
    ]
    db.add_all(items)
    db.commit()
    return {p.sku: p.id for p in items}


@pytest.fixture()
def client(db):
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def provider(monkeypatch):
    fake = MockPaymentProvider()
    monkeypatch.setattr(payment_routes, "provider", fake)
    return fake


def register_and_login(client, email: str = "a@example.test", password: str = "pw-123456") -> dict:
    assert client.post("/api/auth/register", json={"email": email, "password": password}).status_code == 201
    token = client.post("/api/auth/login", json={"email": email, "password": password}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def auth_headers(client):
    return register_and_login(client)
