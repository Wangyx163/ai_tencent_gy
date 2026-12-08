"""Model provider interface with OpenAI-compatible live client and offline deterministic double."""

from __future__ import annotations

import base64
import json
import os
import re
from pathlib import Path
from typing import Any, Protocol

from .domain import (
    AssetImage,
    CanonicalArticle,
    CanonicalParagraph,
    ChannelBlock,
    ChannelDraft,
    ExtractedTable,
    FactAtom,
    InputMode,
)
from .kernel import Kernel, MODEL_AFTER_RESPONSE, MODEL_BEFORE_REQUEST
from .kernel.types import ModelCallVetoed
from .prompt_isolation import PromptGuardrailStore
from .voiceover import CURATED_VIDEO_INSPIRATIONS


class ModelClient(Protocol):
    provider_name: str

    def analyze_image(self, image: AssetImage, *, system_prompt: str) -> dict[str, Any]: ...

    def build_canonical(
        self,
        *,
        raw_title: str,
        raw_paragraphs: list[str],
        tables: list[ExtractedTable],
        input_mode: InputMode,
        system_prompt: str,
    ) -> dict[str, Any]: ...

    def generate_channel_draft(
        self,
        *,
        channel: str,
        channel_spec: dict[str, Any],
        article: CanonicalArticle,
        images: list[AssetImage],
        system_prompt: str,
        content_style: str = "interview_journal",
    ) -> dict[str, Any]: ...

    def generate_xiaohongshu_cards(
        self,
        *,
        article: CanonicalArticle,
        draft: ChannelDraft | None,
        content_style: str = "medical_briefing",
        template: str = "editorial_list",
        theme: str = "rose_journal",
        system_prompt: str = "",
    ) -> list[dict[str, Any]]: ...


def _strip_json_fences(raw: str) -> str:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def _infer_slot_need(text: str, idx: int, total: int) -> str:
    if any(k in text for k in ("圆桌", "对谈", "讨论", "交流环节", "陪护")):
        return "roundtable"
    if any(k in text for k in ("致辞", "演讲", "教授", "医生", "主任", "机制", "临床", "研究", "受理", "招募")):
        return "speaker"
    if any(k in text for k in ("合影", "留念", "启动仪式", "展望", "共同见证")):
        return "group_photo"
    if any(k in text for k in ("手册", "物资", "数据", "手环", "支票", "证书", "展示")):
        return "materials"
    if idx == 0:
        return "venue_overview"
    if idx == total - 1:
        return "group_photo"
    return "general"


def _extract_heading_for_paragraph(text: str, idx: int) -> str:
    if len(text) < 42 and not text.endswith(("。", "！", "？")):
        return text
    if re.match(r"^(一|二|三|四|五|[0-9]+(\.[0-9]+)?)[、.\s]", text):
        return text[:45]
    if idx == 0:
        return "核心导览"
    return ""


def _extract_facts_from_paragraphs(paragraphs: list[CanonicalParagraph], tables: list[ExtractedTable]) -> list[FactAtom]:
    facts: list[FactAtom] = []
    counter = 0
    for p in paragraphs:
        # Pick sentences containing concrete metrics, NCT IDs, dates, or medical disclaimers
        sentences = [s.strip() for s in re.split(r"(?<=[。！？])", p.text) if s.strip()]
        for sent in sentences:
            if re.search(r"(NCT\d+|STK-001|LP352|EPX-100|SCN1A|\d+[%岁例人万亿月年]|医生|临床试验)", sent):
                counter += 1
                cat = "disclaimer" if "医生" in sent and ("决定" in sent or "评估" in sent) else (
                    "clinical" if re.search(r"(NCT|STK|LP352|EPX|SCN1A|临床)", sent) else "metric"
                )
                facts.append(
                    FactAtom(
                        fact_id=f"fact_{counter:02d}",
                        category=cat,
                        statement=sent[:180],
                        source_paragraph_id=p.paragraph_id,
                    )
                )
            if len(facts) >= 12:
                break
        if len(facts) >= 12:
            break
    for t in tables:
        counter += 1
        facts.append(
            FactAtom(
                fact_id=f"fact_{counter:02d}",
                category="clinical",
                statement=f"表格 {t.table_id}: 表头 {', '.join(t.headers)}（共 {len(t.rows)} 条数据）",
                source_paragraph_id=paragraphs[min(t.near_paragraph_index, len(paragraphs) - 1)].paragraph_id if paragraphs else "p_01",
            )
        )
    return facts


_XHS_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_XHS_EYEBROW_MAP = {
    "medical_briefing": "卓蔚宝贝 · 临床信源核查",
    "care_handbook": "卓蔚宝贝 · 居家照护清单",
    "event_report": "卓蔚宝贝 · 现场对话带回",
    "interview_journal": "卓蔚宝贝 · 夜间陪护共创",
}

_XHS_DEFAULT_TEMPLATE_MAP = {
    "medical_briefing": "editorial_list",
    "care_handbook": "editorial_list",
    "event_report": "editorial_list",
    "interview_journal": "paper_bold",
}

_XHS_DEFAULT_THEME_MAP = {
    "medical_briefing": "rose_journal",
    "care_handbook": "sage_care",
    "event_report": "zhuowei_blue",
    "interview_journal": "steel_poster",
}

_XHS_DEFAULT_FONT_MAP = {
    "editorial_list": "editorial_serif",
    "paper_bold": "poster_heavy",
}


def _clean_card_text(text: Any, *, keep_bold: bool = True) -> str:
    raw = str(text or "").strip()
    if not raw:
        return ""
    raw = _XHS_URL_RE.sub("", raw)
    raw = re.sub(r"^#{1,6}\s*", "", raw, flags=re.MULTILINE)
    raw = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", raw)
    if not keep_bold:
        raw = raw.replace("**", "")
    raw = re.sub(r"[ \t]{2,}", " ", raw)
    return raw.strip()


def _format_two_line_card_title(title: str) -> str:
    clean = re.sub(r"\s+", " ", _clean_card_text(title, keep_bold=False)).strip()
    if not clean:
        return "Dravet 综合征\n关键要点梳理"
    if "\n" in str(title):
        lines = [ln.strip() for ln in str(title).splitlines() if ln.strip()]
        if len(lines) >= 2:
            return "\n".join(lines[:2])
    for sep in ("｜", "|", "：", ":", "——", "，", " "):
        if sep in clean:
            parts = [p.strip() for p in clean.split(sep, 1) if p.strip()]
            if len(parts) == 2 and 3 <= len(parts[0]) <= 12 and 3 <= len(parts[1]) <= 12:
                return f"{parts[0]}\n{parts[1]}"
    if len(clean) <= 10:
        return clean
    trimmed = clean[:18]
    mid = len(trimmed) // 2
    return f"{trimmed[:mid]}\n{trimmed[mid:]}"


def _split_item_tag_and_body(text: str, idx: int) -> tuple[str, str]:
    clean = _clean_card_text(text, keep_bold=True)
    clean = re.sub(r"^(?:📌|💡|🌿|👉|✅|①|②|③|④|⑤|⑥|\d+[、.)\s]+)\s*", "", clean).strip()
    for sep in ("：", ":", "｜", "|", "——"):
        if sep in clean:
            head, tail = clean.split(sep, 1)
            head_plain = head.replace("**", "").strip()
            if 2 <= len(head_plain) <= 14 and len(tail.strip()) >= 12:
                return head_plain, tail.strip()
    default_tag = f"核心要点 {idx + 1}"
    return default_tag, clean[:115].rstrip("，；") + ("。" if len(clean) > 115 else "")


def _make_pill_text(lead_tag: str, body: str) -> str:
    plain_body = _clean_card_text(body, keep_bold=False)
    for sep in ("。", "；", "，"):
        if sep in plain_body:
            first_clause = plain_body.split(sep, 1)[0].strip()
            if 6 <= len(first_clause) <= 22:
                return first_clause
    if lead_tag and len(lead_tag) >= 6:
        return lead_tag[:20]
    return plain_body[:20].rstrip("，；。")


def normalize_xhs_cards(
    raw_cards: Any,
    *,
    title: str,
    summary: str,
    blocks: list[ChannelBlock] | None = None,
    article: CanonicalArticle | None = None,
    content_style: str = "medical_briefing",
    template: str = "",
) -> list[dict[str, Any]]:
    """Normalize or deterministically synthesize Xiaohongshu card slides for Demo 1 & Demo 4."""

    style_key = content_style if content_style in _XHS_EYEBROW_MAP else "medical_briefing"
    resolved_tpl = template or _XHS_DEFAULT_TEMPLATE_MAP.get(style_key, "editorial_list")
    eyebrow = _XHS_EYEBROW_MAP[style_key]
    footer_text = "卓蔚宝贝支持中心 · dravet.cn"
    two_line_title = _format_two_line_card_title(title or (article.title if article else ""))
    compact_header = re.sub(r"\s*\n\s*", " · ", two_line_title)[:22]
    disclaimer_text = _clean_card_text(
        (article.disclaimer if article and article.disclaimer else "")
        or "本文仅作信息整理与公益交流，不替代专业医生面诊；个体诊疗方案请由主治医生评估决定。",
        keep_bold=False,
    )

    if isinstance(raw_cards, list) and any(isinstance(c, dict) for c in raw_cards):
        normalized: list[dict[str, Any]] = []
        seq_counter = 0
        raw_dicts = [c for c in raw_cards if isinstance(c, dict)]
        for c_idx, c in enumerate(raw_dicts):
            if c.get("type") == "photo" and c.get("image_id"):
                normalized.append(
                    {
                        "id": str(c.get("id") or f"photo_{c_idx + 1:02d}"),
                        "type": "photo",
                        "image_id": str(c.get("image_id")),
                        "caption": _clean_card_text(c.get("caption") or "", keep_bold=False)[:48],
                        "fit_mode": str(c.get("fit_mode") or "contain"),
                    }
                )
                continue
            raw_items = c.get("items") if isinstance(c.get("items"), list) else []
            norm_items: list[dict[str, str]] = []
            for it in raw_items:
                if not isinstance(it, dict):
                    continue
                body = _clean_card_text(it.get("body") or it.get("text") or "", keep_bold=True)
                if not body:
                    continue
                seq_counter += 1
                num_str = str(it.get("num") or "").strip()
                num_str = f"{int(num_str):02d}" if num_str.isdigit() else f"{seq_counter:02d}"
                lead_tag = _clean_card_text(it.get("lead_tag") or it.get("heading") or "", keep_bold=False)[:18]
                pill_text = _clean_card_text(it.get("pill_text") or "", keep_bold=False)[:24] or _make_pill_text(lead_tag, body)
                norm_items.append(
                    {
                        "num": num_str,
                        "lead_tag": lead_tag,
                        "pill_text": pill_text,
                        "body": body,
                    }
                )
            if c_idx == 0 or c.get("type") == "cover" and not any(x.get("type") == "cover" for x in normalized):
                lead = _clean_card_text(c.get("lead") or summary or (article.summary if article else ""), keep_bold=False)
                intro_line = _clean_card_text(
                    c.get("intro_line") or "这次整理中需要重点核清的几件事：",
                    keep_bold=False,
                )
                if not norm_items:
                    seq_counter += 1
                    fallback_body = _clean_card_text(
                        (article.paragraphs[0].text if article and article.paragraphs else summary or title)[:105],
                        keep_bold=True,
                    )
                    norm_items.append(
                        {
                            "num": f"{seq_counter:02d}",
                            "lead_tag": "核心要点",
                            "pill_text": _make_pill_text("核心要点", fallback_body),
                            "body": fallback_body,
                        }
                    )
                normalized.append(
                    {
                        "id": str(c.get("id") or f"card_{len(normalized) + 1:02d}"),
                        "type": "cover",
                        "eyebrow": _clean_card_text(c.get("eyebrow") or eyebrow, keep_bold=False),
                        "title": _format_two_line_card_title(c.get("title") or two_line_title),
                        "lead": lead[:95],
                        "intro_line": intro_line[:30],
                        "items": norm_items[:1],
                        "callout": _clean_card_text(c.get("callout") or "", keep_bold=False),
                        "footer": _clean_card_text(c.get("footer") or footer_text, keep_bold=False),
                    }
                )
            else:
                if not norm_items and not _clean_card_text(c.get("callout") or "", keep_bold=False):
                    continue
                normalized.append(
                    {
                        "id": str(c.get("id") or f"card_{len(normalized) + 1:02d}"),
                        "type": "list",
                        "eyebrow": _clean_card_text(c.get("eyebrow") or eyebrow, keep_bold=False),
                        "title": _format_two_line_card_title(c.get("title") or c.get("header_title") or two_line_title),
                        "header_title": _clean_card_text(c.get("header_title") or compact_header, keep_bold=False)[:26],
                        "items": norm_items[: (1 if resolved_tpl == "paper_bold" else 2)],
                        "callout": _clean_card_text(c.get("callout") or "", keep_bold=False),
                        "footer": _clean_card_text(c.get("footer") or footer_text, keep_bold=False),
                    }
                )
        if normalized:
            text_cards = [c for c in normalized if c.get("type") != "photo"]
            if text_cards and not text_cards[-1].get("callout"):
                text_cards[-1]["callout"] = disclaimer_text[:130]
            return normalized

    # Deterministic synthesis strictly from CanonicalArticle facts/paragraphs/blocks (no off-source padding)
    candidate_items: list[dict[str, str]] = []
    if article is not None:
        if article.fact_atoms:
            for idx, fa in enumerate(article.fact_atoms[:5]):
                tag, body = _split_item_tag_and_body(fa.statement, idx)
                if body:
                    candidate_items.append({"lead_tag": tag, "pill_text": _make_pill_text(tag, body), "body": body})
        if len(candidate_items) < 3 and article.paragraphs:
            for p in article.paragraphs:
                if len(candidate_items) >= 5:
                    break
                text_clean = _clean_card_text(p.text, keep_bold=True)
                if not text_clean:
                    continue
                tag = _clean_card_text(p.heading or "", keep_bold=False)[:14] or f"核心内容 {len(candidate_items) + 1}"
                excerpt = text_clean[:100].rstrip("，；。") + "。"
                if all(excerpt[:18] not in it["body"] for it in candidate_items):
                    candidate_items.append({"lead_tag": tag, "pill_text": _make_pill_text(tag, excerpt), "body": excerpt})

    if not candidate_items and blocks:
        for blk in blocks:
            if blk.block_type in ("disclaimer", "image", "video", "divider"):
                continue
            txt = _clean_card_text(blk.text, keep_bold=True)
            if not txt or len(txt) < 12:
                continue
            tag, body = _split_item_tag_and_body(txt, len(candidate_items))
            if body:
                candidate_items.append({"lead_tag": tag, "pill_text": _make_pill_text(tag, body), "body": body})
            if len(candidate_items) >= 4:
                break

    if not candidate_items:
        fb_body = _clean_card_text(summary or title or "整理自卓蔚宝贝支持中心专题资料。", keep_bold=True)[:100]
        candidate_items = [
            {
                "lead_tag": "核心要点",
                "pill_text": _make_pill_text("核心要点", fb_body),
                "body": fb_body,
            }
        ]

    numbered = [
        {
            "num": f"{idx + 1:02d}",
            "lead_tag": it["lead_tag"],
            "pill_text": it.get("pill_text") or _make_pill_text(it["lead_tag"], it["body"]),
            "body": it["body"],
        }
        for idx, it in enumerate(candidate_items[:5])
    ]
    lead_copy = _clean_card_text(
        (article.summary if article and article.summary else summary)
        or "围绕家长近期最关注的核心问题，对照一手信源把关键信息拆清。",
        keep_bold=False,
    )[:72]
    intro_copy = {
        "medical_briefing": "这次核清的核心进度如下：",
        "interview_journal": "昨晚访谈里家长反复提到的痛点：",
        "event_report": "这次交流带回的实质要点：",
        "care_handbook": "建议共同照护人核对这几项：",
    }.get(style_key, "本次整理的关键重点如下：")

    cards: list[dict[str, Any]] = [
        {
            "id": "card_01",
            "type": "cover",
            "eyebrow": eyebrow,
            "title": two_line_title,
            "lead": lead_copy,
            "intro_line": intro_copy,
            "items": [numbered[0]],
            "callout": "",
            "footer": footer_text,
        }
    ]
    rest = numbered[1:]
    step = 1 if resolved_tpl == "paper_bold" else 2
    for chunk_idx in range(0, len(rest), step):
        chunk = rest[chunk_idx : chunk_idx + step]
        is_last = chunk_idx + step >= len(rest)
        cards.append(
            {
                "id": f"card_{len(cards) + 1:02d}",
                "type": "list",
                "eyebrow": eyebrow,
                "title": two_line_title,
                "header_title": compact_header,
                "items": chunk,
                "callout": disclaimer_text[:130] if is_last else "",
                "footer": footer_text,
            }
        )
    if len(cards) == 1:
        cards[0]["callout"] = disclaimer_text[:130]
    return cards


