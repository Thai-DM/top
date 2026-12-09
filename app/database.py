"""SQLite database layer for jobs, processed products, daily stats, and runtime settings."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

import aiosqlite

from app.config import ContentMode, PublishMode, settings

logger = logging.getLogger(__name__)


def _now_iso() -> str:
    return datetime.now(ZoneInfo(settings.timezone)).isoformat(timespec="seconds")


def _today_str() -> str:
    return datetime.now(ZoneInfo(settings.timezone)).strftime("%Y-%m-%d")


async def init_db() -> None:
    """Initialize SQLite schema in /app/data/jobs.db."""
    settings.ensure_directories()
    async with aiosqlite.connect(settings.db_path) as db:
        await db.execute("PRAGMA journal_mode=WAL;")
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source TEXT NOT NULL,
                product_id TEXT,
                product_name TEXT,
                status TEXT NOT NULL DEFAULT 'queued',
                caption TEXT,
                keyword TEXT,
                video_path TEXT,
                telegram_video_file_id TEXT,
                image_paths TEXT,
                error_message TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
        # Safe migration for existing databases created prior to telegram_video_file_id
        async with db.execute("PRAGMA table_info(jobs)") as cursor:
            cols = {row[1] for row in await cursor.fetchall()}
        if "telegram_video_file_id" not in cols:
            await db.execute("ALTER TABLE jobs ADD COLUMN telegram_video_file_id TEXT")
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS processed_products (
                product_id TEXT PRIMARY KEY,
                product_name TEXT,
                source TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS daily_stats (
                date TEXT PRIMARY KEY,
                posts_count INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS runtime_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS story_history (
                story_slug TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                genre TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
        await db.commit()
    logger.info("SQLite database initialized at %s", settings.db_path)


async def load_runtime_overrides() -> None:
    """Restore persisted publish_mode and auto_scan_enabled from SQLite if set."""
    async with aiosqlite.connect(settings.db_path) as db:
        async with db.execute("SELECT key, value FROM runtime_settings") as cursor:
            rows = await cursor.fetchall()
    for key, value in rows:
        if key == "publish_mode":
            try:
                settings.publish_mode = PublishMode(value)
            except ValueError:
                pass
        elif key == "auto_scan_enabled":
            settings.auto_scan_enabled = value.lower() == "true"
        elif key == "content_mode":
            try:
                settings.content_mode = ContentMode(value)
            except ValueError:
                pass
        elif key == "max_posts_per_day":
            try:
                settings.max_posts_per_day = max(1, min(20, int(value)))
            except ValueError:
                pass


async def save_runtime_setting(key: str, value: str) -> None:
    """Persist a runtime setting override in SQLite."""
    async with aiosqlite.connect(settings.db_path) as db:
        await db.execute(
            """
            INSERT INTO runtime_settings (key, value)
            VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (key, value),
        )
        await db.commit()


