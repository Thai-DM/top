"""Telegram Bot (aiogram v3) for remote monitoring, control, hot session updates, and manual triggers."""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from aiogram import BaseMiddleware, Bot, Dispatcher, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    TelegramObject,
)

from app.config import ContentMode, PublishMode, settings
from app.database import get_today_posts_count, save_runtime_setting
from app.utils.session_manager import save_uploaded_session
from app.worker import PipelineWorker

logger = logging.getLogger(__name__)

URL_REGEX = re.compile(r"https?://\S+", re.IGNORECASE)
QUICK_CMD_REGEX = re.compile(r"^([0-6])(?:\s+(.+))?$")


def parse_quick_command(text: str) -> Optional[Tuple[str, str]]:
    """Parse number/menu shortcuts ('0'..'6', '1 <topic>', 'menu')."""
    cleaned = text.strip()
    if cleaned.lower() == "menu":
        return ("0", "")
    match = QUICK_CMD_REGEX.match(cleaned)
    if not match:
        return None
    action = match.group(1)
    extra = (match.group(2) or "").strip()
    # Allow free-text topic after '1 '; require exact digit for 0, 2..5
    if action != "1" and extra:
        return None
    return (action, extra)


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

    def _build_quick_menu_keyboard() -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="1️⃣ Tạo Truyện Ma",
                        callback_data="quick:1",
                    ),
                    InlineKeyboardButton(
                        text="2️⃣ Tạo Affiliate (Quét sàn)",
                        callback_data="quick:2",
                    ),
                ],
                [
                    InlineKeyboardButton(
                        text="3️⃣ Lịch -> Truyện Ma",
                        callback_data="quick:3",
                    ),
                    InlineKeyboardButton(
                        text="4️⃣ Lịch -> Affiliate",
                        callback_data="quick:4",
                    ),
                ],
                [
                    InlineKeyboardButton(
                        text="5️⃣ Trạng thái hệ thống",
                        callback_data="quick:5",
                    ),
                    InlineKeyboardButton(
                        text="6️⃣ Đăng hết video chờ",
                        callback_data="quick:6",
                    ),
                ],
            ]
        )

    async def _format_status_text() -> str:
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

        return (
            f"📊 *TRẠNG THÁI HỆ THỐNG*\n"
            f"• Chế độ nội dung: `{settings.content_mode.value}`\n"
            f"• Chế độ đăng: `{settings.publish_mode.value}`\n"
            f"• Lịch tự động: {auto_state} ({hours_str})\n"
            f"{topic_line}"
            f"• Video đã đăng hôm nay: `{today_count}/{settings.max_posts_per_day}`\n"
            f"• Hàng đợi đang chờ: `{worker.queue.qsize()}` | Đang chạy job: `{worker.current_job_id or 'Không'}`\n"
            f"• Session Flow: {flow_ok} | Session TikTok: {tt_ok}"
        )

    async def _send_menu(target_msg: Message, prefix: str = "") -> None:
        text = (
            f"{prefix}🤖 *TikTok Zero-Touch — Menu Chọn Nhanh*\n\n"
            "*Gõ số (hoặc bấm nút bên dưới):*\n"
            "• `1` _(hoặc `1 <chủ đề>`)_ — 👻 Tạo ngay video Kể truyện kinh dị\n"
            "• `2` — 🛍 Tạo ngay video Affiliate (quét sàn)\n"
            "• `3` — 👻 Đặt lịch tự động chạy *STORY*\n"
            "• `4` — 🛍 Đặt lịch tự động chạy *AFFILIATE*\n"
            "• `5` — 📊 Xem trạng thái & số video hôm nay\n"
            "• `6` — 🚀 Đăng hết các video chờ duyệt / nháp còn trên máy\n"
            "• `0` hoặc `menu` — 📋 Hiện lại bảng này\n\n"
            "*Lệnh nâng cao:* `/story`, `/scan`, `/publish_all`, `/limit <số>`, `/mode`, `/pause`, `/resume`, "
            "`/update_flow`, `/update_tiktok`\n"
            "📌 *Affiliate thủ công:* Gửi trực tiếp **link sản phẩm** hoặc **album 2–5 ảnh**."
        )
        await target_msg.answer(
            text,
            parse_mode="Markdown",
            reply_markup=_build_quick_menu_keyboard(),
        )

    async def _trigger_publish_all(target_msg: Message) -> None:
        queued_ids = await worker.enqueue_publish_all()
        if not queued_ids:
            await target_msg.answer(
                "ℹ️ Hiện không có video chờ duyệt hoặc nháp nào còn file trên máy.\n"
                "Nếu bạn có bản nháp đã upload sẵn trên TikTok Studio web, mở: https://www.tiktok.com/tiktokstudio/content",
            )
            return
        ids_str = ", ".join(f"#{jid}" for jid in queued_ids)
        await target_msg.answer(
            f"🚀 Đã đưa {len(queued_ids)} video ({ids_str}) vào hàng đợi ĐĂNG CÔNG KHAI lần lượt lên TikTok!"
        )

    async def _run_quick_action(action: str, extra: str, target_msg: Message) -> None:
        if action == "0":
            await _send_menu(target_msg)
        elif action == "1":
            job_id = await worker.enqueue_story(
                topic_hint=extra,
                source="story_quick_1",
            )
            topic_note = f" (chủ đề: {extra})" if extra else " (tự chọn truyện chưa trùng)"
            await target_msg.answer(
                f"👻 [Phím 1] Đã tạo Job kể chuyện #{job_id}{topic_note} vào hàng đợi."
            )
        elif action == "2":
            job_id = await worker.enqueue_auto_scan(source="affiliate_quick_2")
            await target_msg.answer(
                f"🛍 [Phím 2] Đã tạo Job Affiliate #{job_id} (Auto-Discover {settings.target_category}) vào hàng đợi."
            )
        elif action == "3":
            settings.content_mode = ContentMode.STORY
            await save_runtime_setting("content_mode", ContentMode.STORY.value)
            await target_msg.answer(
                "👻 [Phím 3] Đã chuyển chế độ mặc định & lịch tự động sang Kể truyện kinh dị (STORY)."
            )
        elif action == "4":
            settings.content_mode = ContentMode.AFFILIATE
            await save_runtime_setting("content_mode", ContentMode.AFFILIATE.value)
            await target_msg.answer(
                "🛍 [Phím 4] Đã chuyển chế độ mặc định & lịch tự động sang Affiliate (AFFILIATE)."
            )
        elif action == "5":
            await target_msg.answer(await _format_status_text(), parse_mode="Markdown")
        elif action == "6":
            await _trigger_publish_all(target_msg)

    @router.message(Command("start", "help", "menu"))
    async def cmd_help(message: Message) -> None:
        await _send_menu(message)

    @router.message(Command("publish_all"))
    async def cmd_publish_all(message: Message) -> None:
        await _trigger_publish_all(message)

    @router.message(Command("status"))
    async def cmd_status(message: Message) -> None:
        await message.answer(await _format_status_text(), parse_mode="Markdown")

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

    @router.message(Command("limit"))
    async def cmd_limit(message: Message, command: CommandObject) -> None:
        arg = (command.args or "").strip()
        try:
            new_limit = int(arg)
            if not (1 <= new_limit <= 20):
                raise ValueError
        except ValueError:
            await message.answer(
                f"⚠️ Dùng: `/limit <1-20>` (hiện tại: `{settings.max_posts_per_day}` video/ngày).",
                parse_mode="Markdown",
            )
            return

        settings.max_posts_per_day = new_limit
        await save_runtime_setting("max_posts_per_day", str(new_limit))
        await message.answer(
            f"✅ Đã cập nhật giới hạn đăng thành `{new_limit}` video/ngày.",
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

    async def _safe_callback_answer(callback: CallbackQuery, text: Optional[str] = None) -> None:
        try:
            await callback.answer(text)
        except TelegramBadRequest as exc:
            logger.debug("Ignored expired callback answer: %s", exc)

    @router.callback_query(F.data.startswith("quick:"))
    async def cb_quick_action(callback: CallbackQuery) -> None:
        action = callback.data.split(":", 1)[1]
        await _safe_callback_answer(callback)
        if callback.message:
            await _run_quick_action(action, "", callback.message)

    # Approval mode inline callbacks
    @router.callback_query(F.data.startswith("approve_post:"))
    async def cb_approve_post(callback: CallbackQuery) -> None:
        job_id = int(callback.data.split(":", 1)[1])
        await _safe_callback_answer(callback, "Đang đưa vào hàng đợi ĐĂNG CÔNG KHAI...")
        await callback.message.edit_reply_markup(reply_markup=None)
        await worker.enqueue_approved_upload(job_id, PublishMode.AUTO_POST)
        await callback.message.answer(f"🚀 Đã duyệt ĐĂNG Job #{job_id}.")

    @router.callback_query(F.data.startswith("approve_draft:"))
    async def cb_approve_draft(callback: CallbackQuery) -> None:
        job_id = int(callback.data.split(":", 1)[1])
        await _safe_callback_answer(callback, "Đang đưa vào hàng đợi LƯU NHÁP...")
        await callback.message.edit_reply_markup(reply_markup=None)
        await worker.enqueue_approved_upload(job_id, PublishMode.AUTO_DRAFT)
        await callback.message.answer(f"📝 Đã duyệt LƯU NHÁP Job #{job_id}.")

    @router.callback_query(F.data.startswith("reject_job:"))
    async def cb_reject_job(callback: CallbackQuery) -> None:
        job_id = int(callback.data.split(":", 1)[1])
        await worker.reject_job(job_id)
        await _safe_callback_answer(callback, "Đã hủy job và xóa file tạm.")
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
        if match:
            url = match.group(0)
            job_id = await worker.enqueue_url(url)
            await message.answer(f"🔗 Đã nhận liên kết sản phẩm -> Tạo Job #{job_id} vào hàng đợi.")
            return

        quick = parse_quick_command(text)
        if quick is not None:
            action, extra = quick
            await _run_quick_action(action, extra, message)
            return

        await _send_menu(message, prefix="💡 Không rõ yêu cầu.\n\n")

    dp.include_router(router)
    return bot, dp

