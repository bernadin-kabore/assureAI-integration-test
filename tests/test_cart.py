from tests.conftest import register_and_login


def test_cart_requires_auth(client):
    assert client.get("/api/cart").status_code == 401
    assert client.post("/api/cart", json={"product_id": 1}).status_code == 401


def test_add_merges_quantities(client, products, auth_headers):
    client.post("/api/cart", json={"product_id": products["BOOK"], "quantity": 1}, headers=auth_headers)
    cart = client.post("/api/cart", json={"product_id": products["BOOK"], "quantity": 2}, headers=auth_headers).json()
    assert len(cart["items"]) == 1
    assert cart["items"][0]["quantity"] == 3
    assert cart["total_cents"] == 3000


def test_set_quantity_and_remove(client, products, auth_headers):
    client.post("/api/cart", json={"product_id": products["BOOK"]}, headers=auth_headers)
    client.post("/api/cart", json={"product_id": products["LAMP"]}, headers=auth_headers)
    cart = client.put(f"/api/cart/{products['BOOK']}", json={"quantity": 3}, headers=auth_headers).json()
    assert cart["total_cents"] == 3 * 1000 + 4000
    cart = client.put(f"/api/cart/{products['LAMP']}", json={"quantity": 0}, headers=auth_headers).json()
    assert [i["name"] for i in cart["items"]] == ["Book"]
    assert client.put(f"/api/cart/{products['LAMP']}", json={"quantity": 1}, headers=auth_headers).status_code == 404


def test_rejects_unknown_product_and_bad_quantity(client, products, auth_headers):
    assert client.post("/api/cart", json={"product_id": 99999}, headers=auth_headers).status_code == 404
    assert (
        client.post("/api/cart", json={"product_id": products["BOOK"], "quantity": 0}, headers=auth_headers).status_code
        == 422
    )
    assert (
        client.post(
            "/api/cart", json={"product_id": products["BOOK"], "quantity": 101}, headers=auth_headers
        ).status_code
        == 422
    )


def test_carts_are_per_user(client, products, auth_headers):
    client.post("/api/cart", json={"product_id": products["BOOK"]}, headers=auth_headers)
    other = register_and_login(client, "other@example.test")
    assert client.get("/api/cart", headers=other).json()["items"] == []


def test_clear_cart(client, products, auth_headers):
    client.post("/api/cart", json={"product_id": products["BOOK"]}, headers=auth_headers)
    assert client.delete("/api/cart", headers=auth_headers).status_code == 204
    assert client.get("/api/cart", headers=auth_headers).json()["items"] == []


def test_cart_quantity_cannot_exceed_stock(client, products, auth_headers):
    # BOOK has 3 in stock, GONE has none.
    assert client.post("/api/cart", json={"product_id": products["GONE"]}, headers=auth_headers).status_code == 409
    client.post("/api/cart", json={"product_id": products["BOOK"], "quantity": 2}, headers=auth_headers)
    resp = client.post("/api/cart", json={"product_id": products["BOOK"], "quantity": 2}, headers=auth_headers)
    assert resp.status_code == 409
    assert resp.json()["detail"] == "only 3 in stock"
    assert client.put(f"/api/cart/{products['BOOK']}", json={"quantity": 4}, headers=auth_headers).status_code == 409
    cart = client.get("/api/cart", headers=auth_headers).json()
    assert cart["items"][0]["quantity"] == 2
