"""Document & image ingestion: .docx, .pdf (text + figures), .md/.txt, and chunking."""

from __future__ import annotations

import io
import re
import shutil
from pathlib import Path
from typing import Iterable
from uuid import uuid4

from docx import Document
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph
from PIL import Image

from .domain import AssetImage, ExtractedTable, IngestedDocument, InputMode

_BLIP_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}blip"
_REL_ATTR = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed"


def read_image_dimensions(image_path: Path) -> tuple[int, int]:
    try:
        with Image.open(image_path) as im:
            return im.size
    except Exception:
        return (0, 0)


def table_to_markdown(headers: list[str], rows: list[list[str]]) -> str:
    if not headers and not rows:
        return ""
    cols = headers or (rows[0] if rows else [])
    body_rows = rows if headers else rows[1:]
    norm_headers = [h.replace("\n", " ").strip() for h in cols]
    lines = [
        "| " + " | ".join(norm_headers) + " |",
        "| " + " | ".join(["---"] * len(norm_headers)) + " |",
    ]
    for r in body_rows:
        padded = [c.replace("\n", " ").strip() for c in r] + [""] * max(0, len(norm_headers) - len(r))
        lines.append("| " + " | ".join(padded[: len(norm_headers)]) + " |")
    return "\n".join(lines)


def _extract_embedded_rids(paragraph_el: CT_P) -> list[str]:
    rids: list[str] = []
    for blip in paragraph_el.iter(_BLIP_NS):
        rid = blip.attrib.get(_REL_ATTR)
        if rid:
            rids.append(rid)
    return rids


def ingest_docx(
    docx_path: str | Path,
    *,
    project_id: str,
    images_out_dir: str | Path,
) -> tuple[IngestedDocument, list[AssetImage]]:
    """Parse a .docx file in document order, extracting text, tables, and embedded images."""

    src = Path(docx_path)
    out_dir = Path(images_out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    doc = Document(str(src))
    raw_paragraphs: list[str] = []
    tables: list[ExtractedTable] = []
    extracted_images: list[AssetImage] = []

    img_counter = 0
    tbl_counter = 0

    for child in doc.element.body.iterchildren():
        if isinstance(child, CT_P):
            para = Paragraph(child, doc)
            text = para.text.strip()
            rids = _extract_embedded_rids(child)
            if text:
                raw_paragraphs.append(text)
            for rid in rids:
                part = doc.part.related_parts.get(rid)
                if part is None:
                    continue
                img_counter += 1
                ext = Path(str(part.partname)).suffix or ".png"
                filename = f"docx_img_{img_counter:02d}{ext}"
                dest = out_dir / filename
                dest.write_bytes(part.blob)
                w, h = read_image_dimensions(dest)
                # Filter out tiny decorative spacer icons (< 80px wide) when size is known
                if w > 0 and h > 0 and (w < 80 or h < 80):
                    dest.unlink(missing_ok=True)
                    img_counter -= 1
                    continue
                near_idx = max(0, len(raw_paragraphs) - 1)
                hint = raw_paragraphs[-1][:120] if raw_paragraphs else ""
                extracted_images.append(
                    AssetImage(
                        image_id=f"img_{uuid4().hex[:10]}",
                        project_id=project_id,
                        filename=filename,
                        file_path=str(dest),
                        width=w,
                        height=h,
                        scene_type="document_embedded",
                        nearby_caption_hint=hint,
                        near_paragraph_index=near_idx,
                        approval_status="APPROVED",
                    )
                )
        elif isinstance(child, CT_Tbl):
            tbl = Table(child, doc)
            parsed_rows: list[list[str]] = []
            for row in tbl.rows:
                cells = [" ".join(cell.text.split()) for cell in row.cells]
                parsed_rows.append(cells)
            if parsed_rows:
                tbl_counter += 1
                headers = parsed_rows[0]
                body_rows = parsed_rows[1:] if len(parsed_rows) > 1 else []
                md = table_to_markdown(headers, body_rows)
                tables.append(
                    ExtractedTable(
                        table_id=f"tbl_{tbl_counter:02d}",
                        headers=headers,
                        rows=body_rows,
                        markdown=md,
                        near_paragraph_index=max(0, len(raw_paragraphs) - 1),
                    )
                )

    raw_title = raw_paragraphs[0] if raw_paragraphs else src.stem
    raw_text = "\n\n".join(raw_paragraphs)
    return (
        IngestedDocument(
            raw_title=raw_title,
            raw_text=raw_text,
            raw_paragraphs=raw_paragraphs,
            tables=tables,
            embedded_image_count=len(extracted_images),
            source_filename=src.name,
        ),
        extracted_images,
    )


_PDF_NOISE_RE = re.compile(
    r"^(?:page\s*\d+(?:\s*of\s*\d+)?|\d+\s*/\s*\d+|\d{1,3}|"
    r"copyright\s*©.*|all\s+rights\s+reserved\.?|downloaded\s+from\s+http.*)$",
    re.I,
)
_PDF_REFS_HEADING_RE = re.compile(
    r"^(?:\d+\.?\s*)?(?:references|bibliography|参考文献)\s*:?$",
    re.I,
)


def _clean_pdf_block_text(text: str) -> str:
    """Normalize PDF line wraps (de-hyphenating English & joining broken CJK lines)."""

    cleaned = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    # Join hyphenated English words broken at line end
    cleaned = re.sub(r"([A-Za-z])-\s*\n\s*([A-Za-z])", r"\1\2", cleaned)
    # Join adjacent CJK characters split across soft line wraps without spaces
    cleaned = re.sub(r"(?<=[\u4e00-\u9fff，。；：、（）])\s*\n\s*(?=[\u4e00-\u9fff（])", "", cleaned)
    # Collapse remaining single newlines & multi-whitespace
    cleaned = re.sub(r"\s*\n\s*", " ", cleaned)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned).strip()
    return cleaned


