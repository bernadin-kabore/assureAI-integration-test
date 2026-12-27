import base64
import json
import time

from app.auth.security import _sign, create_token, hash_password, verify_password
from tests.conftest import register_and_login


def test_register_login_and_me(client):
    headers = register_and_login(client, "Mixed@Example.test")
    me = client.get("/api/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["email"] == "mixed@example.test"


def test_duplicate_email_rejected_case_insensitively(client):
    register_and_login(client, "dup@example.test")
    resp = client.post("/api/auth/register", json={"email": "DUP@example.test", "password": "pw-123456"})
    assert resp.status_code == 409


def test_registration_validates_input(client):
    assert client.post("/api/auth/register", json={"email": "not-an-email", "password": "pw-123456"}).status_code == 422
    assert client.post("/api/auth/register", json={"email": "s@example.test", "password": "short"}).status_code == 422


def test_wrong_password_and_unknown_user_are_indistinguishable(client):
    register_and_login(client, "u@example.test")
    wrong = client.post("/api/auth/login", json={"email": "u@example.test", "password": "wrong-password"})
    unknown = client.post("/api/auth/login", json={"email": "nobody@example.test", "password": "pw-123456"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_password_hashes_are_salted():
    first, second = hash_password("secret-pw"), hash_password("secret-pw")
    assert first != second
    assert verify_password("secret-pw", first)
    assert not verify_password("other-pw", first)
    assert not verify_password("secret-pw", "malformed")


def test_tampered_token_rejected(client, auth_headers):
    token = auth_headers["Authorization"].removeprefix("Bearer ")
    body, sig = token.rsplit(".", 1)
    forged_body = base64.urlsafe_b64encode(json.dumps({"uid": 999, "exp": int(time.time()) + 60}).encode()).decode()
    for bad in (f"{forged_body}.{sig}", f"{body}.{'0' * len(sig)}", "garbage", ""):
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {bad}"}).status_code == 401


def test_expired_token_rejected(client, auth_headers):
    body = base64.urlsafe_b64encode(json.dumps({"uid": 1, "exp": int(time.time()) - 1}).encode())
    expired = body.decode() + "." + _sign(body)
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired}"}).status_code == 401


def test_token_for_deleted_user_rejected(client):
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {create_token(424242)}"}).status_code == 401