async def create_job(
    source: str,
    product_id: Optional[str] = None,
    product_name: Optional[str] = None,
    status: str = "queued",
    caption: Optional[str] = None,
    keyword: Optional[str] = None,
    video_path: Optional[str] = None,
    image_paths: Optional[str] = None,
) -> int:
    """Insert a new job row and return its ID."""
    created_at = _now_iso()
    async with aiosqlite.connect(settings.db_path) as db:
        cursor = await db.execute(
            """
            INSERT INTO jobs (
                source, product_id, product_name, status, caption,
                keyword, video_path, image_paths, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                source,
                product_id,
                product_name,
                status,
                caption,
                keyword,
                video_path,
                image_paths,
                created_at,
            ),
        )
        await db.commit()
        return int(cursor.lastrowid)


async def update_job(job_id: int, **fields: Any) -> None:
    """Update allowed columns on a job row."""
    allowed = {
        "product_id",
        "product_name",
        "status",
        "caption",
        "keyword",
        "video_path",
        "telegram_video_file_id",
        "image_paths",
        "error_message",
    }
    updates = {k: v for k, v in fields.items() if k in allowed}
    if not updates:
        return
    assignments = ", ".join(f"{col} = ?" for col in updates)
    values = list(updates.values()) + [job_id]
    async with aiosqlite.connect(settings.db_path) as db:
        await db.execute(f"UPDATE jobs SET {assignments} WHERE id = ?", values)
        await db.commit()


async def get_job(job_id: int) -> Optional[Dict[str, Any]]:
    """Fetch a single job dictionary by ID."""
    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)) as cursor:
            row = await cursor.fetchone()
    return dict(row) if row else None


async def get_recent_jobs(limit: int = 10) -> List[Dict[str, Any]]:
    """Return the most recent jobs ordered by ID descending."""
    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM jobs ORDER BY id DESC LIMIT ?", (limit,)
        ) as cursor:
            rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def get_publishable_jobs() -> List[Dict[str, Any]]:
    """Return jobs that are waiting/draft/interrupted and still have a video_path."""
    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            """
            SELECT * FROM jobs
            WHERE video_path IS NOT NULL
              AND status IN ('waiting_approval', 'uploading', 'draft', 'draft_fallback')
            ORDER BY id ASC
            """
        ) as cursor:
            rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def is_product_processed(product_id: str) -> bool:
    """Check whether a product_id has already been processed."""
    if not product_id:
        return False
    async with aiosqlite.connect(settings.db_path) as db:
        async with db.execute(
            "SELECT 1 FROM processed_products WHERE product_id = ?", (product_id,)
        ) as cursor:
            row = await cursor.fetchone()
    return row is not None


async def mark_product_processed(
    product_id: str, product_name: str = "", source: str = "tiktok_shop"
) -> None:
    """Record a product_id in processed_products so it is never duplicated."""
    if not product_id:
        return
    async with aiosqlite.connect(settings.db_path) as db:
        await db.execute(
            """
            INSERT OR IGNORE INTO processed_products (product_id, product_name, source, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (product_id, product_name, source, _now_iso()),
        )
        await db.commit()


async def get_today_posts_count() -> int:
    """Return how many videos have been published today."""
    today = _today_str()
    async with aiosqlite.connect(settings.db_path) as db:
        async with db.execute(
            "SELECT posts_count FROM daily_stats WHERE date = ?", (today,)
        ) as cursor:
            row = await cursor.fetchone()
    return int(row[0]) if row else 0


async def increment_today_posts_count() -> int:
    """Increment today's published post count and return the updated total."""
    today = _today_str()
    now = _now_iso()
    async with aiosqlite.connect(settings.db_path) as db:
        await db.execute(
            """
            INSERT INTO daily_stats (date, posts_count, updated_at)
            VALUES (?, 1, ?)
            ON CONFLICT(date) DO UPDATE SET
                posts_count = daily_stats.posts_count + 1,
                updated_at = excluded.updated_at
            """,
            (today, now),
        )
        await db.commit()
        async with db.execute(
            "SELECT posts_count FROM daily_stats WHERE date = ?", (today,)
        ) as cursor:
            row = await cursor.fetchone()
    return int(row[0]) if row else 1


async def can_post_today() -> bool:
    """Check whether today's post count is still below MAX_POSTS_PER_DAY."""
    return (await get_today_posts_count()) < settings.max_posts_per_day


async def get_used_story_slugs() -> set[str]:
    """Return all previously generated story slugs to avoid repetition."""
    async with aiosqlite.connect(settings.db_path) as db:
        async with db.execute("SELECT story_slug FROM story_history") as cursor:
            rows = await cursor.fetchall()
    return {str(r[0]) for r in rows}


async def mark_story_used(story_slug: str, title: str, genre: str = "") -> None:
    """Record a story slug so the same story is never generated twice."""
    if not story_slug:
        return
    async with aiosqlite.connect(settings.db_path) as db:
        await db.execute(
            """
            INSERT OR IGNORE INTO story_history (story_slug, title, genre, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (story_slug, title, genre, _now_iso()),
        )
        await db.commit()