_WEIBO_MODE_META: dict[str, dict[str, Any]] = {
    "paper_digest": {
        "label": "学术论文/科研解读",
        "default_tags": ["Dravet综合征"],
        "min_tags": 1,
        "max_tags": 2,
        "max_chars": 280,
        "allow_rare_supertopic": False,
        "target_length_prompt": "160-280字自然展开（前135字内交代期刊出处与核心发现，后段交代方法与研究局限）+ 规范文献出处首评",
    },
    "pipeline_brief": {
        "label": "在研新药/临床与医保进度",
        "default_tags": ["Dravet综合征", "罕见病新药"],
        "min_tags": 2,
        "max_tags": 2,
        "max_chars": 136,
        "allow_rare_supertopic": False,
        "target_length_prompt": "正文+双话题<=136字符（折叠线前逐药单列阶段与边界）+ 40-60字NCT/dravet.cn归档首评",
    },
    "care_checklist": {
        "label": "居家照护与急救避坑",
        "default_tags": ["Dravet综合征", "儿童癫痫照护"],
        "min_tags": 2,
        "max_tags": 2,
        "max_chars": 180,
        "allow_rare_supertopic": False,
        "target_length_prompt": "前136字完整露出核心红线，总长<=180字（含2话题）+ 40-60字答疑首评",
    },
    "story_excerpt": {
        "label": "家庭访谈与照护手记",
        "default_tags": ["Dravet综合征", "让爱不罕见"],
        "min_tags": 2,
        "max_tags": 2,
        "max_chars": 136,
        "allow_rare_supertopic": True,
        "target_length_prompt": "正文+双话题<=136字符（克制白描+留白致敬收束，禁营销问句）+ 40-60字首评",
    },
    "advocacy_node": {
        "label": "活动回顾与国际知晓日倡导",
        "default_tags": ["Dravet综合征", "罕见病科普"],
        "min_tags": 2,
        "max_tags": 2,
        "max_chars": 136,
        "allow_rare_supertopic": True,
        "target_length_prompt": "正文+双话题<=136字符（尊严金句+明确转发召唤，可@公益伙伴）+ 40-60字首评",
    },
}

_WEIBO_STYLE_DEFAULT_MODE: dict[str, str] = {
    "medical_briefing": "pipeline_brief",
    "care_handbook": "care_checklist",
    "interview_journal": "story_excerpt",
    "event_report": "advocacy_node",
}

_WEIBO_PIPELINE_FEATURE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"NCT\d{8}", re.IGNORECASE),
    re.compile(r"获受理|临床试验申请|\bIND\b|\bNDA\b|上市申请"),
    re.compile(r"启动招募|即将招募|招募中|患者招募"),
    re.compile(r"引进进展|医保目录|获批上市|在研新药|药企|管线"),
    re.compile(r"STK-?001|Zorevunersen|LP352|Bexicaserin|贝卡色林|EPX-?100|Clemizole|克莱咪唑", re.IGNORECASE),
    re.compile(r"临床\s*[ⅠⅡⅢI123一二三]+\s*期|Ⅲ期|III期|II期"),
)

_WEIBO_PAPER_FEATURE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(?:DMCN|NEJM|Lancet|Epilepsia|Neurology|Nature|Science|JAMA|BMJ|Pediatrics)\b|Dev\s+Med|发育医学与儿童神经病学",
        re.IGNORECASE,
    ),
    re.compile(r"\bDOI\b|et al\.", re.IGNORECASE),
    re.compile(r"论文|文献|期刊|发表于|发表一项|学术研究|综述"),
    re.compile(r"定性研究|队列研究|回顾性研究|横断面|荟萃分析|Meta分析|随机对照|动物实验|小鼠模型", re.IGNORECASE),
    re.compile(r"样本量|研究团队|研究者|受访照护者|受访家庭|访谈研究|机制研究|流行病学"),
)

_WEIBO_BANNED_SUPERTOPIC_RE = re.compile(r"#?\s*癫痫\s*(?:\[超话\]|超话)\s*#?")
_WEIBO_RARE_SUPERTOPIC_RE = re.compile(r"#?\s*罕见病\s*(?:\[超话\]|超话)\s*#?")
_WEIBO_VIRAL_PHRASES_RE = re.compile(r"转发让更多人|快转给|评论区告诉我|评论区聊聊|愿转发|！|!")


def resolve_weibo_mode(content_style: str, article: CanonicalArticle | None = None) -> str:
    """Resolve one of the 5 mutually exclusive Weibo content forms from content_style and article signals."""

    style_key = (content_style or "interview_journal").strip()
    if style_key != "medical_briefing":
        return _WEIBO_STYLE_DEFAULT_MODE.get(style_key, "story_excerpt")
    if article is None:
        return "pipeline_brief"

    corpus_parts = [article.title or "", article.summary or ""]
    corpus_parts.extend(f.statement for f in (article.fact_atoms or [])[:4])
    for p in (article.paragraphs or [])[:3]:
        if p.heading:
            corpus_parts.append(p.heading)
        if p.text:
            corpus_parts.append(p.text[:240])
    corpus = "\n".join(corpus_parts)

    pipeline_score = sum(2 for pat in _WEIBO_PIPELINE_FEATURE_PATTERNS if pat.search(corpus))
    paper_score = sum(2 for pat in _WEIBO_PAPER_FEATURE_PATTERNS if pat.search(corpus))
    if paper_score > pipeline_score:
        return "paper_digest"
    return "pipeline_brief"


def _strip_skill_frontmatter(raw_text: str) -> str:
    body = raw_text
    if body.startswith("---"):
        end_fm = body.find("\n---", 3)
        if end_fm != -1:
            body = body[end_fm + 4 :]
    return body.strip()


def _load_weibo_skill_prompt(weibo_mode: str) -> str:
    """Load the Weibo base guardrail skill plus ONLY the single active scenario mode prompt."""

    skill_root = Path(__file__).resolve().parents[2] / "skills" / "weibo-writer"
    parts: list[str] = []
    base_file = skill_root / "SKILL.md"
    if base_file.exists():
        parts.append(_strip_skill_frontmatter(base_file.read_text(encoding="utf-8")))
    mode_file = skill_root / "modes" / f"{weibo_mode}.md"
    if mode_file.exists():
        parts.append(_strip_skill_frontmatter(mode_file.read_text(encoding="utf-8")))
    return "\n\n---\n\n".join(p for p in parts if p)


def normalize_weibo_draft(
    raw_draft: dict[str, Any],
    *,
    article: CanonicalArticle,
    content_style: str = "interview_journal",
    weibo_mode: str | None = None,
) -> dict[str, Any]:
    """Enforce mode-specific Weibo length budget, tone guardrails, super-topic ban, and compliance checks."""

    draft = dict(raw_draft)
    flags = [str(f) for f in (draft.get("review_flags") or []) if str(f).strip()]
    style_key = (content_style or "interview_journal").strip()
    mode = weibo_mode if weibo_mode in _WEIBO_MODE_META else resolve_weibo_mode(style_key, article)
    meta = _WEIBO_MODE_META[mode]
    allow_rare_supertopic = bool(meta["allow_rare_supertopic"])

    def _add_flag(msg: str, *, prepend: bool = False) -> None:
        if msg not in flags:
            if prepend:
                flags.insert(0, msg)
            else:
                flags.append(msg)

    _add_flag(f"【微博场景形态】已自动匹配「{meta['label']}（{mode}）」。", prepend=True)

    cleaned_tags: list[str] = []
    stripped_epilepsy_supertopic = False
    for raw_tag in draft.get("hashtags") or []:
        t = str(raw_tag or "").strip().strip("#").strip()
        if not t:
            continue
        if _WEIBO_BANNED_SUPERTOPIC_RE.fullmatch(t) or "癫痫超话" in t or "癫痫[超话]" in t:
            stripped_epilepsy_supertopic = True
            continue
        if _WEIBO_RARE_SUPERTOPIC_RE.fullmatch(t) or "罕见病超话" in t or "罕见病[超话]" in t:
            if not allow_rare_supertopic:
                continue
            t = "罕见病[超话]"
        if t not in cleaned_tags:
            cleaned_tags.append(t)

    min_tags = int(meta["min_tags"])
    max_tags = int(meta["max_tags"])
    defaults = list(meta["default_tags"])
    for dt in defaults:
        if len(cleaned_tags) >= min_tags:
            break
        if dt not in cleaned_tags:
            cleaned_tags.append(dt)
    cleaned_tags = cleaned_tags[:max_tags]

    raw_blocks = list(draft.get("blocks") or [])
    new_blocks: list[dict[str, Any]] = []
    first_para_text = ""
    body_texts: list[str] = []
    for blk in raw_blocks:
        b = dict(blk) if isinstance(blk, dict) else (blk.model_dump() if hasattr(blk, "model_dump") else {})
        txt = str(b.get("text") or "")
        if _WEIBO_BANNED_SUPERTOPIC_RE.search(txt):
            stripped_epilepsy_supertopic = True
            txt = _WEIBO_BANNED_SUPERTOPIC_RE.sub("", txt).strip()
            txt = re.sub(r"\s{2,}", " ", txt)
        b["text"] = txt
        if b.get("block_type") not in ("disclaimer", "image", "video", "divider") and txt:
            if not first_para_text:
                first_para_text = txt
            body_texts.append(txt)
        new_blocks.append(b)

    if stripped_epilepsy_supertopic:
        _add_flag("【超话合规拦截】已自动移除禁用词条「#癫痫[超话]#」（实证检出民营医院SEO与违规转药污染）。")

    tags_str = " ".join(f"#{t}#" for t in cleaned_tags)
    all_body_text = "\n".join(body_texts)
    if mode == "paper_digest":
        total_len = len(f"{all_body_text} {tags_str}".strip() if all_body_text else tags_str)
        if total_len > int(meta["max_chars"]):
            _add_flag(
                f"【待人工核对·论文导读篇幅】文献速读正文+话题共 {total_len} 字符（建议控制在 160–280 字符内），请精简次要细节并确保前 135 字已交代期刊/年份与核心发现。"
            )
        if all_body_text and (
            _WEIBO_VIRAL_PHRASES_RE.search(all_body_text) or all_body_text.rstrip().endswith(("？", "?"))
        ):
            _add_flag(
                "【待人工核对·去传播腔】学术论文解读模式建议去除感叹号、结尾营销问句或转发召唤，保持客观冷静的文献速读语态。"
            )
    elif mode == "care_checklist":
        total_len = len(f"{all_body_text} {tags_str}".strip() if all_body_text else tags_str)
        if total_len > int(meta["max_chars"]):
            _add_flag(
                f"【待人工核对·140字折叠线】照护清单正文+话题共 {total_len} 字符（超过 180 字符上限），请压缩篇幅并确保核心红线位于前 136 字内。"
            )
    else:
        first_screen = f"{first_para_text} {tags_str}".strip() if first_para_text else tags_str
        first_screen_len = len(first_screen)
        if first_screen_len > int(meta["max_chars"]):
            _add_flag(
                f"【待人工核对·140字折叠线】首屏正文+话题共 {first_screen_len} 字符（超过 136 字符安全线），请压缩至 136 字内以免核心信息被折叠。"
            )

    draft["blocks"] = new_blocks
    draft["hashtags"] = cleaned_tags
    draft["review_flags"] = flags
    return draft


_X_STYLE_DEFAULT_TAGS: dict[str, list[str]] = {
    "medical_briefing": ["DravetSyndrome", "SCN1A", "RareDisease"],
    "care_handbook": ["DravetSyndrome", "EpilepsyCare", "RareDisease"],
    "interview_journal": ["DravetSyndrome", "CaregiverVoices", "RareDisease"],
    "event_report": ["DravetSyndrome", "RareDisease", "PatientAdvocacy"],
}

_X_URL_OR_DOMAIN_RE = re.compile(
    r"(?:https?://[^\s\)\]>\"']+|(?<!@)\b(?:www\.)?[a-z0-9-]+\.(?:cn|com|org|net|io|ly|ee)(?:/[^\s\)\]>\"']*)?)",
    re.IGNORECASE,
)
_X_OUTBOUND_URL_RE = re.compile(
    r"(?:https?://[^\s\)\]>\"']+|(?<!@)\bwww\.[^\s\)\]>\"']+|\b[a-z0-9-]+\.(?:cn|com|org|net|io|ly|ee)(?:/[^\s\)\]>\"']*)?)",
    re.IGNORECASE,
)


def x_weighted_char_len(text: str) -> int:
    """Compute X (Twitter) weighted character length (23-char t.co URLs + UTF-16 code units)."""

    if not text:
        return 0
    normalized = _X_URL_OR_DOMAIN_RE.sub("x" * 23, text)
    return len(normalized.encode("utf-16-le")) // 2


