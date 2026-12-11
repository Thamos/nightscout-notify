"""WhatsApp notification provider using CallMeBot webhook."""

from __future__ import annotations

import logging
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .base import NotificationError, Notifier

logger = logging.getLogger(__name__)


class CallMeBotNotifier(Notifier):
    """Sends WhatsApp messages via CallMeBot's simple HTTP endpoint."""

    name = "callmebot"
    endpoint = "https://api.callmebot.com/whatsapp.php"

    def __init__(
        self,
        phone: str,
        api_key: str,
        timeout_seconds: int = 20,
    ) -> None:
        if not phone:
            raise ValueError("CALLMEBOT_PHONE is required for CallMeBot notifications")
        if not api_key:
            raise ValueError("CALLMEBOT_API_KEY is required for CallMeBot notifications")
        # CallMeBot accepts digits with optional leading '+'
        cleaned_phone = re.sub(r"[^\d+]+", "", phone.strip())
        self.phone = cleaned_phone
        self.api_key = api_key.strip()
        self.timeout_seconds = timeout_seconds

    def send(
        self,
        message: str,
        *,
        title: str | None = None,
        urgent: bool = False,
    ) -> None:
        query = urlencode(
            {
                "phone": self.phone,
                "text": message,
                "apikey": self.api_key,
            }
        )
        url = f"{self.endpoint}?{query}"
        req = Request(url, headers={"User-Agent": "nightscout-notify/1.0"}, method="GET")
        try:
            with urlopen(req, timeout=self.timeout_seconds) as resp:
                status = getattr(resp, "status", 200)
                body = resp.read().decode("utf-8", errors="replace")
                if status >= 300:
                    raise NotificationError(f"CallMeBot HTTP {status}: {body}")
                if "error" in body.lower() and "queued" not in body.lower():
                    raise NotificationError(f"CallMeBot rejected message: {body.strip()}")
        except HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise NotificationError(
                f"CallMeBot HTTP {exc.code}: {body or exc.reason}"
            ) from exc
        except URLError as exc:
            raise NotificationError(
                f"Could not connect to CallMeBot: {exc.reason}"
            ) from exc

        logger.info("Sent CallMeBot WhatsApp notification")