def _split_pdf_page_paragraphs(page_text: str) -> tuple[list[str], bool]:
    """Split raw page text into cleaned paragraphs; returns (paragraphs, hit_references)."""

    blocks = re.split(r"\n\s*\n+", page_text.replace("\r\n", "\n"))
    out: list[str] = []
    for raw_blk in blocks:
        norm = _clean_pdf_block_text(raw_blk)
        if not norm or _PDF_NOISE_RE.match(norm):
            continue
        if _PDF_REFS_HEADING_RE.match(norm):
            return out, True
        out.append(norm)
    return out, False


def _pick_pdf_title(
    raw_paragraphs: list[str],
    meta_title: str,
    first_page_max_span: str,
    fallback_stem: str,
) -> str:
    for candidate in (first_page_max_span, meta_title):
        cand = (candidate or "").strip()
        if not cand or len(cand) > 160:
            continue
        lowered = cand.lower()
        if any(bad in lowered for bad in ("microsoft word", "photoshop", "adobe ", "untitled", ".pdf")):
            continue
        if len(re.sub(r"\s+", "", cand)) >= 4:
            return cand
    if raw_paragraphs:
        return raw_paragraphs[0][:120]
    return fallback_stem


def _ingest_pdf_with_fitz(
    src: Path,
    *,
    project_id: str,
    out_dir: Path,
    max_images: int,
    max_image_pages: int = 25,
) -> tuple[IngestedDocument, list[AssetImage]]:
    import fitz  # PyMuPDF

    raw_paragraphs: list[str] = []
    extracted_images: list[AssetImage] = []
    seen_xrefs: set[int] = set()
    first_page_best_title = ""
    best_font_size = 0.0
    img_counter = 0

    with fitz.open(str(src)) as pdf_doc:
        meta_title = str((pdf_doc.metadata or {}).get("title") or "")
        for page_num, page in enumerate(pdf_doc, start=1):
            if page_num == 1:
                try:
                    page_dict = page.get_text("dict")
                    for blk in page_dict.get("blocks", []):
                        if blk.get("type") != 0:
                            continue
                        for line in blk.get("lines", []):
                            spans = line.get("spans", [])
                            if not spans:
                                continue
                            line_txt = "".join(str(s.get("text") or "") for s in spans).strip()
                            max_sz = max(float(s.get("size") or 0.0) for s in spans)
                            if (
                                max_sz > best_font_size
                                and len(line_txt) >= 6
                                and not _PDF_NOISE_RE.match(line_txt)
                            ):
                                best_font_size = max_sz
                                first_page_best_title = line_txt
                except Exception:
                    pass

            # Extract text blocks in top-to-bottom reading order
            blocks = sorted(
                (b for b in page.get_text("blocks") if len(b) >= 7 and b[6] == 0),
                key=lambda b: (round(float(b[1]), 1), round(float(b[0]), 1)),
            )
            hit_refs = False
            for blk in blocks:
                norm = _clean_pdf_block_text(str(blk[4] or ""))
                if not norm or _PDF_NOISE_RE.match(norm):
                    continue
                if len(raw_paragraphs) >= 3 and _PDF_REFS_HEADING_RE.match(norm):
                    hit_refs = True
                    break
                raw_paragraphs.append(norm)

            # Extract meaningful charts/figures from the page (capped by max_image_pages & max_images)
            if page_num <= max_image_pages and len(extracted_images) < max_images:
                for img_info in page.get_images(full=True):
                    if len(extracted_images) >= max_images:
                        break
                    xref = int(img_info[0])
                    if xref in seen_xrefs:
                        continue
                    seen_xrefs.add(xref)
                    pix = None
                    try:
                        pix = fitz.Pixmap(pdf_doc, xref)
                        if pix.colorspace and pix.colorspace.n > 3:
                            rgb_pix = fitz.Pixmap(fitz.csRGB, pix)
                            pix = rgb_pix
                        w, h = pix.width, pix.height
                        if w < 180 or h < 120 or max(w / max(h, 1), h / max(w, 1)) > 12:
                            continue
                        img_counter += 1
                        jpg_name = f"pdf_p{page_num:02d}_img_{img_counter:02d}.jpg"
                        dest = out_dir / jpg_name
                        try:
                            raw_png = pix.tobytes("png")
                            with Image.open(io.BytesIO(raw_png)) as pil_im:
                                if pil_im.mode in ("RGBA", "LA", "P"):
                                    rgba = pil_im.convert("RGBA")
                                    bg = Image.new("RGB", rgba.size, (255, 255, 255))
                                    bg.paste(rgba, mask=rgba.split()[-1])
                                    rgb_im = bg
                                elif pil_im.mode != "RGB":
                                    rgb_im = pil_im.convert("RGB")
                                else:
                                    rgb_im = pil_im
                                if rgb_im.width > 1400:
                                    rgb_im.thumbnail((1400, 1400 * 3), Image.Resampling.LANCZOS)
                                w, h = rgb_im.size
                                rgb_im.save(dest, format="JPEG", quality=85, optimize=True)
                            filename = jpg_name
                        except Exception:
                            filename = f"pdf_p{page_num:02d}_img_{img_counter:02d}.png"
                            dest = out_dir / filename
                            pix.save(str(dest))
                    except Exception:
                        continue
                    near_idx = max(0, len(raw_paragraphs) - 1)
                    hint = raw_paragraphs[-1][:120] if raw_paragraphs else f"PDF 第 {page_num} 页插图"
                    extracted_images.append(
                        AssetImage(
                            image_id=f"img_{uuid4().hex[:10]}",
                            project_id=project_id,
                            filename=filename,
                            file_path=str(dest),
                            width=w,
                            height=h,
                            scene_type="materials",
                            nearby_caption_hint=hint,
                            near_paragraph_index=near_idx,
                            approval_status="APPROVED",
                        )
                    )

            if hit_refs:
                raw_paragraphs.append("[注：原文末尾参考文献列表已自动折叠略去，以聚焦正文研究内容]")
                break

    total_chars = sum(len(re.sub(r"\s+", "", p)) for p in raw_paragraphs)
    if total_chars < 60:
        raise ValueError(
            "该 PDF 未提取到有效正文文字（疑似扫描件或纯图片版 PDF），请先使用 OCR 转成文字或 Word 后再导入。"
        )

    title = _pick_pdf_title(raw_paragraphs, meta_title, first_page_best_title, src.stem)
    return (
        IngestedDocument(
            raw_title=title,
            raw_text="\n\n".join(raw_paragraphs),
            raw_paragraphs=raw_paragraphs,
            tables=[],
            embedded_image_count=len(extracted_images),
            source_filename=src.name,
        ),
        extracted_images,
    )


