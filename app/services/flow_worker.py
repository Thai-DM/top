"""Google Flow (Veo 3.1 - Fast) browser automation worker with retry & error screenshots."""

from __future__ import annotations

import base64
import hashlib
import logging
import time
from pathlib import Path
from typing import Iterable, List, Optional, Set

import httpx
from playwright.async_api import Page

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
RENDER_TIMEOUT_SECONDS = 240
MAX_RETRIES = 2  # Total up to 3 attempts (initial + 2 retries)


async def _collect_existing_video_srcs(page: Page) -> Set[str]:
    srcs: Set[str] = set()
    for sel in GoogleFlowSelectors.VIDEO_ELEMENT:
        try:
            for el in await page.locator(sel).all():
                src = await el.get_attribute("src")
                if src:
                    srcs.add(src)
        except Exception:
            continue
    return srcs


async def _collect_existing_video_thumbs(page: Page) -> Set[str]:
    thumbs: Set[str] = set()
    for sel in GoogleFlowSelectors.VIDEO_THUMBNAIL_IMG:
        try:
            for el in await page.locator(sel).all():
                src = await el.get_attribute("src")
                if src:
                    thumbs.add(src)
        except Exception:
            continue
    return thumbs


async def _download_from_video_src(
    context, page: Page, video_src: str, output_video_path: Path, elapsed: int
) -> bool:
    if video_src.startswith("http"):
        try:
            api_resp = await context.request.get(video_src, timeout=60000)
            if api_resp.ok:
                raw = await api_resp.body()
                if len(raw) > 10_000:
                    output_video_path.write_bytes(raw)
                    logger.info("Downloaded hero.mp4 via context.request (%ds, %d bytes)", elapsed, len(raw))
                    return True
        except Exception as exc:
            logger.debug("context.request download failed, trying httpx: %s", exc)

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
                logger.info("Downloaded hero.mp4 via httpx (%ds, %d bytes)", elapsed, len(resp.content))
                return True
    elif video_src.startswith("blob:"):
        b64_data = await page.evaluate(
            """async (blobUrl) => {
                const res = await fetch(blobUrl);
                const buf = await res.arrayBuffer();
                const bytes = new Uint8Array(buf);
                let bin = '';
                for (let i = 0; i < bytes.byteLength; i++) bin += String.fromCharCode(bytes[i]);
                return btoa(bin);
            }""",
            video_src,
        )
        raw = base64.b64decode(b64_data)
        if len(raw) > 10_000:
            output_video_path.write_bytes(raw)
            logger.info("Downloaded hero.mp4 from blob URL (%ds, %d bytes)", elapsed, len(raw))
            return True
    return False


async def _quick_visible(page: Page, selectors: Iterable[str]):
    """Non-blocking visibility check across selector candidates (zero multi-second stalls)."""
    for sel in selectors:
        try:
            loc = page.locator(sel).first
            if await loc.count() > 0 and await loc.is_visible():
                return loc
        except Exception:
            continue
    return None


