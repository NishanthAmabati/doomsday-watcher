from __future__ import annotations

import os
from dataclasses import dataclass


def _env(name: str, default: str = "") -> str:
    value = os.getenv(name)
    return default if value is None or value == "" else value


@dataclass(slots=True)
class Config:
    telegram_bot_token: str
    telegram_chat_id: str
    movie_name: str = "Avengers: Doomsday"
    city: str = "Hyderabad"
    theatre_match: str = "Prasads Multiplex"
    screen_match: str = "PCX"
    poll_seconds: int = 180
    jitter_seconds: int = 30
    loop: bool = False
    # Optional. If empty, watcher auto-discovers BMS movie page by title.
    bms_movie_url: str = ""
    state_path: str = ".state/state.json"
    timeout_seconds: int = 35
    spam_alerts: int = 5
    spam_backoff_seconds: float = 1.5
    seat_map_check: bool = True
    seat_check_max: int = 6
    workflow_url: str = ""

    @classmethod
    def from_env(cls) -> "Config":
        return cls(
            telegram_bot_token=_env("TELEGRAM_BOT_TOKEN"),
            telegram_chat_id=_env("TELEGRAM_CHAT_ID"),
            movie_name=_env("MOVIE_NAME", "Avengers: Doomsday"),
            city=_env("CITY", "Hyderabad"),
            theatre_match=_env("THEATRE_MATCH", "Prasads Multiplex"),
            screen_match=_env("SCREEN_MATCH", "PCX"),
            poll_seconds=int(_env("POLL_SECONDS", "180")),
            jitter_seconds=int(_env("JITTER_SECONDS", "30")),
            loop=_env("LOOP", "false").lower() in {"1", "true", "yes", "on"},
            bms_movie_url=_env("BMS_MOVIE_URL", "").strip(),
            state_path=_env("STATE_PATH", ".state/state.json"),
            timeout_seconds=int(_env("TIMEOUT_SECONDS", "35")),
            spam_alerts=int(_env("SPAM_ALERTS", "5")),
            spam_backoff_seconds=float(_env("SPAM_BACKOFF_SECONDS", "1.5")),
            seat_map_check=_env("SEAT_MAP_CHECK", "true").lower() in {"1","true","yes","on"},
            seat_check_max=int(_env("SEAT_CHECK_MAX", "6")),
            workflow_url=_env("WORKFLOW_URL", "").strip(),
        )

    def resolved_bms_movie_url(self) -> str:
        # No hard fail on missing/unknown URL; fetcher can auto-discover.
        url = (self.bms_movie_url or "").strip()
        if not url:
            return ""
        low = url.lower()
        if "bookmyshow.com" in low:
            return url
        return ""

    def validate(self, require_telegram: bool = True) -> None:
        if require_telegram:
            if not self.telegram_bot_token:
                raise ValueError("missing TELEGRAM_BOT_TOKEN")
            if not self.telegram_chat_id:
                raise ValueError("missing TELEGRAM_CHAT_ID")
        if self.poll_seconds < 30:
            raise ValueError("POLL_SECONDS too low; min 30")
        if self.spam_alerts < 1:
            raise ValueError("SPAM_ALERTS min 1")
