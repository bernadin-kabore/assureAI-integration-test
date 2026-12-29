"""PROTECTED assurance harness for AssureAI's independent verification tests.

AssureAI generates tests from approved behavioral contracts under .assureai/verification/. They
observe the application only through these helpers, never through implementation internals.
Implementation agents must not change this file (protected in .assureai/policy.yaml).
"""

import os
import tempfile

# Importing the application must not touch a real database.
os.environ.setdefault("SHOP_DATABASE_URL", f"sqlite:///{tempfile.gettempdir()}/assurance-harness.db")


def app_routes() -> set[tuple[str, str]]:
    """Every (METHOD, path) the application serves: the OpenAPI document (which covers included
    routers) plus routes registered on the app itself, including those left out of the schema."""
    from app.main import app

    out = {(m.upper(), path) for path, ops in app.openapi().get("paths", {}).items() for m in ops}
    for route in app.routes:
        for method in getattr(route, "methods", None) or ():
            if method != "HEAD":
                out.add((method, route.path))
    return out
