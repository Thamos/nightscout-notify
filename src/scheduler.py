"""Timezone-aware evening & morning scheduler with graceful shutdown and retries."""

from __future__ import annotations

import logging
import signal
import threading
from datetime import date, datetime, timedelta
from typing import Callable

from .analyzer import CheckSlot
from .config import Config

logger = logging.getLogger(__name__)


def next_scheduled_run(
    config: Config,
    now: datetime | None = None,
    completed: set[tuple[date, CheckSlot]] | None = None,
) -> tuple[datetime, CheckSlot]:
    """Return the next (scheduled_local_datetime, slot) strictly after or at `now`."""
    tz = config.tz
    now_local = (now or datetime.now(tz)).astimezone(tz)
    done = completed or set()

    candidates: list[tuple[datetime, CheckSlot]] = []
    for day_offset in (0, 1, 2):
        d = now_local.date() + timedelta(days=day_offset)
        for slot, check_time in (
            ("morning", config.morning_check_time),
            ("evening", config.evening_check_time),
        ):
            if (d, slot) in done:
                continue
            dt = datetime.combine(d, check_time, tzinfo=tz)
            if dt >= now_local:
                candidates.append((dt, slot))

    candidates.sort(key=lambda pair: pair[0])
    return candidates[0]


def run_daemon(
    config: Config,
    run_check_fn: Callable[[CheckSlot], None],
    *,
    max_retries: int = 3,
    retry_delay_seconds: int = 60,
) -> None:
    """Run the scheduled evening + morning check loop until SIGINT/SIGTERM."""
    stop_event = threading.Event()

    def _handle_stop(signum: int, _frame: object) -> None:
        logger.info("Received signal %s, shutting down scheduler...", signum)
        stop_event.set()

    signal.signal(signal.SIGINT, _handle_stop)
    signal.signal(signal.SIGTERM, _handle_stop)

    completed: set[tuple[date, CheckSlot]] = set()
    logger.info(
        "Scheduler started (tz=%s, morning=%s, evening=%s, workdays=%s, work_end=%s)",
        config.timezone_name,
        config.morning_check_time.strftime("%H:%M"),
        config.evening_check_time.strftime("%H:%M"),
        config.work_days,
        config.work_end_time.strftime("%H:%M"),
    )

    while not stop_event.is_set():
        target_dt, slot = next_scheduled_run(config, completed=completed)
        now_local = datetime.now(config.tz)
        wait_seconds = max(0.0, (target_dt - now_local).total_seconds())

        logger.info(
            "Next check: %s (%s) in %.1f minutes",
            target_dt.strftime("%Y-%m-%d %H:%M %Z"),
            slot,
            wait_seconds / 60.0,
        )

        # Wait in chunks so clock/DST shifts stay accurate and shutdown is instant
        while wait_seconds > 0 and not stop_event.is_set():
            sleep_chunk = min(wait_seconds, 60.0)
            stop_event.wait(timeout=sleep_chunk)
            now_local = datetime.now(config.tz)
            wait_seconds = (target_dt - now_local).total_seconds()

        if stop_event.is_set():
            break

        # Mark this (date, slot) done so we never double-fire on the same scheduled run
        completed.add((target_dt.date(), slot))
        # Prune old entries
        cutoff = target_dt.date() - timedelta(days=3)
        completed = {item for item in completed if item[0] >= cutoff}

        for attempt in range(1, max_retries + 1):
            try:
                logger.info("Running scheduled %s check (attempt %d/%d)...", slot, attempt, max_retries)
                run_check_fn(slot)
                break
            except Exception as exc:  # noqa: BLE001
                logger.error(
                    "Scheduled %s check failed (attempt %d/%d): %s",
                    slot,
                    attempt,
                    max_retries,
                    exc,
                )
                if attempt < max_retries and not stop_event.is_set():
                    stop_event.wait(timeout=retry_delay_seconds)

    logger.info("Scheduler stopped cleanly.")
