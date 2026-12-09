"""CLI runner for the tiktok-horror-storyteller skill."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from datetime import datetime
from pathlib import Path

# Resolve repo root (d:\top) so app.* imports work regardless of CWD
REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.config import PublishMode, settings
from app.database import can_post_today, init_db, mark_story_used
from app.services.flow_worker import generate_story_clips
from app.services.story_planner import generate_story_plan
from app.services.tiktok_uploader import upload_to_tiktok
from app.services.video_editor import assemble_story_video
from app.utils.session_manager import init_sessions_from_env

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
)
logger = logging.getLogger("run_story")


async def _run(args: argparse.Namespace) -> int:
    settings.ensure_directories()
    init_sessions_from_env()
    await init_db()

    plan = await generate_story_plan(topic_hint=args.topic or "")
    print("=== STORY PLAN ===")
    print(f"Slug   : {plan.story_slug}")
    print(f"Title  : {plan.title}")
    print(f"Genre    : {plan.genre}")
    print(f"Character: {plan.character_bible or '(auto)'}")
    print(f"Caption  : {plan.tiktok_caption}")
    print("Prompts:")
    for idx, prompt in enumerate(plan.scene_prompts, start=1):
        print(f"  [{idx}] {prompt}")
    print(f"Script ({len(plan.voice_script.split())} words):\n{plan.voice_script}\n")

    if args.dry_run:
        logger.info("Dry-run completed; skipping Google Flow, FFmpeg, and TikTok upload.")
        return 0

    work_dir = (
        Path(args.output_dir)
        if args.output_dir
        else settings.jobs_dir / f"cli_story_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    )
    work_dir.mkdir(parents=True, exist_ok=True)

    logger.info("Step 1/3: Generating continuous story scene clips on Google Flow...")
    clip_paths = await generate_story_clips(
        plan.scene_prompts,
        work_dir,
        character_bible=plan.character_bible,
    )

    logger.info("Step 2/3: Generating deep horror narration & rendering 1080x1920 video...")
    final_video = await assemble_story_video(
        clip_paths, plan.voice_script, work_dir, title=plan.title
    )
    await mark_story_used(plan.story_slug, plan.title, plan.genre)
    print(f"Final video ready: {final_video}")

    if args.no_upload:
        logger.info("--no-upload specified; skipping TikTok Studio upload.")
        return 0

    mode = PublishMode(args.mode)
    if mode == PublishMode.AUTO_POST and not await can_post_today():
        logger.warning(
            "Daily limit %d reached; downgrading mode from AUTO_POST to AUTO_DRAFT.",
            settings.max_posts_per_day,
        )
        mode = PublishMode.AUTO_DRAFT

    logger.info("Step 3/3: Uploading to TikTok Studio (mode=%s, no cart)...", mode.value)
    result = await upload_to_tiktok(
        video_path=final_video,
        caption=plan.tiktok_caption,
        product_id="",
        keyword=plan.genre,
        publish_mode=mode,
        work_dir=work_dir,
        require_cart=False,
    )
    print(f"Upload result [{result.status}]: {result.message}")
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run a single @hlkinhdi-style horror storytelling TikTok video job."
    )
    parser.add_argument(
        "--topic",
        type=str,
        default="",
        help="Optional topic or title hint (default: pick unused horror story automatically).",
    )
    parser.add_argument(
        "--mode",
        type=str,
        choices=[PublishMode.AUTO_DRAFT.value, PublishMode.AUTO_POST.value],
        default=PublishMode.AUTO_DRAFT.value,
        help="Publish mode on TikTok Studio (default: AUTO_DRAFT).",
    )
    parser.add_argument(
        "--no-upload",
        action="store_true",
        help="Generate clips and final.mp4 locally without uploading to TikTok Studio.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Only generate and print the StoryPlan script/prompts (no browser/FFmpeg).",
    )
    parser.add_argument(
        "--output-dir",
        type=str,
        default="",
        help="Custom output directory for generated assets.",
    )
    return parser.parse_args()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_run(parse_args())))

