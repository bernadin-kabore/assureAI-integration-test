"""Payment service: charges an order through the (mock) payment provider."""

import uuid

from sqlalchemy.orm import Session

from app.metrics import PAYMENTS_TOTAL
from app.models import Order, Payment
from app.payments.provider import CardDeclined, ProviderTimeout, ProviderUnavailable


def pay_order(db: Session, order: Order, provider) -> Payment:
    payment = Payment(
        order_id=order.id,
        amount_cents=order.total_cents,
        status="created",
        idempotency_key=f"order-{order.id}-{uuid.uuid4().hex}",
    )
    db.add(payment)
    db.flush()
    try:
        charge = provider.charge(order.id, order.total_cents, idempotency_key=payment.idempotency_key)
        payment.status = "succeeded"
        payment.provider_charge_id = charge["id"]
        order.status = "paid"
        PAYMENTS_TOTAL.labels(outcome="succeeded").inc()
    except CardDeclined as exc:
        payment.status = "failed"
        payment.last_error = str(exc)
        order.status = "payment_failed"
        PAYMENTS_TOTAL.labels(outcome="declined").inc()
    except (ProviderTimeout, ProviderUnavailable) as exc:
        payment.status = "failed"
        payment.last_error = str(exc)
        order.status = "payment_failed"
        PAYMENTS_TOTAL.labels(outcome="error").inc()
    payment.attempts = 1
    return payment
