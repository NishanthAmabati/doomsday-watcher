from __future__ import annotations

import argparse
import logging
import random
import sys
import time

from .config import Config
from .fetchers.bms import BMSFetcher
from .matcher import match_shows
from .models import ScreenSummary, Show
from .notifier import TelegramNotifier, format_failure, format_run_gist, format_run_summary, format_ticket_alert
from .state import State

LOG = logging.getLogger("avengers_watch")


def setup_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stdout,
        force=True,
    )
    for name in ("urllib3", "requests", "playwright", "asyncio"):
        logging.getLogger(name).setLevel(logging.WARNING if not verbose else logging.INFO)


def _build_fetchers(cfg: Config):
    url = cfg.resolved_bms_movie_url()
    if cfg.bms_movie_url and not url:
        LOG.warning("BMS_MOVIE_URL ignored (not a BMS URL): %r", cfg.bms_movie_url)
    LOG.info("BMS URL: %s", url or "(auto/default)")
    return [
        BMSFetcher(
            movie_name=cfg.movie_name,
            city=cfg.city,
            movie_url=url,
            timeout=cfg.timeout_seconds,
            check_seat_map=cfg.seat_map_check,
            seat_check_max=cfg.seat_check_max,
        ),
    ]


def _log_shows(shows: list[Show], *, label: str) -> None:
    LOG.info("%s: %d", label, len(shows))
    for i, s in enumerate(shows, 1):
        LOG.info(
            "  [%d] movie=%s | theatre=%s | screen=%s | date=%s | time=%s | status=%s | seats_selectable=%s | price=%s | seats=%s | url=%s",
            i,
            s.movie,
            s.theatre,
            s.screen or "-",
            s.date or "-",
            s.time or "-",
            s.status or "-",
            ("YES" if s.seat_selectable is True else "NO" if s.seat_selectable is False else "UNKNOWN"),
            s.price or "-",
            s.seats or "-",
            s.booking_url or "-",
        )


def build_screen_summaries(shows: list[Show]) -> list[ScreenSummary]:
    # group by screen+date for Prasads rows
    grouped: dict[tuple[str, str], ScreenSummary] = {}
    for s in shows:
        if "prasads" not in (s.theatre or "").lower():
            continue
        key = ((s.screen or "UNKNOWN").upper(), s.date or "")
        g = grouped.get(key)
        if not g:
            g = ScreenSummary(screen=(s.screen or "UNKNOWN").upper(), date=s.date or "", times=[], seat_selectable=s.seat_selectable, status=s.status)
            grouped[key] = g
        if s.time and s.time not in g.times:
            g.times.append(s.time)
        # selectable: any True => True; else any False => False; else None
        if s.seat_selectable is True:
            g.seat_selectable = True
        elif g.seat_selectable is None and s.seat_selectable is False:
            g.seat_selectable = False
        # status priority
        if s.status == "available":
            g.status = "available"
        elif not g.status:
            g.status = s.status
    # stable sort: PCX first, then name
    items = list(grouped.values())
    items.sort(key=lambda x: (0 if x.screen == "PCX" else 1, x.screen, x.date))
    return items


def discover(cfg: Config) -> int:
    for fetcher in _build_fetchers(cfg):
        LOG.info("== discover source=%s ==", fetcher.name)
        try:
            result = fetcher.fetch()
        except Exception as e:
            LOG.error("discover error: %s", e)
            continue
        for note in result.notes:
            LOG.info("note: %s", note)
        _log_shows(result.shows, label="parsed rows")
        screens = build_screen_summaries(result.shows)
        LOG.info("screen summaries: %d", len(screens))
        for sc in screens:
            LOG.info("  screen=%s date=%s seats_selectable=%s times=%s", sc.screen, sc.date or '-', sc.seat_selectable, ','.join(sc.times) or '-')
    return 0


