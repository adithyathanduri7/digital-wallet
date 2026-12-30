"""Durable signed webhook delivery with exponential-backoff retries."""

import asyncio
import json
import uuid
from datetime import timedelta

import httpx
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import SessionLocal
from app.metrics import metrics
from app.models import WebhookDelivery, utcnow
from app.schemas import WebhookDeliveryOut
from app.security import signature_headers


class WebhookDispatcher:
    def __init__(self, *, max_attempts: int | None = None) -> None:
        self.max_attempts = max_attempts or settings.webhook_max_attempts

    def enqueue(
        self,
        db: Session,
        event_type: str,
        payload: dict,
        *,
        event_id: str | None = None,
        target_url: str | None = None,
    ) -> WebhookDelivery:
        delivery = WebhookDelivery(
            event_id=event_id or f"evt-{uuid.uuid4().hex}",
            event_type=event_type,
            target_url=(settings.webhook_target_url if target_url is None else target_url),
            payload=payload,
            status="pending",
        )
        db.add(delivery)
        db.flush()
        return delivery

    async def deliver_due(self, client: httpx.AsyncClient, *, batch_size: int = 20) -> int:
        """Deliver pending webhooks whose backoff has elapsed; returns attempted count."""
        now = utcnow()
        with SessionLocal() as db:
            due = (
                db.execute(
                    select(WebhookDelivery)
                    .where(
                        WebhookDelivery.status == "pending",
                        WebhookDelivery.target_url != "",
                        or_(
                            WebhookDelivery.next_retry_at.is_(None),
                            WebhookDelivery.next_retry_at <= now,
                        ),
                    )
                    .order_by(WebhookDelivery.id.asc())
                    .limit(batch_size)
                )
                .scalars()
                .all()
            )

            for delivery in due:
                body = json.dumps(
                    {
                        "event_id": delivery.event_id,
                        "event_type": delivery.event_type,
                        "data": delivery.payload,
                    },
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode("utf-8")
                headers = signature_headers(body)
                headers.update(
                    {
                        "Content-Type": "application/json",
                        "X-Event-Id": delivery.event_id,
                        "X-Event-Type": delivery.event_type,
                    }
                )
                delivery.attempts += 1
                try:
                    response = await client.post(delivery.target_url, content=body, headers=headers)
                    delivered = 200 <= response.status_code < 300
                    delivery.last_status_code = response.status_code
                    error = None if delivered else f"HTTP {response.status_code}"
                except httpx.HTTPError as exc:
                    delivered = False
                    delivery.last_status_code = None
                    error = str(exc)[:512]

                if delivered:
                    delivery.status = "delivered"
                    delivery.delivered_at = utcnow()
                    delivery.next_retry_at = None
                    delivery.last_error = None
                elif delivery.attempts >= self.max_attempts:
                    delivery.status = "failed"
                    delivery.next_retry_at = None
                    delivery.last_error = error
                else:
                    backoff = 2**delivery.attempts
                    delivery.status = "pending"
                    delivery.next_retry_at = utcnow() + timedelta(seconds=backoff)
                    delivery.last_error = error
                metrics.inc(
                    "wallet_webhook_deliveries_total",
                    result="delivered" if delivered else "failed",
                )
            if due:
                db.commit()
        return len(due)

    async def run_forever(self, stop_event: asyncio.Event) -> None:
        async with httpx.AsyncClient(timeout=settings.webhook_timeout_seconds) as client:
            while not stop_event.is_set():
                try:
                    await self.deliver_due(client)
                except Exception:
                    # Worker must never die because of a transient DB/network failure.
                    pass
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=settings.webhook_poll_seconds)
                except TimeoutError:
                    continue


def list_deliveries(db: Session, limit: int = 50) -> list[WebhookDeliveryOut]:
    rows = db.execute(select(WebhookDelivery).order_by(WebhookDelivery.id.desc()).limit(limit)).scalars().all()
    return [WebhookDeliveryOut.model_validate(row) for row in rows]


webhook_dispatcher = WebhookDispatcher()
