"""Pushover push notification provider (supports high & emergency priority)."""

from __future__ import annotations

import logging
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .base import NotificationError, Notifier

logger = logging.getLogger(__name__)


class PushoverNotifier(Notifier):
    """Sends push notifications via the official Pushover Messages API."""

    name = "pushover"
    endpoint = "https://api.pushover.net/1/messages.json"

    def __init__(
        self,
        app_token: str,
        user_key: str,
        device: str | None = None,
        sound: str | None = None,
        priority: int = 0,
        urgent_priority: int = 1,
        emergency_retry_seconds: int = 300,
        emergency_expire_seconds: int = 3600,
        timeout_seconds: int = 20,
    ) -> None:
        if not app_token:
            raise ValueError("PUSHOVER_APP_TOKEN is required for Pushover notifications")
        if not user_key:
            raise ValueError("PUSHOVER_USER_KEY is required for Pushover notifications")
        if not (-2 <= priority <= 2):
            raise ValueError(f"PUSHOVER_PRIORITY must be between -2 and 2, got {priority}")
        if not (-2 <= urgent_priority <= 2):
            raise ValueError(
                f"PUSHOVER_URGENT_PRIORITY must be between -2 and 2, got {urgent_priority}"
            )
        self.app_token = app_token.strip()
        self.user_key = user_key.strip()
        self.device = device.strip() if device else None
        self.sound = sound.strip() if sound else None
        self.priority = priority
        self.urgent_priority = urgent_priority
        self.emergency_retry_seconds = max(30, emergency_retry_seconds)
        self.emergency_expire_seconds = min(10800, max(60, emergency_expire_seconds))
        self.timeout_seconds = timeout_seconds

    def send(
        self,
        message: str,
        *,
        title: str | None = None,
        urgent: bool = False,
    ) -> None:
        effective_priority = self.urgent_priority if urgent else self.priority
        form: dict[str, str | int] = {
            "token": self.app_token,
            "user": self.user_key,
            "title": title or "Nightscout Reminder",
            "message": message,
            "priority": effective_priority,
        }
        if self.device:
            form["device"] = self.device
        if self.sound:
            form["sound"] = self.sound
        if effective_priority == 2:
            # Pushover requires retry (>=30s) and expire (<=10800s) for emergency priority
            form["retry"] = self.emergency_retry_seconds
            form["expire"] = self.emergency_expire_seconds

        data = urlencode(form).encode("utf-8")
        req = Request(
            self.endpoint,
            data=data,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": "nightscout-notify/1.0",
            },
            method="POST",
        )
        try:
            with urlopen(req, timeout=self.timeout_seconds) as resp:
                status = getattr(resp, "status", 200)
                if status >= 300:
                    body = resp.read().decode("utf-8", errors="replace")
                    raise NotificationError(f"Pushover returned HTTP {status}: {body}")
        except HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise NotificationError(
                f"Pushover HTTP {exc.code}: {body or exc.reason}"
            ) from exc
        except URLError as exc:
            raise NotificationError(
                f"Could not connect to Pushover: {exc.reason}"
            ) from exc

        logger.info("Sent Pushover notification (priority=%d)", effective_priority)