async def _configure_flow_model(page: Page) -> Optional[str]:
    """Configure Never-Ask approval, preferred video model (Veo 3.1 Fast -> Lite -> Omni), and 9:16."""
    opened_agent_settings = await click_first(
        page, GoogleFlowSelectors.AGENT_SETTINGS_BUTTON, timeout_ms=2500
    )
    if opened_agent_settings:
        await page.wait_for_timeout(1000)

        # Turn off credit confirmation prompt ('Không bao giờ' / 'Never')
        never_loc = await _quick_visible(page, GoogleFlowSelectors.AGENT_ASK_NEVER)
        if never_loc is not None:
            try:
                await never_loc.click(timeout=2000)
                await page.wait_for_timeout(400)
            except Exception:
                pass

    selected_model: Optional[str] = None
    vid_row = await _quick_visible(page, GoogleFlowSelectors.AGENT_VIDEO_DEFAULTS_BUTTON)
    if vid_row is not None:
        row_text = (await vid_row.inner_text()).lower()
        if "9:16" in row_text and any(
            m in row_text for m in ("veo 3.1 - fast", "veo 3.1 - lite", "omni 1.2 flash")
        ):
            selected_model = "default"
        else:
            await vid_row.click(timeout=2500)
            await page.wait_for_timeout(800)
            fast_loc = await _quick_visible(page, GoogleFlowSelectors.MODEL_OPTION_VEO_31_FAST)
            if fast_loc is not None:
                await fast_loc.click(timeout=2000)
                selected_model = "Veo 3.1 - Fast"
            else:
                fb_loc = await _quick_visible(page, GoogleFlowSelectors.MODEL_OPTION_FALLBACK)
                if fb_loc is not None:
                    await fb_loc.click(timeout=2000)
                    selected_model = "default"
            await page.wait_for_timeout(400)
            await click_first(page, GoogleFlowSelectors.ASPECT_RATIO_9_16, timeout_ms=1500)
    elif await click_first(page, GoogleFlowSelectors.MODEL_DROPDOWN, timeout_ms=2000):
        await page.wait_for_timeout(800)
        fast_loc = await _quick_visible(page, GoogleFlowSelectors.MODEL_OPTION_VEO_31_FAST)
        if fast_loc is not None:
            await fast_loc.click(timeout=2000)
            selected_model = "Veo 3.1 - Fast"
        else:
            fb_loc = await _quick_visible(page, GoogleFlowSelectors.MODEL_OPTION_FALLBACK)
            if fb_loc is not None:
                await fb_loc.click(timeout=2000)
                selected_model = "default"
        await page.wait_for_timeout(400)
        await click_first(page, GoogleFlowSelectors.ASPECT_RATIO_9_16, timeout_ms=1500)

    if opened_agent_settings:
        # Step back out of sub-views ('Quay lại' / 'Back') until chat '+' trigger is visible
        for _ in range(4):
            if await find_first(page, [GoogleFlowSelectors.UPLOAD_TRIGGER[0]], timeout_ms=800, visible=True) is not None:
                break
            clicked_back = await click_first(page, GoogleFlowSelectors.AGENT_BACK_BUTTON, timeout_ms=1000)
            if not clicked_back:
                await page.keyboard.press("Escape")
            await page.wait_for_timeout(400)

    if not selected_model:
        logger.info("Using Google Flow active default video model (Veo 3.1 - Fast not active on account).")
    return selected_model


async def _upload_hero_image(page: Page, hero_image_path: Path, work_dir: Path) -> None:
    """Upload hero image and select it in Flow's Asset Picker so it attaches to the prompt."""
    file_input = await find_first(
        page, GoogleFlowSelectors.FILE_INPUT, timeout_ms=2000, visible=False
    )
    if file_input is not None:
        await file_input.set_input_files(str(hero_image_path))
        return

    clicked_trigger = await click_first(
        page, GoogleFlowSelectors.UPLOAD_TRIGGER, timeout_ms=4000
    )
    if not clicked_trigger:
        shot = await capture_screenshot(page, work_dir / "flow_no_upload.png")
        raise BrowserAutomationError(
            "Không tìm thấy nút upload ảnh trên Google Flow.",
            screenshot_path=shot,
        )

    await page.wait_for_timeout(1000)

    # Snapshot existing Asset Picker thumbnails so we can detect the newly uploaded one
    ov = page.locator(".cdk-overlay-container").first
    existing_ov_srcs: Set[str] = set()
    try:
        for im in await ov.locator("img[src*='/asb/']").all():
            s = await im.get_attribute("src")
            if s:
                existing_ov_srcs.add(s)
    except Exception:
        pass

    # New Agentic Flow UI: clicking '+' opens Asset Picker with 'Tải nội dung nghe nhìn lên'
    uploaded_via_chooser = False
    menu_opt = await find_first(
        page, GoogleFlowSelectors.UPLOAD_MENU_FILE_OPTION, timeout_ms=3000, visible=True
    )
    if menu_opt is not None:
        try:
            async with page.expect_file_chooser(timeout=5000) as fc_info:
                await menu_opt.click()
            chooser = await fc_info.value
            await chooser.set_files(str(hero_image_path))
            uploaded_via_chooser = True
        except Exception as exc:
            logger.debug("File chooser fallback check after menu click: %s", exc)

    if not uploaded_via_chooser:
        file_input = await find_first(
            page, GoogleFlowSelectors.FILE_INPUT, timeout_ms=4000, visible=False
        )
        if file_input is None:
            shot = await capture_screenshot(page, work_dir / "flow_no_file_input.png")
            raise BrowserAutomationError(
                "Không tìm thấy input[type=file] sau khi bấm Upload trên Google Flow.",
                screenshot_path=shot,
            )
        await file_input.set_input_files(str(hero_image_path))

    # Wait briefly in case first-time 'Tôi đồng ý' rights dialog pops up
    await page.wait_for_timeout(2000)
    try:
        if await click_first(page, GoogleFlowSelectors.UPLOAD_CONFIRM_CROP, timeout_ms=2500):
            await page.wait_for_timeout(2000)
    except Exception as exc:
        logger.debug("Optional upload confirm modal skipped: %s", exc)

    # Wait up to 12s for the newly uploaded image to appear in Asset Picker and click it to attach!
    attached = False
    for _ in range(12):
        try:
            imgs = await ov.locator("img[src*='/asb/']").all()
            for im in imgs:
                src = await im.get_attribute("src")
                if src and src not in existing_ov_srcs and await im.is_visible():
                    await im.click(timeout=3000)
                    attached = True
                    await page.wait_for_timeout(1200)
                    break
            if attached:
                break
        except Exception:
            pass
        await page.wait_for_timeout(1000)

    # Fallback: if no brand-new src detected (e.g. deduplicated), click the first visible image in overlay
    if not attached:
        try:
            first_ov_img = ov.locator("img[src*='/asb/']").first
            if await first_ov_img.count() > 0 and await first_ov_img.is_visible():
                await first_ov_img.click(timeout=3000)
                attached = True
                await page.wait_for_timeout(1200)
        except Exception:
            pass

    logger.info("Hero image attached to Flow prompt: %s", attached)


