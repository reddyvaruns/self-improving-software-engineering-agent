"""Password hashing and compact HS256 access tokens using the standard library."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
import uuid


def hash_password(password: str) -> str:
    if len(password) < 12:
        raise ValueError("Password must contain at least 12 characters")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310_000)
    return "pbkdf2_sha256$310000$" + _b64(salt) + "$" + _b64(digest)


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, rounds, salt, expected = encoded.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        iterations = int(rounds)
        salt_bytes, expected_bytes = _unb64(salt), _unb64(expected)
        if not 100_000 <= iterations <= 1_000_000 or len(salt_bytes) != 16 or len(expected_bytes) != 32:
            return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), salt_bytes, iterations)
        return hmac.compare_digest(actual, expected_bytes)
    except (ValueError, TypeError):
        return False


def issue_token(user_id: str, role: str, secret: str, expires_seconds: int) -> str:
    now = int(time.time())
    head = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    body = _b64(json.dumps({"sub": user_id, "role": role, "jti": str(uuid.uuid4()),
                            "iat": now, "exp": now + expires_seconds}, separators=(",", ":")).encode())
    signature = _b64(hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest())
    return f"{head}.{body}.{signature}"


def decode_token(token: str, secret: str) -> dict:
    try:
        if not isinstance(token, str) or len(token) > 8192:
            raise ValueError("invalid token size")
        head, body, signature = token.split(".")
        expected = _b64(hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(expected, signature):
            raise ValueError("invalid signature")
        header = json.loads(_unb64(head))
        claims = json.loads(_unb64(body))
        now = int(time.time())
        if (header.get("alg") != "HS256" or header.get("typ") != "JWT"
                or not isinstance(claims, dict) or not isinstance(claims.get("sub"), str)
                or not claims.get("sub")
                or ("jti" in claims and (not isinstance(claims.get("jti"), str) or not claims.get("jti")))
                or int(claims["exp"]) <= now
                or int(claims.get("iat", now)) > now + 60):
            raise ValueError("expired or unsupported token")
        return claims
    except Exception as exc:
        raise ValueError("Invalid or expired access token") from exc


def token_identifier(token: str, claims: dict) -> str:
    """Use the signed JTI, or a stable ID for still-valid pre-JTI tokens."""
    jti = claims.get("jti")
    return jti if isinstance(jti, str) and jti else str(uuid.uuid5(uuid.NAMESPACE_OID, token))


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode()


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
