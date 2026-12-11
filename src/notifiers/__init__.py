"""Notifier factory and multi-provider dispatcher."""

from __future__ import annotations

import logging
from typing import Sequence

from ..config import Config
from .base import ConsoleNotifier, NotificationError, Notifier
from .callmebot import CallMeBotNotifier
from .gotify import GotifyNotifier
from .ntfy import NtfyNotifier
from .pushover import PushoverNotifier
from .signal import SignalNotifier
from .waha import WahaNotifier

logger = logging.getLogger(__name__)


def build_notifiers(config: Config) -> list[Notifier]:
    """Instantiate all enabled notification providers from Config."""
    notifiers: list[Notifier] = []
    for name in config.notify_providers:
        if name == "console":
            notifiers.append(ConsoleNotifier())
        elif name == "signal":
            notifiers.append(
                SignalNotifier(
                    api_url=config.signal_api_url,
                    sender_number=config.signal_sender_number or "",
                    recipients=config.signal_recipients,
                )
            )
        elif name == "waha":
            notifiers.append(
                WahaNotifier(
                    api_url=config.waha_api_url,
                    recipients=config.waha_recipients,
                    session=config.waha_session,
                    api_key=config.waha_api_key,
                )
            )
        elif name == "callmebot":
            notifiers.append(
                CallMeBotNotifier(
                    phone=config.callmebot_phone or "",
                    api_key=config.callmebot_api_key or "",
                )
            )
        elif name == "ntfy":
            notifiers.append(
                NtfyNotifier(
                    topic=config.ntfy_topic or "",
                    server_url=config.ntfy_url,
                    token=config.ntfy_token,
                    username=config.ntfy_username,
                    password=config.ntfy_password,
                    priority=config.ntfy_priority,
                    urgent_priority=config.ntfy_urgent_priority,
                )
            )
        elif name == "pushover":
            notifiers.append(
                PushoverNotifier(
                    app_token=config.pushover_app_token or "",
                    user_key=config.pushover_user_key or "",
                    device=config.pushover_device,
                    sound=config.pushover_sound,
                    priority=config.pushover_priority,
                    urgent_priority=config.pushover_urgent_priority,
                )
            )
        elif name == "gotify":
            notifiers.append(
                GotifyNotifier(
                    server_url=config.gotify_url or "",
                    app_token=config.gotify_app_token or "",
                    priority=config.gotify_priority,
                    urgent_priority=config.gotify_urgent_priority,
                )
            )
        else:
            raise ValueError(
                f"Unknown notification provider {name!r}. "
                "Supported: signal, waha, callmebot, ntfy, pushover, gotify, console"
            )
    return notifiers


def dispatch_message(
    notifiers: Sequence[Notifier],
    message: str,
    *,
    title: str | None = None,
    urgent: bool = False,
) -> None:
    """Send message across all configured notifiers, raising if all fail."""
    errors: list[str] = []
    succeeded = 0
    for notifier in notifiers:
        try:
            notifier.send(message, title=title, urgent=urgent)
            succeeded += 1
        except Exception as exc:  # noqa: BLE001
            logger.error("Notifier %r failed: %s", notifier.name, exc)
            errors.append(f"{notifier.name}: {exc}")

    if succeeded == 0 and errors:
        raise NotificationError(
            "All notification providers failed: " + "; ".join(errors)
        )


__all__ = [
    "CallMeBotNotifier",
    "ConsoleNotifier",
    "GotifyNotifier",
    "NotificationError",
    "Notifier",
    "NtfyNotifier",
    "PushoverNotifier",
    "SignalNotifier",
    "WahaNotifier",
    "build_notifiers",
    "dispatch_message",
]
