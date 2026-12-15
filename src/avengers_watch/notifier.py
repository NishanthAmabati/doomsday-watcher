from __future__ import annotations

import json
import time
from typing import Any

import requests

from .models import ScreenSummary, Show


class TelegramNotifier:
    def __init__(self, token: str, chat_id: str, timeout: int = 20):
        self.token = token
        self.chat_id = chat_id
        self.timeout = timeout

    @property
    def enabled(self) -> bool:
        return bool(self.token and self.chat_id)

    def send(self, text: str, *, button_url: str = "", button_text: str = "Update now") -> dict[str, Any]:
        if not self.enabled:
            return {"ok": False, "skipped": True, "reason": "telegram not configured"}
        url = f"https://api.telegram.org/bot{self.token}/sendMessage"
        payload: dict[str, Any] = {
            "chat_id": self.chat_id,
            "text": text,
            "disable_web_page_preview": False,
        }
        if button_url:
            payload["reply_markup"] = {
                "inline_keyboard": [[{"text": button_text, "url": button_url}]]
            }
        resp = requests.post(url, json=payload, timeout=self.timeout)
        try:
            data = resp.json()
        except Exception:
            data = {"ok": False, "status_code": resp.status_code, "text": resp.text[:500]}
        if resp.status_code >= 400 or not data.get("ok", False):
            raise RuntimeError(f"telegram send failed: {json.dumps(data, ensure_ascii=False)[:800]}")
        return data

    def send_many_with_backoff(
        self,
        text: str,
        *,
        count: int = 5,
        base_delay: float = 1.5,
        button_url: str = "",
        button_text: str = "Update now",
    ) -> int:
        sent = 0
        delay = max(0.0, base_delay)
        for i in range(max(1, count)):
            prefix = f"[ALERT {i+1}/{count}]\n" if count > 1 else ""
            self.send(prefix + text, button_url=button_url, button_text=button_text)
            sent += 1
            if i < count - 1:
                time.sleep(delay)
                delay = min(delay * 1.7, 15.0)
        return sent


def _fmt_bool(v: bool | None) -> str:
    if v is True:
        return "YES"
    if v is False:
        return "NO"
    return "UNKNOWN"


def format_ticket_alert(show: Show, *, match_reason: str = "PCX showtime detected") -> str:
    lines = [
        "🚨 AVENGERS: DOOMSDAY PCX ALERT 🚨",
        f"Reason: {match_reason}",
        f"Movie: {show.movie}",
        f"Theatre: {show.theatre}",
        f"City: {show.city}",
        f"Screen: {show.screen or 'PCX/unknown'}",
        f"Date: {show.date or 'unknown'}",
        f"Time: {show.time or 'unknown'}",
        f"Status: {show.status or 'unknown'}",
        f"Seats selectable: {_fmt_bool(show.seat_selectable)}",
        f"Availability: {show.availability or 'unknown'}",
        f"Price: {show.price or 'unknown'}",
        f"Seats: {show.seats or 'unknown'}",
        f"Source: {show.source}",
        f"URL: {show.booking_url or 'n/a'}",
    ]
    return "\n".join(lines)


def format_screen_inventory(screens: list[ScreenSummary], *, limit: int = 10) -> str:
    if not screens:
        return "No Prasads screen rows parsed."
    lines = ["Prasads screen status:"]
    for s in screens[:limit]:
        times = ", ".join(s.times[:6]) if s.times else "-"
        more = "" if len(s.times) <= 6 else f" (+{len(s.times)-6} more)"
        lines.append(
            f"- {s.screen or 'UNKNOWN'} | date={s.date or '-'} | seats={_fmt_bool(s.seat_selectable)} | times={times}{more}"
        )
    if len(screens) > limit:
        lines.append(f"- ... +{len(screens)-limit} more screens")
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
    result = "MATCH" if matches else "no-match"
    if not matches and pcx_rows > 0:
        result = "PCX-SEEN-BUT-NOT-BOOKABLE"
    lines = [
        "🤖 avengers-watch run",
        f"Result: {result}",
        f"Sources: {', '.join(checked) if checked else 'none'}",
        f"Parsed: {parsed} | Prasads: {prasads_rows} | PCX: {pcx_rows}",
        f"Matches: {matches}",
        f"New alerts: {new_alerts}",
        f"Duration: {duration_s:.1f}s",
    ]
    if screens:
        lines.append("")
        lines.append(format_screen_inventory(screens))
    if note:
        lines.append("")
        lines.append(f"Note: {note[:500]}")
    return "\n".join(lines)


def format_run_gist(
    *,
    matches: int,
    new_alerts: int,
    parsed: int = 0,
    prasads_rows: int = 0,
    pcx_rows: int = 0,
    note: str = "",
) -> str:
    result = "MATCH" if matches else ("PCX-not-bookable" if pcx_rows > 0 else "no-match")
    line = f"🤖 avengers-watch gist | {result} | parsed={parsed} prasads={prasads_rows} pcx={pcx_rows} matches={matches} alerts={new_alerts}"
    if note:
        line += f" | {note[:180]}"
    return line


def format_failure(*, source: str, error: str) -> str:
    return "\n".join(
        [
            "⚠️ avengers-watch failure",
            f"Source: {source}",
            f"Error: {error[:1200]}",
        ]
    )