async def _prepare_flow_page(
    page: Page, work_dir: Path, use_image_mode: bool, start_new_chat: bool = False
) -> Optional[str]:
    """Open FLOW_PROJECT_URL, verify Google auth, and configure model/aspect ratio."""
    await page.goto(
        settings.flow_project_url, wait_until="domcontentloaded", timeout=60000
    )
    await page.wait_for_timeout(3500)

    if "/about" in page.url.lower():
        cta = page.locator(
            "button:has-text('Tạo bằng Google Flow'), a:has-text('Tạo bằng Google Flow'), "
            "button:has-text('Create with Flow'), a:has-text('Create with Flow')"
        ).first
        if await cta.count() > 0:
            await cta.click()
            await page.wait_for_timeout(3500)

    if "accounts.google.com" in page.url.lower() or "/about" in page.url.lower():
        shot = await capture_screenshot(page, work_dir / "flow_login_redirect.png")
        raise BrowserAutomationError(
            "[google_flow] Session/Cookie Google Flow đã hết hạn. "
            "Hãy chạy lại: .\\.venv\\Scripts\\python.exe tools\\login_once.py --target flow",
            screenshot_path=shot,
        )

    await check_auth_or_captcha(
        page,
        GoogleFlowSelectors.LOGIN_INDICATOR,
        [],
        work_dir,
        tag="google_flow",
    )

    if use_image_mode:
        await click_first(page, GoogleFlowSelectors.MODE_FRAMES_TO_VIDEO, timeout_ms=1500)
    elif start_new_chat:
        if await click_first(page, GoogleFlowSelectors.NEW_CHAT_BUTTON, timeout_ms=1500):
            logger.info("Started fresh Google Flow chat session for new story.")
            await page.wait_for_timeout(1200)

    return await _configure_flow_model(page)


async def _return_to_project_chat(page: Page) -> bool:
    """Return from /edit/<id> back to project chat view keeping the current story thread."""
    if "/edit/" in page.url:
        clicked_back = await click_first(page, GoogleFlowSelectors.AGENT_BACK_BUTTON, timeout_ms=3000)
        if clicked_back:
            await page.wait_for_timeout(1800)
        if "/edit/" in page.url:
            try:
                await page.go_back(wait_until="domcontentloaded", timeout=15000)
                await page.wait_for_timeout(1500)
            except Exception:
                pass
        if "/edit/" in page.url:
            await page.goto(
                settings.flow_project_url, wait_until="domcontentloaded", timeout=30000
            )
            await page.wait_for_timeout(2000)

    if "/edit/" in page.url:
        return False

    prompt_box = await find_first(
        page, GoogleFlowSelectors.PROMPT_INPUT, timeout_ms=5000, visible=True
    )
    return prompt_box is not None


