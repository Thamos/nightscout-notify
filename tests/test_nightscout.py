"""Unit tests for Nightscout client parsing and API handling."""

from __future__ import annotations

import hashlib
import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from src.nightscout import NightscoutClient, parse_ns_timestamp


def _mock_urlopen_response(payload: object) -> MagicMock:
    raw = json.dumps(payload).encode("utf-8")
    cm = MagicMock()
    cm.__enter__.return_value.read.return_value = raw
    cm.__enter__.return_value.status = 200
    return cm


class TestNightscoutClient(unittest.TestCase):
    def test_parse_ns_timestamp_iso_and_millis(self) -> None:
        dt_iso = parse_ns_timestamp("2026-12-10T14:30:00.000Z")
        self.assertEqual(dt_iso, datetime(2026, 12, 10, 14, 30, tzinfo=timezone.utc))

        dt_offset = parse_ns_timestamp("2026-12-10T15:30:00+01:00")
        self.assertEqual(dt_offset, datetime(2026, 12, 10, 14, 30, tzinfo=timezone.utc))

        millis = int(datetime(2026, 12, 10, 14, 30, tzinfo=timezone.utc).timestamp() * 1000)
        self.assertEqual(parse_ns_timestamp(millis), dt_iso)

    @patch("src.nightscout.urlopen")
    def test_token_and_api_secret_auth(self, mock_urlopen: MagicMock) -> None:
        mock_urlopen.return_value = _mock_urlopen_response([])

        client_tok = NightscoutClient("https://ns.example.com", token="read-abc")
        client_tok.get_latest_treatment(["Site Change"])
        req_tok = mock_urlopen.call_args[0][0]
        self.assertIn("token=read-abc", req_tok.full_url)

        client_sec = NightscoutClient("https://ns.example.com", api_secret="supersecret")
        client_sec.get_latest_treatment(["Site Change"])
        req_sec = mock_urlopen.call_args[0][0]
        expected_hash = hashlib.sha1(b"supersecret").hexdigest()
        self.assertEqual(req_sec.get_header("Api-secret"), expected_hash)

    @patch("src.nightscout.urlopen")
    def test_get_latest_reservoir_handles_50_plus_and_exact(self, mock_urlopen: MagicMock) -> None:
        client = NightscoutClient("https://ns.example.com", pod_reservoir_cap_at_50=True)

        # Case 1: Omnipod reports 50 with 50+ override (and skips non-pump entries)
        mock_urlopen.return_value = _mock_urlopen_response(
            [
                {"created_at": "2026-12-11T07:05:00Z", "uploader": {"battery": 90}},
                {
                    "created_at": "2026-12-11T07:00:00Z",
                    "pump": {
                        "clock": "2026-12-11T07:00:00Z",
                        "reservoir": 50,
                        "reservoir_display_override": "50+",
                    },
                },
            ]
        )
        res = client.get_latest_reservoir()
        self.assertIsNotNone(res)
        assert res is not None
        self.assertTrue(res.is_capped_50_plus)
        self.assertEqual(res.display_text, "50+")

        # Case 2: Omnipod exact reading below 50 U
        mock_urlopen.return_value = _mock_urlopen_response(
            [
                {
                    "created_at": "2026-12-11T07:00:00Z",
                    "pump": {"clock": "2026-12-11T07:00:00Z", "reservoir": 27.5},
                }
            ]
        )
        res2 = client.get_latest_reservoir()
        self.assertIsNotNone(res2)
        assert res2 is not None
        self.assertFalse(res2.is_capped_50_plus)
        self.assertAlmostEqual(res2.units or 0.0, 27.5)

    @patch("src.nightscout.urlopen")
    def test_get_insulin_history_and_profile(self, mock_urlopen: MagicMock) -> None:
        client = NightscoutClient("https://ns.example.com")
        until = datetime(2026, 12, 11, 7, 0, tzinfo=timezone.utc)
        since = until - timedelta(days=2)

        mock_urlopen.return_value = _mock_urlopen_response(
            [
                {
                    "_id": "b1",
                    "eventType": "Meal Bolus",
                    "created_at": "2026-12-10T12:00:00Z",
                    "insulin": 6.5,
                },
                {
                    "_id": "b1",  # duplicate id ignored
                    "eventType": "Meal Bolus",
                    "created_at": "2026-12-10T12:00:00Z",
                    "insulin": 6.5,
                },
                {
                    "_id": "tb1",
                    "eventType": "Temp Basal",
                    "created_at": "2026-12-10T13:00:00Z",
                    "duration": 30,
                    "absolute": 1.2,
                },
            ]
        )
        boluses, temp_basals = client.get_insulin_history(since, until)
        self.assertEqual(len(boluses), 1)
        self.assertAlmostEqual(boluses[0].insulin, 6.5)
        self.assertEqual(len(temp_basals), 1)
        self.assertAlmostEqual(temp_basals[0].absolute_rate or 0.0, 1.2)

        mock_urlopen.return_value = _mock_urlopen_response(
            [
                {
                    "defaultProfile": "Default",
                    "store": {
                        "Default": {
                            "timezone": "Europe/Berlin",
                            "basal": [
                                {"time": "00:00", "timeAsSeconds": 0, "value": 0.7},
                                {"time": "06:00", "timeAsSeconds": 21600, "value": 0.9},
                            ],
                        }
                    },
                }
            ]
        )
        segments, tz_name = client.get_basal_schedule()
        self.assertEqual(tz_name, "Europe/Berlin")
        self.assertEqual(len(segments), 2)
        self.assertAlmostEqual(segments[1].rate, 0.9)


if __name__ == "__main__":
    unittest.main()
