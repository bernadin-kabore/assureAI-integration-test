def test_list_products(client, products):
    resp = client.get("/api/products")
    assert resp.status_code == 200
    assert [p["sku"] for p in resp.json()] == ["BOOK", "LAMP", "GONE"]


def test_filter_by_category_and_list_categories(client, products):
    assert {p["sku"] for p in client.get("/api/products?category=home").json()} == {"LAMP", "GONE"}
    assert client.get("/api/categories").json() == ["books", "home"]


def test_pagination_bounds(client, products):
    assert len(client.get("/api/products?limit=1&offset=1").json()) == 1
    assert client.get("/api/products?limit=0").status_code == 422
    assert client.get("/api/products?limit=1000").status_code == 422
    assert client.get("/api/products?offset=-1").status_code == 422


def test_get_product(client, products):
    assert client.get(f"/api/products/{products['BOOK']}").json()["name"] == "Book"
    assert client.get("/api/products/99999").status_code == 404


def test_catalog_is_public(client, products):
    assert client.get("/api/products").status_code == 200
