"""One-shot CLI runner for GitHub Actions (7GB RAM free runner) + Cloudflare Worker webhook.

Reuses all core services (image_scraper, ai_planner, flow_worker, video_editor,
tiktok_uploader, database, session_manager) in single-execution mode.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import logging
import os
import random
import shutil
from pathlib import Path
from typing import List, Optional

import httpx
from aiogram import Bot
from aiogram.types import FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup
from nacl import encoding as nacl_encoding
from nacl import public as nacl_public

from app.config import PublishMode, settings
from app.database import (
    can_post_today,
    create_job,
    get_job,
    get_recent_jobs,
    get_today_posts_count,
    init_db,
    mark_product_processed,
    update_job,
)
from app.services.ai_planner import generate_product_plan
from app.services.flow_worker import generate_hero_video
from app.services.image_scraper import (
    ScrapedProduct,
    auto_discover_tiktok_products,
    scrape_from_url,
)
from app.services.tiktok_uploader import upload_to_tiktok
from app.services.video_editor import assemble_final_video
from app.utils.browser import BrowserAutomationError
from app.utils.session_manager import init_sessions_from_env, save_uploaded_session

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


async def _notify_text(bot: Optional[Bot], text: str, parse_mode: Optional[str] = None) -> None:
    if not bot or not settings.allowed_user_id:
        return
    try:
        await bot.send_message(
            chat_id=settings.allowed_user_id,
            text=text,
            parse_mode=parse_mode,
        )
    except Exception as exc:
        logger.warning("Failed to send Telegram text: %s", exc)


async def _notify_screenshot(bot: Optional[Bot], shot: Optional[Path], caption: str) -> None:
    if not bot or not settings.allowed_user_id:
        return
    try:
        if shot and shot.exists():
            await bot.send_photo(
                chat_id=settings.allowed_user_id,
                photo=FSInputFile(shot),
                caption=caption[:1024],
            )
        else:
            await _notify_text(bot, caption)
    except Exception as exc:
        logger.warning("Failed to send screenshot: %s", exc)


async def _send_video(
    bot: Optional[Bot],
    video_path: Path,
    caption: str,
    reply_markup: Optional[InlineKeyboardMarkup] = None,
) -> Optional[str]:
    """Send video to Telegram and return Telegram video file_id if available."""
    if not bot or not settings.allowed_user_id:
        return None
    try:
        msg = await bot.send_video(
            chat_id=settings.allowed_user_id,
            video=FSInputFile(video_path),
            caption=caption[:1024],
            reply_markup=reply_markup,
            supports_streaming=True,
        )
        if msg.video:
            return msg.video.file_id
        if msg.document:
            return msg.document.file_id
        return None
    except Exception as exc:
        logger.warning("Failed to send video to Telegram: %s", exc)
        await _notify_text(bot, f"{caption}\n(Không gửi được video: {exc})")
        return None


async def _download_telegram_file(bot: Bot, file_id: str, dest_path: Path) -> Path:
    file_info = await bot.get_file(file_id)
    if not file_info.file_path:
        raise RuntimeError(f"Telegram không trả về đường dẫn cho file_id={file_id}")
    bio = await bot.download_file(file_info.file_path)
    if bio is None:
        raise RuntimeError(f"Tải file từ Telegram thất bại: {file_id}")
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    dest_path.write_bytes(bio.read())
    return dest_path


def _encrypt_github_secret(public_key_b64: str, secret_value: str) -> str:
    public_key = nacl_public.PublicKey(
        public_key_b64.encode("utf-8"), nacl_encoding.Base64Encoder()
    )
    sealed_box = nacl_public.SealedBox(public_key)
    encrypted = sealed_box.encrypt(secret_value.encode("utf-8"))
    return base64.b64encode(encrypted).decode("utf-8")


async def _update_github_secret(secret_name: str, secret_value: str) -> None:
    gh_pat = os.getenv("GH_PAT", "").strip()
    repo = os.getenv("GITHUB_REPOSITORY", "").strip()
    if not gh_pat or not repo:
        raise RuntimeError(
            "Thiếu GH_PAT hoặc GITHUB_REPOSITORY nên không thể tự động lưu Secret lên GitHub."
        )

    headers = {
        "Authorization": f"Bearer {gh_pat}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    async with httpx.AsyncClient(timeout=30.0, headers=headers) as client:
        pk_resp = await client.get(
            f"https://api.github.com/repos/{repo}/actions/secrets/public-key"
        )
        pk_resp.raise_for_status()
        pk_data = pk_resp.json()

        encrypted_value = _encrypt_github_secret(pk_data["key"], secret_value)
        put_resp = await client.put(
            f"https://api.github.com/repos/{repo}/actions/secrets/{secret_name}",
            json={"encrypted_value": encrypted_value, "key_id": pk_data["key_id"]},
        )
        put_resp.raise_for_status()


async def _run_full_pipeline(
    bot: Optional[Bot],
    action: str,
    payload: str,
    caption_hint: str,
) -> None:
    if action == "cron_scan":
        if not settings.auto_scan_enabled:
            logger.info("AUTO_SCAN_ENABLED is false; skipping cron_scan.")
            return
        if not await can_post_today():
            logger.info("MAX_POSTS_PER_DAY reached; skipping cron_scan.")
            return
        jitter_sec = random.randint(60, 420)
        logger.info("Cron jitter sleeping %ds before discovery...", jitter_sec)
        await asyncio.sleep(jitter_sec)

    source_map = {
        "cron_scan": "github_cron",
        "scan": "telegram_scan",
        "url": "telegram_url",
        "photos": "telegram_album",
    }
    source = source_map.get(action, action)
    job_id = await create_job(source=source, status="queued")
    work_dir = settings.jobs_dir / f"job_{job_id}"
    work_dir.mkdir(parents=True, exist_ok=True)

    try:
        if settings.publish_mode == PublishMode.AUTO_POST and not await can_post_today():
            await update_job(
                job_id,
                status="skipped_limit",
                error_message="Đã đạt giới hạn MAX_POSTS_PER_DAY.",
            )
            await _notify_text(
                bot,
                f"⏸ Job #{job_id} bỏ qua vì hôm nay đã đạt giới hạn {settings.max_posts_per_day} video.",
            )
            return

        await update_job(job_id, status="scraping")
        await _notify_text(bot, f"🚀 GitHub Actions bắt đầu xử lý Job #{job_id} ({source})...")

        if action in ("cron_scan", "scan"):
            products = await auto_discover_tiktok_products(
                category=settings.target_category, limit=1, work_dir=work_dir
            )
            product = products[0]
        elif action == "url":
            if not payload:
                raise ValueError("Thiếu URL sản phẩm.")
            product = await scrape_from_url(payload, work_dir)
        elif action == "photos":
            if not bot:
                raise RuntimeError("Thiếu TELEGRAM_BOT_TOKEN để tải ảnh từ Telegram.")
            file_ids = [fid.strip() for fid in payload.split(",") if fid.strip()]
            if not file_ids:
                raise ValueError("Không nhận được file_id ảnh nào.")
            downloaded: List[Path] = []
            for idx, fid in enumerate(file_ids[:5], start=1):
                downloaded.append(
                    await _download_telegram_file(bot, fid, work_dir / f"img_{idx}.jpg")
                )
            product = ScrapedProduct(
                product_id="",
                product_name=caption_hint or "Sản phẩm từ ảnh Telegram",
                source="telegram_album",
                image_paths=downloaded,
            )
        else:
            raise ValueError(f"Unsupported pipeline action: {action}")

        await update_job(
            job_id,
            product_id=product.product_id,
            product_name=product.product_name,
            image_paths=json.dumps([str(p) for p in product.image_paths]),
            status="planning",
        )

        plan = await generate_product_plan(product.image_paths, product.product_name)
        await update_job(
            job_id,
            product_name=plan.product_name,
            caption=plan.tiktok_caption,
            keyword=plan.tiktok_keyword,
            status="generating_flow",
        )

        hero_video_path = await generate_hero_video(
            product.image_paths[0], plan.flow_prompt, work_dir
        )

        await update_job(job_id, status="editing_video")
        final_video_path = await assemble_final_video(
            hero_video_path, product.image_paths, plan.voice_script, work_dir
        )
        await update_job(job_id, video_path=str(final_video_path))

        if product.product_id:
            await mark_product_processed(
                product.product_id, plan.product_name, source=source
            )

        mode = settings.publish_mode
        if mode == PublishMode.APPROVAL:
            await update_job(job_id, status="waiting_approval")
            keyboard = InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text="✅ Đăng ngay (Post)",
                            callback_data=f"approve_post:{job_id}",
                        ),
                        InlineKeyboardButton(
                            text="📝 Lưu nháp (Draft)",
                            callback_data=f"approve_draft:{job_id}",
                        ),
                    ],
                    [
                        InlineKeyboardButton(
                            text="❌ Hủy bỏ",
                            callback_data=f"reject_job:{job_id}",
                        )
                    ],
                ]
            )
            report = (
                f"🎬 Video Job #{job_id} đã dựng xong (Chờ duyệt)\n"
                f"• Sản phẩm: {plan.product_name}\n"
                f"• Product ID: {product.product_id or 'Không có'}\n"
                f"• Từ khóa giỏ hàng: {plan.tiktok_keyword}\n"
                f"• Caption: {plan.tiktok_caption}"
            )
            tg_file_id = await _send_video(bot, final_video_path, report, reply_markup=keyboard)
            if tg_file_id:
                await update_job(job_id, telegram_video_file_id=tg_file_id)
            return

        # AUTO_POST or AUTO_DRAFT
        await update_job(job_id, status="uploading")
        result = await upload_to_tiktok(
            video_path=final_video_path,
            caption=plan.tiktok_caption,
            product_id=product.product_id,
            keyword=plan.tiktok_keyword,
            publish_mode=mode,
            work_dir=work_dir,
        )
        await update_job(job_id, status=result.status)

        if result.screenshot_path and not result.cart_attached:
            await _notify_screenshot(
                bot,
                result.screenshot_path,
                f"⚠️ Job #{job_id} ({plan.product_name})\n{result.message}",
            )

        cart_text = (
            "Đã gắn giỏ hàng ✅"
            if result.cart_attached
            else "KHÔNG gắn được giỏ ⚠️ (Ép lưu nháp)"
        )
        status_label = {
            "posted": "Đã đăng công khai 🚀",
            "draft": "Đã lưu bản nháp 📝",
            "draft_fallback": "Đã ép lưu bản nháp (An toàn) 🛡️",
        }.get(result.status, result.status)

        report = (
            f"✅ Hoàn tất Job #{job_id}\n"
            f"• Sản phẩm: {plan.product_name}\n"
            f"• Trạng thái giỏ hàng: {cart_text}\n"
            f"• Trạng thái đăng: {status_label}\n"
            f"• Chi tiết: {result.message}"
        )
        await _send_video(bot, final_video_path, report)

    except Exception as exc:
        logger.exception("Job #%d failed: %s", job_id, exc)
        await update_job(job_id, status="failed", error_message=str(exc))
        shot = exc.screenshot_path if isinstance(exc, BrowserAutomationError) else None
        await _notify_screenshot(bot, shot, f"❌ Job #{job_id} thất bại:\n{exc}")
        raise
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


async def _run_approve(bot: Optional[Bot], job_id: int, target_mode: PublishMode) -> None:
    job = await get_job(job_id)
    if not job:
        await _notify_text(bot, f"⚠️ Không tìm thấy Job #{job_id} trong cơ sở dữ liệu.")
        return

    work_dir = settings.jobs_dir / f"approve_{job_id}"
    work_dir.mkdir(parents=True, exist_ok=True)
    try:
        video_path = work_dir / "final.mp4"
        tg_file_id = job.get("telegram_video_file_id")
        if tg_file_id and bot:
            await _download_telegram_file(bot, tg_file_id, video_path)
        elif job.get("video_path") and Path(job["video_path"]).exists():
            shutil.copy2(job["video_path"], video_path)
        else:
            await _notify_text(
                bot, f"⚠️ Không tìm thấy video đã render của Job #{job_id} để đăng."
            )
            return

        mode_to_run = target_mode
        if mode_to_run == PublishMode.AUTO_POST and not await can_post_today():
            await _notify_text(
                bot,
                f"⏸ Hôm nay đã đạt giới hạn {settings.max_posts_per_day} bài. Chuyển sang Lưu bản nháp.",
            )
            mode_to_run = PublishMode.AUTO_DRAFT

        await update_job(job_id, status="uploading")
        result = await upload_to_tiktok(
            video_path=video_path,
            caption=job.get("caption") or "",
            product_id=job.get("product_id") or "",
            keyword=job.get("keyword") or "",
            publish_mode=mode_to_run,
            work_dir=work_dir,
        )
        await update_job(job_id, status=result.status)

        if result.screenshot_path and not result.cart_attached:
            await _notify_screenshot(
                bot,
                result.screenshot_path,
                f"⚠️ Job #{job_id} ({job.get('product_name')})\n{result.message}",
            )

        await _notify_text(
            bot,
            f"✅ Duyệt Job #{job_id} hoàn tất ({result.status}):\n{result.message}",
        )
    except Exception as exc:
        await update_job(job_id, status="failed", error_message=str(exc))
        shot = exc.screenshot_path if isinstance(exc, BrowserAutomationError) else None
        await _notify_screenshot(bot, shot, f"❌ Lỗi khi đăng Job #{job_id}:\n{exc}")
        raise
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


async def _run_update_session(bot: Optional[Bot], payload: str) -> None:
    if ":" not in payload:
        raise ValueError("Payload update_session phải có dạng 'flow:<file_id>' hoặc 'tiktok:<file_id>'.")
    target, file_id = payload.split(":", 1)
    target = target.strip().lower()
    if not bot:
        raise RuntimeError("Thiếu TELEGRAM_BOT_TOKEN.")

    tmp_file = settings.sessions_dir / f"upload_{target}.json"
    await _download_telegram_file(bot, file_id.strip(), tmp_file)
    raw_bytes = tmp_file.read_bytes()
    save_uploaded_session(raw_bytes, target)

    secret_name = (
        "GOOGLE_FLOW_SESSION_B64" if target == "flow" else "TIKTOK_SESSION_B64"
    )
    b64_value = base64.b64encode(raw_bytes).decode("ascii")
    await _update_github_secret(secret_name, b64_value)
    await _notify_text(
        bot,
        f"✅ Đã cập nhật nóng session `{target}` và lưu vĩnh viễn vào GitHub Secret `{secret_name}`!",
        parse_mode="Markdown",
    )


async def _run_status(bot: Optional[Bot]) -> None:
    today_posts = await get_today_posts_count()
    recent = await get_recent_jobs(limit=3)
    flow_ok = "✅" if settings.google_flow_session_path.exists() else "❌"
    tt_ok = "✅" if settings.tiktok_session_path.exists() else "❌"
    auto_state = "Đang bật 🟢" if settings.auto_scan_enabled else "Đang tạm dừng ⏸"

    recent_lines = "\n".join(
        f"  • #{j['id']} [{j['status']}] {j.get('product_name') or j['source']}"
        for j in recent
    ) or "  • Chưa có job nào."

    await _notify_text(
        bot,
        f"📊 *TRẠNG THÁI (GitHub Actions)*\n"
        f"• Chế độ đăng: `{settings.publish_mode.value}`\n"
        f"• Lịch tự động: {auto_state} (09:00 & 19:00 VN)\n"
        f"• Ngành hàng: `{settings.target_category}`\n"
        f"• Video hôm nay: `{today_posts}/{settings.max_posts_per_day}`\n"
        f"• Session Flow: {flow_ok} | Session TikTok: {tt_ok}\n"
        f"• Job gần đây:\n{recent_lines}",
        parse_mode="Markdown",
    )


async def run_action(action: str, payload: str, caption: str) -> None:
    settings.ensure_directories()
    init_sessions_from_env()
    await init_db()

    bot = Bot(token=settings.telegram_bot_token) if settings.telegram_bot_token else None
    try:
        if action in ("cron_scan", "scan", "url", "photos"):
            await _run_full_pipeline(bot, action, payload, caption)
        elif action == "approve_post":
            await _run_approve(bot, int(payload), PublishMode.AUTO_POST)
        elif action == "approve_draft":
            await _run_approve(bot, int(payload), PublishMode.AUTO_DRAFT)
        elif action == "reject_job":
            job_id = int(payload)
            await update_job(job_id, status="cancelled")
            await _notify_text(bot, f"🗑 Đã hủy Job #{job_id}.")
        elif action == "update_session":
            await _run_update_session(bot, payload)
        elif action == "status":
            await _run_status(bot)
        else:
            raise ValueError(f"Unknown action: {action}")
    finally:
        if bot:
            await bot.session.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="GitHub Actions one-shot runner")
    parser.add_argument("--action", required=True)
    parser.add_argument("--payload", default="")
    parser.add_argument("--caption", default="")
    args = parser.parse_args()
    asyncio.run(run_action(args.action.strip(), args.payload.strip(), args.caption.strip()))


if __name__ == "__main__":
    main()

