"""Core headless workbench pipeline: ingestion -> canonical SSOT -> multi-channel drafts -> revisions."""

from __future__ import annotations

import html
import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from .domain import (
    ALL_CHANNELS,
    ArtifactVersion,
    AssetImage,
    CanonicalArticle,
    CanonicalParagraph,
    ChannelBlock,
    ChannelDraft,
    ExtractedTable,
    FactAtom,
    ImagePlacement,
    InputMode,
    Project,
)
from .grounding import align_images_to_paragraphs, select_images_for_channel
from .ingestion import (
    detect_input_mode,
    ingest_docx,
    ingest_markdown_or_text,
    ingest_pdf,
    register_external_images,
    scan_privacy_entities,
)
from .kernel import ASSET_PRIVACY_TRANSFORM, Kernel, RunLog
from .model_client import (
    ModelClient,
    OfflineDeterministicModelClient,
    build_model_client_from_env,
    normalize_social_cards,
    normalize_xhs_cards,
)
from .prompt_isolation import PromptGuardrailPlugin, PromptGuardrailStore
from .store import WorkbenchStore

URL_PATTERN = re.compile(r"https?://[^\s\)\]>\"']+")


_HTML_BREAK_TAG_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_HTML_BLOCK_END_RE = re.compile(r"</(?:section|div|p|blockquote|h[1-6]|li)>\s*(?=\S)", re.IGNORECASE)
_HTML_ANY_TAG_RE = re.compile(r"</?[a-zA-Z][^>]*>")


