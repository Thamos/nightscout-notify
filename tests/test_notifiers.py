"""Unit tests for Signal, WAHA, CallMeBot notifiers and scheduler."""

from __future__ import annotations

import json
import unittest
from datetime import datetime, time, timedelta, timezone
from unittest.mock import MagicMock, patch

from src.config import Config
from src.notifiers import (
    CallMeBotNotifier,
    NotificationError,
    Notifier,
    SignalNotifier,
    WahaNotifier,
    dispatch_message,
)
from src.notifiers.waha import normalize_waha_chat_id
from src.scheduler import next_scheduled_run

CET = timezone(timedelta(hours=1))


def _ok_resp(body: str = '{"ok": true}') -> MagicMock:
    cm = MagicMock()
    cm.__enter__.return_value.status = 200
    cm.__enter__.return_value.read.return_value = body.encode("utf-8")
    return cm


class TestNotifiersAndScheduler(unittest.TestCase):
    @patch("src.notifiers.signal.urlopen")
    def test_signal_notifier_payload(self, mock_urlopen: MagicMock) -> None:
        mock_urlopen.return_value = _ok_resp('{"timestamp": 123}')
        notifier = SignalNotifier(
            api_url="http://signal-cli:8080",
            sender_number="+491701111111",
            recipients=["+491702222222"],
        )
        notifier.send("Pod expires soon!")

        req = mock_urlopen.call_args[0][0]
        self.assertEqual(req.full_url, "http://signal-cli:8080/v2/send")
        body = json.loads(req.data.decode("utf-8"))
        self.assertEqual(body["number"], "+491701111111")
        self.assertEqual(body["recipients"], ["+491702222222"])
        self.assertEqual(body["message"], "Pod expires soon!")

    def test_waha_chat_id_normalization(self) -> None:
        self.assertEqual(normalize_waha_chat_id("+49 170 222-2222"), "491702222222@c.us")
        self.assertEqual(normalize_waha_chat_id("123456@g.us"), "123456@g.us")

    @patch("src.notifiers.waha.urlopen")
    def test_waha_notifier_payload_and_api_key(self, mock_urlopen: MagicMock) -> None:
        mock_urlopen.return_value = _ok_resp()
        notifier = WahaNotifier(
            api_url="http://waha:3000",
            recipients=["+491702222222"],
            session="default",
            api_key="my-secret",
        )
        notifier.send("Hello WhatsApp")

        req = mock_urlopen.call_args[0][0]
        self.assertEqual(req.full_url, "http://waha:3000/api/sendText")
        self.assertEqual(req.get_header("X-api-key"), "my-secret")
        body = json.loads(req.data.decode("utf-8"))
        self.assertEqual(body["chatId"], "491702222222@c.us")
        self.assertEqual(body["text"], "Hello WhatsApp")

    @patch("src.notifiers.callmebot.urlopen")
    def test_callmebot_notifier_success_and_error_body(self, mock_urlopen: MagicMock) -> None:
        mock_urlopen.return_value = _ok_resp("Message queued. You will receive it shortly.")
        notifier = CallMeBotNotifier(phone="+491702222222", api_key="987654")
        notifier.send("Hi there")
        req = mock_urlopen.call_args[0][0]
        self.assertIn("apikey=987654", req.full_url)
        self.assertIn("Hi+there", req.full_url)

        mock_urlopen.return_value = _ok_resp("ERROR: Invalid apikey")
        with self.assertRaises(NotificationError):
            notifier.send("Hi there")

    def test_dispatch_partial_failure_succeeds_if_one_delivers(self) -> None:
        class FailingNotifier(Notifier):
            name = "failing"

            def send(self, message: str) -> None:
                raise NotificationError("boom")

        class GoodNotifier(Notifier):
            name = "good"
            sent: list[str] = []

            def send(self, message: str) -> None:
                self.sent.append(message)

        good = GoodNotifier()
        good.sent = []
        dispatch_message([FailingNotifier(), good], "hello")
        self.assertEqual(good.sent, ["hello"])

        with self.assertRaises(NotificationError):
            dispatch_message([FailingNotifier()], "hello")

    def test_next_scheduled_run_order_and_dedup(self) -> None:
        cfg = Config(
            nightscout_url="https://ns.example.com",
            timezone_name="UTC+1",
            morning_check_time=time(7, 0),
            evening_check_time=time(20, 0),
        )
        # At 06:30 -> next is 07:00 morning
        dt1, slot1 = next_scheduled_run(cfg, now=datetime(2026, 12, 14, 6, 30, tzinfo=CET))
        self.assertEqual(slot1, "morning")
        self.assertEqual(dt1, datetime(2026, 12, 14, 7, 0, tzinfo=CET))

        # At 07:00 with morning already completed -> next is 20:00 evening
        dt2, slot2 = next_scheduled_run(
            cfg,
            now=datetime(2026, 12, 14, 7, 0, tzinfo=CET),
            completed={(datetime(2026, 12, 14).date(), "morning")},
        )
        self.assertEqual(slot2, "evening")
        self.assertEqual(dt2, datetime(2026, 12, 14, 20, 0, tzinfo=CET))

        # At 21:00 -> next is tomorrow 07:00 morning
        dt3, slot3 = next_scheduled_run(cfg, now=datetime(2026, 12, 14, 21, 0, tzinfo=CET))
        self.assertEqual(slot3, "morning")
        self.assertEqual(dt3, datetime(2026, 12, 15, 7, 0, tzinfo=CET))


if __name__ == "__main__":
    unittest.main()
