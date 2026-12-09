"""Configuration and runtime state management for TikTok Affiliate Automation."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import List, Optional

from dotenv import load_dotenv

load_dotenv()


class PublishMode(str, Enum):
    """Supported publishing workflows for generated TikTok videos."""

    AUTO_POST = "AUTO_POST"
    AUTO_DRAFT = "AUTO_DRAFT"
    APPROVAL = "APPROVAL"


class ContentMode(str, Enum):
    """Primary content pipeline mode: affiliate review or horror storytelling."""

    AFFILIATE = "AFFILIATE"
    STORY = "STORY"


def _parse_bool(value: Optional[str], default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_int(value: Optional[str], default: int) -> int:
    if not value:
        return default
    try:
        return int(value.strip())
    except ValueError:
        return default


def _parse_hours(value: Optional[str], default: str = "9,19") -> List[int]:
    raw = value or default
    hours: List[int] = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            hour = int(part)
            if 0 <= hour <= 23 and hour not in hours:
                hours.append(hour)
        except ValueError:
            continue
    return sorted(hours) or [9, 19]


def _parse_publish_mode(value: Optional[str]) -> PublishMode:
    raw = (value or PublishMode.APPROVAL.value).strip().upper()
    try:
        return PublishMode(raw)
    except ValueError:
        return PublishMode.APPROVAL


def _parse_content_mode(value: Optional[str]) -> ContentMode:
    raw = (value or ContentMode.AFFILIATE.value).strip().upper()
    try:
        return ContentMode(raw)
    except ValueError:
        return ContentMode.AFFILIATE


@dataclass
class Settings:
    """Application configuration loaded from environment variables."""

    # Telegram
    telegram_bot_token: str = field(
        default_factory=lambda: os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    )
    allowed_user_id: int = field(
        default_factory=lambda: _parse_int(os.getenv("ALLOWED_USER_ID"), 0)
    )

    # AI & Google Flow
    gemini_api_key: str = field(
        default_factory=lambda: os.getenv("GEMINI_API_KEY", "").strip()
    )
    flow_project_url: str = field(
        default_factory=lambda: os.getenv(
            "FLOW_PROJECT_URL", "https://labs.google/fx/tools/flow"
        ).strip()
    )

    # Base64 encoded Playwright storage_state JSONs
    google_flow_session_b64: str = field(
        default_factory=lambda: os.getenv("GOOGLE_FLOW_SESSION_B64", "").strip()
    )
    tiktok_session_b64: str = field(
        default_factory=lambda: os.getenv("TIKTOK_SESSION_B64", "").strip()
    )

    # Optional proxy (e.g., http://user:pass@host:port) and browser overrides
    proxy_url: Optional[str] = field(
        default_factory=lambda: os.getenv("PROXY_URL", "").strip() or None
    )
    browser_headless: bool = field(
        default_factory=lambda: _parse_bool(os.getenv("BROWSER_HEADLESS"), True)
    )
    browser_channel: Optional[str] = field(
        default_factory=lambda: os.getenv("BROWSER_CHANNEL", "").strip() or None
    )
    browser_user_data_dir: Optional[Path] = field(
        default_factory=lambda: (
            Path(os.getenv("BROWSER_USER_DATA_DIR", "").strip())
            if os.getenv("BROWSER_USER_DATA_DIR", "").strip()
            else None
        )
    )

    # Automation & Scheduling
    auto_scan_enabled: bool = field(
        default_factory=lambda: _parse_bool(os.getenv("AUTO_SCAN_ENABLED"), True)
    )
    auto_scan_hours: List[int] = field(
        default_factory=lambda: _parse_hours(os.getenv("AUTO_SCAN_HOURS"), "8,11,14,17,20,22")
    )
    target_category: str = field(
        default_factory=lambda: os.getenv("TARGET_CATEGORY", "Gia dụng").strip()
    )
    max_posts_per_day: int = field(
        default_factory=lambda: max(1, _parse_int(os.getenv("MAX_POSTS_PER_DAY"), 6))
    )
    publish_mode: PublishMode = field(
        default_factory=lambda: _parse_publish_mode(os.getenv("PUBLISH_MODE"))
    )
    content_mode: ContentMode = field(
        default_factory=lambda: _parse_content_mode(os.getenv("CONTENT_MODE"))
    )

    # Storytelling Settings (@hlkinhdi dark horror / folklore style)
    story_genre: str = field(
        default_factory=lambda: os.getenv(
            "STORY_GENRE", "Kinh dị tâm linh & Dị bản cổ tích"
        ).strip()
    )
    story_flow_clips: int = field(
        default_factory=lambda: max(1, min(8, _parse_int(os.getenv("STORY_FLOW_CLIPS"), 6)))
    )
    story_voice: str = field(
        default_factory=lambda: os.getenv("STORY_VOICE", "vi-VN-NamMinhNeural").strip()
    )
    story_voice_pitch: str = field(
        default_factory=lambda: os.getenv("STORY_VOICE_PITCH", "-5Hz").strip()
    )
    assets_bgm_dir: Path = field(
        default_factory=lambda: Path(os.getenv("ASSETS_BGM_DIR", "assets/bgm"))
    )

    # Paths (HF Spaces non-root UID 1000 writable locations)
    data_dir: Path = field(
        default_factory=lambda: Path(os.getenv("DATA_DIR", "/app/data"))
    )
    sessions_dir: Path = field(
        default_factory=lambda: Path(os.getenv("SESSIONS_DIR", "/tmp/sessions"))
    )
    timezone: str = field(
        default_factory=lambda: os.getenv("TZ", "Asia/Ho_Chi_Minh").strip()
    )
    port: int = field(default_factory=lambda: _parse_int(os.getenv("PORT"), 7860))

    @property
    def db_path(self) -> Path:
        return self.data_dir / "jobs.db"

    @property
    def jobs_dir(self) -> Path:
        return self.data_dir / "jobs"

    @property
    def google_flow_session_path(self) -> Path:
        return self.sessions_dir / "google_flow.json"

    @property
    def tiktok_session_path(self) -> Path:
        return self.sessions_dir / "tiktok.json"

    def ensure_directories(self) -> None:
        """Create required runtime directories if they do not exist."""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.sessions_dir.mkdir(parents=True, exist_ok=True)


settings = Settings()

