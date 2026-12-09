"""Centralized CSS and XPath selectors for TikTok Shop, Google Flow, and TikTok Studio.

Keeping all UI selectors in one file makes maintenance quick whenever target web apps
update their DOM structure. Lists represent fallback candidates tried in order.
"""

from __future__ import annotations


class TikTokShopSelectors:
    """Selectors for TikTok Shop Affiliate Marketplace & Product Pages."""

    MARKETPLACE_URLS = [
        "https://affiliate.tiktok.com/product/marketplace",
        "https://seller-vn.tiktok.com/affiliate/marketplace",
        "https://www.tiktok.com/creator/affiliate/marketplace",
    ]

    # Search / Category Filter
    CATEGORY_FILTER_TRIGGER = [
        "button:has-text('Ngành hàng')",
        "button:has-text('Category')",
        "[data-testid='category-filter']",
        "div[class*='category'] button",
    ]
    SEARCH_INPUT = [
        "input[placeholder*='Tìm kiếm']",
        "input[placeholder*='Search']",
        "input[type='search']",
    ]
    HIGH_COMMISSION_SORT = [
        "button:has-text('Hoa hồng cao')",
        "button:has-text('Highest commission')",
        "div:has-text('Hoa hồng') >> nth=0",
        "[data-testid='sort-commission']",
    ]

    # Product Cards in Marketplace Grid
    PRODUCT_CARD = [
        "[data-testid='product-card']",
        "div[class*='ProductCard']",
        "div[class*='product-card']",
        "a[href*='/product/']",
    ]
    CARD_TITLE = [
        "[data-testid='product-title']",
        "div[class*='title']",
        "span[class*='title']",
        "h3",
    ]
    CARD_RATING = [
        "[data-testid='product-rating']",
        "span[class*='rating']",
        "div[class*='star']",
    ]
    CARD_COMMISSION = [
        "span[class*='commission']",
        "div[class*='commission']",
        "span:has-text('%')",
    ]
    CARD_LINK = [
        "a[href*='product']",
        "a[href*='id=']",
    ]

    # Product Detail Page / Modal Images
    DETAIL_IMAGE = [
        "div[class*='gallery'] img",
        "div[class*='swiper'] img",
        "div[class*='carousel'] img",
        "img[src*='tiktokcdn']",
        "img[src*='ibyteimg']",
    ]
    DETAIL_TITLE = [
        "h1",
        "[data-testid='pdp-title']",
        "div[class*='product-title']",
    ]

    # Auth / Captcha Guards
    LOGIN_INDICATOR = [
        "input[name='username']",
        "button:has-text('Đăng nhập')",
        "button:has-text('Log in')",
    ]
    CAPTCHA_INDICATOR = [
        "#captcha-verify-image",
        "div[id*='captcha']",
        "div[class*='captcha']",
        "iframe[src*='captcha']",
    ]


