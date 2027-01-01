import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models import Payment, Product
from tests.conftest import TEST_DATABASE_URL, register_and_login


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


def test_cannot_pay_cancelled_order(client, db, products, auth_headers, provider):
    order = _order(client, products, auth_headers, quantity=2)
    assert client.post(f"/api/orders/{order['id']}/cancel", headers=auth_headers).status_code == 200
    resp = client.post(f"/api/orders/{order['id']}/pay", headers=auth_headers)
    assert resp.status_code == 409
    assert resp.json()["detail"] == "order is cancelled"
    assert provider.attempts == 0
    assert db.query(Payment).filter(Payment.order_id == order["id"]).count() == 0
    assert client.get(f"/api/orders/{order['id']}", headers=auth_headers).json()["status"] == "cancelled"
    db.expire_all()
    assert db.get(Product, products["BOOK"]).stock == 3


def test_other_user_paying_cancelled_order_gets_404(client, products, auth_headers, provider):
    order = _order(client, products, auth_headers)
    assert client.post(f"/api/orders/{order['id']}/cancel", headers=auth_headers).status_code == 200
    other = register_and_login(client, "other@example.test")
    assert client.post(f"/api/orders/{order['id']}/pay", headers=other).status_code == 404
    assert provider.attempts == 0


@pytest.mark.skipif(not TEST_DATABASE_URL.startswith("postgresql"), reason="needs real row locking (PostgreSQL)")
def test_concurrent_pay_and_cancel_never_both_succeed(client, db, auth_headers, provider):
    product = Product(sku="BULK", name="Bulk", description="", category="home", price_cents=100, stock=100)
    db.add(product)
    db.commit()
    provider.latency_seconds = 0.05  # keep the order row locked while the charge is in flight
    paid_rounds = 0
    for _ in range(10):
        client.post("/api/cart", json={"product_id": product.id, "quantity": 1}, headers=auth_headers)
        order_id = client.post("/api/orders", headers=auth_headers).json()["id"]
        barrier = threading.Barrier(2)

        def call(action, order_id=order_id, barrier=barrier):
            with TestClient(app) as c:
                barrier.wait()
                return action, c.post(f"/api/orders/{order_id}/{action}", headers=auth_headers).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = dict(pool.map(call, ["pay", "cancel"]))
        assert sorted(results.values()) == [200, 409], results
        status = client.get(f"/api/orders/{order_id}", headers=auth_headers).json()["status"]
        if results["pay"] == 200:
            paid_rounds += 1
            assert status == "paid"
            assert provider.successful_charges_for(order_id) == 1
        else:
            assert status == "cancelled"
            assert provider.successful_charges_for(order_id) == 0
            assert db.query(Payment).filter(Payment.order_id == order_id).count() == 0
    db.expire_all()
    assert db.get(Product, product.id).stock == 100 - paid_rounds


def _signal(name: str) -> float:
    from prometheus_client import REGISTRY

    return REGISTRY.get_sample_value(name) or 0.0


def test_a_normal_checkout_records_no_contract_violation(client, products, auth_headers, provider):
    before = (_signal("payments_duplicate_charge_total"), _signal("payments_reconciliation_mismatch_total"))
    provider.script(["declined", "unavailable"])
    statuses = []
    for _ in range(3):  # declined, unavailable, then paid
        order = _order(client, products, auth_headers)
        resp = client.post(f"/api/orders/{order['id']}/pay", headers=auth_headers)
        assert resp.status_code == 200
        statuses.append(resp.json()["status"])
    assert statuses == ["failed", "failed", "succeeded"]
    after = (_signal("payments_duplicate_charge_total"), _signal("payments_reconciliation_mismatch_total"))
    assert after == before


def test_a_charge_lost_to_a_timeout_is_not_charged_again_on_retry(client, db, products, auth_headers, provider):
    """The provider charges, then times out: the ledger says failed (a mismatch, counted). The retry reuses the
    order's idempotency key, so the provider returns the original charge instead of charging twice."""
    dup, mismatch = _signal("payments_duplicate_charge_total"), _signal("payments_reconciliation_mismatch_total")
    provider.script(["charge_then_timeout"])
    order = _order(client, products, auth_headers)
    assert client.post(f"/api/orders/{order['id']}/pay", headers=auth_headers).json()["status"] == "failed"
    assert _signal("payments_reconciliation_mismatch_total") == mismatch + 1
    retry = client.post(f"/api/orders/{order['id']}/pay", headers=auth_headers).json()
    assert retry["status"] == "succeeded" and retry["order_status"] == "paid"
    assert provider.successful_charges_for(order["id"]) == 1
    assert _signal("payments_duplicate_charge_total") == dup
    assert _signal("payments_reconciliation_mismatch_total") == mismatch + 1  # the retry agrees with the provider
    payments = db.query(Payment).filter(Payment.order_id == order["id"]).order_by(Payment.id).all()
    assert [p.status for p in payments] == ["failed", "succeeded"]
    assert len({p.idempotency_key for p in payments}) == 1


def test_a_declined_card_can_be_paid_on_retry(client, products, auth_headers, provider):
    """A decline records no charge, so reusing the key does not replay it."""
    provider.script(["declined"])
    order = _order(client, products, auth_headers)
    assert client.post(f"/api/orders/{order['id']}/pay", headers=auth_headers).json()["status"] == "failed"
    assert client.post(f"/api/orders/{order['id']}/pay", headers=auth_headers).json()["status"] == "succeeded"
    assert provider.successful_charges_for(order["id"]) == 1


def test_contract_signals_are_exported_before_any_payment(client):
    body = client.get("/metrics").text
    assert "payments_duplicate_charge_total" in body
    assert "payments_reconciliation_mismatch_total" in body


def test_a_second_successful_payment_in_the_ledger_is_a_duplicate(client, db, products, auth_headers, provider):
    """Another instance's provider never sees this instance's charges; the shared ledger does."""
    order = _order(client, products, auth_headers)
    db.add(Payment(order_id=order["id"], amount_cents=order["total_cents"], status="succeeded", attempts=1))
    db.commit()
    dup = _signal("payments_duplicate_charge_total")
    assert client.post(f"/api/orders/{order['id']}/pay", headers=auth_headers).json()["status"] == "succeeded"
    assert provider.successful_charges_for(order["id"]) == 1  # this instance charged once
    assert _signal("payments_duplicate_charge_total") == dup + 1


def test_a_failure_to_count_never_fails_the_payment(client, products, auth_headers, provider, monkeypatch):
    from app.payments import service

    def broken(*args, **kwargs):
        raise RuntimeError("metrics backend down")

    monkeypatch.setattr(service, "_record_runtime_signals", broken)
    order = _order(client, products, auth_headers)
    paid = client.post(f"/api/orders/{order['id']}/pay", headers=auth_headers).json()
    assert paid["status"] == "succeeded" and paid["order_status"] == "paid"
