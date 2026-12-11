"""CLI entrypoint for nightscout-notify."""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime

from .analyzer import CheckSlot, analyze_snapshot
from .config import Config, load_dotenv
from .formatter import format_alert_message, format_status_summary
from .nightscout import NightscoutClient
from .notifiers import ConsoleNotifier, build_notifiers, dispatch_message
from .scheduler import run_daemon

logger = logging.getLogger("nightscout_notify")


def _configure_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def _infer_slot(config: Config) -> CheckSlot:
    now_local = datetime.now(config.tz)
    return "evening" if now_local.hour >= 13 else "morning"


def _build_client(config: Config) -> NightscoutClient:
    return NightscoutClient(
        base_url=config.nightscout_url,
        token=config.nightscout_token,
        api_secret=config.nightscout_api_secret,
        timeout_seconds=config.nightscout_timeout_seconds,
        pod_reservoir_cap_at_50=config.pod_reservoir_cap_at_50,
    )


def execute_check(
    config: Config,
    slot: CheckSlot,
    *,
    dry_run: bool = False,
    force_send_non_workday: bool = False,
) -> int:
    """Fetch Nightscout snapshot, analyze, and notify if needed."""
    client = _build_client(config)
    snapshot = client.fetch_snapshot(
        pod_enabled=config.pod_enabled,
        pod_event_types=config.pod_event_types,
        sensor_enabled=config.sensor_enabled,
        sensor_event_types=config.sensor_event_types,
        insulin_prediction_enabled=config.insulin_prediction_enabled,
        insulin_lookback_days=config.insulin_lookback_days,
    )
    report = analyze_snapshot(snapshot, config, slot=slot)

    for warning in report.warnings:
        logger.warning(warning)

    if not report.window.should_run and not force_send_non_workday:
        logger.info(
            "Skipping %s check because %s is a non-workday and CHECK_ON_NON_WORKDAYS=false.",
            slot,
            report.window.target_date,
        )
        return 0

    message = format_alert_message(report, config)
    if message is None:
        logger.info(
            "All clear for %s check (horizon %s) — no notification needed.",
            slot,
            report.window.horizon.strftime("%Y-%m-%d %H:%M %Z"),
        )
        if dry_run:
            print(format_status_summary(report, config))
        return 0

    title = (
        "Nightscout Erinnerung" if config.message_language == "de" else "Nightscout Reminder"
    )
    if dry_run:
        logger.info("Dry-run enabled; printing alert message instead of sending:")
        ConsoleNotifier().send(message, title=title, urgent=report.has_critical)
        return 0

    notifiers = build_notifiers(config)
    dispatch_message(notifiers, message, title=title, urgent=report.has_critical)
    return 0


def cmd_status(config: Config, slot: CheckSlot | None) -> int:
    effective_slot = slot or _infer_slot(config)
    client = _build_client(config)
    snapshot = client.fetch_snapshot(
        pod_enabled=config.pod_enabled,
        pod_event_types=config.pod_event_types,
        sensor_enabled=config.sensor_enabled,
        sensor_event_types=config.sensor_event_types,
        insulin_prediction_enabled=config.insulin_prediction_enabled,
        insulin_lookback_days=config.insulin_lookback_days,
    )
    report = analyze_snapshot(snapshot, config, slot=effective_slot)
    print(format_status_summary(report, config))
    alert_preview = format_alert_message(report, config)
    if alert_preview:
        print("\nAlert message preview:")
        print("-" * 60)
        print(alert_preview)
    else:
        print("\nNo alert would be sent right now.")
    return 0


def cmd_test_notify(config: Config, custom_message: str | None) -> int:
    if custom_message:
        msg = custom_message
    elif config.message_language == "de":
        msg = "Test-Nachricht von Nightscout Notify! Deine Erinnerungen funktionieren. ✅"
    else:
        msg = "Test message from Nightscout Notify! Your reminders are working. ✅"

    notifiers = build_notifiers(config)
    title = (
        "Nightscout Notify Test"
        if config.message_language == "en"
        else "Nightscout Notify Test"
    )
    dispatch_message(notifiers, msg, title=title, urgent=False)
    logger.info("Test notification sent successfully via: %s", ", ".join(n.name for n in notifiers))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="nightscout-notify",
        description="Check Nightscout for Omnipod/Dexcom expiration & low insulin before work.",
    )
    parser.add_argument(
        "--env-file",
        default=".env",
        help="Path to .env file (default: .env if present)",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable debug logging")

    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("daemon", help="Run the continuous evening + morning scheduler")

    check_p = subparsers.add_parser("check", help="Run a single check right now")
    check_p.add_argument(
        "--slot",
        choices=("evening", "morning"),
        default=None,
        help="Check slot to evaluate (default: inferred from current hour)",
    )
    check_p.add_argument(
        "--dry-run",
        action="store_true",
        help="Print what would be sent without actually sending notifications",
    )

    status_p = subparsers.add_parser("status", help="Show full Nightscout device & insulin status")
    status_p.add_argument(
        "--slot",
        choices=("evening", "morning"),
        default=None,
        help="Check slot for horizon preview (default: inferred from current hour)",
    )

    test_p = subparsers.add_parser("test-notify", help="Send a test message to configured providers")
    test_p.add_argument("--message", default=None, help="Custom test message text")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    _configure_logging(verbose=args.verbose)

    load_dotenv(args.env_file)
    try:
        config = Config.from_env()
    except ValueError as exc:
        logger.error("Configuration error: %s", exc)
        return 2

    if args.command == "daemon":
        # Validate notifier configuration eagerly at startup so misconfigurations are caught immediately
        try:
            build_notifiers(config)
        except ValueError as exc:
            logger.error("Notifier configuration error: %s", exc)
            return 2
        run_daemon(config, lambda slot: execute_check(config, slot))
        return 0

    if args.command == "check":
        slot = args.slot or _infer_slot(config)
        return execute_check(config, slot, dry_run=args.dry_run)

    if args.command == "status":
        return cmd_status(config, args.slot)

    if args.command == "test-notify":
        return cmd_test_notify(config, args.message)

    return 1


if __name__ == "__main__":
    sys.exit(main())
