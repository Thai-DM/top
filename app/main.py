"""FastAPI server (port 7860) orchestrating lifespan, Telegram polling, APScheduler, and Worker."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager
from html import escape

import uvicorn
from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

from app.bot.telegram_bot import create_bot_and_dispatcher
from app.config import settings
from app.database import (
    get_recent_jobs,
    get_today_posts_count,
    init_db,
    load_runtime_overrides,
)
from app.scheduler import AutoScanScheduler
from app.utils.session_manager import init_sessions_from_env
from app.worker import PipelineWorker

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)

worker = PipelineWorker()
scheduler = AutoScanScheduler(worker)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Start DB, decode Base64 sessions, launch worker, scheduler, and Telegram polling."""
    settings.ensure_directories()
    init_sessions_from_env()
    await init_db()
    await load_runtime_overrides()

    bot = None
    dp = None
    polling_task: asyncio.Task[None] | None = None

    if settings.telegram_bot_token:
        bot, dp = create_bot_and_dispatcher(worker)
        worker.set_bot(bot)
        polling_task = asyncio.create_task(
            dp.start_polling(bot, handle_signals=False),
            name="telegram_polling",
        )
        logger.info("Telegram Bot polling started.")
    else:
        logger.warning("TELEGRAM_BOT_TOKEN is empty; Telegram Bot polling disabled.")

    worker.start()
    scheduler.start()

    try:
        yield
    finally:
        await scheduler.stop()
        await worker.stop()
        if polling_task:
            polling_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await polling_task
        if bot:
            await bot.session.close()


app = FastAPI(
    title="TikTok Affiliate Zero-Touch Automation",
    version="1.0.0",
    lifespan=lifespan,
)


@app.get("/health")
async def health() -> JSONResponse:
    """Health check endpoint for external cron-job keep-alive pings."""
    return JSONResponse({"status": "ok"})


@app.get("/jobs/{job_id}/video")
async def download_job_video(job_id: int) -> FileResponse:
    """Serve rendered final.mp4 directly from the local dashboard."""
    video_path = settings.jobs_dir / f"job_{job_id}" / "final.mp4"
    if not video_path.exists():
        raise HTTPException(status_code=404, detail="Video không tồn tại hoặc đã dọn dẹp.")
    return FileResponse(path=video_path, media_type="video/mp4", filename=f"job_{job_id}.mp4")


@app.get("/", response_class=HTMLResponse)
async def status_page() -> HTMLResponse:
    """System status dashboard served on port 7860."""
    today_posts = await get_today_posts_count()
    recent_jobs = await get_recent_jobs(limit=5)
    bot_running = bool(settings.telegram_bot_token)
    auto_status = "Bật (Active)" if settings.auto_scan_enabled else "Tạm dừng (Paused)"
    hours_str = ", ".join(f"{h:02d}:00" for h in settings.auto_scan_hours)

    rows_html = ""
    for job in recent_jobs:
        jid = job["id"]
        has_vid = (settings.jobs_dir / f"job_{jid}" / "final.mp4").exists()
        status_cell = (
            f"<span class='badge'>{escape(str(job['status']))}</span> "
            + (f"<a href='/jobs/{jid}/video' target='_blank' style='color:#38bdf8;margin-left:6px;'>Xem video</a>" if has_vid else "")
        )
        rows_html += (
            f"<tr>"
            f"<td>#{jid}</td>"
            f"<td>{escape(str(job['source']))}</td>"
            f"<td>{escape(str(job.get('product_name') or '-'))}</td>"
            f"<td>{status_cell}</td>"
            f"<td>{escape(str(job['created_at']))}</td>"
            f"</tr>"
        )
    if not rows_html:
        rows_html = "<tr><td colspan='5'>Chưa có job nào.</td></tr>"

    html = f"""<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>TikTok Affiliate Zero-Touch Status</title>
  <style>
    body {{ font-family: system-ui, -apple-system, sans-serif; background: #0f172a; color: #e2e8f0; margin: 0; padding: 24px; }}
    .container {{ max-width: 860px; margin: 0 auto; }}
    h1 {{ font-size: 1.5rem; margin-bottom: 16px; color: #38bdf8; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; margin-bottom: 24px; }}
    .card {{ background: #1e293b; border: 1px solid #334155; border-radius: 10px; padding: 14px; }}
    .label {{ font-size: 0.8rem; color: #94a3b8; margin-bottom: 6px; }}
    .value {{ font-size: 1.15rem; font-weight: 700; color: #f8fafc; }}
    table {{ width: 100%; border-collapse: collapse; background: #1e293b; border-radius: 10px; overflow: hidden; }}
    th, td {{ padding: 10px 12px; border-bottom: 1px solid #334155; text-align: left; font-size: 0.9rem; }}
    th {{ background: #0f172a; color: #94a3b8; }}
    .badge {{ background: #334155; padding: 3px 8px; border-radius: 6px; font-size: 0.8rem; }}
  </style>
</head>
<body>
  <div class="container">
    <h1>TikTok Zero-Touch Automation 24/7</h1>
    <div class="grid">
      <div class="card"><div class="label">Nội dung</div><div class="value">{escape(settings.content_mode.value)}</div></div>
      <div class="card"><div class="label">Telegram Bot</div><div class="value">{'Đang chạy' if bot_running else 'Chưa cấu hình'}</div></div>
      <div class="card"><div class="label">Chế độ đăng</div><div class="value">{escape(settings.publish_mode.value)}</div></div>
      <div class="card"><div class="label">Video hôm nay</div><div class="value">{today_posts} / {settings.max_posts_per_day}</div></div>
      <div class="card"><div class="label">Auto-Scan ({escape(hours_str)})</div><div class="value">{auto_status}</div></div>
    </div>
    <table>
      <thead><tr><th>ID</th><th>Nguồn</th><th>Sản phẩm / Truyện</th><th>Trạng thái</th><th>Thời gian</th></tr></thead>
      <tbody>{rows_html}</tbody>
    </table>
  </div>
</body>
</html>"""
    return HTMLResponse(content=html)


if __name__ == "__main__":
    uvicorn.run("app.main:app", host="0.0.0.0", port=settings.port)

