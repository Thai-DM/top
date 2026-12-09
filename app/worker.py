"""Background job worker executing the end-to-end TikTok Affiliate pipeline."""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Awaitable, Callable, List, Optional

from aiogram import Bot
from aiogram.types import FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup

from app.config import PublishMode, settings
from app.database import (
    can_post_today,
    create_job,
    get_job,
    get_publishable_jobs,
    mark_product_processed,
    mark_story_used,
    update_job,
)
from app.services.ai_planner import generate_product_plan
from app.services.flow_worker import generate_hero_video, generate_story_clips
from app.services.image_scraper import (
    ScrapedProduct,
    auto_discover_tiktok_products,
    scrape_from_url,
)
from app.services.story_planner import generate_story_plan
from app.services.tiktok_uploader import upload_to_tiktok
from app.services.video_editor import assemble_final_video, assemble_story_video
from app.utils.browser import BrowserAutomationError

logger = logging.getLogger(__name__)


@dataclass
class JobTask:
    """In-memory queue item for the background pipeline worker."""

    kind: str  # "auto_scan" | "url" | "album" | "story" | "upload_approved"
    source: str
    url: Optional[str] = None
    image_paths: List[Path] = field(default_factory=list)
    product_name_hint: str = ""
    job_id: Optional[int] = None
    target_mode: Optional[PublishMode] = None


