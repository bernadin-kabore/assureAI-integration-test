from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from app.catalog import service
from app.db import DbSession

router = APIRouter(prefix="/api", tags=["catalog"])


@router.get("/products")
def list_products(
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    category: Annotated[str | None, Query(max_length=100)] = None,
):
    return [service.serialize(p) for p in service.list_products(db, limit, offset, category)]


@router.get("/products/{product_id}")
def get_product(product_id: int, db: DbSession):
    product = service.get_product(db, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="product not found")
    return service.serialize(product)


@router.get("/categories")
def list_categories(db: DbSession):
    return service.list_categories(db)