async def _generate_clip_on_open_page(
    context,
    page: Page,
    hero_image_path: Optional[Path],
    flow_prompt: str,
    output_video_path: Path,
    work_dir: Path,
    selected_model: Optional[str],
    duration_hint: str = "",
    seen_hashes: Optional[Set[str]] = None,
    seen_edit_urls: Optional[Set[str]] = None,
    seen_thumbs: Optional[Set[str]] = None,
) -> Path:
    """Submit a single generation prompt on an already-open Flow project page and download MP4."""
    if hero_image_path is not None:
        await _upload_hero_image(page, hero_image_path, work_dir)
        await page.wait_for_timeout(1000)

        for _ in range(3):
            backdrop = page.locator(".cdk-overlay-backdrop.cdk-overlay-backdrop-showing").first
            if await backdrop.count() == 0 or not await backdrop.is_visible():
                break
            await page.keyboard.press("Escape")
            await page.wait_for_timeout(600)

    vid_tab = await _quick_visible(page, GoogleFlowSelectors.VIDEO_TAB_BUTTON)
    if vid_tab is not None:
        try:
            await vid_tab.click(timeout=2000)
            await page.wait_for_timeout(2500)
        except Exception:
            pass

    existing_video_srcs = await _collect_existing_video_srcs(page)
    existing_video_thumbs = await _collect_existing_video_thumbs(page)
    if seen_thumbs:
        existing_video_thumbs.update(seen_thumbs)

    source_hint = "from the attached image " if hero_image_path is not None else ""
    if selected_model == "Veo 3.1 - Fast":
        prompt_to_send = (
            f"Generate a 9:16 vertical video using Veo 3.1 - Fast {source_hint}"
            f"immediately without asking confirmation: {flow_prompt}"
        )
    else:
        prompt_to_send = (
            f"Generate a {duration_hint}9:16 vertical video using your default video model {source_hint}"
            f"immediately without asking confirmation: {flow_prompt}"
        )

    if not await fill_first(page, GoogleFlowSelectors.PROMPT_INPUT, prompt_to_send, timeout_ms=5000):
        shot = await capture_screenshot(page, work_dir / "flow_no_prompt.png")
        raise BrowserAutomationError(
            "Không tìm thấy ô nhập prompt trên Google Flow.",
            screenshot_path=shot,
        )

    if not await click_first(page, GoogleFlowSelectors.GENERATE_BUTTON, timeout_ms=5000):
        shot = await capture_screenshot(page, work_dir / "flow_no_generate.png")
        raise BrowserAutomationError(
            "Không tìm thấy nút Generate trên Google Flow.",
            screenshot_path=shot,
        )

    approved = False
    for _ in range(12):
        await page.wait_for_timeout(2000)
        confirm_loc = await _quick_visible(page, GoogleFlowSelectors.CONFIRM_CREATE_BUTTON)
        if confirm_loc is not None:
            try:
                await confirm_loc.scroll_into_view_if_needed()
                await confirm_loc.click(timeout=3000)
                approved = True
                logger.info("Clicked Google Flow generation approval option.")
                break
            except Exception as exc:
                logger.debug("Approval click retry: %s", exc)

    start_ts = time.monotonic()
    active_target_src: Optional[str] = None
    retried_in_page = False
    output_video_path.parent.mkdir(parents=True, exist_ok=True)
    while (time.monotonic() - start_ts) < RENDER_TIMEOUT_SECONDS:
        await page.wait_for_timeout(POLL_INTERVAL_SECONDS * 1000)
        elapsed = int(time.monotonic() - start_ts)

        if not approved:
            confirm_loc = await _quick_visible(page, GoogleFlowSelectors.CONFIRM_CREATE_BUTTON)
            if confirm_loc is not None:
                try:
                    await confirm_loc.click(timeout=2000)
                    approved = True
                    logger.info("Clicked Google Flow generation approval during polling.")
                except Exception:
                    pass

        credit_out = await _quick_visible(page, GoogleFlowSelectors.OUT_OF_CREDITS)
        if credit_out is not None:
            shot = await capture_screenshot(page, work_dir / "flow_out_of_credits.png")
            raise BrowserAutomationError(
                "[google_flow_credits] Tài khoản Google Flow đã hết tín dụng AI. "
                "Vui lòng nạp thêm hoặc đổi tài khoản Google Flow rồi chạy: "
                ".\\.venv\\Scripts\\python.exe tools\\login_once.py --target flow",
                screenshot_path=shot,
            )

        err_banner = await _quick_visible(page, GoogleFlowSelectors.ERROR_BANNER)
        if err_banner is not None:
            err_text = (await err_banner.inner_text()).strip()
            if not retried_in_page and await click_first(page, GoogleFlowSelectors.RETRY_BUTTON, timeout_ms=2000):
                retried_in_page = True
                logger.warning("Google Flow showed error ('%s'); clicked Retry once and waiting...", err_text)
                await page.wait_for_timeout(5000)
                continue

            low_credit = await _quick_visible(page, GoogleFlowSelectors.LOW_CREDITS_WARNING)
            shot = await capture_screenshot(page, work_dir / "flow_render_error.png")
            if low_credit is not None:
                raise BrowserAutomationError(
                    "[google_flow_credits] Google Flow báo lỗi ('Đã xảy ra lỗi') và đang cảnh báo "
                    "sắp/đã hết tín dụng AI. Hãy kiểm tra tín dụng trên Flow hoặc đổi tài khoản Google "
                    "(.\\.venv\\Scripts\\python.exe tools\\login_once.py --target flow).",
                    screenshot_path=shot,
                )
            raise BrowserAutomationError(
                f"Google Flow báo lỗi render: {err_text}",
                screenshot_path=shot,
            )

        if "/edit/" not in page.url:
            vid_tab = await _quick_visible(page, GoogleFlowSelectors.VIDEO_TAB_BUTTON)
            if vid_tab is not None:
                try:
                    await vid_tab.click(timeout=1500)
                    await page.wait_for_timeout(800)
                except Exception:
                    pass

            target_thumb = None
            target_src = None
            for sel in GoogleFlowSelectors.VIDEO_THUMBNAIL_IMG:
                try:
                    for thumb in await page.locator(sel).all():
                        t_src = await thumb.get_attribute("src")
                        if t_src and t_src not in existing_video_thumbs and await thumb.is_visible():
                            target_thumb = thumb
                            target_src = t_src
                            break
                except Exception:
                    continue
                if target_thumb is not None:
                    break

            if target_thumb is not None and target_src is not None:
                try:
                    active_target_src = target_src
                    logger.info("Detected new Flow video thumbnail (%ds); opening detail view...", elapsed)
                    await target_thumb.click(timeout=4000)
                    await page.wait_for_timeout(3000)
                except Exception as exc:
                    logger.debug("Clicking Flow thumbnail failed: %s", exc)
                    existing_video_thumbs.add(target_src)
                    active_target_src = None
                    continue

        if "/edit/" in page.url:
            if seen_edit_urls is not None and page.url in seen_edit_urls:
                logger.info("Skipping already-visited Flow clip URL: %s", page.url)
                if active_target_src:
                    existing_video_thumbs.add(active_target_src)
                    if seen_thumbs is not None:
                        seen_thumbs.add(active_target_src)
                    active_target_src = None
                await click_first(page, GoogleFlowSelectors.AGENT_BACK_BUTTON, timeout_ms=2000)
                await page.wait_for_timeout(1000)
                continue

            for _ in range(4):
                if await page.locator("video[src*='flow-content.google'], video:visible[src]").count() > 0:
                    break
                await page.wait_for_timeout(1000)

            for sel in GoogleFlowSelectors.VIDEO_ELEMENT:
                try:
                    for el in await page.locator(sel).all():
                        video_src = await el.get_attribute("src")
                        if not video_src or video_src in existing_video_srcs or "gstatic.com/aitestkitchen" in video_src:
                            continue
                        if await _download_from_video_src(context, page, video_src, output_video_path, elapsed):
                            file_hash = hashlib.sha1(output_video_path.read_bytes()).hexdigest()
                            if seen_hashes is not None and file_hash in seen_hashes:
                                logger.warning("Downloaded duplicate Flow clip (sha1=%s); rejecting and waiting for new render.", file_hash[:8])
                                output_video_path.unlink(missing_ok=True)
                                existing_video_srcs.add(video_src)
                                break
                            if seen_hashes is not None:
                                seen_hashes.add(file_hash)
                            if seen_edit_urls is not None:
                                seen_edit_urls.add(page.url)
                            if seen_thumbs is not None and active_target_src:
                                seen_thumbs.add(active_target_src)
                            return output_video_path
                except Exception:
                    continue

            dl_btn = await _quick_visible(page, GoogleFlowSelectors.DOWNLOAD_BUTTON)
            if dl_btn is not None and await page.locator("video:visible").count() > 0:
                try:
                    await dl_btn.click(timeout=3000)
                    await page.wait_for_timeout(1000)
                    q_btn = await _quick_visible(page, GoogleFlowSelectors.DOWNLOAD_QUALITY_720P)
                    if q_btn is not None:
                        async with page.expect_download(timeout=30000) as dl_info:
                            await q_btn.click()
                        download = await dl_info.value
                        await download.save_as(str(output_video_path))
                        if output_video_path.exists() and output_video_path.stat().st_size > 10_000:
                            file_hash = hashlib.sha1(output_video_path.read_bytes()).hexdigest()
                            if seen_hashes is not None and file_hash in seen_hashes:
                                logger.warning("Downloaded duplicate Flow clip via 720p menu (sha1=%s); rejecting.", file_hash[:8])
                                output_video_path.unlink(missing_ok=True)
                            else:
                                if seen_hashes is not None:
                                    seen_hashes.add(file_hash)
                                if seen_edit_urls is not None:
                                    seen_edit_urls.add(page.url)
                                if seen_thumbs is not None and active_target_src:
                                    seen_thumbs.add(active_target_src)
                                logger.info("Downloaded hero.mp4 via Flow 720p menu (%ds)", elapsed)
                                return output_video_path
                except Exception as exc:
                    logger.debug("Download menu click did not yield file download: %s", exc)

            if active_target_src:
                existing_video_thumbs.add(active_target_src)
                if seen_thumbs is not None:
                    seen_thumbs.add(active_target_src)
                active_target_src = None
            await click_first(page, GoogleFlowSelectors.AGENT_BACK_BUTTON, timeout_ms=2000)
            await page.wait_for_timeout(800)

    shot = await capture_screenshot(page, work_dir / "flow_timeout.png")
    raise BrowserAutomationError(
        f"Google Flow render quá thời gian {RENDER_TIMEOUT_SECONDS}s.",
        screenshot_path=shot,
    )


