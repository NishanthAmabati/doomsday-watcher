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
    state_path: str = ".state/state.json"
    spam_alerts: int = 5
    spam_backoff_seconds: float = 1.5
    seat_map_check: bool = True
    workflow_url: str = ""
    headful: bool = False

    # Hardcoded (not env-configurable)
    bms_movie_url: str = ""
    poll_seconds: int = 180
    jitter_seconds: int = 30
    timeout_seconds: int = 45
    seat_check_max: int = 6
    loop: bool = False

    @classmethod
    def from_env(cls) -> "Config":
        return cls(
            telegram_bot_token=_env("TELEGRAM_BOT_TOKEN"),
            telegram_chat_id=_env("TELEGRAM_CHAT_ID"),
            movie_name=_env("MOVIE_NAME", "Avengers: Doomsday"),
            city=_env("CITY", "Hyderabad"),
            theatre_match=_env("THEATRE_MATCH", "Prasads Multiplex"),
            screen_match=_env("SCREEN_MATCH", "PCX"),
            state_path=_env("STATE_PATH", ".state/state.json"),
            spam_alerts=int(_env("SPAM_ALERTS", "5")),
            spam_backoff_seconds=float(_env("SPAM_BACKOFF_SECONDS", "1.5")),
            seat_map_check=_env("SEAT_MAP_CHECK", "true").lower() in {"1", "true", "yes", "on"},
            workflow_url=_env("WORKFLOW_URL", "").strip(),
            headful=_env("HEADFUL", "false").lower() in {"1", "true", "yes", "on"},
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
