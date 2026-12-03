"""Pydantic data models for ManualForge Studio."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class LoginMode(str, Enum):
    AUTO_DETECT = "auto_detect"
    CUSTOM_SELECTORS = "custom_selectors"
    INTERACTIVE_MANUAL = "interactive_manual"
    CONNECTED_BROWSER = "connected_browser"
    NONE = "none"


class LanguageMode(str, Enum):
    BILINGUAL_SIDE_BY_SIDE = "bilingual_side"
    BILINGUAL_SEQUENTIAL = "bilingual_seq"
    ENGLISH_ONLY = "en"
    BANGLA_ONLY = "bn"


class ScreenshotMode(str, Enum):
    ANNOTATED = "annotated"
    CLEAN = "clean"
    BOTH = "both"
    NONE = "none"


class MarkupStyle(str, Enum):
    ROUND_CIRCLES_INSIDE = "round_circles_inside"
    ROUND_ARROW_COMMENT = "round_arrow_comment"
    ROUND_BADGES = "round_badges"
    ARROW_COMMENT = "arrow_comment"
    HIGHLIGHT_BOX = "highlight_box"


class ManualDetailLevel(str, Enum):
    DETAILED = "detailed"
    SUMMARY = "summary"


class ImageSizeMode(str, Enum):
    FULL_PAGE = "full_page"
    THREE_QUARTER = "three_quarter"
    HALF_PAGE = "half_page"


class TonePreset(str, Enum):
    END_USER = "end_user"
    ENTERPRISE_SOP = "enterprise_sop"
    TECHNICAL_ADMIN = "technical_admin"
    QUICK_START = "quick_start"


class ThemePreset(str, Enum):
    CORPORATE_BLUE = "corporate_blue"
    EXECUTIVE_SLATE = "executive_slate"
    MODERN_EMERALD = "modern_emerald"
    MINIMAL_PRINT = "minimal_print"


class PageCategory(str, Enum):
    LOGIN_AUTH = "Login & Authentication"
    DASHBOARD = "Dashboard & Overview"
    FORM_ENTRY = "Forms & Data Entry"
    DATA_TABLE = "Lists & Data Tables"
    REPORT_ANALYTICS = "Reports & Analytics"
    SETTINGS_ADMIN = "Settings & Administration"
    PROFILE_ACCOUNT = "Profile & Account"
    DETAIL_VIEW = "Detail & Record View"
    GENERAL = "General Module"


class LoginConfig(BaseModel):
    mode: LoginMode = LoginMode.AUTO_DETECT
    login_url: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None
    username_selector: Optional[str] = None
    password_selector: Optional[str] = None
    submit_selector: Optional[str] = None
    success_indicator: Optional[str] = None
    extra_headers: Dict[str, str] = Field(default_factory=dict)
    cookies_json: Optional[str] = None
    storage_state_path: Optional[str] = None
    cdp_endpoint: str = "http://127.0.0.1:9222"
    reuse_saved_session: bool = False
    capture_login_screen: bool = True
    wait_after_login_ms: int = 2000


class CrawlConfig(BaseModel):
    target_url: str
    auto_max_pages: bool = True
    max_pages: int = Field(default=60, ge=1, le=500)
    auto_max_depth: bool = True
    max_depth: int = Field(default=6, ge=0, le=20)
    same_origin_only: bool = True
    allow_subdomains: bool = True
    include_patterns: List[str] = Field(default_factory=list)
    exclude_patterns: List[str] = Field(
        default_factory=lambda: [
            "logout", "signout", "sign-out", "log-out",
            "delete", "remove", "destroy", "reset",
            "mailto:", "tel:", "javascript:", ".pdf", ".zip", ".exe"
        ]
    )
    danger_keywords: List[str] = Field(
        default_factory=lambda: [
            "delete", "remove", "drop", "truncate", "purge",
            "deactivate", "terminate", "revoke", "logout", "sign out",
            "মুছুন", "ডিলিট", "বাতিল", "লগআউট"
        ]
    )
    viewport_preset: str = "desktop"
    viewport_width: int = 1440
    viewport_height: int = 900
    device_scale_factor: float = 2.0
    full_page_screenshot: bool = True
    wait_after_load_ms: int = 1000
    explore_tabs: bool = True
    explore_modals: bool = True
    explore_dropdowns: bool = True
    auto_max_interactive: bool = True
    max_interactive_per_page: int = Field(default=6, ge=0, le=50)
    hide_cookie_banners: bool = True
    deduplicate_similar: bool = True
    browser_channel: str = "auto"  # auto, chrome, msedge, chromium
    headless: bool = True
    ignore_https_errors: bool = True
    gemini_api_key: Optional[str] = None
    gemini_model: str = "gemini-2.5-flash"


class BoundingBox(BaseModel):
    x: float
    y: float
    width: float
    height: float


class UIElementInfo(BaseModel):
    index: int
    included: bool = True
    tag: str
    role: str
    label: str
    element_type: str  # navigation, button, input, select, table, tab, search, card, alert, link
    selector: str = ""
    placeholder: str = ""
    required: bool = False
    bbox: Optional[BoundingBox] = None
    is_primary: bool = False
    description_en: str = ""
    description_bn: str = ""


class FormFieldInfo(BaseModel):
    name: str
    label: str
    field_type: str
    placeholder: str = ""
    required: bool = False
    included: bool = True
    options: List[str] = Field(default_factory=list)
    validation_hint: str = ""
    description_en: str = ""
    description_bn: str = ""


class TableInfo(BaseModel):
    title: str = ""
    headers: List[str] = Field(default_factory=list)
    row_count: int = 0
    included: bool = True
    has_search_or_filter: bool = False
    has_pagination: bool = False
    description_en: str = ""
    description_bn: str = ""


class ActionButtonInfo(BaseModel):
    label: str
    variant: str = "secondary"  # primary, secondary, danger, icon
    included: bool = True
    purpose_en: str = ""
    purpose_bn: str = ""


class PageDocContent(BaseModel):
    title_en: str
    title_bn: str
    summary_en: str
    summary_bn: str
    purpose_en: str
    purpose_bn: str
    prerequisites_en: List[str] = Field(default_factory=list)
    prerequisites_bn: List[str] = Field(default_factory=list)
    steps_en: List[str] = Field(default_factory=list)
    steps_bn: List[str] = Field(default_factory=list)
    tips_en: List[str] = Field(default_factory=list)
    tips_bn: List[str] = Field(default_factory=list)
    warnings_en: List[str] = Field(default_factory=list)
    warnings_bn: List[str] = Field(default_factory=list)
    ai_enhanced: bool = False


class PageCapture(BaseModel):
    id: str
    order_index: int = 0
    included: bool = True
    url: str
    path: str
    page_title: str
    h1_title: str = ""
    breadcrumbs: List[str] = Field(default_factory=list)
    category: PageCategory = PageCategory.GENERAL
    module_group: str = "Core Modules"
    depth: int = 0
    state_label: str = "Default View"
    parent_page_id: Optional[str] = None
    screenshot_clean_rel: Optional[str] = None
    screenshot_annotated_rel: Optional[str] = None
    screenshot_viewport_rel: Optional[str] = None
    viewport_css_width: int = 1440
    dom_signature: str = ""
    nav_items: List[str] = Field(default_factory=list)
    headings: List[str] = Field(default_factory=list)
    tabs_detected: List[str] = Field(default_factory=list)
    alerts_detected: List[str] = Field(default_factory=list)
    ui_elements: List[UIElementInfo] = Field(default_factory=list)
    form_fields: List[FormFieldInfo] = Field(default_factory=list)
    tables: List[TableInfo] = Field(default_factory=list)
    buttons: List[ActionButtonInfo] = Field(default_factory=list)
    doc: Optional[PageDocContent] = None
    captured_at: str = Field(default_factory=lambda: datetime.now().isoformat())


class ManualFilterConfig(BaseModel):
    language_mode: LanguageMode = LanguageMode.BILINGUAL_SIDE_BY_SIDE
    screenshot_mode: ScreenshotMode = ScreenshotMode.ANNOTATED
    markup_style: MarkupStyle = MarkupStyle.ROUND_ARROW_COMMENT
    detail_level: ManualDetailLevel = ManualDetailLevel.DETAILED
    image_size_mode: ImageSizeMode = ImageSizeMode.FULL_PAGE
    image_first_layout: bool = True
    one_ui_per_page: bool = False
    tone: TonePreset = TonePreset.END_USER
    theme: ThemePreset = ThemePreset.CORPORATE_BLUE
    cover_template: str = "cover_01"
    toc_template: str = "toc_01"
    page_size: str = "A4"  # A4 or Letter

    # Branding, Typography & Cover Metadata
    software_name: str = "Target Web Application"
    software_name_bn: str = "টার্গেট ওয়েব সফটওয়্যার"
    version: str = "v1.0"
    organization: str = "Organization Name"
    author: str = "Documentation Team"
    accent_color: str = "#1d4ed8"
    heading_color: str = ""
    text_color: str = "#1e293b"
    font_family: str = "Inter"
    font_size_pt: int = Field(default=10, ge=8, le=18)
    logo_base64: Optional[str] = None
    watermark_text: str = ""

    # Section Inclusion Filters
    include_cover_page: bool = True
    include_toc: bool = True
    include_executive_overview: bool = True
    include_login_guide: bool = True
    include_navigation_map: bool = True
    include_step_by_step: bool = True
    include_ui_callout_legend: bool = True
    include_form_field_dictionary: bool = True
    include_button_actions: bool = True
    include_table_guides: bool = True
    include_tips_warnings: bool = True
    include_troubleshooting_faq: bool = True
    include_glossary: bool = True
    include_technical_urls: bool = True
    group_by_module: bool = True

    # Page & Function Selection Filters
    selected_categories: List[str] = Field(default_factory=list)  # empty = all
    selected_element_types: List[str] = Field(default_factory=list)  # empty = all
    search_query: str = ""
    max_depth_filter: Optional[int] = None


class ProjectData(BaseModel):
    id: str
    name: str
    created_at: str = Field(default_factory=lambda: datetime.now().isoformat())
    updated_at: str = Field(default_factory=lambda: datetime.now().isoformat())
    crawl_config: CrawlConfig
    login_config: LoginConfig
    manual_config: ManualFilterConfig = Field(default_factory=ManualFilterConfig)
    pages: List[PageCapture] = Field(default_factory=list)
    crawl_status: str = "idle"  # idle, running, waiting_login, completed, failed
    crawl_log: List[str] = Field(default_factory=list)
    stats: Dict[str, Any] = Field(default_factory=dict)
