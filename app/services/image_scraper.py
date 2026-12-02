"""Product discovery and image scraping service using Playwright + Pillow."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urljoin, urlparse

import httpx
from PIL import Image
from playwright.async_api import Page

from app.config import settings
from app.database import is_product_processed
from app.selectors import TikTokShopSelectors
from app.utils.browser import (
    BrowserAutomationError,
    capture_screenshot,
    check_auth_or_captcha,
    click_first,
    fill_first,
    find_first,
    open_stealth_context,
)

logger = logging.getLogger(__name__)

MIN_IMAGE_DIM = 400
MAX_IMAGES = 5


@dataclass
class ScrapedProduct:
    """Result returned by product discovery or direct URL scraping."""

    product_id: str
    product_name: str
    source: str
    image_paths: List[Path] = field(default_factory=list)
    rating: float = 0.0
    commission_rate: str = ""
    product_url: str = ""


def extract_product_id_from_url(url: str) -> str:
    """Extract numeric/alphanumeric product ID from TikTok Shop or Shopee URLs."""
    patterns = [
        r"/product/(\d{10,25})",
        r"[?&](?:product_id|id)=(\d{10,25})",
        r"-i\.\d+\.(\d+)",  # Shopee format: name-i.shopid.itemid
        r"/item/(\d+)",
    ]
    for pattern in patterns:
        match = re.search(pattern, url)
        if match:
            return match.group(1)
    return ""


async def _download_valid_images(
    image_urls: List[str],
    dest_dir: Path,
    referer: Optional[str] = None,
    min_dim: int = MIN_IMAGE_DIM,
    max_images: int = MAX_IMAGES,
) -> List[Path]:
    """Download image URLs and keep only crisp images >= 400x400px."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    saved: List[Path] = []
    seen_urls = set()

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        )
    }
    if referer:
        headers["Referer"] = referer

    proxy = settings.proxy_url
    async with httpx.AsyncClient(
        timeout=20.0, follow_redirects=True, headers=headers, proxy=proxy
    ) as client:
        for raw_url in image_urls:
            if len(saved) >= max_images:
                break
            url = raw_url.strip()
            if not url or url.startswith("data:") or url in seen_urls:
                continue
            seen_urls.add(url)

            # Skip obvious icons/avatars/sprites by URL heuristic
            lower_url = url.lower()
            if any(bad in lower_url for bad in ("avatar", "favicon", "sprite", "emoji", "logo_")):
                continue

            try:
                resp = await client.get(url)
                if resp.status_code != 200 or len(resp.content) < 8192:
                    continue
                with Image.open(BytesIO(resp.content)) as img:
                    width, height = img.size
                    if width < min_dim or height < min_dim:
                        logger.debug(
                            "Skipped small image (%dx%d) from %s", width, height, url
                        )
                        continue
                    rgb = img.convert("RGB")
                    out_path = dest_dir / f"img_{len(saved) + 1}.jpg"
                    rgb.save(out_path, format="JPEG", quality=92)
                    saved.append(out_path)
            except Exception as exc:
                logger.debug("Failed downloading/decoding image %s: %s", url, exc)
                continue

    return saved


def _extract_og_info_from_url(url: str) -> Dict[str, str]:
    """Parse TikTok share URL's embedded og_info JSON query param if present."""
    try:
        qs = parse_qs(urlparse(url).query)
        raw = qs.get("og_info", [""])[0]
        if raw:
            data = json.loads(raw)
            if isinstance(data, dict):
                return {
                    "title": str(data.get("title", "")).strip(),
                    "image": str(data.get("image", "")).strip(),
                }
    except Exception:
        pass
    return {"title": "", "image": ""}


async def _collect_page_image_urls(page: Page, base_url: str) -> List[str]:
    """Collect candidate high-res image URLs from product gallery, DOM, and SSR JSON."""
    urls: List[str] = []
    for selector in TikTokShopSelectors.DETAIL_IMAGE + ["meta[property='og:image']", "img"]:
        try:
            elements = await page.locator(selector).all()
            for el in elements[:30]:
                if selector.startswith("meta"):
                    src = await el.get_attribute("content")
                else:
                    src = (
                        await el.get_attribute("src")
                        or await el.get_attribute("data-src")
                        or await el.get_attribute("data-lazy-src")
                    )
                if src:
                    full_url = urljoin(base_url, src)
                    if full_url not in urls:
                        urls.append(full_url)
        except Exception:
            continue

    # Also scan SSR HTML/JSON for high-res TikTok Shop / Shopee CDN image URLs
    try:
        html = await page.content()
        unescaped = html.replace("\\u002F", "/").replace("\\/", "/").replace("&amp;", "&")
        cdn_matches = re.findall(
            r"https://[a-zA-Z0-9._-]+(?:ibyteimg\.com|tiktokcdn[^/]*\.com|susercontent\.com)/[^\"'\s<>\\]+",
            unescaped,
        )
        for u in cdn_matches:
            lower = u.lower()
            if any(ext in lower for ext in (".js", ".css", ".mp4", ".woff", "avatar", "favicon")):
                continue
            if u not in urls:
                urls.append(u)
    except Exception:
        pass

    return urls


