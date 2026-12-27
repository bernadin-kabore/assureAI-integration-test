from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Product


def list_products(db: Session, limit: int = 50, offset: int = 0, category: str | None = None) -> list[Product]:
    query = select(Product).order_by(Product.id)
    if category:
        query = query.where(Product.category == category)
    return list(db.execute(query.limit(limit).offset(offset)).scalars())


def list_categories(db: Session) -> list[str]:
    return list(db.execute(select(Product.category).distinct().order_by(Product.category)).scalars())


def get_product(db: Session, product_id: int) -> Product | None:
    return db.get(Product, product_id)


def serialize(p: Product) -> dict:
    return {
        "id": p.id,
        "sku": p.sku,
        "name": p.name,
        "description": p.description,
        "category": p.category,
        "price_cents": p.price_cents,
        "stock": p.stock,
    }