class GoogleFlowSelectors:
    """Selectors for Google Flow (flow.google.com & labs.google/fx/tools/flow)."""

    # Image upload (Frames to Video / Agentic Flow media menu)
    MODE_FRAMES_TO_VIDEO = [
        "button:has-text('Frames to Video')",
        "button:has-text('Image to Video')",
        "[role='tab']:has-text('Frames')",
    ]
    UPLOAD_TRIGGER = [
        "button[aria-label*='Thêm thành phần']",
        "button[aria-label*='Trình đơn thêm nội dung']",
        "button[aria-label*='Add image']",
        "button[aria-label*='Upload']",
        "button:has-text('Upload')",
        "div[class*='upload'] button",
    ]
    UPLOAD_MENU_FILE_OPTION = [
        "button:has-text('Tải nội dung nghe nhìn lên')",
        "button:has-text('Upload media')",
        "div[role='menuitem']:has-text('Tải')",
        "div[role='menuitem']:has-text('Upload')",
    ]
    FILE_INPUT = [
        "input[type='file'][accept*='image']",
        "input[type='file']",
    ]
    UPLOAD_CONFIRM_CROP = [
        ".cdk-overlay-container button:has-text('Tôi đồng ý')",
        ".cdk-overlay-container button:has-text('I agree')",
        ".cdk-overlay-container button:has-text('Agree')",
        ".cdk-overlay-container button:has-text('Crop and Save')",
    ]

    # Model selection -> Veo 3.1 - Fast (classic dropdown or Agent Settings panel)
    AGENT_SETTINGS_BUTTON = [
        "button[aria-label='Cài đặt tác nhân']",
        "button[aria-label*='Agent settings']",
    ]
    AGENT_ASK_NEVER = [
        "button[role='radio']:has-text('Không bao giờ')",
        "button[role='radio']:has-text('Never')",
    ]
    AGENT_VIDEO_DEFAULTS_BUTTON = [
        "button:has-text('Chế độ mặc định cho video')",
        "button:has-text('Video defaults')",
        "button:has-text('Default video')",
    ]
    AGENT_BACK_BUTTON = [
        "button[aria-label='Quay lại']",
        "button[aria-label='Back']",
        "button:has-text('arrow_back')",
        "button:has-text('Xong')",
        "button[aria-label='Đóng']",
        "button[aria-label='Close']",
    ]
    MODEL_DROPDOWN = [
        "button:has-text('Omni')",
        "button[aria-label*='Model']",
        "button:has-text('Veo')",
        "div[role='combobox']",
        "button[aria-haspopup='listbox']",
    ]
    MODEL_OPTION_VEO_31_FAST = [
        "text=Veo 3.1 - Fast",
        "[role='option']:has-text('Veo 3.1 - Fast')",
        "[role='menuitem']:has-text('Veo 3.1 - Fast')",
        "li:has-text('Veo 3.1 - Fast')",
        "button:has-text('Veo 3.1 - Fast')",
    ]
    MODEL_OPTION_FALLBACK = [
        "button:has-text('Veo 3.1 - Lite')",
        "[role='option']:has-text('Veo 3.1 - Lite')",
        "[role='menuitem']:has-text('Veo 3.1 - Lite')",
        "text=Veo 3.1 - Lite",
        "button:has-text('Omni 1.2 Flash')",
        "[role='option']:has-text('Omni 1.2 Flash')",
        "text=Omni 1.2 Flash",
    ]
    ASPECT_RATIO_9_16 = [
        "button:has-text('9:16')",
        "[role='option']:has-text('9:16')",
        "[role='menuitem']:has-text('9:16')",
    ]

    # Prompt & Generate
    NEW_CHAT_BUTTON = [
        "button[aria-label*='Cuộc trò chuyện mới']",
        "button[aria-label*='Phiên mới']",
        "button[aria-label*='New chat']",
        "button[aria-label*='New session']",
        "button:has-text('add_comment')",
        "button:has-text('edit_square')",
    ]
    PROMPT_INPUT = [
        "div[role='textbox'][aria-label*='Bạn muốn tạo gì']",
        "div[contenteditable='true'][role='textbox']",
        "textarea[placeholder*='Describe']",
        "textarea[placeholder*='prompt']",
        "textarea[aria-label*='Prompt']",
        "textarea",
    ]
    GENERATE_BUTTON = [
        "button[aria-label*='Bắt đầu tạo']",
        "button[aria-label*='Generate']",
        "button[aria-label*='Create']",
        "button:has-text('Generate')",
        "button:has-text('Create')",
        "button[type='submit']",
    ]
    CONFIRM_CREATE_BUTTON = [
        "[role='radio']:has-text('Luôn phê duyệt trong dự án'):not(.read-only)",
        "[role='radio']:has-text('Always approve in project'):not(.read-only)",
        "[role='radio']:has-text('Phê duyệt'):not(.read-only)",
        "[role='radio']:has-text('Approve'):not(.read-only)",
        "button:has-text('Luôn phê duyệt trong dự án')",
        "button:has-text('Phê duyệt')",
        "button:has-text('Approve')",
        "button:has-text('Tạo video')",
        "button:has-text('Proceed')",
    ]

    # Output Video & Download
    VIDEO_TAB_BUTTON = [
        "button:has-text('videocam'):has-text('Video')",
        "button:has-text('Video')",
        "button:has-text('Videos')",
    ]
    VIDEO_THUMBNAIL_IMG = [
        "img[src*='/asb/']",
    ]
    RENDERING_SPINNER = [
        "[role='progressbar']",
        "div:has-text('Generating')",
        "span:has-text('Đang tạo')",
    ]
    VIDEO_ELEMENT = [
        "video[src*='flow-content.google']",
        "video[src]",
        "video source[src]",
    ]
    DOWNLOAD_BUTTON = [
        "button[aria-label*='Tải nội dung nghe nhìn xuống']",
        "button[aria-label*='Tải xuống']",
        "button:has-text('Tải xuống')",
        "button[aria-label*='Download']",
        "a[download]",
        "button:has-text('Download')",
        "button[title*='Download']",
    ]
    DOWNLOAD_QUALITY_720P = [
        "button:has-text('720p')",
        "[role='menuitem']:has-text('720p')",
        "button:has-text('1080p')",
        "[role='menuitem']:has-text('1080p')",
    ]

    # Auth / Error Guards
    LOGIN_INDICATOR = [
        "a:has-text('Sign in')",
        "button:has-text('Sign in')",
        "a:has-text('Đăng nhập')",
        "button:has-text('Đăng nhập')",
        "input[type='email']",
    ]
    ERROR_BANNER = [
        "[role='alert']",
        "text=Đã xảy ra lỗi",
        "div:has-text('Something went wrong')",
        "div:has-text('violates our policies')",
    ]
    RETRY_BUTTON = [
        "button:has-text('Thử lại')",
        "button:has-text('Retry')",
    ]
    OUT_OF_CREDITS = [
        "text=đã hết tín dụng",
        "text=You have run out",
        "text=You're out of",
        "text=No credits",
        "text=Insufficient credits",
    ]
    LOW_CREDITS_WARNING = [
        "text=sắp dùng hết tín dụng",
        "text=running low on",
    ]