def normalize_x_draft(
    raw_draft: dict[str, Any],
    *,
    article: CanonicalArticle,
    content_style: str = "interview_journal",
) -> dict[str, Any]:
    """Enforce Round-2 verified X (Twitter) 280-char budget, zero Tweet-1 URLs, CamelCase tags, and disclaimer checks."""

    draft = dict(raw_draft)
    flags = [str(f) for f in (draft.get("review_flags") or []) if str(f).strip()]
    style_key = (content_style or "interview_journal").strip()

    def _add_flag(msg: str) -> None:
        if msg not in flags:
            flags.append(msg)

    cleaned_tags: list[str] = []
    seen_tags_lower: set[str] = set()
    for raw_tag in draft.get("hashtags") or []:
        t = re.sub(r"[^A-Za-z0-9_]", "", str(raw_tag or "").strip().lstrip("#"))
        if not t or t.lower() in seen_tags_lower:
            continue
        seen_tags_lower.add(t.lower())
        cleaned_tags.append(t)

    defaults = _X_STYLE_DEFAULT_TAGS.get(style_key, _X_STYLE_DEFAULT_TAGS["interview_journal"])
    for dt in defaults:
        if len(cleaned_tags) >= 3:
            break
        if dt.lower() not in seen_tags_lower:
            seen_tags_lower.add(dt.lower())
            cleaned_tags.append(dt)
    cleaned_tags = cleaned_tags[:3]

    raw_blocks = list(draft.get("blocks") or [])
    new_blocks: list[dict[str, Any]] = []
    for blk in raw_blocks:
        b = dict(blk) if isinstance(blk, dict) else (blk.model_dump() if hasattr(blk, "model_dump") else {})
        new_blocks.append(b)

    first_tweet_idx = next(
        (
            idx
            for idx, b in enumerate(new_blocks)
            if b.get("block_type") not in ("disclaimer", "image", "video", "divider") and str(b.get("text") or "").strip()
        ),
        None,
    )

    moved_urls: list[str] = []
    if first_tweet_idx is not None:
        t1_text = str(new_blocks[first_tweet_idx].get("text") or "")
        matches = _X_OUTBOUND_URL_RE.findall(t1_text)
        if matches:
            moved_urls.extend(matches)
            cleaned_t1 = _X_OUTBOUND_URL_RE.sub("", t1_text)
            cleaned_t1 = re.sub(r"\s{2,}", " ", cleaned_t1)
            cleaned_t1 = re.sub(r"\s+([.,;:!?])", r"\1", cleaned_t1).strip()
            new_blocks[first_tweet_idx]["text"] = cleaned_t1
            _add_flag(
                f"【Tweet 1 外链已剥离】已从首帖移除外链（{', '.join(moved_urls[:2])}）并建议置于末条 Reply，避免首帖降权。"
            )

    if moved_urls:
        reply_idx = next(
            (idx for idx in range(len(new_blocks) - 1, -1, -1) if new_blocks[idx].get("block_type") == "disclaimer"),
            None,
        )
        urls_addon = " ".join(u for u in moved_urls if u)
        if reply_idx is not None:
            cur_reply = str(new_blocks[reply_idx].get("text") or "").strip()
            missing = [u for u in moved_urls if u not in cur_reply]
            if missing:
                candidate = f"{cur_reply} {' '.join(missing)}".strip()
                if x_weighted_char_len(candidate) <= 280:
                    new_blocks[reply_idx]["text"] = candidate
        else:
            reply_text = f"Reference: {urls_addon} | dravet.cn. Educational information only — not medical advice."
            if x_weighted_char_len(reply_text) > 280:
                reply_text = "Reference archived at dravet.cn. Educational information only — not medical advice."
            new_blocks.append(
                {
                    "block_type": "disclaimer",
                    "text": reply_text,
                    "source_paragraph_ids": list(new_blocks[first_tweet_idx].get("source_paragraph_ids") or [])
                    if first_tweet_idx is not None
                    else [],
                }
            )

    has_disclaimer = any(
        "not medical advice" in str(b.get("text") or "").lower()
        for b in new_blocks
        if b.get("block_type") not in ("image", "video", "divider")
    )
    if not has_disclaimer:
        _add_flag(
            "【待人工核对·英文免责缺失】Information only — not medical advice disclaimer missing; please include a clear English medical disclaimer in the Final Reply."
        )

    for idx, b in enumerate(new_blocks):
        if b.get("block_type") in ("image", "video", "divider"):
            continue
        txt = str(b.get("text") or "").strip()
        if not txt:
            continue
        w_len = x_weighted_char_len(txt)
        if w_len > 280:
            _add_flag(
                f"【待人工核对·280字符超限】第 {idx + 1} 条推文共 {w_len} 个 X 加权字符（超过 280 上限），请精简或拆分为下一条 Thread。"
            )

    draft["blocks"] = new_blocks
    draft["hashtags"] = cleaned_tags
    draft["review_flags"] = flags
    return draft


def _select_reference_for_generation(channel: str, content_style: str) -> dict[str, Any] | None:
    """Pick the best-matching curated benchmark case for a channel and content style."""

    ch = (channel or "").strip().lower()
    candidates = [it for it in CURATED_VIDEO_INSPIRATIONS if str(it.get("channel") or "").lower() == ch]
    if not candidates:
        return None
    style_key = (content_style or "").strip()
    for it in candidates:
        if style_key in (it.get("style_tags") or []):
            return it
    return candidates[0]


def _normalize_strategy_brief(
    raw_brief: Any,
    *,
    channel: str,
    content_style: str,
    ref_item: dict[str, Any] | None,
    hook_override: str = "",
    visual_override: str = "",
) -> dict[str, Any]:
    """Ensure strategy_brief is populated with traceable benchmark, hook rationale, pitfalls, and visual direction."""

    if ref_item is None and not isinstance(raw_brief, dict):
        return {}
    raw = dict(raw_brief) if isinstance(raw_brief, dict) else {}
    pitfalls_raw = raw.get("pitfalls_avoided")
    if isinstance(pitfalls_raw, list):
        pitfalls = [str(p).strip() for p in pitfalls_raw if str(p).strip()][:3]
    elif isinstance(pitfalls_raw, str) and pitfalls_raw.strip():
        pitfalls = [pitfalls_raw.strip()]
    else:
        pitfalls = []
    if not pitfalls and ref_item and ref_item.get("neg_pitfall"):
        pitfalls = [str(ref_item["neg_pitfall"])]

    default_visual = visual_override or (str(ref_item.get("bgm_style") or "") if ref_item else "")
    return {
        "reference_id": str(raw.get("reference_id") or (ref_item.get("id") if ref_item else "")),
        "reference_title": str(raw.get("reference_title") or (ref_item.get("title") if ref_item else "")),
        "reference_url": str(raw.get("reference_url") or (ref_item.get("url") if ref_item else "")),
        "format_tag": str(raw.get("format_tag") or (ref_item.get("format_tag") if ref_item else "")),
        "metrics_badge": str(raw.get("metrics_badge") or (ref_item.get("metrics_badge") if ref_item else "")),
        "hook_rationale": str(
            raw.get("hook_rationale")
            or hook_override
            or (ref_item.get("hook_formula") if ref_item else "")
        ),
        "pitfalls_avoided": pitfalls,
        "visual_direction": str(raw.get("visual_direction") or default_visual),
        "content_style": content_style,
        "channel": channel,
    }


def _social_clean_str(val: Any) -> str:
    s = re.sub(r"https?://\S+", "", str(val or ""), flags=re.IGNORECASE)
    s = re.sub(r"^#{1,6}\s*", "", s, flags=re.MULTILINE)
    s = re.sub(r"\[PAUSE(?:\s+[\d.]+s?)?\]", " ", s, flags=re.IGNORECASE)
    s = re.sub(r"\*([^*\n]{1,40})\*", r"\1", s)
    return re.sub(r"\s+", " ", s).strip()


def normalize_social_cards(
    raw_cards: Any,
    *,
    channel: str,
    title: str,
    summary: str,
    blocks: list[ChannelBlock] | None = None,
    article: CanonicalArticle | None = None,
    content_style: str = "medical_briefing",
) -> list[dict[str, Any]]:
    """Normalize or synthesize slide cards[] for Instagram (4:5 EN carousel) and Douyin/TikTok (9:16 beat cards)."""

    ch = (channel or "").lower()
    is_ig = ch == "instagram"
    is_tk = ch == "tiktok"
    is_en = is_ig or is_tk
    target_n = 5 if is_ig else 4

    if isinstance(raw_cards, list) and any(isinstance(c, dict) for c in raw_cards):
        out: list[dict[str, Any]] = []
        for idx, rc in enumerate(raw_cards[:6]):
            if not isinstance(rc, dict):
                continue
            headline = _social_clean_str(rc.get("headline") or rc.get("title") or "")
            subtext = _social_clean_str(rc.get("subtext") or rc.get("body") or rc.get("lead") or "")
            if not headline and not subtext:
                continue
            out.append(
                {
                    "id": str(rc.get("id") or f"scard_{idx + 1:02d}"),
                    "type": "cover" if idx == 0 else "slide",
                    "num": f"{idx + 1:02d}",
                    "tag": _social_clean_str(rc.get("tag") or rc.get("eyebrow") or ("DRAVET · GUIDE" if is_en else "要点提示"))[:28],
                    "headline": headline[: (85 if is_en else 36)],
                    "subtext": subtext[: (200 if is_en else 80)],
                    "callout": _social_clean_str(rc.get("callout") or ""),
                }
            )
        if out:
            if is_ig and not out[-1].get("callout"):
                out[-1]["callout"] = "Educational information only. Always discuss individual care decisions with a pediatric neurologist."
            return out

    # Synthesize deterministically from blocks / article
    clean_title = _social_clean_str(title or (article.title if article else ""))
    clean_sum = _social_clean_str(summary or (article.summary if article else ""))
    src_corpus = " ".join(
        [clean_title, clean_sum]
        + [f.statement for f in (article.fact_atoms[:4] if article else [])]
        + [p.text[:140] for p in (article.paragraphs[:2] if article else [])]
    )
    has_pipeline = bool(re.search(r"STK-?001|Zorevunersen|LP352|Bexicaserin|EPX-?100|Clemizole", src_corpus, re.IGNORECASE))
    has_heat = bool(re.search(r"DMCN|高温|heat|温度|Aledo", src_corpus, re.IGNORECASE))
    style_key = (content_style or "medical_briefing").strip()

    if is_ig:
        facts = [re.sub(r"[^\x00-\x7F]+", "", _social_clean_str(f.statement)).strip() for f in (article.fact_atoms[:3] if article else [])]
        facts = [f for f in facts if len(f) > 12]
        if style_key == "medical_briefing" and has_pipeline:
            default_slides = [
                {
                    "id": "scard_01",
                    "type": "cover",
                    "num": "01",
                    "tag": "V5 · CLINICAL UPDATE",
                    "headline": "3 Phase III Dravet Trials:\nDon't Merge Timelines",
                    "subtext": "Separate China trial statuses across STK-001, LP352, and EPX-100.",
                    "callout": "",
                },
                {
                    "id": "scard_02",
                    "type": "slide",
                    "num": "02",
                    "tag": "ASM VS. DMT",
                    "headline": "Symptomatic ASMs vs. DMTs",
                    "subtext": "Approved ASMs manage seizures; investigational DMTs like Zorevunersen (STK-001) target SCN1A biology.",
                    "callout": "",
                },
                {
                    "id": "scard_03",
                    "type": "slide",
                    "num": "03",
                    "tag": "PER-DRUG STATUS",
                    "headline": "China Stages Differ Right Now",
                    "subtext": "STK-001: accepted · Bexicaserin (LP352): recruiting · EPX-100: upcoming enrollment.",
                    "callout": "",
                },
                {
                    "id": "scard_04",
                    "type": "slide",
                    "num": "04",
                    "tag": "CLINIC QUESTIONS",
                    "headline": "3 Questions for Your Doctor",
                    "subtext": "1) Eligible age & seizure criteria 2) Baseline washout rules 3) Verified official trial sites.",
                    "callout": "",
                },
                {
                    "id": "scard_05",
                    "type": "slide",
                    "num": "05",
                    "tag": "SAVE & VERIFY",
                    "headline": "Check Primary Registries",
                    "subtext": "Save this guide for caregivers and verify every status against official trial updates.",
                    "callout": "Educational info only — never replace your pediatric neurologist's evaluation with trial news.",
                },
            ]
        elif has_heat:
            default_slides = [
                {
                    "id": "scard_01",
                    "type": "cover",
                    "num": "01",
                    "tag": "V5 · HEAT TRIGGERS",
                    "headline": "Not Just Fevers:\nWhy Heatwaves Matter",
                    "subtext": "Key takeaways from DMCN 2026 caregiver observations in Dravet syndrome.",
                    "callout": "",
                },
                {
                    "id": "scard_02",
                    "type": "slide",
                    "num": "02",
                    "tag": "DAILY SHIFTS",
                    "headline": "Watch Sudden Temp Swings",
                    "subtext": "Families reported more seizure stress during heatwaves and rapid AC-to-heat, bath, or swim shifts.",
                    "callout": "",
                },
                {
                    "id": "scard_03",
                    "type": "slide",
                    "num": "03",
                    "tag": "PRACTICAL CARE",
                    "headline": "Low-Friction Cooling Steps",
                    "subtext": "Use breathable layers, peak-heat shading, AC transitions, and cool packs ready on outings.",
                    "callout": "",
                },
                {
                    "id": "scard_04",
                    "type": "slide",
                    "num": "04",
                    "tag": "STUDY LIMITS",
                    "headline": "What This Paper Doesn't Prove",
                    "subtext": "Qualitative interviews have no EEG/control group; parent fever-reducer self-use is NOT medical guidance.",
                    "callout": "",
                },
                {
                    "id": "scard_05",
                    "type": "slide",
                    "num": "05",
                    "tag": "SAVE & SHARE",
                    "headline": "Align Your Summer Plan",
                    "subtext": "Share these cooling checks with grandparents & school nurses before warm-weather outings.",
                    "callout": "Educational info only — never give preventive medication without your doctor's explicit plan.",
                },
            ]
        elif style_key in ("interview_journal", "care_handbook"):
            default_slides = [
                {
                    "id": "scard_01",
                    "type": "cover",
                    "num": "01",
                    "tag": "V3 · NIGHT WATCH" if style_key == "interview_journal" else "V5 · CARE CHECKLIST",
                    "headline": "Silent Night Seizures:\nHow Families Prepare",
                    "subtext": "De-identified practical notes from caregivers sharing long night watches.",
                    "callout": "",
                },
                {
                    "id": "scard_02",
                    "type": "slide",
                    "num": "02",
                    "tag": "WHAT NOT TO DO",
                    "headline": "Keep Mouths Clear & Track Time",
                    "subtext": "Place child safely on side; NEVER force spoons or fingers into mouth. Time every episode calmly.",
                    "callout": "",
                },
                {
                    "id": "scard_03",
                    "type": "slide",
                    "num": "03",
                    "tag": "BEDSIDE LOGS",
                    "headline": "Prep for 3-Minute Clinic Visits",
                    "subtext": "Log seizure duration, triggers, and rescue med times so your neurologist can adjust plans accurately.",
                    "callout": "",
                },
                {
                    "id": "scard_04",
                    "type": "slide",
                    "num": "04",
                    "tag": "BOUNDARY CHECK",
                    "headline": "Anecdotes Are Not Thresholds",
                    "subtext": "Individual wearable alerts or parent habits vary per child — exploratory tools are NOT diagnostic devices.",
                    "callout": "",
                },
                {
                    "id": "scard_05",
                    "type": "slide",
                    "num": "05",
                    "tag": "SAVE & SHARE",
                    "headline": "Share Night-Watch Clarity",
                    "subtext": "Save this checklist for co-caregivers and confirm emergency thresholds at your next visit.",
                    "callout": "Educational resource only — does not substitute for personalized medical advice or treatment.",
                },
            ]
        else:
            default_slides = [
                {
                    "id": "scard_01",
                    "type": "cover",
                    "num": "01",
                    "tag": "V5 · DRAVET GUIDE",
                    "headline": "Dravet Syndrome:\nWhat Families Need to Know",
                    "subtext": "Clear, evidence-based takeaways to prepare for your next clinic visit.",
                    "callout": "",
                },
                {
                    "id": "scard_02",
                    "type": "slide",
                    "num": "02",
                    "tag": "WHY IT MATTERS",
                    "headline": "Not an ordinary febrile seizure",
                    "subtext": "SCN1A sensitivity means mild fever, warm baths, or subtle triggers require an individualized emergency plan.",
                    "callout": "",
                },
                {
                    "id": "scard_03",
                    "type": "slide",
                    "num": "03",
                    "tag": "CLINICAL CONTEXT",
                    "headline": "Pipeline status vs. daily readiness",
                    "subtext": (facts[0][:145] if facts else "Phase III research spans regulatory acceptance and active enrollment — always check official trial registries."),
                    "callout": "",
                },
                {
                    "id": "scard_04",
                    "type": "slide",
                    "num": "04",
                    "tag": "APPOINTMENT PREP",
                    "headline": "3 things to bring to neurology",
                    "subtext": "1) SCN1A test report  2) Last 3 months of seizure logs  3) Current rescue plan & contraindicated meds list.",
                    "callout": "",
                },
                {
                    "id": "scard_05",
                    "type": "slide",
                    "num": "05",
                    "tag": "SAVE & SHARE",
                    "headline": "Support your care network",
                    "subtext": "Save this guide for caregivers sharing night watch, and check changes with your pediatric neurologist.",
                    "callout": "Educational resource only — does not substitute for personalized medical advice or treatment.",
                },
            ]
        return default_slides[:target_n]

    if is_tk:
        en_lines = []
        for blk in blocks or []:
            if blk.block_type in ("paragraph",):
                raw_blk = re.sub(r"^\[[^\]]+\]\s*", "", str(blk.text or "").strip())
                m_vo = re.search(r"\b(?:VO|Spoken)\s*:\s*(.+)$", raw_blk, flags=re.IGNORECASE | re.S)
                line = _social_clean_str(m_vo.group(1) if m_vo else raw_blk)
                if line:
                    en_lines.append(line)
        tags_tk = ["0-4s · HOOK", "4-18s · INSIGHT", "18-30s · BOUNDARY", "30-40s · CARE"]
        fallback_tk = [
            ("Night-watch caregiving starts with clarity", "Key context for families navigating Dravet syndrome (SCN1A)."),
            ("Look closely at clinical vs. daily triggers", en_lines[1][:110] if len(en_lines) > 1 else "Distinguishing investigational timelines from daily fever & sleep care."),
            ("Keep an individualized rescue plan ready", en_lines[2][:110] if len(en_lines) > 2 else "Prepare seizure logs, medication thresholds, and ER warning cards."),
            ("Educational info · Ask your specialist", "Every child is unique — review every care adjustment with your neurologist."),
        ]
        return [
            {
                "id": f"scard_{i + 1:02d}",
                "type": "cover" if i == 0 else "slide",
                "num": f"{i + 1:02d}",
                "tag": tags_tk[i],
                "headline": fallback_tk[i][0],
                "subtext": en_lines[i][:120] if i < len(en_lines) and len(en_lines[i]) > 12 else fallback_tk[i][1],
                "callout": "",
            }
            for i in range(4)
        ]

    # Douyin 9:16 4-beat cards
    dy_lines = []
    for blk in blocks or []:
        if blk.block_type == "paragraph":
            raw_t = _social_clean_str(blk.text)
            raw_t = re.sub(r"^【[^】]+】\s*", "", raw_t)
            raw_t = re.sub(r"^口播\s*[:：]\s*", "", raw_t)
            if raw_t:
                dy_lines.append(raw_t)
    dy_tags = ["0-4s · 黄金钩子", "4-20s · 核心事实", "20-34s · 临床边界", "34-44s · 温和提醒"]
    dy_heads = [
        clean_title[:16] or "夜里守夜最怕的信息差",
        "看清真实阶段与照护机制",
        "提前备好复诊清单与预案",
        "个体情况务必与医生沟通",
    ]
    return [
        {
            "id": f"scard_{i + 1:02d}",
            "type": "cover" if i == 0 else "slide",
            "num": f"{i + 1:02d}",
            "tag": dy_tags[i],
            "headline": dy_heads[i],
            "subtext": (dy_lines[i][:44] if i < len(dy_lines) else clean_sum[:44]),
            "callout": "",
        }
        for i in range(4)
    ]


