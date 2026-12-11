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
    def send(self, message: str) -> None:
        """Deliver a plain-text notification message."""


class ConsoleNotifier(Notifier):
    """Prints notifications to stdout (handy for dry-runs and local testing)."""

    name = "console"

    def send(self, message: str) -> None:
        print("=" * 60)
        print(message)
        print("=" * 60)
        logger.info("Delivered notification via console")
