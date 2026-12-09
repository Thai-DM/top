# Quy chuẩn Kịch bản & Prompt Hình ảnh (`@hlkinhdi` Style)

## 1. Công thức Kịch bản 4 Hồi (130–185 từ tiếng Việt, ~40–50 giây)

1. **Hồi 1 — Hook gây tò mò (0–3s, 12–18 từ):**
   - Đặt câu hỏi ngược hoặc lời cảnh báo trực diện.
   - Ví dụ: *"Bạn có biết vì sao người xưa dặn tuyệt đối không soi gương lúc ba giờ sáng?"*
2. **Hồi 2 — Dẫn truyện tạo không khí (3–22s, 45–65 từ):**
   - Kể theo ngôi thứ nhất hoặc giọng kể truyền thuyết, nhấn vào chi tiết đời thường quen thuộc (ngõ vắng, tiếng bước chân, chiếc gương, cái giếng làng, dị bản cổ tích).
3. **Hồi 3 — Điểm rùng rợn / Cú bẻ lái (22–38s, 45–60 từ):**
   - Đẩy cao trào bằng sự lệch pha bất thường (bóng trong gương không nhúc nhích, tin nhắn từ tầng không tồn tại, tiếng gõ dưới đáy giếng).
4. **Hồi 4 — Kết mở ám ảnh + CTA (38–48s, 20–30 từ):**
   - Không giải thích hết, kết bằng câu khiến người xem rùng mình kiểm tra xung quanh, kèm lời kêu gọi follow tự nhiên.

---

## 2. Nhóm Chủ đề Trọng tâm (2 video/ngày luân phiên)

- **Sáng (`09:00` + jitter):** Truyền thuyết đô thị / Quy tắc kỳ lạ (*Luật ngầm thang máy*, *Hành lang chung cư tầng 13*, *Bóng dưới gầm giường*).
- **Tối (`19:00` + jitter):** Dị bản cổ tích / Tâm linh dân gian (*Dị bản Tấm Cám*, *Dị bản Cây Khế*, *Chiếc giếng sau miếu cổ*, *Tiếng rao đêm ngõ cụt*).

---

## 3. Quy tắc Prompt Google Flow (Veo 3.1 - Fast, An toàn Chính sách)

Google Flow từ chối prompt chứa từ khóa máu me, bạo lực hoặc thương tích trực diện (`blood`, `gore`, `corpse`, `murder`, `stab`, `knife`). Thay vào đó, luôn dùng **từ vựng điện ảnh tâm lý & ánh sáng tối**:

- **Cảnh 1 (Mở đầu thiết lập bối cảnh):**
  > `Dark atmospheric vertical horror cinema shot, slow creeping dolly into a misty moonlit Vietnamese village alley with a flickering warm oil lantern, deep shadows, analog film grain, 9:16 portrait.`
- **Cảnh 2 (Cao trào bí ẩn):**
  > `Eerie dimly lit vintage wooden room at 3 AM, antique mirror softly reflecting a faint motionless dark silhouette behind thin fog, cold blue rim light, slow zoom in, suspenseful mood, 9:16 portrait.`

Luôn giữ prompt dưới 40–45 từ tiếng Anh, mô tả chuyển động camera chậm (`slow creeping dolly`, `slow pan`, `gentle push-in`), ánh sáng tương phản mạnh (`cold blue moonlight`, `flickering candle`, `deep shadows`).

---

## 4. Thông số Hậu kỳ FFmpeg & Âm thanh

- **Giọng đọc:** `edge-tts` với `vi-VN-NamMinhNeural`, `rate="+0%"`, `pitch="-8Hz"`.
- **Nhạc nền (BGM):** Chọn ngẫu nhiên file trong `assets/bgm/` (`volume=0.14`) hoặc tự sinh dark low-frequency drone bằng `aevalsrc`.
- **Màu sắc:** `eq=contrast=1.12:brightness=-0.05:saturation=0.72,vignette=PI/4`.
- **Phụ đề SRT:** Căn giữa (`Alignment=2`), `FontName=Noto Sans`, `MarginV=42` (tương đương cách đáy ~280px trên khung 1080x1920, tránh vùng chữ & nút TikTok).
- **Sạch metadata:** Luôn gắn `-map_metadata -1`.

