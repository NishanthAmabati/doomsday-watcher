from __future__ import annotations

import html
import json
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import requests
from requests.adapters import HTTPAdapter

from .models import ScreenSummary, Show

logger = logging.getLogger(__name__)

TELEGRAM_MAX_CHARS = 4096
IST = timezone(timedelta(hours=5, minutes=30))


def _esc(value: Any, default: str = "N/A") -> str:
    if value is None or value == "":
        return default
    return html.escape(str(value), quote=True)


def _now_ist() -> str:
    return datetime.now(IST).strftime("%d %b %Y, %H:%M IST")


def _truncate_lines(text: str, limit: int = TELEGRAM_MAX_CHARS) -> str:
    if len(text) <= limit:
        return text
    suffix = "\n...(truncated)"
    cut = text[: max(0, limit - len(suffix))]
    if "\n" in cut:
        cut = cut.rsplit("\n", 1)[0]
    return cut + suffix


def _is_pcx_screen(screen_name: str | None) -> bool:
    if not screen_name:
        return False
    normalized = screen_name.upper()
    return "PCX" in normalized or "SCREEN 6" in normalized or "SCREEN-6" in normalized


def _describe_seat_state(seat_selectable: bool | None) -> tuple[str, str]:
    """Return (short_label, operational_meaning)."""
    if seat_selectable is True:
        return (
            "BOOKABLE",
            "Seat map is active; tickets can be purchased immediately.",
        )
    if seat_selectable is False:
        return (
            "LISTED — NOT OPEN",
            "Showtime is indexed in the schedule, but booking is locked or sold out.",
        )
    return (
        "UNVERIFIED",
        "Showtime was parsed, but seat-selection status could not be confirmed.",
    )


def _summarize_inventory_meaning(screens: list[ScreenSummary]) -> str:
    """Explain the overall operational meaning of the current Prasads screen rows."""
    pcx_screens = [s for s in screens if _is_pcx_screen(s.screen)]
    other_screens = [s for s in screens if not _is_pcx_screen(s.screen)]

    pcx_open = any(s.seat_selectable is True for s in pcx_screens)
    other_open = any(s.seat_selectable is True for s in other_screens)

    if pcx_open:
        return "PCX bookings are live. Proceed to checkout immediately."
    if pcx_screens and not pcx_open:
        return (
            "PCX showtimes are indexed in the schedule, but seat selection is not open yet. "
            "Ticket sales typically unlock shortly after schedule indexing."
        )
    if other_open and not pcx_screens:
        return (
            "Standard Prasads screens are open for booking, while PCX (Screen 6) has not been "
            "published yet. PCX listings usually follow separately."
        )
    return "Showtimes are listed in the theatre feed, but no PCX seats are currently bookable."


