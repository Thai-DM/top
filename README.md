---
title: TikTok Affiliate Zero-Touch
emoji: 🎬
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 7860
pinned: false
---

# TikTok Affiliate Zero-Touch 24/7 (Hugging Face Spaces + Telegram Bot)

Hệ thống tự động hóa **100% (Zero-Touch)** cho TikTok Affiliate chạy 24/7 trên **Hugging Face Spaces (Docker SDK - Free Tier)**, giám sát và điều khiển từ xa hoàn toàn qua **Telegram Bot**.

## Kiến trúc hệ thống

- **FastAPI (`0.0.0.0:7860`)**: Quản lý vòng đời chạy song song Telegram Bot (`aiogram` v3), `APScheduler`, và Background `PipelineWorker`.
  - `GET /`: Trang trạng thái hệ thống (trạng thái bot, chế độ đăng, số video hôm nay, danh sách job gần đây).
  - `GET /health`: Trả về `{"status": "ok"}` để ping giữ Space luôn thức.
- **Discovery & Scraper (`app/services/image_scraper.py`)**: Tự động quét Sàn sản phẩm TikTok Shop Affiliate theo `TARGET_CATEGORY` (ưu tiên đánh giá `>= 4.7`, hoa hồng cao, bỏ qua trùng lặp qua SQLite `processed_products`), hoặc tải ảnh từ link TikTok Shop/Shopee/Instagram gửi qua Telegram (lọc ảnh `< 400x400px`).
- **AI Planner (`app/services/ai_planner.py`)**: Dùng `gemini-2.5-flash` (Structured Output) phân tích ảnh + tên sản phẩm để sinh `product_name`, `tiktok_keyword`, `flow_prompt`, `voice_script` (45–60 chữ), và `tiktok_caption` (<150 ký tự).
- **Google Flow Worker (`app/services/flow_worker.py`)**: Tự động mở `FLOW_PROJECT_URL`, upload Hero Image, chọn **Veo 3.1 - Fast**, tạo clip chuyển động camera mượt (`hero.mp4`, polling 10s, timeout 180s, retry 2 lần).
- **Video Editor (`app/services/video_editor.py`)**: Tạo giọng đọc `vi-VN-HoaiMyNeural` (`+10%`) + phụ đề `.srt` bằng `edge-tts`, sau đó dùng `ffmpeg` dựng video dọc `1080x1920` (30fps) kết hợp `hero.mp4` + Ken Burns ảnh phụ + burn-in phụ đề tiếng Việt (né giỏ hàng/caption >= 250px) và xóa toàn bộ metadata.
- **TikTok Uploader (`app/services/tiktok_uploader.py`)**: Tự upload `final.mp4`, điền caption, bấm **Thêm liên kết -> Sản phẩm** tìm ưu tiên bằng `product_id` (dự phòng `tiktok_keyword`).
  - **Quy tắc an toàn sống còn**: Nếu không gắn được sản phẩm vào giỏ hàng -> **TUYỆT ĐỐI KHÔNG BẤM ĐĂNG**, ép chuyển sang **Lưu bản nháp** và gửi ảnh chụp cảnh báo về Telegram.

---

## Hướng dẫn Deploy lên Hugging Face Spaces

### Bước 1: Xuất Cookie/Session 1 lần trên Windows Local
Cài Playwright trên máy Windows của bạn rồi chạy script đăng nhập:

```bash
pip install playwright
playwright install chromium
python tools/login_once.py
```

Script sẽ mở trình duyệt để bạn đăng nhập **Google Flow** và **TikTok Studio**, sau đó tự xuất ra thư mục `sessions_export/`:
- `google_flow.json` & `google_flow_b64.txt`
- `tiktok.json` & `tiktok_b64.txt`

### Bước 2: Tạo Hugging Face Space (Docker SDK)
1. Tạo Space mới trên Hugging Face chọn **SDK: Docker** (Blank) và phần cứng **CPU Basic (Free - 2 vCPU, 16GB RAM)**.
2. Đẩy toàn bộ source code này lên repository của Space.
3. Vào **Settings -> Variables and secrets**, thêm các **Secrets** sau:
   - `TELEGRAM_BOT_TOKEN`: Token bot từ `@BotFather`.
   - `ALLOWED_USER_ID`: Telegram User ID của bạn (lấy từ `@userinfobot`).
   - `GEMINI_API_KEY`: API Key của Google Gemini.
   - `FLOW_PROJECT_URL`: Link dự án Google Flow của bạn (mặc định `https://labs.google/fx/tools/flow`).
   - `GOOGLE_FLOW_SESSION_B64`: Nội dung file `sessions_export/google_flow_b64.txt`.
   - `TIKTOK_SESSION_B64`: Nội dung file `sessions_export/tiktok_b64.txt`.
   - `PROXY_URL` *(tùy chọn)*: Proxy HTTP/SOCKS nếu cần.
