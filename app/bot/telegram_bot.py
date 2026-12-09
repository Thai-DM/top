"""Telegram Bot (aiogram v3) for remote monitoring, control, hot session updates, and manual triggers."""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List

from aiogram import BaseMiddleware, Bot, Dispatcher, F, Router
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, Message, TelegramObject

from app.config import ContentMode, PublishMode, settings
from app.database import get_today_posts_count, save_runtime_setting
from app.utils.session_manager import save_uploaded_session
from app.worker import PipelineWorker

logger = logging.getLogger(__name__)

URL_REGEX = re.compile(r"https?://\S+", re.IGNORECASE)


class SessionUpdateState(StatesGroup):
    """FSM states for hot-updating Google Flow or TikTok Studio session JSONs."""

    waiting_flow_json = State()
    waiting_tiktok_json = State()


class AllowedUserMiddleware(BaseMiddleware):
    """Strictly restrict all bot interactions to ALLOWED_USER_ID."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        if not settings.allowed_user_id:
            logger.warning("ALLOWED_USER_ID is not configured; blocking Telegram access.")
            return None
        if user is None or user.id != settings.allowed_user_id:
            logger.warning("Unauthorized Telegram access attempt from user_id=%s", getattr(user, "id", None))
            return None
        return await handler(event, data)


def create_bot_and_dispatcher(worker: PipelineWorker) -> tuple[Bot, Dispatcher]:
    """Build configured Bot and Dispatcher instances."""
    if not settings.telegram_bot_token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN chưa được cấu hình.")

    bot = Bot(token=settings.telegram_bot_token)
    dp = Dispatcher(storage=MemoryStorage())
    router = Router()
    router.message.middleware(AllowedUserMiddleware())
    router.callback_query.middleware(AllowedUserMiddleware())

    # Buffer for Telegram media groups (albums of 2-5 photos)
    media_group_buffer: Dict[str, List[Message]] = {}
    media_group_tasks: Dict[str, asyncio.Task[None]] = {}

    @router.message(Command("start", "help"))
    async def cmd_help(message: Message) -> None:
        await message.answer(
            "🤖 *TikTok Zero-Touch Automation Bot*\n\n"
            "• `/status` — Xem trạng thái bot, chế độ nội dung, đăng & số video hôm nay\n"
            "• `/story [chủ đề]` — Tạo ngay 1 video kể truyện kinh dị kiểu `@hlkinhdi`\n"
            "• `/scan` — Chạy ngay luồng tự động theo `CONTENT_MODE` hiện tại\n"
            "• `/content <STORY|AFFILIATE>` — Chuyển chế độ Kể truyện / Affiliate\n"
            "• `/mode <AUTO_POST|AUTO_DRAFT|APPROVAL>` — Đổi chế độ đăng\n"
            "• `/pause` | `/resume` — Tạm dừng / Bật lại lịch tự động\n"
            "• `/update_flow` — Cập nhật nóng `google_flow.json`\n"
            "• `/update_tiktok` — Cập nhật nóng `tiktok.json`\n\n"
            "📌 *Affiliate thủ công:* Gửi trực tiếp **link sản phẩm** hoặc **album 2–5 ảnh**.",
            parse_mode="Markdown",
        )

    @router.message(Command("status"))
    async def cmd_status(message: Message) -> None:
        today_count = await get_today_posts_count()
        auto_state = "Đang bật 🟢" if settings.auto_scan_enabled else "Đang tạm dừng ⏸"
        hours_str = ", ".join(f"{h:02d}:00" for h in settings.auto_scan_hours)
        flow_ok = "✅" if settings.google_flow_session_path.exists() else "❌"
        tt_ok = "✅" if settings.tiktok_session_path.exists() else "❌"
        topic_line = (
            f"• Thể loại truyện: `{settings.story_genre}`\n"
            if settings.content_mode == ContentMode.STORY
            else f"• Ngành hàng: `{settings.target_category}`\n"
        )

        await message.answer(
            f"📊 *TRẠNG THÁI HỆ THỐNG*\n"
            f"• Chế độ nội dung: `{settings.content_mode.value}`\n"
            f"• Chế độ đăng: `{settings.publish_mode.value}`\n"
            f"• Lịch tự động: {auto_state} ({hours_str})\n"
            f"{topic_line}"
            f"• Video đã đăng hôm nay: `{today_count}/{settings.max_posts_per_day}`\n"
            f"• Hàng đợi đang chờ: `{worker.queue.qsize()}` | Đang chạy job: `{worker.current_job_id or 'Không'}`\n"
            f"• Session Flow: {flow_ok} | Session TikTok: {tt_ok}",
            parse_mode="Markdown",
        )

    @router.message(Command("scan"))
    async def cmd_scan(message: Message) -> None:
        if settings.content_mode == ContentMode.STORY:
            job_id = await worker.enqueue_story(source="story_telegram_scan")
            await message.answer(
                f"👻 Đã thêm Job kể chuyện #{job_id} vào hàng đợi.",
                parse_mode="Markdown",
            )
            return

        job_id = await worker.enqueue_auto_scan(source="telegram_scan")
        await message.answer(
            f"🔍 Đã thêm Job #{job_id} (Auto-Discover `{settings.target_category}`) vào hàng đợi.",
            parse_mode="Markdown",
        )

    @router.message(Command("story"))
    async def cmd_story(message: Message, command: CommandObject) -> None:
        topic_hint = (command.args or "").strip()
        job_id = await worker.enqueue_story(
            topic_hint=topic_hint,
            source="story_telegram_cmd",
        )
        topic_msg = f" theo chủ đề `{topic_hint}`" if topic_hint else " (tự chọn truyện chưa trùng)"
        await message.answer(
            f"👻 Đã tạo Job kể chuyện #{job_id}{topic_msg} vào hàng đợi.",
            parse_mode="Markdown",
        )

    @router.message(Command("content"))
    async def cmd_content(message: Message, command: CommandObject) -> None:
        arg = (command.args or "").strip().upper()
        try:
            new_content = ContentMode(arg)
        except ValueError:
            await message.answer(
                "⚠️ Sai cú pháp. Dùng: `/content STORY` hoặc `/content AFFILIATE`",
                parse_mode="Markdown",
            )
            return

        settings.content_mode = new_content
        await save_runtime_setting("content_mode", new_content.value)
        await message.answer(
            f"✅ Đã chuyển chế độ nội dung sang `{new_content.value}`.",
            parse_mode="Markdown",
        )

    @router.message(Command("mode"))
    async def cmd_mode(message: Message, command: CommandObject) -> None:
        arg = (command.args or "").strip().upper()
        try:
            new_mode = PublishMode(arg)
        except ValueError:
            await message.answer(
                "⚠️ Sai cú pháp. Dùng: `/mode AUTO_POST`, `/mode AUTO_DRAFT`, hoặc `/mode APPROVAL`",
                parse_mode="Markdown",
            )
            return

        settings.publish_mode = new_mode
        await save_runtime_setting("publish_mode", new_mode.value)
        await message.answer(
            f"✅ Đã chuyển chế độ đăng sang `{new_mode.value}`.",
            parse_mode="Markdown",
        )

    @router.message(Command("pause"))
    async def cmd_pause(message: Message) -> None:
        settings.auto_scan_enabled = False
        await save_runtime_setting("auto_scan_enabled", "false")
        await message.answer("⏸ Đã TẠM DỪNG lịch chạy tự động.")

    @router.message(Command("resume"))
    async def cmd_resume(message: Message) -> None:
        settings.auto_scan_enabled = True
        await save_runtime_setting("auto_scan_enabled", "true")
        await message.answer("🟢 Đã BẬT LẠI lịch chạy tự động.")

    async def _process_session_document(message: Message, target: str, state: FSMContext) -> None:
        assert message.document is not None
        file_info = await bot.get_file(message.document.file_id)
        if not file_info.file_path:
            await message.answer("❌ Không tải được file từ Telegram.")
            return
        bio = await bot.download_file(file_info.file_path)
        assert bio is not None
        raw_bytes = bio.read()
        try:
            dest = save_uploaded_session(raw_bytes, target)
            await state.clear()
            await message.answer(f"✅ Đã cập nhật nóng session `{target}` tại `{dest}`!", parse_mode="Markdown")
        except Exception as exc:
            await message.answer(f"❌ File session không hợp lệ: {exc}")

    @router.message(Command("update_flow"))
    async def cmd_update_flow(message: Message, state: FSMContext) -> None:
        if message.document:
            await _process_session_document(message, "flow", state)
            return
        await state.set_state(SessionUpdateState.waiting_flow_json)
        await message.answer("📤 Vui lòng gửi file `google_flow.json` mới ngay bây giờ.", parse_mode="Markdown")

    @router.message(Command("update_tiktok"))
    async def cmd_update_tiktok(message: Message, state: FSMContext) -> None:
        if message.document:
            await _process_session_document(message, "tiktok", state)
            return
        await state.set_state(SessionUpdateState.waiting_tiktok_json)
        await message.answer("📤 Vui lòng gửi file `tiktok.json` mới ngay bây giờ.", parse_mode="Markdown")

    @router.message(SessionUpdateState.waiting_flow_json, F.document)
    async def handle_flow_json_upload(message: Message, state: FSMContext) -> None:
        await _process_session_document(message, "flow", state)

    @router.message(SessionUpdateState.waiting_tiktok_json, F.document)
    async def handle_tiktok_json_upload(message: Message, state: FSMContext) -> None:
        await _process_session_document(message, "tiktok", state)

    # Approval mode inline callbacks
    @router.callback_query(F.data.startswith("approve_post:"))
    async def cb_approve_post(callback: CallbackQuery) -> None:
        job_id = int(callback.data.split(":", 1)[1])
        await callback.answer("Đang đưa vào hàng đợi ĐĂNG CÔNG KHAI...")
        await callback.message.edit_reply_markup(reply_markup=None)
        await worker.enqueue_approved_upload(job_id, PublishMode.AUTO_POST)
        await callback.message.answer(f"🚀 Đã duyệt ĐĂNG Job #{job_id}.")

    @router.callback_query(F.data.startswith("approve_draft:"))
    async def cb_approve_draft(callback: CallbackQuery) -> None:
        job_id = int(callback.data.split(":", 1)[1])
        await callback.answer("Đang đưa vào hàng đợi LƯU NHÁP...")
        await callback.message.edit_reply_markup(reply_markup=None)
        await worker.enqueue_approved_upload(job_id, PublishMode.AUTO_DRAFT)
        await callback.message.answer(f"📝 Đã duyệt LƯU NHÁP Job #{job_id}.")

    @router.callback_query(F.data.startswith("reject_job:"))
    async def cb_reject_job(callback: CallbackQuery) -> None:
        job_id = int(callback.data.split(":", 1)[1])
        await worker.reject_job(job_id)
        await callback.answer("Đã hủy job và xóa file tạm.")
        await callback.message.edit_reply_markup(reply_markup=None)
        await callback.message.answer(f"🗑 Đã hủy Job #{job_id} và dọn dẹp file tạm.")

    async def _download_telegram_photo(msg: Message, dest_path: Path) -> Path:
        assert msg.photo
        largest = msg.photo[-1]
        file_info = await bot.get_file(largest.file_id)
        assert file_info.file_path
        bio = await bot.download_file(file_info.file_path)
        assert bio is not None
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(bio.read())
        return dest_path

    async def _flush_media_group(group_id: str) -> None:
        await asyncio.sleep(1.5)
        messages = media_group_buffer.pop(group_id, [])
        media_group_tasks.pop(group_id, None)
        if not messages:
            return

        if not (2 <= len(messages) <= 5):
            await messages[0].answer(
                f"⚠️ Album ảnh cần từ 2 đến 5 ảnh (hiện nhận {len(messages)} ảnh)."
            )
            return

        staging_dir = settings.jobs_dir / f"album_{group_id}"
        staging_dir.mkdir(parents=True, exist_ok=True)
        saved_paths: List[Path] = []
        caption_hint = ""
        for idx, msg in enumerate(messages, start=1):
            if msg.caption and not caption_hint:
                caption_hint = msg.caption.strip()
            saved_paths.append(
                await _download_telegram_photo(msg, staging_dir / f"img_{idx}.jpg")
            )

        job_id = await worker.enqueue_album(saved_paths, caption_hint)
        await messages[0].answer(
            f"🖼 Đã nhận album {len(saved_paths)} ảnh -> Tạo Job #{job_id} vào hàng đợi."
        )

    @router.message(F.photo)
    async def handle_photos(message: Message) -> None:
        if message.media_group_id:
            gid = message.media_group_id
            media_group_buffer.setdefault(gid, []).append(message)
            if gid not in media_group_tasks:
                media_group_tasks[gid] = asyncio.create_task(_flush_media_group(gid))
            return

        # Single photo fallback
        staging_dir = settings.jobs_dir / f"single_{message.message_id}"
        saved = await _download_telegram_photo(message, staging_dir / "img_1.jpg")
        job_id = await worker.enqueue_album([saved], (message.caption or "").strip())
        await message.answer(
            f"🖼 Đã nhận 1 ảnh -> Tạo Job #{job_id} (khuyến nghị gửi album 2–5 ảnh để video đẹp hơn)."
        )

    @router.message(F.text)
    async def handle_text_url(message: Message) -> None:
        text = (message.text or "").strip()
        match = URL_REGEX.search(text)
        if not match:
            await message.answer(
                "💡 Gửi **link sản phẩm** (TikTok Shop/Shopee/Instagram), **album 2–5 ảnh**, "
                "hoặc dùng `/help` để xem danh sách lệnh.",
                parse_mode="Markdown",
            )
            return

        url = match.group(0)
        job_id = await worker.enqueue_url(url)
        await message.answer(f"🔗 Đã nhận liên kết sản phẩm -> Tạo Job #{job_id} vào hàng đợi.")

    dp.include_router(router)
    return bot, dp