class TelegramNotifier:
    def __init__(
        self,
        token: str,
        chat_id: str,
        timeout: int = 20,
        *,
        session: requests.Session | None = None,
    ) -> None:
        self.token = token.strip()
        self.chat_id = str(chat_id).strip()
        self.timeout = timeout
        self._owns_session = session is None
        self._session = session or requests.Session()
        if self._owns_session:
            self._session.mount("https://", HTTPAdapter(pool_connections=4, pool_maxsize=8))

    @property
    def enabled(self) -> bool:
        return bool(self.token and self.chat_id)

    def close(self) -> None:
        if self._owns_session:
            self._session.close()

    def _endpoint(self) -> str:
        return f"https://api.telegram.org/bot{self.token}/sendMessage"

    def send(
        self,
        text: str,
        *,
        button_url: str = "",
        button_text: str = "Update now",
        parse_mode: str | None = "HTML",
        silent: bool = False,
    ) -> dict[str, Any]:
        if not self.enabled:
            logger.debug("Telegram send skipped: token or chat_id missing")
            return {"ok": False, "skipped": True, "reason": "telegram not configured"}

        payload: dict[str, Any] = {
            "chat_id": self.chat_id,
            "text": _truncate_lines(text),
            "disable_web_page_preview": bool(button_url),
            "disable_notification": silent,
        }
        if parse_mode:
            payload["parse_mode"] = parse_mode
        if button_url:
            payload["reply_markup"] = {
                "inline_keyboard": [[{"text": button_text, "url": button_url}]]
            }

        try:
            resp = self._session.post(self._endpoint(), json=payload, timeout=self.timeout)
        except requests.RequestException as exc:
            safe_err = str(exc).replace(self.token, "<redacted>")
            raise RuntimeError(f"telegram request failed: {safe_err}") from exc

        try:
            data: dict[str, Any] = resp.json()
        except Exception:
            data = {
                "ok": False,
                "status_code": resp.status_code,
                "text": resp.text[:500].replace(self.token, "<redacted>"),
            }

        if resp.status_code == 429:
            retry_after = data.get("parameters", {}).get("retry_after")
            raise RuntimeError(f"telegram rate limited (retry_after={retry_after})")

        if resp.status_code >= 400 or not data.get("ok", False):
            safe_dump = json.dumps(data, ensure_ascii=False).replace(self.token, "<redacted>")
            raise RuntimeError(f"telegram send failed: {safe_dump[:800]}")

        return data

    def send_many_with_backoff(
        self,
        text: str,
        *,
        count: int = 5,
        base_delay: float = 1.5,
        button_url: str = "",
        button_text: str = "Update now",
        parse_mode: str | None = "HTML",
    ) -> int:
        sent = 0
        delay = max(0.0, base_delay)
        total = max(1, count)

        for i in range(total):
            prefix = f"<b>[ALERT {i + 1}/{total}]</b> " if total > 1 else ""
            self.send(
                prefix + text,
                button_url=button_url,
                button_text=button_text,
                parse_mode=parse_mode,
            )
            sent += 1
            if i < total - 1 and delay > 0:
                time.sleep(delay)
                delay = min(delay * 1.7, 15.0)
        return sent


def format_ticket_alert(show: Show, *, match_reason: str = "PCX showtime detected") -> str:
    state_label, state_meaning = _describe_seat_state(show.seat_selectable)
    screen_tag = "TARGET PCX" if _is_pcx_screen(show.screen) else "STANDARD"

    lines = [
        f"<b>PCX TICKET ALERT | {_esc(show.date, 'Date TBD')} at {_esc(show.time, 'Time TBD')}</b>",
        f"<b>{_esc(show.movie)}</b> — {_esc(show.screen, 'PCX Screen')} [{screen_tag}]",
        f"<b>State:</b> {state_label} ({_esc(show.price, 'Price TBD')}, Seats: {_esc(show.seats, 'N/A')})",
        f"<b>Meaning:</b> {state_meaning}",
        "",
        f"<b>Venue:</b> {_esc(show.theatre)}, {_esc(show.city)}",
        f"<b>Feed Status:</b> {_esc(show.status, 'unknown')} | Availability: {_esc(show.availability, 'unknown')}",
        f"<b>Trigger:</b> {_esc(match_reason)}",
        f"<b>Source:</b> {_esc(show.source)} | Checked {_now_ist()}",
    ]
    if show.booking_url:
        lines.append(f'<a href="{html.escape(show.booking_url, quote=True)}">Direct Booking Link</a>')
    return _truncate_lines("\n".join(lines))


def format_screen_inventory(screens: list[ScreenSummary], *, limit: int = 10) -> str:
    if not screens:
        return (
            "<b>Prasads Screen Breakdown (per date)</b>\n"
            "No screen rows parsed from Prasads Multiplex yet. "
            "Schedules for this title have not been published on the checked sources."
        )

    assessment = _summarize_inventory_meaning(screens)

    # group by date for per-date display
    by_date: dict[str, list[ScreenSummary]] = {}
    for s in screens:
        d = s.date or "Date TBD"
        by_date.setdefault(d, []).append(s)

    date_keys = sorted(by_date.keys())
    lines = [
        "<b>Prasads Screen Breakdown (per date)</b>",
        f"<b>Assessment:</b> {_esc(assessment)}",
        f"<b>Dates:</b> {_esc(', '.join(date_keys))}",
    ]

    shown = 0
    for d in date_keys:
        rows = by_date[d]
        lines.extend(["", f"<b>📅 Date: {_esc(d)}</b>"])
        for s in rows:
            if shown >= limit:
                break
            shown += 1
            state_label, state_meaning = _describe_seat_state(s.seat_selectable)
            role = "TARGET PCX" if _is_pcx_screen(s.screen) else "NON-PCX"
            screen_name = _esc(s.screen, "Unknown Screen")

            if s.times:
                visible_times = ", ".join(s.times[:8])
                overflow = f" (+{len(s.times) - 8} more)" if len(s.times) > 8 else ""
                times_display = f"{visible_times}{overflow}"
            else:
                times_display = "No showtimes listed"

            lines.extend(
                [
                    f"<b>{shown}. {screen_name}</b> [{role}]",
                    f"   State: <b>{state_label}</b>",
                    f"   Times: <code>{_esc(times_display)}</code>",
                    f"   Meaning: {state_meaning}",
                ]
            )
        if shown >= limit:
            break

    remaining = len(screens) - shown
    if remaining > 0:
        lines.extend(["", f"<i>... {remaining} additional screen rows omitted.</i>"])

    return "\n".join(lines)


