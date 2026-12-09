---
name: tiktok-horror-storyteller
description: Tự động sản xuất và đăng tải 2 video TikTok kể truyện kinh dị, dị bản cổ tích và truyền thuyết đô thị mỗi ngày theo phong cách @hlkinhdi (Holo - Kinh Dị) bằng Google Flow (Veo 3.1 Fast), Edge-TTS giọng nam trầm, FFmpeg và TikTok Studio không cần giỏ hàng Affiliate. Dùng skill này khi cần tạo video kể chuyện ma/kinh dị hàng ngày, lên lịch đăng 2 video/ngày, hoặc chạy/gỡ lỗi pipeline CONTENT_MODE=STORY.
---

# TikTok Horror Storyteller (`@hlkinhdi` Style - 2 Videos/Day)

Skill này tự động hóa trọn gói quy trình sản xuất **2 video kể chuyện kinh dị/tâm linh/dị bản cổ tích mỗi ngày** (khung `09:00` và `19:00`, jitter 5–25 phút, khóa trần `MAX_POSTS_PER_DAY=2`) cho tài khoản TikTok thường không dùng giỏ hàng Affiliate.

## Kiến trúc & Quy trình 4 bước

1. **Tự tìm kiếm chủ đề, sinh kịch bản & Prompt không trùng lặp** ([story_planner.py](../../../app/services/story_planner.py))
   - Tự động tìm kiếm truyền thuyết đô thị, chuyện ma dân gian và bí ẩn thực tế trên web (Wikipedia tiếng Việt API — không cần API key, không dính CAPTCHA), kết hợp Gemini 2.5 Flash (nếu có `GEMINI_API_KEY`) hoặc kho truyện nội bộ dự phòng, đối chiếu bảng SQLite `story_history` (`story_slug`) để không bao giờ lặp lại truyện đã làm.
   - Cấu trúc 6 hồi chuẩn `@hlkinhdi` (62–72 giây, có kết trọn vẹn): Xem chi tiết công thức viết kịch bản và phong cách vẽ 2D cartoon trong [story_prompts.md](references/story_prompts.md).
2. **Tạo 6 cảnh hoạt hình 2D nối tiếp bằng Google Flow** ([flow_worker.py](../../../app/services/flow_worker.py))
   - Gọi `generate_story_clips()` trong **1 phiên chat duy nhất** (`STORY_FLOW_CLIPS=6`, khung 9:16, giữ đồng nhất tạo hình nhân vật 2D Chibi-horror qua `character_bible`, yêu cầu `12-second` với `Omni 1.2 Flash` hoặc model mặc định trên tài khoản).
3. **Lồng tiếng nam trầm, BGM & Dựng video FFmpeg** ([video_editor.py](../../../app/services/video_editor.py))
   - Gọi `assemble_story_video()`: tạo voice `edge-tts` giọng `vi-VN-NamMinhNeural` (`rate=+4%`, `pitch=-5Hz`) và phụ đề `subtitles.ass` (`1080x1920`, kèm Title Card mở đầu 3s).
   - Nối 6 cảnh đúng thứ tự 1→6 (không lặp cảnh), thêm vignette đáy tối cho nổi chữ trắng, trộn nhạc nền từ `assets/bgm/` (hoặc dark ambient low-drone tự sinh bằng `aevalsrc`), xóa metadata (`-map_metadata -1`).
4. **Xuất bản lên TikTok Studio** ([tiktok_uploader.py](../../../app/services/tiktok_uploader.py))
   - Gọi `upload_to_tiktok(..., require_cart=False)` để bỏ qua bước gắn giỏ hàng Affiliate, hỗ trợ `APPROVAL` (duyệt qua Telegram), `AUTO_DRAFT`, hoặc `AUTO_POST`.

## Cấu hình chạy tự động 2 video/ngày

Đảm bảo `.env` có các biến sau:

```env
CONTENT_MODE=STORY
STORY_GENRE=Dị bản cổ tích, Truyền thuyết đô thị, Tâm linh
STORY_FLOW_CLIPS=6
STORY_VOICE=vi-VN-NamMinhNeural
STORY_VOICE_PITCH=-5Hz
AUTO_SCAN_ENABLED=true
AUTO_SCAN_HOURS=8,11,14,17,20,22
MAX_POSTS_PER_DAY=6
PUBLISH_MODE=APPROVAL
```

- Lệnh điều khiển qua Telegram Bot:
  - `/story [chủ đề]` — Tạo ngay 1 video kể truyện (bỏ trống chủ đề để tự chọn truyện chưa trùng).
  - `/scan` — Chạy ngay luồng tự động theo `CONTENT_MODE` hiện tại.
  - `/content STORY` | `/content AFFILIATE` — Chuyển đổi qua lại giữa kênh Kể truyện và Affiliate.
  - `/status` — Kiểm tra số bài đã đăng hôm nay (`0/2` -> `2/2`).

## Chạy nhanh qua Script CLI

Xem script thực thi [scripts/run_story.py](scripts/run_story.py):

- **Kiểm tra sinh kịch bản nhanh (không mở trình duyệt):**
  ```powershell
  d:\top\.venv\Scripts\python.exe .agents\skills\tiktok-horror-storyteller\scripts\run_story.py --dry-run
  ```
- **Chạy đầy đủ Google Flow + FFmpeg nhưng không upload TikTok (lưu file để xem trước):**
  ```powershell
  d:\top\.venv\Scripts\python.exe .agents\skills\tiktok-horror-storyteller\scripts\run_story.py --no-upload --topic "Dị bản Tấm Cám lúc nửa đêm"
  ```
- **Chạy đầy đủ & lưu nháp (hoặc đăng) lên TikTok Studio:**
  ```powershell
  d:\top\.venv\Scripts\python.exe .agents\skills\tiktok-horror-storyteller\scripts\run_story.py --mode AUTO_DRAFT
  ```

## Lưu ý vận hành

- Có thể thả thêm các file nhạc nền không bản quyền `.mp3`/`.wav` phong cách dark ambient/piano u tối vào thư mục `assets/bgm/` để hệ thống chọn ngẫu nhiên thay cho âm nền low-drone mặc định.
- Nếu Google Flow báo lỗi vi phạm chính sách (`violates our policies`), kiểm tra lại prompt tiếng Anh không chứa từ bạo lực/máu me trực diện theo hướng dẫn tại [references/story_prompts.md](references/story_prompts.md).