class OfflineDeterministicModelClient:
    """Offline test double & fallback engine producing structured, realistic outputs without API calls."""

    provider_name = "offline_deterministic"

    def __init__(self, guardrails: PromptGuardrailStore):
        self.guardrails = guardrails

    def analyze_image(self, image: AssetImage, *, system_prompt: str) -> dict[str, Any]:
        hint = f"{image.filename} {image.micro_label} {image.nearby_caption_hint}".lower()
        if any(k in hint for k in ("group", "合影", "启动")):
            scene = "group_photo"
            summary = "活动现场人员合影或集体启动画面"
            clear_face = True
        elif any(k in hint for k in ("roundtable", "圆桌", "讨论", "交流")):
            scene = "roundtable"
            summary = "多方代表圆桌交流或现场互动讨论画面"
            clear_face = False
        elif any(k in hint for k in ("speaker", "致辞", "分享", "教授", "主任", "医生")):
            scene = "speaker"
            summary = "主讲嘉宾或专家在现场发言分享画面"
            clear_face = True
        elif any(k in hint for k in ("material", "物资", "证书", "作品", "stk", "bexicaserin", "epx")):
            scene = "materials"
            summary = "项目进展截图、资料或现场物料展示画面"
            clear_face = False
        elif any(k in hint for k in ("venue", "全景", "现场", "座谈会")):
            scene = "venue_overview"
            summary = "活动会场全景或整体环境画面"
            clear_face = False
        else:
            scene = image.scene_type or "general"
            summary = image.nearby_caption_hint[:60] or "活动现场实拍配图"
            clear_face = False
        return {
            "scene_type": scene,
            "visual_summary": summary,
            "has_clear_face": clear_face,
        }

    def build_canonical(
        self,
        *,
        raw_title: str,
        raw_paragraphs: list[str],
        tables: list[ExtractedTable],
        input_mode: InputMode,
        system_prompt: str,
    ) -> dict[str, Any]:
        # Clean and structure raw paragraphs; condense interview transcripts if needed
        cleaned_list: list[str] = []
        asr_applied: list[dict[str, str]] = []
        review_hints: list[str] = []

        if input_mode == "transcript":
            full_text = "\n".join(raw_paragraphs)
            corrected_text, asr_applied = self.guardrails.apply_asr_corrections(full_text)
            lines = [ln.strip() for ln in corrected_text.splitlines() if ln.strip()]
            # Synthesize structured thematic sections from long interview lines
            theme_intro = "本次围绕 Dravet 综合征患儿家庭夜间陪护痛点与监测需求开展线上深度访谈。参与家庭（涵盖3岁半至16岁不同年龄段患儿家长）分享了睡眠期发作特点、现有监测局限及复诊记录需求。"
            sleep_lines = [ln for ln in lines if any(k in ln for k in ("睡眠", "夜间", "发作", "无热", "发烧"))]
            device_lines = [ln for ln in lines if any(k in ln for k in ("手环", "心率", "血氧", "报警", "震动", "按钮"))]
            med_lines = [ln for ln in lines if any(k in ln for k in ("安定", "氯巴占", "妥泰", "维克泰", "复诊", "医生"))]

            sections = [
                ("一、睡眠期发作特点与陪护压力", " ".join(sleep_lines[:3])[:380] or theme_intro),
                ("二、夜间监测设备与防惊扰诉求", " ".join(device_lines[:3])[:380] or "多位家长建议优先采用手机端震动或轻量提示，避免设备强鸣响惊扰睡眠质量差的患儿，并希望增加高敏感模式与一键物理计时标记。"),
                ("三、急救用药习惯与复诊数据对齐", " ".join(med_lines[:3])[:380] or "在急救处置与复诊沟通中，家长普遍需要更精准地记录发作时长、心率血氧异常时段及急救用药情况，以便医生在有限接诊时间内评估调药方案。"),
                ("四、社群陪伴与后续产品打磨", "访谈最后，卓蔚团队表示将如实整理家长反馈推进方案优化，并持续通过社群陪伴支持患儿家庭。"),
            ]
            cleaned_list = [theme_intro] + [f"{h}\n{b}" for h, b in sections]
            review_hints.append("【待人工核对·隐私脱敏】原始逐字稿中涉及具体就诊医院、城市简称及家庭成员昵称，请传播小组终审确认已全部脱敏。")
            if asr_applied:
                review_hints.append(f"【待人工核对·ASR纠偏】已自动修正 {len(asr_applied)} 类口语医学同音词，请核对上下文是否完全准确。")
        else:
            # Confirmed draft mode: filter standalone table header noise if tables were already extracted
            table_cell_tokens = {
                cell.strip()
                for t in tables
                for cell in (t.headers + [c for row in t.rows for c in row])
                if cell.strip()
            }
            for p in raw_paragraphs:
                if p.strip() in table_cell_tokens and len(p.strip()) < 35:
                    continue
                cleaned_list.append(p)

        # Merge short heading-only paragraphs with the following body paragraph cleanly
        merged: list[tuple[str, str]] = []
        pending_heading = ""
        for idx, block in enumerate(cleaned_list):
            if "\n" in block:
                h, b = block.split("\n", 1)
                merged.append((h.strip(), b.strip()))
                continue
            is_short_heading = len(block) <= 38 and not block.endswith(("。", "！", "？", "；"))
            if is_short_heading and idx < len(cleaned_list) - 1:
                pending_heading = f"{pending_heading} {block}".strip() if pending_heading else block
            else:
                merged.append((pending_heading, block))
                pending_heading = ""
        if pending_heading:
            merged.append(("", pending_heading))

        paragraphs: list[CanonicalParagraph] = []
        total = max(1, len(merged))
        for idx, (heading, body) in enumerate(merged, start=1):
            pid = f"p_{idx:02d}"
            table_ref = None
            for t in tables:
                if idx == 1 and t.table_id == "tbl_01":
                    table_ref = t.table_id
            paragraphs.append(
                CanonicalParagraph(
                    paragraph_id=pid,
                    order=idx,
                    heading=heading or _extract_heading_for_paragraph(body, idx - 1),
                    text=body,
                    visual_slot_need=_infer_slot_need(f"{heading} {body}", idx - 1, total),
                    table_ref=table_ref,
                )
            )

        facts = _extract_facts_from_paragraphs(paragraphs, tables)
        lead_summary = paragraphs[0].text[:110].rstrip("，；。") + "。" if paragraphs else raw_title
        is_medical = any(
            k in raw_title + "".join(p.text for p in paragraphs)
            for k in ("临床", "药物", "Dravet", "SCN1A", "医院", "诊疗", "急救")
        )
        disclaimer = self.guardrails.mandatory_disclaimer_zh if is_medical else ""
        if is_medical:
            review_hints.append("【待人工核对·医疗合规】文中含疾病或临床研究数据，请确认未附加原稿外疗效承诺且文末免责声明完整。")

        return {
            "title": raw_title.strip() or "卓蔚宝贝专题内容",
            "summary": lead_summary,
            "publish_date": "2026-12-05",
            "collection": "医疗协作" if "药物" in raw_title or "临床" in raw_title else "患者关爱",
            "paragraphs": [p.model_dump() for p in paragraphs],
            "fact_atoms": [f.model_dump() for f in facts],
            "asr_corrections_applied": asr_applied,
            "review_hints": review_hints,
            "disclaimer": disclaimer,
        }

    def generate_channel_draft(
        self,
        *,
        channel: str,
        channel_spec: dict[str, Any],
        article: CanonicalArticle,
        images: list[AssetImage],
        system_prompt: str,
        content_style: str = "interview_journal",
    ) -> dict[str, Any]:
        placement_by_pid = {pl.paragraph_id: pl for pl in article.placements}
        all_pids = [p.paragraph_id for p in article.paragraphs]
        table_map = {t.table_id: t for t in article.tables}

        if channel == "website":
            blocks: list[ChannelBlock] = []
            for p in article.paragraphs:
                if p.heading:
                    blocks.append(ChannelBlock(block_type="h2", text=p.heading, source_paragraph_ids=[p.paragraph_id]))
                blocks.append(ChannelBlock(block_type="paragraph", text=p.text, source_paragraph_ids=[p.paragraph_id]))
                if p.table_ref and p.table_ref in table_map:
                    t = table_map[p.table_ref]
                    blocks.append(ChannelBlock(block_type="table", table_id=t.table_id, text=t.markdown, source_paragraph_ids=[p.paragraph_id]))
                if p.paragraph_id in placement_by_pid:
                    pl = placement_by_pid[p.paragraph_id]
                    blocks.append(
                        ChannelBlock(
                            block_type="image",
                            image_id=pl.image_id,
                            caption=pl.contextual_caption,
                            source_paragraph_ids=[p.paragraph_id],
                        )
                    )
            if article.disclaimer:
                blocks.append(ChannelBlock(block_type="disclaimer", text=article.disclaimer, source_paragraph_ids=[all_pids[-1]] if all_pids else []))
            return {
                "channel": "website",
                "title": article.title,
                "alternative_titles": [],
                "summary": article.summary,
                "blocks": [b.model_dump() for b in blocks],
                "hashtags": ["卓蔚宝贝", "Dravet综合征", article.collection],
                "review_flags": list(article.review_hints),
            }

        if channel == "wechat":
            # Narrative opening + structured sections (~800 chars concise adaptation) + table + figures + disclaimer
            blocks = []
            first_p = article.paragraphs[0] if article.paragraphs else None
            if first_p:
                blocks.append(ChannelBlock(block_type="quote", text=article.summary, source_paragraph_ids=[first_p.paragraph_id]))
            for p in article.paragraphs:
                if p.heading and p.heading != "核心导览":
                    blocks.append(ChannelBlock(block_type="h2", text=p.heading, source_paragraph_ids=[p.paragraph_id]))
                # Keep paragraphs crisp for mobile reading (~180-240 chars per paragraph block)
                text = p.text
                if len(text) > 260:
                    mid = text.find("。", 120)
                    if mid != -1 and mid < len(text) - 20:
                        blocks.append(ChannelBlock(block_type="paragraph", text=text[: mid + 1], source_paragraph_ids=[p.paragraph_id]))
                        blocks.append(ChannelBlock(block_type="paragraph", text=text[mid + 1 :].strip(), source_paragraph_ids=[p.paragraph_id]))
                    else:
                        blocks.append(ChannelBlock(block_type="paragraph", text=text, source_paragraph_ids=[p.paragraph_id]))
                else:
                    blocks.append(ChannelBlock(block_type="paragraph", text=text, source_paragraph_ids=[p.paragraph_id]))
                if p.table_ref and p.table_ref in table_map:
                    t = table_map[p.table_ref]
                    blocks.append(ChannelBlock(block_type="table", table_id=t.table_id, text=t.markdown, source_paragraph_ids=[p.paragraph_id]))
                if p.paragraph_id in placement_by_pid:
                    pl = placement_by_pid[p.paragraph_id]
                    blocks.append(
                        ChannelBlock(
                            block_type="image",
                            image_id=pl.image_id,
                            caption=pl.contextual_caption,
                            source_paragraph_ids=[p.paragraph_id],
                        )
                    )
            if article.disclaimer:
                blocks.append(ChannelBlock(block_type="disclaimer", text=article.disclaimer, source_paragraph_ids=[all_pids[-1]] if all_pids else []))
            return {
                "channel": "wechat",
                "title": article.title,
                "alternative_titles": [
                    f"关注｜{article.title}",
                    f"{article.collection}记录：{article.title[:24]}",
                ],
                "summary": article.summary,
                "blocks": [b.model_dump() for b in blocks],
                "hashtags": ["Dravet综合征", "罕见病", "卓蔚宝贝"],
                "review_flags": list(article.review_hints) + ["【待人工核对·公众号】请确认封面图与文末「阅读原文」链接已配置至 dravet.cn。"],
            }

        if channel == "xiaohongshu":
            style_key = content_style if content_style in _XHS_DEFAULT_TEMPLATE_MAP else (
                "interview_journal" if any(k in (article.title + article.summary) for k in ("访谈", "陪护", "逐字稿", "夜间", "家长")) else "medical_briefing"
            )
            tpl_id = _XHS_DEFAULT_TEMPLATE_MAP[style_key]
            theme_id = _XHS_DEFAULT_THEME_MAP[style_key]
            font_id = _XHS_DEFAULT_FONT_MAP[tpl_id]
            lead_facts = [f.statement for f in article.fact_atoms[:3]] or [p.text[:90] for p in article.paragraphs[:2]]
            src_summary = re.sub(r"\s+", " ", article.summary or (article.paragraphs[0].text if article.paragraphs else article.title)).strip()

            if style_key == "interview_journal":
                xhs_title = f"{article.title[:16]}｜真实夜守"
                alt_titles = [
                    "和几位Dravet家长夜聊完，我们想改这件事",
                    "夜里不敢合眼的两难：监控响还是不响？",
                    f"卓蔚共创记录｜{article.title[:12]}",
                ]
                opening = "昨晚和几位照护多年的 Dravet 爸妈深聊了一场，大家说得最多的一句话是：怕漏掉夜间发作，也怕仪器误报把好不容易睡着的孩子惊醒。"
                context_p = f"这次访谈里，家长们摊开了最真实的监测卡点：{src_summary[:110]}。文中提及的监测体验与阈值反馈，仅为受访家长个体经验记录，不同年龄段基线差异大，不作为发作报警标准，具体请以医生评估为准。"
                closing_p = "我们正把这批一线意见汇总到卓蔚的监测改进评估里。你家夜间陪护最常遇到哪一个具体两难？欢迎在评论区告诉我们，帮助下一版方案更贴近真实照护。"
                hashtags = ["Dravet综合征", "夜间陪护", "癫痫患儿家庭", "家庭支持", "卓蔚宝贝", "罕见病照护"]
            elif style_key == "event_report":
                xhs_title = f"{article.title[:16]}｜现场带回"
                alt_titles = [
                    "没能去现场的家长，这几个重点先收好",
                    f"这场交流聊透了什么｜{article.title[:10]}",
                    f"卓蔚现场记录｜{article.title[:12]}",
                ]
                opening = f"刚梳理完这次交流的完整文字记录与现场画面，先把没能到场的家庭最关心的实质回应拎出来：{src_summary[:72]}"
                context_p = "比起记住流程和名单，很多家长更需要的是把会上确认的边界与后续支持行动直接存下来。" + (
                    f" 本次沟通涉及的关键要点：{'；'.join(x[:48] for x in lead_facts[:2])}。" if lead_facts else ""
                )
                closing_p = "如果下一场对话会继续开麦，你最想先替自家孩子问哪一个实际问题？欢迎留在评论区，我们收集后带去现场。"
                hashtags = ["Dravet综合征", "罕见病科普", "医患沟通", "家庭支持", "卓蔚宝贝", "公益记录"]
            elif style_key == "care_handbook":
                xhs_title = f"{article.title[:16]}｜家人对齐"
                alt_titles = [
                    "发给一起轮班的家人！先对齐这几条底线",
                    f"别等慌神再翻记录｜{article.title[:12]}",
                    f"Dravet居家注意｜{article.title[:12]}",
                ]
                opening = "家里有老人搭手换班或半夜轮流看护时，最怕交接时一句话没交代清。我们按原始资料把这组照护边界整理成可存相册的清单卡。"
                context_p = f"重点围绕这次整理的核心场景：{src_summary[:100]}。建议提前和主治医生核好应急预案并同步给每一位共同照护人。"
                closing_p = "你们家里交接看护信息时，用手机备忘录还是床头纸质小卡片最顺手？欢迎留言分享给刚确诊的新家庭。"
                hashtags = ["Dravet综合征", "儿童居家照护", "热敏感惊厥", "罕见病照护", "卓蔚宝贝", "家庭支持"]
            else:
                xhs_title = f"{article.title[:16]}｜信源核清"
                alt_titles = [
                    "把三款在研新药进度一次核清｜信息截至12月",
                    f"别传偏了！{article.title[:14]}",
                    "看懂审评受理和临床招募的时间差",
                ]
                opening = "刷到新药消息时，家长群里最容易混成一团的，就是把“审评受理”“正在招募”和“马上可用”当成一回事。"
                context_p = f"卓蔚宝贝对照当前原文与登记信息做了逐项核查：{src_summary[:115]}。卡片里帮你把各品种所处阶段单独拆开，方便复诊前直接拿给主治医生对照。"
                closing_p = "信息截至 2026 年 12 月，具体状态以官方临床试验登记平台为准。你们复诊时最想先向医生确认哪一项入组条件或阶段进展？欢迎在评论区留言。"
                hashtags = ["Dravet综合征", "在研新药进展", "临床试验怎么看", "SCN1A基因", "罕见病科普", "卓蔚宝贝"]

            body_blocks = [
                ChannelBlock(block_type="paragraph", text=opening, source_paragraph_ids=all_pids[:1]),
                ChannelBlock(block_type="paragraph", text=context_p, source_paragraph_ids=all_pids[:2]),
                ChannelBlock(block_type="paragraph", text=closing_p, source_paragraph_ids=all_pids[-1:]),
            ]
            if article.disclaimer:
                body_blocks.append(ChannelBlock(block_type="disclaimer", text=article.disclaimer, source_paragraph_ids=all_pids[-1:]))

            from .cover_generator import DEFAULT_SEEDREAM_PROMPT

            cards = normalize_xhs_cards(
                None,
                title=article.title,
                summary=article.summary,
                blocks=body_blocks,
                article=article,
                content_style=style_key,
                template=tpl_id,
            )
            xhs_brief = _normalize_strategy_brief(
                None,
                channel="xiaohongshu",
                content_style=style_key,
                ref_item=_select_reference_for_generation("xiaohongshu", style_key),
                hook_override=f"采用「{'纸纹双色大字报 (Demo 4)' if tpl_id == 'paper_bold' else '手账衬线清单卡 (Demo 1)'}」首屏双行主标 + 反差胶囊句直击同路家长收藏动机。",
                visual_override=f"3:4 竖版卡片 ({tpl_id} / {theme_id}) + 去外链净版排版。",
            )
            return {
                "channel": "xiaohongshu",
                "title": xhs_title[:20],
                "alternative_titles": [t[:20] for t in alt_titles],
                "summary": opening[:100],
                "cover_text_suggestion": f"{article.title[:10]}\n关键信息核清",
                "card_template": tpl_id,
                "card_theme": theme_id,
                "card_style": {
                    "fontPreset": font_id,
                    "fontScale": 1.0,
                    "stickerPos": "top-right",
                    "seedreamPrompt": DEFAULT_SEEDREAM_PROMPT,
                    "stickerImageId": "",
                },
                "cards": cards,
                "blocks": [b.model_dump() for b in body_blocks],
                "hashtags": hashtags,
                "review_flags": list(article.review_hints) + ["【待人工核对·小红书】已按场景宣发逻辑剥离外链；请在「图文预览」核对版式、字体与首图状态后手工发布。"],
                "strategy_brief": xhs_brief,
            }

        if channel == "weibo":
            style_key = (content_style or "interview_journal").strip()
            weibo_mode = resolve_weibo_mode(style_key, article)
            snippet_src = (
                (article.fact_atoms[0].statement if article.fact_atoms else "")
                or article.summary
                or (article.paragraphs[0].text if article.paragraphs else "")
                or article.title
            )
            snippet_clean = re.sub(r"\s+", " ", snippet_src).strip().rstrip("。！？，；")
            second_src = (
                (article.fact_atoms[1].statement if len(article.fact_atoms) > 1 else "")
                or (article.paragraphs[1].text if len(article.paragraphs) > 1 else "")
                or article.summary
            )
            second_clean = re.sub(r"\s+", " ", str(second_src or "")).strip().rstrip("。！？，；")

            if weibo_mode == "paper_digest":
                tags = ["Dravet综合征"]
                title_clean = re.sub(r"\s+", " ", article.title or "").strip().rstrip("。！？，；")
                summary_clean = re.sub(r"\s+", " ", article.summary or "").strip().rstrip("。！？，；")
                lead_body = summary_clean if len(summary_clean) >= len(snippet_clean) else snippet_clean
                if title_clean and title_clean not in lead_body:
                    para1 = f"【文献速读】{title_clean[:28]}：{lead_body[:84]}。"
                else:
                    para1 = f"【文献速读】{lead_body[:108]}。"
                detail_src = second_clean if second_clean and second_clean[:16] not in lead_body else ""
                if not detail_src and article.paragraphs:
                    for p in article.paragraphs:
                        p_clean = re.sub(r"\s+", " ", p.text or "").strip().rstrip("。！？，；")
                        if p_clean and p_clean[:16] not in lead_body:
                            detail_src = p_clean
                            break
                para2_detail = f"研究进一步观察到{detail_src[:60]}。" if detail_src else ""
                para2 = (
                    f"{para2_detail}该研究属小样本或观察性设计，尚未纳入完整电生理或长期对照验证，暂不作为直接修改临床治疗方案的依据；"
                    "文中受访者提及的个体经验做法未经循证验证，切勿无医嘱效仿。"
                )
                body_blocks = [
                    ChannelBlock(block_type="paragraph", text=para1, source_paragraph_ids=all_pids[:1]),
                    ChannelBlock(block_type="paragraph", text=para2, source_paragraph_ids=all_pids[1:3] or all_pids[:1]),
                ]
                draft_summary = para1
                wb_disclaimer = "仅作公开发表文献的科普编译，不构成诊疗或用药建议，临床决策请遵医嘱。"
                first_comment_flag = "【评论区首评建议】发博后 1 分钟内由官博自评：补充第一作者/期刊/发表年份规范出处，并附纯文本 dravet.cn 完整译文归档。"
                visual_flag = "【配图策略】优先论文核心数据/机制图表汉化卡，或 1–2 张结构化文献要点长图（导出前务必裁去原公众号页眉与微信二维码）。"
            elif weibo_mode == "pipeline_brief":
                tags = ["Dravet综合征", "罕见病新药"]
                core_line = f"【在研进度速览】{snippet_clean[:56]}。各项目分期与入组边界各有差异，评估请以主治医生判断为准。"[:112]
                body_blocks = [ChannelBlock(block_type="paragraph", text=core_line, source_paragraph_ids=all_pids[:2])]
                draft_summary = core_line
                wb_disclaimer = "仅整理公开科研与临床进展，不构成诊疗或用药建议，是否入组请遵医嘱评估。"
                first_comment_flag = "【评论区首评建议（40-60字）】发博后1分钟内由官博自评：各项目NCT/受理号与完整阶段对照表已归档至官网 dravet.cn，复诊前可按需核对。"
                visual_flag = "【配图策略】优先 1 张横向多药对照信息长图（列清阶段边界与底栏免责）；若复用公众号长图，导出前务必裁去原公众号页眉与微信二维码。"
            elif weibo_mode == "care_checklist":
                tags = ["Dravet综合征", "儿童癫痫照护"]
                core_line = f"【照护清单】{snippet_clean[:44]}。文中个人做法仅为个体经验，因人而异，切勿作判断标准。你家最关心哪步？"[:112]
                body_blocks = [ChannelBlock(block_type="paragraph", text=core_line, source_paragraph_ids=all_pids[:2])]
                draft_summary = core_line
                wb_disclaimer = "仅作照护科普交流，不构成医疗建议，具体发作识别与急救请遵医嘱。"
                first_comment_flag = "【评论区首评建议（40-60字）】发博后1分钟内由官博自评：照护观察记录参考已整理至官网 dravet.cn。日常陪护中有哪些实操疑问？欢迎在评论区交流。"
                visual_flag = "【配图策略】优先去微信二维码的 1 张高清红线长图或 3 张极简信息卡，严禁附带聊天/录音截图或患儿正脸。"
            elif weibo_mode == "advocacy_node":
                tags = ["Dravet综合征", "罕见病科普"]
                core_line = f"【多方同行】{snippet_clean[:52]}。家庭不需要廉价同情，更需要被看见与并肩同行。愿转发让更多人了解吗？"[:112]
                body_blocks = [ChannelBlock(block_type="paragraph", text=core_line, source_paragraph_ids=all_pids[:2])]
                draft_summary = core_line
                wb_disclaimer = "活动分享的国内外进展仅作科普交流，具体诊疗与康复方案请遵医嘱。"
                first_comment_flag = "【评论区首评建议（40-60字）】发博后1分钟内由官博自评：大会照护、康复与校园沟通纪要已归档至官网 dravet.cn，关于校园融合或照护你最想看哪块？"
                visual_flag = "【配图策略】主题金句+现场/议题九宫格（避开患儿正脸）；可联动 @ 公益伙伴，严禁 @临床医生 背书。"
            else:  # story_excerpt
                tags = ["Dravet综合征", "让爱不罕见"]
                core_line = f"【温暖手记】{snippet_clean[:54]}。从慌乱守夜到彼此撑伞，我们把点滴记录留给同路家庭。"[:112]
                body_blocks = [ChannelBlock(block_type="paragraph", text=core_line, source_paragraph_ids=all_pids[:2])]
                draft_summary = core_line
                wb_disclaimer = "脱敏后的真实家庭故事分享，不代表普遍病程，亦不构成诊疗建议。"
                first_comment_flag = "【评论区首评建议（40-60字）】发博后1分钟内由官博自评：更多真实家庭手记与互助专栏已收录于官网 dravet.cn，致敬长夜里默默撑伞的爸妈。"
                visual_flag = "【配图与授权门禁】优先暖色调文字金句排版卡或去识别化插画，严禁露患儿正脸与真名；发前必核原作者微博二次分发授权。"

            blocks = body_blocks + [
                ChannelBlock(
                    block_type="disclaimer",
                    text=(article.disclaimer[:36] if article.disclaimer and len(article.disclaimer) <= 36 else wb_disclaimer),
                    source_paragraph_ids=all_pids[-1:],
                ),
            ]
            wb_brief = _normalize_strategy_brief(
                None,
                channel="weibo",
                content_style=style_key,
                ref_item=_select_reference_for_generation("weibo", style_key),
                hook_override=f"前 136 字折叠线前直出核心事实/痛点，外链与补充详情移至评论区首评（匹配模式：{weibo_mode}）。",
                visual_override=visual_flag.replace("【配图策略】", "").replace("【配图与授权门禁】", "").strip(),
            )
            raw_wb = {
                "channel": "weibo",
                "title": article.title[:40],
                "alternative_titles": [],
                "summary": draft_summary,
                "blocks": [b.model_dump() for b in blocks],
                "hashtags": tags,
                "review_flags": [
                    first_comment_flag,
                    visual_flag,
                    "【超话与频次规范】默认禁用 #癫痫[超话]#（已实证遭民营医院SEO与违规转药污染）；日更建议 <=1-2 条；严禁 @临床医生 背书。",
                ],
                "strategy_brief": wb_brief,
            }
            return normalize_weibo_draft(raw_wb, article=article, content_style=style_key, weibo_mode=weibo_mode)

        if channel == "douyin":
            is_story = content_style in ("interview_journal", "event_report") or any(
                k in (article.title + article.summary) for k in ("访谈", "陪护", "妈妈", "十周年")
            )
            hook_vo = (
                "口播：夜里摸到孩子额头突然发烫那一刻……其实家长心里最慌的，不是累，而是拿不准到底该等还是立刻处置。"
                if not is_story
                else f"口播：守过漫长夜晚的家长都懂……很多时候熬不住的不是辛苦，而是找不到一个能对照的真实参照。"
            )
            core_vo = (
                f"口播：我们把核心资料核了一遍……{article.summary[:72]}。把真实阶段和常见诱因分清楚，心里才不容易慌。"
            )
            boundary_vo = (
                "口播：一定要记住……每个孩子的发作阈值和基线都不一样，任何退热节奏、急救门槛或试药评估，都要提前和主治医生确认好。"
            )
            close_vo = "口播：点个小红心，转给家里一起守夜照护的亲人……你最想弄清哪一步，评论区告诉我。"
            script_blocks = [
                ChannelBlock(
                    block_type="quote",
                    text=f"【发布配文】{article.title[:22]}，看清这几步照护和研究边界，少走弯路。家里现在最关心的环节是哪一个？评论区聊聊。",
                    source_paragraph_ids=all_pids[:1],
                ),
                ChannelBlock(block_type="paragraph", text=f"【口播 [0-4s]】{hook_vo}", source_paragraph_ids=all_pids[:1]),
                ChannelBlock(block_type="paragraph", text=f"【口播 [4-20s]】{core_vo}", source_paragraph_ids=all_pids[:2]),
                ChannelBlock(block_type="paragraph", text=f"【口播 [20-34s]】{boundary_vo}", source_paragraph_ids=all_pids[-1:]),
                ChannelBlock(block_type="paragraph", text=f"【口播 [34-44s]】{close_vo}", source_paragraph_ids=all_pids[-1:]),
            ]
            if article.disclaimer:
                script_blocks.append(ChannelBlock(block_type="disclaimer", text=article.disclaimer, source_paragraph_ids=all_pids[-1:]))
            dy_title = f"{article.title[:16]}｜看清这4个关键点"
            dy_brief = _normalize_strategy_brief(
                None,
                channel="douyin",
                content_style=content_style,
                ref_item=_select_reference_for_generation("douyin", content_style),
                hook_override="0-4 秒抛具体照护场景/反常识钩子，禁用寒暄开场；4 拍节奏衔接豆包 Seed Audio 1.5 呼吸停顿。",
                visual_override="4 张 9:16 视觉节奏卡 + 克制微弱钢琴/大提琴铺底。",
            )
            return {
                "channel": "douyin",
                "title": dy_title,
                "alternative_titles": [],
                "summary": article.summary,
                "card_template": "vertical_beat",
                "cards": normalize_social_cards(None, channel="douyin", title=dy_title, summary=article.summary, blocks=script_blocks, article=article, content_style=content_style),
                "blocks": [b.model_dump() for b in script_blocks],
                "hashtags": ["Dravet综合征", "罕见病科普", "儿童夜间护理", "卓蔚宝贝"],
                "review_flags": [
                    "【导演配音】可直接点击「生成情感配音（豆包 Seed Audio 1.5）」合成带停顿呼吸与轻钢琴铺底的真人口播质感音频。",
                    "【隐私处理】若采用真实家长出镜或现场访谈画面，请对清晰人脸做局部虚化及声音微调处理。",
                ],
                "strategy_brief": dy_brief,
            }

        # English overseas channels: x_twitter, instagram, tiktok
        en_disclaimer = self.guardrails.mandatory_disclaimer_en
        if channel == "x_twitter":
            style_key = (content_style or "interview_journal").strip()
            src_corpus = " ".join(
                [article.title, article.summary] + [f.statement for f in article.fact_atoms[:4]] + [p.text[:160] for p in article.paragraphs[:2]]
            )
            nct_ids = re.findall(r"NCT\d{8}", src_corpus, re.IGNORECASE)
            has_stk = bool(re.search(r"STK-?001|Zorevunersen", src_corpus, re.IGNORECASE))
            has_lp352 = bool(re.search(r"LP352|Bexicaserin|贝卡色林", src_corpus, re.IGNORECASE))
            has_epx = bool(re.search(r"EPX-?100|Clemizole|克莱咪唑", src_corpus, re.IGNORECASE))
            has_heat = bool(re.search(r"DMCN|高温|heat|温度|Aledo", src_corpus, re.IGNORECASE))

            if style_key == "medical_briefing":
                tags = ["DravetSyndrome", "SCN1A", "RareDisease"]
                if has_stk or has_lp352 or has_epx:
                    t1 = "1/ Three Phase 3 #DravetSyndrome trials sit at distinct stages in China—do NOT merge their timelines. Here is the breakdown (1/4)"
                    t2 = (
                        "2/ Zorevunersen (STK-001"
                        + (f", {nct_ids[0]}" if nct_ids else "")
                        + "): SCN1A ASO studied as a disease-modifying candidate (approved ASMs exist, no DMT approved yet). China: accepted."
                    )
                    t3 = "3/ Bexicaserin (LP352): 5-HT2C agonist ASM, currently recruiting. EPX-100 (clemizole HCl): repurposed 5-HT2B/2C candidate, upcoming recruitment."
                    t4 = "4/ Trial participation is an individualized medical decision made with a specialist—never rely on unverified recruitment ads."
                elif has_heat:
                    t1 = "1/ Beyond infection fevers: why do heatwaves and sudden temperature shifts worry #DravetSyndrome families? A qualitative research summary (1/4)"
                    t2 = "2/ Caregivers reported increased seizure frequency or intensity during extreme heat and rapid AC-to-heat, bath, or swimming shifts."
                    t3 = "3/ Families used breathable clothing, fans/AC, and peak-heat avoidance. Qualitative interviews do not measure brain activity directly."
                    t4 = "4/ Crucial safety line: parent self-use of fever-reducers is unverified anecdote only—never medicate without fever or medical guidance."
                else:
                    t1 = "1/ Plain-language #DravetSyndrome research update: what the evidence shows—and where clinical boundaries remain clear (1/4)"
                    t2 = "2/ Typical Dravet syndrome is linked to SCN1A variants. Research insights must separate approved symptomatic ASMs from investigational therapies."
                    t3 = "3/ Individual tolerance, eligibility, and study designs vary widely; always review primary clinical registry details with a specialist."
                    t4 = "4/ Transparent evidence sharing empowers families without overclaiming timelines or outcomes."
                thread_items = [t1, t2, t3, t4]
                reply_refs = f"Refs: {', '.join(nct_ids[:3])} | " if nct_ids else ""
                reply_text = f"{reply_refs}Archive at dravet.cn. Educational information only — not medical advice; consult your pediatric neurologist."
                alt_flag = "【ALT Text Spec】Use comparison table or study figure graphic; write <=965-char descriptive ALT listing study sample, NCT IDs, and limits (zero minor faces)."
            elif style_key == "care_handbook":
                tags = ["DravetSyndrome", "EpilepsyCare", "RareDisease"]
                t1 = "1/ What daily warning signs and nighttime monitoring gaps matter most for #DravetSyndrome caregivers? Key takeaways (1/3)"
                t2 = "2/ Families note sleep-onset seizures can be subtle under blankets, and brief 3-minute clinic visits make structured symptom logs vital."
                t3 = "3/ Safety redline: individual parent observations or heart-rate notes are NOT clinical thresholds; exploratory tools are NOT approved medical devices."
                thread_items = [t1, t2, t3]
                reply_text = "Caregiving checklists archived at dravet.cn. Educational information only — not medical advice; confirm emergency plans with your doctor."
                alt_flag = "【ALT Text Spec】Use 16:9 checklist infographic (no commercial device brands or minor photos); write <=200-char descriptive ALT."
            elif style_key == "event_report":
                tags = ["DravetSyndrome", "RareDisease", "PatientAdvocacy"]
                t1 = "1/ How #DravetSyndrome families, clinicians, and global partners work together to bridge care and research across borders (1/3)"
                t2 = "2/ Multi-stakeholder exchanges connect patient voices with pediatric neurologists across daily care, rehab, school inclusion, and adult transition."
                t3 = "3/ Rare-disease families do not ask for pity—they ask to be seen, understood, and included as equal partners in shaping research and care."
                thread_items = [t1, t2, t3]
                reply_text = "Event milestone archive (check exact event date context) at dravet.cn. Educational summary only — not medical advice."
                alt_flag = "【ALT Text Spec】Use 4-photo adult/agenda collage or milestone graphic (zero unblurred minor faces, no clinician @ endorsement); write <=200-char descriptive ALT."
            else:
                tags = ["DravetSyndrome", "CaregiverVoices", "RareDisease"]
                t1 = "1/ \"Even stepping out for one minute feels daunting when seizures arrive silently in sleep.\" Voices from #DravetSyndrome caregivers (1/3)"
                t2 = "2/ Behind every translated guide and community resource are parents and volunteers supporting one another through long nights and clinic visits."
                t3 = "3/ Shared caregiving and steady rehabilitation remind families they are never walking this rare-disease road alone."
                thread_items = [t1, t2, t3]
                reply_text = "De-identified community story archive at dravet.cn (PII stripped). Educational reflection only — not medical advice."
                alt_flag = "【ALT Text Spec】Use typographic quote card or abstract illustration (NEVER unblurred minor faces/videos); write <=200-char descriptive ALT."

            blocks = [
                ChannelBlock(block_type="paragraph", text=t, source_paragraph_ids=all_pids[:2])
                for t in thread_items
            ]
            blocks.append(
                ChannelBlock(
                    block_type="disclaimer",
                    text=(reply_text if x_weighted_char_len(reply_text) <= 280 else f"Archive at dravet.cn. {en_disclaimer[:180]}"),
                    source_paragraph_ids=all_pids[-1:],
                )
            )
            x_brief = _normalize_strategy_brief(
                None,
                channel="x_twitter",
                content_style=style_key,
                ref_item=_select_reference_for_generation("x_twitter", style_key),
                hook_override="首帖零外链且严格 <=280 X 加权字符，将参考链接、NCT/DOI 与英文免责沉入末条 Reply。",
                visual_override=alt_flag.replace("【ALT Text Spec】", "").strip(),
            )
            raw_x = {
                "channel": "x_twitter",
                "title": f"Dravet Syndrome X Thread ({style_key})",
                "alternative_titles": [],
                "summary": thread_items[0],
                "blocks": [b.model_dump() for b in blocks],
                "hashtags": tags,
                "review_flags": [
                    alt_flag,
                    "【OVERSEAS X CONSENT GATE】发布前须核验图文具备海外 x.com 英文公开传播书面授权，严禁曝光未打码患儿正脸/姓名/医院/城市及并列访谈识别要素。",
                    "【Mode B Single-Post Option】实证显示 11/11 高赞原帖为单帖视觉锚点；若信息可放进图注 ALT(<=965字符)，可合并为 1 条<=280字符主帖+末条 Reply。",
                ],
                "strategy_brief": x_brief,
            }
            return normalize_x_draft(raw_x, article=article, content_style=style_key)

        if channel == "instagram":
            style_key = (content_style or "interview_journal").strip()
            src_corpus = " ".join(
                [article.title, article.summary] + [f.statement for f in article.fact_atoms[:4]] + [p.text[:160] for p in article.paragraphs[:2]]
            )
            has_pipeline = bool(re.search(r"STK-?001|Zorevunersen|LP352|Bexicaserin|EPX-?100|Clemizole", src_corpus, re.IGNORECASE))
            has_heat = bool(re.search(r"DMCN|高温|heat|温度|Aledo", src_corpus, re.IGNORECASE))

            if style_key == "medical_briefing" and has_pipeline:
                ig_demo_callout = (
                    "【Visual Demo · V5 4:5 Carousel (Zero Minor Faces)】"
                    "5 high-contrast 1080×1350 slides separating Zorevunersen (STK-001, DMT candidate, China accepted), "
                    "Bexicaserin (LP352, ASM, recruiting), and EPX-100 (upcoming). No clinic ads, no outbound URLs."
                )
                caption_text = (
                    "Three Phase III Dravet syndrome trials sit at different stages in China — don't merge their timelines.\n\n"
                    "Swipe this 5-slide visual guide to separate approved symptomatic anti-seizure meds (ASMs) from investigational "
                    "disease-modifying therapies (DMTs), and take the 3 clinic questions on Slide 5 to your pediatric neurologist.\n\n"
                    "Save this carousel for shared caregivers, and share which stage you want unpacked next. Full archive at dravet.cn (link in bio)."
                )
                ig_title = "3 Phase III Dravet Trials: Clear China Timelines"
                ig_tags = ["DravetSyndrome", "SCN1A", "ClinicalTrials", "RareDiseaseAwareness", "PediatricEpilepsy"]
            elif has_heat:
                ig_demo_callout = (
                    "【Visual Demo · V5 4:5 Carousel (Zero Minor Faces)】"
                    "5 clean educational slides summarizing DMCN 2026 qualitative heatwave/bath-shift triggers and cooling prep. "
                    "Explicitly marks parent fever-reducer self-use as unverified anecdote — NOT medical guidance."
                )
                caption_text = (
                    "Not every Dravet trigger is an infection fever — sudden temperature shifts matter too.\n\n"
                    "Swipe through 5 quick slides from DMCN 2026 caregiver observations covering heatwaves, AC-to-heat transitions, "
                    "practical cooling steps, and the safety line against unguided fever-reducer dosing.\n\n"
                    "Save for grandparents and school nurses sharing care routines. Archive at dravet.cn (link in bio)."
                )
                ig_title = "Heat Triggers & Cooling Checklist in Dravet Syndrome"
                ig_tags = ["DravetSyndrome", "HeatTriggers", "CaregiverSupport", "PediatricEpilepsy", "SCN1A"]
            elif style_key == "interview_journal":
                ig_demo_callout = (
                    "【Visual Demo · V3 Restrained B-Roll + 4:5 Quote Archive (Zero Minor Faces)】"
                    "Film 2–3s calm ambient clips ONLY (warm bedside lamp, notebook back-page, adult hands writing a care log, morning window light). "
                    "STRICT BAN: hospital ER footage, crying close-ups, minor faces, or city/hospital identifiers."
                )
                caption_text = (
                    "\"Even stepping out for one minute feels daunting when seizures arrive silently during sleep.\"\n\n"
                    "Across China, Dravet syndrome parents are turning long night watches into structured seizure logs that make "
                    "3-minute clinic checkups count. Swipe for key takeaways & bedside prep notes.\n\n"
                    "What helps you stay steady on hard nights? Drop a note for fellow caregivers. Archive at dravet.cn (link in bio)."
                )
                ig_title = "Quiet Nights: De-Identified Dravet Caregiver Notes"
                ig_tags = ["DravetSyndrome", "CaregiverVoices", "RareDisease", "NightWatch", "ZhuoweiBaby"]
            elif style_key == "event_report":
                ig_demo_callout = (
                    "【Visual Demo · V5 Coalition Milestone 4:5 Carousel (Zero Minor Faces)】"
                    "5 slides uniting pediatric neurology takeaways, family advocacy, and exact event month/year context. "
                    "No clinician personal endorsement tags; blur any minor faces if event photos are added."
                )
                caption_text = (
                    "Rare-disease families do not ask for pity — they ask to be seen, understood, and included as equal partners.\n\n"
                    "Swipe through key clinical, rehabilitation, and school-inclusion takeaways uniting families and pediatric neurologists "
                    "(verify exact conference date context on archive).\n\n"
                    "Save & share with allies walking beside Dravet families. Full notes at dravet.cn (link in bio)."
                )
                ig_title = "Working Together Across Care & Dravet Research"
                ig_tags = ["DravetSyndrome", "RareDiseaseAdvocacy", "PatientVoices", "PediatricEpilepsy", "GlobalRare"]
            else:
                ig_demo_callout = (
                    "【Visual Demo · V5 4:5 Care Checklist Carousel (Zero Minor Faces)】"
                    "5 swipeable checklist slides highlighting 'what NOT to do', seizure duration logging, and doctor-confirmed thresholds."
                )
                caption_text = (
                    "What NOT to do matters just as much as what to pack during a nighttime Dravet seizure.\n\n"
                    "Swipe this 5-slide checklist for side-lying airway basics, structured 3-minute neurology visit prep, and why one family's "
                    "monitor routine is never a universal threshold.\n\n"
                    "Save for every family caregiver sharing night watch. Archive at dravet.cn (link in bio)."
                )
                ig_title = "Dravet Night-Watch & Emergency Prep Checklist"
                ig_tags = ["DravetSyndrome", "EpilepsyCare", "CaregiverSupport", "SCN1A", "PediatricNeurology"]

            ig_blocks = [
                ChannelBlock(block_type="callout", text=ig_demo_callout, source_paragraph_ids=all_pids[:1]),
                ChannelBlock(block_type="paragraph", text=caption_text, source_paragraph_ids=all_pids[:2]),
                ChannelBlock(block_type="disclaimer", text=en_disclaimer, source_paragraph_ids=all_pids[-1:]),
            ]
            ig_brief = _normalize_strategy_brief(
                None,
                channel="instagram",
                content_style=style_key,
                ref_item=_select_reference_for_generation("instagram", style_key),
                hook_override="Caption 前 2 行（<=125 字符）先抛反差或照护痛点抓停留，零点击外链；4:5 卡片单页单核不超过 32 词。",
                visual_override=ig_demo_callout.split("】", 1)[-1].strip(),
            )
            return {
                "channel": "instagram",
                "title": ig_title,
                "alternative_titles": [],
                "summary": "5-slide 4:5 Instagram visual demo + native caregiver caption",
                "card_template": "ig_carousel",
                "card_theme": "ig_editorial",
                "cards": normalize_social_cards(None, channel="instagram", title=ig_title, summary=article.summary, blocks=ig_blocks, article=article, content_style=style_key),
                "blocks": [b.model_dump() for b in ig_blocks],
                "hashtags": ig_tags,
                "review_flags": [
                    "【OVERSEAS IG CONSENT GATE】已按 V5 4:5 轮播 / V3 克制空镜方案生成；发布前请确认海外授权、零患儿正脸与英文医疗边界。",
                ],
                "strategy_brief": ig_brief,
            }

        # tiktok
        style_key = (content_style or "interview_journal").strip()
        src_corpus = " ".join(
            [article.title, article.summary] + [f.statement for f in article.fact_atoms[:4]] + [p.text[:160] for p in article.paragraphs[:2]]
        )
        has_pipeline = bool(re.search(r"STK-?001|Zorevunersen|LP352|Bexicaserin|EPX-?100|Clemizole", src_corpus, re.IGNORECASE))
        has_heat = bool(re.search(r"DMCN|高温|heat|温度|Aledo", src_corpus, re.IGNORECASE))

        if style_key in ("medical_briefing", "event_report"):
            demo_format = "V2 Screen-Record Highlight + VO (135-155 WPM)"
            tk_demo_callout = (
                "【Shooting Demo · V2 Screen-Record Highlight (Zero Faces Needed)】"
                "Format: Clean screen recording of Workbench stage bar or paper table + yellow highlighter circling 1 line at a time + red border box on medical boundary. "
                "UI Safe Zone: keep large captions in center-upper 60% (avoid right 18% buttons & bottom 25% overlay). Target: 35–42s @ 140 WPM."
            )
            if has_pipeline:
                tk_caption = "Caption: Three Phase 3 Dravet trials in China do NOT share one timeline. Save this quick breakdown. #DravetSyndrome #SCN1A #RareDisease #PediatricEpilepsy"
                tk_title = "3 Phase 3 Dravet Trials: Don't Merge Timelines"
                b1 = "[0-4s | Shot: Screen-record highlighter circling 3 separate Phase 3 rows] VO: Stop grouping every new Dravet trial [PAUSE 0.5s] into *one* single timeline."
                b2 = "[4-18s | Shot: Zoom on Zorevunersen vs. Bexicaserin & EPX-100 rows] VO: In China, Zorevunersen targets SCN1A biology [PAUSE 0.5s] as an investigational DMT and is accepted — while Bexicaserin is recruiting ASMs, and EPX-100 comes next."
                b3 = "[18-30s | Shot: Red box around 'ASM vs DMT' & 'Doctor Evaluation'] VO: Approved seizure meds still do the daily lifting [PAUSE 0.5s] and *never* replace specialist trial screening with online hype."
                b4 = "[30-40s | Shot: Clean dravet.cn card & question banner] VO: Save this for your next clinic visit — which trial difference matters most to you?"
            elif has_heat:
                tk_caption = "Caption: Heatwaves & sudden bath/AC shifts in Dravet syndrome (DMCN 2026 summary). #DravetSyndrome #HeatTriggers #SCN1A #RareDisease"
                tk_title = "Heat Shifts in Dravet: DMCN 2026 Study Notes"
                b1 = "[0-4s | Shot: Screen-record highlighting 'heatwaves & sudden temp shifts' line] VO: Why do warm baths and summer heatwaves [PAUSE 0.5s] worry Dravet parents just like fevers?"
                b2 = "[4-18s | Shot: Highlight cooling checklist bullets] VO: A 2026 DMCN interview study saw families using breathable layers, shaded peak hours, and steady AC transitions."
                b3 = "[18-30s | Shot: Red callout box on study limitations] VO: But interviews aren't brain-wave trials [PAUSE 0.5s] — parent fever-reducer self-use is *never* medical advice without a fever plan."
                b4 = "[30-40s | Shot: Save & share card for school/family] VO: Save this reminder for everyone sharing warm-weather care — check your summer plan with your neurologist."
            else:
                tk_caption = "Caption: Plain-English Dravet evidence & community voice — zero hype, clear boundaries. #DravetSyndrome #RareDisease #SCN1A #PatientAdvocacy"
                tk_title = "Dravet Advocacy & Evidence: 4 Clear Anchors"
                b1 = "[0-4s | Shot: Screen-record circling key clinical & care milestone] VO: Rare-disease families aren't asking for pity [PAUSE 0.5s] — they need *clear* timelines and equal voice."
                b2 = "[4-18s | Shot: Highlight 2 key consensus takeaways] VO: When clinicians and parent organizations align, daily rescue prep and school support actually travel forward together."
                b3 = "[18-30s | Shot: Highlight exact date & medical boundary] VO: Always check exact study dates and keep *symptomatic* approved meds distinct from investigational pipelines."
                b4 = "[30-40s | Shot: dravet.cn bilingual archive card] VO: Share with someone advocating beside a rare-disease family — educational info only."
        else:
            demo_format = "V1 Desktop Hands-Only POV (115-130 WPM)"
            tk_demo_callout = (
                "【Shooting Demo · V1 Desktop Hands-Only POV (Zero Minor Faces)】"
                "Format: Top-down smartphone mount over quiet desk/bedside table. Props: digital thermometer, blank bedside seizure notebook, printed emergency card. "
                "UI Safe Zone: place 3-word screen headlines above hands (avoid bottom 25% & right 18%). Target: 35–42s @ 125 WPM."
            )
            tk_caption = "Caption: Night-watch Dravet prep: 3 bedside essentials & what NOT to put in a child's mouth. #DravetSyndrome #EpilepsyCare #SCN1A #CaregiverSupport"
            tk_title = "Dravet Night-Watch: 3 Desk Props, Zero Panic"
            b1 = "[0-4s | Shot: Overhead hands sliding thermometer & rescue card onto desk] VO: Stop guessing at three a.m. [PAUSE 0.5s] when a mild warmth or quiet sleep seizure starts."
            b2 = "[4-18s | Shot: Hands gently flipping open 1-page seizure log] VO: Keep *nothing* in the mouth during a seizure [PAUSE 0.5s] — stay calm, turn safely to the side, and time every minute."
            b3 = "[18-30s | Shot: Finger tapping 'Not a Medical Device' note on checklist] VO: Personal bedside logs speed up three-minute doctor visits [PAUSE 0.5s] — but parent wearable notes are *never* clinical thresholds."
            b4 = "[30-40s | Shot: Hands placing emergency card beside lamp] VO: Save this setup for anyone sharing night watch tonight — confirm your rescue steps with your neurologist."

        tk_blocks = [
            ChannelBlock(block_type="quote", text=tk_caption, source_paragraph_ids=all_pids[:1]),
            ChannelBlock(block_type="callout", text=tk_demo_callout, source_paragraph_ids=all_pids[:1]),
            ChannelBlock(block_type="paragraph", text=b1, source_paragraph_ids=all_pids[:1]),
            ChannelBlock(block_type="paragraph", text=b2, source_paragraph_ids=all_pids[:2]),
            ChannelBlock(block_type="paragraph", text=b3, source_paragraph_ids=all_pids[-1:]),
            ChannelBlock(block_type="paragraph", text=b4, source_paragraph_ids=all_pids[-1:]),
            ChannelBlock(block_type="disclaimer", text=en_disclaimer, source_paragraph_ids=all_pids[-1:]),
        ]
        tk_brief = _normalize_strategy_brief(
            None,
            channel="tiktok",
            content_style=style_key,
            ref_item=_select_reference_for_generation("tiktok", style_key),
            hook_override=f"0-3 秒动作/划重点视觉打断 + 零寒暄英文钩子；采用 {demo_format} 与 [PAUSE 0.5s] 节拍口播。",
            visual_override=tk_demo_callout.split("】", 1)[-1].strip(),
        )
        return {
            "channel": "tiktok",
            "title": tk_title,
            "alternative_titles": [],
            "summary": f"35-42s English TikTok {demo_format} script + synced 9:16 visual beat cards",
            "card_template": "vertical_beat",
            "cards": normalize_social_cards(None, channel="tiktok", title=tk_title, summary=article.summary, blocks=tk_blocks, article=article, content_style=style_key),
            "blocks": [b.model_dump() for b in tk_blocks],
            "hashtags": ["DravetSyndrome", "RareDisease", "SCN1A", "EpilepsyAwareness", "CaregiverSupport"],
            "review_flags": [
                f"【Shooting Demo · {demo_format}】分镜、安全字幕区与带停顿英文口播已对齐；可直接点击下方合成 Seed Audio 1.5 配音并核验海外授权。",
            ],
            "strategy_brief": tk_brief,
        }

    def generate_xiaohongshu_cards(
        self,
        *,
        article: CanonicalArticle,
        draft: ChannelDraft | None,
        content_style: str = "medical_briefing",
        template: str = "editorial_list",
        theme: str = "rose_journal",
        system_prompt: str = "",
    ) -> list[dict[str, Any]]:
        return normalize_xhs_cards(
            None,
            title=(draft.title if draft else "") or article.title,
            summary=(draft.summary if draft else "") or article.summary,
            blocks=draft.blocks if draft else [],
            article=article,
            content_style=content_style,
        )


