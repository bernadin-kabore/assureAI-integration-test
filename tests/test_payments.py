from app.models import Payment
from tests.conftest import register_and_login


def _order(client, products, headers, sku="BOOK", quantity=1):
    client.post("/api/cart", json={"product_id": products[sku], "quantity": quantity}, headers=headers)
    return client.post("/api/orders", headers=headers).json()


def test_checkout_charges_once(client, products, auth_headers, provider):
    order = _order(client, products, auth_headers, quantity=2)
    paid = client.post(f"/api/orders/{order['id']}/pay", headers=auth_headers).json()
    assert paid["status"] == "succeeded"
    assert paid["order_status"] == "paid"
    assert provider.successful_charges_for(order["id"]) == 1
    assert client.post(f"/api/orders/{order['id']}/pay", headers=auth_headers).status_code == 409
    assert provider.successful_charges_for(order["id"]) == 1
    assert client.get(f"/api/orders/{order['id']}", headers=auth_headers).json()["status"] == "paid"


def test_declined_card_marks_order_failed(client, products, auth_headers, provider):
    provider.script(["declined"])
    order = _order(client, products, auth_headers)
    paid = client.post(f"/api/orders/{order['id']}/pay", headers=auth_headers).json()
    assert paid["status"] == "failed"
    assert paid["order_status"] == "payment_failed"
    assert paid["error"] == "card declined"
    assert provider.successful_charges_for(order["id"]) == 0


def test_provider_outage_fails_cleanly_and_can_be_retried(client, db, products, auth_headers, provider):
    provider.script(["unavailable"])
    order = _order(client, products, auth_headers)
    assert client.post(f"/api/orders/{order['id']}/pay", headers=auth_headers).json()["status"] == "failed"
    retry = client.post(f"/api/orders/{order['id']}/pay", headers=auth_headers).json()
    assert retry["status"] == "succeeded"
    assert provider.successful_charges_for(order["id"]) == 1
    payments = db.query(Payment).filter(Payment.order_id == order["id"]).order_by(Payment.id).all()
    assert [p.status for p in payments] == ["failed", "succeeded"]
    assert all(p.amount_cents == order["total_cents"] for p in payments)


def test_cannot_pay_someone_elses_order(client, products, auth_headers, provider):
    order = _order(client, products, auth_headers)
    other = register_and_login(client, "other@example.test")
    assert client.post(f"/api/orders/{order['id']}/pay", headers=other).status_code == 404
    assert provider.attempts == 0


def test_payment_requires_auth(client, products, provider):
    assert client.post("/api/orders/1/pay").status_code == 401
