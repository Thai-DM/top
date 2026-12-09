"""Horror & dark folklore storytelling planner modeled after @hlkinhdi (Holo - Kinh Dị).

Generates original 40-50s Vietnamese narration scripts (Hook -> Build-up -> Twist -> Outro)
plus policy-safe dark cinematic 9:16 scene prompts for Google Flow.
Works with Gemini 2.5 Flash if GEMINI_API_KEY is set, or with a rich zero-key story bank.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import random
import re
from typing import Dict, List, Optional, Set, Tuple

import httpx
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from app.config import settings
from app.database import get_used_story_slugs

logger = logging.getLogger(__name__)


class StoryPlan(BaseModel):
    """Structured plan for a TikTok dark-storytelling video."""

    story_slug: str = Field(description="Slug ngắn không dấu định danh câu chuyện để tránh trùng.")
    title: str = Field(description="Tiêu đề ngắn gọn, bí ẩn cho câu chuyện.")
    genre: str = Field(description="Thể loại: Dị bản cổ tích / Truyền thuyết đô thị / Tâm linh.")
    voice_script: str = Field(
        description=(
            "Kịch bản kể chuyện kinh dị tiếng Việt 190-230 chữ (~62-72s đọc tự nhiên) kể theo 6 hồi rõ rệt "
            "với nhân vật hành động liên tục, không markdown/emoji, và BẮT BUỘC có cái kết trọn vẹn đóng câu chuyện (không cắt lửng)."
        )
    )
    character_bible: str = Field(
        default="",
        description=(
            "Mô tả ngoại hình cố định bằng tiếng Anh (<35 từ) của các nhân vật chính để giữ đồng nhất xuyên suốt 6 cảnh trên Google Flow."
        ),
    )
    scene_prompts: List[str] = Field(
        description=(
            "Exactly 6 sequential English 2D cartoon horror 9:16 prompts (<38 words each) matching each of the 6 narration beats in order, NO explicit gore."
        )
    )
    tiktok_caption: str = Field(
        description="Caption dưới 150 ký tự kèm 4-5 hashtag kể chuyện kinh dị."
    )


_HOLO_ART_STYLE = (
    "2D flat vector cartoon horror animation in Vietnamese rural folk-comic style, "
    "clean thin black ink outlines, oversized expressive chibi-like round character heads with subtle dark eye circles, "
    "muted earthy desaturated colors, soft dark vignette, NO on-screen text"
)

_STORY_SYSTEM_PROMPT = (
    "Bạn là biên kịch kênh TikTok Holo - Kinh Dị / Holo Bịa Chuyện (@hlkinhdi).\n"
    "Hãy sáng tác 1 câu chuyện kinh dị dài TẦM 62-72 GIÂY kể ở NGÔI THỨ NHẤT ('tôi', 'bà tôi', 'mẹ tôi'...) cực kỳ đời thường nhưng rợn người:\n"
    "1. voice_script: Dài 195-230 chữ, chia làm 6 đoạn mạch lạc nối tiếp nhau: "
    "(1) Mở đầu & quy tắc cấm kỵ -> (2) Bối cảnh nhân vật -> (3) Dấu hiệu lạ xuất hiện -> (4) Nhân vật phá luật & đụng độ thực thể kèm lời thoại -> (5) Sự thật rùng mình sáng hôm sau -> (6) Cái kết hoàn chỉnh khép câu chuyện (TUYỆT ĐỐI KHÔNG cắt cụt hay nói 'xem phần sau'). Không dùng emoji, dấu sao hay markdown.\n"
    "2. character_bible: Mô tả ngoại hình cố định của nhân vật chính và thực thể bí ẩn theo phong cách HOẠT HÌNH 2D CHIBI-HORROR VIỆT NAM bằng tiếng Anh (<35 từ).\n"
    "3. scene_prompts: ĐÚNG 6 cảnh tiếng Anh liên tiếp (<38 từ/cảnh) khớp 1-1 với 6 đoạn của voice_script theo phong cách 2D flat vector cartoon horror (clean black ink outlines, muted folk colors), mỗi cảnh nhân vật phải thực hiện đúng hành động đang kể. Không mô tả máu me lộ liễu.\n"
    "4. tiktok_caption: Dưới 150 ký tự, có 4-5 hashtag như #kechuyenkinhdi #holoki #tamlinh #chuyenma #xuhuong."
)


# Curated zero-key library of 14 distinct @hlkinhdi-style Vietnamese horror stories
_CURATED_STORIES: List[Dict[str, object]] = [
    {
        "slug": "di-ban-tam-cam-chiec-khung-cui",
        "title": "Dị bản Tấm Cám: Tiếng khung cửi nửa đêm",
        "genre": "Dị bản cổ tích",
        "character_bible": "A round-headed 2D cartoon palace guard in dark tunic holding an oil lamp, and a pale 2D cartoon woman in brown rustic tunic with long black hair at an antique loom",
        "script": (
            "Bạn nghĩ truyện Tấm Cám kết thúc bằng hạnh phúc? Dị bản truyền miệng cổ xưa lại kể một cái kết lạnh người hơn rất nhiều. "
            "Tôi từng nghe ông nội kể lại câu chuyện về gian nhà kho khóa kín cuối hoàng cung cũ mà không một ai dám bén mảng tới sau giờ Tý. "
            "Sau ngày Cám biến mất không rõ tung tích, đám người hầu đi trực đêm thường nghe tiếng khung cửi kẽo kẹt vang lên đều đặn mỗi canh ba. "
            "Ai liều mình nhìn qua khe gỗ cũng thấy một bóng áo nâu ngồi quay lưng, miệt mài dệt từng sợi tơ trắng muốt dưới ánh đèn dầu leo lét. "
            "Điều kỳ lạ là những tấm lụa dệt xong luôn ẩm lạnh mùi bùn ao, sờ vào thấy trơn tuột như nước giếng sâu và không bao giờ bám một hạt bụi. "
            "Một đêm trăng khuyết, viên thị vệ trẻ đánh liều hé cửa gỗ bước vào kiểm tra chiếc khung cửi đặt giữa phòng. "
            "Ngay khoảnh khắc ngọn đèn soi tới, bóng áo nâu từ từ dừng tay, ngoái cổ lại với khuôn mặt không có mắt mà chỉ mỉm cười thì thầm: Chị ơi, áo mới của chị dệt xong rồi. "
            "Viên thị vệ hoảng hốt chạy ra gọi người phá khóa, nhưng khi cánh cửa bật mở, cả gian phòng trống rỗng chỉ còn lại một dải lụa trắng vắt ngang khung gỗ."
        ),
        "scenes": [
            "2D cartoon palace guard in dark tunic holding a flickering oil lamp walking down an old misty wooden palace corridor at night, 9:16 vertical",
            "2D cartoon shot outside a locked wooden storehouse door as faint warm light and spooky musical wisps seep through the door crack, 9:16 vertical",
            "Through the half-open wooden door, a 2D cartoon woman in brown rustic tunic sits facing away weaving white silk on a wooden loom, 9:16 vertical",
            "Close 2D cartoon shot of the pale woman in brown tunic slowly turning her head over her shoulder toward the wide-eyed guard in candlelight, 9:16 vertical",
            "The panicked 2D cartoon guard backing out into the dark courtyard dropping his oil lamp as shadows swirl inside the storehouse, 9:16 vertical",
            "Wide 2D cartoon ending shot of the empty open storehouse in pale moonlight with only a long pale white silk ribbon draped across the silent wooden loom, 9:16 vertical",
        ],
    },
    {
        "slug": "truyen-thuyet-ba-tam-thuoc-ngo-vang",
        "title": "Bà Tám Thước ở con hẻm cuối làng",
        "genre": "Truyền thuyết đô thị",
        "character_bible": "A round-headed 2D cartoon Vietnamese boy in dark rural clothes, and an unnaturally tall slender 2D cartoon woman in long white dress and wide straw hat",
        "script": (
            "Hồi nhỏ ở quê, bà nội tôi luôn dặn nếu nửa đêm nghe tiếng cười trầm đục trên cao ngang mái nhà thì tuyệt đối đừng ngước lên nhìn. "
            "Con hẻm đất dẫn vào nhà tôi hai bên toàn tường gạch cũ rêu phong, đêm xuống vắng ngắt chẳng có lấy một bóng đèn. "
            "Tương truyền vùng ấy có bóng dáng một người đàn bà cao hơn hai mét rưỡi, mặc áo trắng dài lê thê và đội chiếc nón rộng vành che kín khuôn mặt. "
            "Đêm hôm đó đi học thêm về muộn, tôi nghe tiếng cười khẽ phát ra ngay trên đỉnh tường rào nhưng vẫn ngây thơ ngẩng đầu tìm kiếm giữa màn sương đặc quánh. "
            "Dưới ánh trăng mờ, một bóng hình cao lêu nghêu đứng im lìm sau hàng dâm bụt, gục đầu nhìn thẳng xuống chỗ tôi đang đứng không chớp mắt. "
            "Tôi vắt chân lên cổ chạy thẳng vào buồng đóng chặt cửa sổ, nhưng suốt bảy đêm liền vẫn nghe tiếng bước chân chậm rãi đi vòng quanh vách nhà. "
            "Đến tận sáng ngày thứ tám, sau khi bà tôi thắp hương khấn vái ngoài cổng và treo cành dâu trước cửa sổ, tiếng bước chân ấy mới chịu biến mất vĩnh viễn khỏi con hẻm nhỏ."
        ),
        "scenes": [
            "2D cartoon Vietnamese boy in dark clothes walking home alone down a quiet rural dirt lane flanked by mossy brick walls at dusk, 9:16 vertical",
            "2D cartoon boy pausing nervously mid-lane looking up toward dark tree branches overhanging the wall under pale moonlight, 9:16 vertical",
            "Low angle 2D cartoon shot revealing an unnaturally tall slender woman in long white robe and wide straw hat peeking over the hedge at the frozen boy, 9:16 vertical",
            "2D cartoon boy sprinting back through the bamboo gate shutting it tightly as dark fog rolls down the empty lane behind him, 9:16 vertical",
            "Inside a dim bedroom, the 2D cartoon boy hides under a blanket while a tall white silhouette passes outside the barred wooden window, 9:16 vertical",
            "Morning sunlight in 2D cartoon village courtyard showing an elderly woman tying a green mulberry branch at the bedroom window while the relieved boy watches, 9:16 vertical",
        ],
    },
    {
        "slug": "thang-may-luc-ba-gio-sang",
        "title": "Tầng không tồn tại lúc 3 giờ sáng",
        "genre": "Truyền thuyết đô thị",
        "character_bible": "Minh, a round-headed 2D cartoon young Vietnamese man in dark hoodie with backpack, and a pale 2D cartoon ghostly woman in white coat",
        "script": (
            "Ở khu chung cư cũ tôi mới chuyển tới, bác bảo vệ luôn dán mẩu giấy nhỏ nhắc cư dân đừng đi thang máy một mình sau hai giờ sáng. "
            "Tôi vốn không tin mấy chuyện tâm linh ấy, cho đến tối thứ sáu tuần trước khi tăng ca về tới sảnh lúc gần ba giờ. "
            "Vừa bước vào buồng thang máy chật hẹp và bấm nút tầng chín, ánh đèn tuýp trên trần bỗng chớp tắt liên hồi rồi lướt qua tầng chín không dừng. "
            "Chiếc thang trôi thẳng lên cao và dừng khựng lại ở một tầng không hề có số trên bảng điện tử. "
            "Cánh cửa sắt từ từ trượt mở, để lộ hành lang tối đen dài hun hút cùng bóng một cô gái áo trắng đứng quay lưng ở cuối lối đi. "
            "Tôi cuống cuồng bấm liên tục nút đóng cửa, nhưng từ cuối hành lang vang lên tiếng bước chân chạy dồn dập tiến sát lại ngay trước khi cửa kịp khép kín. "
            "Cuối cùng thang máy cũng tụt xuống sảnh tầng một an toàn, và từ hôm sau tôi thà leo bộ chín tầng cầu thang còn hơn bước vào chiếc thang ấy một lần nữa."
        ),
        "scenes": [
            "Minh, a tired 2D cartoon Vietnamese young man in dark hoodie and backpack entering an old dim apartment lobby at 3am past a notice paper, 9:16 vertical",
            "2D cartoon shot inside the old elevator as Minh taps button 9 under flickering green fluorescent light while the digital floor display glitches, 9:16 vertical",
            "Over-the-shoulder 2D cartoon shot of elevator doors sliding open onto a pitch-dark corridor where a pale woman in white coat stands facing away, 9:16 vertical",
            "Close 2D cartoon shot of wide-eyed sweating Minh frantically pressing the close button as the pale woman silhouette turns and rushes forward in shadow, 9:16 vertical",
            "The metal elevator doors slamming shut just in time while a pale hand shadow strikes the glass window from outside, 9:16 vertical",
            "2D cartoon ending shot of exhausted Minh sitting on the concrete stairs outside at dawn deciding to climb the staircase rather than take the elevator, 9:16 vertical",
        ],
    },
    {
        "slug": "chiec-guong-doi-dien-giuong-ngu",
        "title": "Chiếc gương cũ ở phòng trọ giá rẻ",
        "genre": "Tâm linh",
        "character_bible": "Lan, a round-headed 2D cartoon young Vietnamese woman in beige pajamas inside a dim vintage bedroom with an antique wooden mirror",
        "script": (
            "Người xưa luôn kiêng đặt gương soi thẳng vào giường ngủ, nhưng hồi mới lên thành phố tôi chỉ cười trừ vì nghĩ đó là mê tín. "
            "Thuê được căn phòng trọ rẻ bất ngờ, tôi giữ lại luôn chiếc tủ gỗ cũ có gắn tấm gương lớn đối diện ngay cuối giường. "
            "Ba đêm đầu mọi thứ vẫn yên bình, cho đến đêm thứ tư tôi giật mình tỉnh giấc lúc hai giờ sáng vì cảm giác có ai đang nhìn chằm chằm vào mình. "
            "Trong ánh sáng xanh mờ từ ngoài cửa sổ hắt vào, tôi liếc sang tấm gương và chết lặng khi thấy cái bóng của mình đang ngồi thẳng dậy trên giường. "
            "Cơ thể thật của tôi vẫn đang nằm cứng đờ dưới chăn, còn cái bóng trong gương thì chậm rãi nghiêng đầu rồi giơ ngón tay ra hiệu im lặng. "
            "Tôi nhắm nghiền mắt trùm kín chăn đến tận khi nghe tiếng gà gáy sáng mới dám bật dậy thu dọn hành lý bỏ chạy. "
            "Lúc trả chìa khóa cho bà hàng nước đầu hẻm, tôi mới bàng hoàng hay căn phòng ấy đã bỏ trống suốt hai năm vì ai thuê vào cũng dọn đi ngay sau một tuần."
        ),
        "scenes": [
            "Lan, a 2D cartoon Vietnamese woman in beige pajamas, placing her suitcase inside a cheap dim rental room with an antique mirrored wardrobe facing the wooden bed, 9:16 vertical",
            "2D cartoon shot of Lan sleeping peacefully under a blanket at night while moonlight faintly illuminates the tall wooden mirror opposite her bed, 9:16 vertical",
            "Lan waking up startled in bed looking wide-eyed at the mirror where her own 2D cartoon reflection is already sitting upright staring back, 9:16 vertical",
            "Close 2D cartoon horror shot of the reflection inside the mirror tilting its head sideways and holding one pale finger over its lips in silence, 9:16 vertical",
            "Terrified 2D cartoon Lan hiding completely beneath her bedsheets trembling until warm orange morning light enters the window, 9:16 vertical",
            "2D cartoon ending shot of Lan hurrying down the narrow alley pulling her suitcase at dawn leaving the locked old room behind forever, 9:16 vertical",
        ],
    },
    {
        "slug": "buc-anh-tap-the-thua-mot-nguoi",
        "title": "Bức ảnh kỷ yếu thừa một người đứng cuối",
        "genre": "Truyền thuyết đô thị",
        "character_bible": "Hung, a round-headed 2D cartoon Vietnamese man in dark jacket holding a vintage film photo, and a silent shadowed classmate in old faded school uniform",
        "script": (
            "Mỗi lần xem lại ảnh chụp tập thể cũ, hãy đếm thật kỹ số người trong khung hình trước khi phóng to góc tối phía sau. "
            "Tháng trước lớp cấp ba của tôi quay lại ngôi trường cũ sắp giải tỏa để chụp một tấm ảnh kỷ niệm bằng máy ảnh phim. "
            "Buổi chiều hôm ấy trời mưa lất phất, cả nhóm mười hai đứa chúng tôi đứng xếp hàng ngay ngắn trước dãy hành lang vắng tanh. "
            "Hai ngày sau rửa ảnh xong, tôi chụp lại gửi vào nhóm chat và ai nấy đều sững sờ khi đếm đi đếm lại vẫn ra tới mười ba người. "
            "Ở rìa ngoài cùng bên trái, sát cây cột hành lang tối đen, có một bóng dáng mặc đồng phục cũ kỹ đứng cúi gằm mặt từ lúc nào. "
            "Tôi lạnh sống lưng tìm lại cuốn album cũ của trường cất trong kho và nhận ra ở bức ảnh chụp cách đây hai mươi năm, người đứng ở đúng cái cột ấy cũng mang dáng vẻ giống hệt. "
            "Chiều hôm sau, cả lớp tôi lặng lẽ quay lại cổng trường thắp một nén nhang tạ lỗi rồi xóa vĩnh viễn tấm ảnh đó khỏi điện thoại."
        ),
        "scenes": [
            "2D cartoon shot of Hung holding a vintage film camera in front of 11 smiling classmates lined up along an old rainy school corridor at dusk, 9:16 vertical",
            "2D cartoon scene inside Hung dim bedroom at a wooden desk staring closely at a newly printed group photograph under a desk lamp, 9:16 vertical",
            "Close 2D cartoon zoom onto the printed photo edge showing a 13th shadowed figure in faded old school uniform standing beside the dark pillar, 9:16 vertical",
            "2D cartoon shot of Hung frantically opening a dusty school archive album comparing an old 20-year-old photo showing the exact same shadowed figure by the pillar, 9:16 vertical",
            "Dramatic 2D cartoon scene of the dark empty school corridor at night where the faint ghostly student silhouette stands motionless against the pillar in rain, 9:16 vertical",
            "2D cartoon ending shot of Hung and two friends lighting incense quietly at the old school gate at twilight before walking away together, 9:16 vertical",
        ],
    },
    {
        "slug": "chuyen-xe-buyt-cuoi-dem-mua",
        "title": "Chuyến xe buýt cuối cùng không có điểm dừng",
        "genre": "Truyền thuyết đô thị",
        "character_bible": "Nam, a round-headed 2D cartoon young Vietnamese man in wet black jacket, silent pale bus passengers, and a shadowed bus driver in a cap",
        "script": (
            "Đừng bao giờ lên chuyến xe buýt cuối ngày nếu thấy biển số tuyến bị mờ và khoang xe bên trong tối đen không bật đèn trần. "
            "Khoảng mười một giờ rưỡi một đêm mưa tầm tã, tôi vội vã bước lên chiếc xe buýt cũ vừa trờ tới trạm vắng ngoại ô. "
            "Trên xe chỉ có lác đác vài hành khách ngồi im lặng quay mặt ra cửa kính, không một ai cầm điện thoại hay lên tiếng nói chuyện. "
            "Bác tài xế đội chiếc mũ lưỡi trai sụp kín mắt, cứ thế cho xe lao qua hết trạm quen thuộc này đến trạm khác mà không hề dừng lại. "
            "Tôi bước lên phía trước định hỏi đường, bỗng chết đứng khi nhìn vào gương chiếu hậu chỉ thấy khoảng ghế lái trống trơn không có hình phản chiếu. "
            "Ngay lúc đó, người phụ nữ ngồi hàng ghế đầu khẽ quay lại thì thầm: Cậu ngồi xuống đi, xe sắp chạy qua đường hầm cũ rồi. "
            "Khi xe vừa lách ra khỏi cửa hầm và giảm tốc ở đầu cầu, tôi liều mình bấm nút mở cửa khẩn cấp nhảy xuống vỉa hè rồi nhìn chiếc xe lao biến mất trong màn mưa."
        ),
        "scenes": [
            "2D cartoon Nam in wet black jacket waiting alone under a dim rain-drenched bus shelter as an old dark unlit vintage bus arrives in fog, 9:16 vertical",
            "2D cartoon shot inside the dimly lit bus aisle as Nam walks past pale motionless passengers staring blankly out rain-streaked windows, 9:16 vertical",
            "Over-the-shoulder 2D cartoon shot of Nam looking at the driver rearview mirror revealing an empty reflected driver seat while a capped shadow steers, 9:16 vertical",
            "Close 2D cartoon horror shot of a pale ghostly woman passenger turning her head slowly toward wide-eyed Nam whispering a warning, 9:16 vertical",
            "The vintage 2D cartoon bus speeding toward a dark misty highway tunnel while panicked Nam pulls the emergency door lever near the front steps, 9:16 vertical",
            "2D cartoon ending shot of soaked Nam sitting on the rainy curb beside the road watching red taillights of the ghostly bus vanish into thick mist, 9:16 vertical",
        ],
    },
    {
        "slug": "tieng-go-cua-tang-bon",
        "title": "Tiếng gõ cửa ba nhịp mỗi 1 giờ sáng",
        "genre": "Tâm linh",
        "character_bible": "Khoa, a round-headed 2D cartoon young Vietnamese man in simple dark shirt inside an old apartment, and a tall shadowed figure in the dim corridor",
        "script": (
            "Nếu ở nhà một mình mà nghe tiếng gõ cửa ba nhịp chậm rãi lúc một giờ sáng, hãy nhìn qua mắt thần trước khi chạm vào tay nắm. "
            "Tháng trước mới chuyển vào căn hộ tầng bốn khu tập thể cũ, tôi thấy căn đối diện luôn khóa trái cửa và dán một mảnh giấy đỏ nhỏ trên khung gỗ. "
            "Đêm thứ hai ở một mình, tiếng gõ cộc cộc cộc vang lên đều đặn ngay ngoài cửa chính đúng một giờ lẻ năm phút. "
            "Tôi rón rén kiễng chân nhìn qua lỗ mắt thần bằng đồng thì thấy hành lang tối om không một bóng người, chỉ có bóng đèn tự bật rồi tắt ngấm. "
            "Vừa quay lưng định bước vào phòng ngủ, tiếng gõ lại vang lên dồn dập hơn ngay sát tấm gỗ kèm tiếng thở khẽ từ khe cửa dưới sàn. "
            "Sáng hôm sau đem chuyện kể với bác tổ trưởng dân phố, tôi mới bàng hoàng biết căn hộ đối diện từng bị niêm phong suốt mười năm. "
            "Tối hôm đó tôi gói đồ chuyển sang phòng khác ngay lập tức, để lại dãy hành lang tầng bốn chìm trong im lặng như chưa từng có người ở."
        ),
        "scenes": [
            "2D cartoon Khoa in dark shirt walking down a dim old apartment hallway carrying boxes glancing at an opposite locked wooden door with a red paper charm, 9:16 vertical",
            "Inside his dark bedroom at 1am, 2D cartoon Khoa wakes up startled holding his breath as three knocks echo from the front door, 9:16 vertical",
            "2D cartoon Khoa tiptoeing barefoot across the dark living room toward the closed wooden front door under pale moonlight, 9:16 vertical",
            "Close 2D cartoon shot of Khoa pressing one eye nervously to the brass door peephole seeing only a dark flickering hallway and fleeting shadow, 9:16 vertical",
            "Wide-eyed 2D cartoon Khoa freezing by the door as dark wispy shadows creep under the door gap along the floor, 9:16 vertical",
            "2D cartoon ending shot in daylight showing Khoa dragging his luggage down the stairwell past the sealed apartment door with red paper charm, 9:16 vertical",
        ],
    },
    {
        "slug": "cay-da-dau-lang-khong-bong",
        "title": "Cây đa cổ thụ không bao giờ có bóng vào đêm trăng",
        "genre": "Tâm linh",
        "character_bible": "A round-headed 2D cartoon Vietnamese photographer in dark utility jacket with camera tripod, and translucent ghostly villagers beneath a giant banyan tree",
        "script": (
            "Người già ở vùng quê Bắc Bộ luôn dặn con cháu tuyệt đối không được trú mưa dưới gốc đa cổ thụ sau khi mặt trời lặn. "
            "Cây đa đầu làng đã sống hơn ba trăm năm, rễ phụ buông xuống chằng chịt như những tấm màn che kín cả một góc miếu đá nhỏ. "
            "Điều kỳ lạ là vào những đêm trăng tròn sáng vằng vặc, mọi ngọn cỏ đều đổ bóng dài trên đất, duy chỉ khoảng đất dưới tán đa lại tối đen đặc quánh. "
            "Không tin vào lời đồn, anh thợ ảnh trẻ từ thành phố về đã lén đặt chiếc máy quay trên chân máy hướng thẳng vào gốc đa suốt đêm rằm. "
            "Nửa đêm ra thu máy, anh bỗng lạnh gáy khi thấy ánh trăng phía sau tán lá hắt xuống hàng chục bóng trắng mờ ảo đang đứng im lìm vây quanh gốc cây. "
            "Anh vội vã ôm máy quay bỏ chạy về nhà trọ nhưng tay vẫn run bần bật không dám nhìn lại phía sau một lần nào nữa. "
            "Sáng hôm sau kiểm tra lại thẻ nhớ, toàn bộ đoạn phim suốt năm tiếng đều nhiễu trắng, chỉ lưu lại đúng một khung hình quay cận khuôn mặt mờ ảo sát ống kính."
        ),
        "scenes": [
            "2D cartoon Vietnamese photographer in dark jacket setting up a camera tripod on a misty dirt path facing a massive banyan tree and mossy shrine at dusk, 9:16 vertical",
            "2D cartoon wide shot under bright full moon showing dark thick shadow beneath the ancient banyan roots while surrounding village grass glows in moonlight, 9:16 vertical",
            "2D cartoon photographer shivering behind bushes checking his watch at midnight as red incense smoke curls slowly from the stone shrine, 9:16 vertical",
            "Dramatic 2D cartoon shot revealing pale translucent white silhouettes quietly encircling the giant banyan trunk beneath hanging roots in mist, 9:16 vertical",
            "Panicked 2D cartoon photographer grabbing his tripod and sprinting down the moonlit village path away from the eerie glowing banyan tree, 9:16 vertical",
            "2D cartoon ending shot inside a sunlit room as the shocked photographer stares at a blurry ghostly silhouette frozen on his camera screen, 9:16 vertical",
        ],
    },
]


def _slugify(text: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    if not clean:
        clean = hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]
    return clean[:60]


_AUTO_DISCOVERY_QUERIES: List[str] = [
    '"truyền thuyết đô thị"',
    '"ngôi nhà ma ám" OR "ma ám"',
    '"hồn ma" "truyền thuyết"',
    '"sinh vật huyền bí" OR "yōkai"',
    '"ma lai" OR "ma trơi" OR "ma da"',
    '"bí ẩn chưa có lời giải"',
    '"con tàu ma" OR "lời nguyền"',
]

_HORROR_RELEVANCE_KEYWORDS: Tuple[str, ...] = (
    "ma ",
    "hồn ma",
    "linh hồn",
    "truyền thuyết",
    "kinh dị",
    "ma ám",
    "nguyền",
    "yōkai",
    "yêu quái",
    "ác quỷ",
    "ma quái",
    "siêu nhiên",
    "oán",
    "ám ảnh",
    "bí ẩn",
    "thần bí",
)

_NON_HORROR_STOPWORDS: Tuple[str, ...] = (
    "tổng cục",
    "chính phủ",
    "quyết định số",
    "đơn vị hành chính",
    "tỉnh thành",
    "thủ tướng",
    "quốc hội",
    "quốc gia tại",
    "là một quốc gia",
    "cầu thủ bóng đá",
    "đảo quốc",
    "tiểu bang",
    "vở opera",
)

_GENERIC_WIKI_TITLES: Set[str] = {
    "việt nam",
    "nhật bản",
    "hàn quốc",
    "trung quốc",
    "thái lan",
    "kinh dị",
    "truyền thuyết đô thị",
    "truyền thuyết đô thị nhật bản",
    "ma",
    "văn hóa dân gian",
    "tâm linh",
    "cổ tích",
    "phim kinh dị",
    "kinh dị nhật bản",
}


def _clean_wiki_extract(raw: str, max_words: int = 85) -> str:
    """Strip foreign parentheticals, footnotes, and trim to clean Vietnamese sentences."""
    text = raw.strip()
    for _ in range(3):
        text = re.sub(r"\([^()]*\)", "", text)
    text = re.sub(r"\[[^\]]*\]", "", text)
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    text = re.sub(r"\s{2,}", " ", text).strip()

    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
    kept: List[str] = []
    word_total = 0
    for sent in sentences:
        wc = len(sent.split())
        if word_total > 0 and word_total + wc > max_words:
            break
        kept.append(sent)
        word_total += wc
        if len(kept) >= 3:
            break

    result = " ".join(kept) if kept else " ".join(text.split()[:max_words])
    if result and result[-1] not in ".!?":
        result += "."
    return result


def _apply_holo_2d_style(scenes: List[str]) -> List[str]:
    """Ensure every story scene matches the @hlkinhdi 2D flat vector cartoon horror look."""
    styled: List[str] = []
    for s in scenes:
        clean = re.sub(r"\b(analog horror|film grain|cinematic film|photo|photograph)\b", "2D cartoon", s, flags=re.IGNORECASE)
        if "2d" not in clean.lower() and "cartoon" not in clean.lower():
            clean = f"{_HOLO_ART_STYLE}. {clean}"
        styled.append(clean)
    return styled


def _build_scene_prompts_for_text(text: str, character_bible: str) -> List[str]:
    """Generate 6 chronological Holo-style 2D cartoon horror scenes matching all 6 beats."""
    lower = text.lower()
    if any(k in lower for k in ("tàu", "thuyền", "biển", "đại dương", "hải", "cảng")):
        setting_1 = "a quiet misty wooden fishing pier beside dark ocean waves at twilight"
        setting_2 = "thick ocean fog rolling across the dark wooden dock where a shadowy ship drifts"
    elif any(k in lower for k in ("làng", "thôn", "rừng", "cây", "đồi", "miếu", "chùa", "mộ", "cổng")):
        setting_1 = "a quiet Vietnamese rural dirt lane beside an old bamboo gate and tile-roof house at twilight"
        setting_2 = "a dim misty backyard beneath dark village trees"
    elif any(k in lower for k in ("nhà", "biệt thự", "phòng", "gác", "cửa", "gương", "tầng", "giường")):
        setting_1 = "a dim Vietnamese wooden-framed room with barred window looking out to the street"
        setting_2 = "a shadowy indoor room beside a wooden bed and antique wardrobe"
    else:
        setting_1 = "a narrow quiet Vietnamese neighborhood alley with weathered concrete walls at dusk"
        setting_2 = "a dark deserted street corner under a faint flickering light"

    return _apply_holo_2d_style(
        [
            f"Beat 1 Opening: {character_bible}. The round-headed 2D cartoon protagonist stands in {setting_1} listening to an elder warning at dusk, clean black ink outlines, 9:16 vertical",
            f"Beat 2 Sign: Close 2D cartoon shot as dusk turns to dark night and the protagonist notices an eerie subtle clue near {setting_2}, clean flat comic shading, 9:16 vertical",
            f"Beat 3 Action: Late at night, the curious wide-eyed 2D cartoon protagonist tiptoes toward the wooden door or window peering outside into darkness, 9:16 vertical",
            f"Beat 4 Encounter: Startled 2D cartoon medium shot as the shadowy mysterious figure suddenly appears close behind the window bars or gate staring right back, 9:16 vertical",
            f"Beat 5 Climax: Close 2D cartoon horror shot of the eerie shadowed figure whispering coldly while the trembling protagonist covers their ears stepping backward, 9:16 vertical",
            f"Beat 6 Ending: Quiet morning or closed-door 2D cartoon epilogue showing the protagonist sealing the wooden gate or room with a lingering shadowy trace outside, 9:16 vertical",
        ]
    )


def _fetch_wiki_story_material(
    topic_hint: str, used_slugs: Set[str]
) -> Optional[Tuple[str, str, str]]:
    """Search Vietnamese Wikipedia for an unused horror/legend topic and summary."""
    queries = (
        [topic_hint]
        if topic_hint
        else random.sample(_AUTO_DISCOVERY_QUERIES, k=min(3, len(_AUTO_DISCOVERY_QUERIES)))
    )
    hint_tokens = [
        tok for tok in re.findall(r"\w+", topic_hint.lower()) if len(tok) >= 2
    ]

    try:
        with httpx.Client(
            timeout=8.0,
            headers={"User-Agent": "TikTokHorrorStoryBot/1.0"},
        ) as client:
            for query in queries:
                search_resp = client.get(
                    "https://vi.wikipedia.org/w/api.php",
                    params={
                        "action": "query",
                        "list": "search",
                        "srsearch": query,
                        "format": "json",
                        "srlimit": 8,
                    },
                )
                if search_resp.status_code != 200:
                    continue
                hits = search_resp.json().get("query", {}).get("search", [])
                candidate_titles: List[str] = []
                for hit in hits:
                    title = str(hit.get("title", "")).strip()
                    tl = title.lower()
                    if (
                        not title
                        or ":" in title
                        or tl in _GENERIC_WIKI_TITLES
                        or tl.startswith("danh sách")
                    ):
                        continue
                    slug = _slugify(title)
                    if slug in used_slugs:
                        continue
                    candidate_titles.append(title)

                if not candidate_titles:
                    continue

                if not topic_hint:
                    random.shuffle(candidate_titles)

                selected_titles = candidate_titles[:4]
                ext_resp = client.get(
                    "https://vi.wikipedia.org/w/api.php",
                    params={
                        "action": "query",
                        "prop": "extracts",
                        "exintro": 1,
                        "explaintext": 1,
                        "exsentences": 5,
                        "titles": "|".join(selected_titles),
                        "format": "json",
                    },
                )
                if ext_resp.status_code != 200:
                    continue
                pages = list(ext_resp.json().get("query", {}).get("pages", {}).values())
                if not topic_hint:
                    random.shuffle(pages)
                for page in pages:
                    title = str(page.get("title", "")).strip()
                    raw_extract = str(page.get("extract", "")).strip()
                    cleaned = _clean_wiki_extract(raw_extract)
                    if len(cleaned.split()) < 28:
                        continue
                    haystack = f"{title} {cleaned}".lower()
                    if any(bad in haystack for bad in _NON_HORROR_STOPWORDS):
                        continue
                    if not any(k in haystack for k in _HORROR_RELEVANCE_KEYWORDS):
                        if not topic_hint or topic_hint.lower() not in title.lower():
                            continue
                    if hint_tokens:
                        if not any(tok in haystack for tok in hint_tokens):
                            continue
                    genre = (
                        "Truyền thuyết đô thị"
                        if any(k in cleaned.lower() for k in ("đô thị", "nhật bản", "đường", "nhà", "thành phố"))
                        else "Tâm linh & Dị bản"
                    )
                    return (title, cleaned, genre)
    except Exception as exc:
        logger.warning("Auto web topic search skipped (%s)", exc)

    return None


def _build_web_story_plan(
    title: str, summary: str, genre: str, used_slugs: Set[str]
) -> StoryPlan:
    """Turn researched legend context into a character-driven 4-act @hlkinhdi story."""
    slug = _slugify(title)
    if slug in used_slugs:
        slug = f"{slug}-v{len(used_slugs) + 1}"

    lead_desc = "a round-headed 2D cartoon Vietnamese youth with dark eye circles in simple muted dark clothes"
    entity_desc = (
        "a shadowy 2D cartoon ghostly woman in tattered white robe with long black hair covering her eyes"
        if any(k in (title + summary).lower() for k in ("nữ", "cô gái", "phụ nữ", "yūrei", "onry", "kuchisake", "ma nữ"))
        else "a shadowy 2D cartoon figure wearing a conical hat with eyes hidden in dark shadow"
    )
    lower_ctx = f"{title} {summary}".lower()
    if any(k in lower_ctx for k in ("tàu", "thuyền", "biển", "đại dương", "hải", "cảng")):
        setting_intro = "Đêm hôm ấy đi gác ở bến cá vắng ngoài cửa biển, gió thổi lồng lộng mà mặt nước bỗng phẳng lặng đen kịt như mực."
        entity_spot = "giữa màn sương dày ngoài khơi có bóng một con tàu cũ rách nát trôi lặng lẽ không bật đèn, trên boong là một bóng người đứng quay lưng bất động"
        ending_note = "Sáng hôm sau kiểm tra quanh cầu cảng chẳng thấy dấu vết con tàu nào, chỉ còn sợi dây thừng ướt sũng mùi rong biển vắt ngang cột gỗ. Từ hôm đó trở đi, cứ đêm có sương mù dày đặc là ngư dân quê tôi lại neo thuyền nghỉ sớm."
        entity_desc = "a shadowy 2D cartoon phantom sailor silhouette standing on a misty wooden deck"
    else:
        setting_intro = "Hôm đó trời oi bức lạ thường, cả nhà ngủ say hết chỉ còn mình tôi trằn trọc rồi lén bước tới sát khung cửa sổ gỗ nhìn qua khe hở."
        entity_spot = "ngay trước cổng nhà có một bóng người mặc áo sẫm đứng quay lưng bất động"
        ending_note = "Chiều hôm ấy lúc cả nhà chạy ra kiểm tra, ngoài cổng chẳng còn ai, chỉ sót lại một sợi chỉ đỏ vắt ngang thanh tre mà trước giờ chưa từng có. Từ ngày đó trở đi, cứ đến giờ ngọ hay nửa đêm là nhà tôi lại khóa chặt cửa."

    character_bible = f"{lead_desc}, and {entity_desc}"

    first_sent = re.split(r"(?<=[.!?])\s+", summary)[0].strip()
    if len(first_sent.split()) > 34:
        first_sent = " ".join(first_sent.split()[:32]).rstrip(",;") + "."

    voice_script = (
        f"Hồi nhỏ tôi chưa bao giờ tin lời người lớn dặn về {title}, cho đến cái đêm mùa hè năm tôi lên mười lăm. "
        f"Người trong vùng vẫn truyền tai nhau rằng, {first_sent[0].lower() + first_sent[1:] if len(first_sent) > 1 else first_sent} "
        f"Ông tôi luôn nhắc hễ gặp sương mù dày lúc nửa đêm thì phải ở yên trong nhà, tuyệt đối không được tò mò bước ra nhìn. "
        f"{setting_intro} "
        f"Không khí xung quanh bỗng lạnh buốt lạ thường, và {entity_spot}. "
        f"Tôi vừa lùi lại định trốn thì nghe rõ tiếng thì thầm lạnh ngắt vang lên sát bên tai: Đừng giả vờ không thấy nữa, tôi biết em đang nhìn. "
        f"{ending_note}"
    )

    tags = "#kechuyenkinhdi #truyenthuyetdothi #tamlinh #chuyenma #xuhuong"
    max_t = max(20, 145 - len(tags) - 3)
    caption = f"Bí ẩn {title[:max_t].rstrip()} - {tags}"
    if len(caption) >= 150:
        caption = caption[:146].rstrip() + "..."

    return StoryPlan(
        story_slug=slug,
        title=f"Bí ẩn {title}",
        genre=genre,
        voice_script=voice_script,
        character_bible=character_bible,
        scene_prompts=_build_scene_prompts_for_text(f"{title} {summary}", character_bible),
        tiktok_caption=caption,
    )


def _generate_gemini_story_sync(
    topic_hint: str,
    used_slugs: Set[str],
    web_context: Optional[Tuple[str, str, str]] = None,
) -> StoryPlan:
    client = genai.Client(api_key=settings.gemini_api_key)
    avoid_str = ", ".join(sorted(used_slugs)[-15:]) if used_slugs else "Chưa có"
    web_note = (
        f"\nTư liệu vừa tìm kiếm trên web để lấy cảm hứng: {web_context[0]} — {web_context[1]}"
        if web_context
        else ""
    )
    prompt = (
        f"Thể loại ưu tiên: {settings.story_genre}\n"
        f"Chủ đề gợi ý từ người dùng: {topic_hint or 'Tự chọn 1 truyền thuyết đô thị, dị bản cổ tích Việt Nam hoặc chuyện tâm linh cực cuốn'}{web_note}\n"
        f"Tránh trùng lặp với các chủ đề đã làm: {avoid_str}\n"
        "Hãy trả về đúng JSON schema."
    )

    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=[prompt],
        config=types.GenerateContentConfig(
            system_instruction=_STORY_SYSTEM_PROMPT,
            response_mime_type="application/json",
            response_schema=StoryPlan,
            temperature=0.85,
        ),
    )

    if response.parsed is not None and isinstance(response.parsed, StoryPlan):
        plan = response.parsed
    elif response.text:
        plan = StoryPlan.model_validate_json(response.text)
    else:
        raise RuntimeError("Gemini trả về kịch bản truyện rỗng.")

    plan.story_slug = _slugify(plan.story_slug or plan.title)
    if len(plan.tiktok_caption) >= 150:
        plan.tiktok_caption = plan.tiktok_caption[:146].rstrip() + "..."
    return plan


def _pick_offline_story(topic_hint: str, used_slugs: Set[str]) -> StoryPlan:
    """Select an unused curated horror story or synthesize a fresh variant if topic_hint is given."""
    candidates = [s for s in _CURATED_STORIES if s["slug"] not in used_slugs]

    if topic_hint:
        hint_lower = topic_hint.lower()
        matched = [
            s
            for s in candidates
            if hint_lower in str(s["title"]).lower()
            or hint_lower in str(s["genre"]).lower()
            or hint_lower in str(s["script"]).lower()
        ]
        if matched:
            chosen = random.choice(matched)
        else:
            # Build a custom character-driven horror variation tailored around the user's requested topic
            custom_slug = _slugify(f"custom-{topic_hint}-{random.randint(100, 999)}")
            char_bible = "Minh, a 25-year-old Vietnamese man in a dark hoodie with a flashlight, and a pale shadowy ghostly figure in white attire"
            script = (
                f"Hồi năm nhất đại học, tôi từng nghe cả xóm trọ nhắc đến lời đồn xoay quanh {topic_hint} nhưng vẫn nửa tin nửa ngờ. "
                f"Ông chủ nhà trọ dặn kỹ sau mười hai giờ đêm, dù nghe bất cứ âm thanh gì liên quan đến {topic_hint} ngoài hành lang cũng tuyệt đối không được hé cửa. "
                f"Đêm hôm ấy đi làm thêm về muộn lúc hơn một giờ, tôi vừa tra chìa khóa vào ổ thì đèn hành lang bỗng chớp tắt liên hồi rồi tắt hẳn. "
                f"Giữa bóng tối đặc quánh, tôi nghe thấy tiếng bước chân lẹp xẹp tiến lại gần kèm cảm giác lành lạnh sau gáy. "
                f"Tôi run tay soi đèn điện thoại ra góc tối và chết đứng khi thấy một bóng người áo trắng đứng im quay lưng lại ngay sát cạnh cửa phòng. "
                f"Khi tôi vội đóng sập cửa cài then, bóng người kia chậm rãi áp sát khe gỗ thì thầm đúng tên tôi trong tiếng gió rít. "
                f"Sáng hôm sau dọn đồ trả phòng, tôi quay đầu nhìn lại thì thấy cánh cửa cũ đã khóa kín từ bao giờ, và đến tận bây giờ tôi vẫn không dám nhắc lại cái tên {topic_hint} sau nửa đêm."
            )
            caption = f"Bí ẩn về {topic_hint[:55]} - #kechuyenkinhdi #tamlinh #chuyenma #truyenngan #xuhuong"
            return StoryPlan(
                story_slug=custom_slug,
                title=f"Bí ẩn {topic_hint[:70]}",
                genre=settings.story_genre,
                voice_script=script,
                character_bible=char_bible,
                scene_prompts=_build_scene_prompts_for_text(topic_hint, char_bible),
                tiktok_caption=caption[:149],
            )
    else:
        if not candidates:
            # All curated stories used once; recycle with fresh variation tag
            chosen = random.choice(_CURATED_STORIES)
            slug = f"{chosen['slug']}-v{len(used_slugs) + 1}"
        else:
            chosen = random.choice(candidates)
        slug = str(chosen["slug"])

    if not topic_hint:
        slug = str(chosen["slug"]) if chosen["slug"] not in used_slugs else f"{chosen['slug']}-v{len(used_slugs) + 1}"
    else:
        slug = str(chosen["slug"])

    title = str(chosen["title"])
    tags = "#kechuyenkinhdi #tamlinh #dibancotich #chuyenma #xuhuong"
    max_t = max(20, 145 - len(tags) - 3)
    caption = f"{title[:max_t].rstrip()} - {tags}"
    if len(caption) >= 150:
        caption = caption[:146].rstrip() + "..."

    return StoryPlan(
        story_slug=slug,
        title=title,
        genre=str(chosen["genre"]),
        voice_script=str(chosen["script"]),
        character_bible=f"{_HOLO_ART_STYLE}. {chosen.get('character_bible', '')}".strip(),
        scene_prompts=_apply_holo_2d_style(list(chosen["scenes"])),  # type: ignore[arg-type]
        tiktok_caption=caption,
    )


async def generate_story_plan(topic_hint: str = "") -> StoryPlan:
    """Create a fresh horror storytelling plan avoiding previously published stories."""
    used_slugs = await get_used_story_slugs()
    web_material = await asyncio.to_thread(
        _fetch_wiki_story_material, topic_hint, used_slugs
    )
    if web_material:
        logger.info("Auto-discovered web horror topic: '%s'", web_material[0])

    if settings.gemini_api_key:
        logger.info("Generating original horror story via Gemini 2.5 Flash (topic='%s')", topic_hint)
        try:
            plan = await asyncio.to_thread(
                _generate_gemini_story_sync, topic_hint, used_slugs, web_material
            )
            return plan
        except Exception as exc:
            logger.warning("Gemini story generation failed (%s); falling back to web/curated story bank.", exc)

    if web_material:
        plan = _build_web_story_plan(
            web_material[0], web_material[1], web_material[2], used_slugs
        )
    else:
        plan = _pick_offline_story(topic_hint, used_slugs)

    logger.info(
        "Story plan ready: slug='%s', title='%s', words=%d, scenes=%d",
        plan.story_slug,
        plan.title,
        len(plan.voice_script.split()),
        len(plan.scene_prompts),
    )
    return plan

