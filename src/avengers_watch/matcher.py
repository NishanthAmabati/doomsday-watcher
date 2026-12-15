from __future__ import annotations

import re
from typing import Iterable

from .models import Show


def norm(value: str | None) -> str:
    return " ".join((value or "").strip().lower().split())


def movie_matches(title: str, wanted: str = "Avengers: Doomsday") -> bool:
    t = norm(title)
    w = norm(wanted)
    if not t:
        return False
    if w and w in t:
        return True
    # Guarded alias: must contain both tokens.
    return "avengers" in t and "doomsday" in t


def theatre_matches(theatre: str, wanted: str = "Prasads Multiplex") -> bool:
    t = norm(theatre)
    needle = norm(wanted)
    if not t:
        return False
    if "prasads" not in t:
        return False
    # Accept "Prasads Multiplex" / "Prasads IMAX" etc? user said only Prasads Multiplex Hyderabad + PCX.
    # Keep strict enough: must contain "prasads" and "multiplex" (or exact wanted tokens).
    wanted_tokens = [tok for tok in needle.split() if tok]
    return all(tok in t for tok in wanted_tokens)


def screen_matches(*values: str | None, wanted: str = "PCX") -> bool:
    needle = norm(wanted)
    if not needle:
        return False
    pattern = re.compile(rf"(?<![a-z0-9]){re.escape(needle)}(?![a-z0-9])", re.IGNORECASE)
    for value in values:
        text = (value or "").strip()
        if text and pattern.search(text):
            return True
    return False


def is_bookable_status(status: str | None) -> bool:
    s = norm(status)
    if not s:
        # unknown status: keep visible, do not drop.
        return True
    blocked = [
        "sold out",
        "soldout",
        "unavailable",
        "closed",
        "cancelled",
        "canceled",
        "not available",
        "mention-only",
    ]
    if any(x in s for x in blocked):
        return False
    # Unknown but non-empty statuses are allowed (source-specific).
    return True


def match_shows(
    shows: Iterable[Show],
    *,
    movie_name: str = "Avengers: Doomsday",
    theatre_name: str = "Prasads Multiplex",
    screen_name: str = "PCX",
    city: str = "Hyderabad",
) -> list[Show]:
    out: list[Show] = []
    for show in shows:
        if city and norm(show.city) and norm(city) not in norm(show.city):
            continue
        if not movie_matches(show.movie, movie_name):
            continue
        if not theatre_matches(show.theatre, theatre_name):
            continue
        raw_text = " ".join(str(v) for v in (show.raw or {}).values()) if show.raw else ""
        if not screen_matches(show.screen, raw_text, wanted=screen_name):
            continue
        if not is_bookable_status(show.status):
            continue
        out.append(show)
    return out