def run_once(cfg: Config, *, dry_run: bool = False, notify_summary: bool = True) -> int:
    cfg.validate(require_telegram=not dry_run)
    notifier = TelegramNotifier(cfg.telegram_bot_token, cfg.telegram_chat_id, timeout=cfg.timeout_seconds)
    state = State.load(cfg.state_path)

    t0 = time.time()
    checked: list[str] = []
    all_shows: list[Show] = []
    notes: list[str] = []
    errors: list[str] = []

    LOG.info("run start dry_run=%s movie=%s theatre=%s screen=%s", dry_run, cfg.movie_name, cfg.theatre_match, cfg.screen_match)
    LOG.info("state loaded: %d seen keys (%s)", len(state.seen), cfg.state_path)

    for fetcher in _build_fetchers(cfg):
        checked.append(fetcher.name)
        LOG.info("fetching source=%s", fetcher.name)
        try:
            result = fetcher.fetch()
            all_shows.extend(result.shows)
            notes.extend(result.notes)
            for note in result.notes:
                LOG.info("[%s] %s", fetcher.name, note)
            _log_shows(result.shows, label=f"{fetcher.name} parsed shows")
        except Exception as e:
            msg = f"{fetcher.name}: {e}"
            errors.append(msg)
            notes.append(msg)
            LOG.error("fetch failed: %s", msg)
            try:
                if not dry_run:
                    notifier.send(
                        format_failure(source=fetcher.name, error=str(e)),
                        button_url=cfg.workflow_url,
                        button_text="Run check now",
                    )
                    LOG.info("telegram failure alert sent for source=%s", fetcher.name)
                else:
                    print("[dry-run] failure alert:\n" + format_failure(source=fetcher.name, error=str(e)))
            except Exception as notify_err:
                notes.append(f"telegram notify failed: {notify_err}")
                LOG.error("telegram failure alert send failed: %s", notify_err)

    prasads_rows = [s for s in all_shows if "prasads" in (s.theatre or "").lower()]
    _log_shows(prasads_rows, label="Prasads rows (pre-match)")
    screen_summaries = build_screen_summaries(all_shows)
    LOG.info("screen summaries:")
    for sc in screen_summaries:
        LOG.info("  - %s | date=%s | seats_selectable=%s | status=%s | times=%s",
                 sc.screen, sc.date or '-', ('YES' if sc.seat_selectable is True else 'NO' if sc.seat_selectable is False else 'UNKNOWN'), sc.status or '-', ', '.join(sc.times) or '-')

    matches = match_shows(
        all_shows,
        movie_name=cfg.movie_name,
        theatre_name=cfg.theatre_match,
        screen_name=cfg.screen_match,
        city=cfg.city,
    )
    _log_shows(matches, label="MATCHED rows")

    pcx_rows = [s for s in prasads_rows if "pcx" in ((s.screen or "") + " " + " ".join(str(v) for v in (s.raw or {}).values())).lower()]
    pcx_bookable = [s for s in pcx_rows if s.seat_selectable is True]
    if pcx_rows and not matches:
        LOG.warning("PCX rows seen but no matches. Check matcher/screen parsing.")
    if pcx_rows and not pcx_bookable:
        LOG.info("PCX present but not bookable (likely sold out).")

    new_matches = state.diff_new(matches)
    LOG.info("new matches after dedupe: %d", len(new_matches))

    new_alerts = 0
    for show in new_matches:
        is_pcx = "pcx" in (show.screen or "").lower() or cfg.screen_match.lower() == "pcx"
        # spam only for truly bookable PCX matches
        repeat = cfg.spam_alerts if (is_pcx and show.seat_selectable is True) else 1
        if is_pcx and show.seat_selectable is True:
            reason = "PCX tickets look BOOKABLE on BMS (availStatus available)"
        elif is_pcx and show.seat_selectable is False:
            reason = "PCX showtime listed but BMS marks SOLD OUT / not bookable"
        elif is_pcx:
            reason = "PCX showtime listed (seat status unknown)"
        else:
            reason = f"{cfg.screen_match} showtime listed"
        msg = format_ticket_alert(show, match_reason=reason)
        if dry_run:
            for i in range(repeat):
                print(f"[dry-run] ticket alert {i+1}/{repeat}:\n{msg}")
                if i < repeat - 1:
                    print(f"[dry-run] backoff {min(cfg.spam_backoff_seconds * (1.7 ** i), 15.0):.1f}s")
        else:
            sent = notifier.send_many_with_backoff(
                msg,
                count=repeat,
                base_delay=cfg.spam_backoff_seconds,
                button_url=show.booking_url or cfg.workflow_url,
                button_text="Open booking / update",
            )
            LOG.info("telegram ticket alerts sent count=%s for %s %s screen=%s", sent, show.date, show.time, show.screen)
        new_alerts += 1

    # mark seen only after alert attempt path completed for this run.
    state.mark_seen(new_matches)
    state.save(cfg.state_path)
    LOG.info("state saved: %d seen keys", len(state.seen))

    duration = time.time() - t0
    summary = format_run_summary(
        checked=checked,
        matches=len(matches),
        new_alerts=new_alerts,
        duration_s=duration,
        parsed=len(all_shows),
        prasads_rows=len(prasads_rows),
        pcx_rows=len(pcx_rows),
        screens=screen_summaries,
        note=" | ".join(notes[-5:]),
    )

    if notify_summary:
        if dry_run:
            print("[dry-run] run summary:\n" + summary)
        else:
            try:
                notifier.send(summary, button_url=cfg.workflow_url, button_text="Run check now")
                LOG.info("telegram run summary sent")
            except Exception as e:
                LOG.error("summary notify failed: %s", e)
                return 2

    LOG.info("run done duration=%.1fs errors=%d matches=%d new_alerts=%d", duration, len(errors), len(matches), new_alerts)
    return 1 if errors else 0


def run_loop(cfg: Config, *, dry_run: bool = False) -> int:
    while True:
        code = run_once(cfg, dry_run=dry_run, notify_summary=True)
        if not cfg.loop:
            return code
        jitter = random.randint(0, max(cfg.jitter_seconds, 0))
        sleep_s = cfg.poll_seconds + jitter
        LOG.info("sleeping %ss", sleep_s)
        time.sleep(sleep_s)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Watch Prasads PCX for Avengers: Doomsday tickets (BMS)")
    p.add_argument("--once", action="store_true", help="run one check and exit (default)")
    p.add_argument("--loop", action="store_true", help="loop forever (local)")
    p.add_argument("--dry-run", action="store_true", help="no Telegram; print alerts")
    p.add_argument("--discover", action="store_true", help="print fetched rows for PCX rule locking")
    p.add_argument("--no-summary", action="store_true", help="skip per-run summary Telegram")
    p.add_argument("--quiet", action="store_true", help="less terminal logs")
    p.add_argument("--verbose", action="store_true", help="debug logs (includes library logs)")
    args = p.parse_args(argv)

    setup_logging(verbose=args.verbose and not args.quiet)
    cfg = Config.from_env()
    if args.loop:
        cfg.loop = True

    if args.discover:
        return discover(cfg)

    if args.loop:
        return run_loop(cfg, dry_run=args.dry_run)
    return run_once(cfg, dry_run=args.dry_run, notify_summary=not args.no_summary)


if __name__ == "__main__":
    raise SystemExit(main())