def _parse_rating(text: str) -> float:
    match = re.search(r"([0-5](?:\.\d+)?)", text or "")
    if not match:
        return 0.0
    try:
        return float(match.group(1))
    except ValueError:
        return 0.0


def _parse_commission(text: str) -> float:
    match = re.search(r"(\d+(?:\.\d+)?)\s*%", text or "")
    if not match:
        return 0.0
    try:
        return float(match.group(1))
    except ValueError:
        return 0.0


async def _open_marketplace(page: Page, screenshot_dir: Path) -> None:
    """Navigate to TikTok Shop Affiliate Marketplace using known URLs."""
    last_err: Optional[Exception] = None
    for url in TikTokShopSelectors.MARKETPLACE_URLS:
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=45000)
            await page.wait_for_timeout(3000)
            await check_auth_or_captcha(
                page,
                TikTokShopSelectors.LOGIN_INDICATOR,
                TikTokShopSelectors.CAPTCHA_INDICATOR,
                screenshot_dir,
                tag="tiktok_marketplace",
            )
            return
        except BrowserAutomationError:
            raise
        except Exception as exc:
            last_err = exc
            logger.warning("Marketplace URL %s failed: %s", url, exc)

    shot = await capture_screenshot(page, screenshot_dir / "marketplace_open_error.png")
    raise BrowserAutomationError(
        f"Không mở được Sàn sản phẩm TikTok Shop: {last_err}",
        screenshot_path=shot,
    )


async def auto_discover_tiktok_products(
    category: Optional[str] = None,
    limit: int = 1,
    work_dir: Optional[Path] = None,
) -> List[ScrapedProduct]:
    """Discover high-rating, high-commission TikTok Shop products not yet processed."""
    if not settings.tiktok_session_path.exists():
        raise BrowserAutomationError(
            "Thiếu file session TikTok (/tmp/sessions/tiktok.json). Hãy cập nhật bằng /update_tiktok."
        )

    target_category = category or settings.target_category
    base_work_dir = work_dir or (settings.jobs_dir / "discover_tmp")
    base_work_dir.mkdir(parents=True, exist_ok=True)
    discovered: List[ScrapedProduct] = []

    async with open_stealth_context(settings.tiktok_session_path) as (_, _, _, page):
        await _open_marketplace(page, base_work_dir)

        # Try applying category filter or searching category keyword
        if target_category:
            clicked_cat = await click_first(
                page, TikTokShopSelectors.CATEGORY_FILTER_TRIGGER, timeout_ms=3000
            )
            if clicked_cat:
                try:
                    cat_opt = page.locator(f"text={target_category}").first
                    await cat_opt.click(timeout=3000)
                    await page.wait_for_timeout(2000)
                except Exception:
                    pass
            else:
                filled = await fill_first(
                    page, TikTokShopSelectors.SEARCH_INPUT, target_category, timeout_ms=3000
                )
                if filled:
                    await page.keyboard.press("Enter")
                    await page.wait_for_timeout(3000)

        # Prefer high-commission sort if available
        if await click_first(page, TikTokShopSelectors.HIGH_COMMISSION_SORT, timeout_ms=2500):
            await page.wait_for_timeout(2500)

        # Scroll slightly to load cards
        for _ in range(2):
            await page.mouse.wheel(0, 900)
            await page.wait_for_timeout(1200)

        card_locator = None
        for sel in TikTokShopSelectors.PRODUCT_CARD:
            loc = page.locator(sel)
            if await loc.count() > 0:
                card_locator = loc
                break

        if card_locator is None:
            shot = await capture_screenshot(page, base_work_dir / "no_product_cards.png")
            raise BrowserAutomationError(
                "Không tìm thấy danh sách sản phẩm trên Sàn TikTok Shop (có thể giao diện đã đổi).",
                screenshot_path=shot,
            )

        total_cards = min(await card_locator.count(), 25)
        candidates: List[Tuple[float, float, str, str, str]] = []

        for idx in range(total_cards):
            card = card_locator.nth(idx)
            try:
                raw_text = (await card.inner_text(timeout=1500)).strip()
            except Exception:
                continue

            href = ""
            for link_sel in TikTokShopSelectors.CARD_LINK:
                try:
                    link_el = card.locator(link_sel).first
                    if await link_el.count() > 0:
                        href = await link_el.get_attribute("href") or ""
                        if href:
                            break
                except Exception:
                    continue

            if not href:
                href = (await card.get_attribute("href")) or ""
            full_link = urljoin(page.url, href) if href else ""

            product_id = (
                (await card.get_attribute("data-product-id"))
                or (await card.get_attribute("data-id"))
                or extract_product_id_from_url(full_link)
            )
            if not product_id or await is_product_processed(product_id):
                continue

            rating = _parse_rating(raw_text)
            commission = _parse_commission(raw_text)
            title_lines = [line.strip() for line in raw_text.splitlines() if len(line.strip()) > 6]
            title = title_lines[0] if title_lines else f"Sản phẩm {product_id}"

            # Prioritize rating >= 4.7, then commission
            priority_bonus = 100.0 if rating >= 4.7 else 0.0
            score = priority_bonus + commission + rating
            candidates.append((score, rating, product_id, title, full_link))

        # Sort descending by score (rating >= 4.7 + high commission first)
        candidates.sort(key=lambda item: item[0], reverse=True)

        if not candidates:
            shot = await capture_screenshot(page, base_work_dir / "no_new_candidates.png")
            raise BrowserAutomationError(
                "Không có sản phẩm mới phù hợp (tất cả đều đã xử lý hoặc thiếu product_id).",
                screenshot_path=shot,
            )

        for _, rating, product_id, title, product_url in candidates:
            if len(discovered) >= limit:
                break

            if product_url:
                await page.goto(product_url, wait_until="domcontentloaded", timeout=45000)
                await page.wait_for_timeout(2500)
                await check_auth_or_captcha(
                    page,
                    TikTokShopSelectors.LOGIN_INDICATOR,
                    TikTokShopSelectors.CAPTCHA_INDICATOR,
                    base_work_dir,
                    tag="tiktok_product_detail",
                )

            detail_title_el = await find_first(
                page, TikTokShopSelectors.DETAIL_TITLE, timeout_ms=2500
            )
            if detail_title_el:
                detail_title = (await detail_title_el.inner_text()).strip()
                if detail_title:
                    title = detail_title

            img_urls = await _collect_page_image_urls(page, page.url)
            product_dir = base_work_dir / f"prod_{product_id}"
            saved_images = await _download_valid_images(
                img_urls, product_dir, referer=page.url
            )
            if len(saved_images) < 1:
                logger.warning("Product %s had no valid >=400x400 images; skipping.", product_id)
                continue

            discovered.append(
                ScrapedProduct(
                    product_id=product_id,
                    product_name=title,
                    source="auto_discover",
                    image_paths=saved_images,
                    rating=rating,
                    product_url=product_url or page.url,
                )
            )

    if not discovered:
        raise BrowserAutomationError(
            "Tìm thấy sản phẩm nhưng không tải được ảnh đạt chuẩn >= 400x400px."
        )
    return discovered


