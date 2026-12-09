"""APScheduler manager with randomized 5-25 minute jitter for human-like posting."""

from __future__ import annotations

import asyncio
import logging
import random
from typing import Optional
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from app.config import ContentMode, settings
from app.database import can_post_today
from app.worker import PipelineWorker

logger = logging.getLogger(__name__)

JITTER_MIN_SECONDS = 5 * 60
JITTER_MAX_SECONDS = 25 * 60


class AutoScanScheduler:
    """Runs scheduled TikTok Shop discovery at AUTO_SCAN_HOURS with random jitter."""

    def __init__(self, worker: PipelineWorker) -> None:
        self.worker = worker
        self.scheduler = AsyncIOScheduler(timezone=ZoneInfo(settings.timezone))
        self._pending_jitter_tasks: set[asyncio.Task[None]] = set()

    def start(self) -> None:
        for hour in settings.auto_scan_hours:
            self.scheduler.add_job(
                self._on_cron_trigger,
                trigger=CronTrigger(hour=hour, minute=0, timezone=ZoneInfo(settings.timezone)),
                id=f"auto_scan_{hour}",
                replace_existing=True,
                kwargs={"scheduled_hour": hour},
            )
        self.scheduler.start()
        logger.info(
            "APScheduler started for hours=%s (enabled=%s, tz=%s)",
            settings.auto_scan_hours,
            settings.auto_scan_enabled,
            settings.timezone,
        )

    async def stop(self) -> None:
        for task in list(self._pending_jitter_tasks):
            task.cancel()
        self._pending_jitter_tasks.clear()
        if self.scheduler.running:
            self.scheduler.shutdown(wait=False)
        logger.info("APScheduler stopped.")

    async def _on_cron_trigger(self, scheduled_hour: int) -> None:
        if not settings.auto_scan_enabled:
            logger.info("Scheduled hour %02d:00 skipped because auto_scan_enabled=False.", scheduled_hour)
            return

        if not await can_post_today():
            logger.info("Scheduled hour %02d:00 skipped because MAX_POSTS_PER_DAY reached.", scheduled_hour)
            return

        jitter_sec = random.randint(JITTER_MIN_SECONDS, JITTER_MAX_SECONDS)
        logger.info(
            "Cron %02d:00 triggered; sleeping random jitter %ds (%.1f min) before scan.",
            scheduled_hour,
            jitter_sec,
            jitter_sec / 60.0,
        )
        task = asyncio.create_task(
            self._delayed_enqueue(scheduled_hour, jitter_sec),
            name=f"jitter_scan_{scheduled_hour}",
        )
        self._pending_jitter_tasks.add(task)
        task.add_done_callback(self._pending_jitter_tasks.discard)

    async def _delayed_enqueue(self, scheduled_hour: int, jitter_sec: int) -> None:
        try:
            await asyncio.sleep(jitter_sec)
        except asyncio.CancelledError:
            return

        if not settings.auto_scan_enabled:
            logger.info("Post-jitter scan (%02d:00) cancelled: auto_scan_enabled=False.", scheduled_hour)
            return
        if not await can_post_today():
            logger.info("Post-jitter scan (%02d:00) skipped: MAX_POSTS_PER_DAY reached.", scheduled_hour)
            return

        if settings.content_mode == ContentMode.STORY:
            job_id = await self.worker.enqueue_story(source=f"story_cron_{scheduled_hour:02d}h")
            logger.info("Enqueued horror story Job #%d after jitter.", job_id)
        else:
            job_id = await self.worker.enqueue_auto_scan(source=f"cron_{scheduled_hour:02d}h")
            logger.info("Enqueued auto-scan Job #%d after jitter.", job_id)

