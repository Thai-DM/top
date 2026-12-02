"""Playwright stealth browser context factory and resilient UI interaction helpers."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator, Dict, Iterable, Optional, Tuple
from urllib.parse import urlparse

from playwright.async_api import (
    Browser,
    BrowserContext,
    Locator,
    Page,
    Playwright,
    async_playwright,
)

from app.config import settings

logger = logging.getLogger(__name__)


class BrowserAutomationError(RuntimeError):
    """Raised when a browser step fails, optionally carrying a screenshot path."""

    def __init__(self, message: str, screenshot_path: Optional[Path] = None) -> None:
        super().__init__(message)
        self.screenshot_path = screenshot_path


def _parse_proxy(proxy_url: Optional[str]) -> Optional[Dict[str, str]]:
    if not proxy_url:
        return None
    parsed = urlparse(proxy_url)
    if not parsed.scheme or not parsed.hostname:
        return {"server": proxy_url}
    server = f"{parsed.scheme}://{parsed.hostname}"
    if parsed.port:
        server += f":{parsed.port}"
    proxy: Dict[str, str] = {"server": server}
    if parsed.username:
        proxy["username"] = parsed.username
    if parsed.password:
        proxy["password"] = parsed.password
    return proxy


async def apply_stealth(page: Page) -> None:
    """Apply playwright-stealth supporting both v1 and v2 package APIs."""
    try:
        import playwright_stealth  # type: ignore

        if hasattr(playwright_stealth, "Stealth"):
            stealth = playwright_stealth.Stealth()
            await stealth.apply_stealth_async(page)
        elif hasattr(playwright_stealth, "stealth_async"):
            await playwright_stealth.stealth_async(page)
    except Exception as exc:
        logger.debug("playwright-stealth skipped or partial: %s", exc)


@asynccontextmanager
async def open_stealth_context(
    storage_state_path: Optional[Path] = None,
    accept_downloads: bool = True,
) -> AsyncIterator[Tuple[Playwright, Optional[Browser], BrowserContext, Page]]:
    """Launch headless Chromium with stealth, optional proxy, and storage_state."""
    proxy_cfg = _parse_proxy(settings.proxy_url)
    launch_args = [
        "--no-sandbox",
        "--disable-dev-shm-usage",
        "--disable-blink-features=AutomationControlled",
        "--disable-infobars",
        "--window-size=1440,900",
    ]

    async with async_playwright() as p:
        if settings.browser_user_data_dir:
            settings.browser_user_data_dir.mkdir(parents=True, exist_ok=True)
            persistent_kwargs: Dict[str, object] = {
                "user_data_dir": str(settings.browser_user_data_dir),
                "headless": settings.browser_headless,
                "args": launch_args,
                "proxy": proxy_cfg,
                "viewport": {"width": 1440, "height": 900},
                "locale": "vi-VN",
                "timezone_id": settings.timezone,
                "accept_downloads": accept_downloads,
                "ignore_default_args": ["--enable-automation"],
            }
            if settings.browser_channel:
                persistent_kwargs["channel"] = settings.browser_channel
            else:
                persistent_kwargs["user_agent"] = (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"
                )
            context = await p.chromium.launch_persistent_context(**persistent_kwargs)
            page = context.pages[0] if context.pages else await context.new_page()
            await apply_stealth(page)
            try:
                yield p, None, context, page
            finally:
                await context.close()
            return

        launch_kwargs: Dict[str, object] = {
            "headless": settings.browser_headless,
            "args": launch_args,
            "proxy": proxy_cfg,
        }
        if settings.browser_channel:
            launch_kwargs["channel"] = settings.browser_channel
        try:
            browser = await p.chromium.launch(**launch_kwargs)
        except Exception:
            launch_kwargs.pop("channel", None)
            browser = await p.chromium.launch(**launch_kwargs)

        context_kwargs: Dict[str, object] = {
            "viewport": {"width": 1440, "height": 900},
            "locale": "vi-VN",
            "timezone_id": settings.timezone,
            "accept_downloads": accept_downloads,
        }
        if not settings.browser_channel:
            context_kwargs["user_agent"] = (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            )
        if storage_state_path and storage_state_path.exists():
            context_kwargs["storage_state"] = str(storage_state_path)

        context = await browser.new_context(**context_kwargs)
        page = await context.new_page()
        await apply_stealth(page)
        try:
            yield p, browser, context, page
        finally:
            # Persist refreshed cookies (e.g. Google SIDCC/OSID, TikTok msToken) when still logged in
            if storage_state_path:
                try:
                    current_url = (page.url or "").lower()
                    if "accounts.google.com" not in current_url and "/login" not in current_url and "/about" not in current_url:
                        await context.storage_state(path=str(storage_state_path))
                except Exception:
                    pass
            await context.close()
            await browser.close()


async def capture_screenshot(page: Page, dest_path: Path) -> Optional[Path]:
    """Safely capture a full/viewport PNG screenshot for Telegram diagnostics."""
    try:
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        await page.screenshot(path=str(dest_path), full_page=False)
        return dest_path
    except Exception as exc:
        logger.warning("Failed to capture screenshot %s: %s", dest_path, exc)
        return None


async def find_first(
    page: Page, selectors: Iterable[str], timeout_ms: int = 4000, visible: bool = True
) -> Optional[Locator]:
    """Return the first matching locator from selector candidates, or None."""
    state = "visible" if visible else "attached"
    for selector in selectors:
        try:
            locator = page.locator(selector).first
            await locator.wait_for(state=state, timeout=timeout_ms)
            return locator
        except Exception:
            continue
    return None


async def click_first(
    page: Page, selectors: Iterable[str], timeout_ms: int = 4000
) -> bool:
    """Click the first visible selector from a list of candidates."""
    locator = await find_first(page, selectors, timeout_ms=timeout_ms, visible=True)
    if locator is None:
        return False
    await locator.scroll_into_view_if_needed()
    await locator.click(timeout=timeout_ms)
    return True


async def fill_first(
    page: Page, selectors: Iterable[str], value: str, timeout_ms: int = 4000
) -> bool:
    """Fill text into the first visible input/textarea/contenteditable element."""
    locator = await find_first(page, selectors, timeout_ms=timeout_ms, visible=True)
    if locator is None:
        return False
    await locator.click(timeout=timeout_ms)
    try:
        await locator.fill(value, timeout=timeout_ms)
    except Exception:
        # Fallback for contenteditable elements (Draft.js / rich editors)
        await page.keyboard.press("Control+A")
        await page.keyboard.press("Backspace")
        await page.keyboard.type(value, delay=15)
    return True


async def check_auth_or_captcha(
    page: Page,
    login_selectors: Iterable[str],
    captcha_selectors: Iterable[str],
    screenshot_dir: Path,
    tag: str,
) -> None:
    """Raise BrowserAutomationError with screenshot if session expired or CAPTCHA appears."""
    captcha = await find_first(page, captcha_selectors, timeout_ms=1500, visible=True)
    if captcha is not None:
        shot = await capture_screenshot(page, screenshot_dir / f"{tag}_captcha.png")
        raise BrowserAutomationError(
            f"[{tag}] Phát hiện CAPTCHA / xác minh bảo mật. Vui lòng kiểm tra ảnh chụp.",
            screenshot_path=shot,
        )

    login_el = await find_first(page, login_selectors, timeout_ms=1500, visible=True)
    if login_el is not None:
        shot = await capture_screenshot(page, screenshot_dir / f"{tag}_login_expired.png")
        raise BrowserAutomationError(
            f"[{tag}] Session/Cookie đã hết hạn (yêu cầu đăng nhập lại).",
            screenshot_path=shot,
        )

