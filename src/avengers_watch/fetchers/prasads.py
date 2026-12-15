from __future__ import annotations

import json
import re
from typing import Any

import requests

from ..models import Show
from .base import FetchError, FetchResult
from .browser import render_page_html

UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)


class PrasadsFetcher:
    name = "prasads"

    def __init__(
        self,
        *,
        movie_name: str,
        city: str = "Hyderabad",
        url: str = "https://www.prasads.in/",
        timeout: int = 25,
        allow_browser_fallback: bool = True,
    ):
        self.movie_name = movie_name
        self.city = city
        self.url = url
        self.timeout = timeout
        self.allow_browser_fallback = allow_browser_fallback
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": UA, "Accept-Language": "en-IN,en;q=0.9"})

    def fetch(self) -> FetchResult:
        notes: list[str] = []
        html = ""
        try:
            r = self.session.get(self.url, timeout=self.timeout)
            if r.status_code in {403, 429}:
                raise FetchError(f"Prasads blocked/status {r.status_code} at {self.url}")
            if r.status_code >= 400:
                raise FetchError(f"Prasads HTTP {r.status_code} at {self.url}")
            html = r.text
            shows = self._extract(html)
        except Exception as e:
            notes.append(f"Prasads requests path failed: {e}")
            shows = []

        if not shows and self.allow_browser_fallback:
            notes.append("Prasads: trying Playwright fallback")
            try:
                html2 = render_page_html(self.url, timeout_ms=self.timeout * 1000, ignore_https_errors=True)
                html = html2
                shows = self._extract(html2)
                if shows:
                    notes.append(f"Prasads: Playwright fallback parsed {len(shows)} show rows")
                else:
                    notes.append("Prasads: Playwright fallback parsed no show rows")
            except Exception as e:
                notes.append(f"Prasads: Playwright fallback failed: {e}")
                # if requests also failed, surface combined error
                if not html:
                    raise FetchError("; ".join(notes[-2:])) from e

        if not shows:
            notes.append("Prasads: no show blocks parsed (site JS/render drift or no shows yet)")
            title = self._html_title(html)
            if title:
                notes.append(f"Prasads page title: {title}")
        else:
            notes.append(f"Prasads: parsed {len(shows)} show rows")
        return FetchResult(shows=shows, notes=notes, source=self.name)

    def _extract(self, html: str) -> list[Show]:
        found: list[Show] = []

        for blob in re.findall(r"<script[^>]*>(.*?)</script>", html, flags=re.S | re.I):
            blob = blob.strip()
            if not blob or ("prasads" not in blob.lower() and "avengers" not in blob.lower() and "pcx" not in blob.lower()):
                continue
            if blob.startswith("{") or blob.startswith("["):
                try:
                    data = json.loads(blob)
                except Exception:
                    continue
                self._walk(data, found)

        # Heuristic text scan: discover signal only.
        text = re.sub(r"<[^>]+>", " ", html)
        text = re.sub(r"\s+", " ", text)
        if re.search(r"avengers\s*:?\s*doomsday", text, flags=re.I) and re.search(r"\bpcx\b", text, flags=re.I):
            found.append(
                Show(
                    source=self.name,
                    movie="Avengers: Doomsday",
                    theatre="Prasads Multiplex",
                    city=self.city,
                    screen="PCX",
                    date="",
                    time="",
                    status="mentioned-on-page",
                    booking_url=self.url,
                    raw={"hint": "text-match"},
                )
            )

        uniq: dict[str, Show] = {s.key(): s for s in found}
        return list(uniq.values())

    def _walk(self, node: Any, found: list[Show]) -> None:
        if isinstance(node, dict):
            blob = " ".join(str(v) for v in node.values() if isinstance(v, (str, int, float)))
            low = blob.lower()
            if ("avengers" in low and "doomsday" in low) or ("pcx" in low and "prasads" in low):
                movie = str(node.get("movie") or node.get("title") or node.get("name") or "Avengers: Doomsday")
                theatre = str(node.get("theatre") or node.get("cinema") or node.get("venue") or "Prasads Multiplex")
                screen = str(node.get("screen") or node.get("format") or node.get("experience") or node.get("auditorium") or "")
                date = str(node.get("date") or node.get("showDate") or "")
                time = str(node.get("time") or node.get("showTime") or "")
                status = str(node.get("status") or node.get("availability") or "")
                url = str(node.get("url") or node.get("bookingUrl") or self.url)
                if "pcx" in (screen.lower() + " " + low):
                    found.append(
                        Show(
                            source=self.name,
                            movie=movie,
                            theatre=theatre,
                            city=self.city,
                            screen=screen or "PCX",
                            date=date,
                            time=time,
                            status=status or "unknown",
                            booking_url=url,
                            raw={k: v for k, v in node.items() if isinstance(v, (str, int, float, bool))},
                        )
                    )
            for v in node.values():
                self._walk(v, found)
        elif isinstance(node, list):
            for item in node:
                self._walk(item, found)

    def _html_title(self, html: str) -> str:
        m = re.search(r"<title>(.*?)</title>", html, flags=re.S | re.I)
        return re.sub(r"\s+", " ", m.group(1)).strip() if m else ""
