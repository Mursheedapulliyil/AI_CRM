"""One-time passes for the live chat connection.

A browser cannot attach an Authorization header to a WebSocket, so the website first asks the normal API (with the
usual login token) for a pass, then opens the connection with it. The pass lives ~30 seconds and works exactly once,
so even if it ends up in a log it is useless.

The "already used" list is kept in this server's memory. That is enough for one server; with several servers it would
move to a shared store such as Redis (noted in the docs as a known limit).
"""
import threading
import time
import uuid
from typing import Optional

import jwt

from app.core.security import WS_TICKET_TYPE, create_ws_ticket, decode_access_token

_used: dict[str, float] = {}  # pass id -> the moment the pass would have expired anyway
_lock = threading.Lock()


def issue(customer_id: uuid.UUID) -> str:
    return create_ws_ticket(customer_id)


def redeem(ticket: str) -> Optional[uuid.UUID]:
    """Returns the customer id the pass was issued for, or None if it is invalid, expired, the wrong kind, or already used."""
    try:
        payload = decode_access_token(ticket)
    except jwt.PyJWTError:
        return None
    if payload.get("typ") != WS_TICKET_TYPE or not payload.get("jti"):
        return None
    try:
        customer_id = uuid.UUID(str(payload["sub"]))
    except ValueError:
        return None

    now = time.time()
    with _lock:
        for jti in [j for j, exp in _used.items() if exp < now]:  # forget passes that have expired; they cannot be replayed
            del _used[jti]
        if payload["jti"] in _used:
            return None
        _used[payload["jti"]] = float(payload["exp"])
    return customer_id
