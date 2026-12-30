"""HMAC-SHA256 webhook signing and replay-window verification.

Signature is computed over ``f"{timestamp}.{raw_body}"`` and transmitted as
``X-Signature: v1=<hex>`` together with ``X-Timestamp: <unix_seconds>``.
"""

import hashlib
import hmac
import time

from app.config import settings
from app.errors import InvalidSignatureError, SignatureReplayError

SIGNATURE_PREFIX = "v1="


def canonical_message(timestamp: str | int, body: bytes) -> bytes:
    return f"{timestamp}.".encode("ascii") + body


def sign_payload(
    body: bytes,
    *,
    secret: str | None = None,
    timestamp: str | int | None = None,
) -> tuple[str, str]:
    """Return ``(signature_header, timestamp_header)`` for the given raw body."""
    ts = str(int(time.time())) if timestamp is None else str(timestamp)
    key = (secret or settings.webhook_secret).encode("utf-8")
    digest = hmac.new(key, canonical_message(ts, body), hashlib.sha256).hexdigest()
    return f"{SIGNATURE_PREFIX}{digest}", ts


def signature_headers(body: bytes, *, secret: str | None = None) -> dict[str, str]:
    signature, timestamp = sign_payload(body, secret=secret)
    return {"X-Signature": signature, "X-Timestamp": timestamp}


def verify_signature(
    body: bytes,
    signature: str | None,
    timestamp: str | None,
    *,
    secret: str | None = None,
    replay_window_seconds: int | None = None,
    now: int | None = None,
) -> int:
    """Verify signature and replay window; returns the verified integer timestamp."""
    if not signature or not timestamp:
        raise InvalidSignatureError("Missing X-Signature or X-Timestamp header")

    try:
        ts = int(timestamp)
    except ValueError as exc:
        raise InvalidSignatureError("X-Timestamp must be unix seconds") from exc

    window = settings.replay_window_seconds if replay_window_seconds is None else replay_window_seconds
    current = int(time.time()) if now is None else now
    if abs(current - ts) > window:
        raise SignatureReplayError(f"Timestamp outside the {window}s replay window")

    expected = sign_payload(body, secret=secret, timestamp=ts)[0]
    if not hmac.compare_digest(expected, signature.strip()):
        raise InvalidSignatureError("Invalid webhook signature")

    return ts
