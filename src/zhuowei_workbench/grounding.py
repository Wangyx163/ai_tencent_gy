"""Bidirectional image-text semantic grounding and channel-aware image sequencing."""

from __future__ import annotations

import re
from typing import Any

from .domain import AssetImage, CanonicalArticle, CanonicalParagraph, ImagePlacement


def tokenize_cn_en(text: str) -> set[str]:
    """Extract English/alphanumeric tokens and Chinese character bigrams for lightweight semantic overlap."""

    lowered = text.lower()
    tokens: set[str] = set(re.findall(r"[a-z0-9][a-z0-9\-_.]{1,}", lowered))
    cn_runs = re.findall(r"[\u4e00-\u9fff]{2,}", text)
    for run in cn_runs:
        for i in range(len(run) - 1):
            tokens.add(run[i : i + 2])
    return tokens


def _scene_compatibility(scene_type: str, slot_need: str) -> tuple[float, str]:
    if slot_need == "none":
        return (0.0, "")
    if scene_type == slot_need:
        return (0.28, f"场景完全匹配({scene_type})")
    compatible_pairs = {
        ("document_embedded", "speaker"),
        ("document_embedded", "materials"),
        ("materials", "speaker"),
        ("venue_overview", "general"),
        ("roundtable", "general"),
        ("speaker", "general"),
    }
    if (scene_type, slot_need) in compatible_pairs or (slot_need, scene_type) in compatible_pairs:
        return (0.12, f"场景兼容({scene_type}->{slot_need})")
    return (0.0, "")


def score_image_paragraph_pair(
    image: AssetImage,
    paragraph: CanonicalParagraph,
    total_paragraphs: int,
) -> tuple[float, str]:
    """Score how well `image` belongs under `paragraph` based on labels, hints, and slot semantics."""

    reasons: list[str] = []
    img_text = " ".join(
        part for part in (image.micro_label, image.nearby_caption_hint, image.visual_summary, image.filename) if part
    )
    para_text = f"{paragraph.heading} {paragraph.text}"

    img_tokens = tokenize_cn_en(img_text)
    para_tokens = tokenize_cn_en(para_text)
    overlap = img_tokens & para_tokens
    lexical_score = 0.0
    if img_tokens and para_tokens:
        lexical_score = min(0.55, (len(overlap) / max(3, min(len(img_tokens), 18))) * 0.55)
    if lexical_score > 0.05:
        reasons.append(f"关键词语义重合({len(overlap)}项)")

    scene_score, scene_reason = _scene_compatibility(image.scene_type, paragraph.visual_slot_need)
    if scene_reason:
        reasons.append(scene_reason)

    proximity_score = 0.0
    if image.near_paragraph_index is not None and total_paragraphs > 0:
        # Map raw near_paragraph_index proportionally into canonical paragraph order
        target_order = min(total_paragraphs, max(1, image.near_paragraph_index + 1))
        dist = abs(paragraph.order - target_order)
        if dist == 0:
            proximity_score = 0.25
            reasons.append("原稿段落邻近锚定")
        elif dist == 1:
            proximity_score = 0.12
            reasons.append("相邻段落邻近参考")

    total_score = round(min(0.99, lexical_score + scene_score + proximity_score + 0.08), 3)
    return total_score, ("；".join(reasons) if reasons else "基础语境匹配")


_FIG_CAP_PREFIX_RE = re.compile(r"^图\s*\d+\s*[:：]?\s*")


def synthesize_contextual_caption(
    image: AssetImage,
    paragraph: CanonicalParagraph,
    fig_index: int | None = None,
) -> str:
    """Build a concise, clean caption (`图N：...`) grounded in visual label or paragraph heading."""

    label = _FIG_CAP_PREFIX_RE.sub("", image.micro_label.strip()).strip()
    hint = _FIG_CAP_PREFIX_RE.sub("", image.nearby_caption_hint.strip()).strip()
    visual = _FIG_CAP_PREFIX_RE.sub("", image.visual_summary.strip()).strip()

    raw_desc = ""
    if label and len(label) >= 2:
        raw_desc = label[:16]
    elif hint and len(hint) <= 20 and not hint.endswith(("。", "，")):
        raw_desc = hint[:16]
    elif visual:
        raw_desc = visual[:16]
    elif paragraph.heading and paragraph.heading not in ("核心导览",):
        raw_desc = f"{paragraph.heading[:12]}配图"
    else:
        raw_desc = image.filename[:18]

    if fig_index is not None:
        return f"图{fig_index}：{raw_desc}"
    return raw_desc