async def _run_flow_once(
    hero_image_path: Optional[Path],
    flow_prompt: str,
    output_video_path: Path,
    work_dir: Path,
    duration_hint: str = "",
    start_new_chat: bool = False,
    seen_hashes: Optional[Set[str]] = None,
    seen_edit_urls: Optional[Set[str]] = None,
    seen_thumbs: Optional[Set[str]] = None,
) -> Path:
    if not settings.google_flow_session_path.exists():
        raise BrowserAutomationError(
            "Thiếu file session Google Flow (/tmp/sessions/google_flow.json). Hãy dùng /update_flow."
        )

    async with open_stealth_context(
        settings.google_flow_session_path, accept_downloads=True
    ) as (_, _, context, page):
        selected_model = await _prepare_flow_page(
            page,
            work_dir,
            use_image_mode=(hero_image_path is not None),
            start_new_chat=start_new_chat,
        )
        return await _generate_clip_on_open_page(
            context,
            page,
            hero_image_path,
            flow_prompt,
            output_video_path,
            work_dir,
            selected_model,
            duration_hint=duration_hint,
            seen_hashes=seen_hashes,
            seen_edit_urls=seen_edit_urls,
            seen_thumbs=seen_thumbs,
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


def _build_story_scene_prompt(
    idx: int, raw_prompt: str, character_bible: str
) -> str:
    """Keep recurring 2D cartoon character look & Flow chat continuity across story scenes."""
    bible_note = f" Character & art style: {character_bible}." if character_bible else ""
    if idx == 1:
        return (
            f"Render in clean 2D flat vector cartoon horror animation (thin black ink outlines, muted dark rural colors, NO text overlays).{bible_note} "
            f"Scene 1: {raw_prompt}"
        )
    return (
        f"Continue the exact same 2D cartoon story keeping identical character faces, outlines, and muted dark color palette.{bible_note} "
        f"Scene {idx}: {raw_prompt}"
    )


async def generate_story_clips(
    scene_prompts: List[str],
    work_dir: Path,
    max_clips: Optional[int] = None,
    character_bible: str = "",
) -> List[Path]:
    """Generate 1-N chronological 9:16 character-driven clips in a single Flow session."""
    if not settings.google_flow_session_path.exists():
        raise BrowserAutomationError(
            "Thiếu file session Google Flow (/tmp/sessions/google_flow.json). Hãy dùng /update_flow."
        )

    limit = max(1, max_clips if max_clips is not None else settings.story_flow_clips)
    prompts = scene_prompts[:limit]
    clips: List[Path] = []
    last_error: Optional[Exception] = None
    seen_hashes: Set[str] = set()
    seen_edit_urls: Set[str] = set()
    seen_thumbs: Set[str] = set()

    try:
        async with open_stealth_context(
            settings.google_flow_session_path, accept_downloads=True
        ) as (_, _, context, page):
            selected_model = await _prepare_flow_page(
                page, work_dir, use_image_mode=False, start_new_chat=True
            )

            for idx, raw_prompt in enumerate(prompts, start=1):
                out_path = work_dir / f"scene_{idx}.mp4"
                scene_prompt = _build_story_scene_prompt(idx, raw_prompt, character_bible)
                try:
                    logger.info("Flow story scene %d/%d (shared character session)", idx, len(prompts))
                    await _generate_clip_on_open_page(
                        context,
                        page,
                        None,
                        scene_prompt,
                        out_path,
                        work_dir,
                        selected_model,
                        duration_hint="12-second ",
                        seen_hashes=seen_hashes,
                        seen_edit_urls=seen_edit_urls,
                        seen_thumbs=seen_thumbs,
                    )
                    clips.append(out_path)
                    if idx < len(prompts):
                        ready_for_next = await _return_to_project_chat(page)
                        if not ready_for_next:
                            logger.warning("Could not return to open Flow chat thread; remaining scenes will use fresh session.")
                            break
                except Exception as exc:
                    last_error = exc
                    logger.warning("Shared-session story scene %d failed (%s)", idx, exc)
                    break
    except Exception as exc:
        last_error = exc
        logger.warning("Shared Flow session aborted (%s)", exc)

    # Fallback: complete any remaining scenes in fresh sessions with character_bible intact
    def _is_fatal_flow_error(err: Optional[Exception]) -> bool:
        if err is None:
            return False
        msg = str(err)
        return "[google_flow_credits]" in msg or "Session/Cookie" in msg

    if not _is_fatal_flow_error(last_error):
        for idx in range(len(clips) + 1, len(prompts) + 1):
            out_path = work_dir / f"scene_{idx}.mp4"
            scene_prompt = _build_story_scene_prompt(idx, prompts[idx - 1], character_bible)
            clip_ok = False
            for attempt in range(1, 3):
                try:
                    logger.info("Flow story scene %d/%d (fallback attempt %d/2)", idx, len(prompts), attempt)
                    await _run_flow_once(
                        None,
                        scene_prompt,
                        out_path,
                        work_dir,
                        duration_hint="12-second ",
                        start_new_chat=True,
                        seen_hashes=seen_hashes,
                        seen_edit_urls=seen_edit_urls,
                        seen_thumbs=seen_thumbs,
                    )
                    clips.append(out_path)
                    clip_ok = True
                    break
                except Exception as exc:
                    last_error = exc
                    logger.warning("Story scene %d fallback attempt %d failed: %s", idx, attempt, exc)
                    if _is_fatal_flow_error(exc):
                        break
            if _is_fatal_flow_error(last_error):
                break
            if not clip_ok and not clips:
                logger.error("Aborting story generation: scene %d failed with 0 rendered clips.", idx)
                break
            if not clip_ok and clips:
                logger.warning("Continuing story assembly with %d rendered clip(s).", len(clips))

    if not clips:
        assert last_error is not None
        if isinstance(last_error, BrowserAutomationError):
            raise last_error
        raise BrowserAutomationError(f"Không tạo được clip nào trên Google Flow: {last_error}")

    return clips
