"""Load the sample catalog: `python -m app.seed`. Idempotent (matches on SKU)."""

from sqlalchemy import select

from app.db import SessionLocal
from app.models import Product

SAMPLE_PRODUCTS = [
    ("BK-DDD", "Domain-Driven Design", "Tackling complexity in the heart of software.", "books", 4800, 12),
    ("BK-REF", "Refactoring", "Improving the design of existing code.", "books", 4200, 8),
    ("BK-REL", "Release It!", "Design and deploy production-ready software.", "books", 3900, 5),
    ("EL-KBD", "Mechanical Keyboard", "Tenkeyless, hot-swappable switches.", "electronics", 12900, 4),
    ("EL-MON", '27" Monitor', "1440p IPS panel, USB-C.", "electronics", 32900, 2),
    ("HM-LMP", "Desk Lamp", "Dimmable LED with warm and cool modes.", "home", 4500, 15),
    ("HM-MUG", "Ceramic Mug", "350 ml, dishwasher safe.", "home", 1400, 40),
    ("HM-PLT", "Potted Plant", "Low-light tolerant snake plant.", "home", 2600, 0),
]


def seed() -> int:
    added = 0
    with SessionLocal() as db:
        existing = set(db.execute(select(Product.sku)).scalars())
        for sku, name, description, category, price, stock in SAMPLE_PRODUCTS:
            if sku not in existing:
                db.add(
                    Product(
                        sku=sku, name=name, description=description, category=category, price_cents=price, stock=stock
                    )
                )
                added += 1
        db.commit()
    return added


if __name__ == "__main__":
    print(f"seeded {seed()} products")