def align_images_to_paragraphs(
    images: list[AssetImage],
    paragraphs: list[CanonicalParagraph],
) -> list[ImagePlacement]:
    """Assign images to optimal canonical paragraphs via greedy bipartite matching."""

    if not images or not paragraphs:
        return []

    candidates: list[tuple[float, int, int, str]] = []
    total_p = len(paragraphs)
    for i_idx, img in enumerate(images):
        for p_idx, para in enumerate(paragraphs):
            score, reason = score_image_paragraph_pair(img, para, total_p)
            candidates.append((score, i_idx, p_idx, reason))

    candidates.sort(key=lambda item: item[0], reverse=True)

    used_images: set[int] = set()
    used_paragraphs: set[int] = set()
    assignments: dict[int, tuple[int, float, str]] = {}

    # Pass 1: one-to-one highest-scoring matches across distinct paragraphs
    for score, i_idx, p_idx, reason in candidates:
        if i_idx in used_images or p_idx in used_paragraphs:
            continue
        assignments[i_idx] = (p_idx, score, reason)
        used_images.add(i_idx)
        used_paragraphs.add(p_idx)

    # Pass 2: if there are more images than paragraphs, attach remaining images to their best paragraphs
    if len(used_images) < len(images):
        for score, i_idx, p_idx, reason in candidates:
            if i_idx in used_images:
                continue
            assignments[i_idx] = (p_idx, score, f"{reason}（多图同段补充）")
            used_images.add(i_idx)

    placements: list[ImagePlacement] = []
    for fig_idx, (i_idx, (p_idx, score, reason)) in enumerate(
        sorted(assignments.items(), key=lambda kv: (kv[1][0], kv[0])), start=1
    ):
        img = images[i_idx]
        para = paragraphs[p_idx]
        placements.append(
            ImagePlacement(
                image_id=img.image_id,
                filename=img.filename,
                paragraph_id=para.paragraph_id,
                match_score=score,
                match_reason=reason,
                contextual_caption=synthesize_contextual_caption(img, para, fig_index=fig_idx),
            )
        )
    return placements


SOCIAL_IMAGE_CHANNELS: tuple[str, ...] = (
    "weibo",
    "xiaohongshu",
    "douyin",
    "x_twitter",
    "instagram",
    "tiktok",
)

_BLOCK_QR_KEYWORDS: tuple[str, ...] = (
    "二维码",
    "qrcode",
    "qr_code",
    "qr-code",
    "扫码",
    "关注公众号",
    "公众号页眉",
    "引导关注",
    "装饰边框",
    "divider",
    "separator",
)

_BLOCK_PRIVATE_DOC_KEYWORDS: tuple[str, ...] = (
    "聊天记录",
    "微信截图",
    "录音截图",
    "病历单",
    "化验单",
    "处方笺",
    "处方单",
    "药盒",
    "身份证",
    "住院号",
)

_BLOCK_MINOR_FACE_KEYWORDS: tuple[str, ...] = (
    "患儿正脸",
    "孩子正面",
    "未打码",
)


def evaluate_image_eligibility_for_channel(
    image: AssetImage,
    *,
    channel: str,
    content_style: str = "interview_journal",
) -> dict[str, str]:
    """Classify an AssetImage as allow | review | block for a target distribution channel."""

    if channel in ("website", "wechat"):
        return {"decision": "allow", "reason": "官网/公众号保留原文配图"}

    hint_raw = " ".join(
        str(p or "")
        for p in (image.filename, image.micro_label, image.nearby_caption_hint, image.visual_summary)
    )
    hint_lower = hint_raw.lower()

    if any(k in hint_lower for k in _BLOCK_QR_KEYWORDS):
        return {
            "decision": "block",
            "reason": "命中微信二维码/公众号导流页眉/装饰线规则，严禁带入公域社媒",
        }
    if any(k in hint_lower for k in _BLOCK_PRIVATE_DOC_KEYWORDS):
        return {
            "decision": "block",
            "reason": "命中个人聊天/录音截图或病历/处方/证件隐私红线，禁止直发社媒",
        }

    if image.width > 0 and image.height > 0:
        ratio = image.width / max(1, image.height)
        if image.width < 300 or image.height < 180 or ratio > 5.0:
            return {
                "decision": "block",
                "reason": f"分辨率过低或属横向装饰细条({image.width}x{image.height})，不适合作为社媒配图",
            }

    if channel in SOCIAL_IMAGE_CHANNELS and image.approval_status == "PENDING":
        return {
            "decision": "block",
            "reason": "图片尚未完成人工授权核验(PENDING)，严禁进入公开社媒配图序列",
        }

    has_minor_hint = any(k in hint_lower for k in _BLOCK_MINOR_FACE_KEYWORDS)
    if content_style in ("interview_journal", "care_handbook"):
        if has_minor_hint or (image.has_clear_face and image.approval_status != "DESENSITIZED"):
            return {
                "decision": "block",
                "reason": "访谈/照护题材严禁露出未脱敏清晰人脸或患儿正脸(NEG-04/06/07红线)",
            }
    elif has_minor_hint and image.approval_status != "DESENSITIZED":
        return {
            "decision": "block",
            "reason": "检测到疑似未脱敏患儿正脸，禁止直接进入社媒配图",
        }

    if image.has_clear_face or image.scene_type in ("group_photo", "speaker"):
        return {
            "decision": "review",
            "reason": "含清晰人脸/嘉宾画面：请人工确认不含未授权患儿正脸，且临床专家照片不作背书表达",
        }

    return {"decision": "allow", "reason": "清晰无隐私风险配图，允许自动优先选用"}


