from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from typing import Any

from ..models import Show
from .base import FetchError, FetchResult
from .browser import render_page_html


def _env_truthy(name: str) -> bool:
    import os
    return (os.getenv(name, "") or "").strip().lower() in {"1","true","yes","on"}


def _date_from_url(url: str) -> str:
    m = re.search(r"(?<!\d)(20\d{2})(\d{2})(\d{2})(?!\d)", url or "")
    if not m:
        return ""
    y, mo, d = m.groups()
    return f"{y}-{mo}-{d}"


PRASADS_NAME = "Prasads Multiplex: Hyderabad"
DEFAULT_MOVIE_URL = "https://in.bookmyshow.com/movies/hyderabad/avengers-doomsday/buytickets/ET00439706"


class BMSFetcher:
    name = "bms"

    def __init__(
        self,
        *,
        movie_name: str,
        city: str = "Hyderabad",
        movie_url: str = "",
        timeout: int = 35,
        allow_browser_fallback: bool = True,
        check_seat_map: bool = True,
        seat_check_max: int = 6,
    ):
        self.movie_name = movie_name
        self.city = city
        self.movie_url = (movie_url or "").strip()
        self.timeout = timeout
        self.allow_browser_fallback = allow_browser_fallback
        self.check_seat_map = check_seat_map
        self.seat_check_max = max(0, seat_check_max)

    def fetch(self) -> FetchResult:
        notes: list[str] = []
        seed_url = self.movie_url or DEFAULT_MOVIE_URL
        if self.movie_url:
            notes.append(f"url: {seed_url}")
        else:
            notes.append(f"BMS_MOVIE_URL not set; using default movie page: {seed_url}")

        urls_to_try = [seed_url]
        all_shows: list[Show] = []
        seen_urls: set[str] = set()
        page_title = ""
        hints = {"avengers": False, "doomsday": False, "prasads": False, "pcx": False}

        # fetch seed first
        html, final_url = self._fetch_html(seed_url)
        seen_urls.add(final_url)
        seen_urls.add(seed_url)
        page_title = self._html_title(html) or page_title
        low = (html or "").lower()
        for k in hints:
            hints[k] = hints[k] or (k in low if k != "pcx" else ("pcx" in low))

        page_date = _date_from_url(final_url) or _date_from_url(seed_url) or self._detect_date_from_html(html)
        shows = self._extract_shows_from_html(html, final_url, page_date=page_date)
        all_shows.extend(shows)

        # Auto-discover other date URLs for same movie on BMS (date auto-update support)
        date_urls = self._extract_date_urls(html, final_url)
        for du in date_urls:
            if du in seen_urls:
                continue
            # keep movie buytickets pages only (avoid cinema pages/noise)
            if '/movies/' not in du.lower() or 'buytickets' not in du.lower():
                continue
            urls_to_try.append(du)
            seen_urls.add(du)

        # Also probe specific target dates (19th/20th for now) so we don't miss them
        base = final_url or seed_url
        for ymd in ("20261219", "20261220"):
            du = self._date_url_for_ymd(base, ymd)
            if not du or du in seen_urls:
                continue
            urls_to_try.append(du)
            seen_urls.add(du)

        # cap total pages
        urls_to_try = urls_to_try[:8]

        for du in urls_to_try[1:]:
            try:
                dhtml, dfinal = self._fetch_html(du)
                seen_urls.add(dfinal)
                dtitle = self._html_title(dhtml)
                if dtitle:
                    page_title = page_title or dtitle
                dlow = (dhtml or "").lower()
                for k in hints:
                    hints[k] = hints[k] or (k in dlow if k != "pcx" else ("pcx" in dlow))
                ddate = _date_from_url(dfinal) or _date_from_url(du) or self._detect_date_from_html(dhtml)
                dshows = self._extract_shows_from_html(dhtml, dfinal, page_date=ddate)
                all_shows.extend(dshows)
            except Exception as e:
                notes.append(f"date page failed {du}: {e}")

        notes.append(f"playwright: fetched {len(urls_to_try)} page(s)")
        if page_title:
            notes.append(f"page title: {page_title}")
        notes.append(
            "hints: "
            f"avengers={hints['avengers']} doomsday={hints['doomsday']} prasads={hints['prasads']} pcx={hints['pcx']}"
        )
        dates = sorted({s.date for s in all_shows if s.date})
        if dates:
            notes.append(f"dates seen: {', '.join(dates[:6])}{'...' if len(dates)>6 else ''}")
        else:
            notes.append("page date: unknown (URL has no date; BMS page default date)")

        # fill missing dates
        for s in all_shows:
            if not s.date:
                s.date = page_date

        # dedupe shows
        uniq: dict[str, Show] = {s.key(): s for s in all_shows if s.movie or s.theatre}
        shows = list(uniq.values())

        # drop noisy venue-seen rows when concrete listed rows exist for same screen+date
        listed_keys = {(r.theatre, r.date, r.screen) for r in shows if r.time}
        filtered: list[Show] = []
        for r in shows:
            if r.status == "venue-seen" and not r.time and (r.theatre, r.date, r.screen) in listed_keys:
                continue
            filtered.append(r)
        shows = filtered

        notes.append(f"parsed {len(shows)} show rows")
        if not shows:
            notes.append("no structured show rows parsed (no shows listed yet or markup drift)")
        prasads_rows = [s for s in shows if "prasads" in (s.theatre or "").lower()]
        pcx_rows = [s for s in prasads_rows if "pcx" in (s.screen or "").lower()]
        notes.append(f"prasads_rows={len(prasads_rows)} pcx_rows={len(pcx_rows)}")
        return FetchResult(shows=shows, notes=notes, source=self.name)

    def _fetch_html(self, url: str) -> tuple[str, str]:
        try:
            # render_page_html returns html only; use browser helper via inline fetch for final URL
            from playwright.sync_api import sync_playwright  # type: ignore
            from .browser import _find_chrome
        except Exception as e:
            raise FetchError("playwright not installed") from e
        headless = not _env_truthy("HEADFUL")

        last_err: Exception | None = None
        with sync_playwright() as p:
            attempts = []
            exe = _find_chrome()
            if exe:
                attempts.append({"executable_path": exe})
            attempts.append({})
            for kwargs in attempts:
                browser = None
                context = None
                try:
                    browser = p.chromium.launch(
                        headless=headless,
                        args=["--disable-blink-features=AutomationControlled", "--no-sandbox", "--disable-dev-shm-usage"],
                        **kwargs,
                    )
                    context = browser.new_context(
                        user_agent=(
                            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                            "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
                        ),
                        locale="en-IN",
                        timezone_id="Asia/Kolkata",
                        viewport={"width": 1366, "height": 900},
                        ignore_https_errors=False,
                    )
                    context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined});")
                    page = context.new_page()
                    page.goto(url, wait_until="domcontentloaded", timeout=self.timeout * 1000)
                    page.wait_for_timeout(3000)
                    html = page.content()
                    final_url = page.url
                    title = (page.title() or "").strip().lower()
                    lower = (title + " " + html[:3000]).lower()
                    if any(m in lower for m in ["attention required", "just a moment", "access denied"]) and len(html) < 20000:
                        raise RuntimeError(f"blocked/challenge page ({title})")
                    return html, final_url
                except Exception as e:
                    last_err = e
                finally:
                    try:
                        if context:
                            context.close()
                    except Exception:
                        pass
                    try:
                        if browser:
                            browser.close()
                    except Exception:
                        pass
        raise FetchError(f"playwright fetch failed: {last_err}")

    def _detect_date_from_html(self, html: str) -> str:
        # Best-effort: look for YYYYMMDD in rendered links/text
        m = re.search(r"/buytickets/[^\"'\s]*/(20\d{2})(\d{2})(\d{2})", html or "", flags=re.I)
        if m:
            y, mo, d = m.groups()
            return f"{y}-{mo}-{d}"
        return ""

    def _date_url_for_ymd(self, base_url: str, ymd: str) -> str:
        """Return buytickets URL for specific YYYYMMDD."""
        if not base_url or not re.fullmatch(r"20\d{6}", ymd or ""):
            return ""
        if re.search(r"(?<!\d)20\d{6}(?!\d)", base_url):
            return re.sub(r"(?<!\d)20\d{6}(?!\d)", ymd, base_url, count=1)
        m = re.search(r"(/buytickets/[^/?#]+/[^/?#]+)", base_url)
        if m:
            return base_url[:m.end()] + f"/{ymd}" + base_url[m.end():]
        return base_url.rstrip("/") + f"/{ymd}"

    def _date_variant_url(self, base_url: str, base_date: str, *, delta_days: int) -> str:
        if not base_url:
            return ""
        d = None
        if base_date:
            try:
                d = datetime.strptime(base_date, "%Y-%m-%d")
            except Exception:
                d = None
        if d is None:
            d = datetime.now()
        nd = d + timedelta(days=delta_days)
        ymd = nd.strftime("%Y%m%d")
        return self._date_url_for_ymd(base_url, ymd)

    def _extract_date_urls(self, html: str, base_url: str) -> list[str]:
        out: list[str] = []
        # BMS date links often include /buytickets/<event>/<YYYYMMDD>
        for m in re.finditer(r'href=["\']([^"\']*/buytickets/[^"\']*/20\d{6}[^"\']*)["\']', html or "", flags=re.I):
            href = m.group(1)
            if href.startswith("/"):
                href = "https://in.bookmyshow.com" + href
            if "bookmyshow.com" not in href.lower():
                continue
            # keep same movie/event path when possible
            if "avengers" in base_url.lower() and "avengers" not in href.lower() and "doomsday" not in href.lower():
                # still may be same event with different encoding; keep loose
                pass
            out.append(href)
        # dedupe preserve order
        seen: set[str] = set()
        uniq: list[str] = []
        for u in out:
            if u in seen:
                continue
            seen.add(u)
            uniq.append(u)
        return uniq[:5]

    def _extract_shows_from_html(self, html: str, page_url: str, *, page_date: str = "") -> list[Show]:
        # Prefer structured BMS page JSON (contains sessionId/availStatus/attributes).
        shows = self._extract_structured_shows(html, page_url, page_date=page_date)
        if shows:
            return shows
        # Fallback: loose HTML scan
        return self._extract_prasads_html_rows_legacy(html, page_url, page_date=page_date)

    def _extract_structured_shows(self, html: str, page_url: str, *, page_date: str = "") -> list[Show]:
        if not html:
            return []
        # Map sessionId -> venueName when available (best effort)
        session_to_venue: dict[str, str] = {}
        # Pattern seen in BMS payloads: venue blocks and showtime groups; try to capture venueName near sessionIds
        for vm in re.finditer(r'"VenueName"\s*:\s*"([^"]+)"(?:(?!"VenueName").){0,6000}?"SessionId"\s*:\s*"(\d+)"', html, flags=re.S):
            session_to_venue[vm.group(2)] = vm.group(1)
        for vm in re.finditer(r'"SessionId"\s*:\s*"(\d+)"(?:(?!"SessionId").){0,2000}?"VenueName"\s*:\s*"([^"]+)"', html, flags=re.S):
            session_to_venue.setdefault(vm.group(1), vm.group(2))
        # Common BMS format: "VenueCode":"PRHN"..."VenueName":"Prasads..."
        venue_name_by_code: dict[str, str] = {}
        for vm in re.finditer(r'"VenueCode"\s*:\s*"([^"]+)"\s*,\s*"VenueName"\s*:\s*"([^"]+)"', html):
            venue_name_by_code[vm.group(1)] = vm.group(2)
        for vm in re.finditer(r'"VenueName"\s*:\s*"([^"]+)"\s*,\s*"VenueCode"\s*:\s*"([^"]+)"', html):
            venue_name_by_code.setdefault(vm.group(2), vm.group(1))

        # capture showtime objects
        show_re = re.compile(
            r'\{[^{}]*"sessionId"\s*:\s*"(?P<session>\d+)"[^{}]*"availStatus"\s*:\s*"(?P<avail>[^"]*)"[^{}]*"showDateCode"\s*:\s*"(?P<dcode>\d{8})"[^{}]*"showTime"\s*:\s*"(?P<time>[^"]+)"[^{}]*"attributes"\s*:\s*"(?P<attr>[^"]*)"[^{}]*\}',
            flags=re.S,
        )
        # also allow different key order by trying a looser approach
        objs: list[dict[str, Any]] = []
        for m in show_re.finditer(html):
            objs.append(m.groupdict())
        if not objs:
            # looser: parse any object containing required keys
            for m in re.finditer(r'\{[^{}]*"sessionId"[^{}]*"availStatus"[^{}]*"showTime"[^{}]*\}', html):
                try:
                    obj = json.loads(m.group(0))
                except Exception:
                    continue
                if obj.get('sessionId') and obj.get('showTime'):
                    objs.append({
                        'session': str(obj.get('sessionId')),
                        'avail': str(obj.get('availStatus', '')),
                        'dcode': str(obj.get('showDateCode', '')),
                        'time': str(obj.get('showTime', '')),
                        'attr': str(obj.get('attributes', '')),
                    })

        if not objs:
            return []

        # Determine which sessions belong to Prasads by nearby text window if map missing
        prhn_present = 'prhn' in html.lower() or 'prasads multiplex' in html.lower()
        out: list[Show] = []
        for o in objs:
            session = str(o.get('session') or '')
            avail = str(o.get('avail') or '').strip()
            dcode = str(o.get('dcode') or '')
            time_text = " ".join(str(o.get('time') or '').upper().split())
            attr = str(o.get('attr') or '').strip()
            attr_low = attr.lower()

            venue = session_to_venue.get(session, '')
            # Try to detect PRHN/prasads by checking a local window around this sessionId
            is_prasads = False
            if venue:
                is_prasads = 'prasads' in venue.lower()
            if not is_prasads:
                # Look around sessionId for venue markers (BMS minified JSON can be far from venue label)
                pos = html.find(f'"sessionId":"{session}"')
                if pos != -1:
                    window = html[max(0, pos-12000):pos+3000].lower()
                    has_prhn = 'prhn' in window
                    has_prasads = 'prasads multiplex' in window or 'prasads' in window
                    # PRHN code is strong signal for Prasads Multiplex Hyderabad
                    is_prasads = has_prasads or has_prhn
                    if is_prasads and not venue:
                        venue = PRASADS_NAME
            if not is_prasads and prhn_present:
                # keep only clearly prasad sessions where we can prove by venue map; else skip
                continue
            if not is_prasads:
                continue

            venue = venue or PRASADS_NAME
            screen = self._normalize_screen(attr)

            # date
            date = page_date
            if re.fullmatch(r'20\d{6}', dcode):
                date = f"{dcode[0:4]}-{dcode[4:6]}-{dcode[6:8]}"

            seat_selectable, status, availability = self._seat_state_from_avail(avail, html=html, session_id=session)

            raw = {
                "hint": "bms-json-session",
                "sessionId": session,
                "availStatus": avail,
                "attributes": attr,
            }
            out.append(
                Show(
                    source=self.name,
                    movie=self.movie_name,
                    theatre=venue if 'prasads' in venue.lower() else PRASADS_NAME,
                    city=self.city,
                    screen=screen,
                    date=date,
                    time=time_text,
                    status=status,
                    booking_url=page_url,
                    seat_selectable=seat_selectable,
                    availability=availability,
                    raw=raw,
                )
            )

        # dedupe
        uniq: dict[str, Show] = {s.key(): s for s in out}
        rows = list(uniq.values())
        # keep only Prasads rows
        rows = [r for r in rows if 'prasads' in (r.theatre or '').lower()]
        return rows

    def _normalize_screen(self, attr: str) -> str:
        a = (attr or "").lower()
        # preserve PCX as PCX
        if re.search(r'(?<![a-z0-9])pcx(?![a-z0-9])', a):
            return 'PCX'
        for label in ["imax", "4dx", "dolby", "laser", "atmos", "2d", "3d"]:
            if re.search(rf'(?<![a-z0-9]){re.escape(label)}(?![a-z0-9])', a):
                return label.upper()
        # fallback: short cleaned attr
        clean = " ".join((attr or "").split()).strip()
        return clean[:40]

    def _seat_state_from_avail(self, avail: str, *, html: str = "", session_id: str = "") -> tuple[bool | None, str, str]:
        a = str(avail).strip().lower()
        # Known BMS patterns seen: 0 often appears with sold-out toast; 1 appears on available listings.
        if a in {"1", "available", "a", "y", "yes", "true"}:
            return True, "available (BMS availStatus=1)", "available"
        if a in {"0", "soldout", "sold_out", "na", "n", "no", "false", "unavailable"}:
            soldout = False
            if session_id and html:
                pos = html.find(f'"sessionId":"{session_id}"')
                if pos != -1:
                    w = html[pos:min(len(html), pos+1500)].lower()
                    soldout = 'all the tickets for this show are sold out' in w or 'sold out' in w
            if soldout or a == "0":
                return False, "sold out / not bookable (BMS availStatus=0)", "sold_out"
            return False, "not available", "sold_out"
        if a in {"2", "fastfilling", "fast_filling"}:
            return True, "fast filling (BMS availStatus=2)", "available"
        return None, f"listed (availStatus={avail or 'unknown'})", "unknown"

    def _extract_prasads_html_rows_legacy(self, html: str, page_url: str, *, page_date: str = "") -> list[Show]:
        # Fallback for rendered BMS buytickets page.
        # Emit Prasads rows for visibility; screen/time best-effort.
        if not html:
            return []
        low = html.lower()
        # avoid noisy footer mentions on unrelated cinema pages
        url_low = (page_url or "").lower()
        if "prhn" not in url_low and "/movies/" not in url_low and "prasads" not in url_low:
            return []
        needle = "prasads multiplex"
        positions: list[int] = []
        start = 0
        while True:
            i = low.find(needle, start)
            if i == -1:
                break
            positions.append(i)
            start = i + len(needle)
        if not positions:
            return []

        out: list[Show] = []
        for idx, pos in enumerate(positions[:10], 1):
            chunk = html[max(0, pos - 400): min(len(html), pos + 4000)]
            chunk_low = chunk.lower()
            text = re.sub(r"<[^>]+>", " ", chunk)
            text = re.sub(r"\s+", " ", text).strip()

            screen = ""
            for label in ["PCX", "IMAX", "4DX", "DOLBY", "LASER", "ATMOS", "2D", "3D"]:
                if re.search(rf"(?<![a-z0-9]){re.escape(label.lower())}(?![a-z0-9])", chunk_low):
                    screen = label
                    break

            seen_rows: set[tuple[str, str]] = set()  # (time, screen)
            for m in re.finditer(r"\b\d{1,2}:\d{2}\s*(?:AM|PM)\b", chunk, flags=re.I):
                t = m.group(0)
                t_norm = " ".join(t.upper().split())
                tpos = m.start()
                local = chunk[max(0, tpos - 180): min(len(chunk), tpos + 260)]
                local_low = local.lower()
                local_screen = screen
                for label in ["PCX", "IMAX", "4DX", "DOLBY", "LASER", "ATMOS", "2D", "3D"]:
                    if re.search(rf"(?<![a-z0-9]){re.escape(label.lower())}(?![a-z0-9])", local_low):
                        local_screen = label
                        break

                seat_selectable = self._infer_seat_selectable(local)
                if seat_selectable is False:
                    status = "sold-out/disabled"
                else:
                    status = "listed (seat status unknown)"
                    seat_selectable = None

                row_key = (t_norm, local_screen)
                if local_screen == "PCX":
                    for generic in ["3D", "2D", ""]:
                        seen_rows.discard((t_norm, generic))
                    out = [
                        r for r in out
                        if not (
                            r.raw and r.raw.get("hint") == "html-prasads-time"
                            and r.time == t_norm
                            and r.screen in {"3D", "2D", ""}
                        )
                    ]

                if row_key in seen_rows:
                    continue
                seen_rows.add(row_key)
                out.append(
                    Show(
                        source=self.name,
                        movie=self.movie_name,
                        theatre=PRASADS_NAME,
                        city=self.city,
                        screen=local_screen,
                        date=page_date,
                        time=t_norm,
                        status=status,
                        booking_url=page_url,
                        seat_selectable=seat_selectable,
                        raw={"hint": "html-prasads-time", "occurrence": idx},
                    )
                )

            if not seen_rows:
                status = "listed-no-showtimes" if ("avengers" in chunk_low or "doomsday" in chunk_low) else "venue-seen"
                out.append(
                    Show(
                        source=self.name,
                        movie=self.movie_name,
                        theatre=PRASADS_NAME,
                        city=self.city,
                        screen=screen,
                        date=page_date,
                        time="",
                        status=status,
                        booking_url=page_url,
                        seat_selectable=None,
                        raw={"hint": "html-prasads-block", "occurrence": idx, "text": text[:220]},
                    )
                )

        uniq: dict[str, Show] = {s.key(): s for s in out if s.movie or s.theatre}
        rows = list(uniq.values())
        listed_keys = {(r.theatre, r.date, r.screen) for r in rows if r.time}
        filtered: list[Show] = []
        for r in rows:
            if r.status == "venue-seen" and not r.time and (r.theatre, r.date, r.screen) in listed_keys:
                continue
            filtered.append(r)
        return filtered
    def _infer_seat_selectable(self, local_html_lower: str) -> bool | None:
        # BMS listing markup is NOT seat-map truth. Never guess YES.
        s = (local_html_lower or "").lower()
        if any(x in s for x in [
            "sold out", "soldout", "sold_out", "unavailable", "not available",
            "disabled", 'aria-disabled="true"', "aria-disabled='true'", "inactive",
        ]):
            return False
        return None

    def _html_title(self, html: str) -> str:
        m = re.search(r"<title>(.*?)</title>", html or "", flags=re.S | re.I)
        return re.sub(r"\s+", " ", m.group(1)).strip() if m else ""
