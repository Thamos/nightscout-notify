# Nightscout Notify

A lightweight, self-hosted notifier that checks **Nightscout** (with **AAPS + Omnipod + Dexcom G6/G7**) every evening and morning and sends a **Signal** or **WhatsApp** reminder before work if:

1. **Omnipod (CAGE)** will expire before the end of the workday (tracks the **72h** expiration + **8h** grace period).
2. **Dexcom G6 / G7 (SAGE)** (or Libre / Guardian) will expire before the end of the workday (10 days for G6; `dexcom_g7` adds the **12h** grace period).
3. **Omnipod insulin reservoir** is predicted to run low during work — learns actual **hour-of-day insulin usage** from the last 7 days of AAPS boluses + temp basals + basal profile in Nightscout, handles Omnipod's `50+` reservoir cap without false alarms, and adds a configurable safety buffer.

---

## Quick Start (Docker Compose — Unraid or VPS)

### 1. Create your `.env` file
```bash
cp .env.example .env
```
Edit `.env` with your Nightscout URL, read-only token, work hours, and chosen messaging provider(s).

#### Nightscout authentication (optional)
If your Nightscout instance is open/publicly readable, leave `NIGHTSCOUT_TOKEN` commented out in `.env` — only `NIGHTSCOUT_URL` is needed.

If Nightscout has auth enabled (`AUTH_DEFAULT_ROLES=denied`), create a read-only token:
1. Open **Menu → Admin Tools → Subjects**.
2. Click **Add new Subject** with Name `notify` and Roles `readable`.
3. Copy the generated Access Token (e.g. `notify-a1b2c3d4e5f6`) into `NIGHTSCOUT_TOKEN` in `.env`.

---

### 2. Choose your Messaging Provider

You can use **Signal**, **WhatsApp (WAHA)**, **WhatsApp (CallMeBot)**, or multiple at once via `NOTIFY_PROVIDERS`.

#### Option A: Signal (Self-hosted `signal-cli-rest-api` — recommended for privacy & stability)
1. Set in `.env`:
   ```env
   NOTIFY_PROVIDERS=signal
   SIGNAL_API_URL=http://signal-cli:8080
   SIGNAL_SENDER_NUMBER=+491701234567
   SIGNAL_RECIPIENTS=+491709876543
   ```
2. Start the Signal container + notifier:
   ```bash
   docker compose --profile signal up -d
   ```
3. Link your Signal account (just like Signal Desktop):
   - Open `http://localhost:8080/v1/qrcodelink?device_name=nightscout-notify` in your browser (on a VPS, use an SSH tunnel: `ssh -L 8080:127.0.0.1:8080 user@your-vps`).
   - On your phone: **Signal → Settings → Linked Devices → Link New Device** and scan the QR code.
   - *(Tip: Messages are sent via your linked Signal account, so they also appear in your Signal chat history.)*

#### Option B: WhatsApp via WAHA (Self-hosted Docker container)
1. Set in `.env`:
   ```env
   NOTIFY_PROVIDERS=waha
   WAHA_API_URL=http://waha:3000
   WAHA_API_KEY=pick-a-random-secret
   WAHA_RECIPIENTS=+491709876543
   ```
2. Start WAHA + notifier:
   ```bash
   docker compose --profile waha up -d
   ```
3. Link WhatsApp by opening the WAHA dashboard at `http://localhost:3000/dashboard` (or SSH-tunneled on a VPS), starting the `default` session, and scanning the QR code in WhatsApp (**Linked Devices**).
   - *(Tip: `WAHA_RECIPIENTS` supports both phone numbers like `+491709876543` and WhatsApp group IDs like `120363...@g.us`.)*

#### Option C: WhatsApp via CallMeBot (No extra container)
1. On the **recipient's phone**, save `+34 644 71 98 92` (verify the latest CallMeBot number on [callmebot.com](https://www.callmebot.com/blog/free-api-whatsapp-messages/)) and send:
   ```
   I allow callmebot to send me messages
   ```
2. Put the recipient's phone number and the API key CallMeBot replies with into `.env`:
   ```env
   NOTIFY_PROVIDERS=callmebot
   CALLMEBOT_PHONE=+491709876543
   CALLMEBOT_API_KEY=1234567
   ```
3. Start just the notifier:
   ```bash
   docker compose up -d
   ```

---

### 3. Verify Everything Works