def ingest_pdf(
    pdf_path: str | Path,
    *,
    project_id: str,
    images_out_dir: str | Path,
    max_images: int = 12,
    max_image_pages: int = 25,
) -> tuple[IngestedDocument, list[AssetImage]]:
    """Parse an academic or report .pdf into clean paragraphs and figures without LLM tokens."""

    src = Path(pdf_path)
    out_dir = Path(images_out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    try:
        return _ingest_pdf_with_fitz(
            src,
            project_id=project_id,
            out_dir=out_dir,
            max_images=max_images,
            max_image_pages=max_image_pages,
        )
    except ImportError:
        pass

    from pypdf import PdfReader

    reader = PdfReader(str(src))
    meta_title = str(getattr(reader.metadata, "title", "") or "") if reader.metadata else ""
    raw_paragraphs: list[str] = []
    for page in reader.pages:
        page_txt = page.extract_text() or ""
        paras, hit_refs = _split_pdf_page_paragraphs(page_txt)
        raw_paragraphs.extend(paras)
        if hit_refs and len(raw_paragraphs) >= 3:
            raw_paragraphs.append("[注：原文末尾参考文献列表已自动折叠略去，以聚焦正文研究内容]")
            break

    total_chars = sum(len(re.sub(r"\s+", "", p)) for p in raw_paragraphs)
    if total_chars < 60:
        raise ValueError(
            "该 PDF 未提取到有效正文文字（疑似扫描件或纯图片版 PDF），请先使用 OCR 转成文字或 Word 后再导入。"
        )

    title = _pick_pdf_title(raw_paragraphs, meta_title, "", src.stem)
    return (
        IngestedDocument(
            raw_title=title,
            raw_text="\n\n".join(raw_paragraphs),
            raw_paragraphs=raw_paragraphs,
            tables=[],
            embedded_image_count=0,
            source_filename=src.name,
        ),
        [],
    )


def ingest_markdown_or_text(
    text_or_path: str | Path,
    *,
    is_file: bool = False,
    title_hint: str = "",
) -> IngestedDocument:
    """Parse plain text or Markdown into clean paragraphs while stripping image tags."""

    if is_file:
        path = Path(text_or_path)
        content = path.read_text(encoding="utf-8")
        source_name = path.name
        fallback_title = path.stem
    else:
        content = str(text_or_path)
        source_name = "pasted_text.md"
        fallback_title = title_hint or "未命名文稿"

    lines = content.splitlines()
    detected_title = title_hint
    body_blocks: list[str] = []
    cur_buf: list[str] = []

    for line in lines:
        stripped = line.strip()
        # Strip markdown metadata blockquotes & image placeholders when normalizing raw input
        if stripped.startswith("!["):
            continue
        if stripped.startswith("> 来源：") or stripped.startswith("> 发布日期：") or stripped.startswith("> 采集日期：") or stripped.startswith("> 说明："):
            continue
        if stripped.startswith("# ") and not detected_title:
            detected_title = stripped.lstrip("# ").strip()
            continue
        if not stripped:
            if cur_buf:
                body_blocks.append(" ".join(cur_buf).strip())
                cur_buf = []
        else:
            if stripped == "---":
                continue
            cur_buf.append(stripped)
    if cur_buf:
        body_blocks.append(" ".join(cur_buf).strip())

    cleaned_paragraphs = [p for p in body_blocks if p and not re.match(r"^[-*]\s*(来源|发布日期|采集日期|体裁|正文字数)：", p)]
    title = detected_title or (cleaned_paragraphs[0][:60] if cleaned_paragraphs else fallback_title)
    return IngestedDocument(
        raw_title=title,
        raw_text="\n\n".join(cleaned_paragraphs),
        raw_paragraphs=cleaned_paragraphs,
        tables=[],
        embedded_image_count=0,
        source_filename=source_name,
    )


def register_external_images(
    image_paths: Iterable[str | Path],
    *,
    project_id: str,
    images_out_dir: str | Path,
    approval_status: str = "APPROVED",
    micro_labels: dict[str, str] | None = None,
) -> list[AssetImage]:
    """Copy external images into project workspace and measure their dimensions."""

    out_dir = Path(images_out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    labels = micro_labels or {}
    assets: list[AssetImage] = []

    for idx, p in enumerate(image_paths, start=1):
        src = Path(p)
        if not src.exists():
            continue
        dest = out_dir / src.name
        if src.resolve() != dest.resolve():
            shutil.copy2(src, dest)
        w, h = read_image_dimensions(dest)
        assets.append(
            AssetImage(
                image_id=f"img_{uuid4().hex[:10]}",
                project_id=project_id,
                filename=src.name,
                file_path=str(dest),
                width=w,
                height=h,
                scene_type="external_uploaded",
                micro_label=labels.get(src.name, ""),
                approval_status=approval_status,  # type: ignore[arg-type]
            )
        )
    return assets


def chunk_paragraphs_by_cjk_budget(
    paragraphs: list[str],
    *,
    max_chars_per_chunk: int = 3500,
) -> list[list[tuple[int, str]]]:
    """Adapt colwork_agent context_budget idea: split long transcripts cleanly on paragraph bounds."""

    chunks: list[list[tuple[int, str]]] = []
    current: list[tuple[int, str]] = []
    cur_len = 0

    for idx, para in enumerate(paragraphs):
        plen = len(para)
        if current and cur_len + plen > max_chars_per_chunk:
            chunks.append(current)
            current = []
            cur_len = 0
        current.append((idx, para))
        cur_len += plen
    if current:
        chunks.append(current)
    return chunks


_SPEAKER_TS_RE = re.compile(r"^[A-Za-z]\(\d{2}:\d{2}:\d{2}\)\s*[:：]")


def detect_input_mode(paragraphs: list[str], filename: str = "") -> tuple[InputMode, bool]:
    """Automatically infer whether raw input is a conversational transcript containing patient stories."""

    speaker_hits = sum(1 for p in paragraphs if _SPEAKER_TS_RE.match(p.strip()))
    is_transcript = (
        speaker_hits >= 5
        or len(paragraphs) > 60
        or any(k in filename for k in ("逐字稿", "访谈", "速记", "录音"))
    )
    has_patient_story = is_transcript or any(
        k in "\n".join(paragraphs[:30])
        for k in ("患儿家庭", "双胞胎", "Yoyo妈", "QQ妈", "Dodo爸", "Bobo妈", "家长分享")
    )
    return ("transcript" if is_transcript else "confirmed", has_patient_story)


def scan_privacy_entities(text: str) -> list[dict[str, object]]:
    """Lightweight regex scanner flagging potential hospitals, child ages, nicknames, and cities."""

    if not text:
        return []
    entities: list[dict[str, object]] = []
    rules: list[tuple[str, str, str]] = [
        ("就诊医院", r"(?:北大医院|北京儿童医院|首都儿科研究所|[\u4e00-\u9fff]{2,6}(?:省儿童医院|人民医院|妇幼保健院|中医医院))", "需核对是否保留具体院名"),
        ("家庭与年龄", r"(?:双胞胎|\d{1,2}岁(?:\d{1,2}个月)?|\d{1,2}周岁)", "建议模糊或概括处理"),
        ("家长昵称", r"(?:[A-Za-z]{2,8}(?:妈|妈妈|爸|爸爸)|[A-Za-z]妈妈|恒妈|大妈|田妈|奶妈)", "建议统一替换为化名"),
        ("居住地线索", r"(?:[A-Za-z]城市|小县城|贵州[\u4e00-\u9fff]{2,4}|河南[\u4e00-\u9fff]{2,4}|江西[\u4e00-\u9fff]{2,4})", "已用代号或建议模糊化"),
    ]
    for etype, pattern, action in rules:
        matches = re.findall(pattern, text)
        if matches:
            uniq = list(dict.fromkeys(matches))
            sample = "、".join(uniq[:3]) + ("等" if len(uniq) > 3 else "")
            entities.append(
                {
                    "type": etype,
                    "value": sample,
                    "count": len(matches),
                    "action": action,
                }
            )
    return entities
