from __future__ import annotations

from dataclasses import asdict, dataclass, field
from hashlib import sha256
from typing import Any


def _norm(value: str | None) -> str:
    return " ".join((value or "").strip().lower().split())


@dataclass(slots=True)
class Show:
    source: str
    movie: str
    theatre: str
    city: str = "Hyderabad"
    screen: str = ""
    date: str = ""
    time: str = ""
    status: str = ""
    booking_url: str = ""
    price: str = ""
    seats: str = ""
    seat_selectable: bool | None = None
    availability: str = ""  # available/sold_out/unknown
    raw: dict[str, Any] | None = None

    def key(self) -> str:
        base = "|".join(
            [
                _norm(self.source),
                _norm(self.movie),
                _norm(self.theatre),
                _norm(self.screen),
                _norm(self.date),
                _norm(self.time),
                _norm(self.booking_url),
            ]
        )
        return sha256(base.encode("utf-8")).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("raw", None)
        return d


@dataclass(slots=True)
class ScreenSummary:
    screen: str
    date: str = ""
    times: list[str] = field(default_factory=list)
    seat_selectable: bool | None = None
    status: str = ""
