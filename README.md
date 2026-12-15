# avengers-watch

Watches `Prasads Multiplex, Hyderabad` for `Avengers: Doomsday` on `PCX` screen (BookMyShow only). Sends Telegram alerts.

## Behavior
- Source: BMS movie buytickets page (Playwright Chromium/Chrome). No requests/HTTP scrape path.
- Match: movie `Avengers: Doomsday` + theatre `Prasads Multiplex` + screen `PCX`.
- Dates checked now: **2026-12-19 + 2026-12-20** (explicit) plus any discovered date links from BMS page.
- Seat truth: BMS structured JSON `availStatus` (`0` = sold out/not bookable, `1/2` = available/fast filling/bookable signal). No “available” guess from listing HTML.
- Alerts:
  - New PCX bookable match: immediate Telegram, 5x spam with backoff.
  - PCX listed but not bookable: reported in summary (no false “tickets live”).
  - Every run: Telegram summary (per-date screen/status breakdown).
  - Every failure: Telegram failure alert (blocked/challenge/timeout/parse/fetch errors).
- Dedupe: `.state/state.json` (GitHub Actions cache).

## Hardcoded in code
`BMS_MOVIE_URL=""` (auto/default), `POLL_SECONDS=180`, `JITTER_SECONDS=30`, `TIMEOUT_SECONDS=45`, `SEAT_CHECK_MAX=6`, `LOOP=false`, `STATE_PATH=.state/state.json`.

## Setup (local)
```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium   # or use system Chrome
cp .env.example .env
# set TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID
```

## Local commands
```bash
# discover (no Telegram)
PYTHONPATH=src python -m avengers_watch --discover

# dry run (prints messages, no Telegram)
PYTHONPATH=src python -m avengers_watch --once --dry-run

# real run (sends Telegram)
set -a; source .env; set +a
PYTHONPATH=src python -m avengers_watch --once

# local loop (default 180s + jitter)
set -a; source .env; set +a
PYTHONPATH=src python -m avengers_watch --loop
```

### Local every 3 minutes
No VPN needed locally (your local IP worked).

Option A (built-in loop):
```bash
cd /home/nishanth/dev/doomsday
set -a; source .env; set +a
# 180s default; for ~3 min set poll/jitter in code or run via cron below.
PYTHONPATH=src python -m avengers_watch --loop
```

Option B (cron every 3 min, recommended):
```bash
crontab -e
```
Add:
```cron
*/3 * * * * cd /home/nishanth/dev/doomsday && set -a && . ./.env && set +a && PYTHONPATH=src /usr/bin/python3 -m avengers_watch --once >> /tmp/avengers-watch.log 2>&1
```
Notes:
- Uses local `.env` (Telegram secrets). No ProtonVPN needed.
- Logs: `/tmp/avengers-watch.log`.
- Stop cron: remove line from `crontab -e`.

## GitHub Actions
Workflow: `.github/workflows/watch.yml`
- Schedule: every 30 min (`*/30 * * * *`, UTC) + manual `workflow_dispatch`.
- Runner: `ubuntu-latest`.

### Required Secrets
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`

### Required Variables
- `MOVIE_NAME` = `Avengers: Doomsday`
- `CITY` = `Hyderabad`
- `THEATRE_MATCH` = `Prasads Multiplex`
- `SCREEN_MATCH` = `PCX`
- `SPAM_ALERTS` = `5`
- `SPAM_BACKOFF_SECONDS` = `1.5`
- `SEAT_MAP_CHECK` = `true`
- `WORKFLOW_URL` = `https://github.com/NishanthAmabati/doomsday-watcher/actions/workflows/watch.yml`
- `HEADFUL` = `false` (or `true` for xvfb headed mode)
- `USE_PROTONVPN` = `false` (or `true` to route through Proton OpenVPN)

### Optional ProtonVPN secrets (only when `USE_PROTONVPN=true`)
- `PROTON_OVPN_CONFIG` = full `.ovpn` file contents
- `PROTON_OVPN_USERNAME` = Proton OpenVPN/IKEv2 username
- `PROTON_OVPN_PASSWORD` = Proton OpenVPN/IKEv2 password

Get Proton creds/config:
1. Proton Account → OpenVPN / IKEv2 username + password (not normal login password).
2. Proton Downloads → OpenVPN configuration (`GNU/Linux`, UDP, pick server). Copy full `.ovpn` into `PROTON_OVPN_CONFIG`.

## What worked (Cloudflare/blocked BMS on GitHub Actions)

Problem:
- Local PC worked.
- GitHub Actions (`ubuntu-latest`) got Cloudflare/challenge/block on BMS (datacenter runner IP reputation).

What we tried/found:
- Headless Playwright: worked locally, blocked on GH.
- Headed Playwright locally (`headless=False`): worked.
- `xvfb-run -a` headed mode locally: worked.
- ProtonVPN locally: OpenVPN auth succeeded (`Initialization Sequence Completed`), tunnel gave different IP (`tun0` up), watcher ran through VPN and parsed BMS rows successfully.

Workaround added (GH-only, no always-on PC):
- Workflow supports **headed browser under xvfb** (`HEADFUL=true`).
- Workflow supports **optional ProtonVPN OpenVPN** before watcher (`USE_PROTONVPN=true`) using secrets above.
- VPN connects, logs `IP after VPN:`, runs watcher, then disconnects.

Recommended debug order on GH:
1. `USE_PROTONVPN=false`, `HEADFUL=false` (baseline).
2. If blocked: `USE_PROTONVPN=false`, `HEADFUL=true`.
3. If still blocked: `USE_PROTONVPN=true`, `HEADFUL=true` (this worked).

Notes:
- Proton/datacenter/VPN IPs can still be blocked by Cloudflare; if blocked, try another Proton `.ovpn` server/country.
- `.env` is local only (gitignored). Never commit tokens/OVPN creds.
- GitHub Actions cache can be evicted -> rare duplicate alert possible.
