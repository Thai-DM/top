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
            "Kịch bản kể chuyện kinh dị tiếng Việt 110-145 chữ (~40-50s đọc chậm trầm), "
            "không markdown/emoji, gồm Hook 3s gây tò mò -> Bối cảnh -> Twist rùng rợn -> Câu kết."
        )
    )
    scene_prompts: List[str] = Field(
        description=(
            "3-4 English dark cinematic 9:16 visual prompts (<35 words each, eerie fog, moonlight, "
            "shadowy silhouettes, vintage Vietnamese village or dim apartment, NO explicit gore)."
        )
    )
    tiktok_caption: str = Field(
        description="Caption dưới 150 ký tự kèm 4-5 hashtag kể chuyện kinh dị."
    )


_STORY_SYSTEM_PROMPT = (
    "Bạn là biên kịch kênh TikTok kể chuyện kinh dị, tâm linh và dị bản cổ tích nổi tiếng (phong cách Holo - Kinh Dị).\n"
    "Hãy sáng tác 1 câu chuyện ngắn mới hoàn toàn bằng tiếng Việt, hấp dẫn và ám ảnh:\n"
    "1. voice_script: Dài 115-145 chữ, văn phong kể chuyện đêm khuya chậm rãi, kịch tính. "
    "3 giây đầu phải có câu Hook kéo người xem ở lại. Giữa truyện đẩy cao trào tâm lý, cuối truyện có Twist lạnh gáy "
    "và câu kết mời người xem follow nghe phần sau. Không dùng emoji, dấu sao hay ký hiệu markdown.\n"
    "2. scene_prompts: 4 mô tả cảnh tiếng Anh (<32 từ/cảnh) theo đúng diễn biến truyện, phong cách dark cinematic, "
    "analog horror, sương mù, ánh trăng, bóng tối, tỷ lệ dọc 9:16. Tuyệt đối không mô tả máu me bạo lực lộ liễu "
    "để không vi phạm bộ lọc an toàn của Google Flow.\n"
    "3. tiktok_caption: Dưới 150 ký tự, có 4-5 hashtag như #kechuyenkinhdi #tamlinh #dibancotich #chuyenma #xuhuong."
)


