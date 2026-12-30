"""HMAC-SHA256 signing, replay window and webhook endpoints."""

import json
import time

import pytest

from app.errors import InvalidSignatureError, SignatureReplayError
from app.security import sign_payload, signature_headers, verify_signature


def test_sign_and_verify_roundtrip():
    body = b'{"event_id":"evt-1","amount":"10.0000"}'
    signature, timestamp = sign_payload(body, secret="s3cr3t", timestamp=1700000000)
    assert signature.startswith("v1=")
    assert (
        verify_signature(body, signature, timestamp, secret="s3cr3t", replay_window_seconds=300, now=1700000100)
        == 1700000000
    )


def test_tampered_body_and_wrong_secret_rejected():
    body = b'{"amount":"10.0000"}'
    headers = signature_headers(body, secret="right")
    with pytest.raises(InvalidSignatureError):
        verify_signature(b'{"amount":"99.0000"}', headers["X-Signature"], headers["X-Timestamp"], secret="right")
    with pytest.raises(InvalidSignatureError):
        verify_signature(body, headers["X-Signature"], headers["X-Timestamp"], secret="wrong")
    with pytest.raises(InvalidSignatureError):
        verify_signature(body, None, headers["X-Timestamp"], secret="right")


def test_replay_window_enforced():
    now = int(time.time())
    signature, timestamp = sign_payload(b"payload", secret="s3cr3t", timestamp=now - 400)
    with pytest.raises(SignatureReplayError):
        verify_signature(b"payload", signature, timestamp, secret="s3cr3t", replay_window_seconds=300)
    assert verify_signature(b"payload", signature, timestamp, secret="s3cr3t", replay_window_seconds=600) == int(
        timestamp
    )


def test_webhook_verify_endpoint(client):
    body = json.dumps({"event_id": "evt-1", "event_type": "transfer.completed", "data": {}}).encode()
    headers = signature_headers(body, secret="test-webhook-secret")
    ok = client.post("/api/v1/webhooks/verify", content=body, headers=headers)
    assert ok.status_code == 200
    assert ok.json()["valid"] is True

    bad = client.post("/api/v1/webhooks/verify", content=b"{}", headers=headers)
    assert bad.status_code == 401
    assert bad.json()["error"]["code"] == "invalid_signature"


def test_webhook_events_endpoint_dedupes(client):
    body = json.dumps({"event_id": "evt-abc", "event_type": "transfer.completed", "data": {"transfer_id": 1}}).encode()
    headers = signature_headers(body, secret="test-webhook-secret")

    first = client.post("/api/v1/webhooks/events", content=body, headers=headers)
    assert first.status_code == 202
    assert first.json()["event_id"] == "evt-abc"
    assert first.json()["status"] == "verified"

    replay = client.post("/api/v1/webhooks/events", content=body, headers=headers)
    assert replay.status_code == 200
    assert replay.headers.get("X-Idempotent-Replay") == "true"
    assert replay.json()["id"] == first.json()["id"]
