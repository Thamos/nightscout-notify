# Nightscout Notify

A lightweight, self-hosted notifier that checks **Nightscout** (built for **AAPS + Omnipod + Dexcom G6/G7**, and configurable for other sensors/pumps) every evening and morning and sends push notifications (**ntfy**, **Pushover**, **Gotify**) or **WhatsApp** / **Signal** reminders before work if:

1. **Omnipod (CAGE)** will expire before the end of the workday (tracks the **72h** expiration + **8h** grace period).
2. **CGM Sensor (SAGE)** will expire before the end of the workday (presets for **Dexcom G6**, **Dexcom G7** with 12h grace, **Libre 2/3**, **Guardian 4**, or custom durations).
3. **Omnipod insulin reservoir** is predicted to run low during work — learns actual **hour-of-day insulin usage** from the last 7 days of Nightscout boluses, temp basals, and basal profile, handles Omnipod's `50+` reservoir cap without false alarms, and applies a configurable safety buffer.

Pre-built multi-arch Docker images (`linux/amd64` and `linux/arm64`) are published to:
```
ghcr.io/thamos/nightscout-notify:latest
```

---

## Option 1: Unraid Setup

### A. Native Unraid Web UI (**Docker → Add Container**)
1. In the Unraid Web UI, open **Docker → Add Container** and set:
   - **Name:** `nightscout-notify`
   - **Repository:** `ghcr.io/thamos/nightscout-notify:latest`
   - **Network Type:** `bridge`
2. Add **Variable** entries for:
   - `NIGHTSCOUT_URL` — your Nightscout URL (e.g. `https://your-site.example.com`)
   - `TZ` — your local timezone (e.g. `Europe/Berlin`)
   - `NOTIFY_PROVIDERS` — `ntfy`, `pushover`, `gotify`, `signal`, `waha`, or `callmebot` (comma-separated if using multiple)
   - Plus the 2–3 variables for your chosen messaging provider below (and `NIGHTSCOUT_TOKEN` if your Nightscout requires authentication).
   - All schedule, pod, sensor, and insulin forecast settings have sensible defaults (`20:00` / `07:00`, `Mon–Fri` until `18:00`, `dexcom_g6`, Omnipod `72h + 8h`) and can be overridden with variables from [`.env.example`](.env.example).
3. Click **Apply**. Future updates can be pulled directly via **Docker → Check for Updates**.

> **Optional pre-filled template:** To load all configuration fields into Unraid's **Select a template** dropdown automatically, run once in the Unraid Web Terminal (`>_` icon):
> ```bash
> curl -fsSL https://raw.githubusercontent.com/Thamos/nightscout-notify/main/unraid/my-nightscout-notify.xml -o /boot/config/plugins/dockerMan/templates-user/my-nightscout-notify.xml
> ```
> Then open **Docker → Add Container → Select a template → `nightscout-notify`**.

*(If using **Signal** or **WAHA**, run `bbernhard/signal-cli-rest-api` or `devlikeapro/waha` as a second container in Unraid and point `SIGNAL_API_URL` to `http://<unraid-ip>:8080` or `WAHA_API_URL` to `http://<unraid-ip>:3000`.)*

### B. Unraid **Docker Compose Manager** Plugin
1. Install **Docker Compose Manager** from Unraid's **Apps** tab.
2. Go to **Docker → Compose → Add New Stack**, paste [`unraid/docker-compose.unraid.yml`](unraid/docker-compose.unraid.yml) and your `.env` (set `COMPOSE_PROFILES=signal` or `COMPOSE_PROFILES=waha` to auto-start the matching bridge alongside the notifier).
3. Click **Compose Up**.

---

## Option 2: Docker Compose (VPS / Linux Server / Raspberry Pi)

### 1. Configure `.env`
```bash
git clone https://github.com/Thamos/nightscout-notify.git
cd nightscout-notify
cp .env.example .env
```
Edit `.env` with your `NIGHTSCOUT_URL`, work hours, and messaging provider settings.

#### Nightscout authentication (optional)
- If your Nightscout instance is open/publicly readable, leave `NIGHTSCOUT_TOKEN` commented out — only `NIGHTSCOUT_URL` is needed.
- If your Nightscout has authentication enabled (`AUTH_DEFAULT_ROLES=denied`), create a read-only token in **Nightscout → Menu → Admin Tools → Subjects** (Name: `notify`, Roles: `readable`) and set `NIGHTSCOUT_TOKEN` in `.env`.

### 2. Start the stack
- **With push notifications (ntfy / Pushover / Gotify) or CallMeBot:** `docker compose up -d`
- **With Signal:** `docker compose --profile signal up -d`
- **With WhatsApp (WAHA):** `docker compose --profile waha up -d`

---

## Messaging & Push Notification Providers

You can enable one or multiple providers via `NOTIFY_PROVIDERS` (e.g. `ntfy`, `pushover`, `gotify`, `waha`, `signal`, `callmebot`, or combinations like `ntfy,waha`).

Push notification providers automatically elevate priority when an alert is **critical** (e.g. Omnipod 80h hard shutoff during work or reservoir predicted to hit 0 U).

### ntfy (Push notifications — free, open-source, easiest setup)
```env
NOTIFY_PROVIDERS=ntfy
NTFY_URL=https://ntfy.sh
NTFY_TOPIC=ns-reminders-pick-a-random-string
# Optional: NTFY_TOKEN=... (or NTFY_USERNAME + NTFY_PASSWORD) for self-hosted ntfy
NTFY_PRIORITY=default
NTFY_URGENT_PRIORITY=high
```
1. Install the **ntfy** app (Android / iOS) and subscribe to the same topic name.
2. Works with zero extra containers via `https://ntfy.sh` (use a long random topic name), or point `NTFY_URL` to your own self-hosted `ntfy` server.