Check live Nightscout data and see what the tool calculates (sends nothing):
```bash
docker compose run --rm nightscout-notify status
```

Preview an evening or morning check without sending a message:
```bash
docker compose run --rm nightscout-notify check --slot evening --dry-run
docker compose run --rm nightscout-notify check --slot morning --dry-run
```

Send a test message to verify Signal / WhatsApp delivery:
```bash
docker compose run --rm nightscout-notify test-notify
```

---

## Supported CGM Sensor Models

Set `SENSOR_MODEL` in `.env` (defaults to `dexcom_g6`; switch to `dexcom_g7`, `libre2`, `libre3`, `medtronic_g4`, or `custom`):
```env
SENSOR_MODEL=dexcom_g7
```
Then restart the container:
```bash
docker compose restart nightscout-notify
```
`dexcom_g7` automatically uses **10 days + 12h grace period**.

---

## How the Insulin Forecast Works

- Fetches the last `INSULIN_LOOKBACK_DAYS` (default: 7 days) of boluses, temp basals (with AAPS overlap clipping), and the active Nightscout basal profile.
- Builds a **24-hour time-of-day usage curve** (so daytime meal/work hours count accurately compared to overnight basal hours).
- Reads the latest Omnipod reservoir from AAPS `devicestatus.json`:
  - While the pod reads **`50+`**, no false low-insulin alert is raised.
  - Once the pod drops **below 50 U**, it integrates expected consumption up to `WORK_END_TIME` with `INSULIN_SAFETY_FACTOR` (default `+15%`) and alerts if predicted remaining insulin drops below `INSULIN_MIN_RESERVE_UNITS` (default `10 U`) or if current reservoir is at or below `INSULIN_LOW_ABSOLUTE_UNITS` (default `20 U`).

---

## Unraid Web UI Setup (via GitHub Actions & GHCR)

### 1. Push to GitHub to publish the Docker image
1. Push this repository to GitHub (`https://github.com/Thamos/nightscout-notify`).
2. The workflow in `.github/workflows/docker.yml` automatically runs the unit tests and builds/pushes a multi-arch (`amd64` + `arm64`) image to:
   ```
   ghcr.io/thamos/nightscout-notify:latest
   ```
3. **Important:** Open your GitHub repo → **Packages** (right sidebar) → click `nightscout-notify` → **Package settings** → **Change visibility → Public** (so Unraid can pull the image without needing a GitHub PAT).

### 2. Deploy in Unraid Web UI (choose either method)

#### Method A: Native Unraid **Docker → Add Container**
1. In the Unraid Web UI, open **Docker → Add Container** and set:
   - **Name:** `nightscout-notify`
   - **Repository:** `ghcr.io/thamos/nightscout-notify:latest`
   - **Network Type:** `bridge`
   - Add environment variables for `NIGHTSCOUT_URL`, `NOTIFY_PROVIDERS`, and your chosen messaging provider (`WAHA_*`, `SIGNAL_*`, or `CALLMEBOT_*`). All schedule, pod, sensor, and insulin forecast settings have sensible defaults and can be overridden as needed.
2. *(Optional pre-filled template)* To pre-populate all 29 settings in the **Select a template** dropdown, run once in the Unraid Web Terminal:
   ```bash
   curl -fsSL https://raw.githubusercontent.com/Thamos/nightscout-notify/main/unraid/my-nightscout-notify.xml -o /boot/config/plugins/dockerMan/templates-user/my-nightscout-notify.xml
   ```
3. *(If using Signal or WAHA)* Run `bbernhard/signal-cli-rest-api` or `devlikeapro/waha` as a second container in Unraid and point `SIGNAL_API_URL` (`http://<unraid-ip>:8080`) or `WAHA_API_URL` (`http://<unraid-ip>:3000`) to it.
4. Whenever updates are pushed to GitHub, click **Check for Updates → Apply Update** right in Unraid’s **Docker** tab.

#### Method B: Unraid **Docker Compose Manager** Plugin
1. Install **Docker Compose Manager** from Unraid's **Apps** tab.
2. In **Docker → Compose → Add New Stack**, paste `unraid/docker-compose.unraid.yml` and your `.env` (setting `GITHUB_USER=<your-username>` and `COMPOSE_PROFILES=signal` or `COMPOSE_PROFILES=waha`).
3. Click **Compose Up**.

---

## Running Tests Locally

```bash
python -m unittest discover -s tests -v
```
