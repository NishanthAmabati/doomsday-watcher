# avengers-watch

Watches `Prasads Multiplex, Hyderabad` for `Avengers: Doomsday` on `PCX` screen (BookMyShow only). Sends Telegram alerts.

## Behavior
- Source: BMS movie buytickets page (Playwright fallback when requests blocked).
- Match: movie `Avengers: Doomsday` + theatre `Prasads Multiplex` + screen `PCX`.
- Telegram on: new showtime match, every run summary, every failure (incl. blocked/403/429/challenge).
- Dedupe: `.state/state.json` (GitHub Actions cache).

## Local setup
```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium   # optional; system Chrome also works
cp .env.example .env
# set TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID
```

## Local commands
```bash
# discover what BMS exposes (no Telegram)
PYTHONPATH=src python -m avengers_watch --discover

# dry run (prints messages, no Telegram)
PYTHONPATH=src python -m avengers_watch --once --dry-run

# real run (sends Telegram)
set -a; source .env; set +a
PYTHONPATH=src python -m avengers_watch --once

# local loop (180s + jitter)
set -a; source .env; set +a
PYTHONPATH=src python -m avengers_watch --loop
```

## PCX lock
1. Run `--discover` locally.
2. Confirm PCX appears as `PCX` in parsed show row / page text.
3. If label differs, set `SCREEN_MATCH` (env/var) and adjust matcher.
4. Push.

## GitHub Actions
Workflow: `.github/workflows/watch.yml` (every 5 min + manual).

Add repo secrets:
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`

Optional repo variable:
- `BMS_MOVIE_URL` (default points to Avengers: Doomsday Hyderabad buytickets page)

## Notes / risks
- BMS may block datacenter IPs / show Cloudflare challenge; fetcher retries with Playwright.
- Page structure can drift; parser is heuristic and fail-loud on hard fetch errors.
- Cache eviction can cause rare duplicate alert.
