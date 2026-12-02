"""AI planning service powered by google-genai (gemini-2.5-flash) with Structured Output."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import List

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from app.config import settings

logger = logging.getLogger(__name__)


class ProductPlan(BaseModel):
    """Structured output schema returned by Gemini 2.5 Flash."""

    product_name: str = Field(
        description="Tên sản phẩm chuẩn tiếng Việt, ngắn gọn và rõ ràng."
    )
    tiktok_keyword: str = Field(
        description="Từ khóa ngắn (3-5 từ tiếng Việt) dự phòng để tìm sản phẩm trên giỏ hàng TikTok."
    )
    flow_prompt: str = Field(
        description=(
            "English prompt under 40 words describing smooth cinematic camera movement "
            "(pan/orbit, soft studio lighting) while keeping product text and logo undistorted."
        )
    )
    voice_script: str = Field(
        description=(
            "Kịch bản review tiếng Việt tự nhiên, dài 45-60 chữ (~15-18 giây), gồm: "
            "câu Hook gây chú ý -> 2 ưu điểm nổi bật -> lời kêu gọi bấm giỏ hàng màu vàng góc trái."
        )
    )
    tiktok_caption: str = Field(
        description="Caption TikTok dưới 150 ký tự kèm 4-5 hashtag SEO tiếng Việt."
    )


_SYSTEM_PROMPT = (
    "Bạn là chuyên gia sáng tạo video TikTok Affiliate chuyển đổi cao tại Việt Nam. "
    "Hãy quan sát kỹ các hình ảnh sản phẩm và tên gốc được cung cấp để tạo kế hoạch video review.\n"
    "Yêu cầu bắt buộc:\n"
    "1. product_name: Tên sản phẩm chuẩn, dễ hiểu.\n"
    "2. tiktok_keyword: 3-5 từ tiếng Việt chính xác để tìm lại sản phẩm trong giỏ hàng TikTok Shop.\n"
    "3. flow_prompt: Tiếng Anh dưới 40 từ, mô tả chuyển động camera mượt mà (smooth cinematic pan/orbit, "
    "soft studio lighting), giữ nguyên chi tiết sản phẩm, không làm méo chữ hay logo.\n"
    "4. voice_script: Tiếng Việt tự nhiên, gần gũi, đúng 45-60 chữ (~15-18s đọc), cấu trúc: "
    "Hook thu hút -> 2 ưu điểm thực tế -> CTA kêu gọi bấm vào giỏ hàng màu vàng góc trái màn hình. "
    "Không dùng emoji hay markdown trong voice_script.\n"
    "5. tiktok_caption: Dưới 150 ký tự (tính cả hashtag), có 4-5 hashtag SEO phù hợp."
)


def _generate_plan_sync(
    image_paths: List[Path], raw_product_name: str
) -> ProductPlan:
    if not settings.gemini_api_key:
        raise RuntimeError("GEMINI_API_KEY chưa được cấu hình.")

    client = genai.Client(api_key=settings.gemini_api_key)
    contents: List[object] = [
        f"Tên sản phẩm gốc: {raw_product_name or 'Sản phẩm nổi bật'}\n"
        "Hãy phân tích các ảnh dưới đây và trả về đúng schema JSON yêu cầu."
    ]

    for img_path in image_paths[:5]:
        if img_path.exists():
            mime = "image/png" if img_path.suffix.lower() == ".png" else "image/jpeg"
            contents.append(
                types.Part.from_bytes(data=img_path.read_bytes(), mime_type=mime)
            )

    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=contents,
        config=types.GenerateContentConfig(
            system_instruction=_SYSTEM_PROMPT,
            response_mime_type="application/json",
            response_schema=ProductPlan,
            temperature=0.6,
        ),
    )

    if response.parsed is not None and isinstance(response.parsed, ProductPlan):
        plan = response.parsed
    elif response.text:
        plan = ProductPlan.model_validate_json(response.text)
    else:
        raise RuntimeError("Gemini trả về phản hồi rỗng.")

    # Enforce caption hard limit (< 150 chars) as a defensive safeguard
    if len(plan.tiktok_caption) >= 150:
        plan.tiktok_caption = plan.tiktok_caption[:146].rstrip() + "..."
    return plan


async def generate_product_plan(
    image_paths: List[Path], raw_product_name: str
) -> ProductPlan:
    """Run Gemini 2.5 Flash multimodal Structured Output off the event loop."""
    logger.info("Generating AI plan for '%s' (%d images)", raw_product_name, len(image_paths))
    plan = await asyncio.to_thread(_generate_plan_sync, image_paths, raw_product_name)
    logger.info(
        "AI plan ready: name='%s', keyword='%s', voice_words=%d",
        plan.product_name,
        plan.tiktok_keyword,
        len(plan.voice_script.split()),
    )
    return plan

