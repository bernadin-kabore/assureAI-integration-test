"""Shop: a small e-commerce service (auth, catalog, cart, orders, mock payments).

The schema is managed by Alembic (`alembic upgrade head`); the app never creates tables itself.
"""

import time
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from prometheus_client import generate_latest
from sqlalchemy import text

from app.auth.routes import router as auth_router
from app.cart.routes import router as cart_router
from app.catalog.routes import router as catalog_router
from app.config import settings
from app.db import engine
from app.metrics import HTTP_LATENCY, HTTP_REQUESTS
from app.orders.routes import router as orders_router
from app.payments.routes import router as payments_router

STATIC_DIR = Path(__file__).parent / "static"

SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
}

app = FastAPI(title="Shop", version="1.0.0", docs_url=None if settings.is_production else "/api/docs", redoc_url=None)
for r in (auth_router, catalog_router, cart_router, orders_router, payments_router):
    app.include_router(r)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.middleware("http")
async def _observe(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    HTTP_REQUESTS.labels(method=request.method, status=str(response.status_code)).inc()
    HTTP_LATENCY.labels(method=request.method).observe(time.perf_counter() - start)
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    return response


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/healthz", include_in_schema=False)
def healthz():
    return {"status": "ok"}


@app.get("/readyz", include_in_schema=False)
def readyz():
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return {"status": "ready"}


@app.get("/metrics", include_in_schema=False)
def metrics():
    return PlainTextResponse(generate_latest().decode())