4. Thêm các **Variables**:
   - `AUTO_SCAN_ENABLED`: `true`
   - `AUTO_SCAN_HOURS`: `9,19`
   - `TARGET_CATEGORY`: `Gia dụng`
   - `MAX_POSTS_PER_DAY`: `2`
   - `PUBLISH_MODE`: `APPROVAL` (hoặc `AUTO_DRAFT` / `AUTO_POST`)

### Bước 3: Giữ Space chạy 24/7 không ngủ đông
Hugging Face Free Tier sẽ sleep sau 48h không có HTTP traffic. Hãy tạo cron-job miễn phí trên **cron-job.org** hoặc **UptimeRobot** gọi `GET https://<ten-space>.hf.space/health` mỗi 15–30 phút.

---

## Lệnh điều khiển trên Telegram Bot

- **Menu gõ phím nhanh (`0`–`6` hoặc `/menu`)**:
  - `1` (hoặc `1 <chủ đề>`): Tạo ngay 1 video kể truyện kinh dị kiểu `@hlkinhdi`.
  - `2`: Tạo ngay 1 video Affiliate (tự quét sàn TikTok Shop).
  - `3` / `4`: Đổi chế độ lịch tự động sang `STORY` hoặc `AFFILIATE`.
  - `5`: Xem trạng thái bot nhanh.
  - `6` (hoặc `/publish_all`): Đăng hết các video chờ duyệt / nháp còn file trên máy lên TikTok.
  - `0` / `menu`: Mở lại menu kèm nút bấm.
- `/status`: Xem trạng thái bot, chế độ nội dung, chế độ đăng, số video đã đăng hôm nay.
- `/story [chủ đề]`: Dựng ngay 1 video kể truyện kinh dị/tâm linh kiểu `@hlkinhdi`.
- `/content <STORY|AFFILIATE>`: Chuyển nhanh giữa chế độ Kể truyện (không giỏ hàng) và Affiliate.
- `/scan`: Ép chạy ngay 1 luồng tự động theo `CONTENT_MODE` hiện tại.
- `/mode <AUTO_POST|AUTO_DRAFT|APPROVAL>`: Đổi nhanh chế độ đăng.
- `/pause` / `/resume`: Tạm dừng hoặc bật lại lịch tự động.
- `/update_flow` / `/update_tiktok`: Gửi file `.json` mới để cập nhật nóng cookie không cần rebuild Space.
- **Gửi trực tiếp link sản phẩm** hoặc **album 2–5 ảnh** vào chat để tạo video Affiliate theo yêu cầu.

---

## Chế độ Kể Truyện Kinh Dị (`CONTENT_MODE=STORY` - 2 video/ngày)

