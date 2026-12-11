"""Unit tests for expiration analysis and time-of-day insulin forecasting."""

from __future__ import annotations

import unittest
from datetime import datetime, time, timedelta, timezone

from src.analyzer import (
    analyze_snapshot,
    build_insulin_usage_model,
    compute_check_window,
)
from src.config import Config
from src.nightscout import (
    BasalScheduleSegment,
    BolusEntry,
    NightscoutSnapshot,
    ReservoirReading,
    TempBasalEntry,
    TreatmentEvent,
)

CET = timezone(timedelta(hours=1))


def _make_config(**overrides: object) -> Config:
    base = dict(
        nightscout_url="https://ns.example.com",
        timezone_name="UTC+1",
        evening_check_time=time(20, 0),
        morning_check_time=time(7, 0),
        work_days=(0, 1, 2, 3, 4),  # Mon-Fri
        work_end_time=time(18, 0),
        check_on_non_workdays=True,
        non_workday_lookahead_hours=16.0,
        pod_lifetime_hours=72.0,
        pod_grace_hours=8.0,
        sensor_model="dexcom_g6",
        sensor_lifetime_hours=240.0,
        sensor_grace_hours=0.0,
        insulin_safety_factor=1.15,
        insulin_min_reserve_units=10.0,
        insulin_low_absolute_units=20.0,
    )
    base.update(overrides)
    return Config(**base)  # type: ignore[arg-type]


