from __future__ import annotations

import shutil


def _find_chrome() -> str | None:
    for name in ("google-chrome", "google-chrome-stable", "chromium-browser", "chromium"):
        path = shutil.which(name)
        if path:
            return path
    return None


def render_page_html(url: str, timeout_ms: int = 30000, *, ignore_https_errors: bool = False, headless: bool = True) -> str:
    """Best-effort JS render fallback. Requires playwright + system/browser binary."""
    try:
        from playwright.sync_api import sync_playwright  # type: ignore
    except Exception as e:  # pragma: no cover
        raise RuntimeError("playwright not installed. pip install playwright") from e

    errors: list[str] = []
    with sync_playwright() as p:
        attempts: list[tuple[str, dict]] = []
        exe = _find_chrome()
        if exe:
            attempts.append((f"system-chrome:{exe}", {"executable_path": exe}))
        attempts.append(("playwright-chromium", {}))

        for label, kwargs in attempts:
            browser = None
            context = None
            try:
                browser = p.chromium.launch(
                    headless=headless,
                    args=[
                        "--disable-blink-features=AutomationControlled",
                        "--no-sandbox",
                        "--disable-dev-shm-usage",
                        "--ignore-certificate-errors",
                        "--ignore-ssl-errors",
                    ],
                    **kwargs,
                )
                context = browser.new_context(
                    user_agent=(
                        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
                    ),
                    locale="en-IN",
                    timezone_id="Asia/Kolkata",
                    viewport={"width": 1366, "height": 768},
                    ignore_https_errors=ignore_https_errors,
                )
                context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined});")
                page = context.new_page()
                page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                page.wait_for_timeout(2500)
                html = page.content()
                title = (page.title() or "").strip()
                lower = (title + " " + html[:3000]).lower()
                blocked_markers = ["attention required", "just a moment", "cf-chl", "access denied", "forbidden"]
                if any(m in lower for m in blocked_markers) and len(html) < 20000:
                    raise RuntimeError(f"blocked/challenge page ({title or 'unknown title'})")
                return html
            except Exception as e:
                errors.append(f"{label}: {e}")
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
        raise RuntimeError("playwright render failed: " + " || ".join(errors)[-1500:])
