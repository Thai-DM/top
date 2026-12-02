"""Google Flow (Veo 3.1 - Fast) browser automation worker with retry & error screenshots."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

import httpx

from app.config import settings
from app.selectors import GoogleFlowSelectors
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

POLL_INTERVAL_SECONDS = 10
RENDER_TIMEOUT_SECONDS = 180
MAX_RETRIES = 2  # Total up to 3 attempts (initial + 2 retries)


async def _run_flow_once(
    hero_image_path: Path,
    flow_prompt: str,
    output_video_path: Path,
    work_dir: Path,
) -> Path:
    if not settings.google_flow_session_path.exists():
        raise BrowserAutomationError(
            "Thiếu file session Google Flow (/tmp/sessions/google_flow.json). Hãy dùng /update_flow."
        )

    async with open_stealth_context(
        settings.google_flow_session_path, accept_downloads=True
    ) as (_, _, context, page):
        await page.goto(
            settings.flow_project_url, wait_until="domcontentloaded", timeout=60000
        )
        await page.wait_for_timeout(3000)

        await check_auth_or_captcha(
            page,
            GoogleFlowSelectors.LOGIN_INDICATOR,
            [],
            work_dir,
            tag="google_flow",
        )

        # Switch to Frames/Image-to-Video mode if tab/button is visible
        await click_first(page, GoogleFlowSelectors.MODE_FRAMES_TO_VIDEO, timeout_ms=2500)

        # Upload hero image
        file_input = await find_first(
            page, GoogleFlowSelectors.FILE_INPUT, timeout_ms=4000, visible=False
        )
        if file_input is not None:
            await file_input.set_input_files(str(hero_image_path))
        else:
            clicked_upload = await click_first(
                page, GoogleFlowSelectors.UPLOAD_TRIGGER, timeout_ms=4000
            )
            if not clicked_upload:
                shot = await capture_screenshot(page, work_dir / "flow_no_upload.png")
                raise BrowserAutomationError(
                    "Không tìm thấy nút upload ảnh trên Google Flow.",
                    screenshot_path=shot,
                )
            file_input = await find_first(
                page, GoogleFlowSelectors.FILE_INPUT, timeout_ms=5000, visible=False
            )
            if file_input is None:
                shot = await capture_screenshot(page, work_dir / "flow_no_file_input.png")
                raise BrowserAutomationError(
                    "Không tìm thấy input[type=file] sau khi bấm Upload trên Google Flow.",
                    screenshot_path=shot,
                )
            await file_input.set_input_files(str(hero_image_path))

        await page.wait_for_timeout(2000)
        # Confirm crop modal if Google Flow opens one
        await click_first(page, GoogleFlowSelectors.UPLOAD_CONFIRM_CROP, timeout_ms=3000)
        await page.wait_for_timeout(1500)

        # Select model: Veo 3.1 - Fast
        if await click_first(page, GoogleFlowSelectors.MODEL_DROPDOWN, timeout_ms=4000):
            await page.wait_for_timeout(800)
            selected = await click_first(
                page, GoogleFlowSelectors.MODEL_OPTION_VEO_31_FAST, timeout_ms=4000
            )
            if not selected:
                logger.warning("Could not explicitly click 'Veo 3.1 - Fast'; continuing with active model.")

        # Fill prompt
        if not await fill_first(page, GoogleFlowSelectors.PROMPT_INPUT, flow_prompt, timeout_ms=5000):
            shot = await capture_screenshot(page, work_dir / "flow_no_prompt.png")
            raise BrowserAutomationError(
                "Không tìm thấy ô nhập prompt trên Google Flow.",
                screenshot_path=shot,
            )

        # Click Generate
        if not await click_first(page, GoogleFlowSelectors.GENERATE_BUTTON, timeout_ms=5000):
            shot = await capture_screenshot(page, work_dir / "flow_no_generate.png")
            raise BrowserAutomationError(
                "Không tìm thấy nút Generate trên Google Flow.",
                screenshot_path=shot,
            )

        # Poll every 10s up to 180s for rendered video
        elapsed = 0
        output_video_path.parent.mkdir(parents=True, exist_ok=True)
        while elapsed < RENDER_TIMEOUT_SECONDS:
            await page.wait_for_timeout(POLL_INTERVAL_SECONDS * 1000)
            elapsed += POLL_INTERVAL_SECONDS

            # Check policy/error banner
            err_banner = await find_first(
                page, GoogleFlowSelectors.ERROR_BANNER, timeout_ms=800, visible=True
            )
            if err_banner is not None:
                err_text = (await err_banner.inner_text()).strip()
                shot = await capture_screenshot(page, work_dir / "flow_render_error.png")
                raise BrowserAutomationError(
                    f"Google Flow báo lỗi render: {err_text}",
                    screenshot_path=shot,
                )

            # Option A: Explicit Download button
            dl_btn = await find_first(
                page, GoogleFlowSelectors.DOWNLOAD_BUTTON, timeout_ms=1000, visible=True
            )
            if dl_btn is not None:
                try:
                    async with page.expect_download(timeout=30000) as dl_info:
                        await dl_btn.click()
                    download = await dl_info.value
                    await download.save_as(str(output_video_path))
                    if output_video_path.exists() and output_video_path.stat().st_size > 10_000:
                        logger.info("Downloaded hero.mp4 via Flow download button (%ds)", elapsed)
                        return output_video_path
                except Exception as exc:
                    logger.debug("Download button click did not yield file download: %s", exc)

            # Option B: <video src="..."> element ready
            video_el = await find_first(
                page, GoogleFlowSelectors.VIDEO_ELEMENT, timeout_ms=1000, visible=True
            )
            if video_el is not None:
                video_src = await video_el.get_attribute("src")
                if video_src and video_src.startswith("http"):
                    cookies = await context.cookies()
                    cookie_header = "; ".join(f"{c['name']}={c['value']}" for c in cookies)
                    async with httpx.AsyncClient(
                        timeout=60.0,
                        follow_redirects=True,
                        proxy=settings.proxy_url,
                        headers={"Cookie": cookie_header},
                    ) as client:
                        resp = await client.get(video_src)
                        if resp.status_code == 200 and len(resp.content) > 10_000:
                            output_video_path.write_bytes(resp.content)
                            logger.info("Downloaded hero.mp4 from <video src> (%ds)", elapsed)
                            return output_video_path

        shot = await capture_screenshot(page, work_dir / "flow_timeout.png")
        raise BrowserAutomationError(
            f"Google Flow render quá thời gian {RENDER_TIMEOUT_SECONDS}s.",
            screenshot_path=shot,
        )


async def generate_hero_video(
    hero_image_path: Path,
    flow_prompt: str,
    work_dir: Path,
) -> Path:
    """Generate hero.mp4 via Google Flow with up to 2 automatic retries."""
    output_video_path = work_dir / "hero.mp4"
    last_error: Optional[Exception] = None

    for attempt in range(1, MAX_RETRIES + 2):
        try:
            logger.info("Google Flow attempt %d/%d", attempt, MAX_RETRIES + 1)
            return await _run_flow_once(
                hero_image_path, flow_prompt, output_video_path, work_dir
            )
        except BrowserAutomationError as exc:
            last_error = exc
            logger.warning("Google Flow attempt %d failed: %s", attempt, exc)
        except Exception as exc:
            last_error = BrowserAutomationError(f"Google Flow unexpected error: {exc}")
            logger.exception("Google Flow attempt %d unexpected failure", attempt)

    assert last_error is not None
    raise last_error

