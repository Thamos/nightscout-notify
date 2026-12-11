"""Unit tests for English/German message formatting and status output."""

from __future__ import annotations

import unittest
from datetime import datetime, time, timedelta, timezone

from src.analyzer import analyze_snapshot
from src.config import Config
from src.formatter import format_alert_message, format_status_summary
from src.nightscout import NightscoutSnapshot, ReservoirReading, TreatmentEvent

CET = timezone(timedelta(hours=1))


class TestFormatter(unittest.TestCase):
    def _build_report_snapshot(self, now: datetime) -> NightscoutSnapshot:
        return NightscoutSnapshot(
            fetched_at=now.astimezone(timezone.utc),
            latest_pod_change=TreatmentEvent(
                "Site Change",
                (now - timedelta(hours=66)).astimezone(timezone.utc),  # expires in 6h
            ),
            latest_sensor_start=TreatmentEvent(
                "Sensor Start",
                (now - timedelta(days=2)).astimezone(timezone.utc),  # 8 days left (ok)
            ),
            reservoir=ReservoirReading(
                units=22.0,
                is_capped_50_plus=False,
                timestamp=now.astimezone(timezone.utc),
            ),
        )

    def test_english_and_german_alert_messages(self) -> None:
        now = datetime(2026, 12, 14, 7, 0, tzinfo=CET)
        snap = self._build_report_snapshot(now)

        cfg_en = Config(
            nightscout_url="https://ns.example.com",
            timezone_name="UTC+1",
            estimated_tdd_units=48.0,
            message_language="en",
            recipient_name="Lena",
        )
        report_en = analyze_snapshot(snap, cfg_en, slot="morning", now=now)
        msg_en = format_alert_message(report_en, cfg_en)
        self.assertIsNotNone(msg_en)
        assert msg_en is not None
        self.assertIn("Good morning Lena", msg_en)
        self.assertIn("Omnipod", msg_en)
        self.assertIn("insulin", msg_en.lower())
        self.assertNotIn("Dexcom", msg_en)  # Sensor is fine so shouldn't clutter alert

        cfg_de = Config(
            nightscout_url="https://ns.example.com",
            timezone_name="UTC+1",
            estimated_tdd_units=48.0,
            message_language="de",
            recipient_name="Lena",
        )
        report_de = analyze_snapshot(snap, cfg_de, slot="evening", now=now)
        msg_de = format_alert_message(report_de, cfg_de)
        self.assertIsNotNone(msg_de)
        assert msg_de is not None
        self.assertIn("Hey Lena", msg_de)
        self.assertIn("Kulanz", msg_de)
        self.assertIn("IE", msg_de)

        summary = format_status_summary(report_en, cfg_en)
        self.assertIn("Omnipod:", summary)
        self.assertIn("Dexcom G6:", summary)
        self.assertIn("Insulin Reservoir:", summary)

    def test_no_alert_returns_none(self) -> None:
        now = datetime(2026, 12, 14, 7, 0, tzinfo=CET)
        cfg = Config(
            nightscout_url="https://ns.example.com",
            timezone_name="UTC+1",
            work_end_time=time(18, 0),
            estimated_tdd_units=40.0,
        )
        snap = NightscoutSnapshot(
            fetched_at=now.astimezone(timezone.utc),
            latest_pod_change=TreatmentEvent(
                "Site Change", (now - timedelta(hours=10)).astimezone(timezone.utc)
            ),
            latest_sensor_start=TreatmentEvent(
                "Sensor Start", (now - timedelta(days=1)).astimezone(timezone.utc)
            ),
            reservoir=ReservoirReading(
                units=50.0, is_capped_50_plus=True, timestamp=now.astimezone(timezone.utc)
            ),
        )
        report = analyze_snapshot(snap, cfg, slot="morning", now=now)
        self.assertIsNone(format_alert_message(report, cfg))


if __name__ == "__main__":
    unittest.main()
