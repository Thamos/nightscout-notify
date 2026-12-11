"""Expiration analysis (Omnipod CAGE, Dexcom SAGE) and insulin consumption forecasting."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, tzinfo
from typing import Literal, Sequence

from .config import Config
from .nightscout import (
    BasalScheduleSegment,
    NightscoutSnapshot,
    ReservoirReading,
    TempBasalEntry,
    TreatmentEvent,
)

CheckSlot = Literal["evening", "morning"]
Severity = Literal["ok", "warning", "critical"]


@dataclass(frozen=True)
class CheckWindow:
    slot: CheckSlot
    checked_at: datetime          # local tz
    target_date: date             # tomorrow (evening) or today (morning)
    is_workday: bool
    should_run: bool
    horizon: datetime             # local tz — end of workday or non-workday lookahead


@dataclass(frozen=True)
class DeviceExpirationStatus:
    device_kind: Literal["pod", "sensor"]
    label: str
    started_at: datetime | None = None
    expires_at: datetime | None = None
    grace_ends_at: datetime | None = None
    age_hours: float | None = None
    hours_until_expiry: float | None = None
    hours_until_grace_end: float | None = None
    already_expired: bool = False
    in_grace_period: bool = False
    hard_expired: bool = False
    needs_alert: bool = False
    severity: Severity = "ok"
    missing_data: bool = False


@dataclass(frozen=True)
class InsulinUsageModel:
    hourly_rates: tuple[float, ...]  # length 24, U/h for local hours 0..23
    avg_tdd: float                   # average Total Daily Dose (U/day)
    observed_days: float
    source: Literal["nightscout_history", "manual_estimate", "unavailable"]


@dataclass(frozen=True)
class InsulinForecastStatus:
    reservoir: ReservoirReading | None
    usage_model: InsulinUsageModel
    is_stale: bool = False
    reservoir_age_minutes: float | None = None
    predicted_needed_units: float | None = None
    predicted_remaining_at_horizon: float | None = None
    predicted_empty_at: datetime | None = None
    needs_alert: bool = False
    severity: Severity = "ok"
    reason: str = ""


@dataclass(frozen=True)
class AnalysisReport:
    window: CheckWindow
    pod: DeviceExpirationStatus | None = None
    sensor: DeviceExpirationStatus | None = None
    insulin: InsulinForecastStatus | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def needs_alert(self) -> bool:
        return any(
            item is not None and item.needs_alert
            for item in (self.pod, self.sensor, self.insulin)
        )

    @property
    def has_critical(self) -> bool:
        return any(
            item is not None and item.needs_alert and item.severity == "critical"
            for item in (self.pod, self.sensor, self.insulin)
        )


def compute_check_window(
    config: Config,
    slot: CheckSlot,
    now: datetime | None = None,
) -> CheckWindow:
    """Determine the target date and expiration/insulin horizon for an evening or morning check."""
    tz = config.tz
    now_local = (now or datetime.now(tz)).astimezone(tz)
    target_date = (
        now_local.date() + timedelta(days=1) if slot == "evening" else now_local.date()
    )
    is_workday = target_date.weekday() in config.work_days

    if is_workday:
        horizon = datetime.combine(target_date, config.work_end_time, tzinfo=tz)
        should_run = True
    else:
        should_run = config.check_on_non_workdays
        horizon = now_local + timedelta(hours=config.non_workday_lookahead_hours)

    return CheckWindow(
        slot=slot,
        checked_at=now_local,
        target_date=target_date,
        is_workday=is_workday,
        should_run=should_run,
        horizon=horizon,
    )


def analyze_device_expiration(
    *,
    device_kind: Literal["pod", "sensor"],
    label: str,
    event: TreatmentEvent | None,
    lifetime_hours: float,
    grace_hours: float,
    alert_on_grace_end: bool,
    window: CheckWindow,
    tz: tzinfo,
) -> DeviceExpirationStatus:
    """Compute expiration & alert status for an Omnipod or CGM sensor."""
    if event is None:
        return DeviceExpirationStatus(
            device_kind=device_kind,
            label=label,
            missing_data=True,
        )

    now_local = window.checked_at.astimezone(tz)
    started_at = event.timestamp.astimezone(tz)
    expires_at = started_at + timedelta(hours=lifetime_hours)
    grace_ends_at = (
        expires_at + timedelta(hours=grace_hours) if grace_hours > 0 else None
    )

    age_hours = (now_local - started_at).total_seconds() / 3600.0
    hours_until_expiry = (expires_at - now_local).total_seconds() / 3600.0
    hours_until_grace_end = (
        (grace_ends_at - now_local).total_seconds() / 3600.0
        if grace_ends_at is not None
        else None
    )

    already_expired = now_local >= expires_at
    in_grace_period = (
        grace_ends_at is not None and expires_at <= now_local < grace_ends_at
    )
    hard_expired = (
        now_local >= grace_ends_at if grace_ends_at is not None else already_expired
    )

    alert_deadline = (
        grace_ends_at if (alert_on_grace_end and grace_ends_at is not None) else expires_at
    )
    needs_alert = alert_deadline <= window.horizon

    severity: Severity = "ok"
    if hard_expired or already_expired:
        severity = "critical"
    elif grace_ends_at is not None and grace_ends_at <= window.horizon:
        severity = "critical"
    elif needs_alert:
        severity = "warning"

    return DeviceExpirationStatus(
        device_kind=device_kind,
        label=label,
        started_at=started_at,
        expires_at=expires_at,
        grace_ends_at=grace_ends_at,
        age_hours=age_hours,
        hours_until_expiry=hours_until_expiry,
        hours_until_grace_end=hours_until_grace_end,
        already_expired=already_expired,
        in_grace_period=in_grace_period,
        hard_expired=hard_expired,
        needs_alert=needs_alert,
        severity=severity,
        missing_data=False,
    )


def _scheduled_basal_at(
    local_dt: datetime,
    schedule: Sequence[BasalScheduleSegment],
) -> float:
    if not schedule:
        return 0.0
    sec_of_day = local_dt.hour * 3600 + local_dt.minute * 60 + local_dt.second
    rate = schedule[0].rate
    for seg in schedule:
        if seg.start_seconds <= sec_of_day:
            rate = seg.rate
        else:
            break
    return max(0.0, rate)


@dataclass(frozen=True)
class _TempBasalInterval:
    start: datetime
    end: datetime
    absolute_rate: float | None
    percent: float | None


def _normalize_temp_basals(
    temp_basals: Sequence[TempBasalEntry],
    window_start: datetime,
    window_end: datetime,
) -> list[_TempBasalInterval]:
    """Clip overlapping temp basals so newer temp basals supersede older ones (AAPS behavior)."""
    sorted_tbs = sorted(temp_basals, key=lambda tb: tb.timestamp)
    intervals: list[_TempBasalInterval] = []

    for idx, tb in enumerate(sorted_tbs):
        start = tb.timestamp
        end = start + timedelta(minutes=tb.duration_minutes)
        if idx + 1 < len(sorted_tbs) and sorted_tbs[idx + 1].timestamp < end:
            end = sorted_tbs[idx + 1].timestamp

        clipped_start = max(start, window_start)
        clipped_end = min(end, window_end)
        if clipped_end <= clipped_start:
            continue

        intervals.append(
            _TempBasalInterval(
                start=clipped_start,
                end=clipped_end,
                absolute_rate=tb.absolute_rate,
                percent=tb.percent,
            )
        )
    return intervals


def build_insulin_usage_model(
    snapshot: NightscoutSnapshot,
    tz: tzinfo,
    estimated_tdd_fallback: float | None = None,
) -> InsulinUsageModel:
    """Learn hour-of-day insulin consumption (U/h for hours 0..23) from Nightscout history."""
    window_end = snapshot.fetched_at
    window_start = snapshot.history_window_start or (window_end - timedelta(days=7))

    earliest_data: datetime | None = None
    for bolus in snapshot.boluses:
        if window_start <= bolus.timestamp <= window_end:
            if earliest_data is None or bolus.timestamp < earliest_data:
                earliest_data = bolus.timestamp
    for tb in snapshot.temp_basals:
        if window_start <= tb.timestamp <= window_end:
            if earliest_data is None or tb.timestamp < earliest_data:
                earliest_data = tb.timestamp

    # If Nightscout history started mid-window (e.g. new setup), don't dilute with empty leading days
    effective_start = window_start
    if earliest_data is not None and (earliest_data - window_start) > timedelta(hours=12):
        effective_start = earliest_data

    observed_days = max(0.0, (window_end - effective_start).total_seconds() / 86400.0)

    has_history = bool(snapshot.boluses or snapshot.temp_basals or snapshot.basal_schedule)
    if has_history and observed_days >= 1.0:
        hour_units = [0.0] * 24
        hour_observed_hours = [0.0] * 24

        # 1. Bucket boluses by local hour
        for bolus in snapshot.boluses:
            if effective_start <= bolus.timestamp <= window_end:
                h = bolus.timestamp.astimezone(tz).hour
                hour_units[h] += bolus.insulin

        # 2. Integrate basal (temp basals overriding scheduled profile) in 5-minute steps
        intervals = _normalize_temp_basals(snapshot.temp_basals, effective_start, window_end)
        step = timedelta(minutes=5)
        cursor = effective_start
        tb_idx = 0

        while cursor < window_end:
            next_cursor = min(cursor + step, window_end)
            dt_hours = (next_cursor - cursor).total_seconds() / 3600.0
            local_cursor = cursor.astimezone(tz)
            h = local_cursor.hour

            while tb_idx < len(intervals) and intervals[tb_idx].end <= cursor:
                tb_idx += 1

            scheduled_rate = _scheduled_basal_at(local_cursor, snapshot.basal_schedule)
            if tb_idx < len(intervals) and intervals[tb_idx].start <= cursor:
                tb = intervals[tb_idx]
                if tb.absolute_rate is not None:
                    rate = max(0.0, tb.absolute_rate)
                elif tb.percent is not None:
                    rate = max(0.0, scheduled_rate * (1.0 + tb.percent / 100.0))
                else:
                    rate = scheduled_rate
            else:
                rate = scheduled_rate

            hour_units[h] += rate * dt_hours
            hour_observed_hours[h] += dt_hours
            cursor = next_cursor

        hourly_rates_list: list[float] = []
        for h in range(24):
            if hour_observed_hours[h] > 0:
                hourly_rates_list.append(hour_units[h] / hour_observed_hours[h])
            else:
                hourly_rates_list.append(0.0)

        avg_tdd = sum(hourly_rates_list)
        if avg_tdd >= 2.0:
            return InsulinUsageModel(
                hourly_rates=tuple(hourly_rates_list),
                avg_tdd=avg_tdd,
                observed_days=observed_days,
                source="nightscout_history",
            )

    if estimated_tdd_fallback is not None and estimated_tdd_fallback > 0:
        flat_rate = estimated_tdd_fallback / 24.0
        return InsulinUsageModel(
            hourly_rates=tuple(flat_rate for _ in range(24)),
            avg_tdd=estimated_tdd_fallback,
            observed_days=0.0,
            source="manual_estimate",
        )

    return InsulinUsageModel(
        hourly_rates=tuple(0.0 for _ in range(24)),
        avg_tdd=0.0,
        observed_days=0.0,
        source="unavailable",
    )


def _predict_consumption_and_empty_time(
    *,
    start_units: float,
    start_time: datetime,
    horizon: datetime,
    hourly_rates: Sequence[float],
    safety_factor: float,
    tz: tzinfo,
    max_search_hours: float = 72.0,
) -> tuple[float, datetime | None]:
    """Integrate expected insulin consumption from start_time to horizon and estimate empty time."""
    step = timedelta(minutes=5)
    cursor = start_time.astimezone(tz)
    horizon_local = horizon.astimezone(tz)
    search_end = max(horizon_local, cursor + timedelta(hours=max_search_hours))

    consumed_until_horizon = 0.0
    remaining = start_units
    predicted_empty_at: datetime | None = None

    while cursor < search_end:
        next_cursor = min(cursor + step, search_end)
        # Split exactly at horizon_local if this step crosses it
        if cursor < horizon_local < next_cursor:
            next_cursor = horizon_local

        dt_hours = (next_cursor - cursor).total_seconds() / 3600.0
        rate = hourly_rates[cursor.hour] * safety_factor
        used = rate * dt_hours

        if next_cursor <= horizon_local:
            consumed_until_horizon += used

        if predicted_empty_at is None and used > 0:
            if remaining <= used:
                fraction = max(0.0, remaining / used)
                predicted_empty_at = cursor + timedelta(
                    seconds=(next_cursor - cursor).total_seconds() * fraction
                )
                remaining = 0.0
            else:
                remaining -= used

        cursor = next_cursor
        if cursor >= horizon_local and predicted_empty_at is not None:
            break

    return consumed_until_horizon, predicted_empty_at


def analyze_insulin_forecast(
    snapshot: NightscoutSnapshot,
    config: Config,
    window: CheckWindow,
) -> InsulinForecastStatus:
    """Predict whether the Omnipod's remaining insulin will last until window.horizon."""
    tz = config.tz
    model = build_insulin_usage_model(
        snapshot=snapshot,
        tz=tz,
        estimated_tdd_fallback=config.estimated_tdd_units,
    )
    reservoir = snapshot.reservoir
    if reservoir is None:
        return InsulinForecastStatus(
            reservoir=None,
            usage_model=model,
            reason="no_reservoir_reading",
        )

    now_local = window.checked_at.astimezone(tz)
    res_local = reservoir.timestamp.astimezone(tz)
    age_minutes = max(0.0, (now_local - res_local).total_seconds() / 60.0)
    is_stale = age_minutes > config.reservoir_max_age_minutes

    if is_stale:
        return InsulinForecastStatus(
            reservoir=reservoir,
            usage_model=model,
            is_stale=True,
            reservoir_age_minutes=age_minutes,
            reason="stale_reservoir_reading",
        )

    if reservoir.is_capped_50_plus or reservoir.units is None:
        return InsulinForecastStatus(
            reservoir=reservoir,
            usage_model=model,
            is_stale=False,
            reservoir_age_minutes=age_minutes,
            needs_alert=False,
            severity="ok",
            reason="above_50_units",
        )

    units = max(0.0, reservoir.units)

    if model.source == "unavailable" or model.avg_tdd <= 0:
        # Still alert on absolute low threshold even if no TDD history exists
        low_abs = units <= config.insulin_low_absolute_units
        severity: Severity = (
            "critical"
            if units <= config.insulin_min_reserve_units
            else ("warning" if low_abs else "ok")
        )
        return InsulinForecastStatus(
            reservoir=reservoir,
            usage_model=model,
            is_stale=False,
            reservoir_age_minutes=age_minutes,
            needs_alert=low_abs,
            severity=severity,
            reason="low_absolute" if low_abs else "ok_no_model",
        )

    start_time = min(res_local, window.horizon)
    predicted_needed, predicted_empty_at = _predict_consumption_and_empty_time(
        start_units=units,
        start_time=start_time,
        horizon=window.horizon,
        hourly_rates=model.hourly_rates,
        safety_factor=config.insulin_safety_factor,
        tz=tz,
    )
    predicted_remaining = max(0.0, units - predicted_needed)

    below_abs_floor = units <= config.insulin_low_absolute_units
    below_horizon_reserve = predicted_remaining < config.insulin_min_reserve_units
    needs_alert = below_abs_floor or below_horizon_reserve

    severity = "ok"
    reason = "sufficient"
    if predicted_remaining <= 0.0 or units <= config.insulin_min_reserve_units:
        severity = "critical"
        reason = "predicted_empty_before_horizon"
    elif below_horizon_reserve:
        severity = "warning"
        reason = "predicted_below_reserve"
    elif below_abs_floor:
        severity = "warning"
        reason = "below_absolute_floor"

    return InsulinForecastStatus(
        reservoir=reservoir,
        usage_model=model,
        is_stale=False,
        reservoir_age_minutes=age_minutes,
        predicted_needed_units=predicted_needed,
        predicted_remaining_at_horizon=predicted_remaining,
        predicted_empty_at=predicted_empty_at,
        needs_alert=needs_alert,
        severity=severity,
        reason=reason,
    )


