"""Gotify self-hosted push notification provider."""

from __future__ import annotations

import json
import logging
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .base import NotificationError, Notifier

logger = logging.getLogger(__name__)


class GotifyNotifier(Notifier):
    """Sends push notifications via a self-hosted Gotify server (`POST /message`)."""

    name = "gotify"

    def __init__(
        self,
        server_url: str,
        app_token: str,
        priority: int = 5,
        urgent_priority: int = 8,
        timeout_seconds: int = 20,
    ) -> None:
        if not server_url:
            raise ValueError("GOTIFY_URL is required for Gotify notifications")
        if not app_token:
            raise ValueError("GOTIFY_APP_TOKEN is required for Gotify notifications")
        self.server_url = server_url.rstrip("/")
        self.app_token = app_token.strip()
        self.priority = priority
        self.urgent_priority = urgent_priority
        self.timeout_seconds = timeout_seconds

    def send(
        self,
        message: str,
        *,
        title: str | None = None,
        urgent: bool = False,
    ) -> None:
        url = f"{self.server_url}/message"
        effective_priority = self.urgent_priority if urgent else self.priority
        payload = {
            "title": title or "Nightscout Reminder",
            "message": message,
            "priority": effective_priority,
        }
        data = json.dumps(payload).encode("utf-8")
        req = Request(
            url,
            data=data,
            headers={
                "Content-Type": "application/json",
                "X-Gotify-Key": self.app_token,
                "User-Agent": "nightscout-notify/1.0",
            },
            method="POST",
        )
        try:
            with urlopen(req, timeout=self.timeout_seconds) as resp:
                status = getattr(resp, "status", 200)
                if status >= 300:
                    body = resp.read().decode("utf-8", errors="replace")
                    raise NotificationError(f"Gotify returned HTTP {status}: {body}")
        except HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise NotificationError(
                f"Gotify HTTP {exc.code}: {body or exc.reason}"
            ) from exc
        except URLError as exc:
            raise NotificationError(
                f"Could not connect to Gotify at {url}: {exc.reason}"
            ) from exc

        logger.info("Sent Gotify notification (priority=%d)", effective_priority)
