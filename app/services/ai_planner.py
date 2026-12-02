"""AI planning service using Gemini 2.5 Flash (optional) with a zero-key template fallback."""

from __future__ import annotations

import asyncio
import logging
import random
import re
import unicodedata
from pathlib import Path
from typing import List

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from app.config import settings

logger = logging.getLogger(__name__)


class ProductPlan(BaseModel):
    """Structured output schema returned by Gemini 2.5 Flash or the offline planner."""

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
    "3. flow_prompt: Tiếng Anh dưới 40 từ, mô tả một cô gái trẻ người Việt dễ thương mặc/cầm đúng sản phẩm "
    "trong ảnh tại phòng ngủ decor xinh xắn, cười tươi và nhún nhảy nhẹ nhàng tạo dáng khoe sản phẩm (không nói chuyện), "
    "ánh sáng ấm tự nhiên, giữ nguyên màu sắc và chữ/logo sản phẩm.\n"
    "4. voice_script: Tiếng Việt tự nhiên, gần gũi, đúng 45-60 chữ (~15-18s đọc), cấu trúc: "
    "Hook thu hút -> 2 ưu điểm thực tế -> CTA kêu gọi bấm vào giỏ hàng màu vàng góc trái màn hình. "
    "Không dùng emoji hay markdown trong voice_script.\n"
    "5. tiktok_caption: Dưới 150 ký tự (tính cả hashtag), có 4-5 hashtag SEO phù hợp."
)

_FASHION_KEYWORDS = (
    "váy", "đầm", "quần", "áo", "jean", "jeans", "hoodie", "khoác",
    "giày", "dép", "túi", "mũ", "nón", "kính", "set", "chân váy",
)

_FASHION_FLOW_PROMPTS = [
    (
        "A cute young Vietnamese female KOL wearing the exact outfit from the image in a cozy pastel bedroom, "
        "smiling brightly, playfully swaying and dancing lightly, no talking, warm soft lighting, crisp outfit details."
    ),
    (
        "A stylish young Vietnamese woman wearing the exact outfit from the image in a bright aesthetic bedroom, "
        "cheerfully dancing and doing a cute gentle sway to show the fit, no speech, natural warm light."
    ),
    (
        "A cheerful young Vietnamese girl wearing the exact outfit from the image, bobbing and swaying playfully "
        "in a neat cozy bedroom, smiling at camera, no talking, preserving exact outfit colors and design."
    ),
]

_PRODUCT_FLOW_PROMPTS = [
    (
        "A cute young Vietnamese female KOL holding the exact product from the image in a cozy pastel bedroom, "
        "smiling warmly, playfully swaying and dancing lightly while showing the item, no talking, crisp labels."
    ),
    (
        "A cheerful young Vietnamese girl holding and showcasing the exact product from the image, doing a cute "
        "light TikTok dance sway in a bright aesthetic room, no speech, keeping branding intact."
    ),
]

_FASHION_HOOKS = [
    "Mọi người ơi, mẫu {short_name} này mặc lên xinh xỉu luôn ấy.",
    "Ai đang tìm {short_name} tôn dáng mà dễ phối đồ thì xem hết clip nha.",
]
_FASHION_BENEFITS = [
    "Form dáng cực kỳ chuẩn, chất vải mềm mịn thoáng mát và mặc đi học đi chơi đều sang.",
    "Đường may tỉ mỉ, lên dáng gọn gàng che khuyết điểm tốt mà giá đang ưu đãi rất hời.",
]

_HOOK_TEMPLATES = [
    "Mọi người ơi, em {short_name} này dùng siêu ưng luôn ấy.",
    "Ai đang săn {short_name} chất lượng tốt giá hời thì xem hết clip nhé.",
]
_BENEFIT_TEMPLATES = [
    "Thiết kế gọn đẹp, hoàn thiện chắc chắn và dùng cực kỳ bền bỉ tiết kiệm thời gian mỗi ngày.",
    "Chất liệu dày dặn, dùng tiện lợi hàng ngày mà mức giá hiện tại đang ưu đãi cực kỳ hời.",
]

_CTA_TEMPLATES = [
    "Bấm ngay giỏ hàng màu vàng góc trái màn hình để chốt đơn kẻo hết nha.",
    "Nhấn liền giỏ hàng màu vàng góc trái để xem chi tiết và đặt ngay hôm nay.",
]


