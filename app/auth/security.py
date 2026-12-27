"""Password hashing (PBKDF2-SHA256) and signed bearer tokens (HMAC-SHA256)."""

import base64
import binascii
import hashlib
import hmac
import json
import os
import time

from app.config import settings

PBKDF2_ITERATIONS = 200_000


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ITERATIONS)
    return base64.b64encode(salt).decode() + "$" + base64.b64encode(digest).decode()


def verify_password(password: str, stored: str) -> bool:
    try:
        salt_b64, _ = stored.split("$", 1)
        salt = base64.b64decode(salt_b64)
    except (ValueError, binascii.Error):
        return False
    return hmac.compare_digest(hash_password(password, salt), stored)


def _sign(body: bytes) -> str:
    return hmac.new(settings.secret_key.encode(), body, hashlib.sha256).hexdigest()


def create_token(user_id: int) -> str:
    claims = {"uid": user_id, "exp": int(time.time()) + settings.token_ttl_seconds}
    body = base64.urlsafe_b64encode(json.dumps(claims).encode())
    return body.decode() + "." + _sign(body)


def verify_token(token: str) -> int | None:
    try:
        body, sig = token.rsplit(".", 1)
    except ValueError:
        return None
    if not hmac.compare_digest(_sign(body.encode()), sig):
        return None
    try:
        data = json.loads(base64.urlsafe_b64decode(body.encode()))
        if int(data["exp"]) < time.time():
            return None
        return int(data["uid"])
    except (ValueError, KeyError, TypeError, binascii.Error):
        return None
