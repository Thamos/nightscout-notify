"""Nightscout REST API client tailored for AAPS + Omnipod + Dexcom."""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Sequence
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TreatmentEvent:
    event_type: str
    timestamp: datetime
    notes: str = ""


@dataclass(frozen=True)
class ReservoirReading:
    units: float | None
    is_capped_50_plus: bool
    timestamp: datetime
    display_text: str | None = None


@dataclass(frozen=True)
class BolusEntry:
    timestamp: datetime
    insulin: float
    event_type: str = ""


@dataclass(frozen=True)
class TempBasalEntry:
    timestamp: datetime
    duration_minutes: float
    absolute_rate: float | None = None
    percent: float | None = None


@dataclass(frozen=True)
class BasalScheduleSegment:
    start_seconds: int  # seconds since midnight [0, 86400)
    rate: float         # U/h


@dataclass(frozen=True)
class NightscoutSnapshot:
    fetched_at: datetime
    latest_pod_change: TreatmentEvent | None = None
    latest_sensor_start: TreatmentEvent | None = None
    reservoir: ReservoirReading | None = None
    boluses: list[BolusEntry] = field(default_factory=list)
    temp_basals: list[TempBasalEntry] = field(default_factory=list)
    basal_schedule: list[BasalScheduleSegment] = field(default_factory=list)
    profile_timezone: str | None = None
    history_window_start: datetime | None = None


class NightscoutError(RuntimeError):
    """Raised when fetching data from Nightscout fails."""


