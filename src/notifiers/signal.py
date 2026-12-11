"""Signal notification provider using self-hosted signal-cli-rest-api."""

from __future__ import annotations

import json
import logging
from typing import Sequence
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .base import NotificationError, Notifier

logger = logging.getLogger(__name__)


class SignalNotifier(Notifier):
    """Sends messages via bbernhard/signal-cli-rest-api (`POST /v2/send`)."""

    name = "signal"

    def __init__(
        self,
        api_url: str,
        sender_number: str,
        recipients: Sequence[str],
        timeout_seconds: int = 20,
    ) -> None:
        if not sender_number:
            raise ValueError("SIGNAL_SENDER_NUMBER is required for Signal notifications")
        if not recipients:
            raise ValueError("SIGNAL_RECIPIENTS is required for Signal notifications")
        self.api_url = api_url.rstrip("/")
        self.sender_number = sender_number
        self.recipients = tuple(recipients)
        self.timeout_seconds = timeout_seconds

    def send(
        self,
        message: str,
        *,
        title: str | None = None,
        urgent: bool = False,
    ) -> None:
        url = f"{self.api_url}/v2/send"
        payload = {
            "message": message,
            "number": self.sender_number,
            "recipients": list(self.recipients),
        }
        data = json.dumps(payload).encode("utf-8")
        req = Request(
            url,
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(req, timeout=self.timeout_seconds) as resp:
                status = getattr(resp, "status", 200)
                if status >= 300:
                    body = resp.read().decode("utf-8", errors="replace")
                    raise NotificationError(f"Signal API returned HTTP {status}: {body}")
        except HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise NotificationError(
                f"Signal API HTTP {exc.code}: {body or exc.reason}"
            ) from exc
        except URLError as exc:
            raise NotificationError(
                f"Could not connect to Signal API at {url}: {exc.reason}"
            ) from exc

        logger.info("Sent Signal notification to %d recipient(s)", len(self.recipients))
