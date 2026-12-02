"""Decode Base64 session secrets on startup and support hot updates from Telegram."""

from __future__ import annotations

import base64
import json
import logging
from pathlib import Path
from typing import Tuple

from app.config import settings

logger = logging.getLogger(__name__)


def _decode_b64_to_json_file(b64_value: str, target_path: Path, label: str) -> bool:
    """Decode a Base64-encoded storage_state JSON string and write it to target_path."""
    if not b64_value:
        logger.warning("%s Base64 secret is empty; skipping initial write.", label)
        return False

    try:
        # Strip whitespace/newlines in case the secret was pasted with wrapping
        cleaned = "".join(b64_value.split())
        raw_bytes = base64.b64decode(cleaned)
        parsed = json.loads(raw_bytes.decode("utf-8"))
        if not isinstance(parsed, dict) or ("cookies" not in parsed and "origins" not in parsed):
            logger.error("%s decoded JSON does not look like a Playwright storage_state.", label)
            return False

        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_text(
            json.dumps(parsed, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        logger.info("Decoded %s session to %s", label, target_path)
        return True
    except Exception as exc:
        logger.exception("Failed to decode %s Base64 session: %s", label, exc)
        return False


def init_sessions_from_env() -> Tuple[bool, bool]:
    """Initialize /tmp/sessions/google_flow.json and tiktok.json from Secrets."""
    settings.ensure_directories()
    flow_ok = _decode_b64_to_json_file(
        settings.google_flow_session_b64,
        settings.google_flow_session_path,
        "GOOGLE_FLOW",
    )
    tiktok_ok = _decode_b64_to_json_file(
        settings.tiktok_session_b64,
        settings.tiktok_session_path,
        "TIKTOK",
    )
    return flow_ok, tiktok_ok


def save_uploaded_session(raw_bytes: bytes, target: str) -> Path:
    """Validate and hot-update a session JSON file from Telegram upload.

    Args:
        raw_bytes: Raw uploaded JSON bytes.
        target: Either 'flow' or 'tiktok'.
    """
    parsed = json.loads(raw_bytes.decode("utf-8"))
    if not isinstance(parsed, dict) or "cookies" not in parsed:
        raise ValueError("File JSON không hợp lệ: thiếu trường 'cookies' của Playwright storage_state.")

    if target == "flow":
        dest = settings.google_flow_session_path
    elif target == "tiktok":
        dest = settings.tiktok_session_path
    else:
        raise ValueError(f"Unsupported session target: {target}")

    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(parsed, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Hot-updated %s session at %s (%d cookies)", target, dest, len(parsed.get("cookies", [])))
    return dest