async def scrape_from_url(url: str, work_dir: Path) -> ScrapedProduct:
    """Scrape product name, product_id (if present), and 3-5 images from a product URL."""
    work_dir.mkdir(parents=True, exist_ok=True)
    og_info = _extract_og_info_from_url(url)
    storage_state = (
        settings.tiktok_session_path
        if ("tiktok" in url.lower() and settings.tiktok_session_path.exists())
        else None
    )

    async with open_stealth_context(storage_state) as (_, _, _, page):
        await page.goto(url, wait_until="domcontentloaded", timeout=45000)
        await page.wait_for_timeout(3000)

        if "tiktok" in url.lower():
            # Public product URLs show a header 'Log in' button; only abort on CAPTCHA here.
            await check_auth_or_captcha(
                page,
                [],
                TikTokShopSelectors.CAPTCHA_INDICATOR,
                work_dir,
                tag="scrape_url",
            )

        # Scroll slightly to trigger lazy-loaded gallery images
        await page.mouse.wheel(0, 500)
        await page.wait_for_timeout(1000)

        title = ""
        title_el = await find_first(
            page, TikTokShopSelectors.DETAIL_TITLE, timeout_ms=2500, visible=True
        )
        if title_el:
            try:
                title = (await title_el.inner_text()).strip()
            except Exception:
                pass
        if not title or title.lower() in {"tiktok", "tiktok shop", "tiktok - make your day"}:
            title = og_info.get("title") or (await page.title()) or "Sản phẩm từ liên kết"

        img_urls = await _collect_page_image_urls(page, page.url)
        if og_info.get("image") and og_info["image"] not in img_urls:
            img_urls.append(og_info["image"])

        saved_images = await _download_valid_images(img_urls, work_dir, referer=page.url)

        if not saved_images:
            shot = await capture_screenshot(page, work_dir / "scrape_no_images.png")
            raise BrowserAutomationError(
                f"Không tải được ảnh sản phẩm đạt chuẩn >= 400x400px từ URL: {url}",
                screenshot_path=shot,
            )

        product_id = extract_product_id_from_url(page.url) or extract_product_id_from_url(url)
        return ScrapedProduct(
            product_id=product_id,
            product_name=title[:180],
            source="url",
            image_paths=saved_images,
            product_url=page.url,
        )

