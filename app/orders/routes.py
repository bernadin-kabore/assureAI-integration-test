from fastapi import APIRouter, HTTPException
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.auth.middleware import CurrentUser
from app.db import DbSession
from app.models import CartItem, Order, OrderItem, Product

router = APIRouter(prefix="/api/orders", tags=["orders"])


def serialize(db: Session, order: Order) -> dict:
    items = db.execute(select(OrderItem).where(OrderItem.order_id == order.id).order_by(OrderItem.id)).scalars()
    return {
        "id": order.id,
        "total_cents": order.total_cents,
        "status": order.status,
        "created_at": order.created_at.isoformat(),
        "items": [
            {"product_id": i.product_id, "name": i.name, "unit_price_cents": i.unit_price_cents, "quantity": i.quantity}
            for i in items
        ],
    }


@router.post("", status_code=201)
def create_order(user: CurrentUser, db: DbSession):
    rows = db.execute(
        select(CartItem, Product)
        .join(Product, Product.id == CartItem.product_id)
        .where(CartItem.user_id == user.id)
        .order_by(CartItem.id)
    ).all()
    if not rows:
        raise HTTPException(status_code=400, detail="cart is empty")
    order = Order(user_id=user.id, total_cents=sum(c.quantity * p.price_cents for c, p in rows))
    db.add(order)
    db.flush()
    for cart_item, product in rows:
        # Conditional decrement: atomic, so two concurrent orders cannot oversell the last unit.
        reserved = db.execute(
            update(Product)
            .where(Product.id == product.id, Product.stock >= cart_item.quantity)
            .values(stock=Product.stock - cart_item.quantity)
        )
        if reserved.rowcount != 1:
            raise HTTPException(status_code=409, detail=f"insufficient stock for {product.name}")
        db.add(
            OrderItem(
                order_id=order.id,
                product_id=product.id,
                name=product.name,
                unit_price_cents=product.price_cents,
                quantity=cart_item.quantity,
            )
        )
    db.execute(delete(CartItem).where(CartItem.user_id == user.id))
    db.flush()
    return serialize(db, order)


@router.get("")
def list_orders(user: CurrentUser, db: DbSession):
    orders = db.execute(select(Order).where(Order.user_id == user.id).order_by(Order.id.desc())).scalars()
    return [serialize(db, o) for o in orders]


@router.get("/{order_id}")
def get_order(order_id: int, user: CurrentUser, db: DbSession):
    order = db.get(Order, order_id)
    if order is None or order.user_id != user.id:
        raise HTTPException(status_code=404, detail="order not found")
    return serialize(db, order)


@router.post("/{order_id}/cancel")
def cancel_order(order_id: int, user: CurrentUser, db: DbSession):
    # Conditional transition: only one request can move the order out of 'created', so stock is
    # returned exactly once. On PostgreSQL a concurrent cancel (or a pay holding FOR UPDATE on the
    # order row) blocks here, then re-evaluates the predicate against the committed row.
    cancelled = db.execute(
        update(Order)
        .where(Order.id == order_id, Order.user_id == user.id, Order.status == "created")
        .values(status="cancelled")
        .execution_options(synchronize_session=False)
    )
    if cancelled.rowcount != 1:
        order = db.get(Order, order_id, populate_existing=True)
        if order is None or order.user_id != user.id:
            raise HTTPException(status_code=404, detail="order not found")
        raise HTTPException(status_code=409, detail=f"order cannot be cancelled in status {order.status}")
    items = db.execute(
        select(OrderItem).where(OrderItem.order_id == order_id).order_by(OrderItem.product_id, OrderItem.id)
    ).scalars()
    for item in items:
        db.execute(update(Product).where(Product.id == item.product_id).values(stock=Product.stock + item.quantity))
    db.flush()
    order = db.get(Order, order_id, populate_existing=True)
    return serialize(db, order)
