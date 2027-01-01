"""Payment service: charges an order through the (mock) payment provider."""

import logging

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.metrics import DUPLICATE_CHARGES, PAYMENTS_TOTAL, RECONCILIATION_MISMATCHES
from app.models import Order, Payment
from app.payments.provider import CardDeclined, ProviderTimeout, ProviderUnavailable

log = logging.getLogger(__name__)


def order_idempotency_key(order: Order) -> str:
    """One key per order, reused by every attempt. A charge the provider made but could not confirm (a timeout
    after processing) is then returned by the retry instead of being charged again."""
    return f"order-{order.id}"


def pay_order(db: Session, order: Order, provider) -> Payment:
    payment = Payment(
        order_id=order.id,
        amount_cents=order.total_cents,
        status="created",
        idempotency_key=order_idempotency_key(order),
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
    try:
        _record_runtime_signals(db, order, payment, provider)
    except Exception:  # noqa: BLE001 - counting must never fail a payment that the provider already took
        log.exception("could not record payment runtime signals for order %s", order.id)
    return payment


def _record_runtime_signals(db: Session, order: Order, payment: Payment, provider) -> None:
    """Count what the payment contract forbids, from the ledger and from the provider.

    A duplicate charge: this attempt charged an order that the ledger or the provider shows as charged before.
    A reconciliation mismatch: the provider's record of this attempt disagrees with the ledger's, e.g. a charge
    that went through although the provider timed out and the ledger marked the payment failed.

    The provider is in-process (a mock), so it sees only the charges made by this instance; the ledger (the
    shared database) sees every instance's.
    """
    charge = provider.charge_for_key(payment.idempotency_key)
    if payment.status == "succeeded":
        earlier = db.scalar(
            select(func.count())
            .select_from(Payment)
            .where(Payment.order_id == order.id, Payment.status == "succeeded", Payment.id != payment.id)
        )
        if earlier or provider.successful_charges_for(order.id) > 1:
            DUPLICATE_CHARGES.inc()
    if (charge is not None) != (payment.status == "succeeded") or (
        charge is not None and charge["amount_cents"] != payment.amount_cents
    ):
        RECONCILIATION_MISMATCHES.inc()
