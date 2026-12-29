import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models import Product
from tests.conftest import TEST_DATABASE_URL, register_and_login


def _stock(db, product_id):
    db.expire_all()
    return db.get(Product, product_id).stock


def test_order_snapshots_prices_decrements_stock_and_empties_cart(client, db, products, auth_headers):
    client.post("/api/cart", json={"product_id": products["BOOK"], "quantity": 2}, headers=auth_headers)
    order = client.post("/api/orders", headers=auth_headers)
    assert order.status_code == 201
    body = order.json()
    assert body["total_cents"] == 2000
    assert body["status"] == "created"
    assert body["items"] == [{"product_id": products["BOOK"], "name": "Book", "unit_price_cents": 1000, "quantity": 2}]
    assert _stock(db, products["BOOK"]) == 1
    assert client.get("/api/cart", headers=auth_headers).json()["items"] == []


def test_empty_cart_cannot_order(client, products, auth_headers):
    assert client.post("/api/orders", headers=auth_headers).status_code == 400


def test_insufficient_stock_rolls_back_everything(client, db, products, auth_headers):
    client.post("/api/cart", json={"product_id": products["BOOK"], "quantity": 1}, headers=auth_headers)
    client.post("/api/cart", json={"product_id": products["LAMP"], "quantity": 2}, headers=auth_headers)
    resp = client.post("/api/orders", headers=auth_headers)
    assert resp.status_code == 409
    assert _stock(db, products["BOOK"]) == 3  # the BOOK decrement was rolled back
    assert _stock(db, products["LAMP"]) == 1
    assert len(client.get("/api/cart", headers=auth_headers).json()["items"]) == 2
    assert client.get("/api/orders", headers=auth_headers).json() == []


def test_orders_are_private_to_their_owner(client, products, auth_headers):
    client.post("/api/cart", json={"product_id": products["BOOK"]}, headers=auth_headers)
    order_id = client.post("/api/orders", headers=auth_headers).json()["id"]
    other = register_and_login(client, "other@example.test")
    assert client.get(f"/api/orders/{order_id}", headers=other).status_code == 404
    assert client.get("/api/orders", headers=other).json() == []
    assert client.get(f"/api/orders/{order_id}", headers=auth_headers).status_code == 200


def test_list_orders_newest_first(client, products, auth_headers):
    ids = []
    for _ in range(2):
        client.post("/api/cart", json={"product_id": products["BOOK"]}, headers=auth_headers)
        ids.append(client.post("/api/orders", headers=auth_headers).json()["id"])
    assert [o["id"] for o in client.get("/api/orders", headers=auth_headers).json()] == ids[::-1]


@pytest.mark.skipif(not TEST_DATABASE_URL.startswith("postgresql"), reason="needs real row locking (PostgreSQL)")
def test_concurrent_orders_cannot_oversell_last_unit(client, db, products):
    buyers = [register_and_login(client, f"buyer{i}@example.test") for i in range(2)]
    for headers in buyers:
        client.post("/api/cart", json={"product_id": products["LAMP"], "quantity": 1}, headers=headers)
    barrier = threading.Barrier(len(buyers))

    def place(headers):
        with TestClient(app) as c:
            barrier.wait()
            return c.post("/api/orders", headers=headers).status_code

    with ThreadPoolExecutor(max_workers=len(buyers)) as pool:
        codes = sorted(pool.map(place, buyers))
    assert codes == [201, 409]
    assert _stock(db, products["LAMP"]) == 0


def test_cancel_order_returns_stock(client, db, products, auth_headers):
    client.post("/api/cart", json={"product_id": products["BOOK"], "quantity": 2}, headers=auth_headers)
    order = client.post("/api/orders", headers=auth_headers).json()
    resp = client.post(f"/api/orders/{order['id']}/cancel", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "cancelled"
    assert _stock(db, products["BOOK"]) == 3