def parse_ns_timestamp(value: Any) -> datetime | None:
    """Parse ISO-8601 strings or epoch milliseconds from Nightscout into UTC datetime."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        # Nightscout uses epoch milliseconds; guard against epoch seconds too
        ts = float(value)
        if ts > 1e11:
            ts /= 1000.0
        return datetime.fromtimestamp(ts, tz=timezone.utc)
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(raw)
        except ValueError:
            return None
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    return None


def _extract_entry_timestamp(entry: dict[str, Any]) -> datetime | None:
    for key in ("created_at", "timestamp", "dateString", "mills", "date"):
        if key in entry and entry[key] is not None:
            parsed = parse_ns_timestamp(entry[key])
            if parsed is not None:
                return parsed
    return None


def _parse_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_hhmm_to_seconds(value: str) -> int | None:
    parts = value.strip().split(":")
    if len(parts) < 2:
        return None
    try:
        hours = int(parts[0])
        minutes = int(parts[1])
        seconds = int(parts[2]) if len(parts) > 2 else 0
    except ValueError:
        return None
    return hours * 3600 + minutes * 60 + seconds


class NightscoutClient:
    """Minimal, zero-dependency Nightscout v1 REST client."""

    def __init__(
        self,
        base_url: str,
        token: str | None = None,
        api_secret: str | None = None,
        timeout_seconds: int = 20,
        pod_reservoir_cap_at_50: bool = True,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.api_secret = api_secret
        self.timeout_seconds = timeout_seconds
        self.pod_reservoir_cap_at_50 = pod_reservoir_cap_at_50

    def _get_json(self, path: str, params: dict[str, Any] | None = None) -> Any:
        query_params: dict[str, Any] = dict(params or {})
        if self.token:
            query_params["token"] = self.token

        url = f"{self.base_url}{path}"
        if query_params:
            url = f"{url}?{urlencode(query_params)}"

        headers = {
            "Accept": "application/json",
            "User-Agent": "nightscout-notify/1.0",
        }
        if self.api_secret and not self.token:
            secret_hash = hashlib.sha1(self.api_secret.encode("utf-8")).hexdigest()
            headers["api-secret"] = secret_hash

        req = Request(url, headers=headers, method="GET")
        try:
            with urlopen(req, timeout=self.timeout_seconds) as resp:
                body = resp.read().decode("utf-8")
                return json.loads(body)
        except HTTPError as exc:
            raise NightscoutError(
                f"Nightscout HTTP {exc.code} for {path}: {exc.reason}"
            ) from exc
        except URLError as exc:
            raise NightscoutError(
                f"Could not connect to Nightscout ({path}): {exc.reason}"
            ) from exc
        except json.JSONDecodeError as exc:
            raise NightscoutError(f"Invalid JSON from Nightscout ({path}): {exc}") from exc

    def get_latest_treatment(self, event_types: Sequence[str]) -> TreatmentEvent | None:
        """Fetch the most recent treatment matching any of the given eventTypes."""
        latest: TreatmentEvent | None = None
        for event_type in event_types:
            rows = self._get_json(
                "/api/v1/treatments.json",
                params={
                    "find[eventType]": event_type,
                    "count": 3,
                },
            )
            if not isinstance(rows, list):
                continue
            for row in rows:
                if not isinstance(row, dict):
                    continue
                ts = _extract_entry_timestamp(row)
                if ts is None:
                    continue
                candidate = TreatmentEvent(
                    event_type=str(row.get("eventType") or event_type),
                    timestamp=ts,
                    notes=str(row.get("notes") or ""),
                )
                if latest is None or candidate.timestamp > latest.timestamp:
                    latest = candidate
        return latest

    def get_latest_reservoir(self) -> ReservoirReading | None:
        """Fetch the newest pump reservoir reading from Nightscout devicestatus."""
        rows = self._get_json("/api/v1/devicestatus.json", params={"count": 30})
        if not isinstance(rows, list):
            return None

        best: ReservoirReading | None = None
        for row in rows:
            if not isinstance(row, dict):
                continue
            pump = row.get("pump")
            if not isinstance(pump, dict):
                continue

            raw_reservoir = pump.get("reservoir")
            override = pump.get("reservoir_display_override")
            override_str = str(override).strip() if override is not None else None

            units = _parse_float(raw_reservoir)
            if units is None and not override_str:
                continue

            ts = parse_ns_timestamp(pump.get("clock")) or _extract_entry_timestamp(row)
            if ts is None:
                continue

            is_50_plus = False
            if override_str and "+" in override_str:
                is_50_plus = True
            elif self.pod_reservoir_cap_at_50 and units is not None and units >= 50.0:
                # Omnipod reports 50 or 50+ whenever actual reservoir is >= 50 U
                is_50_plus = True

            reading = ReservoirReading(
                units=units,
                is_capped_50_plus=is_50_plus,
                timestamp=ts,
                display_text=override_str or ("50+" if is_50_plus else None),
            )
            if best is None or reading.timestamp > best.timestamp:
                best = reading

        return best

    def get_insulin_history(
        self,
        since: datetime,
        until: datetime,
    ) -> tuple[list[BolusEntry], list[TempBasalEntry]]:
        """Fetch boluses and temp basals in [since, until] for insulin usage forecasting."""
        # Pad lookback by 6 hours so a temp basal starting just before `since` is still captured
        fetch_since = (since - timedelta(hours=6)).astimezone(timezone.utc)
        since_iso = fetch_since.strftime("%Y-%m-%dT%H:%M:%S.000Z")

        rows = self._get_json(
            "/api/v1/treatments.json",
            params={
                "find[created_at][$gte]": since_iso,
                "count": 10000,
            },
        )
        if not isinstance(rows, list):
            return [], []

        boluses: list[BolusEntry] = []
        temp_basals: list[TempBasalEntry] = []
        seen_ids: set[str] = set()

        for row in rows:
            if not isinstance(row, dict):
                continue
            row_id = row.get("_id")
            if row_id is not None:
                row_id_str = str(row_id)
                if row_id_str in seen_ids:
                    continue
                seen_ids.add(row_id_str)

            ts = _extract_entry_timestamp(row)
            if ts is None or ts > until:
                continue

            event_type = str(row.get("eventType") or "")

            insulin_val = _parse_float(row.get("insulin"))
            if insulin_val is not None and insulin_val > 0 and ts >= since:
                boluses.append(
                    BolusEntry(
                        timestamp=ts,
                        insulin=insulin_val,
                        event_type=event_type,
                    )
                )

            if event_type.lower() == "temp basal":
                duration = _parse_float(row.get("duration")) or 0.0
                if duration <= 0:
                    continue
                absolute = _parse_float(row.get("absolute"))
                if absolute is None:
                    absolute = _parse_float(row.get("rate"))
                percent = _parse_float(row.get("percent"))
                if absolute is not None or percent is not None:
                    temp_basals.append(
                        TempBasalEntry(
                            timestamp=ts,
                            duration_minutes=duration,
                            absolute_rate=absolute,
                            percent=percent,
                        )
                    )

        boluses.sort(key=lambda b: b.timestamp)
        temp_basals.sort(key=lambda tb: tb.timestamp)
        return boluses, temp_basals

    def get_basal_schedule(self) -> tuple[list[BasalScheduleSegment], str | None]:
        """Fetch the active Nightscout profile's scheduled basal rates."""
        try:
            rows = self._get_json("/api/v1/profile.json", params={"count": 1})
        except NightscoutError as exc:
            logger.warning("Could not fetch Nightscout profile (will continue without it): %s", exc)
            return [], None

        if not isinstance(rows, list) or not rows:
            return [], None

        profile_doc = rows[0]
        if not isinstance(profile_doc, dict):
            return [], None

        store = profile_doc.get("store")
        if not isinstance(store, dict) or not store:
            return [], None

        default_name = profile_doc.get("defaultProfile")
        active = store.get(default_name) if isinstance(default_name, str) else None
        if not isinstance(active, dict):
            active = next((v for v in store.values() if isinstance(v, dict)), None)
        if not isinstance(active, dict):
            return [], None

        profile_tz = active.get("timezone") if isinstance(active.get("timezone"), str) else None
        raw_basal = active.get("basal")
        if not isinstance(raw_basal, list):
            return [], profile_tz

        segments: list[BasalScheduleSegment] = []
        for item in raw_basal:
            if not isinstance(item, dict):
                continue
            rate = _parse_float(item.get("value"))
            if rate is None or rate < 0:
                continue
            secs = _parse_float(item.get("timeAsSeconds"))
            if secs is not None:
                start_seconds = int(secs)
            elif isinstance(item.get("time"), str):
                parsed = _parse_hhmm_to_seconds(item["time"])
                if parsed is None:
                    continue
                start_seconds = parsed
            else:
                continue
            if 0 <= start_seconds < 86400:
                segments.append(BasalScheduleSegment(start_seconds=start_seconds, rate=rate))

        segments.sort(key=lambda s: s.start_seconds)
        return segments, profile_tz

    def fetch_snapshot(
        self,
        *,
        pod_enabled: bool,
        pod_event_types: Sequence[str],
        sensor_enabled: bool,
        sensor_event_types: Sequence[str],
        insulin_prediction_enabled: bool,
        insulin_lookback_days: int,
        now: datetime | None = None,
    ) -> NightscoutSnapshot:
        """Fetch all needed Nightscout data in a single coordinated snapshot."""
        fetched_at = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)

        pod_change = (
            self.get_latest_treatment(pod_event_types) if pod_enabled else None
        )
        sensor_start = (
            self.get_latest_treatment(sensor_event_types) if sensor_enabled else None
        )

        reservoir: ReservoirReading | None = None
        boluses: list[BolusEntry] = []
        temp_basals: list[TempBasalEntry] = []
        basal_schedule: list[BasalScheduleSegment] = []
        profile_tz: str | None = None
        history_start: datetime | None = None

        if insulin_prediction_enabled:
            reservoir = self.get_latest_reservoir()
            history_start = fetched_at - timedelta(days=max(1, insulin_lookback_days))
            boluses, temp_basals = self.get_insulin_history(history_start, fetched_at)
            basal_schedule, profile_tz = self.get_basal_schedule()

        return NightscoutSnapshot(
            fetched_at=fetched_at,
            latest_pod_change=pod_change,
            latest_sensor_start=sensor_start,
            reservoir=reservoir,
            boluses=boluses,
            temp_basals=temp_basals,
            basal_schedule=basal_schedule,
            profile_timezone=profile_tz,
            history_window_start=history_start,
        )
