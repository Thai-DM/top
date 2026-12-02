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
    """Selectors for Google Flow (labs.google/fx/tools/flow)."""

    # Image upload (Frames to Video / Ingredients)
    MODE_FRAMES_TO_VIDEO = [
        "button:has-text('Frames to Video')",
        "button:has-text('Image to Video')",
        "[role='tab']:has-text('Frames')",
    ]
    UPLOAD_TRIGGER = [
        "button[aria-label*='Add image']",
        "button[aria-label*='Upload']",
        "button:has-text('Upload')",
        "div[class*='upload'] button",
    ]
    FILE_INPUT = [
        "input[type='file'][accept*='image']",
        "input[type='file']",
    ]
    UPLOAD_CONFIRM_CROP = [
        "button:has-text('Crop and Save')",
        "button:has-text('Save')",
        "button:has-text('Done')",
    ]

    # Model selection -> Veo 3.1 - Fast
    MODEL_DROPDOWN = [
        "button[aria-label*='Model']",
        "button:has-text('Veo')",
        "div[role='combobox']",
        "button[aria-haspopup='listbox']",
    ]
    MODEL_OPTION_VEO_31_FAST = [
        "[role='option']:has-text('Veo 3.1 - Fast')",
        "[role='menuitem']:has-text('Veo 3.1 - Fast')",
        "li:has-text('Veo 3.1 - Fast')",
        "button:has-text('Veo 3.1 - Fast')",
        "div:has-text('Veo 3.1 - Fast')",
    ]

    # Prompt & Generate
    PROMPT_INPUT = [
        "textarea[placeholder*='Describe']",
        "textarea[placeholder*='prompt']",
        "textarea[aria-label*='Prompt']",
        "div[contenteditable='true'][role='textbox']",
        "textarea",
    ]
    GENERATE_BUTTON = [
        "button[aria-label*='Generate']",
        "button[aria-label*='Create']",
        "button:has-text('Generate')",
        "button:has-text('Create')",
        "button[type='submit']",
    ]

    # Output Video & Download
    RENDERING_SPINNER = [
        "[role='progressbar']",
        "div:has-text('Generating')",
        "span:has-text('Generating')",
    ]
    VIDEO_ELEMENT = [
        "video[src]",
        "video source[src]",
    ]
    DOWNLOAD_BUTTON = [
        "button[aria-label*='Download']",
        "a[download]",
        "button:has-text('Download')",
        "button[title*='Download']",
    ]

    # Auth / Error Guards
    LOGIN_INDICATOR = [
        "a:has-text('Sign in')",
        "button:has-text('Sign in')",
        "input[type='email']",
    ]
    ERROR_BANNER = [
        "[role='alert']",
        "div:has-text('Something went wrong')",
        "div:has-text('violates our policies')",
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

    # Publish / Save Draft
    SAVE_DRAFT_BUTTON = [
        "button:has-text('Lưu bản nháp')",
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