### Pushover (Push notifications — supports bypassing Do Not Disturb)
```env
NOTIFY_PROVIDERS=pushover
PUSHOVER_APP_TOKEN=your-app-token
PUSHOVER_USER_KEY=your-user-key
# Priority: 0=Normal, 1=High (bypasses quiet hours), 2=Emergency (repeats until acknowledged)
PUSHOVER_PRIORITY=0
PUSHOVER_URGENT_PRIORITY=1
```

### Gotify (Self-hosted push notifications — Android)
```env
NOTIFY_PROVIDERS=gotify
GOTIFY_URL=http://your-gotify-host:8085
GOTIFY_APP_TOKEN=your-app-token
GOTIFY_PRIORITY=5
GOTIFY_URGENT_PRIORITY=8
```

### Signal (Self-hosted `signal-cli-rest-api`)
```env
NOTIFY_PROVIDERS=signal
SIGNAL_API_URL=http://signal-cli:8080
SIGNAL_SENDER_NUMBER=+491701234567
SIGNAL_RECIPIENTS=+491709876543
```
Link your Signal account like Signal Desktop:
1. Open `http://<host>:8080/v1/qrcodelink?device_name=nightscout-notify` (on a remote VPS, tunnel port 8080 via SSH: `ssh -L 8080:127.0.0.1:8080 user@your-vps`).
2. In Signal on your phone: **Settings → Linked Devices → Link New Device** and scan the QR code.

### WhatsApp via WAHA (Self-hosted Docker container)
```env
NOTIFY_PROVIDERS=waha
WAHA_API_URL=http://waha:3000
WAHA_API_KEY=pick-a-random-secret
WAHA_RECIPIENTS=+491709876543
```
1. Open the WAHA dashboard at `http://<host>:3000/dashboard`, start the `default` session, and scan the QR code in WhatsApp (**Linked Devices**).
2. `WAHA_RECIPIENTS` accepts both phone numbers (`+491709876543`) and WhatsApp group IDs (`120363...@g.us`, retrievable via `GET /api/default/groups` in WAHA's Swagger UI).

### WhatsApp via CallMeBot (No extra container)
1. On the **recipient's phone**, save `+34 644 71 98 92` (verify the latest number on [callmebot.com](https://www.callmebot.com/blog/free-api-whatsapp-messages/)) and send:
   ```
   I allow callmebot to send me messages
   ```
2. Set the phone number and API key returned by CallMeBot:
   ```env
   NOTIFY_PROVIDERS=callmebot
   CALLMEBOT_PHONE=+491709876543
   CALLMEBOT_API_KEY=1234567
   ```

---

## Verifying & Testing

Inspect live Nightscout status and forecast without sending any message:
```bash
docker compose run --rm nightscout-notify status
```

Preview an evening or morning check without sending:
```bash
docker compose run --rm nightscout-notify check --slot evening --dry-run
docker compose run --rm nightscout-notify check --slot morning --dry-run
```

Send a test notification to verify delivery:
```bash
docker compose run --rm nightscout-notify test-notify
```

*(On Unraid without Compose, you can run the same commands against your running container via `docker exec nightscout-notify python -m src.main status` or `test-notify`.)*

---

## Supported CGM Sensor Models

Set `SENSOR_MODEL` in your environment (defaults to `dexcom_g6`):

| `SENSOR_MODEL` | Lifetime | Grace Period |
|---|---|---|
| `dexcom_g6` | 10 days (240h) | — |
| `dexcom_g7` | 10 days (240h) | 12h |
| `libre2` | 14 days (336h) | — |
| `libre3` | 14 days (336h) | — |
| `medtronic_g4` | 7 days (168h) | — |
| `custom` | Set `SENSOR_LIFETIME_HOURS` | Set `SENSOR_GRACE_HOURS` |

Messages support English (`MESSAGE_LANGUAGE=en`) and German (`MESSAGE_LANGUAGE=de`).

---

## How the Insulin Forecast Works

- Fetches the last `INSULIN_LOOKBACK_DAYS` (default: 7 days) of boluses, temp basals (with AAPS overlap clipping), and the active Nightscout basal profile.
- Builds a **24-hour time-of-day usage curve** so daytime meal/work hours are weighted accurately compared to overnight basal hours.
- Reads the latest Omnipod reservoir from `devicestatus.json`:
  - While the pod reports **`50+`**, no false low-insulin alert is raised.
  - Once below **50 U**, it integrates expected usage until `WORK_END_TIME` with `INSULIN_SAFETY_FACTOR` (default `1.15` = +15% margin) and alerts if predicted remaining insulin drops below `INSULIN_MIN_RESERVE_UNITS` (default `10 U`) or if the current reservoir is at or below `INSULIN_LOW_ABSOLUTE_UNITS` (default `20 U`).

---

## Development & Contributing

Run the unit tests locally (Python 3.11+, zero third-party test dependencies required):
```bash
python -m unittest discover -s tests -v
```

Forks include [`.github/workflows/docker.yml`](.github/workflows/docker.yml), which automatically runs the test suite and publishes multi-arch Docker images to your fork's GitHub Container Registry (`ghcr.io/<your-username>/nightscout-notify:latest`) on pushes to `main`.