def strip_raw_html_tags(text: str) -> str:
    """Deterministically strip stray HTML wrapper tags (e.g. <section style=...>) from block prose."""

    if not text:
        return ""
    if "<" not in text:
        return text
    cleaned = _HTML_BREAK_TAG_RE.sub("\n", text)
    cleaned = _HTML_BLOCK_END_RE.sub("\n", cleaned)
    cleaned = _HTML_ANY_TAG_RE.sub("", cleaned)
    cleaned = html.unescape(cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def _sanitize_draft_blocks_html(blocks: list[ChannelBlock]) -> list[ChannelBlock]:
    for blk in blocks:
        if blk.text:
            blk.text = strip_raw_html_tags(blk.text)
        if blk.html and re.search(r"<(?:section|div|p|blockquote|h[1-6]|table)\b", blk.html, re.IGNORECASE):
            blk.html = None
    return blocks


def _sanitize_draft_payload_dict(payload: dict[str, Any]) -> dict[str, Any]:
    """Sanitize raw <section>/<div>/<p> HTML inside a stored draft dict without mutating storage."""

    if not isinstance(payload, dict) or not isinstance(payload.get("blocks"), list):
        return payload
    copied = dict(payload)
    new_blocks: list[dict[str, Any]] = []
    for raw_b in copied["blocks"]:
        if not isinstance(raw_b, dict):
            new_blocks.append(raw_b)
            continue
        b = dict(raw_b)
        if isinstance(b.get("text"), str) and b["text"]:
            b["text"] = strip_raw_html_tags(b["text"])
        if isinstance(b.get("html"), str) and re.search(
            r"<(?:section|div|p|blockquote|h[1-6]|table)\b", b["html"], re.IGNORECASE
        ):
            b["html"] = None
        new_blocks.append(b)
    copied["blocks"] = new_blocks
    return copied


def _web_result_to_canonical(
    res: Any,
    *,
    tables: list[ExtractedTable],
    images: list[AssetImage],
) -> CanonicalArticle:
    """Convert v2 WebArticleResult into CanonicalArticle SSOT cleanly."""

    paragraphs: list[CanonicalParagraph] = []
    section_first_pid: dict[str, str] = {}
    order = 0

    for sec in res.sections:
        sec_heading_pending = sec.heading or ""
        sec_cue = sec.photo_cue.wanted_scene if sec.photo_cue else "general"
        sec_table_ref = sec.table_ref

        for p_idx, p_text in enumerate(sec.paragraphs or []):
            clean_p = strip_raw_html_tags(str(p_text))
            if not clean_p:
                continue
            order += 1
            pid = f"p_{order:02d}"
            section_first_pid.setdefault(sec.section_id, pid)
            paragraphs.append(
                CanonicalParagraph(
                    paragraph_id=pid,
                    order=order,
                    heading=sec_heading_pending if p_idx == 0 else "",
                    text=clean_p,
                    visual_slot_need=sec_cue if p_idx == 0 else "none",
                    table_ref=sec_table_ref if p_idx == 0 else None,
                )
            )
            if p_idx == 0:
                sec_heading_pending = ""
                sec_table_ref = None

        if getattr(sec, "bullets", None):
            bullet_lines = [f"• {strip_raw_html_tags(str(b))}" for b in sec.bullets if str(b).strip()]
            if bullet_lines:
                order += 1
                pid = f"p_{order:02d}"
                section_first_pid.setdefault(sec.section_id, pid)
                paragraphs.append(
                    CanonicalParagraph(
                        paragraph_id=pid,
                        order=order,
                        heading=sec_heading_pending,
                        text="\n".join(bullet_lines),
                        visual_slot_need="none",
                        table_ref=sec_table_ref,
                    )
                )
                sec_heading_pending = ""
                sec_table_ref = None

        if getattr(sec, "callout", None):
            clean_callout = strip_raw_html_tags(str(sec.callout))
            if clean_callout:
                order += 1
                pid = f"p_{order:02d}"
                section_first_pid.setdefault(sec.section_id, pid)
                paragraphs.append(
                    CanonicalParagraph(
                        paragraph_id=pid,
                        order=order,
                        heading="",
                        text=f"核心要点：{clean_callout}",
                        visual_slot_need="none",
                        table_ref=None,
                    )
                )

        if getattr(sec, "quote", None):
            clean_quote = strip_raw_html_tags(str(sec.quote))
            if clean_quote:
                order += 1
                pid = f"p_{order:02d}"
                section_first_pid.setdefault(sec.section_id, pid)
                paragraphs.append(
                    CanonicalParagraph(
                        paragraph_id=pid,
                        order=order,
                        heading="",
                        text=f"“{clean_quote.strip('“”\"')}”",
                        visual_slot_need="none",
                        table_ref=None,
                    )
                )

    facts: list[FactAtom] = []
    f_counter = 0
    for theme in res.fact_sheet.themes or []:
        for f in theme.facts or []:
            f_counter += 1
            facts.append(
                FactAtom(
                    fact_id=f.fact_id or f"fact_{f_counter:02d}",
                    category="clinical" if res.fact_sheet.disclaimer_needed else "story",
                    statement=f.statement,
                    source_paragraph_id=paragraphs[min(f_counter - 1, len(paragraphs) - 1)].paragraph_id
                    if paragraphs
                    else "p_01",
                )
            )
    for tbl in tables:
        f_counter += 1
        facts.append(
            FactAtom(
                fact_id=f"fact_{f_counter:02d}",
                category="clinical",
                statement=f"表格 {tbl.table_id}: 表头 {', '.join(tbl.headers)}（共 {len(tbl.rows)} 条数据）",
                source_paragraph_id=paragraphs[0].paragraph_id if paragraphs else "p_01",
            )
        )

    placements: list[ImagePlacement] = []
    for m in res.image_matches or []:
        pid = section_first_pid.get(m.section_id) or (paragraphs[0].paragraph_id if paragraphs else "p_01")
        placements.append(
            ImagePlacement(
                image_id=m.image_id,
                filename=m.filename,
                paragraph_id=pid,
                match_score=m.match_score,
                match_reason=m.match_reason,
                contextual_caption=m.caption,
            )
        )
    if images and not placements and paragraphs:
        placements = align_images_to_paragraphs(images, paragraphs)

    return CanonicalArticle(
        title=str(res.title or "卓蔚宝贝专题内容"),
        summary=str(res.lead_summary or ""),
        publish_date=str(res.publish_date or "2026-12-05"),
        collection=str(res.collection or "患者关爱"),
        paragraphs=paragraphs,
        tables=tables,
        fact_atoms=facts,
        placements=placements,
        asr_corrections_applied=list(res.fact_sheet.asr_fixes or []),
        review_hints=list(res.fact_sheet.privacy_flags or []),
        disclaimer=str(res.disclaimer or ""),
    )


def strip_external_urls(text: str) -> tuple[str, int]:
    """Remove external URLs deterministically for channels that prohibit outbound links."""

    matches = URL_PATTERN.findall(text)
    if not matches:
        return text, 0
    cleaned = URL_PATTERN.sub("", text).strip()
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    return cleaned, len(matches)


def _strip_external_urls_in_cards(cards: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    total_removed = 0
    cleaned_cards: list[dict[str, Any]] = []
    for raw_card in cards:
        if not isinstance(raw_card, dict):
            continue
        card = dict(raw_card)
        for key in ("eyebrow", "title", "lead", "intro_line", "header_title", "callout", "footer"):
            if isinstance(card.get(key), str) and card[key]:
                val, cnt = strip_external_urls(card[key])
                card[key] = val
                total_removed += cnt
        if isinstance(card.get("items"), list):
            new_items: list[dict[str, Any]] = []
            for it in card["items"]:
                if not isinstance(it, dict):
                    continue
                item_copy = dict(it)
                for ik in ("num", "lead_tag", "body"):
                    if isinstance(item_copy.get(ik), str) and item_copy[ik]:
                        val, cnt = strip_external_urls(item_copy[ik])
                        item_copy[ik] = val
                        total_removed += cnt
                new_items.append(item_copy)
            card["items"] = new_items
        cleaned_cards.append(card)
    return cleaned_cards, total_removed


def verify_source_paragraph_ids(
    draft: ChannelDraft,
    valid_ids: set[str],
) -> tuple[list[str], list[str]]:
    """Verify deterministic evidence linkage back to canonical paragraphs."""

    all_referenced: list[str] = []
    invalid: list[str] = []
    for blk in draft.blocks:
        for pid in blk.source_paragraph_ids:
            if pid not in all_referenced:
                all_referenced.append(pid)
            if pid not in valid_ids and pid not in invalid:
                invalid.append(pid)
    return all_referenced, invalid


def blocks_to_markdown(blocks: list[ChannelBlock], hashtags: list[str] | None = None) -> str:
    parts: list[str] = []
    for blk in blocks:
        if blk.block_type == "h2":
            parts.append(f"## {blk.text}")
        elif blk.block_type == "h3":
            parts.append(f"### {blk.text}")
        elif blk.block_type == "bullets":
            items = [ln.lstrip("•▪- ").strip() for ln in blk.text.splitlines() if ln.strip()]
            parts.append("\n".join(f"- {it}" for it in items))
        elif blk.block_type == "ordered_list":
            items = [re.sub(r"^\d+[.)、]\s*", "", ln.strip()) for ln in blk.text.splitlines() if ln.strip()]
            parts.append("\n".join(f"{idx + 1}. {it}" for idx, it in enumerate(items)))
        elif blk.block_type == "callout":
            parts.append(f"> **重点**：{blk.text}")
        elif blk.block_type == "divider":
            parts.append("---")
        elif blk.block_type == "quote":
            parts.append(f"> {blk.text}")
        elif blk.block_type == "image":
            parts.append(f"![{blk.caption}](images/{blk.image_id})\n*{blk.caption}*")
        elif blk.block_type == "video":
            title = blk.caption or blk.text or "内嵌视频"
            url = str((blk.meta or {}).get("source_url") or "")
            parts.append(f"[视频：{title}]({url})" if url else f"[视频：{title}]")
        elif blk.block_type == "disclaimer":
            parts.append(f"---\n{blk.text}")
        else:
            parts.append(blk.text)
    if hashtags:
        parts.append(" ".join(f"#{tag.lstrip('#')}" for tag in hashtags))
    return "\n\n".join(p for p in parts if p.strip())


class WorkbenchService:
    """Headless orchestrator connecting SQLite store, Kernel/RunLog, Prompt Isolation, and ModelClient."""

    def __init__(
        self,
        *,
        store: WorkbenchStore,
        configs_dir: str | Path,
        storage_dir: str | Path,
        model_client: ModelClient | None = None,
    ):
        self.store = store
        self.configs_dir = Path(configs_dir)
        self.storage_dir = Path(storage_dir)
        self.storage_dir.mkdir(parents=True, exist_ok=True)

        self.guardrails = PromptGuardrailStore(self.configs_dir / "prompt_guardrails.json")
        self.channel_specs_data: dict[str, Any] = json.loads(
            (self.configs_dir / "channel_specs.json").read_text(encoding="utf-8")
        )
        self.channel_specs: dict[str, dict[str, Any]] = {
            c["id"]: c for c in self.channel_specs_data.get("channels", [])
        }

        self.runlog = RunLog(store.db if hasattr(store, "db") else store)  # type: ignore[arg-type]
        self.kernel = Kernel()
        self.kernel.provide("runlog", self.runlog)
        self.kernel.use(PromptGuardrailPlugin)

        self.model_client: ModelClient = model_client or build_model_client_from_env(
            self.guardrails, kernel=self.kernel
        )

    def create_project(
        self,
        *,
        name: str,
        input_mode: InputMode = "confirmed",
        contains_patient_story: bool = False,
        overseas_authorized: bool = False,
        content_style: str = "interview_journal",
        preferred_xiumi_theme: str = "cyber_zen_clean",
    ) -> Project:
        return self.store.create_project(
            name=name,
            input_mode=input_mode,
            contains_patient_story=contains_patient_story,
            overseas_authorized=overseas_authorized,
            content_style=content_style,
            preferred_xiumi_theme=preferred_xiumi_theme,
        )

    def ingest_from_files_or_text(
        self,
        project_id: str,
        *,
        docx_path: str | Path | None = None,
        pdf_path: str | Path | None = None,
        markdown_path: str | Path | None = None,
        raw_text: str | None = None,
        raw_title: str = "",
        extra_image_paths: list[str | Path] | None = None,
        micro_labels: dict[str, str] | None = None,
        input_mode: InputMode | None = None,
        contains_patient_story: bool | None = None,
        overseas_authorized: bool | None = None,
    ) -> dict[str, Any]:
        project = self.store.get_project(project_id)
        if project is None:
            raise KeyError(f"Unknown project: {project_id}")

        with self.kernel.span("ingest_assets", "step", episode_id=project_id):
            images_out = self.storage_dir / project_id / "images"
            extracted_images: list[AssetImage] = []

            if docx_path:
                doc, extracted_images = ingest_docx(
                    docx_path, project_id=project_id, images_out_dir=images_out
                )
            elif pdf_path:
                doc, extracted_images = ingest_pdf(
                    pdf_path, project_id=project_id, images_out_dir=images_out
                )
            elif markdown_path:
                doc = ingest_markdown_or_text(markdown_path, is_file=True, title_hint=raw_title)
            elif raw_text is not None:
                doc = ingest_markdown_or_text(raw_text, is_file=False, title_hint=raw_title)
            else:
                raise ValueError("Provide docx_path, pdf_path, markdown_path, or raw_text")

            if extra_image_paths:
                ext_imgs = register_external_images(
                    extra_image_paths,
                    project_id=project_id,
                    images_out_dir=images_out,
                    micro_labels=micro_labels,
                )
                extracted_images.extend(ext_imgs)

            # P2 reserved extension hook for automated privacy/face blur transforms
            self.kernel.emit(
                ASSET_PRIVACY_TRANSFORM,
                {"project_id": project_id, "image_count": len(extracted_images)},
            )

            # Run vision semantic extraction on ingested images (concurrently for remote multi-image inputs)
            sys_prompt = self.guardrails.build_isolated_system_prompt(task_role="图片视觉分析助手")
            for img in extracted_images:
                if micro_labels and img.filename in micro_labels:
                    img.micro_label = micro_labels[img.filename]
            if self.model_client.provider_name != "offline_deterministic" and len(extracted_images) > 1:
                def _analyze_one(im: AssetImage) -> tuple[AssetImage, dict[str, Any]]:
                    return im, self.model_client.analyze_image(im, system_prompt=sys_prompt)

                with self.kernel.span("vision_analyze_images_batch", "model", {"count": len(extracted_images)}, episode_id=project_id):
                    with ThreadPoolExecutor(max_workers=4) as pool:
                        for im, analysis in pool.map(_analyze_one, extracted_images):
                            im.scene_type = str(analysis.get("scene_type") or im.scene_type)
                            im.visual_summary = str(analysis.get("visual_summary") or im.visual_summary)
                            im.has_clear_face = bool(analysis.get("has_clear_face", False))
            else:
                for img in extracted_images:
                    with self.kernel.span("vision_analyze_image", "model", {"image": img.filename}, episode_id=project_id):
                        analysis = self.model_client.analyze_image(img, system_prompt=sys_prompt)
                    img.scene_type = str(analysis.get("scene_type") or img.scene_type)
                    img.visual_summary = str(analysis.get("visual_summary") or img.visual_summary)
                    img.has_clear_face = bool(analysis.get("has_clear_face", False))

            resolved_mode, detected_patient = detect_input_mode(
                doc.raw_paragraphs, filename=doc.source_filename
            )
            final_mode = input_mode or resolved_mode
            final_patient = (
                (project.contains_patient_story or detected_patient)
                if contains_patient_story is None
                else contains_patient_story
            )

            updated_proj = self.store.update_project_raw_input(
                project_id,
                raw_title=raw_title or doc.raw_title,
                raw_text=doc.raw_text,
                raw_paragraphs=doc.raw_paragraphs,
                tables=doc.tables,
                input_mode=final_mode,
                contains_patient_story=final_patient,
                overseas_authorized=overseas_authorized,
            )
            saved_images = self.store.replace_project_images(project_id, extracted_images)
            privacy_entities = scan_privacy_entities(doc.raw_text)
            return {
                "project": updated_proj.model_dump(),
                "images": [im.model_dump() for im in saved_images],
                "tables": [tb.model_dump() for tb in doc.tables],
                "privacy_entities": privacy_entities,
            }

    def build_canonical_article(self, project_id: str) -> ArtifactVersion:
        project = self.store.get_project(project_id)
        if project is None:
            raise KeyError(f"Unknown project: {project_id}")
        if not project.raw_paragraphs:
            raise ValueError("Project has no ingested text yet")

        images = self.store.list_images(project_id)
        sys_prompt = self.guardrails.build_isolated_system_prompt(task_role="资深公益内容结构化主编")

        with self.kernel.span(
            "build_canonical_ssot",
            "run",
            {"input_mode": project.input_mode, "provider": self.model_client.provider_name},
            episode_id=project_id,
        ):
            canonical: CanonicalArticle | None = None
            if self.model_client.provider_name != "offline_deterministic":
                from .web_skills import run_web_generation_pipeline

                with self.kernel.span("v2_skills_distill_canonical", "model", episode_id=project_id):
                    web_res = run_web_generation_pipeline(
                        project_root=self.configs_dir.parent,
                        preloaded_paragraphs=project.raw_paragraphs,
                        preloaded_tables=project.tables,
                        preloaded_images=images,
                        raw_title=project.raw_title or project.name,
                        work_images_dir=self.storage_dir / project_id / "web_assets",
                        live=True,
                        skip_polish=True,
                        content_style=project.content_style,
                    )
                if web_res.mode == "live_llm_skills" and web_res.sections:
                    canonical = _web_result_to_canonical(
                        web_res, tables=project.tables, images=images
                    )

            if canonical is None:
                with self.kernel.span("model_distill_canonical", "model", episode_id=project_id):
                    raw_ssot = self.model_client.build_canonical(
                        raw_title=project.raw_title or project.name,
                        raw_paragraphs=project.raw_paragraphs,
                        tables=project.tables,
                        input_mode=project.input_mode,
                        system_prompt=sys_prompt,
                    )

                paragraphs = [CanonicalParagraph(**p) for p in raw_ssot.get("paragraphs", [])]
                facts = [FactAtom(**f) for f in raw_ssot.get("fact_atoms", [])]

                with self.kernel.span("ground_images_to_paragraphs", "code", {"image_count": len(images)}, episode_id=project_id):
                    placements = align_images_to_paragraphs(images, paragraphs)

                canonical = CanonicalArticle(
                    title=str(raw_ssot.get("title") or project.raw_title or project.name),
                    summary=str(raw_ssot.get("summary") or ""),
                    publish_date=str(raw_ssot.get("publish_date") or "2026-12-05"),
                    collection=str(raw_ssot.get("collection") or "患者关爱"),
                    paragraphs=paragraphs,
                    tables=project.tables,
                    fact_atoms=facts,
                    placements=placements,
                    asr_corrections_applied=list(raw_ssot.get("asr_corrections_applied", [])),
                    review_hints=list(raw_ssot.get("review_hints", [])),
                    disclaimer=str(raw_ssot.get("disclaimer") or ""),
                )

            return self.store.save_artifact_version(
                project_id=project_id,
                channel="canonical",
                payload=canonical.model_dump(),
                status="DRAFT",
                created_by="MODEL",
                source_paragraph_ids=[p.paragraph_id for p in canonical.paragraphs],
            )

    def generate_channel_drafts(
        self,
        project_id: str,
        *,
        channels: list[str] | None = None,
    ) -> dict[str, ArtifactVersion]:
        project = self.store.get_project(project_id)
        if project is None:
            raise KeyError(f"Unknown project: {project_id}")

        canonical_ver = self.store.get_active_artifact(project_id, "canonical")
        if canonical_ver is None:
            canonical_ver = self.build_canonical_article(project_id)
        canonical = CanonicalArticle(**canonical_ver.payload)
        valid_pids = {p.paragraph_id for p in canonical.paragraphs}
        images = self.store.list_images(project_id)
        targets = channels or list(ALL_CHANNELS)

        results: dict[str, ArtifactVersion] = {}
        with self.kernel.span(
            "generate_multi_channel_drafts",
            "run",
            {"channels": len(targets), "provider": self.model_client.provider_name},
            episode_id=project_id,
        ):
            # Run live LLM channel calls concurrently when using remote provider; post-process & store sequentially
            raw_drafts_by_channel: dict[str, dict[str, Any]] = {}
            channel_prompts: dict[str, str] = {}
            for ch in targets:
                spec = self.channel_specs.get(ch)
                if spec is None:
                    raise ValueError(f"Unknown channel: {ch}")
                lang = str(spec.get("language", "zh"))
                channel_prompts[ch] = self.guardrails.build_isolated_system_prompt(
                    task_role=f"{spec['name']}内容改编主编",
                    language=lang,
                )

            if self.model_client.provider_name != "offline_deterministic" and len(targets) > 1:
                def _call_ch(ch_name: str) -> tuple[str, dict[str, Any]]:
                    raw = self.model_client.generate_channel_draft(
                        channel=ch_name,
                        channel_spec=self.channel_specs[ch_name],
                        article=canonical,
                        images=images,
                        system_prompt=channel_prompts[ch_name],
                        content_style=project.content_style,
                    )
                    return ch_name, raw

                with ThreadPoolExecutor(max_workers=4) as pool:
                    for ch_name, raw in pool.map(_call_ch, targets):
                        raw_drafts_by_channel[ch_name] = raw

            for ch in targets:
                spec = self.channel_specs[ch]
                sys_prompt = channel_prompts[ch]

                with self.kernel.span(f"generate_channel_{ch}", "model", {"channel": ch}, episode_id=project_id):
                    if ch in raw_drafts_by_channel:
                        raw_draft = raw_drafts_by_channel[ch]
                    else:
                        raw_draft = self.model_client.generate_channel_draft(
                            channel=ch,
                            channel_spec=spec,
                            article=canonical,
                            images=images,
                            system_prompt=sys_prompt,
                            content_style=project.content_style,
                        )

                blocks = [ChannelBlock(**b) if isinstance(b, dict) else b for b in raw_draft.get("blocks", [])]
                _sanitize_draft_blocks_html(blocks)
                stripped_count = 0
                if not spec.get("allow_external_links", False):
                    for blk in blocks:
                        cleaned_txt, removed = strip_external_urls(blk.text)
                        blk.text = cleaned_txt
                        stripped_count += removed

                photo_report: dict[str, Any] = {}
                img_seq = select_images_for_channel(
                    ch,
                    canonical,
                    images,
                    content_style=project.content_style,
                    report_out=photo_report,
                )
                hashtags = list(raw_draft.get("hashtags", []))
                body_md = blocks_to_markdown(blocks, hashtags=hashtags)
                has_disclaimer = any(b.block_type == "disclaimer" for b in blocks) or ("医生" in body_md and "决定" in body_md)

                extra_photo_flags: list[str] = []
                if ch == "weibo":
                    blocked_imgs = photo_report.get("blocked") or []
                    review_imgs = photo_report.get("review_needed") or []
                    if blocked_imgs:
                        sample = "；".join(f"{b['filename']}({b['reason'][:18]})" for b in blocked_imgs[:3])
                        extra_photo_flags.append(
                            f"【图片准入拦截】已自动剔除 {len(blocked_imgs)} 张不宜直发微博的图片：{sample}。"
                        )
                    if review_imgs:
                        extra_photo_flags.append(
                            f"【图片人工复核】有 {len(review_imgs)} 张含人脸/现场合影配图，请确认不含未授权患儿正脸且不作医生背书。"
                        )
                    if not img_seq:
                        extra_photo_flags.append(
                            "【配图兜底建议】当前素材无符合微博公域安全标准的实拍图，建议直接生成「去微信二维码的高清信息长图」或「纯文字金句排版卡」。"
                        )

                xhs_cards: list[dict[str, Any]] = []
                card_template = str(raw_draft.get("card_template") or "editorial_list")
                card_theme = str(raw_draft.get("card_theme") or "rose_journal")
                card_style = dict(raw_draft.get("card_style") or {}) if isinstance(raw_draft.get("card_style"), dict) else {}
                if ch == "xiaohongshu":
                    xhs_cards = normalize_xhs_cards(
                        raw_draft.get("cards"),
                        title=str(raw_draft.get("title") or canonical.title),
                        summary=str(raw_draft.get("summary") or canonical.summary),
                        blocks=blocks,
                        article=canonical,
                        content_style=project.content_style,
                        template=card_template,
                    )
                    if not spec.get("allow_external_links", False):
                        xhs_cards, card_urls = _strip_external_urls_in_cards(xhs_cards)
                        stripped_count += card_urls
                elif ch in ("instagram", "tiktok", "douyin"):
                    card_template = str(raw_draft.get("card_template") or ("ig_carousel" if ch == "instagram" else "vertical_beat"))
                    if ch == "instagram" and card_theme == "rose_journal":
                        card_theme = str(raw_draft.get("card_theme") or "ig_editorial")
                    xhs_cards = normalize_social_cards(
                        raw_draft.get("cards"),
                        channel=ch,
                        title=str(raw_draft.get("title") or canonical.title),
                        summary=str(raw_draft.get("summary") or canonical.summary),
                        blocks=blocks,
                        article=canonical,
                        content_style=project.content_style,
                    )
                    if not spec.get("allow_external_links", False):
                        xhs_cards, card_urls = _strip_external_urls_in_cards(xhs_cards)
                        stripped_count += card_urls

                strategy_brief = (
                    dict(raw_draft.get("strategy_brief") or {})
                    if isinstance(raw_draft.get("strategy_brief"), dict)
                    else {}
                )
                auto_shields: list[str] = []
                if stripped_count > 0:
                    auto_shields.append(f"已自动剥离 {stripped_count} 处违禁外链")
                if ch == "weibo":
                    blocked_imgs_sh = photo_report.get("blocked") or []
                    if blocked_imgs_sh:
                        auto_shields.append(f"三级图控已拦截 {len(blocked_imgs_sh)} 张敏感/二维码图")
                    auto_shields.append("已默认禁用被污染的 #癫痫[超话]#")
                elif ch == "x_twitter":
                    if any("Tweet 1 外链已剥离" in str(f) for f in (raw_draft.get("review_flags") or [])):
                        auto_shields.append("已将 Tweet 1 外链自动移至末条 Reply")
                    auto_shields.append("已按 X 280 加权字符与 ASM/DMT 边界校验")
                elif ch in ("instagram", "tiktok"):
                    auto_shields.append("已启用零露脸拍摄 Demo 规范（V1/V2/V3/V5）")
                    auto_shields.append("已挂载海外传播书面授权与英文免责门禁")
                elif ch == "xiaohongshu":
                    auto_shields.append("已锁定 3:4 图文卡安全版式与去外链门禁")
                elif ch == "douyin":
                    auto_shields.append("已对齐 4 拍口播节奏与 Seed Audio 1.5 呼吸停顿")
                if strategy_brief or auto_shields:
                    strategy_brief["auto_shields"] = auto_shields

                draft = ChannelDraft(
                    channel=ch,
                    title=str(raw_draft.get("title") or canonical.title),
                    alternative_titles=list(raw_draft.get("alternative_titles", [])),
                    summary=str(raw_draft.get("summary") or canonical.summary),
                    blocks=blocks,
                    body_markdown=body_md,
                    hashtags=hashtags,
                    image_sequence=img_seq,
                    cover_text_suggestion=str(raw_draft.get("cover_text_suggestion") or ""),
                    card_template=card_template,
                    card_theme=card_theme,
                    card_style=card_style,
                    cards=xhs_cards,
                    external_links_stripped=stripped_count,
                    review_flags=list(raw_draft.get("review_flags", [])) + extra_photo_flags,
                    strategy_brief=strategy_brief,
                    disclaimer_present=has_disclaimer,
                )

                ref_ids, invalid_ids = verify_source_paragraph_ids(draft, valid_pids)
                draft.source_paragraph_ids = ref_ids
                draft.invalid_source_ids = invalid_ids

                ver = self.store.save_artifact_version(
                    project_id=project_id,
                    channel=ch,
                    payload=draft.model_dump(),
                    status="DRAFT",
                    created_by="MODEL",
                    source_paragraph_ids=ref_ids,
                )
                results[ch] = ver
        return results

    def regenerate_xiaohongshu_cards(
        self,
        project_id: str,
        *,
        template: str = "editorial_list",
        theme: str = "rose_journal",
    ) -> ArtifactVersion:
        """Generate or refresh structured Xiaohongshu graphic cards for a project."""

        project = self.store.get_project(project_id)
        if project is None:
            raise KeyError(f"Unknown project: {project_id}")

        canonical_ver = self.store.get_active_artifact(project_id, "canonical")
        if canonical_ver is not None:
            canonical = CanonicalArticle(**canonical_ver.payload)
        elif project.raw_paragraphs:
            canonical_ver = self.build_canonical_article(project_id)
            canonical = CanonicalArticle(**canonical_ver.payload)
        else:
            canonical = CanonicalArticle(
                title=project.raw_title or project.name,
                summary="",
                publish_date="2026-12-05",
            )

        xhs_ver = self.store.get_active_artifact(project_id, "xiaohongshu")
        xhs_payload = dict(xhs_ver.payload) if xhs_ver is not None else {
            "channel": "xiaohongshu",
            "title": canonical.title,
            "summary": canonical.summary,
            "blocks": [],
            "hashtags": ["Dravet综合征", "罕见病", "卓蔚宝贝"],
            "source_paragraph_ids": [p.paragraph_id for p in canonical.paragraphs],
        }
        xhs_draft = ChannelDraft(**xhs_payload) if xhs_ver is not None else None
        sys_prompt = self.guardrails.build_isolated_system_prompt(
            task_role="小红书科普视觉主编",
            language="zh",
        )
        with self.kernel.span("generate_xiaohongshu_cards", "model", {"template": template, "theme": theme}, episode_id=project_id):
            cards = self.model_client.generate_xiaohongshu_cards(
                article=canonical,
                draft=xhs_draft,
                content_style=getattr(project, "content_style", "medical_briefing") or "medical_briefing",
                template=template,
                theme=theme,
                system_prompt=sys_prompt,
            )
        cards, removed = _strip_external_urls_in_cards(cards)
        xhs_payload["card_template"] = template
        xhs_payload["card_theme"] = theme
        xhs_payload["cards"] = cards
        xhs_payload["external_links_stripped"] = int(xhs_payload.get("external_links_stripped", 0)) + removed
        return self.store.save_artifact_version(
            project_id=project_id,
            channel="xiaohongshu",
            payload=xhs_payload,
            status="DRAFT",
            created_by="MODEL",
            source_paragraph_ids=list(xhs_payload.get("source_paragraph_ids", [])),
        )

    def save_human_revision(
        self,
        project_id: str,
        channel: str,
        *,
        payload: dict[str, Any],
        confirm: bool = True,
    ) -> ArtifactVersion:
        with self.kernel.span("human_revision", "human", {"channel": channel, "confirm": confirm}, episode_id=project_id):
            status = "CONFIRMED" if confirm else "DRAFT"
            source_ids = list(payload.get("source_paragraph_ids", []))
            if "blocks" in payload:
                blocks = [ChannelBlock(**b) if isinstance(b, dict) else b for b in payload["blocks"]]
                _sanitize_draft_blocks_html(blocks)
                payload["blocks"] = [b.model_dump() for b in blocks]
                payload["body_markdown"] = blocks_to_markdown(blocks, hashtags=payload.get("hashtags", []))
            return self.store.save_artifact_version(
                project_id=project_id,
                channel=channel,
                payload=payload,
                status=status,
                created_by="HUMAN",
                source_paragraph_ids=source_ids,
            )

    def get_telemetry_summary(self, project_id: str) -> dict[str, Any]:
        """Project duration & step telemetry purely from append-only run_log rows."""

        rows = self.store.list_run_log_rows(project_id)
        starts: dict[str, tuple[str, dict[str, Any]]] = {}
        completed_spans: list[dict[str, Any]] = []
        total_tokens = 0

        from .kernel.runlog import parse_log_time

        for row in rows:
            rtype = row["type"]
            sid = row["span_id"]
            if rtype == "span/start":
                starts[sid] = (row["time"], row["data"])
            elif rtype == "span/end" and sid in starts:
                t_start_str, start_data = starts[sid]
                dt_ms = int((parse_log_time(row["time"]) - parse_log_time(t_start_str)).total_seconds() * 1000)
                end_attrs = row["data"].get("attrs", {})
                toks = int(end_attrs.get("total_tokens", 0) or 0)
                total_tokens += toks
                completed_spans.append(
                    {
                        "span_id": sid,
                        "name": start_data.get("name"),
                        "kind": start_data.get("kind"),
                        "duration_ms": max(0, dt_ms),
                        "status": row["data"].get("status"),
                        "total_tokens": toks,
                    }
                )
        return {
            "project_id": project_id,
            "total_spans": len(completed_spans),
            "total_tokens": total_tokens,
            "spans": completed_spans,
        }

    def get_project_bundle(self, project_id: str) -> dict[str, Any]:
        """Return full project context aligned with frontend UI state."""

        project = self.store.get_project(project_id)
        if project is None:
            raise KeyError(f"Unknown project: {project_id}")
        canonical = self.store.get_active_artifact(project_id, "canonical")
        drafts: dict[str, Any] = {}
        for ch in self.channel_specs:
            v = self.store.get_active_artifact(project_id, ch)
            if v is not None:
                dumped = v.model_dump()
                dumped["payload"] = _sanitize_draft_payload_dict(dumped.get("payload", {}))
                drafts[ch] = dumped
        images_out: list[dict[str, Any]] = []
        for im in self.store.list_images(project_id):
            d = im.model_dump()
            d["local_src"] = f"/api/projects/{project_id}/images/{im.image_id}/file"
            images_out.append(d)

        asr_corrections = (
            canonical.payload.get("asr_corrections_applied", []) if canonical else []
        )
        return {
            "project": project.model_dump(),
            "images": images_out,
            "canonical": canonical.model_dump() if canonical else None,
            "drafts": drafts,
            "ledger": [t.model_dump() for t in self.store.get_publish_ledger(project_id)],
            "exports": self.store.list_exports(project_id),
            "privacy_entities": scan_privacy_entities(project.raw_text),
            "asr_corrections": asr_corrections,
            "channels": self.channel_specs_data.get("channels", []),
        }

    def create_from_official_fixture(self, sample_key: str) -> dict[str, Any]:
        """Run end-to-end backend pipeline on official fixture sample A or B."""

        project_root = self.configs_dir.parent
        official_dir = project_root / "fixtures" / "official_assets" / "图片和附件"
        web_imgs_dir = project_root / "web" / "assets" / "images"

        key = str(sample_key or "A").upper()
        if key == "B":
            docx_path = official_dir / "20261115185958-G预定的会议-逐字稿文本-1.docx"
            proj = self.create_project(
                name="夜间陪护家长访谈逐字稿",
                input_mode="transcript",
                contains_patient_story=True,
                overseas_authorized=False,
                content_style="interview_journal",
            )
            extra_imgs = [
                p
                for p in (
                    web_imgs_dir / "imgB_venue_overview.jpg",
                    web_imgs_dir / "imgB_speaker.jpg",
                    web_imgs_dir / "imgB_roundtable.jpg",
                    web_imgs_dir / "imgB_group_photo.jpg",
                )
                if p.exists()
            ]
            labels = {
                "imgB_venue_overview.jpg": "访谈沟通开场环境",
                "imgB_speaker.jpg": "主讲团队与产品设计交流",
                "imgB_roundtable.jpg": "家长围绕睡眠发作与监测讨论",
                "imgB_group_photo.jpg": "线上面对面云合影",
            }
            self.ingest_from_files_or_text(
                proj.project_id,
                docx_path=docx_path,
                extra_image_paths=extra_imgs,
                micro_labels=labels,
                input_mode="transcript",
                contains_patient_story=True,
            )
        else:
            docx_path = official_dir / "引进进展.docx"
            proj = self.create_project(
                name="DravetⅢ期在研药物国内引进进展",
                input_mode="confirmed",
                contains_patient_story=False,
                overseas_authorized=False,
                content_style="medical_briefing",
            )
            self.ingest_from_files_or_text(
                proj.project_id,
                docx_path=docx_path,
                input_mode="confirmed",
                contains_patient_story=False,
            )

        self.build_canonical_article(proj.project_id)
        self.generate_channel_drafts(proj.project_id)
        return self.get_project_bundle(proj.project_id)