Khi tài khoản TikTok chưa đủ điều kiện mở TikTok Shop Affiliate, bật `CONTENT_MODE=STORY` để bot tự sản xuất 2 video/ngày lúc `09:00` & `19:00` theo phong cách `@hlkinhdi`:
- **Story Planner (`app/services/story_planner.py`)**: Sinh kịch bản 4 hồi (Hook 3s -> Dẫn truyện -> Điểm rùng rợn -> Kết mở ám ảnh), chống trùng lặp qua SQLite `story_history`.
- **Google Flow Text-to-Video (`app/services/flow_worker.py`)**: Tự tạo 1–2 cảnh quay kinh dị u tối (9:16, không cần ảnh đầu vào, tối ưu né từ khóa bạo lực).
- **Horror Video Editor (`app/services/video_editor.py`)**: Giọng nam trầm `vi-VN-NamMinhNeural` (`pitch=-8Hz`), trộn nhạc nền u tối (`assets/bgm/` hoặc âm nền low-drone tự tạo), color grade tối + vignette, phụ đề SRT tiếng Việt căn trên vùng giao diện TikTok.
- **Antigravity Skill**: Xem [.agents/skills/tiktok-horror-storyteller/SKILL.md](file:///d:/top/.agents/skills/tiktok-horror-storyteller/SKILL.md) hoặc chạy CLI:
  ```bash
  .venv\Scripts\python.exe .agents/skills/tiktok-horror-storyteller/scripts/run_story.py --no-upload
  ```

---

## Hướng dẫn Deploy MIỄN PHÍ 100% không cần thẻ (GitHub Actions + Cloudflare Workers)

Nếu tài khoản Hugging Face của bạn chưa gắn thanh toán để mở Docker Space, bạn có thể dùng combo **GitHub Actions (7GB RAM miễn phí)** + **Cloudflare Workers (Telegram Webhook miễn phí)** với chi phí **0đ, không cần thẻ tín dụng**:

### 1. Tạo GitHub Private Repo & Push code
1. Tạo 1 repository **Private** trên GitHub (miễn phí `2.000 phút/tháng` Actions, thừa đủ chạy ~2 video/ngày).
2. Push toàn bộ thư mục `d:\top` lên repo (`.gitignore` đã tự chặn `sessions_export/`).

### 2. Tạo GitHub Personal Access Token (`GH_PAT`)
1. Vào **GitHub -> Settings -> Developer settings -> Personal access tokens -> Fine-grained tokens**.
2. Chọn **Only select repositories** -> chọn repo của bạn.
3. Cấp quyền **Repository permissions**:
   - **Actions**: Read and write
   - **Secrets**: Read and write
   - **Variables**: Read and write
   - **Contents**: Read and write
4. Copy token vừa tạo (`github_pat_...`).

### 3. Thêm Secrets & Variables trên GitHub Repo
Vào repo -> **Settings -> Secrets and variables -> Actions**:
- **Secrets**:
  - `TELEGRAM_BOT_TOKEN`, `ALLOWED_USER_ID`, `FLOW_PROJECT_URL`
  - `GEMINI_API_KEY` *(tùy chọn — bỏ trống sẽ tự dùng bộ sinh kịch bản tiếng Việt nội bộ không cần key)*
  - `GOOGLE_FLOW_SESSION_B64`, `TIKTOK_SESSION_B64`
  - `GH_PAT`: Token tạo ở bước 2 (giúp `/update_flow` & `/update_tiktok` ghi ngược session mới vào GitHub Secrets).
  - `PROXY_URL` *(tùy chọn)*
- **Variables**:
  - `AUTO_SCAN_ENABLED` = `true`
  - `TARGET_CATEGORY` = `Gia dụng`
  - `MAX_POSTS_PER_DAY` = `2`
  - `PUBLISH_MODE` = `APPROVAL`

### 4. Deploy Cloudflare Worker làm Telegram Webhook
1. Đăng nhập `dash.cloudflare.com` -> **Workers & Pages -> Create -> Create Worker** -> dán toàn bộ code trong [worker.js](file:///d:/top/cloudflare/worker.js) và bấm **Deploy**.
2. (Tùy chọn) Tạo 1 **KV Namespace** tên `BOT_KV` và gắn vào **Settings -> Bindings** của Worker để gom album 2–5 ảnh mượt hơn.
3. Vào **Settings -> Variables and Secrets** của Worker, thêm:
   - `TELEGRAM_BOT_TOKEN`
   - `ALLOWED_USER_ID`
   - `TELEGRAM_WEBHOOK_SECRET`: Chuỗi bí mật bất kỳ tự đặt (VD: `my_secret_2026`).
   - `GH_PAT`: Token GitHub ở bước 2.
   - `GITHUB_REPO`: `<username>/<ten-repo>` (VD: `sonhuynmin/tiktok-affiliate`).
   - `GITHUB_WORKFLOW_FILE`: `pipeline.yml`
   - `GITHUB_REF`: `main`
4. Mở trình duyệt truy cập 1 lần:
   `https://<ten-worker>.<subdomain>.workers.dev/setup-webhook?secret=<TELEGRAM_WEBHOOK_SECRET>`
   Khi thấy `"ok": true` là xong! Từ giờ lịch `09:00` & `19:00` (giờ VN) sẽ tự chạy trên GitHub Actions, và mọi lệnh Telegram (`/scan`, `/mode`, `/pause`, `/resume`, gửi link, duyệt nút bấm) đều phản hồi tức thì qua Cloudflare Worker.

