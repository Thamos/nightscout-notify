"""ntfy push notification provider (supports ntfy.sh and self-hosted ntfy servers)."""

from __future__ import annotations

import base64
import json
import logging
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .base import NotificationError, Notifier

logger = logging.getLogger(__name__)

NTFY_PRIORITY_MAP: dict[str, int] = {
    "min": 1,
    "low": 2,
    "default": 3,
    "high": 4,
    "urgent": 5,
    "max": 5,
}


def parse_ntfy_priority(value: str | int, default: int = 3) -> int:
    if isinstance(value, int):
        if 1 <= value <= 5:
            return value
        raise ValueError(f"ntfy priority must be 1-5, got {value}")
    cleaned = str(value).strip().lower()
    if not cleaned:
        return default
    if cleaned.isdigit():
        num = int(cleaned)
        if 1 <= num <= 5:
            return num
        raise ValueError(f"ntfy priority must be 1-5, got {value!r}")
    if cleaned in NTFY_PRIORITY_MAP:
        return NTFY_PRIORITY_MAP[cleaned]
    raise ValueError(
        f"Invalid ntfy priority {value!r}; use 1-5 or min/low/default/high/urgent"
    )


class NtfyNotifier(Notifier):
    """Sends push notifications via ntfy's JSON publish endpoint (`POST /`)."""

    name = "ntfy"

    def __init__(
        self,
        topic: str,
        server_url: str = "https://ntfy.sh",
        token: str | None = None,
        username: str | None = None,
        password: str | None = None,
        priority: str | int = 3,
        urgent_priority: str | int = 4,
        timeout_seconds: int = 20,
    ) -> None:
        if not topic or not topic.strip():
            raise ValueError("NTFY_TOPIC is required for ntfy notifications")
        self.server_url = server_url.rstrip("/")
        self.topic = topic.strip().lstrip("/")
        self.token = token
        self.username = username
        self.password = password
        self.priority = parse_ntfy_priority(priority, default=3)
        self.urgent_priority = parse_ntfy_priority(urgent_priority, default=4)
        self.timeout_seconds = timeout_seconds

    def send(
        self,
        message: str,
        *,
        title: str | None = None,
        urgent: bool = False,
    ) -> None:
        payload = {
            "topic": self.topic,
            "title": title or "Nightscout Reminder",
            "message": message,
            "priority": self.urgent_priority if urgent else self.priority,
            "tags": ["rotating_light", "syringe"] if urgent else ["alarm_clock", "syringe"],
        }
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "nightscout-notify/1.0",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        elif self.username and self.password is not None:
            creds = f"{self.username}:{self.password}".encode("utf-8")
            encoded = base64.b64encode(creds).decode("ascii")
            headers["Authorization"] = f"Basic {encoded}"

        data = json.dumps(payload).encode("utf-8")
        req = Request(self.server_url, data=data, headers=headers, method="POST")
        try:
            with urlopen(req, timeout=self.timeout_seconds) as resp:
                status = getattr(resp, "status", 200)
                if status >= 300:
                    body = resp.read().decode("utf-8", errors="replace")
                    raise NotificationError(f"ntfy returned HTTP {status}: {body}")
        except HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise NotificationError(
                f"ntfy HTTP {exc.code}: {body or exc.reason}"
            ) from exc
        except URLError as exc:
            raise NotificationError(
                f"Could not connect to ntfy at {self.server_url}: {exc.reason}"
            ) from exc

        logger.info(
            "Sent ntfy notification to topic %r (priority=%d)",
            self.topic,
            payload["priority"],
        )