def format_run_summary(
    *,
    checked: list[str],
    matches: int,
    new_alerts: int,
    duration_s: float,
    note: str = "",
    parsed: int = 0,
    prasads_rows: int = 0,
    pcx_rows: int = 0,
    screens: list[ScreenSummary] | None = None,
) -> str:
    if matches:
        outcome = f"MATCH ({matches} active, {new_alerts} new alerts)"
        outcome_meaning = "Actionable PCX listing matched configured alert rules."
    elif pcx_rows > 0:
        outcome = f"PCX INDEXED — NOT BOOKABLE ({pcx_rows} PCX rows)"
        outcome_meaning = "PCX rows exist in the feed but are not yet open for seat selection."
    elif prasads_rows > 0:
        outcome = f"PRASADS LISTED — NO PCX ({prasads_rows} non-PCX rows)"
        outcome_meaning = "Other Prasads screens are listed; PCX (Screen 6) has not appeared yet."
    else:
        outcome = "NO LISTINGS"
        outcome_meaning = "No Prasads showtimes detected across checked sources."

    sources = ", ".join(checked) if checked else "none"
    date_list = sorted({(s.date or "") for s in (screens or []) if (s.date or "")})
    dates_str = ", ".join(date_list) if date_list else "n/a"
    lines = [
        f"<b>avengers-watch | Run Report</b> ({_now_ist()})",
        f"<b>Outcome:</b> {outcome}",
        f"<b>Summary:</b> {outcome_meaning}",
        f"<b>Metrics:</b> {parsed} parsed | {prasads_rows} Prasads | {pcx_rows} PCX | {duration_s:.1f}s",
        f"<b>Dates checked:</b> {_esc(dates_str)}",
        f"<b>Sources:</b> {_esc(sources)}",
    ]
    if screens:
        lines.extend(["", format_screen_inventory(screens)])
    if note:
        lines.extend(["", f"<b>Note:</b> {_esc(note[:500])}"])
    return _truncate_lines("\n".join(lines))


def format_run_gist(
    *,
    matches: int,
    new_alerts: int,
    parsed: int = 0,
    prasads_rows: int = 0,
    pcx_rows: int = 0,
    note: str = "",
) -> str:
    if matches:
        status = f"MATCH ({matches} found, {new_alerts} new)"
    elif pcx_rows > 0:
        status = f"PCX INDEXED — NOT OPEN ({pcx_rows} PCX rows)"
    elif prasads_rows > 0:
        status = f"PRASADS ONLY — NO PCX ({prasads_rows} rows)"
    else:
        status = "NO LISTINGS"

    line = (
        f"<b>avengers-watch</b> ({_now_ist()}) | <b>{status}</b> | "
        f"parsed={parsed}, prasads={prasads_rows}, pcx={pcx_rows}, alerts={new_alerts}"
    )
    if note:
        line += f" | Note: {_esc(note[:180])}"
    return _truncate_lines(line)


def format_failure(*, source: str, error: str) -> str:
    return _truncate_lines(
        "\n".join(
            [
                f"<b>avengers-watch | Source Failure</b> ({_now_ist()})",
                f"<b>Source:</b> {_esc(source)}",
                f"<pre>{_esc(error[:1200])}</pre>",
            ]
        )
    )