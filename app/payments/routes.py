from fastapi import APIRouter, HTTPException

from app.auth.middleware import CurrentUser
from app.db import DbSession
from app.models import Order
from app.payments.provider import provider
from app.payments.service import pay_order

router = APIRouter(prefix="/api/orders", tags=["payments"])


@router.post("/{order_id}/pay")
def pay(order_id: int, user: CurrentUser, db: DbSession):
    order = db.get(Order, order_id, with_for_update=True)
    if order is None or order.user_id != user.id:
        raise HTTPException(status_code=404, detail="order not found")
    if order.status == "paid":
        raise HTTPException(status_code=409, detail="order already paid")
    # The order row is locked (FOR UPDATE), so a concurrent cancel cannot slip in between this check
    # and the charge; a cancel that committed first is visible here.
    if order.status == "cancelled":
        raise HTTPException(status_code=409, detail="order is cancelled")
    payment = pay_order(db, order, provider)
    return {
        "payment_id": payment.id,
        "status": payment.status,
        "order_status": order.status,
        "error": payment.last_error,
    }