def _sensor_label(sensor_model: str) -> str:
    labels = {
        "dexcom_g6": "Dexcom G6",
        "dexcom_g7": "Dexcom G7",
        "libre2": "Libre 2",
        "libre3": "Libre 3",
        "medtronic_g4": "Guardian 4",
    }
    return labels.get(sensor_model, "CGM Sensor")


def analyze_snapshot(
    snapshot: NightscoutSnapshot,
    config: Config,
    slot: CheckSlot,
    now: datetime | None = None,
) -> AnalysisReport:
    """Run all configured checks against a NightscoutSnapshot."""
    window = compute_check_window(config, slot=slot, now=now or snapshot.fetched_at)
    warnings: list[str] = []

    pod_status: DeviceExpirationStatus | None = None
    if config.pod_enabled:
        pod_status = analyze_device_expiration(
            device_kind="pod",
            label="Omnipod",
            event=snapshot.latest_pod_change,
            lifetime_hours=config.pod_lifetime_hours,
            grace_hours=config.pod_grace_hours,
            alert_on_grace_end=config.pod_alert_on_grace_end,
            window=window,
            tz=config.tz,
        )
        if pod_status.missing_data:
            warnings.append("No Omnipod 'Site Change' treatment found in Nightscout.")

    sensor_status: DeviceExpirationStatus | None = None
    if config.sensor_enabled:
        sensor_status = analyze_device_expiration(
            device_kind="sensor",
            label=_sensor_label(config.sensor_model),
            event=snapshot.latest_sensor_start,
            lifetime_hours=config.sensor_lifetime_hours,
            grace_hours=config.sensor_grace_hours,
            alert_on_grace_end=config.sensor_alert_on_grace_end,
            window=window,
            tz=config.tz,
        )
        if sensor_status.missing_data:
            warnings.append("No CGM 'Sensor Start' treatment found in Nightscout.")

    insulin_status: InsulinForecastStatus | None = None
    if config.insulin_prediction_enabled:
        insulin_status = analyze_insulin_forecast(snapshot, config, window)
        if insulin_status.is_stale:
            warnings.append(
                f"Latest pump reservoir reading is stale ({insulin_status.reservoir_age_minutes:.0f} min old)."
            )

    return AnalysisReport(
        window=window,
        pod=pod_status,
        sensor=sensor_status,
        insulin=insulin_status,
        warnings=warnings,
    )