class TestAnalyzer(unittest.TestCase):
    def test_evening_and_morning_workday_windows(self) -> None:
        cfg = _make_config()
        # Sunday 20:00 -> target is Monday (workday), horizon Monday 18:00
        sun_evening = datetime(2026, 12, 13, 20, 0, tzinfo=CET)
        w_eve = compute_check_window(cfg, "evening", now=sun_evening)
        self.assertTrue(w_eve.is_workday)
        self.assertTrue(w_eve.should_run)
        self.assertEqual(w_eve.horizon, datetime(2026, 12, 14, 18, 0, tzinfo=CET))

        # Monday 07:00 -> target is Monday (workday), horizon Monday 18:00
        mon_morning = datetime(2026, 12, 14, 7, 0, tzinfo=CET)
        w_morn = compute_check_window(cfg, "morning", now=mon_morning)
        self.assertTrue(w_morn.is_workday)
        self.assertEqual(w_morn.horizon, datetime(2026, 12, 14, 18, 0, tzinfo=CET))

        # Friday 20:00 -> target is Saturday (non-workday)
        cfg_skip_wknd = _make_config(check_on_non_workdays=False)
        fri_evening = datetime(2026, 12, 11, 20, 0, tzinfo=CET)
        w_fri = compute_check_window(cfg_skip_wknd, "evening", now=fri_evening)
        self.assertFalse(w_fri.is_workday)
        self.assertFalse(w_fri.should_run)

    def test_omnipod_expires_during_work_triggers_alert(self) -> None:
        cfg = _make_config(sensor_enabled=False, insulin_prediction_enabled=False)
        # Monday 07:00 morning check; horizon is Monday 18:00
        now = datetime(2026, 12, 14, 7, 0, tzinfo=CET)
        # Pod started Friday 14:00 -> 72h expiry is Monday 14:00 (during work!), grace ends 22:00
        pod_start = datetime(2026, 12, 11, 14, 0, tzinfo=CET)

        snap = NightscoutSnapshot(
            fetched_at=now.astimezone(timezone.utc),
            latest_pod_change=TreatmentEvent("Site Change", pod_start.astimezone(timezone.utc)),
        )
        report = analyze_snapshot(snap, cfg, slot="morning", now=now)
        self.assertTrue(report.needs_alert)
        assert report.pod is not None
        self.assertTrue(report.pod.needs_alert)
        self.assertEqual(report.pod.severity, "warning")
        self.assertEqual(report.pod.expires_at, datetime(2026, 12, 14, 14, 0, tzinfo=CET))
        self.assertEqual(report.pod.grace_ends_at, datetime(2026, 12, 14, 22, 0, tzinfo=CET))

    def test_omnipod_hard_stop_during_work_is_critical(self) -> None:
        cfg = _make_config(sensor_enabled=False, insulin_prediction_enabled=False)
        now = datetime(2026, 12, 14, 7, 0, tzinfo=CET)
        # Pod started Friday 08:00 -> expires Monday 08:00, grace ends Monday 16:00 (during work!)
        pod_start = datetime(2026, 12, 11, 8, 0, tzinfo=CET)

        snap = NightscoutSnapshot(
            fetched_at=now.astimezone(timezone.utc),
            latest_pod_change=TreatmentEvent("Site Change", pod_start.astimezone(timezone.utc)),
        )
        report = analyze_snapshot(snap, cfg, slot="morning", now=now)
        assert report.pod is not None
        self.assertTrue(report.pod.needs_alert)
        self.assertEqual(report.pod.severity, "critical")

    def test_dexcom_g7_grace_period(self) -> None:
        cfg = _make_config(
            pod_enabled=False,
            insulin_prediction_enabled=False,
            sensor_model="dexcom_g7",
            sensor_lifetime_hours=240.0,
            sensor_grace_hours=12.0,
        )
        now = datetime(2026, 12, 14, 7, 0, tzinfo=CET)
        # Started 10 days ago at 12:00 -> expires today 12:00, grace ends tomorrow 00:00
        sensor_start = datetime(2026, 12, 4, 12, 0, tzinfo=CET)
        snap = NightscoutSnapshot(
            fetched_at=now.astimezone(timezone.utc),
            latest_sensor_start=TreatmentEvent("Sensor Start", sensor_start.astimezone(timezone.utc)),
        )
        report = analyze_snapshot(snap, cfg, slot="morning", now=now)
        assert report.sensor is not None
        self.assertTrue(report.sensor.needs_alert)
        self.assertEqual(report.sensor.label, "Dexcom G7")
        self.assertEqual(report.sensor.grace_ends_at, datetime(2026, 12, 15, 0, 0, tzinfo=CET))

    def test_overlapping_temp_basals_clipped_and_tdd_accurate(self) -> None:
        now = datetime(2026, 12, 14, 7, 0, tzinfo=CET)
        start = now - timedelta(days=2)

        # Scheduled basal: 1.0 U/h all day (24 U/day)
        schedule = [BasalScheduleSegment(start_seconds=0, rate=1.0)]

        # Two overlapping temp basals: first at 10:00 for 60m at 2.0 U/h,
        # replaced at 10:30 by 30m at 0.0 U/h -> net basal across 10:00-11:00 = 1.0 U (same as scheduled!)
        tb_day1_a = TempBasalEntry(
            timestamp=datetime(2026, 12, 12, 10, 0, tzinfo=CET).astimezone(timezone.utc),
            duration_minutes=60,
            absolute_rate=2.0,
        )
        tb_day1_b = TempBasalEntry(
            timestamp=datetime(2026, 12, 12, 10, 30, tzinfo=CET).astimezone(timezone.utc),
            duration_minutes=30,
            absolute_rate=0.0,
        )

        # Boluses: 6 U at 08:00 and 10 U at 12:00 each day -> 16 U/day boluses
        boluses = [
            BolusEntry(datetime(2026, 12, 12, 8, 0, tzinfo=CET).astimezone(timezone.utc), 6.0),
            BolusEntry(datetime(2026, 12, 12, 12, 0, tzinfo=CET).astimezone(timezone.utc), 10.0),
            BolusEntry(datetime(2026, 12, 13, 8, 0, tzinfo=CET).astimezone(timezone.utc), 6.0),
            BolusEntry(datetime(2026, 12, 13, 12, 0, tzinfo=CET).astimezone(timezone.utc), 10.0),
        ]

        snap = NightscoutSnapshot(
            fetched_at=now.astimezone(timezone.utc),
            boluses=boluses,
            temp_basals=[tb_day1_a, tb_day1_b],
            basal_schedule=schedule,
            history_window_start=start.astimezone(timezone.utc),
        )
        model = build_insulin_usage_model(snap, CET)
        self.assertEqual(model.source, "nightscout_history")
        # 24 U basal + 16 U bolus = 40 U/day
        self.assertAlmostEqual(model.avg_tdd, 40.0, places=1)
        # Lunch hour (12) should reflect 1.0 basal + 10.0 bolus = 11.0 U/h
        self.assertAlmostEqual(model.hourly_rates[12], 11.0, places=1)
        # Sleep hour (02) should be just 1.0 U/h basal
        self.assertAlmostEqual(model.hourly_rates[2], 1.0, places=1)

    def test_insulin_prediction_alerts_when_running_low_during_work(self) -> None:
        cfg = _make_config(
            pod_enabled=False,
            sensor_enabled=False,
            estimated_tdd_units=48.0,  # 2.0 U/h flat fallback
            insulin_safety_factor=1.15,
            insulin_min_reserve_units=10.0,
            insulin_low_absolute_units=15.0,
        )
        # Monday 07:00 -> horizon Monday 18:00 (11h * 2.0 * 1.15 = 25.3 U needed)
        now = datetime(2026, 12, 14, 7, 0, tzinfo=CET)

        # Case A: 28 U remaining -> est left at 18:00 is 2.7 U (< 10 U reserve) -> ALERT
        snap_low = NightscoutSnapshot(
            fetched_at=now.astimezone(timezone.utc),
            reservoir=ReservoirReading(
                units=28.0,
                is_capped_50_plus=False,
                timestamp=(now - timedelta(minutes=5)).astimezone(timezone.utc),
            ),
        )
        rep_low = analyze_snapshot(snap_low, cfg, slot="morning", now=now)
        self.assertTrue(rep_low.needs_alert)
        assert rep_low.insulin is not None
        self.assertTrue(rep_low.insulin.needs_alert)
        self.assertAlmostEqual(rep_low.insulin.predicted_needed_units or 0.0, 25.5, delta=0.5)

        # Case B: 45 U remaining -> est left at 18:00 is ~19.5 U (>= 10 U reserve) -> NO ALERT
        snap_ok = NightscoutSnapshot(
            fetched_at=now.astimezone(timezone.utc),
            reservoir=ReservoirReading(
                units=45.0,
                is_capped_50_plus=False,
                timestamp=now.astimezone(timezone.utc),
            ),
        )
        rep_ok = analyze_snapshot(snap_ok, cfg, slot="morning", now=now)
        self.assertFalse(rep_ok.needs_alert)

        # Case C: 50+ capped Omnipod reading -> NEVER false alarm
        snap_50_plus = NightscoutSnapshot(
            fetched_at=now.astimezone(timezone.utc),
            reservoir=ReservoirReading(
                units=50.0,
                is_capped_50_plus=True,
                timestamp=now.astimezone(timezone.utc),
                display_text="50+",
            ),
        )
        rep_50 = analyze_snapshot(snap_50_plus, cfg, slot="morning", now=now)
        self.assertFalse(rep_50.needs_alert)


if __name__ == "__main__":
    unittest.main()