def _strip_null_fields(data: dict[str, Any], *, nested_list_keys: tuple[str, ...]) -> dict[str, Any]:
    """Drop explicit null values on top-level and nested item dicts so Pydantic defaults apply."""

    clean = {k: v for k, v in data.items() if v is not None}
    for key in nested_list_keys:
        if isinstance(clean.get(key), list):
            clean[key] = [
                {ik: iv for ik, iv in item.items() if iv is not None} if isinstance(item, dict) else item
                for item in clean[key]
            ]
    return clean


def _extract_style_section(raw_style: str, section_prefix: str) -> str:
    """Strip YAML/comments and extract a specific level-2 markdown section when present."""

    body = raw_style
    if body.startswith("---"):
        end_s = body.find("\n---", 3)
        if end_s != -1:
            body = body[end_s + 4 :]
    body = re.sub(r"<!--.*?-->", "", body, flags=re.S).strip()
    m = re.search(rf"(?m)^{re.escape(section_prefix)}.*$", body)
    if not m:
        return body[:1200]
    start = m.start()
    nxt = re.search(r"(?m)^##\s+", body[m.end() :])
    end = (m.end() + nxt.start()) if nxt else len(body)
    return body[start:end].strip()


class OpenAICompatibleModelClient:
    """Live LLM adapter compatible with DashScope/Bailian, DeepSeek, and OpenAI endpoints."""

    provider_name = "openai_compatible"

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        text_model: str,
        vision_model: str,
        fallback: OfflineDeterministicModelClient,
        kernel: Kernel | None = None,
        timeout_seconds: float = 120.0,
    ):
        from openai import OpenAI

        self._client = OpenAI(
            api_key=api_key,
            base_url=base_url or None,
            timeout=timeout_seconds,
            max_retries=0,
        )
        self.text_model = text_model
        self.vision_model = vision_model
        self.fallback = fallback
        self.kernel = kernel

    def _chat_json(
        self,
        *,
        system_prompt: str,
        user_content: Any,
        model: str,
        disable_thinking: bool = True,
    ) -> dict[str, Any]:
        span = self.kernel.runlog.current() if (self.kernel and self.kernel.runlog) else None
        if self.kernel is not None:
            veto = self.kernel.bail(MODEL_BEFORE_REQUEST, {"model": model, "span": span})
            if veto is not None:
                raise ModelCallVetoed(veto)
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
            "temperature": 0.3,
        }
        should_disable = disable_thinking and os.getenv("ZHUOWEI_DISABLE_THINKING", "1").strip().lower() not in ("0", "false", "no", "off")
        if should_disable:
            kwargs["extra_body"] = {"thinking": {"type": "disabled"}}
        try:
            resp = self._client.chat.completions.create(**kwargs)
        except Exception as first_exc:
            msg = str(first_exc).lower()
            if should_disable and any(k in msg for k in ("extra", "thinking", "unknown", "unsupported", "400")):
                kwargs.pop("extra_body", None)
                resp = self._client.chat.completions.create(**kwargs)
            else:
                raise
        if span is not None and resp.usage is not None:
            span.update(
                {
                    "model": model,
                    "prompt_tokens": resp.usage.prompt_tokens,
                    "completion_tokens": resp.usage.completion_tokens,
                    "total_tokens": resp.usage.total_tokens,
                }
            )
        if self.kernel is not None:
            self.kernel.emit(MODEL_AFTER_RESPONSE, {"model": model, "span": span})
        raw = resp.choices[0].message.content or "{}"
        cleaned = _strip_json_fences(raw)
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            start = cleaned.find("{")
            end = cleaned.rfind("}")
            if start != -1 and end > start:
                return json.loads(cleaned[start : end + 1])
            raise

    def analyze_image(self, image: AssetImage, *, system_prompt: str) -> dict[str, Any]:
        if os.getenv("ZHUOWEI_ENABLE_VISION", "0").strip().lower() not in ("1", "true", "yes", "on"):
            return self.fallback.analyze_image(image, system_prompt=system_prompt)
        img_path = Path(image.file_path)
        if not img_path.exists():
            return self.fallback.analyze_image(image, system_prompt=system_prompt)
        b64 = base64.b64encode(img_path.read_bytes()).decode("ascii")
        ext = img_path.suffix.lstrip(".").lower() or "jpeg"
        prompt = (
            "请分析这张公益活动或医疗科普配图，严格输出JSON对象："
            '{"scene_type": "venue_overview|speaker|roundtable|materials|group_photo|general", '
            '"visual_summary": "20字以内客观画面描述", "has_clear_face": true/false}。'
            f"已有提示：{image.micro_label} {image.nearby_caption_hint}"
        )
        try:
            return self._chat_json(
                system_prompt=system_prompt,
                user_content=[
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:image/{ext};base64,{b64}"}},
                ],
                model=self.vision_model,
            )
        except Exception:
            return self.fallback.analyze_image(image, system_prompt=system_prompt)

    def build_canonical(
        self,
        *,
        raw_title: str,
        raw_paragraphs: list[str],
        tables: list[ExtractedTable],
        input_mode: InputMode,
        system_prompt: str,
    ) -> dict[str, Any]:
        numbered = "\n".join(f"[{i+1}] {p}" for i, p in enumerate(raw_paragraphs))
        tbl_info = "\n".join(t.markdown for t in tables)
        instruction = (
            "请将以下原始文稿整理为卓蔚宝贝官网标准母稿（SSOT），严格输出JSON：\n"
            '{"title": "...", "summary": "80字内客观摘要", "publish_date": "YYYY-MM-DD", '
            '"collection": "患者关爱|医疗协作|社会倡导", '
            '"paragraphs": [{"paragraph_id": "p_01", "order": 1, "heading": "可选小标题", "text": "段落正文", "visual_slot_need": "venue_overview|speaker|roundtable|materials|group_photo|none", "table_ref": null}], '
            '"fact_atoms": [{"fact_id": "fact_01", "category": "clinical|metric|date|disclaimer", "statement": "关键事实", "source_paragraph_id": "p_01"}], '
            '"asr_corrections_applied": [{"wrong": "...", "correct": "..."}], '
            '"review_hints": ["待人工核对提醒"], "disclaimer": "免责声明(若涉医疗必填)"}\n'
            f"输入模式：{input_mode}\n原标题：{raw_title}\n正文：\n{numbered}\n表格：\n{tbl_info}"
        )
        try:
            res = self._chat_json(
                system_prompt=system_prompt,
                user_content=instruction,
                model=self.text_model,
                disable_thinking=False,
            )
            return _strip_null_fields(res, nested_list_keys=("paragraphs", "fact_atoms", "asr_corrections_applied"))
        except Exception:
            return self.fallback.build_canonical(
                raw_title=raw_title,
                raw_paragraphs=raw_paragraphs,
                tables=tables,
                input_mode=input_mode,
                system_prompt=system_prompt,
            )

    def generate_channel_draft(
        self,
        *,
        channel: str,
        channel_spec: dict[str, Any],
        article: CanonicalArticle,
        images: list[AssetImage],
        system_prompt: str,
        content_style: str = "interview_journal",
    ) -> dict[str, Any]:
        ssot_json = json.dumps(article.model_dump(), ensure_ascii=False)
        extra_rules: list[str] = []
        style_skill_file = Path(__file__).resolve().parents[2] / "skills" / "styles" / f"{content_style}.md"
        if style_skill_file.exists():
            raw_style = style_skill_file.read_text(encoding="utf-8")
            if channel == "wechat":
                focused_style = _extract_style_section(raw_style, "## 二、")
            elif channel == "website":
                focused_style = _extract_style_section(raw_style, "## 一、")
            else:
                focused_style = _extract_style_section(raw_style, "## 四、")
            extra_rules.append(f"- 【当前选定内容风格 ({content_style})】\n{focused_style[:1600]}")
        if channel_spec.get("language", "zh") == "zh":
            extra_rules.append(
                "- 严禁输出任何 HTML 标签或样式源码（如 `<section>`、`<div>`、`<p>`、`<strong>`、`style=`），所有正文 block.text 仅写干净纯文本，系统会在复制/导出时自动套用秀米和官网排版皮肤。"
            )
            extra_rules.append(
                "- 发布主体必须称「卓蔚宝贝」或「我们」，严禁写成「机构」「该机构」「项目组」；严禁在中文药名/医学名词后附带英文括号译注（如禁止「苯巴比妥（phenobarbital）」）。"
            )
            if channel in ("website", "wechat"):
                extra_rules.append(
                    "- `title` 与 `alternative_titles`（3条）必须均为可直接公开发布的平实通稿标题，禁止出现「内部主源」「母稿」等内部标签，也严禁《当夜晚成为照护前线》《隔着一堵墙的夜》这类文艺抒情或浮夸悬念标题。"
                )
        if channel == "website":
            extra_rules.append(
                "- 【官网通稿要求】采用平实、准确、克制的新闻通稿语态（严禁散文特写腔或浮夸修辞），总正文字数严格控制在 1000～1800 字之间，保留完整关键数字与原话引用；禁止出现「访谈开场与保密说明」「访谈结束」等会议纪要小节。"
            )
        elif channel == "wechat":
            wechat_style_rules = {
                "interview_journal": (
                    "- 【公众号 · 访谈手记重构要求】将母稿精简重构为 **900～1250 字** 温暖手记长文（严禁照搬完整母稿，每段 60～130 字）。"
                    "聚焦 1～2 户家庭场景主线，保留 1～2 句高质感家长原话用 `quote` 块输出，尽量用顺畅叙述段而非生硬清单。"
                ),
                "medical_briefing": (
                    "- 【公众号 · 医疗前沿进展要求】保留全部数字、NCT/受理号、入组条件或研究局限性，压缩背景过渡至 **850～1250 字**。"
                    "所有 `h2` 必须采用「01｜...」「02｜...」数字编号前缀；平行参数/核心结论列表用 `bullets` 块输出（将渲染为钴蓝列表）；"
                    "研究意义/局限性或编者思考用 `callout` 块输出（将渲染为「编者按」框）；有表格数据时保留 `table` 块，并在末段附 `disclaimer` 块注明资料来源与科普边界。"
                ),
                "event_report": (
                    "- 【公众号 · 公益活动报道要求】按「NEWS 导语（时间/事件/意义）➔ 成果与数字（用 `bullets` 块）➔ 多方观点碰撞与一线家庭细节（配 `quote`）➔ 新阶段行动计划（用 `callout` 总结）」重构成 **800～1150 字** 新闻快讯；"
                    "删去嘉宾头衔长名单、会议主持报幕与“圆满闭幕”套话。"
                ),
                "care_handbook": (
                    "- 【公众号 · 照护实用手册要求】保持 **850～1300 字** 高保真输出（保留约 90% 实操动作、体温/时长阈值与步骤，禁止过度概括删漏）；"
                    "分步动作或检查清单拆进 `bullets` 块（将渲染为蓝框投影卡片），禁忌与急症送医红线放进 `callout` 块（将渲染为珊瑚红提醒卡），文末附 `disclaimer` 安全边界提示。"
                ),
            }
            extra_rules.append(wechat_style_rules.get(content_style, wechat_style_rules["interview_journal"]))
        weibo_mode: str | None = None
        if channel == "weibo":
            weibo_mode = resolve_weibo_mode(content_style, article)
            wb_prompt = _load_weibo_skill_prompt(weibo_mode)
            if wb_prompt:
                extra_rules.append(f"- 【微博专属 Skill 创作规范（已自动匹配模式：{weibo_mode}）】\n{wb_prompt}")
        elif channel in ("xiaohongshu", "douyin", "instagram", "tiktok", "x_twitter"):
            skill_file = Path(__file__).resolve().parents[2] / "skills" / f"{channel}-writer" / "SKILL.md"
            if skill_file.exists():
                raw_skill = _strip_skill_frontmatter(skill_file.read_text(encoding="utf-8"))
                extra_rules.append(f"- 【{channel_spec['name']}专属 Skill 创作规范】\n{raw_skill}")
        matched_ref = _select_reference_for_generation(channel, content_style)
        if matched_ref is not None:
            extra_rules.append(
                "- 【本渠道实证标杆参考 Few-Shot + 反例避坑（先定方案再写正文）】\n"
                f"  · 标杆案例：{matched_ref['title']}（{matched_ref.get('format_tag') or matched_ref['persona']}）\n"
                f"  · 钩子公式：{matched_ref['hook_formula']}\n"
                f"  · 正向参考样例：{matched_ref.get('gold_excerpt', '')}\n"
                f"  · 必须避开的反例雷区：{matched_ref.get('neg_pitfall', '')}"
            )
        rules_block = ("\n额外执行约束：\n" + "\n".join(extra_rules) + "\n") if extra_rules else "\n"
        xhs_schema = (
            '"card_template": "editorial_list|paper_bold", "card_theme": "rose_journal|steel_poster|zhuowei_blue|sage_care", '
            '"cards": ['
            '{"id": "card_01", "type": "cover", "eyebrow": "卓蔚宝贝 · 场景标识", "title": "主标题第1行\\n主标题第2行", "lead": "32-58字导语", "intro_line": "10-20字过渡句：", "items": [{"num": "01", "lead_tag": "短关键词", "pill_text": "10-20字大字报胶囊短句", "body": "55-95字紧扣母稿要点（可用**重点**标注）"}], "footer": "卓蔚宝贝支持中心 · dravet.cn"}, '
            '{"id": "card_02", "type": "list", "header_title": "紧凑单行眉题", "items": [{"num": "02", "lead_tag": "短关键词", "pill_text": "10-20字胶囊短句", "body": "..."}], "callout": "仅最后一页填截止时间与医生评估提醒", "footer": "卓蔚宝贝支持中心 · dravet.cn"}'
            '], '
            if channel == "xiaohongshu"
            else (
                '"card_template": "' + ("ig_carousel" if channel == "instagram" else "vertical_beat") + '", '
                '"cards": [{"id": "scard_01", "type": "cover", "num": "01", "tag": "4-12 chars", "headline": "Punchy headline", "subtext": "Concise context", "callout": "Optional disclaimer on last slide"}], '
                if channel in ("instagram", "tiktok", "douyin")
                else ""
            )
        )
        strategy_schema = (
            '"strategy_brief": {"reference_title": "借鉴的标杆打法名", '
            '"hook_rationale": "1句话说明首句/前136字/前3秒为何这样切入", '
            '"pitfalls_avoided": ["针对本素材主动避开的第1个雷区", "第2个医疗或平台限流坑"], '
            '"visual_direction": "配图/ALT/轮播或零露脸拍摄机位建议"}, '
            if matched_ref is not None
            else ""
        )
        target_len_spec = (
            str(_WEIBO_MODE_META[weibo_mode]["target_length_prompt"])
            if (channel == "weibo" and weibo_mode in _WEIBO_MODE_META)
            else str(channel_spec.get("target_length", ""))
        )
        caption_fewshot = (
            '\n配图与图例 Few-Shot 示例（须直接复用母稿 placements 中的 contextual_caption，保持「图N：简短说明」）：'
            '{"block_type": "image", "image_id": "img_xxx", "caption": "图1：STK-001 临床进度截图", "source_paragraph_ids": ["p_02"]} / '
            '{"block_type": "image", "image_id": "img_yyy", "caption": "图2：医患交流会现场讨论", "source_paragraph_ids": ["p_04"]}\n'
            if (channel in ("website", "wechat") and article.placements)
            else ""
        )
        instruction = (
            f"请严格基于以下母稿SSOT生成【{channel_spec['name']}】草稿。\n"
            f"平台要求：{channel_spec.get('rule_basis', '')}；目标长度：{target_len_spec}。"
            f"{rules_block}{caption_fewshot}"
            "必须输出JSON，先输出strategy_brief策略定调，再输出blocks，且每个block的source_paragraph_ids必须引用母稿中真实存在的paragraph_id：\n"
            '{"channel": "' + channel + '", "title": "...", "alternative_titles": ["..."], "summary": "...", '
            '"cover_text_suggestion": "可选封面短字", '
            + xhs_schema
            + strategy_schema
            + '"blocks": [{"block_type": "h2|paragraph|bullets|callout|quote|table|image|video|disclaimer", "text": "...", "image_id": "", "caption": "", "table_id": "", "source_paragraph_ids": ["p_01"]}], '
            '"hashtags": ["..."], "review_flags": ["待人工核对项"]}\n'
            f"母稿SSOT：\n{ssot_json}"
        )
        try:
            res = self._chat_json(
                system_prompt=system_prompt,
                user_content=instruction,
                model=self.text_model,
                disable_thinking=True,
            )
            cleaned = _strip_null_fields(res, nested_list_keys=("blocks", "cards"))
            if channel == "weibo":
                cleaned = normalize_weibo_draft(
                    cleaned,
                    article=article,
                    content_style=content_style,
                    weibo_mode=weibo_mode,
                )
            elif channel == "x_twitter":
                cleaned = normalize_x_draft(cleaned, article=article, content_style=content_style)
            if channel == "xiaohongshu":
                style_k = content_style if content_style in _XHS_DEFAULT_TEMPLATE_MAP else "medical_briefing"
                tpl_chosen = str(cleaned.get("card_template") or _XHS_DEFAULT_TEMPLATE_MAP[style_k])
                cleaned["card_template"] = tpl_chosen
                cleaned["card_theme"] = str(cleaned.get("card_theme") or _XHS_DEFAULT_THEME_MAP[style_k])
                from .cover_generator import DEFAULT_SEEDREAM_PROMPT

                if not isinstance(cleaned.get("card_style"), dict):
                    cleaned["card_style"] = {
                        "fontPreset": _XHS_DEFAULT_FONT_MAP.get(tpl_chosen, "editorial_serif"),
                        "fontScale": 1.0,
                        "stickerPos": "top-right",
                        "seedreamPrompt": DEFAULT_SEEDREAM_PROMPT,
                        "stickerImageId": "",
                    }
                raw_blks = [ChannelBlock(**b) for b in cleaned.get("blocks", []) if isinstance(b, dict)]
                cleaned["cards"] = normalize_xhs_cards(
                    cleaned.get("cards"),
                    title=str(cleaned.get("title") or article.title),
                    summary=str(cleaned.get("summary") or article.summary),
                    blocks=raw_blks,
                    article=article,
                    content_style=content_style,
                    template=tpl_chosen,
                )
            elif channel in ("instagram", "tiktok", "douyin"):
                raw_blks = [ChannelBlock(**b) for b in cleaned.get("blocks", []) if isinstance(b, dict)]
                cleaned["card_template"] = str(cleaned.get("card_template") or ("ig_carousel" if channel == "instagram" else "vertical_beat"))
                cleaned["cards"] = normalize_social_cards(
                    cleaned.get("cards"),
                    channel=channel,
                    title=str(cleaned.get("title") or article.title),
                    summary=str(cleaned.get("summary") or article.summary),
                    blocks=raw_blks,
                    article=article,
                    content_style=content_style,
                )
            cleaned["strategy_brief"] = _normalize_strategy_brief(
                cleaned.get("strategy_brief"),
                channel=channel,
                content_style=content_style,
                ref_item=matched_ref,
            )
            return cleaned
        except Exception:
            return self.fallback.generate_channel_draft(
                channel=channel,
                channel_spec=channel_spec,
                article=article,
                images=images,
                system_prompt=system_prompt,
                content_style=content_style,
            )

    def generate_xiaohongshu_cards(
        self,
        *,
        article: CanonicalArticle,
        draft: ChannelDraft | None,
        content_style: str = "medical_briefing",
        template: str = "editorial_list",
        theme: str = "rose_journal",
        system_prompt: str = "",
    ) -> list[dict[str, Any]]:
        ssot_json = json.dumps(article.model_dump(), ensure_ascii=False)
        draft_title = (draft.title if draft else "") or article.title
        draft_summary = (draft.summary if draft else "") or article.summary
        instruction = (
            f"请基于以下卓蔚宝贝母稿SSOT，按当前真实宣发场景（{content_style}）生成一套适配【{'纸纹双色大字报 (Demo 4)' if template == 'paper_bold' else '手账衬线清单卡 (Demo 1)'}】的 3～5 页图文卡片数据。\n"
            "严格遵守：\n"
            "1. 紧扣眼前母稿本身传递的核心事实与宣发增量，严禁编造母稿未提及的凑数条款。\n"
            "2. 第 1 页 (type=\"cover\") 包含：eyebrow（6-14字）、title（10-18字且用 \\n 断成均衡两行）、lead（30-56字导语）、intro_line（10-20字冒号结尾过渡句）、items（仅 1 条 num=\"01\"，包含 lead_tag、pill_text 10-20字反差/痛点短句、body 55-95字可用**重点**标注）。\n"
            "3. 第 2～N 页 (type=\"list\") 包含：header_title（单行紧凑眉题）、title（可为该页单独写两行主标题）、items（Demo 1 每页 1-2 条，Demo 4 每页 1 条），仅最后一页在 callout 中写出信息截止时间与主治医生评估提醒。\n"
            "4. 严禁输出任何网址、微信号、夸大疗效词或 AI 腔。\n"
            '仅输出 JSON：{"cards": [...]}\n'
            f"内容风格：{content_style}；当前标题参考：{draft_title}\n"
            f"母稿SSOT：\n{ssot_json}"
        )
        try:
            res = self._chat_json(
                system_prompt=system_prompt or "你是卓蔚宝贝公益小红书宣发与视觉编辑，只输出严格JSON。",
                user_content=instruction,
                model=self.text_model,
                disable_thinking=True,
            )
            return normalize_xhs_cards(
                res.get("cards"),
                title=draft_title,
                summary=draft_summary,
                blocks=draft.blocks if draft else [],
                article=article,
                content_style=content_style,
                template=template,
            )
        except Exception:
            return self.fallback.generate_xiaohongshu_cards(
                article=article,
                draft=draft,
                content_style=content_style,
                template=template,
                theme=theme,
                system_prompt=system_prompt,
            )


