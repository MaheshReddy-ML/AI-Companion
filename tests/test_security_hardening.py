from types import SimpleNamespace
from datetime import timedelta

import jwt
import pytest
from fastapi import HTTPException

from app.config import settings
from app.database import utc_now
from app.http_security import client_ip
from app.rate_limit import _client_identity, rate_limit
from app.security import create_access_token, decode_access_token, verify_password


@pytest.fixture(autouse=True)
def isolated_signing_key(monkeypatch):
    monkeypatch.setattr(settings, "secret_key", "isolated-test-signing-key-with-at-least-32-bytes")


def request(token="", forwarded=""):
    return SimpleNamespace(headers={"authorization": f"Bearer {token}", "x-forwarded-for": forwarded}, client=SimpleNamespace(host="127.0.0.1"))


def test_rotating_invalid_bearers_cannot_bypass_login_limit(monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    monkeypatch.setattr(settings, "redis_url", "")
    limiter = rate_limit(2, 300, "auth-hardening-test")
    limiter(request("random-one"))
    limiter(request(create_access_token("signed-account")))
    with pytest.raises(HTTPException) as caught:
        limiter(request("random-three"))
    assert caught.value.status_code == 429
    assert int(caught.value.headers["Retry-After"]) > 0


def test_invalid_tokens_share_ip_and_renewed_tokens_share_account():
    assert _client_identity(request("fake-one")) == _client_identity(request("fake-two"))
    assert _client_identity(request(create_access_token("same", 0))) == _client_identity(request(create_access_token("same", 1)))


def test_proxy_chain_does_not_trust_client_supplied_leftmost_address(monkeypatch):
    monkeypatch.setattr(settings, "trust_proxy_headers", True)
    monkeypatch.setattr(settings, "trusted_proxy_cidrs", "127.0.0.1/32,10.0.0.0/8")
    assert client_ip(request(forwarded="192.0.2.99, 198.51.100.8, 10.0.0.2")) == "198.51.100.8"
    assert client_ip(request(forwarded="192.0.2.99, invalid")) == "127.0.0.1"


@pytest.mark.parametrize("claims", [{"sub": "account"}, {"exp": 9999999999}, {"sub": "account", "exp": 9999999999, "tv": "bad"}, {"sub": "account", "exp": 9999999999, "tv": -1}])
def test_invalid_session_claims_fail_with_401(claims):
    token = jwt.encode(claims, settings.secret_key, algorithm=settings.jwt_algorithm)
    with pytest.raises(HTTPException) as caught:
        decode_access_token(token)
    assert caught.value.status_code == 401


def test_expired_session_is_rejected():
    token = jwt.encode({"sub": "account", "exp": utc_now() - timedelta(seconds=1)}, settings.secret_key, algorithm=settings.jwt_algorithm)
    with pytest.raises(HTTPException):
        decode_access_token(token)


def test_corrupt_password_hash_fails_closed():
    assert verify_password("password", "bcrypt_sha256$corrupt") is False


@pytest.mark.parametrize("declared,chunks", [(b"99", [b"a"]), (b"0", [b"1234", b"56789"]), (b"2", [b"123456789"])])
def test_body_limit_rejects_declared_chunked_and_underreported_payloads(declared, chunks):
    import asyncio
    from app.request_limits import RequestBodyLimitMiddleware
    sent = []
    entered = []

    async def downstream(scope, receive, send):
        entered.append(True)

    async def receive():
        chunk = chunks.pop(0)
        return {"type": "http.request", "body": chunk, "more_body": bool(chunks)}

    async def send(message):
        sent.append(message)

    asyncio.run(RequestBodyLimitMiddleware(downstream, max_bytes=8)({"type": "http", "method": "POST", "headers": [(b"content-length", declared)]}, receive, send))
    assert not entered
    assert sent[0]["status"] == 413


def test_body_limit_preserves_valid_chunks():
    import asyncio
    from app.request_limits import RequestBodyLimitMiddleware
    chunks = [b"1234", b"5678"]
    received = []

    async def downstream(scope, receive, send):
        received.append(await receive())

    async def receive():
        chunk = chunks.pop(0)
        return {"type": "http.request", "body": chunk, "more_body": bool(chunks)}

    asyncio.run(RequestBodyLimitMiddleware(downstream, max_bytes=8)({"type": "http", "method": "PATCH", "headers": []}, receive, None))
    assert received == [{"type": "http.request", "body": b"12345678", "more_body": False}]


def test_image_upload_requires_a_decodable_matching_format():
    from io import BytesIO
    from PIL import Image
    from app.services.attachments import _is_valid_payload
    output = BytesIO()
    Image.new("RGB", (2, 2)).save(output, format="PNG")
    assert _is_valid_payload("image/png", output.getvalue())
    assert not _is_valid_payload("image/jpeg", output.getvalue())
    assert not _is_valid_payload("image/png", output.getvalue()[:20])
    assert not _is_valid_payload("text/plain", b"binary\x00payload")
    assert _is_valid_payload("text/plain", "Hello, Emora 🌿".encode())


def test_stock_greeting_question_with_emoji_is_removed():
    from app.services.companion_chat import _clean_reply
    assert _clean_reply("Hi there! How can I help you today? 😊") == "Hi there!"
    assert _clean_reply("What did you change in the code? 😊") == "What did you change in the code? 😊"
