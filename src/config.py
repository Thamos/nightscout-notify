"""Configuration loading and validation from environment variables / .env files."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import time, timedelta, timezone, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


SENSOR_PRESETS: dict[str, tuple[float, float]] = {
    # model: (lifetime_hours, grace_hours)
    "dexcom_g6": (240.0, 0.0),   # 10 days
    "dexcom_g7": (240.0, 12.0),  # 10 days + 12h grace
    "libre2": (336.0, 0.0),      # 14 days
    "libre3": (336.0, 0.0),      # 14 days
    "medtronic_g4": (168.0, 0.0),  # 7 days
    "custom": (240.0, 0.0),
}

DAY_NAME_TO_WEEKDAY: dict[str, int] = {
    "mon": 0,
    "monday": 0,
    "tue": 1,
    "tuesday": 1,
    "wed": 2,
    "wednesday": 2,
    "thu": 3,
    "thursday": 3,
    "fri": 4,
    "friday": 4,
    "sat": 5,
    "saturday": 5,
    "sun": 6,
    "sunday": 6,
}


def load_dotenv(path: str | Path = ".env") -> None:
    """Load key=value pairs from a .env file into os.environ without overwriting existing vars."""
    env_path = Path(path)
    if not env_path.is_file():
        return

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key:
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        os.environ.setdefault(key, value)


def parse_bool(value: str | None, default: bool) -> bool:
    if value is None or value.strip() == "":
        return default
    lowered = value.strip().lower()
    if lowered in ("1", "true", "yes", "y", "on"):
        return True
    if lowered in ("0", "false", "no", "n", "off"):
        return False
    raise ValueError(f"Invalid boolean value: {value!r}")


def parse_time_hhmm(value: str) -> time:
    parts = value.strip().split(":")
    if len(parts) != 2:
        raise ValueError(f"Invalid time format {value!r}; expected HH:MM")
    hour, minute = int(parts[0]), int(parts[1])
    return time(hour=hour, minute=minute)


def parse_work_days(value: str) -> tuple[int, ...]:
    days: list[int] = []
    for item in value.split(","):
        cleaned = item.strip().lower()
        if not cleaned:
            continue
        if cleaned not in DAY_NAME_TO_WEEKDAY:
            raise ValueError(
                f"Invalid workday {item!r}; use comma-separated values like mon,tue,wed,thu,fri"
            )
        wd = DAY_NAME_TO_WEEKDAY[cleaned]
        if wd not in days:
            days.append(wd)
    return tuple(sorted(days))


def parse_csv(value: str | None) -> tuple[str, ...]:
    if not value:
        return ()
    return tuple(item.strip() for item in value.split(",") if item.strip())


def parse_timezone(tz_name: str) -> tzinfo:
    """Resolve an IANA timezone name or UTC±HH[:MM] offset into a tzinfo object."""
    cleaned = tz_name.strip()
    if cleaned.upper() in ("UTC", "Z"):
        return timezone.utc
    if cleaned.upper().startswith(("UTC+", "UTC-")):
        sign = 1 if cleaned[3] == "+" else -1
        offset_part = cleaned[4:]
        if ":" in offset_part:
            h_str, m_str = offset_part.split(":", 1)
            hours, minutes = int(h_str), int(m_str)
        else:
            hours, minutes = int(offset_part), 0
        return timezone(timedelta(hours=sign * hours, minutes=sign * minutes))
    try:
        return ZoneInfo(cleaned)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(
            f"Unknown timezone {tz_name!r}. Ensure tzdata is installed or use a valid IANA name "
            f"(e.g. 'Europe/Berlin') or offset (e.g. 'UTC+1')."
        ) from exc


@dataclass(frozen=True)
class Config:
    # Nightscout connection
    nightscout_url: str
    nightscout_token: str | None = None
    nightscout_api_secret: str | None = None
    nightscout_timeout_seconds: int = 20

    # Schedule & work hours
    timezone_name: str = "Europe/Berlin"
    evening_check_time: time = time(20, 0)
    morning_check_time: time = time(7, 0)
    work_days: tuple[int, ...] = (0, 1, 2, 3, 4)
    work_end_time: time = time(18, 0)
    check_on_non_workdays: bool = True
    non_workday_lookahead_hours: float = 16.0

    # Omnipod (CAGE)
    pod_enabled: bool = True
    pod_lifetime_hours: float = 72.0
    pod_grace_hours: float = 8.0
    pod_alert_on_grace_end: bool = False
    pod_event_types: tuple[str, ...] = ("Site Change", "Pod Change")

    # Dexcom / CGM sensor (SAGE)
    sensor_enabled: bool = True
    sensor_model: str = "dexcom_g6"
    sensor_lifetime_hours: float = 240.0
    sensor_grace_hours: float = 0.0
    sensor_alert_on_grace_end: bool = False
    sensor_event_types: tuple[str, ...] = ("Sensor Start", "Sensor Change")

    # Insulin reservoir & work-day prediction
    insulin_prediction_enabled: bool = True
    pod_reservoir_cap_at_50: bool = True
    insulin_lookback_days: int = 7
    insulin_safety_factor: float = 1.15
    insulin_min_reserve_units: float = 10.0
    insulin_low_absolute_units: float = 20.0
    estimated_tdd_units: float | None = None
    reservoir_max_age_minutes: int = 180

    # Notification providers
    notify_providers: tuple[str, ...] = ("console",)
    message_language: str = "en"
    recipient_name: str = ""

    # Signal (signal-cli-rest-api)
    signal_api_url: str = "http://signal-cli:8080"
    signal_sender_number: str | None = None
    signal_recipients: tuple[str, ...] = ()

    # WhatsApp (WAHA)
    waha_api_url: str = "http://waha:3000"
    waha_api_key: str | None = None
    waha_session: str = "default"
    waha_recipients: tuple[str, ...] = ()

    # WhatsApp (CallMeBot)
    callmebot_phone: str | None = None
    callmebot_api_key: str | None = None

    # Push notifications: ntfy
    ntfy_url: str = "https://ntfy.sh"
    ntfy_topic: str | None = None
    ntfy_token: str | None = None
    ntfy_username: str | None = None
    ntfy_password: str | None = None
    ntfy_priority: str = "default"
    ntfy_urgent_priority: str = "high"

    # Push notifications: Pushover
    pushover_app_token: str | None = None
    pushover_user_key: str | None = None
    pushover_device: str | None = None
    pushover_sound: str | None = None
    pushover_priority: int = 0
    pushover_urgent_priority: int = 1

    # Push notifications: Gotify
    gotify_url: str | None = None
    gotify_app_token: str | None = None
    gotify_priority: int = 5
    gotify_urgent_priority: int = 8

    @property
    def tz(self) -> tzinfo:
        return parse_timezone(self.timezone_name)

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "Config":
        source = os.environ if env is None else env

        def get(key: str, default: str | None = None) -> str | None:
            val = source.get(key)
            if val is None or val.strip() == "":
                return default
            return val.strip()

        ns_url = get("NIGHTSCOUT_URL")
        if not ns_url:
            raise ValueError("NIGHTSCOUT_URL is required (e.g. https://your-site.herokuapp.com)")
        ns_url = ns_url.rstrip("/")

        sensor_model = (get("SENSOR_MODEL", "dexcom_g6") or "dexcom_g6").lower()
        if sensor_model not in SENSOR_PRESETS:
            valid = ", ".join(sorted(SENSOR_PRESETS))
            raise ValueError(f"Unknown SENSOR_MODEL {sensor_model!r}. Valid options: {valid}")
        preset_life, preset_grace = SENSOR_PRESETS[sensor_model]

        sensor_lifetime_raw = get("SENSOR_LIFETIME_HOURS")
        sensor_grace_raw = get("SENSOR_GRACE_HOURS")
        sensor_lifetime = float(sensor_lifetime_raw) if sensor_lifetime_raw else preset_life
        sensor_grace = float(sensor_grace_raw) if sensor_grace_raw else preset_grace

        estimated_tdd_raw = get("ESTIMATED_TDD_UNITS")
        estimated_tdd = float(estimated_tdd_raw) if estimated_tdd_raw else None

        providers = tuple(p.lower() for p in parse_csv(get("NOTIFY_PROVIDERS", "console")))
        if not providers:
            providers = ("console",)

        language = (get("MESSAGE_LANGUAGE", "en") or "en").lower()
        if language not in ("en", "de"):
            raise ValueError(f"Unsupported MESSAGE_LANGUAGE {language!r}; choose 'en' or 'de'")

        tz_name = get("TZ") or get("TIMEZONE") or "Europe/Berlin"
        # Validate timezone eagerly
        parse_timezone(tz_name)

        return cls(
            nightscout_url=ns_url,
            nightscout_token=get("NIGHTSCOUT_TOKEN"),
            nightscout_api_secret=get("NIGHTSCOUT_API_SECRET"),
            nightscout_timeout_seconds=int(get("NIGHTSCOUT_TIMEOUT_SECONDS", "20") or "20"),
            timezone_name=tz_name,
            evening_check_time=parse_time_hhmm(get("EVENING_CHECK_TIME", "20:00") or "20:00"),
            morning_check_time=parse_time_hhmm(get("MORNING_CHECK_TIME", "07:00") or "07:00"),
            work_days=parse_work_days(get("WORK_DAYS", "mon,tue,wed,thu,fri") or "mon,tue,wed,thu,fri"),
            work_end_time=parse_time_hhmm(get("WORK_END_TIME", "18:00") or "18:00"),
            check_on_non_workdays=parse_bool(get("CHECK_ON_NON_WORKDAYS"), True),
            non_workday_lookahead_hours=float(get("NON_WORKDAY_LOOKAHEAD_HOURS", "16") or "16"),
            pod_enabled=parse_bool(get("POD_ENABLED"), True),
            pod_lifetime_hours=float(get("POD_LIFETIME_HOURS", "72") or "72"),
            pod_grace_hours=float(get("POD_GRACE_HOURS", "8") or "8"),
            pod_alert_on_grace_end=parse_bool(get("POD_ALERT_ON_GRACE_END"), False),
            pod_event_types=parse_csv(get("POD_EVENT_TYPES", "Site Change,Pod Change"))
            or ("Site Change", "Pod Change"),
            sensor_enabled=parse_bool(get("SENSOR_ENABLED"), True),
            sensor_model=sensor_model,
            sensor_lifetime_hours=sensor_lifetime,
            sensor_grace_hours=sensor_grace,
            sensor_alert_on_grace_end=parse_bool(get("SENSOR_ALERT_ON_GRACE_END"), False),
            sensor_event_types=parse_csv(get("SENSOR_EVENT_TYPES", "Sensor Start,Sensor Change"))
            or ("Sensor Start", "Sensor Change"),
            insulin_prediction_enabled=parse_bool(get("INSULIN_PREDICTION_ENABLED"), True),
            pod_reservoir_cap_at_50=parse_bool(get("POD_RESERVOIR_CAP_AT_50"), True),
            insulin_lookback_days=int(get("INSULIN_LOOKBACK_DAYS", "7") or "7"),
            insulin_safety_factor=float(get("INSULIN_SAFETY_FACTOR", "1.15") or "1.15"),
            insulin_min_reserve_units=float(get("INSULIN_MIN_RESERVE_UNITS", "10") or "10"),
            insulin_low_absolute_units=float(get("INSULIN_LOW_ABSOLUTE_UNITS", "20") or "20"),
            estimated_tdd_units=estimated_tdd,
            reservoir_max_age_minutes=int(get("RESERVOIR_MAX_AGE_MINUTES", "180") or "180"),
            notify_providers=providers,
            message_language=language,
            recipient_name=get("RECIPIENT_NAME", "") or "",
            signal_api_url=(get("SIGNAL_API_URL", "http://signal-cli:8080") or "http://signal-cli:8080").rstrip("/"),
            signal_sender_number=get("SIGNAL_SENDER_NUMBER"),
            signal_recipients=parse_csv(get("SIGNAL_RECIPIENTS")),
            waha_api_url=(get("WAHA_API_URL", "http://waha:3000") or "http://waha:3000").rstrip("/"),
            waha_api_key=get("WAHA_API_KEY"),
            waha_session=get("WAHA_SESSION", "default") or "default",
            waha_recipients=parse_csv(get("WAHA_RECIPIENTS")),
            callmebot_phone=get("CALLMEBOT_PHONE"),
            callmebot_api_key=get("CALLMEBOT_API_KEY"),
            ntfy_url=(get("NTFY_URL", "https://ntfy.sh") or "https://ntfy.sh").rstrip("/"),
            ntfy_topic=get("NTFY_TOPIC"),
            ntfy_token=get("NTFY_TOKEN"),
            ntfy_username=get("NTFY_USERNAME"),
            ntfy_password=get("NTFY_PASSWORD"),
            ntfy_priority=get("NTFY_PRIORITY", "default") or "default",
            ntfy_urgent_priority=get("NTFY_URGENT_PRIORITY", "high") or "high",
            pushover_app_token=get("PUSHOVER_APP_TOKEN"),
            pushover_user_key=get("PUSHOVER_USER_KEY"),
            pushover_device=get("PUSHOVER_DEVICE"),
            pushover_sound=get("PUSHOVER_SOUND"),
            pushover_priority=int(get("PUSHOVER_PRIORITY", "0") or "0"),
            pushover_urgent_priority=int(get("PUSHOVER_URGENT_PRIORITY", "1") or "1"),
            gotify_url=(get("GOTIFY_URL") or "").rstrip("/") or None,
            gotify_app_token=get("GOTIFY_APP_TOKEN"),
            gotify_priority=int(get("GOTIFY_PRIORITY", "5") or "5"),
            gotify_urgent_priority=int(get("GOTIFY_URGENT_PRIORITY", "8") or "8"),
        )