def _clean_product_name(raw_name: str) -> str:
    text = re.sub(r"[\[\(【][^\]\)】]{1,40}[\]\)】]", " ", raw_name or "")
    text = re.sub(r"[|•★🔥✅⚡❤️✨]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" -_,.")
    if not text or text.lower() in {"sản phẩm review", "sản phẩm từ liên kết", "sản phẩm từ ảnh telegram"}:
        return "Sản phẩm tiện ích nổi bật"
    return text[:90]


def _to_hashtag(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    ascii_only = "".join(c for c in nfkd if not unicodedata.combining(c))
    ascii_only = ascii_only.replace("đ", "d").replace("Đ", "D")
    slug = re.sub(r"[^a-zA-Z0-9]+", "", ascii_only).lower()
    return f"#{slug}" if slug else ""


def _build_template_plan(raw_product_name: str) -> ProductPlan:
    """Zero-API-key fallback planner generating UGC dance prompt + Vietnamese voiceover."""
    product_name = _clean_product_name(raw_product_name)
    words = product_name.split()
    tiktok_keyword = " ".join(words[:4]) if words else "san pham hot"
    short_name = " ".join(words[:5]).lower() if words else "sản phẩm này"

    lower_name = product_name.lower()
    is_fashion = any(kw in lower_name for kw in _FASHION_KEYWORDS)

    if is_fashion:
        hook = random.choice(_FASHION_HOOKS).format(short_name=short_name)
        benefits = random.choice(_FASHION_BENEFITS)
        flow_prompt = random.choice(_FASHION_FLOW_PROMPTS)
    else:
        hook = random.choice(_HOOK_TEMPLATES).format(short_name=short_name)
        benefits = random.choice(_BENEFIT_TEMPLATES)
        flow_prompt = random.choice(_PRODUCT_FLOW_PROMPTS)

    cta = random.choice(_CTA_TEMPLATES)
    voice_script = f"{hook} {benefits} {cta}"

    cat_tag = _to_hashtag(settings.target_category)
    tags = [t for t in [cat_tag, "#tiktokshop", "#review", "#dealhot", "#xuhuong"] if t]
    unique_tags = list(dict.fromkeys(tags))[:5]
    tags_str = " ".join(unique_tags)

    max_title_len = max(20, 145 - len(tags_str) - 3)
    short_title = product_name[:max_title_len].rstrip()
    tiktok_caption = f"{short_title} - {tags_str}".strip()
    if len(tiktok_caption) >= 150:
        tiktok_caption = tiktok_caption[:146].rstrip() + "..."

    return ProductPlan(
        product_name=product_name,
        tiktok_keyword=tiktok_keyword,
        flow_prompt=flow_prompt,
        voice_script=voice_script,
        tiktok_caption=tiktok_caption,
    )


def _generate_gemini_plan_sync(
    image_paths: List[Path], raw_product_name: str
) -> ProductPlan:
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

    if len(plan.tiktok_caption) >= 150:
        plan.tiktok_caption = plan.tiktok_caption[:146].rstrip() + "..."
    return plan


async def generate_product_plan(
    image_paths: List[Path], raw_product_name: str
) -> ProductPlan:
    """Use Gemini 2.5 Flash if GEMINI_API_KEY is configured; otherwise use offline template planner."""
    if not settings.gemini_api_key:
        logger.info("GEMINI_API_KEY not set; using zero-key template planner for '%s'.", raw_product_name)
        plan = _build_template_plan(raw_product_name)
    else:
        logger.info("Generating Gemini AI plan for '%s' (%d images)", raw_product_name, len(image_paths))
        try:
            plan = await asyncio.to_thread(
                _generate_gemini_plan_sync, image_paths, raw_product_name
            )
        except Exception as exc:
            logger.warning(
                "Gemini planner failed (%s); falling back to zero-key template planner.", exc
            )
            plan = _build_template_plan(raw_product_name)

    logger.info(
        "Plan ready: name='%s', keyword='%s', voice_words=%d",
        plan.product_name,
        plan.tiktok_keyword,
        len(plan.voice_script.split()),
    )
    return plan
