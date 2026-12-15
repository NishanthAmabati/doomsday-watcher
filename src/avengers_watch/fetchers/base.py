from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from ..models import Show


class FetchError(RuntimeError):
    pass


@dataclass(slots=True)
class FetchResult:
    shows: list[Show]
    notes: list[str]
    source: str


class Fetcher(Protocol):
    name: str

    def fetch(self) -> FetchResult: ...