def build_model_client_from_env(
    guardrails: PromptGuardrailStore,
    kernel: Kernel | None = None,
) -> ModelClient:
    """Resolve live OpenAI-compatible client from env vars or fall back deterministically."""

    fallback = OfflineDeterministicModelClient(guardrails)
    if os.getenv("ZHUOWEI_OFFLINE_ONLY", "").lower() in ("1", "true", "yes"):
        return fallback

    api_key = ""
    base_url = ""
    default_model = "DeepSeek-V4.1-Flash-1017"
    if os.getenv("ZHUOWEI_API_KEY"):
        api_key = os.getenv("ZHUOWEI_API_KEY", "").strip()
        base_url = os.getenv("ZHUOWEI_BASE_URL", "").strip()
    elif os.getenv("OPENAI_API_KEY"):
        api_key = os.getenv("OPENAI_API_KEY", "").strip()
        base_url = os.getenv("OPENAI_BASE_URL", "").strip()
    elif os.getenv("DEEPSEEK_API_KEY"):
        api_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
        base_url = (os.getenv("DEEPSEEK_BASE_URL") or "https://api.deepseek.com").strip()
    elif os.getenv("DASHSCOPE_API_KEY"):
        api_key = os.getenv("DASHSCOPE_API_KEY", "").strip()
        base_url = os.getenv("DASHSCOPE_BASE_URL", "").strip()
        default_model = "qwen-plus"

    if not api_key or api_key.startswith(("replace", "your_", "sk-replace")):
        return fallback
    text_model = os.getenv("ZHUOWEI_TEXT_MODEL") or default_model
    vision_model = os.getenv("ZHUOWEI_VISION_MODEL") or text_model
    timeout = float(os.getenv("ZHUOWEI_MODEL_TIMEOUT_SECONDS") or "120")
    return OpenAICompatibleModelClient(
        api_key=api_key,
        base_url=base_url,
        text_model=text_model,
        vision_model=vision_model,
        fallback=fallback,
        kernel=kernel,
        timeout_seconds=timeout,
    )
