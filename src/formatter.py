"""Human-friendly reminder & status message formatting (English & German)."""

from __future__ import annotations

from datetime import datetime, timedelta

from .analyzer import (
    AnalysisReport,
    DeviceExpirationStatus,
    InsulinForecastStatus,
)
from .config import Config


def _format_relative_time(target: datetime, now: datetime, lang: str) -> str:
    """Format a timestamp nicely as 'today 14:30', 'tomorrow 14:30', or 'Mon 14:30'."""
    t_local = target
    now_local = now
    hhmm = t_local.strftime("%H:%M")

    day_diff = (t_local.date() - now_local.date()).days
    if lang == "de":
        if day_diff == 0:
            return f"heute {hhmm}"
        if day_diff == 1:
            return f"morgen {hhmm}"
        if day_diff == -1:
            return f"gestern {hhmm}"
        weekdays_de = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
        return f"{weekdays_de[t_local.weekday()]} {t_local.strftime('%d.%m.')} {hhmm}"

    if day_diff == 0:
        return f"today {hhmm}"
    if day_diff == 1:
        return f"tomorrow {hhmm}"
    if day_diff == -1:
        return f"yesterday {hhmm}"
    return t_local.strftime("%a %d %b %H:%M")


def _format_duration_hours(hours: float, lang: str) -> str:
    total_minutes = int(round(abs(hours) * 60))
    days, rem_min = divmod(total_minutes, 1440)
    hrs, mins = divmod(rem_min, 60)

    if days > 0:
        unit_d = "T" if lang == "de" else "d"
        return f"{days}{unit_d} {hrs}h"
    if hrs > 0:
        return f"{hrs}h {mins:02d}m" if mins > 0 else f"{hrs}h"
    return f"{mins}m"


def _format_device_alert_line(
    status: DeviceExpirationStatus,
    now: datetime,
    lang: str,
) -> str:
    assert status.expires_at is not None
    icon = "🚨" if status.severity == "critical" else "⏰"
    exp_str = _format_relative_time(status.expires_at, now, lang)
    grace_str = (
        _format_relative_time(status.grace_ends_at, now, lang)
        if status.grace_ends_at is not None
        else None
    )

    if lang == "de":
        if status.hard_expired:
            return f"{icon} {status.label}: Bereits abgelaufen! (Ende: {grace_str or exp_str})"
        if status.in_grace_period and grace_str:
            rem = _format_duration_hours(status.hours_until_grace_end or 0.0, lang)
            return f"{icon} {status.label}: Schon in der Kulanzzeit — schaltet {grace_str} ab (noch {rem})!"
        rem = _format_duration_hours(status.hours_until_expiry or 0.0, lang)
        line = f"{icon} {status.label}: Läuft {exp_str} ab (noch {rem})"
        if grace_str:
            line += f" — Kulanz bis {grace_str}"
        return line

    if status.hard_expired:
        return f"{icon} {status.label}: Already expired! (ended {grace_str or exp_str})"
    if status.in_grace_period and grace_str:
        rem = _format_duration_hours(status.hours_until_grace_end or 0.0, lang)
        return f"{icon} {status.label}: In grace period — shuts off {grace_str} ({rem} left)!"
    rem = _format_duration_hours(status.hours_until_expiry or 0.0, lang)
    line = f"{icon} {status.label}: Expires {exp_str} ({rem} left)"
    if grace_str:
        line += f" — grace ends {grace_str}"
    return line


def _format_insulin_alert_line(
    status: InsulinForecastStatus,
    now: datetime,
    horizon: datetime,
    lang: str,
) -> str:
    assert status.reservoir is not None and status.reservoir.units is not None
    icon = "🚨" if status.severity == "critical" else "💉"
    units = status.reservoir.units
    horizon_str = _format_relative_time(horizon, now, lang)

    if status.usage_model.source == "unavailable":
        if lang == "de":
            return f"{icon} Omnipod-Insulin niedrig: nur noch {units:.1f} IE im Pod."
        return f"{icon} Omnipod insulin low: only {units:.1f} U left in pod."

    needed = status.predicted_needed_units or 0.0
    rem_end = status.predicted_remaining_at_horizon or 0.0
    tdd = status.usage_model.avg_tdd
    empty_str = (
        _format_relative_time(status.predicted_empty_at, now, lang)
        if status.predicted_empty_at is not None
        else None
    )

    if lang == "de":
        parts = [f"{icon} Omnipod-Insulin könnte knapp werden: aktuell {units:.1f} IE"]
        parts.append(f"geschätzter Bedarf bis {horizon_str}: ~{needed:.1f} IE (Ø {tdd:.0f} IE/Tag)")
        if empty_str and status.predicted_empty_at and status.predicted_empty_at <= horizon + timedelta(hours=3):
            parts.append(f"voraussichtlich leer {empty_str}")
        else:
            parts.append(f"Rest um {horizon_str}: ~{rem_end:.1f} IE")
        return " — ".join(parts)

    parts = [f"{icon} Omnipod insulin may run low: {units:.1f} U left"]
    parts.append(f"est. needed until {horizon_str}: ~{needed:.1f} U (avg {tdd:.0f} U/day)")
    if empty_str and status.predicted_empty_at and status.predicted_empty_at <= horizon + timedelta(hours=3):
        parts.append(f"likely empty {empty_str}")
    else:
        parts.append(f"est. left by {horizon_str}: ~{rem_end:.1f} U")
    return " — ".join(parts)


