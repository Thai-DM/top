"""TikTok Studio video uploader with strict affiliate cart-attachment safety guard."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from playwright.async_api import Page

from app.config import PublishMode, settings
from app.database import increment_today_posts_count
from app.selectors import TikTokStudioSelectors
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

UPLOAD_WAIT_TIMEOUT_SEC = 180


@dataclass
class UploadResult:
    """Outcome of a TikTok Studio upload attempt."""

    status: str  # "posted" | "draft" | "draft_fallback"
    cart_attached: bool
    message: str
    screenshot_path: Optional[Path] = None


async def _dismiss_tiktok_overlays(page: Page) -> None:
    """Dismiss TikTok Studio react-joyride onboarding tours or info modals."""
    for _ in range(4):
        dismissed_any = False
        for sel in TikTokStudioSelectors.OVERLAY_DISMISS_BUTTON:
            try:
                loc = page.locator(sel).first
                if await loc.count() > 0 and await loc.is_visible():
                    await loc.click(timeout=1500)
                    dismissed_any = True
                    await page.wait_for_timeout(400)
            except Exception:
                continue
        if not dismissed_any:
            break

    # Remove stubborn joyride backdrop portal if still blocking pointer events
    try:
        has_joyride = await page.locator("#react-joyride-portal, .react-joyride__overlay").count()
        if has_joyride > 0:
            await page.evaluate(
                "() => { document.getElementById('react-joyride-portal')?.remove(); "
                "document.querySelectorAll('.react-joyride__overlay').forEach(e => e.remove()); }"
            )
            await page.wait_for_timeout(300)
    except Exception:
        pass


async def _wait_for_video_upload_complete(page: Page, work_dir: Path) -> None:
    """Poll until TikTok Studio indicates the video upload has reached 100%."""
    elapsed = 0
    step = 5
    while elapsed < UPLOAD_WAIT_TIMEOUT_SEC:
        await page.wait_for_timeout(step * 1000)
        elapsed += step

        # Verify caption editor and either upload complete badge or enabled Post button
        done_badge = await find_first(
            page, TikTokStudioSelectors.UPLOAD_PROGRESS_COMPLETE, timeout_ms=1000, visible=True
        )
        post_btn = await find_first(
            page, TikTokStudioSelectors.POST_BUTTON, timeout_ms=1000, visible=True
        )
        if done_badge is not None and post_btn is not None:
            try:
                is_disabled = await post_btn.is_disabled()
                if not is_disabled:
                    logger.info("TikTok video upload finished (%ds)", elapsed)
                    return
            except Exception:
                return

    shot = await capture_screenshot(page, work_dir / "tiktok_upload_timeout.png")
    raise BrowserAutomationError(
        f"TikTok Studio upload quá thời gian {UPLOAD_WAIT_TIMEOUT_SEC}s.",
        screenshot_path=shot,
    )


async def _search_and_select_product(
    page: Page, query: str
) -> bool:
    """Search inside the Product Link modal and select a matching item."""
    if not query:
        return False

    filled = await fill_first(
        page, TikTokStudioSelectors.PRODUCT_SEARCH_INPUT, query, timeout_ms=4000
    )
    if not filled:
        return False

    if not await click_first(page, TikTokStudioSelectors.PRODUCT_SEARCH_BUTTON, timeout_ms=2000):
        await page.keyboard.press("Enter")
    await page.wait_for_timeout(2500)

    row = await find_first(page, TikTokStudioSelectors.PRODUCT_ROW, timeout_ms=5000, visible=True)
    if row is None:
        return False

    # Try selecting radio/button inside the first matching row
    for sel in TikTokStudioSelectors.PRODUCT_SELECT_RADIO:
        try:
            target = row.locator(sel).first
            if await target.count() > 0:
                await target.click(timeout=3000)
                await page.wait_for_timeout(1000)
                break
        except Exception:
            continue
    else:
        await row.click(timeout=3000)
        await page.wait_for_timeout(1000)

    # Confirm Add / Next inside dialog (may require 1 or 2 clicks depending on TikTok UI step)
    for _ in range(2):
        clicked_add = await click_first(
            page, TikTokStudioSelectors.PRODUCT_MODAL_ADD_CONFIRM, timeout_ms=3000
        )
        if clicked_add:
            await page.wait_for_timeout(1500)

    badge = await find_first(
        page, TikTokStudioSelectors.PRODUCT_ATTACHED_BADGE, timeout_ms=3000, visible=True
    )
    return badge is not None


async def _attach_affiliate_product(
    page: Page, product_id: str, keyword: str
) -> bool:
    """Attempt Add link -> Product -> search by product_id first, then keyword."""
    if not await click_first(page, TikTokStudioSelectors.ADD_LINK_BUTTON, timeout_ms=5000):
        logger.warning("Could not find Add link button on TikTok Studio.")
        return False

    await page.wait_for_timeout(1200)
    if not await click_first(page, TikTokStudioSelectors.LINK_TYPE_PRODUCT, timeout_ms=4000):
        logger.warning("Could not find Product option under Add link.")
        return False

    await page.wait_for_timeout(1500)
    # Some TikTok Studio versions show an intro modal with a 'Next' button
    await click_first(page, TikTokStudioSelectors.PRODUCT_MODAL_NEXT, timeout_ms=2000)
    await page.wait_for_timeout(1000)

    # 1. Priority search by exact product_id
    if product_id:
        logger.info("Searching affiliate product by product_id=%s", product_id)
        if await _search_and_select_product(page, product_id):
            return True

    # 2. Fallback search by short Vietnamese keyword
    if keyword:
        logger.info("Fallback searching affiliate product by keyword='%s'", keyword)
        if await _search_and_select_product(page, keyword):
            return True

    return False


async def _save_as_draft(page: Page, work_dir: Path) -> Optional[Path]:
    """Force Save Draft and return diagnostic screenshot path if needed."""
    clicked = await click_first(page, TikTokStudioSelectors.SAVE_DRAFT_BUTTON, timeout_ms=5000)
    await page.wait_for_timeout(2500)
    if not clicked:
        return await capture_screenshot(page, work_dir / "tiktok_draft_button_missing.png")
    return None


async def upload_to_tiktok(
    video_path: Path,
    caption: str,
    product_id: str,
    keyword: str,
    publish_mode: PublishMode,
    work_dir: Path,
    require_cart: bool = True,
) -> UploadResult:
    """Upload final.mp4 to TikTok Studio, optionally attach product link, and Post or Save Draft.

    SURVIVAL SAFETY RULE (when require_cart=True):
    If the product cannot be found or attached to the affiliate cart, NEVER click Post.
    Always force Save Draft and capture a diagnostic screenshot for Telegram.
    """
    if not settings.tiktok_session_path.exists():
        raise BrowserAutomationError(
            "Thiếu file session TikTok (/tmp/sessions/tiktok.json). Hãy cập nhật bằng /update_tiktok."
        )

    async with open_stealth_context(settings.tiktok_session_path) as (_, _, _, page):
        await page.goto(
            TikTokStudioSelectors.UPLOAD_URL, wait_until="domcontentloaded", timeout=60000
        )
        await page.wait_for_timeout(3500)

        await check_auth_or_captcha(
            page,
            TikTokStudioSelectors.LOGIN_INDICATOR,
            TikTokStudioSelectors.CAPTCHA_INDICATOR,
            work_dir,
            tag="tiktok_studio",
        )

        # Upload video file
        file_input = await find_first(
            page, TikTokStudioSelectors.FILE_INPUT, timeout_ms=8000, visible=False
        )
        if file_input is None:
            shot = await capture_screenshot(page, work_dir / "tiktok_no_file_input.png")
            raise BrowserAutomationError(
                "Không tìm thấy input upload video trên TikTok Studio.",
                screenshot_path=shot,
            )

        await file_input.set_input_files(str(video_path))
        logger.info("Uploaded %s to TikTok Studio, waiting for processing...", video_path.name)
        await page.wait_for_timeout(3000)

        # Dismiss any TikTok Studio onboarding tour (react-joyride) that appears post-upload
        await _dismiss_tiktok_overlays(page)

        # Fill caption (non-fatal if editor is still initializing during upload)
        try:
            if not await fill_first(page, TikTokStudioSelectors.CAPTION_EDITOR, caption, timeout_ms=5000):
                logger.warning("Caption editor was not immediately editable; retrying after upload wait.")
        except Exception as exc:
            logger.warning("Initial caption fill skipped (%s); will retry after upload completes.", exc)

        # Wait until video upload reaches 100%
        await _wait_for_video_upload_complete(page, work_dir)
        await _dismiss_tiktok_overlays(page)

        # Ensure caption is populated
        await fill_first(page, TikTokStudioSelectors.CAPTION_EDITOR, caption, timeout_ms=4000)

        cart_attached = False
        if require_cart:
            # Attach affiliate product link
            cart_attached = await _attach_affiliate_product(page, product_id, keyword)

            # SURVIVAL SAFETY RULE: Never post affiliate video without cart link!
            if not cart_attached:
                await page.keyboard.press("Escape")
                await page.wait_for_timeout(500)
                await _dismiss_tiktok_overlays(page)
                shot = await capture_screenshot(page, work_dir / "cart_attach_failed.png")
                await _save_as_draft(page, work_dir)
                return UploadResult(
                    status="draft_fallback",
                    cart_attached=False,
                    message=(
                        "CẢNH BÁO AN TOÀN: Không tìm thấy hoặc không gắn được sản phẩm vào giỏ hàng. "
                        "Hệ thống đã TUYỆT ĐỐI KHÔNG ĐĂNG và ép chuyển sang Lưu bản nháp."
                    ),
                    screenshot_path=shot,
                )

        # Respect AUTO_DRAFT mode
        if publish_mode == PublishMode.AUTO_DRAFT:
            draft_err_shot = await _save_as_draft(page, work_dir)
            if draft_err_shot is not None:
                raise BrowserAutomationError(
                    "Không bấm được nút Lưu bản nháp trên TikTok Studio.",
                    screenshot_path=draft_err_shot,
                )
            msg = (
                "Đã gắn giỏ hàng thành công và lưu bản nháp trên TikTok Studio."
                if cart_attached
                else "Đã upload video kể chuyện và lưu bản nháp trên TikTok Studio."
            )
            return UploadResult(
                status="draft",
                cart_attached=cart_attached,
                message=msg,
            )

        # AUTO_POST (or approved from APPROVAL mode)
        if not await click_first(page, TikTokStudioSelectors.POST_BUTTON, timeout_ms=6000):
            shot = await capture_screenshot(page, work_dir / "tiktok_no_post_button.png")
            raise BrowserAutomationError(
                "Đã upload video nhưng không tìm thấy nút Đăng (Post).",
                screenshot_path=shot,
            )

        await page.wait_for_timeout(1500)
        # Confirm post dialog if TikTok prompts
        await click_first(page, TikTokStudioSelectors.CONFIRM_POST_MODAL_BUTTON, timeout_ms=3000)
        await page.wait_for_timeout(4000)

        success_el = await find_first(
            page, TikTokStudioSelectors.POST_SUCCESS_INDICATOR, timeout_ms=10000, visible=True
        )
        if success_el is None:
            # Check if CAPTCHA popped up right at submit
            await check_auth_or_captcha(
                page,
                TikTokStudioSelectors.LOGIN_INDICATOR,
                TikTokStudioSelectors.CAPTCHA_INDICATOR,
                work_dir,
                tag="tiktok_post_submit",
            )

        new_count = await increment_today_posts_count()
        logger.info("Published TikTok video successfully (cart=%s). Daily count=%d", cart_attached, new_count)
        msg = (
            f"Đã gắn giỏ hàng và ĐĂNG CÔNG KHAI thành công (Hôm nay: {new_count}/{settings.max_posts_per_day})."
            if cart_attached
            else f"Đã ĐĂNG CÔNG KHAI video kể chuyện thành công (Hôm nay: {new_count}/{settings.max_posts_per_day})."
        )
        return UploadResult(
            status="posted",
            cart_attached=cart_attached,
            message=msg,
        )

