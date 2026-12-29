from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.auth.middleware import CurrentUser
from app.db import DbSession
from app.models import CartItem, Product, User

router = APIRouter(prefix="/api/cart", tags=["cart"])

MAX_QUANTITY = 100


class AddItem(BaseModel):
    product_id: int
    quantity: int = Field(default=1, ge=1, le=MAX_QUANTITY)


class SetQuantity(BaseModel):
    quantity: int = Field(ge=0, le=MAX_QUANTITY)


def _cart(db: Session, user: User) -> dict:
    rows = db.execute(
        select(CartItem, Product)
        .join(Product, Product.id == CartItem.product_id)
        .where(CartItem.user_id == user.id)
        .order_by(CartItem.id)
    ).all()
    items = [
        {
            "product_id": p.id,
            "name": p.name,
            "quantity": c.quantity,
            "price_cents": p.price_cents,
            "line_total_cents": c.quantity * p.price_cents,
        }
        for c, p in rows
    ]
    return {"items": items, "total_cents": sum(i["line_total_cents"] for i in items)}


@router.get("")
def get_cart(user: CurrentUser, db: DbSession):
    return _cart(db, user)


@router.post("", status_code=201)
def add_item(body: AddItem, user: CurrentUser, db: DbSession):
    if db.get(Product, body.product_id) is None:
        raise HTTPException(status_code=404, detail="product not found")
    item = db.execute(
        select(CartItem).where(CartItem.user_id == user.id, CartItem.product_id == body.product_id)
    ).scalar_one_or_none()
    if item is None:
        db.add(CartItem(user_id=user.id, product_id=body.product_id, quantity=body.quantity))
    elif item.quantity + body.quantity > MAX_QUANTITY:
        # Capping silently would leave the customer with fewer units than they asked for.
        raise HTTPException(status_code=409, detail=f"a cart line holds at most {MAX_QUANTITY} units")
    else:
        item.quantity += body.quantity
    db.flush()
    return _cart(db, user)


@router.put("/{product_id}")
def set_quantity(product_id: int, body: SetQuantity, user: CurrentUser, db: DbSession):
    item = db.execute(
        select(CartItem).where(CartItem.user_id == user.id, CartItem.product_id == product_id)
    ).scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="item not in cart")
    if body.quantity == 0:
        db.delete(item)
    else:
        item.quantity = body.quantity
    db.flush()
    return _cart(db, user)


@router.delete("", status_code=204)
def clear_cart(user: CurrentUser, db: DbSession):
    db.execute(delete(CartItem).where(CartItem.user_id == user.id))