class PipelineWorker:
    """Single-concurrency async worker to keep RAM/CPU safe on HF Free Tier (2 vCPU, 16GB RAM)."""

    def __init__(self, bot: Optional[Bot] = None) -> None:
        self.bot = bot
        self.queue: asyncio.Queue[JobTask] = asyncio.Queue()
        self._task: Optional[asyncio.Task[None]] = None
        self._stop_event = asyncio.Event()
        self.current_job_id: Optional[int] = None

    def set_bot(self, bot: Bot) -> None:
        self.bot = bot

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._stop_event.clear()
            self._task = asyncio.create_task(self._run_loop(), name="pipeline_worker")
            logger.info("Background PipelineWorker started.")

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        logger.info("Background PipelineWorker stopped.")

    async def enqueue_auto_scan(self, source: str = "auto_scheduler") -> int:
        job_id = await create_job(source=source, status="queued")
        await self.queue.put(JobTask(kind="auto_scan", source=source, job_id=job_id))
        return job_id

    async def enqueue_story(self, topic_hint: str = "", source: str = "story_auto") -> int:
        job_id = await create_job(
            source=source,
            product_name=topic_hint or "Truyện kinh dị tự động",
            status="queued",
        )
        await self.queue.put(
            JobTask(
                kind="story",
                source=source,
                product_name_hint=topic_hint,
                job_id=job_id,
            )
        )
        return job_id

    async def enqueue_url(self, url: str) -> int:
        job_id = await create_job(source="telegram_url", status="queued")
        await self.queue.put(JobTask(kind="url", source="telegram_url", url=url, job_id=job_id))
        return job_id

    async def enqueue_album(self, image_paths: List[Path], caption_hint: str = "") -> int:
        job_id = await create_job(
            source="telegram_album",
            product_name=caption_hint or "Sản phẩm từ album Telegram",
            status="queued",
            image_paths=json.dumps([str(p) for p in image_paths]),
        )
        await self.queue.put(
            JobTask(
                kind="album",
                source="telegram_album",
                image_paths=image_paths,
                product_name_hint=caption_hint,
                job_id=job_id,
            )
        )
        return job_id

    async def enqueue_approved_upload(self, job_id: int, target_mode: PublishMode) -> None:
        await self.queue.put(
            JobTask(
                kind="upload_approved",
                source="telegram_approval",
                job_id=job_id,
                target_mode=target_mode,
            )
        )

    async def reject_job(self, job_id: int) -> None:
        await update_job(job_id, status="cancelled")
        self._cleanup_job_dir(job_id)

    async def enqueue_publish_all(self) -> List[int]:
        """Queue all unpublished local final.mp4 jobs (waiting_approval / draft / interrupted)."""
        jobs = await get_publishable_jobs()
        queued_ids: List[int] = []
        for job in jobs:
            jid = int(job["id"])
            vpath = Path(str(job.get("video_path") or ""))
            if jid == self.current_job_id or not vpath.exists():
                continue
            await self.enqueue_approved_upload(jid, PublishMode.AUTO_POST)
            queued_ids.append(jid)
        return queued_ids

    def _job_dir(self, job_id: int) -> Path:
        path = settings.jobs_dir / f"job_{job_id}"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _cleanup_job_dir(self, job_id: int, keep_final: bool = False) -> None:
        path = settings.jobs_dir / f"job_{job_id}"
        if not path.exists():
            return
        if not keep_final:
            shutil.rmtree(path, ignore_errors=True)
            logger.info("Cleaned up temp directory for job #%d", job_id)
            return
        for item in path.iterdir():
            if item.name == "final.mp4":
                continue
            if item.is_dir():
                shutil.rmtree(item, ignore_errors=True)
            else:
                item.unlink(missing_ok=True)
        logger.info("Cleaned temp assets for draft job #%d (kept final.mp4)", job_id)

    async def _notify_text(
        self,
        text: str,
        reply_markup: Optional[InlineKeyboardMarkup] = None,
    ) -> None:
        if not self.bot or not settings.allowed_user_id:
            return
        try:
            await self.bot.send_message(
                chat_id=settings.allowed_user_id,
                text=text,
                reply_markup=reply_markup,
            )
        except Exception as exc:
            logger.warning("Failed to send Telegram message: %s", exc)

    async def _notify_screenshot(self, path: Optional[Path], caption: str) -> None:
        if not self.bot or not settings.allowed_user_id:
            return
        try:
            if path and path.exists():
                await self.bot.send_photo(
                    chat_id=settings.allowed_user_id,
                    photo=FSInputFile(path),
                    caption=caption[:1024],
                )
            else:
                await self._notify_text(caption)
        except Exception as exc:
            logger.warning("Failed to send screenshot to Telegram: %s", exc)

    @staticmethod
    def _build_telegram_preview_sync(video_path: Path) -> Optional[Path]:
        """Create a compact 540x960 preview MP4 (~4-6MB) for fast Telegram delivery."""
        preview_path = video_path.with_name("preview_tg.mp4")
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(video_path),
            "-vf",
            "scale=540:960:force_original_aspect_ratio=decrease",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "28",
            "-c:a",
            "aac",
            "-b:a",
            "96k",
            "-movflags",
            "+faststart",
            str(preview_path),
        ]
        try:
            subprocess.run(cmd, capture_output=True, text=True, check=True)
            if preview_path.exists() and preview_path.stat().st_size > 10_000:
                return preview_path
        except Exception as exc:
            logger.warning("Failed to create compact Telegram preview: %s", exc)
        return None

    async def _send_video_report(
        self,
        video_path: Path,
        caption: str,
        reply_markup: Optional[InlineKeyboardMarkup] = None,
    ) -> None:
        if not self.bot or not settings.allowed_user_id:
            return

        send_path = video_path
        preview_path: Optional[Path] = None
        if video_path.exists() and video_path.stat().st_size > 14 * 1024 * 1024:
            preview_path = await asyncio.to_thread(
                self._build_telegram_preview_sync, video_path
            )
            if preview_path is not None:
                send_path = preview_path
                logger.info(
                    "Using compact Telegram preview (%.2f MB -> %.2f MB); full 1080p kept for TikTok.",
                    video_path.stat().st_size / (1024 * 1024),
                    preview_path.stat().st_size / (1024 * 1024),
                )

        last_exc: Optional[Exception] = None
        for attempt in range(1, 3):
            try:
                await self.bot.send_video(
                    chat_id=settings.allowed_user_id,
                    video=FSInputFile(send_path),
                    caption=caption[:1024],
                    reply_markup=reply_markup,
                    supports_streaming=True,
                    request_timeout=300,
                )
                last_exc = None
                break
            except Exception as exc:
                last_exc = exc
                logger.warning("Failed to send video to Telegram (attempt %d/2): %s", attempt, exc)
                if attempt == 1 and preview_path is None and video_path.exists():
                    preview_path = await asyncio.to_thread(
                        self._build_telegram_preview_sync, video_path
                    )
                    if preview_path is not None:
                        send_path = preview_path
                await asyncio.sleep(2)

        if preview_path is not None and preview_path.exists():
            preview_path.unlink(missing_ok=True)

        if last_exc is not None:
            await self._notify_text(
                f"{caption}\n(Không gửi được file video: {last_exc})",
                reply_markup=reply_markup,
            )

    async def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                task = await self.queue.get()
            except asyncio.CancelledError:
                break

            job_id = task.job_id
            self.current_job_id = job_id
            try:
                if task.kind == "upload_approved":
                    await self._handle_approved_upload(task)
                elif task.kind == "story":
                    await self._handle_story_pipeline(task)
                else:
                    await self._handle_full_pipeline(task)
            except Exception as exc:
                logger.exception("Unhandled error in job #%s: %s", job_id, exc)
                if job_id is not None:
                    await update_job(job_id, status="failed", error_message=str(exc))
                    shot = exc.screenshot_path if isinstance(exc, BrowserAutomationError) else None
                    await self._notify_screenshot(
                        shot,
                        f"❌ Job #{job_id} thất bại:\n{exc}",
                    )
                    self._cleanup_job_dir(job_id)
            finally:
                self.current_job_id = None
                self.queue.task_done()

    @staticmethod
    def _build_approval_keyboard(job_id: int) -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup(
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

    async def _handle_story_pipeline(self, task: JobTask) -> None:
        assert task.job_id is not None
        job_id = task.job_id
        work_dir = self._job_dir(job_id)

        if settings.publish_mode == PublishMode.AUTO_POST and not await can_post_today():
            await update_job(
                job_id,
                status="skipped_limit",
                error_message="Đã đạt giới hạn MAX_POSTS_PER_DAY.",
            )
            await self._notify_text(
                f"⏸ Job #{job_id} tạm bỏ qua vì hôm nay đã đạt giới hạn {settings.max_posts_per_day} video."
            )
            self._cleanup_job_dir(job_id)
            return

        await update_job(job_id, status="planning")
        await self._notify_text(
            f"👻 Bắt đầu dựng video kể chuyện Job #{job_id} (nguồn: {task.source})..."
        )

        # Step 1: Story script + scene prompts
        plan = await generate_story_plan(topic_hint=task.product_name_hint)
        await update_job(
            job_id,
            product_name=plan.title,
            caption=plan.tiktok_caption,
            keyword=plan.genre,
            status="generating_flow",
        )

        # Step 2: Generate eerie text-to-video scene clips on Google Flow
        clip_paths = await generate_story_clips(
            plan.scene_prompts,
            work_dir,
            character_bible=plan.character_bible,
        )

        # Step 3: Deep male voice + Holo title/subtitles + dark ambient BGM + FFmpeg vertical assembly
        await update_job(job_id, status="editing_video")
        final_video_path = await assemble_story_video(
            clip_paths, plan.voice_script, work_dir, title=plan.title
        )
        await update_job(job_id, video_path=str(final_video_path))
        await mark_story_used(plan.story_slug, plan.title, plan.genre)

        mode = settings.publish_mode
        if mode == PublishMode.APPROVAL:
            await update_job(job_id, status="waiting_approval")
            report = (
                f"👻 Video Kể Truyện Job #{job_id} đã dựng xong (Chờ duyệt)\n"
                f"• Tên truyện: {plan.title}\n"
                f"• Thể loại: {plan.genre}\n"
                f"• Cảnh Flow: {len(clip_paths)} clip\n"
                f"• Caption: {plan.tiktok_caption}"
            )
            await self._send_video_report(
                final_video_path,
                report,
                reply_markup=self._build_approval_keyboard(job_id),
            )
            return

        await self._execute_upload_and_cleanup(
            job_id=job_id,
            video_path=final_video_path,
            product_name=plan.title,
            product_id="",
            keyword=plan.genre,
            caption=plan.tiktok_caption,
            mode=mode,
            require_cart=False,
        )

    async def _handle_full_pipeline(self, task: JobTask) -> None:
        assert task.job_id is not None
        job_id = task.job_id
        work_dir = self._job_dir(job_id)

        # Daily safety cap check before starting heavy work when AUTO_POST is active
        if settings.publish_mode == PublishMode.AUTO_POST and not await can_post_today():
            await update_job(
                job_id,
                status="skipped_limit",
                error_message="Đã đạt giới hạn MAX_POSTS_PER_DAY.",
            )
            await self._notify_text(
                f"⏸ Job #{job_id} tạm bỏ qua vì hôm nay đã đạt giới hạn {settings.max_posts_per_day} video."
            )
            self._cleanup_job_dir(job_id)
            return

        await update_job(job_id, status="scraping")
        await self._notify_text(f"🚀 Bắt đầu xử lý Job #{job_id} (nguồn: {task.source})...")

        # Step 1: Gather product info & images
        if task.kind == "auto_scan":
            products = await auto_discover_tiktok_products(
                category=settings.target_category, limit=1, work_dir=work_dir
            )
            product = products[0]
        elif task.kind == "url":
            assert task.url
            product = await scrape_from_url(task.url, work_dir)
        else:
            # Album uploaded directly by user -> copy into job work_dir
            copied_paths: List[Path] = []
            for idx, src_path in enumerate(task.image_paths[:5], start=1):
                dest = work_dir / f"img_{idx}{src_path.suffix or '.jpg'}"
                if src_path.resolve() != dest.resolve():
                    shutil.copy2(src_path, dest)
                copied_paths.append(dest)
            product = ScrapedProduct(
                product_id="",
                product_name=task.product_name_hint or "Sản phẩm review",
                source="telegram_album",
                image_paths=copied_paths,
            )

        await update_job(
            job_id,
            product_id=product.product_id,
            product_name=product.product_name,
            image_paths=json.dumps([str(p) for p in product.image_paths]),
            status="planning",
        )

        # Step 2: AI Planner (Gemini 2.5 Flash)
        plan = await generate_product_plan(product.image_paths, product.product_name)
        await update_job(
            job_id,
            product_name=plan.product_name,
            caption=plan.tiktok_caption,
            keyword=plan.tiktok_keyword,
            status="generating_flow",
        )

        # Step 3: Google Flow (Veo 3.1 - Fast)
        hero_video_path = await generate_hero_video(
            product.image_paths[0], plan.flow_prompt, work_dir
        )

        # Step 4: Voice + SRT + FFmpeg 1080x1920 vertical assembly
        await update_job(job_id, status="editing_video")
        final_video_path = await assemble_final_video(
            hero_video_path, product.image_paths, plan.voice_script, work_dir
        )
        await update_job(job_id, video_path=str(final_video_path))

        # Mark product processed so auto-scan never duplicates it
        if product.product_id:
            await mark_product_processed(
                product.product_id, plan.product_name, source=task.source
            )

        # Step 5: Publish according to PUBLISH_MODE
        mode = settings.publish_mode
        if mode == PublishMode.APPROVAL:
            await update_job(job_id, status="waiting_approval")
            report = (
                f"🎬 Video Job #{job_id} đã dựng xong (Chờ duyệt)\n"
                f"• Sản phẩm: {plan.product_name}\n"
                f"• Product ID: {product.product_id or 'Không có'}\n"
                f"• Từ khóa giỏ hàng: {plan.tiktok_keyword}\n"
                f"• Caption: {plan.tiktok_caption}"
            )
            await self._send_video_report(
                final_video_path,
                report,
                reply_markup=self._build_approval_keyboard(job_id),
            )
            return

        # AUTO_POST or AUTO_DRAFT
        await self._execute_upload_and_cleanup(
            job_id=job_id,
            video_path=final_video_path,
            product_name=plan.product_name,
            product_id=product.product_id,
            keyword=plan.tiktok_keyword,
            caption=plan.tiktok_caption,
            mode=mode,
        )

    async def _handle_approved_upload(self, task: JobTask) -> None:
        assert task.job_id is not None and task.target_mode is not None
        job = await get_job(task.job_id)
        if not job or not job.get("video_path"):
            await self._notify_text(f"⚠️ Không tìm thấy video cho Job #{task.job_id}.")
            return

        video_path = Path(job["video_path"])
        if not video_path.exists():
            await self._notify_text(f"⚠️ File video của Job #{task.job_id} không còn tồn tại.")
            return

        if task.target_mode == PublishMode.AUTO_POST and not await can_post_today():
            await self._notify_text(
                f"⏸ Hôm nay đã đạt giới hạn {settings.max_posts_per_day} bài đăng. "
                "Đang chuyển sang Lưu bản nháp để an toàn."
            )
            mode_to_run = PublishMode.AUTO_DRAFT
        else:
            mode_to_run = task.target_mode

        is_story = str(job.get("source") or "").startswith("story")
        await self._execute_upload_and_cleanup(
            job_id=task.job_id,
            video_path=video_path,
            product_name=job.get("product_name") or "Sản phẩm",
            product_id=job.get("product_id") or "",
            keyword=job.get("keyword") or "",
            caption=job.get("caption") or "",
            mode=mode_to_run,
            require_cart=not is_story,
        )

    async def _execute_upload_and_cleanup(
        self,
        job_id: int,
        video_path: Path,
        product_name: str,
        product_id: str,
        keyword: str,
        caption: str,
        mode: PublishMode,
        require_cart: bool = True,
    ) -> None:
        work_dir = self._job_dir(job_id)
        await update_job(job_id, status="uploading")

        result = await upload_to_tiktok(
            video_path=video_path,
            caption=caption,
            product_id=product_id,
            keyword=keyword,
            publish_mode=mode,
            work_dir=work_dir,
            require_cart=require_cart,
        )
        await update_job(job_id, status=result.status)

        if result.screenshot_path and require_cart and not result.cart_attached:
            await self._notify_screenshot(
                result.screenshot_path,
                f"⚠️ Job #{job_id} ({product_name})\n{result.message}",
            )

        if not require_cart:
            cart_text = "Kể chuyện (Không gắn giỏ hàng) 👻"
        elif result.cart_attached:
            cart_text = "Đã gắn giỏ hàng ✅"
        else:
            cart_text = "KHÔNG gắn được giỏ ⚠️ (Ép lưu nháp)"

        status_label = {
            "posted": "Đã đăng công khai 🚀",
            "draft": "Đã lưu bản nháp 📝",
            "draft_fallback": "Đã ép lưu bản nháp (An toàn) 🛡️",
        }.get(result.status, result.status)

        item_label = "Truyện" if not require_cart else "Sản phẩm"
        report = (
            f"✅ Hoàn tất Job #{job_id}\n"
            f"• {item_label}: {product_name}\n"
            f"• Chế độ: {cart_text}\n"
            f"• Trạng thái đăng: {status_label}\n"
            f"• Chi tiết: {result.message}"
        )
        await self._send_video_report(video_path, report)
        # Keep final.mp4 if saved as draft so user can re-publish later via /publish_all or '6'
        self._cleanup_job_dir(job_id, keep_final=(result.status != "posted"))

