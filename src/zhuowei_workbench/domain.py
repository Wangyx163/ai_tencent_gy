"""Domain data contracts shared across ingestion, pipeline, compiler, and API."""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field

InputMode = Literal["confirmed", "transcript"]
ApprovalStatus = Literal["PENDING", "APPROVED", "DESENSITIZED"]
ArtifactStatus = Literal["DRAFT", "CONFIRMED"]
CreatedBy = Literal["MODEL", "HUMAN", "SYSTEM"]
LedgerStatus = Literal["DRAFT", "PENDING_REVIEW", "EXPORTED", "PUBLISHED", "FAILED"]

ALL_CHANNELS: tuple[str, ...] = (
    "website",
    "wechat",
    "xiaohongshu",
    "weibo",
    "douyin",
    "x_twitter",
    "instagram",
    "tiktok",
)

CORE_P0_CHANNELS: tuple[str, ...] = ("website", "wechat", "xiaohongshu")
OVERSEAS_CHANNELS: tuple[str, ...] = ("x_twitter", "instagram", "tiktok")


class ExtractedTable(BaseModel):
    table_id: str
    headers: list[str] = Field(default_factory=list)
    rows: list[list[str]] = Field(default_factory=list)
    markdown: str = ""
    near_paragraph_index: int = 0


class AssetImage(BaseModel):
    image_id: str
    project_id: str
    filename: str
    file_path: str
    width: int = 0
    height: int = 0
    scene_type: str = "general"
    visual_summary: str = ""
    micro_label: str = ""
    nearby_caption_hint: str = ""
    near_paragraph_index: int | None = None
    # P0/P1 simplified consent flag; P2 handles automated face/privacy detection hooks
    approval_status: ApprovalStatus = "APPROVED"
    has_clear_face: bool = False
    extra: dict[str, Any] = Field(default_factory=dict)


class IngestedDocument(BaseModel):
    raw_title: str = ""
    raw_text: str = ""
    raw_paragraphs: list[str] = Field(default_factory=list)
    tables: list[ExtractedTable] = Field(default_factory=list)
    embedded_image_count: int = 0
    source_filename: str = ""


class CanonicalParagraph(BaseModel):
    paragraph_id: str
    order: int
    heading: str = ""
    text: str
    visual_slot_need: str = "none"  # none | venue_overview | speaker | roundtable | materials | group_photo | data_chart
    table_ref: str | None = None


class FactAtom(BaseModel):
    fact_id: str
    category: str = "general"  # date | metric | clinical | person | disclaimer
    statement: str
    source_paragraph_id: str


class ImagePlacement(BaseModel):
    image_id: str
    filename: str
    paragraph_id: str
    match_score: float
    match_reason: str = ""
    contextual_caption: str


class CanonicalArticle(BaseModel):
    title: str
    summary: str
    publish_date: str
    collection: str = "患者关爱"
    paragraphs: list[CanonicalParagraph] = Field(default_factory=list)
    tables: list[ExtractedTable] = Field(default_factory=list)
    fact_atoms: list[FactAtom] = Field(default_factory=list)
    placements: list[ImagePlacement] = Field(default_factory=list)
    asr_corrections_applied: list[dict[str, str]] = Field(default_factory=list)
    review_hints: list[str] = Field(default_factory=list)
    disclaimer: str = ""


class ChannelBlock(BaseModel):
    block_type: Literal[
        "h2",
        "h3",
        "paragraph",
        "quote",
        "bullets",
        "ordered_list",
        "callout",
        "divider",
        "table",
        "image",
        "video",
        "disclaimer",
    ]
    text: str = ""
    html: str | None = None
    image_id: str = ""
    caption: str = ""
    table_id: str = ""
    meta: dict[str, Any] = Field(default_factory=dict)
    source_paragraph_ids: list[str] = Field(default_factory=list)


class ChannelDraft(BaseModel):
    channel: str
    title: str
    alternative_titles: list[str] = Field(default_factory=list)
    summary: str = ""
    blocks: list[ChannelBlock] = Field(default_factory=list)
    body_markdown: str = ""
    hashtags: list[str] = Field(default_factory=list)
    image_sequence: list[dict[str, Any]] = Field(default_factory=list)
    cover_text_suggestion: str = ""
    card_template: str = "editorial_list"
    card_theme: str = "rose_journal"
    card_style: dict[str, Any] = Field(default_factory=dict)
    cards: list[dict[str, Any]] = Field(default_factory=list)
    external_links_stripped: int = 0
    source_paragraph_ids: list[str] = Field(default_factory=list)
    invalid_source_ids: list[str] = Field(default_factory=list)
    review_flags: list[str] = Field(default_factory=list)
    strategy_brief: dict[str, Any] = Field(default_factory=dict)
    disclaimer_present: bool = True


class ArtifactVersion(BaseModel):
    version_id: str
    project_id: str
    channel: str  # "canonical" or channel id
    version_no: int
    parent_version_id: str | None = None
    status: ArtifactStatus = "DRAFT"
    is_active: bool = True
    created_by: CreatedBy = "MODEL"
    source_paragraph_ids: list[str] = Field(default_factory=list)
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: str


class PublishTask(BaseModel):
    project_id: str
    channel: str
    status: LedgerStatus = "DRAFT"
    effect_id: str
    failure_reason: str = ""
    notes: str = ""
    updated_at: str


class Project(BaseModel):
    project_id: str
    name: str
    input_mode: InputMode = "confirmed"
    contains_patient_story: bool = False
    overseas_authorized: bool = False
    content_style: str = "interview_journal"
    preferred_xiumi_theme: str = "cyber_zen_clean"
    raw_title: str = ""
    raw_text: str = ""
    raw_paragraphs: list[str] = Field(default_factory=list)
    tables: list[ExtractedTable] = Field(default_factory=list)
    created_at: str
    updated_at: str
