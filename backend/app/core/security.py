import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.core.config import settings

_hasher = PasswordHasher()  # Argon2id with the library's recommended defaults
_DUMMY_HASH = _hasher.hash("not-a-real-password")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: Optional[str]) -> bool:
    """Always runs one Argon2 check, even for an unknown user, so response time
    does not reveal whether an email address is registered."""
    try:
        _hasher.verify(password_hash or _DUMMY_HASH, password)
    except (VerificationError, InvalidHashError):
        return False
    return password_hash is not None


def password_needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def create_access_token(subject_id: uuid.UUID, token_type: str, role: Optional[str] = None) -> str:
    """token_type is 'customer' or 'staff', so one kind of token can never be used as the other."""
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": str(subject_id),
        "typ": token_type,
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_expire_minutes),
    }
    if role:
        payload["role"] = role
    return jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)


WS_TICKET_TYPE = "ws_chat"


def create_ws_ticket(customer_id: uuid.UUID) -> str:
    """A very short-lived, single-use pass for opening the live chat connection.

    It has its own token type, so it can never be used as a normal login token (and a login token cannot open the chat).
    The `jti` is a random id the server remembers once used, so the same ticket cannot be replayed."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(customer_id),
        "typ": WS_TICKET_TYPE,
        "jti": uuid.uuid4().hex,
        "iat": now,
        "exp": now + timedelta(seconds=settings.ws_ticket_seconds),
    }
    return jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict[str, Any]:
    """Raises jwt.PyJWTError if the token is invalid, expired or tampered with."""
    return jwt.decode(
        token,
        settings.secret_key,
        algorithms=[settings.jwt_algorithm],
        options={"require": ["exp", "sub", "typ"]},
    )
