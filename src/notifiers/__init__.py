"""Notifier factory and multi-provider dispatcher."""

from __future__ import annotations

import logging
from typing import Sequence

from ..config import Config
from .base import ConsoleNotifier, NotificationError, Notifier
from .callmebot import CallMeBotNotifier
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
        else:
            raise ValueError(
                f"Unknown notification provider {name!r}. "
                "Supported: signal, waha, callmebot, console"
            )
    return notifiers


def dispatch_message(notifiers: Sequence[Notifier], message: str) -> None:
    """Send message across all configured notifiers, raising if all fail."""
    errors: list[str] = []
    succeeded = 0
    for notifier in notifiers:
        try:
            notifier.send(message)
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
    "NotificationError",
    "Notifier",
    "SignalNotifier",
    "WahaNotifier",
    "build_notifiers",
    "dispatch_message",
]
