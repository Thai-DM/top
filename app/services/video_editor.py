"""Voiceover (edge-tts), SRT subtitle generation, and FFmpeg vertical video assembly."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import subprocess
from pathlib import Path
from typing import Dict, List, Tuple

import edge_tts

logger = logging.getLogger(__name__)

TTS_VOICE = "vi-VN-HoaiMyNeural"
TTS_RATE = "+10%"
TARGET_WIDTH = 1080
TARGET_HEIGHT = 1920
TARGET_FPS = 30
HERO_CLIP_MAX_SEC = 5.5


def _format_srt_time(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    hours, rem = divmod(ms_total, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1_000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def _probe_duration(media_path: Path) -> float:
    """Return media duration in seconds using ffprobe."""
    cmd = [
        "ffprobe",
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        str(media_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    data = json.loads(res.stdout)
    return float(data["format"]["duration"])


def _build_srt_from_events(
    events: List[Tuple[float, float, str]],
    fallback_script: str,
    audio_duration: float,
) -> str:
    """Group edge-tts boundary events into readable 4-7 word Vietnamese SRT cues."""
    cues: List[Tuple[float, float, str]] = []

    if events:
        buf_words: List[str] = []
        cue_start = events[0][0]
        cue_end = events[0][1]

        for start, end, text in events:
            clean = text.strip()
            if not clean:
                continue
            if not buf_words:
                cue_start = start
            buf_words.append(clean)
            cue_end = max(end, start + 0.25)

            ends_sentence = clean.endswith((".", "!", "?", ",", ";", ":"))
            if len(buf_words) >= 6 or (ends_sentence and len(buf_words) >= 3):
                cues.append((cue_start, cue_end, " ".join(buf_words)))
                buf_words = []

        if buf_words:
            cues.append((cue_start, cue_end, " ".join(buf_words)))
    else:
        # Proportional fallback if boundary metadata was unavailable
        chunks = [
            c.strip()
            for c in re.split(r"(?<=[,.!?])\s+", fallback_script.strip())
            if c.strip()
        ]
        if not chunks:
            chunks = [fallback_script.strip()]
        total_chars = sum(len(c) for c in chunks) or 1
        cursor = 0.0
        for chunk in chunks:
            dur = (len(chunk) / total_chars) * audio_duration
            cues.append((cursor, min(audio_duration, cursor + dur), chunk))
            cursor += dur

    lines: List[str] = []
    for idx, (start, end, text) in enumerate(cues, start=1):
        lines.append(
            f"{idx}\n{_format_srt_time(start)} --> {_format_srt_time(end)}\n{text}\n"
        )
    return "\n".join(lines)


async def generate_voice_and_srt(
    voice_script: str, work_dir: Path
) -> Tuple[Path, Path, float]:
    """Generate voice.mp3 and subtitles.srt with vi-VN-HoaiMyNeural (+10% speed)."""
    work_dir.mkdir(parents=True, exist_ok=True)
    voice_path = work_dir / "voice.mp3"
    srt_path = work_dir / "subtitles.srt"

    communicate = edge_tts.Communicate(
        text=voice_script.strip(),
        voice=TTS_VOICE,
        rate=TTS_RATE,
        boundary="WordBoundary",
    )

    events: List[Tuple[float, float, str]] = []
    with voice_path.open("wb") as audio_file:
        async for chunk in communicate.stream():
            chunk_type = chunk.get("type")
            if chunk_type == "audio":
                audio_file.write(chunk["data"])
            elif chunk_type in ("WordBoundary", "SentenceBoundary"):
                offset_sec = float(chunk.get("offset", 0)) / 10_000_000.0
                dur_sec = float(chunk.get("duration", 0)) / 10_000_000.0
                text = str(chunk.get("text", "")).strip()
                if text:
                    events.append((offset_sec, offset_sec + dur_sec, text))

    audio_duration = await asyncio.to_thread(_probe_duration, voice_path)
    srt_content = _build_srt_from_events(events, voice_script, audio_duration)
    srt_path.write_text(srt_content, encoding="utf-8")

    logger.info(
        "Generated voice.mp3 (%.2fs) and subtitles.srt (%d bytes)",
        audio_duration,
        len(srt_content.encode("utf-8")),
    )
    return voice_path, srt_path, audio_duration


def _escape_ffmpeg_filter_path(path: Path) -> str:
    """Escape path for FFmpeg subtitles filter syntax."""
    posix = path.resolve().as_posix()
    return posix.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def _render_final_video_sync(
    hero_video_path: Path,
    extra_images: List[Path],
    voice_path: Path,
    srt_path: Path,
    audio_duration: float,
    output_path: Path,
) -> Path:
    hero_raw_dur = _probe_duration(hero_video_path)
    hero_dur = min(hero_raw_dur, HERO_CLIP_MAX_SEC)

    remaining_dur = max(0.0, audio_duration - hero_dur)
    images_to_use = extra_images[:4] if extra_images else []

    if not images_to_use and remaining_dur > 0.2:
        # If no extra images exist, extend hero clip up to audio_duration (looping if needed)
        hero_dur = audio_duration
        remaining_dur = 0.0

    cmd: List[str] = ["ffmpeg", "-y"]
    if hero_dur > hero_raw_dur:
        cmd.extend(["-stream_loop", "-1"])
    cmd.extend(["-t", f"{hero_dur:.3f}", "-i", str(hero_video_path)])

    per_image_dur = (
        remaining_dur / len(images_to_use) if (images_to_use and remaining_dur > 0) else 0.0
    )
    for img_path in images_to_use:
        cmd.extend(["-i", str(img_path)])

    audio_input_idx = 1 + len(images_to_use)
    cmd.extend(["-i", str(voice_path)])

    filter_parts: List[str] = []
    # Normalize hero clip to 1080x1920 30fps, SAR 1:1
    filter_parts.append(
        f"[0:v]scale={TARGET_WIDTH}:{TARGET_HEIGHT}:force_original_aspect_ratio=increase,"
        f"crop={TARGET_WIDTH}:{TARGET_HEIGHT},fps={TARGET_FPS},setsar=1,format=yuv420p[v0]"
    )

    concat_inputs = ["[v0]"]
    for idx, _ in enumerate(images_to_use, start=1):
        frames = max(15, int(round(per_image_dur * TARGET_FPS)))
        # Pre-scale image before zoompan for crisp Ken Burns motion without memory spikes
        zoom_expr = "min(zoom+0.0012,1.12)" if idx % 2 == 1 else "if(lte(zoom,1.0),1.12,max(1.001,zoom-0.0012))"
        filter_parts.append(
            f"[{idx}:v]scale=2160:3840:force_original_aspect_ratio=increase,"
            f"crop=2160:3840,"
            f"zoompan=z='{zoom_expr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
            f"d={frames}:s={TARGET_WIDTH}x{TARGET_HEIGHT}:fps={TARGET_FPS},"
            f"setsar=1,format=yuv420p[v{idx}]"
        )
        concat_inputs.append(f"[v{idx}]")

    if len(concat_inputs) > 1:
        filter_parts.append(
            f"{''.join(concat_inputs)}concat=n={len(concat_inputs)}:v=1:a=0[v_joined]"
        )
        joined_label = "[v_joined]"
    else:
        joined_label = "[v0]"

    # Burn-in Vietnamese subtitles:
    # Note: libass renders .srt files against a 288 virtual PlayResY by default.
    # MarginV=42 -> 42 * (1920 / 288) = 280px from bottom (>= 250px safe margin above TikTok cart/caption).
    escaped_srt = _escape_ffmpeg_filter_path(srt_path)
    sub_style = (
        "FontName=Noto Sans,FontSize=8,Bold=1,"
        "PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
        "BorderStyle=1,Outline=1.5,Shadow=0,Alignment=2,MarginV=42"
    )
    filter_parts.append(
        f"{joined_label}subtitles='{escaped_srt}':charenc=UTF-8:force_style='{sub_style}'[v_final]"
    )

    filter_complex = ";".join(filter_parts)
    cmd.extend(
        [
            "-filter_complex",
            filter_complex,
            "-map",
            "[v_final]",
            "-map",
            f"{audio_input_idx}:a",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "22",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            "-map_metadata",
            "-1",
            "-movflags",
            "+faststart",
            str(output_path),
        ]
    )

    logger.info("Running FFmpeg assembly for %s", output_path)
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        logger.error("FFmpeg stderr:\n%s", proc.stderr)
        raise RuntimeError(f"FFmpeg dựng video thất bại (exit {proc.returncode}): {proc.stderr[-600:]}")
    return output_path


async def assemble_final_video(
    hero_video_path: Path,
    image_paths: List[Path],
    voice_script: str,
    work_dir: Path,
) -> Path:
    """Create voice.mp3, subtitles.srt, and render final.mp4 (1080x1920, 30fps)."""
    voice_path, srt_path, audio_duration = await generate_voice_and_srt(
        voice_script, work_dir
    )
    extra_images = image_paths[1:] if len(image_paths) > 1 else []
    output_path = work_dir / "final.mp4"
    return await asyncio.to_thread(
        _render_final_video_sync,
        hero_video_path,
        extra_images,
        voice_path,
        srt_path,
        audio_duration,
        output_path,
    )

