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

## 3. Quy tắc Prompt Google Flow (`@hlkinhdi` / Holo 2D Cartoon Style)

Dựa theo video tham chiếu `@hlkinhdi`, kênh sử dụng phong cách **hoạt hình 2D nét vẽ tay tối giản (2D flat vector cartoon horror / Chibi-horror dân gian Việt Nam)**:
- Đầu nhân vật tròn to dễ nhận diện, có quầng thâm mắt, viền mực đen mảnh (`clean thin black ink outlines`), bảng màu trầm ấm pha tối, bối cảnh Việt Nam (cổng tre, ngõ đất, nhà ngói ba gian, hành lang cũ).
- Dạng 2D cartoon giữ đồng nhất tạo hình nhân vật rất tốt trên Google Flow (`Omni 1.2 Flash`) khi chạy nối tiếp trong cùng 1 phiên chat và **không bị chặn chính sách máu me/bạo lực**.

---

## 4. Thông số Hậu kỳ FFmpeg & Âm thanh

- **Giọng đọc:** `edge-tts` với `vi-VN-NamMinhNeural`, `rate="+4%"`, `pitch="-5Hz"`.
- **Nhạc nền (BGM):** Chọn ngẫu nhiên file trong `assets/bgm/` (`volume=0.14`) hoặc tự sinh dark low-frequency drone bằng `aevalsrc`.
- **Màu sắc & Vignette đáy:** `eq=contrast=1.08:brightness=-0.02:saturation=0.82`, `vignette=PI/5` kèm lớp tối nhẹ ở đáy khung hình để làm nổi phụ đề.
- **Title Card & Phụ đề ASS (`subtitles.ass`):** `PlayResX=1080`, `PlayResY=1920`, hiện tiêu đề lớn 3 giây đầu (`TitleCard`), phụ đề thoại `Noto Sans` chữ trắng viền đen đặt ở `MarginV=350` (~18% từ đáy, đúng bố cục `@hlkinhdi`).
- **Sạch metadata:** Luôn gắn `-map_metadata -1`.

