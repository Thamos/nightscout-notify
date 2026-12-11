"""Unit tests for Signal, WAHA, CallMeBot notifiers and scheduler."""

from __future__ import annotations

import json
import unittest
from datetime import datetime, time, timedelta, timezone
from unittest.mock import MagicMock, patch

from urllib.parse import parse_qs

from src.config import Config
from src.notifiers import (
    CallMeBotNotifier,
    GotifyNotifier,
    NotificationError,
    Notifier,
    NtfyNotifier,
    PushoverNotifier,
    SignalNotifier,
    WahaNotifier,
    build_notifiers,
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

            def send(
                self,
                message: str,
                *,
                title: str | None = None,
                urgent: bool = False,
            ) -> None:
                raise NotificationError("boom")

        class GoodNotifier(Notifier):
            name = "good"
            sent: list[str] = []

            def send(
                self,
                message: str,
                *,
                title: str | None = None,
                urgent: bool = False,
            ) -> None:
                self.sent.append(message)

        good = GoodNotifier()
        good.sent = []
        dispatch_message([FailingNotifier(), good], "hello")
        self.assertEqual(good.sent, ["hello"])

        with self.assertRaises(NotificationError):
            dispatch_message([FailingNotifier()], "hello")

    @patch("src.notifiers.ntfy.urlopen")
    def test_ntfy_notifier_normal_and_urgent(self, mock_urlopen: MagicMock) -> None:
        mock_urlopen.return_value = _ok_resp()
        notifier = NtfyNotifier(
            topic="ns-secret-123",
            server_url="https://ntfy.sh",
            token="tk_abc",
            priority="default",
            urgent_priority="urgent",
        )
        notifier.send("Pod expires soon", title="Nightscout Reminder", urgent=False)
        req1 = mock_urlopen.call_args[0][0]
        self.assertEqual(req1.full_url, "https://ntfy.sh")
        self.assertEqual(req1.get_header("Authorization"), "Bearer tk_abc")
        body1 = json.loads(req1.data.decode("utf-8"))
        self.assertEqual(body1["topic"], "ns-secret-123")
        self.assertEqual(body1["priority"], 3)

        notifier.send("Pod hard stop!", title="Nightscout Reminder", urgent=True)
        body2 = json.loads(mock_urlopen.call_args[0][0].data.decode("utf-8"))
        self.assertEqual(body2["priority"], 5)
        self.assertIn("rotating_light", body2["tags"])

    @patch("src.notifiers.pushover.urlopen")
    def test_pushover_notifier_normal_and_emergency(self, mock_urlopen: MagicMock) -> None:
        mock_urlopen.return_value = _ok_resp('{"status": 1}')
        notifier = PushoverNotifier(
            app_token="app123",
            user_key="usr456",
            priority=0,
            urgent_priority=2,
        )
        notifier.send("Heads up", title="Nightscout Reminder", urgent=False)
        form1 = parse_qs(mock_urlopen.call_args[0][0].data.decode("utf-8"))
        self.assertEqual(form1["priority"], ["0"])
        self.assertNotIn("retry", form1)

        notifier.send("Critical alert", title="Nightscout Reminder", urgent=True)
        form2 = parse_qs(mock_urlopen.call_args[0][0].data.decode("utf-8"))
        self.assertEqual(form2["priority"], ["2"])
        self.assertEqual(form2["retry"], ["300"])
        self.assertEqual(form2["expire"], ["3600"])

    @patch("src.notifiers.gotify.urlopen")
    def test_gotify_notifier_payload_and_priority(self, mock_urlopen: MagicMock) -> None:
        mock_urlopen.return_value = _ok_resp('{"id": 1}')
        notifier = GotifyNotifier(
            server_url="http://gotify.local:8085",
            app_token="A1B2C3",
            priority=5,
            urgent_priority=9,
        )
        notifier.send("Low insulin", title="Nightscout Reminder", urgent=True)
        req = mock_urlopen.call_args[0][0]
        self.assertEqual(req.full_url, "http://gotify.local:8085/message")
        self.assertEqual(req.get_header("X-gotify-key"), "A1B2C3")
        body = json.loads(req.data.decode("utf-8"))
        self.assertEqual(body["priority"], 9)
        self.assertEqual(body["message"], "Low insulin")

    def test_build_notifiers_supports_all_push_providers(self) -> None:
        cfg = Config(
            nightscout_url="https://ns.example.com",
            timezone_name="UTC+1",
            notify_providers=("ntfy", "pushover", "gotify"),
            ntfy_topic="my-topic",
            pushover_app_token="app-tok",
            pushover_user_key="user-key",
            gotify_url="http://gotify:8085",
            gotify_app_token="gotify-tok",
        )
        built = build_notifiers(cfg)
        self.assertEqual([n.name for n in built], ["ntfy", "pushover", "gotify"])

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
