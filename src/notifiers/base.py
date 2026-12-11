"""Base notifier interface and console notifier."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod

logger = logging.getLogger(__name__)


class NotificationError(RuntimeError):
    """Raised when sending a notification fails."""


class Notifier(ABC):
    name: str

    @abstractmethod
    def send(
        self,
        message: str,
        *,
        title: str | None = None,
        urgent: bool = False,
    ) -> None:
        """Deliver a plain-text notification message."""


class ConsoleNotifier(Notifier):
    """Prints notifications to stdout (handy for dry-runs and local testing)."""

    name = "console"

    def send(
        self,
        message: str,
        *,
        title: str | None = None,
        urgent: bool = False,
    ) -> None:
        print("=" * 60)
        if title:
            tag = "[URGENT] " if urgent else ""
            print(f"{tag}{title}")
            print("-" * 60)
        print(message)
        print("=" * 60)
        logger.info("Delivered notification via console (urgent=%s)", urgent)
