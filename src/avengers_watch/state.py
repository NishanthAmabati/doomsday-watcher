from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from .models import Show


@dataclass(slots=True)
class State:
    seen: set[str] = field(default_factory=set)

    @classmethod
    def load(cls, path: str | Path) -> "State":
        p = Path(path)
        if not p.exists():
            return cls()
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            # corrupt/partial cache: start clean; may duplicate alert once.
            return cls()
        seen = data.get("seen", [])
        if not isinstance(seen, list):
            seen = []
        return cls(seen={str(x) for x in seen})

    def save(self, path: str | Path) -> None:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps({"seen": sorted(self.seen)}, indent=2), encoding="utf-8")
        tmp.replace(p)

    def diff_new(self, shows: Iterable[Show]) -> list[Show]:
        new: list[Show] = []
        for show in shows:
            k = show.key()
            if k not in self.seen:
                new.append(show)
        return new

    def mark_seen(self, shows: Iterable[Show]) -> None:
        for show in shows:
            self.seen.add(show.key())
