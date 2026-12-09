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
            "Kịch bản kể chuyện kinh dị tiếng Việt 115-155 chữ (~40-50s đọc chậm trầm) có nhân vật cụ thể hành động theo từng cảnh, "
            "không markdown/emoji, gồm Hook 3s gây tò mò -> Nhân vật gặp biến cố -> Cao trào đối mặt -> Câu kết."
        )
    )
    character_bible: str = Field(
        default="",
        description=(
            "Mô tả ngoại hình cố định bằng tiếng Anh (<35 từ) của các nhân vật chính để giữ đồng nhất xuyên suốt các cảnh trên Google Flow."
        ),
    )
    scene_prompts: List[str] = Field(
        description=(
            "3-4 English dark cinematic 9:16 visual prompts (<38 words each) showing the characters acting out each story beat, NO explicit gore."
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
    "Hãy sáng tác 1 câu chuyện ngắn kể ở NGÔI THỨ NHẤT ('tôi', 'bà tôi', 'mẹ tôi'...) cực kỳ đời thường nhưng rợn người:\n"
    "1. voice_script: Dài 120-155 chữ, câu văn ngắn gọn tự nhiên, xen 1-2 câu thoại nhân vật bí ẩn và kết thúc bằng cú twist vòng lặp lạnh gáy. "
    "3 giây đầu phải có Hook gây tò mò ngay lập tức. Không dùng emoji, dấu sao hay markdown.\n"
    "2. character_bible: Mô tả ngoại hình cố định của nhân vật chính và thực thể bí ẩn theo phong cách HOẠT HÌNH 2D CHIBI-HORROR VIỆT NAM bằng tiếng Anh (<35 từ, VD: 'A round-headed 2D cartoon Vietnamese child/youth with dark eye circles in simple rural clothes, and a shadowy veiled figure in a conical hat').\n"
    "3. scene_prompts: 3-4 cảnh tiếng Anh liên tiếp (<38 từ/cảnh) theo đúng trình tự câu chuyện trong phong cách 2D flat vector cartoon horror (clean black ink outlines, muted folk colors), mỗi cảnh có nhân vật hành động rõ ràng. Tuyệt đối không mô tả máu me lộ liễu.\n"
    "4. tiktok_caption: Dưới 150 ký tự, có 4-5 hashtag như #kechuyenkinhdi #holoki #tamlinh #chuyenma #xuhuong."
)


# Curated zero-key library of 14 distinct @hlkinhdi-style Vietnamese horror stories
_CURATED_STORIES: List[Dict[str, object]] = [
    {
        "slug": "di-ban-tam-cam-chiec-khung-cui",
        "title": "Dị bản Tấm Cám: Tiếng khung cửi nửa đêm",
        "genre": "Dị bản cổ tích",
        "character_bible": "A trembling young palace guard in dark traditional tunic holding an oil lamp, and a slender woman in brown rustic tunic with long black hair sitting at an antique wooden loom",
        "script": (
            "Bạn nghĩ Tấm Cám kết thúc bằng hạnh phúc? Dị bản truyền miệng cổ xưa lại kể một cái kết lạnh người hơn nhiều. "
            "Sau ngày Cám biến mất, người hầu trong cung thường nghe tiếng khung cửi kẽo kẹt phát ra từ gian nhà kho khóa kín mỗi canh ba. "
            "Ai đi ngang cũng thấy một bóng áo nâu đứng quay lưng, miệt mài dệt từng sợi tơ trắng muốt dưới ánh đèn dầu leo lét. "
            "Điều kỳ lạ là những tấm lụa dệt xong luôn thoang thoảng mùi bùn ao và không bao giờ dính bụi. "
            "Một đêm trăng khuyết, viên thị vệ tò mò hé cửa nhìn vào, bỗng thấy bóng người kia từ từ quay cổ lại, "
            "khuôn mặt không hề có mắt mà chỉ mỉm cười thì thầm: Chị ơi, áo mới của chị dệt gần xong rồi. "
            "Theo dõi kênh để nghe tiếp phần dị bản chưa từng được ghi trong sách."
        ),
        "scenes": [
            "A young Vietnamese palace guard in dark tunic holding a flickering oil lamp walking cautiously down a misty ancient wooden corridor at midnight, dark folklore cinema, 9:16 vertical",
            "Through a half-open wooden door, the guard peeks at a shadowy woman in brown traditional tunic sitting with her back turned weaving white silk at an antique loom in dim candlelight, 9:16 vertical",
            "Close shot of the woman in brown tunic slowly turning her head over her shoulder toward the camera in moonlight as her dark hair hides her eyes, eerie psychological horror, 9:16 vertical",
            "The terrified guard stepping backward into dark fog dropping his flickering lantern as the wooden door slowly swings shut, suspenseful dark fantasy, 9:16 vertical",
        ],
    },
    {
        "slug": "truyen-thuyet-ba-tam-thuoc-ngo-vang",
        "title": "Bà Tám Thước ở con hẻm cuối làng",
        "genre": "Truyền thuyết đô thị",
        "character_bible": "A young Vietnamese man in a dark jacket walking home late at night, and an unnaturally tall slender ghostly woman in a long white dress and wide straw hat hiding her face",
        "script": (
            "Nếu nửa đêm bạn nghe thấy tiếng cười trầm đục vang lên từ trên cao ngang mái nhà, tuyệt đối đừng ngước lên nhìn. "
            "Tương truyền ở những vùng quê hẻo lánh có một bóng hình cao hơn hai mét rưỡi, mặc áo trắng dài lê thê và đội chiếc nón rộng vành che kín mặt. "
            "Bà ta chỉ xuất hiện sau mười một giờ đêm bên những bức tường rào cũ kỹ, đứng im lìm không nhúc nhích như một cái cây khô. "
            "Kỳ quái nhất là khi người đi đường vô tình chạm mắt, ngày hôm sau họ sẽ liên tục nghe tiếng bước chân chậm rãi đi vòng quanh nhà mình suốt bảy đêm liền. "
            "Đêm thứ bảy, tiếng bước chân dừng hẳn ngay trước cửa sổ phòng ngủ, kèm theo tiếng gõ nhẹ ba nhịp. "
            "Bình luận con số bạn sợ nhất lúc nửa đêm và theo dõi kênh để nghe phần giải mã."
        ),
        "scenes": [
            "A young Vietnamese man in a dark jacket walking alone down a misty deserted village alley under dim yellow streetlight at midnight, analog horror atmosphere, 9:16 vertical",
            "Low angle shot of the man freezing and looking up in shock as an unnaturally tall slender woman in a long white robe and wide hat stands silently behind an old moss wall, 9:16 vertical",
            "The young man hiding inside his dark bedroom peering nervously through curtained glass while a faint tall white silhouette passes slowly outside in moonlight, 9:16 vertical",
            "Close shot of the panicked young man staring at the dark bedroom window as three soft shadows fall across the curtains in mist, suspenseful horror, 9:16 vertical",
        ],
    },
    {
        "slug": "thang-may-luc-ba-gio-sang",
        "title": "Tầng không tồn tại lúc 3 giờ sáng",
        "genre": "Truyền thuyết đô thị",
        "character_bible": "Minh, a tired 25-year-old Vietnamese office worker in a dark coat carrying a backpack, and a pale eerie woman silhouette in a white coat standing in a dark hallway",
        "script": (
            "Ở khu chung cư cũ cuối quận, bảo vệ luôn dán một tờ giấy nhỏ nhắc cư dân không đi thang máy một mình sau hai giờ sáng. "
            "Minh chuyển đến ở tầng chín được ba hôm thì tăng ca về muộn đúng lúc đồng hồ điểm ba giờ kém năm. "
            "Cậu bấm nút số chín nhưng thang máy lại trôi tuột qua, dừng khựng lại ở một tầng không có số trên bảng điện tử. "
            "Cánh cửa sắt từ từ trượt mở, hiện ra một hành lang tối om dài hun hút với mùi nhang trầm lạnh buốt. "
            "Khi Minh vội vàng bấm nút đóng cửa liên tục, từ cuối hành lang vang lên tiếng bước chân chạy dồn dập tiến lại gần. "
            "Ngay khoảnh khắc cửa khép kín, bảng đèn thang máy chợt nhấp nháy dòng chữ: Vẫn còn một người đang đứng sau lưng bạn. "
            "Follow kênh để nghe tiếp chuyện gì xảy ra khi cửa mở ở tầng chín."
        ),
        "scenes": [
            "Minh, a tired 25-year-old Vietnamese man in a dark coat carrying a backpack, stepping alone into an old flickering apartment elevator at 3am, eerie green tint, 9:16 vertical",
            "Over-the-shoulder shot of Minh nervously pressing elevator buttons as metal doors slide open onto a pitch-dark misty hallway where a distant pale woman silhouette stands motionless, 9:16 vertical",
            "Close up of Minh frantically tapping the close-door button with wide frightened eyes while the shadowy figure at the end of the corridor suddenly steps closer, 9:16 vertical",
            "Elevator doors shutting in dim flickering light as Minh slowly turns around in shock sensing someone standing right behind his shoulder in the dark reflection, 9:16 vertical",
        ],
    },
    {
        "slug": "chiec-guong-doi-dien-giuong-ngu",
        "title": "Chiếc gương cũ ở phòng trọ giá rẻ",
        "genre": "Tâm linh",
        "character_bible": "Lan, a young Vietnamese woman in pale beige pajamas inside a dim vintage bedroom with an antique wooden mirror",
        "script": (
            "Người xưa luôn kiêng kỵ đặt gương soi thẳng vào giường ngủ, nhưng Lan chỉ cười trừ vì nghĩ đó là mê tín. "
            "Khi thuê được căn phòng trọ rẻ bất ngờ, cô giữ lại luôn chiếc tủ gỗ gắn gương lớn của chủ cũ để tiết kiệm chi phí. "
            "Ba đêm đầu mọi thứ vẫn yên bình, cho đến đêm thứ tư Lan tỉnh giấc lúc hai giờ sáng vì cảm giác có ai đang nhìn chằm chằm vào mình. "
            "Mắt nhắm mắt mở nhìn sang chiếc gương đối diện, cô thấy hình ảnh phản chiếu của chính mình đang ngồi thẳng dậy trên giường, dù cơ thể thật của Lan vẫn nằm bất động dưới chăn. "
            "Cái bóng trong gương chậm rãi nghiêng đầu sang một bên rồi giơ ngón tay ra hiệu im lặng. "
            "Sáng hôm sau dọn đi, Lan mới hay căn phòng này đã bỏ trống suốt hai năm. Nhấn theo dõi để nghe câu chuyện tiếp theo."
        ),
        "scenes": [
            "Lan, a young Vietnamese woman in beige pajamas, lying asleep in a dimly lit vintage bedroom facing a tall antique wooden wardrobe mirror under cold blue moonlight, 9:16 vertical",
            "Lan waking up startled at 2am looking toward the antique mirror, where her own reflection is already sitting upright staring back while she still lies under the blanket, 9:16 vertical",
            "Close shot of the ghostly reflection inside the antique mirror slowly tilting its head and raising one finger to its lips in silence, eerie psychological horror, 9:16 vertical",
            "Lan hurrying out into a dim dusty apartment hallway with her suitcase at dawn glancing back at the locked wooden door in fear, moody thriller, 9:16 vertical",
        ],
    },
    {
        "slug": "di-ban-an-khe-tra-vang",
        "title": "Dị bản Ăn Khế Trả Vàng: Đảo hoang không có vàng",
        "genre": "Dị bản cổ tích",
        "character_bible": "A greedy middle-aged Vietnamese villager in brown traditional clothes carrying a huge cloth sack, and an enormous shadowy mythical raven-like bird in thick ocean mist",
        "script": (
            "Câu chuyện Ăn Khế Trả Vàng ai cũng thuộc lòng, nhưng ít ai tự hỏi vì sao con chim khổng lồ lại tốt bụng đến thế. "
            "Trong dị bản dân gian vùng biển, hòn đảo ngoài khơi không hề chứa châu báu tự nhiên mà là nơi tích tụ của cải từ những con tàu đắm mất tích. "
            "Con chim lạ thực chất đang tìm người thay thế mình gánh giữ lời nguyền trông coi kho báu giữa đại dương mù sương. "
            "Người em chỉ lấy một túi nhỏ nên thoát kiếp, còn người anh vì may túi mười hai gang quá nặng đã khiến con chim sải cánh đúng vào vùng xoáy nước đen ngòm. "
            "Người dân chài kể lại rằng đến những đêm giông bão, người ta vẫn thấy một người đàn ông ôm chặt chiếc túi vải rách ngồi trên mỏm đá giữa biển, "
            "miệng lẩm bẩm đếm từng đồng tiền vàng đã hóa thành sỏi đá lạnh lẽo. Follow kênh để khám phá thêm dị bản cổ tích."
        ),
        "scenes": [
            "A middle-aged Vietnamese villager in traditional brown clothes holding a large cloth sack looking up at a giant dark silhouette of a mythical bird perched on a starfruit tree in storm twilight, 9:16 vertical",
            "The villager clutching his heavy sack inside a dark misty ocean sea cave lit by eerie blue glow, surrounded by dull ancient ship wreckage and glinting coins, 9:16 vertical",
            "The giant dark mythical bird spreading massive wings over swirling black storm clouds above a lonely jagged sea rock while the man clings tightly to his sack below, 9:16 vertical",
            "Haunting wide shot in lightning storm of the lone ragged man sitting motionless on a dark ocean rock staring at cold gray stones in his open sack, dark folklore cinema, 9:16 vertical",
        ],
    },
    {
        "slug": "buc-anh-tap-the-thua-mot-nguoi",
        "title": "Bức ảnh kỷ yếu thừa một người đứng cuối",
        "genre": "Truyền thuyết đô thị",
        "character_bible": "Hung, a 26-year-old Vietnamese man in a dark shirt holding an old film photo, and a silent eerie silhouette in a faded vintage school uniform standing beside a dark pillar",
        "script": (
            "Khi xem lại ảnh chụp tập thể cũ, hãy đếm thật kỹ số người trong khung hình trước khi phóng to góc tối phía sau. "
            "Lớp của Hùng tổ chức buổi họp lớp tại ngôi trường cấp ba cũ sắp giải tỏa vào một buổi chiều mưa lất phất. "
            "Cả nhóm mười hai người đứng xếp hàng trước dãy hành lang vắng tanh để chụp một tấm ảnh kỷ niệm bằng máy ảnh phim. "
            "Hai ngày sau rửa ảnh xong, Hùng gửi lên nhóm chat và ai nấy đều sững sờ khi đếm đi đếm lại vẫn ra mười ba người. "
            "Ở rìa ngoài cùng bên trái, sát cột hành lang tối đen, có một bóng dáng mặc đồng phục cũ kỹ đứng cúi gằm mặt. "
            "Kinh hãi hơn, khi Hùng tìm lại bức ảnh chụp cùng vị trí đó hai mươi năm trước, người đứng ở đúng cái cột ấy cũng mang gương mặt giống hệt. "
            "Bạn đã từng kiểm tra kỹ ảnh cũ của mình chưa? Theo dõi kênh để nghe tiếp."
        ),
        "scenes": [
            "A small group of Vietnamese friends in casual dark coats posing together in an abandoned rainy school corridor as Hung holds an old film camera at dusk, analog horror mood, 9:16 vertical",
            "Over-the-shoulder close up of Hung in his dim room staring in shock at a printed photograph lying under a desk lamp showing a faint pale figure in old uniform near the edge, 9:16 vertical",
            "Slow eerie zoom down the dark empty school corridor at night revealing a motionless figure in faded school uniform standing beside the far concrete pillar, 9:16 vertical",
            "Hung holding two vintage photographs side by side with trembling hands as rain lashes against the dark window behind him, suspenseful mystery cinema, 9:16 vertical",
        ],
    },
    {
        "slug": "chuyen-xe-buyt-cuoi-dem-mua",
        "title": "Chuyến xe buýt cuối cùng không có điểm dừng",
        "genre": "Truyền thuyết đô thị",
        "character_bible": "Nam, a young Vietnamese man in a wet black rain jacket, silent pale bus passengers staring out dark windows, and a faceless shadow in a driver cap",
        "script": (
            "Đừng bao giờ lên chuyến xe buýt cuối ngày nếu thấy biển số tuyến bị mờ và bên trong không bật đèn trần. "
            "Khoảng mười một giờ rưỡi đêm mưa tầm tã, Nam vội vã bước lên chiếc xe buýt cũ vừa trờ tới trạm vắng ngoại ô. "
            "Trên xe chỉ có lác đác vài hành khách ngồi im lặng quay mặt ra cửa kính, không một ai bấm điện thoại hay nói chuyện. "
            "Tài xế đội mũ lưỡi trai sụp xuống mắt, lái xe lao qua hết trạm quen thuộc này đến trạm khác mà không hề dừng lại. "
            "Khi Nam bước lên định hỏi đường thì bỗng nhận ra gương chiếu hậu không phản chiếu khuôn mặt bác tài, chỉ có khoảng ghế trống trơn. "
            "Ngay lúc đó, người phụ nữ ngồi hàng đầu khẽ quay lại nói nhỏ: Cậu ngồi xuống đi, xe sắp đi qua hầm cũ rồi. "
            "Bấm follow để nghe tiếp cái kết của chuyến xe lúc nửa đêm."
        ),
        "scenes": [
            "Nam, a young Vietnamese man in a wet black jacket, standing under a flickering orange streetlamp in midnight rain boarding a dimly lit vintage city bus, 9:16 vertical",
            "Nam walking slowly down the dark bus aisle past silent motionless passengers facing rain-streaked glass windows in eerie green shadow, 9:16 vertical",
            "Tense over-the-shoulder shot as Nam peers at the driver rearview mirror revealing an empty reflected seat while a capped figure grips the steering wheel toward a foggy tunnel, 9:16 vertical",
            "A pale woman passenger in the front row slowly turning her head toward Nam as the bus plunges into a dark misty highway tunnel, analog horror cinema, 9:16 vertical",
        ],
    },
    {
        "slug": "di-ban-my-chau-trong-thuy",
        "title": "Dị bản Mỵ Châu - Trọng Thủy: Giếng ngọc không đáy",
        "genre": "Dị bản cổ tích",
        "character_bible": "An elderly temple watchman carrying a warm wooden lantern, and an ethereal ghostly silhouette in white ancient royal silk drifting in thick mist near a mossy stone well",
        "script": (
            "Người đời vẫn nhớ về giếng ngọc Cổ Loa như biểu tượng của sự hối hận, nhưng truyền thuyết dân gian lại kể một góc khuất rợn người hơn. "
            "Tương truyền nước giếng nơi thành cổ chưa từng cạn dù qua hàng trăm năm hạn hán, và mặt nước luôn phẳng lặng đen kịt như gương soi. "
            "Người gác đền xưa kể lại rằng vào những đêm sương dày cuối thu, nếu đứng bên thành giếng lắng nghe sẽ thấy tiếng bước chân lướt nhẹ trên cỏ ướt. "
            "Đôi khi mặt nước bỗng gợn sóng từ dưới đáy sâu dù trời hoàn toàn lặng gió, hắt lên ánh sáng trắng lạnh của những chiếc lông ngỗng trôi dạt. "
            "Ai vô tình cúi xuống nhìn lâu quá ba nhịp thở sẽ thấy bóng mình dưới nước không còn đứng một mình nữa, mà có bàn tay lạnh buốt đặt lên vai. "
            "Theo dõi kênh để nghe tiếp những dị bản lịch sử đầy bí ẩn."
        ),
        "scenes": [
            "An elderly Vietnamese temple watchman in traditional dark robe holding a flickering lantern walking through thick mist toward an ancient mossy stone well at midnight, 9:16 vertical",
            "The watchman leaning cautiously over the dark stone well as glowing white goose feathers drift slowly across the black mirror-like water reflecting a pale full moon, 9:16 vertical",
            "Close eerie shot over the watchman shoulder as a translucent pale figure in ancient white royal silk slowly rises in the fog right behind him, 9:16 vertical",
            "Moonlit ancient temple courtyard shrouded in swirling mist after the watchman lantern drops beside the silent stone well, dark historical fantasy, 9:16 vertical",
        ],
    },
    {
        "slug": "tieng-go-cua-tang-bon",
        "title": "Tiếng gõ cửa ba nhịp mỗi 1 giờ sáng",
        "genre": "Tâm linh",
        "character_bible": "Khoa, a young Vietnamese man in a simple dark t-shirt inside a dim apartment, and a faint tall shadowy figure standing in a flickering corridor outside",
        "script": (
            "Nếu ở một mình và nghe tiếng gõ cửa ba nhịp chậm rãi lúc một giờ sáng, hãy nhìn qua mắt thần trước khi chạm vào tay nắm. "
            "Khi dọn vào căn hộ tầng bốn khu tập thể cũ, Khoa thấy hàng xóm đối diện luôn đóng kín cửa và dán một mảnh giấy đỏ nhỏ trên khung gỗ. "
            "Đêm thứ hai ở một mình, tiếng gõ cộc cộc cộc vang lên đều đặn ngoài hành lang đúng một giờ lẻ năm phút. "
            "Khoa rón rén bước ra nhìn qua lỗ mắt thần nhưng bên ngoài tối om không một bóng người, chỉ có bóng đèn hành lang tự bật rồi tắt ngấm. "
            "Sáng hôm sau gặp bác tổ trưởng, Khoa mới bàng hoàng biết căn hộ đối diện từng bị niêm phong suốt mười năm, và tiếng gõ ấy chỉ dừng lại khi người bên trong không bao giờ mở cửa trả lời. "
            "Follow kênh để đón nghe câu chuyện kinh dị tối mai."
        ),
        "scenes": [
            "Khoa, a young Vietnamese man in a dark t-shirt, walking cautiously along a dim old apartment corridor glancing at a sealed opposite wooden door with a small red paper charm, 9:16 vertical",
            "Inside his dark living room at 1am, Khoa tiptoeing barefoot toward the front door frozen in tense silence as faint shadows shift under the door gap, 9:16 vertical",
            "Close shot of Khoa pressing one eye nervously to the brass door peephole while the hallway light outside flickers revealing a fleeting dark silhouette vanishing, 9:16 vertical",
            "Khoa standing motionless inside his locked room clutching the doorknob in pale moonlight as the hallway beyond falls completely dark, psychological horror cinema, 9:16 vertical",
        ],
    },
    {
        "slug": "cay-da-dau-lang-khong-bong",
        "title": "Cây đa cổ thụ không bao giờ có bóng vào đêm trăng",
        "genre": "Tâm linh",
        "character_bible": "A young Vietnamese photographer in a dark utility jacket with a camera tripod, and faint translucent ghostly villagers in white shadows beneath an ancient banyan tree",
        "script": (
            "Người già ở vùng đồng bằng Bắc Bộ luôn dặn con cháu không được trú mưa dưới gốc đa cổ thụ sau khi mặt trời lặn. "
            "Cây đa đầu làng đã tồn tại hơn ba trăm năm, rễ phụ buông xuống chằng chịt như những tấm màn rủ che kín cả một góc miếu nhỏ. "
            "Điều kỳ lạ là vào những đêm trăng tròn sáng vằng vặc, mọi ngọn cỏ đều đổ bóng dài trên mặt đường đất, duy chỉ khoảng đất dưới tán đa lại tối đen đặc quánh. "
            "Một anh thợ ảnh từ thành phố về chụp tư liệu đã lén đặt máy quay timelapse hướng thẳng vào gốc đa suốt đêm rằm. "
            "Khi xem lại đoạn phim tua nhanh vào sáng hôm sau, anh lạnh gáy thấy hàng chục bóng trắng mờ ảo đứng vây quanh gốc cây từ lúc nửa đêm đến tận bình minh. "
            "Bạn có dám đi qua gốc đa cổ thụ một mình lúc 12 giờ đêm? Follow kênh nhé."
        ),
        "scenes": [
            "A young Vietnamese photographer in a dark jacket setting up a vintage camera tripod in mist facing a massive ancient banyan tree and small mossy village shrine under moonlight, 9:16 vertical",
            "Low angle shot of the photographer looking nervously at hanging banyan aerial roots swaying slowly without wind while glowing red incense burns at the dark shrine, 9:16 vertical",
            "Dramatic misty midnight shot under the banyan canopy revealing several faint motionless translucent figures in white robes quietly encircling the tree trunk, dark folklore horror, 9:16 vertical",
            "At cold misty dawn, the horrified photographer staring at his glowing camera viewfinder under the empty ancient banyan tree, atmospheric thriller, 9:16 vertical",
        ],
    },
    {
        "slug": "cuon-nhat-ky-duoi-van-san",
        "title": "Cuốn nhật ký giấu dưới tấm ván sàn phòng cũ",
        "genre": "Tâm linh",
        "character_bible": "Vy, a young Vietnamese woman in a dark cardigan holding a flashlight in an old wooden attic, and a motionless dark shadow standing behind her",
        "script": (
            "Khi thuê nhà cổ bằng gỗ, nếu phát hiện một tấm ván sàn bị lỏng bất thường, đừng tò mò cạy lên lúc nửa đêm. "
            "Trong lúc dọn dẹp căn gác mái, Vy vô tình giẫm trúng miếng ván kêu cọt kẹt và lôi ra được một cuốn sổ bọc vải sờn rách. "
            "Trang đầu tiên viết bằng nét mực tím đã nhòe ghi lại lịch sinh hoạt của người thuê trước, từng giờ từng phút đều trùng khớp lạ lùng với thói quen của Vy. "
            "Cô rùng mình lật nhanh tới trang cuối cùng được viết cách đây đúng năm năm. "
            "Dòng chữ cuối run rẩy viết: Hôm nay tôi nhận ra người sống cùng tôi trong gác mái không phải cái bóng của mình, vì nó không bao giờ chớp mắt. "
            "Ngay lúc đó, ngọn đèn bàn trên gác mái bỗng phụt tắt trong tiếng gió rít qua khe gỗ. Theo dõi kênh để nghe phần tiếp theo."
        ),
        "scenes": [
            "Vy, a young Vietnamese woman in a dark cardigan, kneeling on old dusty wooden attic floorboards prying open a loose plank with a dim flashlight, 9:16 vertical",
            "Close shot of Vy trembling hands flipping through a weathered cloth-bound diary beside a flickering tungsten lamp in deep midnight shadows, 9:16 vertical",
            "Over-the-shoulder shot of Vy freezing mid-page as a tall dark motionless silhouette slowly takes shape in the dim corner behind her without blinking, 9:16 vertical",
            "The desk lamp suddenly snapping out plunging Vy and the quiet wooden attic into cold blue moonlight through slanted shutters, analog horror cinema, 9:16 vertical",
        ],
    },
    {
        "slug": "bup-be-go-trong-tu-kinh",
        "title": "Con búp bê gỗ luôn quay mặt về phía cửa sổ",
        "genre": "Truyền thuyết đô thị",
        "character_bible": "Tuan, a young Vietnamese man in a dark sweater, his younger sister in pajamas, and an eerie carved dark wooden antique doll",
        "script": (
            "Đồ vật cổ mua từ chợ đồ cũ đôi khi mang theo thói quen kỳ lạ của chủ nhân trước kia. "
            "Tuấn mua tặng em gái một con búp bê chạm khắc bằng gỗ sẫm màu trong chuyến du lịch vùng cao đầy sương mù. "
            "Ngày đầu tiên đặt lên kệ sách, con búp bê quay mặt vào trong tường khiến căn phòng bỗng trở nên lạnh lẽo lạ thường. "
            "Sáng hôm sau thức dậy, mọi người đều thấy nó đã tự xoay lưng, đôi mắt gỗ vô hồn hướng thẳng ra phía cửa sổ phòng ngủ. "
            "Nghĩ là ai đó đùa nghịch, Tuấn thử đặt một vạch phấn nhỏ dưới đế gỗ rồi khóa chặt cửa phòng suốt cả ngày. "
            "Đến tối mở cửa bước vào, vạch phấn vẫn còn nguyên vẹn nhưng con búp bê đã biến mất khỏi kệ, chỉ còn nằm lặng lẽ ngay dưới gối. "
            "Theo dõi kênh để nghe tiếp chuyện rùng rợn mỗi tối."
        ),
        "scenes": [
            "Tuan, a young Vietnamese man in a dark sweater, walking through a foggy highland antique market at dusk picking up a small carved dark wooden doll, 9:16 vertical",
            "In a dim quiet bedroom at night, Tuan younger sister sleeping peacefully while the carved wooden doll sits on a high shelf facing straight toward the wall, 9:16 vertical",
            "Close eerie shot of Tuan drawing a white chalk line on the shelf around the wooden doll base as the doll glassy eyes stare coldly toward the moonlit window, 9:16 vertical",
            "Tuan slowly opening the locked bedroom door in midnight shadow, gasping as the chalk circle on the empty shelf remains unbroken while the doll silhouette peeks from the pillow, 9:16 vertical",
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
    """Generate 4 chronological Holo-style 2D cartoon horror scenes with characters."""
    lower = text.lower()
    if any(k in lower for k in ("làng", "thôn", "rừng", "cây", "đồi", "miếu", "chùa", "mộ", "cổng")):
        setting_1 = "a quiet Vietnamese rural dirt lane beside an old bamboo gate and tile-roof house at twilight"
        setting_2 = "dim misty backyard beneath dark village trees"
    elif any(k in lower for k in ("nhà", "biệt thự", "phòng", "gác", "cửa", "gương", "tầng", "giường")):
        setting_1 = "a dim Vietnamese wooden-framed room with barred window looking out to the street"
        setting_2 = "a shadowy indoor room beside a wooden bed and antique wardrobe"
    else:
        setting_1 = "a narrow quiet Vietnamese neighborhood alley with weathered concrete walls at dusk"
        setting_2 = "a dark deserted street corner under a faint flickering light"

    return _apply_holo_2d_style(
        [
            f"Opening shot: {character_bible}. The round-headed 2D cartoon protagonist stands cautiously inside {setting_1}, clean black ink outlines, muted desaturated colors, 9:16 vertical",
            f"Encounter shot: Close medium 2D cartoon shot as the protagonist turns wide-eyed in surprise while a shadowy mysterious figure with glowing eyes peeks behind {setting_2}, 9:16 vertical",
            f"Climax shot: The eerie 2D cartoon figure leans close in dim shadow whispering while the wide-eyed protagonist freezes motionless, clean flat comic shading, 9:16 vertical",
            f"Ending shot: The 2D cartoon protagonist stands quietly near a closed wooden door or window while the mysterious figure silhouette lingers outside in dark mist, 9:16 vertical",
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
                    if not topic_hint and not any(k in haystack for k in _HORROR_RELEVANCE_KEYWORDS):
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
    character_bible = f"{lead_desc}, and {entity_desc}"

    # Keep only the first concise legend sentence cleanly without textbook clutter
    first_sent = re.split(r"(?<=[.!?])\s+", summary)[0].strip()
    if len(first_sent.split()) > 34:
        first_sent = " ".join(first_sent.split()[:32]).rstrip(",;") + "."

    voice_script = (
        f"Hồi nhỏ tôi từng không tin lời người lớn dặn về {title}. "
        f"Người trong xóm kể rằng, {first_sent[0].lower() + first_sent[1:] if len(first_sent) > 1 else first_sent} "
        f"Trưa hôm đó lúc hơn một giờ, khi cả nhà ngủ say, tôi lén ra sát cửa sổ nhìn ra ngõ vắng. "
        f"Không khí bỗng lạnh đi lạ thường rồi có tiếng thì thầm ngay sát bên tai: Đừng mở cửa nhé con. "
        f"Tôi giật mình ngoái lại thì thấy ngoài song cửa có một bóng người đứng im nhìn thẳng vào giường mình tự bao giờ. "
        f"Từ hôm đó trở đi, cứ trưa nào nghe tiếng động ngoài ngõ là cả nhà tôi lại ra đóng chặt cổng."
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
                f"Bạn đã từng nghe câu chuyện rùng rợn về {topic_hint} lúc nửa đêm chưa? "
                f"Hôm đó hơn hai giờ sáng, Minh đang bước qua khu hành lang cũ tối om thì bỗng thấy ánh đèn chớp tắt liên hồi xoay quanh {topic_hint}. "
                f"Cậu giơ đèn pin soi kỹ về phía góc tối và bàng hoàng nhận ra có một bóng người áo trắng đứng im lìm quay lưng lại. "
                f"Khi Minh vừa lùi bước, bóng người ấy chậm rãi ngoái đầu lại rồi thì thầm gọi đúng tên cậu trong tiếng gió lạnh buốt. "
                f"Sáng hôm sau, tất cả hàng xóm đều nhắc Minh đừng bao giờ nhắc lại {topic_hint} sau mười hai giờ đêm. "
                f"Theo dõi kênh để nghe tiếp phần giải mã tối mai."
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