def format_alert_message(report: AnalysisReport, config: Config) -> str | None:
    """Build the outgoing notification text if any check needs an alert; else None."""
    if not report.needs_alert:
        return None

    lang = config.message_language
    now = report.window.checked_at
    name_suffix = f" {config.recipient_name}" if config.recipient_name else ""

    if lang == "de":
        if report.window.slot == "evening":
            header = (
                f"Hey{name_suffix}, kurze Erinnerung für morgen (Arbeit):"
                if report.window.is_workday
                else f"Hey{name_suffix}, kurze Erinnerung für morgen:"
            )
            footer = "Am besten vor der Arbeit wechseln oder Ersatz einpacken! 💛"
        else:
            header = (
                f"Guten Morgen{name_suffix}, nicht vergessen vor der Arbeit:"
                if report.window.is_workday
                else f"Guten Morgen{name_suffix}, kurze Erinnerung:"
            )
            footer = "Denk dran, vorher zu wechseln oder Ersatz mitzunehmen! 💛"
    else:
        if report.window.slot == "evening":
            header = (
                f"Hey{name_suffix}, quick heads-up before work tomorrow:"
                if report.window.is_workday
                else f"Hey{name_suffix}, quick reminder for tomorrow:"
            )
            footer = "Remember to change it before work or pack a spare! 💛"
        else:
            header = (
                f"Good morning{name_suffix}, quick heads-up before you leave for work:"
                if report.window.is_workday
                else f"Good morning{name_suffix}, quick reminder:"
            )
            footer = "Don't forget to change it or pack a spare! 💛"

    lines = [header, ""]
    if report.pod and report.pod.needs_alert:
        lines.append(_format_device_alert_line(report.pod, now, lang))
    if report.sensor and report.sensor.needs_alert:
        lines.append(_format_device_alert_line(report.sensor, now, lang))
    if report.insulin and report.insulin.needs_alert:
        lines.append(
            _format_insulin_alert_line(report.insulin, now, report.window.horizon, lang)
        )
    lines.extend(["", footer])
    return "\n".join(lines)


def format_status_summary(report: AnalysisReport, config: Config) -> str:
    """Build a detailed diagnostic status report for the CLI `status` command."""
    now = report.window.checked_at
    lines = [
        f"Nightscout Status @ {now.strftime('%Y-%m-%d %H:%M %Z')}",
        f"Check slot: {report.window.slot} | Workday target: {report.window.target_date} "
        f"({'yes' if report.window.is_workday else 'no'}) | "
        f"Horizon: {report.window.horizon.strftime('%Y-%m-%d %H:%M %Z')}",
        "-" * 60,
    ]

    for dev in (report.pod, report.sensor):
        if dev is None:
            continue
        if dev.missing_data or dev.expires_at is None or dev.started_at is None:
            lines.append(f"{dev.label}: NO DATA FOUND in Nightscout")
            continue
        grace_part = (
            f" | grace ends {dev.grace_ends_at.strftime('%Y-%m-%d %H:%M')}"
            if dev.grace_ends_at
            else ""
        )
        lines.append(
            f"{dev.label}: started {dev.started_at.strftime('%Y-%m-%d %H:%M')} "
            f"(age {dev.age_hours:.1f}h) | expires {dev.expires_at.strftime('%Y-%m-%d %H:%M')}"
            f"{grace_part} | alert={'YES' if dev.needs_alert else 'no'} ({dev.severity})"
        )

    if report.insulin is not None:
        ins = report.insulin
        model = ins.usage_model
        model_info = (
            f"TDD={model.avg_tdd:.1f} U/day ({model.source}, {model.observed_days:.1f}d)"
            if model.source != "unavailable"
            else "TDD=unavailable"
        )
        if ins.reservoir is None:
            lines.append(f"Insulin Reservoir: NO DATA FOUND ({model_info})")
        elif ins.is_stale:
            lines.append(
                f"Insulin Reservoir: STALE ({ins.reservoir_age_minutes:.0f}m old) | {model_info}"
            )
        elif ins.reservoir.is_capped_50_plus:
            lines.append(
                f"Insulin Reservoir: {ins.reservoir.display_text or '50+'} U "
                f"({ins.reservoir_age_minutes:.0f}m ago) | {model_info} | alert=no"
            )
        else:
            empty_str = (
                ins.predicted_empty_at.strftime("%Y-%m-%d %H:%M")
                if ins.predicted_empty_at
                else "n/a"
            )
            needed_str = (
                f"{ins.predicted_needed_units:.1f} U"
                if ins.predicted_needed_units is not None
                else "n/a"
            )
            rem_str = (
                f"{ins.predicted_remaining_at_horizon:.1f} U"
                if ins.predicted_remaining_at_horizon is not None
                else "n/a"
            )
            lines.append(
                f"Insulin Reservoir: {ins.reservoir.units:.1f} U "
                f"({ins.reservoir_age_minutes:.0f}m ago) | {model_info} | "
                f"needed until horizon={needed_str} | est left={rem_str} | "
                f"est empty={empty_str} | alert={'YES' if ins.needs_alert else 'no'} ({ins.severity})"
            )

    if report.warnings:
        lines.append("-" * 60)
        for warning in report.warnings:
            lines.append(f"Warning: {warning}")

    return "\n".join(lines)