class TikTokStudioSelectors:
    """Selectors for TikTok Studio Upload & Affiliate Product Linking."""

    UPLOAD_URL = "https://www.tiktok.com/tiktokstudio/upload?lang=vi-VN"

    # File upload
    FILE_INPUT = [
        "input[type='file'][accept*='video']",
        "input[type='file']",
    ]
    UPLOAD_PROGRESS_COMPLETE = [
        "div:has-text('Uploaded')",
        "div:has-text('Đã tải lên')",
        "span:has-text('100%')",
        "div[class*='upload-success']",
        "video",
    ]

    # Caption editor
    CAPTION_EDITOR = [
        "div.public-DraftEditor-content[contenteditable='true']",
        "div[contenteditable='true'][role='textbox']",
        "div[aria-label*='Caption'][contenteditable='true']",
        "div[aria-label*='Chú thích'][contenteditable='true']",
    ]

    # Add Link -> Product (Affiliate Cart)
    ADD_LINK_BUTTON = [
        "button:has-text('Thêm liên kết')",
        "button:has-text('Add link')",
        "div[role='button']:has-text('Thêm liên kết')",
        "div[role='button']:has-text('Add link')",
    ]
    LINK_TYPE_PRODUCT = [
        "div[role='menuitem']:has-text('Sản phẩm')",
        "div[role='menuitem']:has-text('Product')",
        "li:has-text('Sản phẩm')",
        "li:has-text('Product')",
        "button:has-text('Sản phẩm')",
        "button:has-text('Product')",
        "span:has-text('Sản phẩm')",
        "span:has-text('Product')",
    ]
    PRODUCT_MODAL_NEXT = [
        "div[role='dialog'] button:has-text('Tiếp')",
        "div[role='dialog'] button:has-text('Next')",
    ]
    PRODUCT_SEARCH_INPUT = [
        "div[role='dialog'] input[placeholder*='Tìm']",
        "div[role='dialog'] input[placeholder*='Search']",
        "div[role='dialog'] input[type='text']",
        "input[placeholder*='ID']",
    ]
    PRODUCT_SEARCH_BUTTON = [
        "div[role='dialog'] button:has-text('Tìm kiếm')",
        "div[role='dialog'] button:has-text('Search')",
        "div[role='dialog'] button[aria-label*='Search']",
    ]
    PRODUCT_ROW = [
        "div[role='dialog'] table tbody tr",
        "div[role='dialog'] div[class*='product-item']",
        "div[role='dialog'] div[class*='ProductItem']",
        "div[role='dialog'] label[class*='radio']",
    ]
    PRODUCT_SELECT_RADIO = [
        "input[type='radio']",
        "input[type='checkbox']",
        "button:has-text('Chọn')",
        "button:has-text('Select')",
        "button:has-text('Thêm')",
        "button:has-text('Add')",
    ]
    PRODUCT_MODAL_ADD_CONFIRM = [
        "div[role='dialog'] button:has-text('Thêm')",
        "div[role='dialog'] button:has-text('Add')",
        "div[role='dialog'] button:has-text('Tiếp')",
        "div[role='dialog'] button:has-text('Next')",
        "div[role='dialog'] button:has-text('Xác nhận')",
        "div[role='dialog'] button:has-text('Confirm')",
    ]
    PRODUCT_ATTACHED_BADGE = [
        "div:has-text('Sản phẩm đã thêm')",
        "span:has-text('Sản phẩm')",
        "div[class*='anchor'] span",
        "div[class*='product-tag']",
    ]

    # Onboarding / Joyride Overlays
    OVERLAY_DISMISS_BUTTON = [
        "#react-joyride-portal button[data-action='skip']",
        "#react-joyride-portal button[data-action='close']",
        "#react-joyride-portal button:has-text('Đã hiểu')",
        "#react-joyride-portal button:has-text('Got it')",
        "#react-joyride-portal button:has-text('Bỏ qua')",
        "#react-joyride-portal button:has-text('Skip')",
        "#react-joyride-portal button:has-text('Đóng')",
        "#react-joyride-portal button:has-text('Close')",
        "button:has-text('Đã hiểu')",
        "button:has-text('Got it')",
    ]

    # Publish / Save Draft
    SAVE_DRAFT_BUTTON = [
        "button:has-text('Lưu bản nháp')",
        "button:has-text('Lưu nháp')",
        "button:has-text('Save draft')",
        "button:has-text('Nháp')",
        "button:has-text('Draft')",
    ]
    POST_BUTTON = [
        "button[data-e2e='post_video_button']",
        "button:has-text('Đăng')",
        "button:has-text('Post')",
    ]
    CONFIRM_POST_MODAL_BUTTON = [
        "div[role='dialog'] button:has-text('Đăng')",
        "div[role='dialog'] button:has-text('Post now')",
        "div[role='dialog'] button:has-text('Post')",
    ]
    POST_SUCCESS_INDICATOR = [
        "div:has-text('Video của bạn đang được tải lên')",
        "div:has-text('Your video is being uploaded')",
        "div:has-text('Manage your posts')",
        "div:has-text('Quản lý bài đăng')",
        "button:has-text('Upload another video')",
        "button:has-text('Tải lên video khác')",
    ]

    # Auth / Captcha Guards
    LOGIN_INDICATOR = [
        "button:has-text('Đăng nhập')",
        "button:has-text('Log in')",
        "a[href*='/login']",
    ]
    CAPTCHA_INDICATOR = [
        "#captcha-verify-image",
        "div[id*='captcha']",
        "div[class*='captcha']",
        "iframe[src*='captcha']",
    ]

