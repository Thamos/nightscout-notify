"""WhatsApp notification provider using self-hosted WAHA (WhatsApp HTTP API)."""

from __future__ import annotations

import json
import logging
import re
from typing import Sequence
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .base import NotificationError, Notifier

logger = logging.getLogger(__name__)


def normalize_waha_chat_id(recipient: str) -> str:
    """Convert a phone number like '+49 170 1234567' into WAHA chatId '491701234567@c.us'."""
    cleaned = recipient.strip()
    if "@" in cleaned:
        return cleaned
    digits = re.sub(r"\D+", "", cleaned)
    if not digits:
        raise ValueError(f"Invalid WAHA recipient: {recipient!r}")
    return f"{digits}@c.us"


class WahaNotifier(Notifier):
    """Sends WhatsApp messages via self-hosted WAHA (`POST /api/sendText`)."""

    name = "waha"

    def __init__(
        self,
        api_url: str,
        recipients: Sequence[str],
        session: str = "default",
        api_key: str | None = None,
        timeout_seconds: int = 20,
    ) -> None:
        if not recipients:
            raise ValueError("WAHA_RECIPIENTS is required for WAHA WhatsApp notifications")
        self.api_url = api_url.rstrip("/")
        self.chat_ids = tuple(normalize_waha_chat_id(r) for r in recipients)
        self.session = session
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds

    def send(
        self,
        message: str,
        *,
        title: str | None = None,
        urgent: bool = False,
    ) -> None:
        url = f"{self.api_url}/api/sendText"
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["X-Api-Key"] = self.api_key

        for chat_id in self.chat_ids:
            payload = {
                "session": self.session,
                "chatId": chat_id,
                "text": message,
            }
            data = json.dumps(payload).encode("utf-8")
            req = Request(url, data=data, headers=headers, method="POST")
            try:
                with urlopen(req, timeout=self.timeout_seconds) as resp:
                    status = getattr(resp, "status", 200)
                    if status >= 300:
                        body = resp.read().decode("utf-8", errors="replace")
                        raise NotificationError(f"WAHA API returned HTTP {status}: {body}")
            except HTTPError as exc:
                body = exc.read().decode("utf-8", errors="replace")
                raise NotificationError(
                    f"WAHA API HTTP {exc.code} for {chat_id}: {body or exc.reason}"
                ) from exc
            except URLError as exc:
                raise NotificationError(
                    f"Could not connect to WAHA API at {url}: {exc.reason}"
                ) from exc

        logger.info("Sent WAHA WhatsApp notification to %d recipient(s)", len(self.chat_ids))