# Curated zero-key library of 14 distinct @hlkinhdi-style Vietnamese horror stories
_CURATED_STORIES: List[Dict[str, object]] = [
    {
        "slug": "di-ban-tam-cam-chiec-khung-cui",
        "title": "Dị bản Tấm Cám: Tiếng khung cửi nửa đêm",
        "genre": "Dị bản cổ tích",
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
            "Eerie dark ancient Vietnamese wooden palace corridor at midnight, flickering oil lamp casting long shadows, drifting mist, moody analog horror cinematic, 9:16 vertical",
            "Shadowy silhouette of a woman in traditional brown tunic beside an old wooden weaving loom in a dim dusty room, cold moonlight through lattice window, dark cinematic, 9:16",
            "Close up of pale moonlight illuminating translucent white silk threads swaying slowly in dark empty room, eerie unsettling atmosphere, shallow depth of field, 9:16",
            "Half-open ancient wooden door with eerie warm candle flicker inside darkness, subtle fog creeping across stone floor, suspenseful dark fantasy cinema, 9:16",
        ],
    },
    {
        "slug": "truyen-thuyet-ba-tam-thuoc-ngo-vang",
        "title": "Bà Tám Thước ở con hẻm cuối làng",
        "genre": "Truyền thuyết đô thị",
        "script": (
            "Nếu nửa đêm bạn nghe thấy tiếng cười trầm đục vang lên từ trên cao ngang mái nhà, tuyệt đối đừng ngước lên nhìn. "
            "Tương truyền ở những vùng quê hẻo lánh có một bóng hình cao hơn hai mét rưỡi, mặc áo trắng dài lê thê và đội chiếc nón rộng vành che kín mặt. "
            "Bà ta chỉ xuất hiện sau mười một giờ đêm bên những bức tường rào cũ kỹ, đứng im lìm không nhúc nhích như một cái cây khô. "
            "Kỳ quái nhất là khi người đi đường vô tình chạm mắt, ngày hôm sau họ sẽ liên tục nghe tiếng bước chân chậm rãi đi vòng quanh nhà mình suốt bảy đêm liền. "
            "Đêm thứ bảy, tiếng bước chân dừng hẳn ngay trước cửa sổ phòng ngủ, kèm theo tiếng gõ nhẹ ba nhịp. "
            "Bình luận con số bạn sợ nhất lúc nửa đêm và theo dõi kênh để nghe phần giải mã."
        ),
        "scenes": [
            "Dark deserted rural Vietnamese alleyway at night, old moss-covered wall under dim yellow streetlight, thick creeping fog, analog horror atmosphere, 9:16 vertical",
            "Tall eerie silhouette wearing long white flowing robe and wide hat standing still behind a rustic wooden fence in mist, low angle shot, dark horror cinema, 9:16",
            "Dimly lit rural bedroom window at midnight with pale moonlight and faint swaying tree shadows outside glass, tense atmospheric horror, 9:16",
            "Rain-slicked empty village path at midnight with distant flickering lantern disappearing into darkness, moody gothic mist, 9:16",
        ],
    },
    {
        "slug": "thang-may-luc-ba-gio-sang",
        "title": "Tầng không tồn tại lúc 3 giờ sáng",
        "genre": "Truyền thuyết đô thị",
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
            "Dimly lit old concrete apartment elevator interior with flickering fluorescent overhead light, eerie green-gray color grading, analog horror cinema, 9:16 vertical",
            "Elevator metal doors slowly opening onto a pitch-dark endless hallway covered in subtle mist, cold blue ambient glow, suspenseful cinematic, 9:16",
            "Close up of vintage metallic elevator button panel flickering in darkness with glowing red numbers, unsettling horror mood, 9:16",
            "Long shadowy apartment corridor at 3am with one distant dying ceiling bulb casting harsh shadows, moody dark thriller film still, 9:16",
        ],
    },
    {
        "slug": "chiec-guong-doi-dien-giuong-ngu",
        "title": "Chiếc gương cũ ở phòng trọ giá rẻ",
        "genre": "Tâm linh",
        "script": (
            "Người xưa luôn kiêng kỵ đặt gương soi thẳng vào giường ngủ, nhưng Lan chỉ cười trừ vì nghĩ đó là mê tín. "
            "Khi thuê được căn phòng trọ rẻ bất ngờ, cô giữ lại luôn chiếc tủ gỗ gắn gương lớn của chủ cũ để tiết kiệm chi phí. "
            "Ba đêm đầu mọi thứ vẫn yên bình, cho đến đêm thứ tư Lan tỉnh giấc lúc hai giờ sáng vì cảm giác có ai đang nhìn chằm chằm vào mình. "
            "Mắt nhắm mắt mở nhìn sang chiếc gương đối diện, cô thấy hình ảnh phản chiếu của chính mình đang ngồi thẳng dậy trên giường, dù cơ thể thật của Lan vẫn nằm bất động dưới chăn. "
            "Cái bóng trong gương chậm rãi nghiêng đầu sang một bên rồi giơ ngón tay ra hiệu im lặng. "
            "Sáng hôm sau dọn đi, Lan mới hay căn phòng này đã bỏ trống suốt hai năm. Nhấn theo dõi để nghe câu chuyện tiếp theo."
        ),
        "scenes": [
            "Dimly lit vintage small bedroom at 2am, an antique wooden wardrobe with a tall mirror facing the bed, cold moonlight, dark psychological horror, 9:16 vertical",
            "Moody close up of an antique slightly fogged mirror reflecting an empty dark room in blue midnight shadows, eerie cinematic lighting, 9:16",
            "Silhouette of a young woman sitting motionless in a dark room lit only by pale streetlamp glow through curtains, tense atmospheric thriller, 9:16",
            "Old dusty hallway outside a locked wooden apartment door with peeling paint and dim tungsten bulb, mysterious horror mood, 9:16",
        ],
    },
    {
        "slug": "di-ban-an-khe-tra-vang",
        "title": "Dị bản Ăn Khế Trả Vàng: Đảo hoang không có vàng",
        "genre": "Dị bản cổ tích",
        "script": (
            "Câu chuyện Ăn Khế Trả Vàng ai cũng thuộc lòng, nhưng ít ai tự hỏi vì sao con chim khổng lồ lại tốt bụng đến thế. "
            "Trong dị bản dân gian vùng biển, hòn đảo ngoài khơi không hề chứa châu báu tự nhiên mà là nơi tích tụ của cải từ những con tàu đắm mất tích. "
            "Con chim lạ thực chất đang tìm người thay thế mình gánh giữ lời nguyền trông coi kho báu giữa đại dương mù sương. "
            "Người em chỉ lấy một túi nhỏ nên thoát kiếp, còn người anh vì may túi mười hai gang quá nặng đã khiến con chim sải cánh đúng vào vùng xoáy nước đen ngòm. "
            "Người dân chài kể lại rằng đến những đêm giông bão, người ta vẫn thấy một người đàn ông ôm chặt chiếc túi vải rách ngồi trên mỏm đá giữa biển, "
            "miệng lẩm bẩm đếm từng đồng tiền vàng đã hóa thành sỏi đá lạnh lẽo. Follow kênh để khám phá thêm dị bản cổ tích."
        ),
        "scenes": [
            "Dark moody ancient Vietnamese village courtyard with a gnarled starfruit tree under stormy twilight clouds, cinematic dark folklore, 9:16 vertical",
            "Giant shadowy mythical bird silhouette soaring over a dark turbulent ocean shrouded in thick fog, dramatic moonlight, dark fantasy film, 9:16",
            "Mysterious dark sea cave filled with dull glinting ancient coins under pale eerie blue light, mist drifting across wet rocks, 9:16",
            "Lonely jagged black sea cliff at night surrounded by crashing dark waves and lightning flash in distance, haunting cinematic atmosphere, 9:16",
        ],
    },
    {
        "slug": "buc-anh-tap-the-thua-mot-nguoi",
        "title": "Bức ảnh kỷ yếu thừa một người đứng cuối",
        "genre": "Truyền thuyết đô thị",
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
            "Abandoned old school corridor on a rainy gray dusk, wet tiled floor reflecting dim overcast light, eerie nostalgic analog horror, 9:16 vertical",
            "Vintage analog film photograph lying on a dark wooden desk under a warm desk lamp, faint shadowy figure at the edge of frame, mystery thriller, 9:16",
            "Dark empty classroom with dusty wooden desks and pale moonlight streaming through barred windows, drifting dust motes, haunting cinema, 9:16",
            "Rain streaks on an old school window looking out into pitch black courtyard trees swaying in wind, moody atmospheric horror, 9:16",
        ],
    },
    {
        "slug": "chuyen-xe-buyt-cuoi-dem-mua",
        "title": "Chuyến xe buýt cuối cùng không có điểm dừng",
        "genre": "Truyền thuyết đô thị",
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
            "Lonely city bus stop at midnight in pouring rain under flickering orange streetlamp, thick mist, moody analog horror cinema, 9:16 vertical",
            "Dark interior of an old empty city bus at night looking down the aisle, rain droplets streaking across dark windows, eerie green tint, 9:16",
            "Driver seat of a vintage night bus with dark foggy road ahead illuminated by dim yellow headlights, suspenseful mystery thriller, 9:16",
            "Dark concrete tunnel entrance on a desolate midnight highway shrouded in mist, lonely red taillights fading away, atmospheric horror, 9:16",
        ],
    },
    {
        "slug": "di-ban-my-chau-trong-thuy",
        "title": "Dị bản Mỵ Châu - Trọng Thủy: Giếng ngọc không đáy",
        "genre": "Dị bản cổ tích",
        "script": (
            "Người đời vẫn nhớ về giếng ngọc Cổ Loa như biểu tượng của sự hối hận, nhưng truyền thuyết dân gian lại kể một góc khuất rợn người hơn. "
            "Tương truyền nước giếng nơi thành cổ chưa từng cạn dù qua hàng trăm năm hạn hán, và mặt nước luôn phẳng lặng đen kịt như gương soi. "
            "Người gác đền xưa kể lại rằng vào những đêm sương dày cuối thu, nếu đứng bên thành giếng lắng nghe sẽ thấy tiếng bước chân lướt nhẹ trên cỏ ướt. "
            "Đôi khi mặt nước bỗng gợn sóng từ dưới đáy sâu dù trời hoàn toàn lặng gió, hắt lên ánh sáng trắng lạnh của những chiếc lông ngỗng trôi dạt. "
            "Ai vô tình cúi xuống nhìn lâu quá ba nhịp thở sẽ thấy bóng mình dưới nước không còn đứng một mình nữa, mà có bàn tay lạnh buốt đặt lên vai. "
            "Theo dõi kênh để nghe tiếp những dị bản lịch sử đầy bí ẩn."
        ),
        "scenes": [
            "Ancient mossy stone well in a misty Vietnamese citadel courtyard at twilight, dark swirling fog, moody historical dark fantasy, 9:16 vertical",
            "Close up of dark still water inside an ancient stone well reflecting pale full moon and drifting white feathers, eerie cinematic lighting, 9:16",
            "Ancient wooden temple gate shrouded in thick night fog with flickering warm incense smoke and lanterns, mysterious folklore mood, 9:16",
            "Moonlit misty bamboo grove beside ancient earthen ramparts at midnight, silent shadowy atmosphere, dark cinematic film, 9:16",
        ],
    },
    {
        "slug": "tieng-go-cua-tang-bon",
        "title": "Tiếng gõ cửa ba nhịp mỗi 1 giờ sáng",
        "genre": "Tâm linh",
        "script": (
            "Nếu ở một mình và nghe tiếng gõ cửa ba nhịp chậm rãi lúc một giờ sáng, hãy nhìn qua mắt thần trước khi chạm vào tay nắm. "
            "Khi dọn vào căn hộ tầng bốn khu tập thể cũ, Khoa thấy hàng xóm đối diện luôn đóng kín cửa và dán một mảnh giấy đỏ nhỏ trên khung gỗ. "
            "Đêm thứ hai ở một mình, tiếng gõ cộc cộc cộc vang lên đều đặn ngoài hành lang đúng một giờ lẻ năm phút. "
            "Khoa rón rén bước ra nhìn qua lỗ mắt thần nhưng bên ngoài tối om không một bóng người, chỉ có bóng đèn hành lang tự bật rồi tắt ngấm. "
            "Sáng hôm sau gặp bác tổ trưởng, Khoa mới bàng hoàng biết căn hộ đối diện từng bị niêm phong suốt mười năm, và tiếng gõ ấy chỉ dừng lại khi người bên trong không bao giờ mở cửa trả lời. "
            "Follow kênh để đón nghe câu chuyện kinh dị tối mai."
        ),
        "scenes": [
            "Dim old apartment hallway at 1am with worn wooden doors and flickering ceiling fluorescent tube, dark atmospheric thriller, 9:16 vertical",
            "Close up of a brass door peephole on an old weathered wooden door in dim warm shadow, suspenseful horror cinema, 9:16",
            "Dark quiet living room at midnight with moonlight illuminating a closed front door and drifting dust, eerie stillness, 9:16",
            "Empty concrete stairwell descending into shadows at night with faint cold blue light from a high window, analog horror style, 9:16",
        ],
    },
    {
        "slug": "cay-da-dau-lang-khong-bong",
        "title": "Cây đa cổ thụ không bao giờ có bóng vào đêm trăng",
        "genre": "Tâm linh",
        "script": (
            "Người già ở vùng đồng bằng Bắc Bộ luôn dặn con cháu không được trú mưa dưới gốc đa cổ thụ sau khi mặt trời lặn. "
            "Cây đa đầu làng đã tồn tại hơn ba trăm năm, rễ phụ buông xuống chằng chịt như những tấm màn rủ che kín cả một góc miếu nhỏ. "
            "Điều kỳ lạ là vào những đêm trăng tròn sáng vằng vặc, mọi ngọn cỏ đều đổ bóng dài trên mặt đường đất, duy chỉ khoảng đất dưới tán đa lại tối đen đặc quánh. "
            "Một anh thợ ảnh từ thành phố về chụp tư liệu đã lén đặt máy quay timelapse hướng thẳng vào gốc đa suốt đêm rằm. "
            "Khi xem lại đoạn phim tua nhanh vào sáng hôm sau, anh lạnh gáy thấy hàng chục bóng trắng mờ ảo đứng vây quanh gốc cây từ lúc nửa đêm đến tận bình minh. "
            "Bạn có dám đi qua gốc đa cổ thụ một mình lúc 12 giờ đêm? Follow kênh nhé."
        ),
        "scenes": [
            "Ancient massive banyan tree with hanging aerial roots next to a small mossy shrine in rural Vietnam at night, thick fog, dark folklore cinema, 9:16 vertical",
            "Full moon glowing behind dark tangled banyan branches casting eerie silhouettes against misty night sky, atmospheric horror, 9:16",
            "Small weathered stone shrine with glowing red incense sticks in pitch-black rural night, drifting smoke, mysterious spiritual mood, 9:16",
            "Vintage camera tripod silhouette facing a misty dark village road under moonlight, analog horror aesthetic, 9:16",
        ],
    },
    {
        "slug": "cuon-nhat-ky-duoi-van-san",
        "title": "Cuốn nhật ký giấu dưới tấm ván sàn phòng cũ",
        "genre": "Tâm linh",
        "script": (
            "Khi thuê nhà cổ bằng gỗ, nếu phát hiện một tấm ván sàn bị lỏng bất thường, đừng tò mò cạy lên lúc nửa đêm. "
            "Trong lúc dọn dẹp căn gác mái, Vy vô tình giẫm trúng miếng ván kêu cọt kẹt và lôi ra được một cuốn sổ bọc vải sờn rách. "
            "Trang đầu tiên viết bằng nét mực tím đã nhòe ghi lại lịch sinh hoạt của người thuê trước, từng giờ từng phút đều trùng khớp lạ lùng với thói quen của Vy. "
            "Cô rùng mình lật nhanh tới trang cuối cùng được viết cách đây đúng năm năm. "
            "Dòng chữ cuối run rẩy viết: Hôm nay tôi nhận ra người sống cùng tôi trong gác mái không phải cái bóng của mình, vì nó không bao giờ chớp mắt. "
            "Ngay lúc đó, ngọn đèn bàn trên gác mái bỗng phụt tắt trong tiếng gió rít qua khe gỗ. Theo dõi kênh để nghe phần tiếp theo."
        ),
        "scenes": [
            "Old dark wooden attic room with slanted ceiling, dust motes in pale moonlight, mysterious moody thriller, 9:16 vertical",
            "Close up of a weathered old cloth-bound diary resting on dark wooden floorboards beside a flickering candle, eerie atmospheric lighting, 9:16",
            "Dimly lit wooden staircase leading up to a dark attic door left slightly ajar, creeping shadows, suspenseful cinema, 9:16",
            "Vintage tungsten desk lamp flickering off in a quiet dark study room at midnight, analog horror mood, 9:16",
        ],
    },
    {
        "slug": "bup-be-go-trong-tu-kinh",
        "title": "Con búp bê gỗ luôn quay mặt về phía cửa sổ",
        "genre": "Truyền thuyết đô thị",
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
            "Foggy highland antique market stall at dusk with dimly lit wooden carvings and vintage curiosities, dark mysterious aesthetic, 9:16 vertical",
            "Close up of an antique carved dark wooden doll sitting on a shadowy bookshelf under cold moonlight, unsettling horror atmosphere, 9:16",
            "Quiet dark bedroom window with sheer curtains billowing slightly in midnight breeze, eerie shadows on wooden floor, 9:16",
            "Dimly lit wooden bedroom doorway half open in silence at midnight, tense psychological horror cinema, 9:16",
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


def _build_scene_prompts_for_text(text: str) -> List[str]:
    """Select 4 policy-safe dark cinematic 9:16 Flow prompts matched to story keywords."""
    lower = text.lower()
    prompts: List[str] = []

    if any(k in lower for k in ("làng", "thôn", "rừng", "cây", "đồi", "núi")):
        prompts.append(
            "Misty abandoned rural village path surrounded by ancient gnarled trees at night under pale moonlight, dark folklore cinema, 9:16 vertical"
        )
    if any(k in lower for k in ("đường", "hầm", "đèo", "xe", "ga", "hẻm", "ngõ")):
        prompts.append(
            "Foggy deserted midnight road and dim flickering streetlamp leading into shadow, eerie analog horror shot, 9:16 vertical"
        )
    if any(k in lower for k in ("nhà", "biệt thự", "phòng", "gác", "khách sạn", "trường")):
        prompts.append(
            "Dimly lit dilapidated vintage wooden hallway at 3 AM, peeling paint and long creeping shadows, suspenseful thriller, 9:16 vertical"
        )
    if any(k in lower for k in ("gương", "ảnh", "mặt", "cô gái", "phụ nữ", "tóc")):
        prompts.append(
            "Antique weathered wooden mirror in a candlelit dark room showing faint drifting fog and subtle silhouette, moody horror cinema, 9:16 vertical"
        )
    if any(k in lower for k in ("chùa", "miếu", "đền", "mộ", "nghĩa", "bùa")):
        prompts.append(
            "Old mossy stone shrine with glowing red incense sticks in pitch-black mist, drifting smoke, mysterious spiritual mood, 9:16 vertical"
        )

    defaults = [
        "Dark misty alley illuminated by one flickering warm lantern under cold blue night sky, cinematic horror, 9:16 vertical",
        "Mysterious dark shadowy silhouette standing motionless inside swirling midnight fog, atmospheric thriller, 9:16 vertical",
        "Close up of a vintage oil lamp slowly dimming in an empty dark room, analog horror film grain, 9:16 vertical",
        "Half-open weathered wooden door revealing deep darkness and creeping mist on cold stone floor, suspenseful cinema, 9:16 vertical",
    ]
    for d in defaults:
        if len(prompts) >= 4:
            break
        prompts.append(d)
    return prompts[:4]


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
    """Wrap researched real-world legend facts into a 4-act @hlkinhdi narration."""
    slug = _slugify(title)
    if slug in used_slugs:
        slug = f"{slug}-v{len(used_slugs) + 1}"

    hooks = [
        f"Bạn đã bao giờ nghe qua truyền thuyết rùng rợn về {title} chưa?",
        f"Ít ai biết đằng sau cái tên {title} là một câu chuyện khiến người nghe phải lạnh gáy.",
        f"Nếu một ngày vô tình nhắc đến {title} lúc nửa đêm, bạn chắc chắn sẽ phải nhìn lại sau lưng mình.",
    ]
    twists = [
        "Những người từng đến gần nơi này kể rằng vào khoảng ba giờ sáng, không khí bỗng lạnh buốt lạ thường kèm theo tiếng bước chân chậm rãi dù xung quanh hoàn toàn vắng lặng.",
        "Điều khiến nhiều người ám ảnh nhất là dù thời gian trôi qua hàng chục năm, vẫn không ai dám kiểm chứng sự thật vào ban đêm vì những lời đồn kỳ quái chưa từng có lời giải.",
    ]
    outro = "Bạn có dám tìm hiểu sâu hơn về bí ẩn này lúc nửa đêm? Theo dõi kênh để nghe tiếp phần sau."
    voice_script = f"{random.choice(hooks)} {summary} {random.choice(twists)} {outro}"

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
        scene_prompts=_build_scene_prompts_for_text(f"{title} {summary}"),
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
            # Build a custom horror story variation tailored around the user's requested topic
            custom_slug = _slugify(f"custom-{topic_hint}-{random.randint(100, 999)}")
            script = (
                f"Có bao giờ bạn nghe người ta truyền tai nhau câu chuyện rùng rợn xoay quanh {topic_hint} chưa? "
                f"Mọi chuyện bắt đầu vào một đêm mưa gió lúc hơn mười một giờ, khi khu xóm cũ bỗng cúp điện tối om. "
                f"Trong ánh đèn pin chập chờn, những dấu hiệu kỳ lạ liên quan đến {topic_hint} bắt đầu xuất hiện ngày càng dày đặc. "
                f"Ban đầu ai cũng nghĩ chỉ là trùng hợp ngẫu nhiên, cho đến khi âm thanh thì thầm lạnh buốt vang lên ngay sau lưng lúc nửa đêm. "
                f"Sáng hôm sau, tất cả nhân chứng đều chọn cách giữ im lặng tuyệt đối và không bao giờ nhắc lại cái tên đó thêm một lần nào nữa. "
                f"Theo dõi kênh để nghe tiếp phần giải mã bí ẩn phía sau {topic_hint} vào tối mai."
            )
            caption = f"Bí ẩn về {topic_hint[:55]} - #kechuyenkinhdi #tamlinh #chuyenma #truyenngan #xuhuong"
            return StoryPlan(
                story_slug=custom_slug,
                title=f"Bí ẩn {topic_hint[:70]}",
                genre=settings.story_genre,
                voice_script=script,
                scene_prompts=[
                    "Dark misty Vietnamese alleyway at midnight under flickering dim orange streetlamp, moody analog horror cinematic, 9:16 vertical",
                    "Eerie shadowy silhouette standing motionless inside a dimly lit old room at midnight, cold moonlight, dark thriller, 9:16",
                    "Close up of flickering vintage candle or flashlight beam cutting through drifting fog in pitch darkness, suspenseful horror, 9:16",
                    "Half-open weathered wooden door revealing deep darkness and subtle creeping mist across cold stone floor, gothic cinema, 9:16",
                ],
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
        scene_prompts=list(chosen["scenes"]),  # type: ignore[arg-type]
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