def select_images_for_channel(
    channel: str,
    article: CanonicalArticle,
    images: list[AssetImage],
    *,
    content_style: str = "interview_journal",
    report_out: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Produce channel-specific ordered image instructions (narrative vs visual hook gallery)."""

    if report_out is not None:
        report_out.setdefault("blocked", [])
        report_out.setdefault("review_needed", [])
        report_out.setdefault("allowed", [])

    img_map = {img.image_id: img for img in images}
    if not images:
        return []

    if channel in ("website", "wechat"):
        seq: list[dict[str, Any]] = []
        for idx, pl in enumerate(article.placements, start=1):
            img = img_map.get(pl.image_id)
            if not img:
                continue
            seq.append(
                {
                    "order": idx,
                    "image_id": img.image_id,
                    "filename": img.filename,
                    "paragraph_id": pl.paragraph_id,
                    "caption": pl.contextual_caption,
                    "approval_status": img.approval_status,
                    "role": "inline_figure",
                }
            )
        return seq

    # Visual-first social channels (xiaohongshu / instagram / weibo / ...): apply 3-tier eligibility gate
    priority_weight = {
        "materials": 5 if channel == "weibo" else 4,
        "document_embedded": 5 if channel == "weibo" else 4,
        "data_chart": 5 if channel == "weibo" else 4,
        "venue_overview": 4 if channel == "weibo" else 5,
        "roundtable": 3,
        "speaker": 2,
        "general": 2,
        "group_photo": 1,
    }
    placement_by_img = {pl.image_id: pl for pl in article.placements}
    eligible: list[tuple[AssetImage, dict[str, str]]] = []
    for img in images:
        verdict = evaluate_image_eligibility_for_channel(img, channel=channel, content_style=content_style)
        if verdict["decision"] == "block":
            if report_out is not None:
                report_out["blocked"].append(
                    {
                        "image_id": img.image_id,
                        "filename": img.filename,
                        "reason": verdict["reason"],
                    }
                )
            continue
        eligible.append((img, verdict))
        if report_out is not None:
            bucket = "review_needed" if verdict["decision"] == "review" else "allowed"
            report_out[bucket].append(
                {
                    "image_id": img.image_id,
                    "filename": img.filename,
                    "reason": verdict["reason"],
                }
            )

    ranked = sorted(
        eligible,
        key=lambda pair: (
            1 if pair[1]["decision"] == "allow" else 0,
            priority_weight.get(pair[0].scene_type, 1),
            pair[0].width * pair[0].height,
        ),
        reverse=True,
    )
    limit = 9 if channel == "weibo" else len(ranked)
    seq = []
    for idx, (img, verdict) in enumerate(ranked[:limit], start=1):
        pl = placement_by_img.get(img.image_id)
        item: dict[str, Any] = {
            "order": idx,
            "image_id": img.image_id,
            "filename": img.filename,
            "caption": pl.contextual_caption if pl else (img.micro_label or img.visual_summary or img.filename),
            "approval_status": img.approval_status,
            "eligibility": verdict["decision"],
            "role": "recommended_cover" if idx == 1 else "gallery_slide",
        }
        if verdict["decision"] == "review":
            item["review_note"] = verdict["reason"]
        seq.append(item)
    return seq
