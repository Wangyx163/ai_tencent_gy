"""Path 2 (Verified Mature-Content De-Shelling): Xiumi / WeChat / Webpage HTML lossless parser & router."""

from __future__ import annotations

import json
import os
import re
import shutil
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse
from uuid import uuid4

from PIL import Image
from docx import Document
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph
from pydantic import BaseModel, Field

from .domain import (
    AssetImage,
    CanonicalArticle,
    CanonicalParagraph,
    ChannelBlock,
    ChannelDraft,
    ExtractedTable,
    FactAtom,
    ImagePlacement,
)
from .ingestion import _BLIP_NS, _REL_ATTR, ingest_docx, read_image_dimensions, table_to_markdown
from .pipeline import WorkbenchService, blocks_to_markdown, strip_external_urls
from .prompt_isolation import PromptGuardrailStore
from .web_renderer import PRESET_TEMPLATES, render_website_article_html
from .web_skills import (
    FactSheet,
    FactTheme,
    ExtractedFact,
    ImageClarityReport,
    PhotoCue,
    SectionImageMatch,
    WebArticleResult,
    WebSection,
    _extract_json_object,
    _resolve_live_credentials,
    _route_template_id,
)
from .xiumi_compiler import XiumiCompiler


# ----------------------------------------------------------------- Data Models


class VerifiedVideoRef(BaseModel):
    video_id: str
    title: str = "内嵌视频"
    poster_src: str = ""
    source_url: str = ""
    section_id: str = ""
    local_path: str = ""
    local_url: str = ""
    poster_local_path: str = ""
    poster_local_url: str = ""
    duration_sec: int = 0
    width: int = 0
    height: int = 0


class VerifiedImageRef(BaseModel):
    image_id: str
    src: str
    local_path: str = ""
    local_url: str = ""
    filename: str
    caption: str = ""
    width: int = 0
    height: int = 0
    section_id: str = ""
    gallery_group: str = ""
    download_failed: bool = False


class VerifiedSection(BaseModel):
    section_id: str
    heading: str = ""
    subheadings: list[str] = Field(default_factory=list)
    paragraphs: list[str] = Field(default_factory=list)
    bullets: list[str] = Field(default_factory=list)
    ordered_list: list[str] = Field(default_factory=list)
    callout: str | None = None
    quotes: list[str] = Field(default_factory=list)
    table_ref: str | None = None
    images: list[VerifiedImageRef] = Field(default_factory=list)
    videos: list[VerifiedVideoRef] = Field(default_factory=list)
    ordered_blocks: list[dict[str, Any]] = Field(default_factory=list)


class VerifiedArticleTree(BaseModel):
    source_kind: str = "xiumi_html"  # xiumi_html | wechat_html | webpage_html | markdown | docx
    title: str = "卓蔚宝贝专题内容"
    publish_date: str = "2026-12-05"
    lead_summary: str = ""
    collection: str = "患者关爱"
    template_id: str = "event_report"
    content_tags: list[str] = Field(default_factory=list)
    sections: list[VerifiedSection] = Field(default_factory=list)
    tables: list[ExtractedTable] = Field(default_factory=list)
    images: list[VerifiedImageRef] = Field(default_factory=list)
    references: list[str] = Field(default_factory=list)
    detected_input_mode: str = "confirmed"
    disclaimer: str = ""
    stripped_boilerplate: list[str] = Field(default_factory=list)


# ------------------------------------------------------------ Boilerplate Rules


_BOILERPLATE_SUBSTRINGS = (
    "点击上方蓝字",
    "点击蓝字",
    "扫码关注",
    "长按识别二维码",
    "长按二维码",
    "往期推荐",
    "喜欢此内容的人还喜欢",
    "查看卓蔚宝贝官网",
    "已同步归档至卓蔚宝贝官网",
    "关注卓蔚",
    "在看",
    "阅读原文",
)

_EXACT_NOISE_WORDS = {"赞赏", "在看", "分享", "收藏", "点赞", "关注我们"}

_SKIP_IMAGE_KEYWORDS = ("qrcode", "qr_code", "spacer", "divider", "line_sep", "arrow_icon")
_DECORATIVE_IMAGE_HOSTS = ("mmecoa.qpic.cn",)

LEAD_SUMMARY_PROMPT = """你是「卓蔚宝贝支持中心」官网编辑。请为下面这篇已发布文章撰写一段放在标题下方的「官网导读」，帮助读者在 5 秒内判断是否继续阅读。

【硬性要求】
1. 字数严格控制在 55～85 个汉字，写成 1～2 句自然完整的中文句子，绝不允许半句截断或使用省略号收尾。
2. 禁止照抄或改写文章第一段原句；必须站在全文视角提炼核心内容：
   - 患者/家庭故事：点明时间跨度、核心境遇与陪伴主题（克制有温度，不煽情剧透）；
   - 医学/药物进展：点明涉及疗法或议题、目前所处阶段及与患者家庭的关系（不夸大疗效）；
   - 活动/公益报道：点明时间、参与方与核心议题；
   - 照护/科普指南：点明适用场景与读者能直接带走的实用要点。
3. 严禁出现 AI 腔和套话（禁用：「本文讲述了」「这篇文章介绍了」「值得一提的是」「让我们一起」「充满温情」「感人至深」）。
4. 严禁编造原文未出现的数字、人名、药名或医学结论；不加「导读：」前缀（前端卡片会自动加）。

【参考示例（Few-Shot）】
示例 1（家庭故事）：
原文标题：宝贝故事 | 写给我们的十年
原文摘要片段：2015年深秋二宝出生，4个月发烧抽搐后确诊Dravet综合征，十年间反复住院调药，大宝学会照顾弟弟，爸爸拼命工作支撑，如今孩子开始尝试上学。
导读输出：2015 年底二宝出生后不久确诊 Dravet 综合征，十年间这个家庭历经频繁住院、方案调整与生活重排，在父母与哥哥的托举下陪孩子一步步迈向校园与日常。

示例 2（医疗/科研进展）：
原文标题：前沿进展｜高温天气为什么可能影响Dravet患儿的癫痫发作？
原文摘要片段：英国团队定性访谈了19名Dravet综合征患儿家长，总结患儿体温调节失常与夜间发热诱发发作的规律，以及空调控温、冷敷、备药等居家应对做法。
导读输出：一项针对 19 位家长的定性研究梳理了夏季高温与体温波动影响 Dravet 患儿发作的常见诱因，并总结了降温干预与日常居家防范的实用经验。

示例 3（活动/调研回顾）：
原文标题：卓蔚宝贝护航计划：七维度居家照护与复诊难点调研
原文摘要片段：围绕就医、用药、夜间陪护与复诊记录开展线上家长访谈，梳理家庭高频困境与对监测工具的期待。
导读输出：卓蔚宝贝护航计划结合线上家长访谈，系统梳理了 Dravet 患儿家庭在用药衔接、夜间看护与门诊复诊记录中的现实痛点，以及对辅助工具的具体诉求。

只输出最终导读纯文本，不要任何解释。"""


def _is_boilerplate_text(txt: str) -> bool:
    s = txt.strip()
    if not s:
        return True
    if s in _EXACT_NOISE_WORDS:
        return True
    if len(s) <= 80 and any(k in s for k in _BOILERPLATE_SUBSTRINGS):
        return True
    return False


def _is_disclaimer_text(txt: str) -> bool:
    s = txt.strip()
    return (
        s.startswith(("【温馨提示】", "专业提示", "医学信息说明"))
        or "是否参加临床试验应在充分了解研究方案" in s
    )


_CALLOUT_PREFIX_RE = re.compile(r"^(?:核心要点|重点提示|编者按|总结|小结|一句话总结|Tips)[:：]\s*")
_REF_HEADING_RE = re.compile(r"^(?:参考文献|参考资料|参考来源|文献参考|资料来源)$")
_WECHAT_NUMBERED_H2_RE = re.compile(r"^(?:\d{2}\s*[｜|、.]\s*\S+|[一二三四五六七八九十]+[、.]\s*\S+)")
_TRANSCRIPT_LINE_RE = re.compile(r"^[A-Za-z]\(\d{2}:\d{2}:\d{2}\)")
_TAIL_QR_CUES = ("扫码", "长按", "关注我们", "卓蔚宝贝支持中心", "官网：", "邮箱：", "电话：")


def _parse_dim(val: str | None) -> int:
    if not val:
        return 0
    m = re.search(r"(\d+)", str(val))
    return int(m.group(1)) if m else 0


def _is_soft_callout_style(style: str) -> bool:
    if "border-left" in style:
        return True
    bg_m = re.search(r"background(?:-color)?\s*:\s*([^;]+)", style)
    if not bg_m:
        return False
    bg = bg_m.group(1).strip().lower()
    if bg in ("#fff", "#ffffff", "white", "transparent", "none") or "#2b6cb0" in bg:
        return False
    return bg.startswith(("#e", "#f", "rgb(23", "rgb(24", "rgba(23", "rgba(24"))


# ------------------------------------------------------------ HTML Stream Parser


class _VerifiedHTMLParser(HTMLParser):
    """Flatten nested Xiumi/WeChat/Webpage HTML into clean ordered semantic tokens."""

    _SEMANTIC_BLOCKS = {"h1", "h2", "h3", "h4", "p", "blockquote", "li", "figcaption"}
    _CONTAINER_BLOCKS = {"section", "div", "article", "aside", "main"}
    _CHROME_CLASSES = ("tags-row", "meta-line", "eyebrow", "confirm-badge", "callout-tag", "site-header", "site-footer")

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tokens: list[tuple[str, Any]] = []
        self._skip_tags: list[str] = []

        # Active semantic block frame stack: (tag, style, buffer)
        self._block_stack: list[tuple[str, str, list[str]]] = []
        # Direct text buffer for raw <section>/<div> without inner <p>
        self._container_stack: list[tuple[str, str, list[str]]] = []
        self._list_stack: list[str] = []

        # Active table state
        self._in_table = False
        self._table_rows: list[list[str]] = []
        self._current_row: list[str] | None = None
        self._current_cell_buf: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        cls_attr = attr_map.get("class", "").lower()
        is_chrome = t in ("script", "style", "noscript", "svg", "header", "footer", "nav") or any(
            c in cls_attr for c in self._CHROME_CLASSES
        )
        if self._skip_tags or is_chrome:
            if t not in ("img", "br", "hr", "meta", "link", "input", "source"):
                self._skip_tags.append(t)
            return

        if t in ("ul", "ol"):
            self._list_stack.append(t)
            return

        if t == "hr":
            self.tokens.append(("divider", ""))
            return

        if t == "br":
            if self._current_cell_buf is not None:
                self._current_cell_buf.append(" ")
            elif self._block_stack:
                self._block_stack[-1][2].append("\n")
            elif self._container_stack:
                self._container_stack[-1][2].append("\n")
            return

        if t == "table":
            self._in_table = True
            self._table_rows = []
            return
        if self._in_table:
            if t == "tr":
                self._current_row = []
            elif t in ("th", "td") and self._current_row is not None:
                self._current_cell_buf = []
            return

        if t in ("iframe", "mpvideo", "video") or "video_iframe" in cls_attr:
            v_src = (attr_map.get("data-src") or attr_map.get("src") or "").strip()
            v_title = (attr_map.get("title") or attr_map.get("data-title") or "原文内嵌视频").strip()
            v_poster = unquote((attr_map.get("data-cover") or attr_map.get("poster") or "").strip())
            mpvid = (attr_map.get("data-mpvid") or attr_map.get("vid") or "").strip()
            self.tokens.append(
                (
                    "video",
                    {"title": v_title, "url": v_src, "poster": v_poster, "mpvid": mpvid},
                )
            )
            if t in ("iframe", "video"):
                self._skip_tags.append(t)
            return

        if t == "img":
            src = (attr_map.get("data-src") or attr_map.get("src") or "").strip()
            if src and not src.startswith("data:image/svg"):
                w = _parse_dim(attr_map.get("width") or attr_map.get("data-w"))
                h = _parse_dim(attr_map.get("height") or attr_map.get("data-h"))
                try:
                    ratio = float(attr_map.get("data-ratio") or 0)
                except ValueError:
                    ratio = 0.0
                self.tokens.append(
                    (
                        "image",
                        {
                            "src": src,
                            "alt": attr_map.get("alt", "").strip(),
                            "width": w,
                            "height": h,
                            "ratio": ratio,
                        },
                    )
                )
            return

        style = attr_map.get("style", "").lower()
        if t in self._SEMANTIC_BLOCKS:
            # Avoid parent <section> grabbing text that belongs to inner <p>/<li>
            self._block_stack.append((t, style, []))
        elif t in self._CONTAINER_BLOCKS:
            self._container_stack.append((t, style, []))

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if self._skip_tags:
            if self._skip_tags[-1] == t:
                self._skip_tags.pop()
            elif t in self._skip_tags:
                while self._skip_tags:
                    popped = self._skip_tags.pop()
                    if popped == t:
                        break
            return

        if t in ("ul", "ol") and self._list_stack:
            if self._list_stack[-1] == t:
                self._list_stack.pop()
            return

        if t == "table" and self._in_table:
            if self._table_rows:
                self.tokens.append(("table", self._table_rows))
            self._in_table = False
            self._table_rows = []
            self._current_row = None
            self._current_cell_buf = None
            return
        if self._in_table:
            if t in ("th", "td") and self._current_row is not None and self._current_cell_buf is not None:
                cell_txt = " ".join("".join(self._current_cell_buf).split())
                self._current_row.append(cell_txt)
                self._current_cell_buf = None
            elif t == "tr" and self._current_row is not None:
                if any(c for c in self._current_row):
                    self._table_rows.append(self._current_row)
                self._current_row = None
            return

        if t in self._SEMANTIC_BLOCKS and self._block_stack:
            blk_tag, style, buf = self._block_stack.pop()
            text = re.sub(r"[ \t]+", " ", "".join(buf)).strip()
            if not text:
                return
            if blk_tag == "h1":
                self.tokens.append(("h1", text))
            elif blk_tag == "h2":
                self.tokens.append(("h2", text))
            elif blk_tag in ("h3", "h4"):
                self.tokens.append(("h3", text))
            elif blk_tag == "blockquote":
                if _CALLOUT_PREFIX_RE.match(text):
                    self.tokens.append(("callout", _CALLOUT_PREFIX_RE.sub("", text).strip()))
                else:
                    self.tokens.append(("quote", text))
            elif blk_tag == "li":
                list_kind = "ol_li" if (self._list_stack and self._list_stack[-1] == "ol") else "li"
                self.tokens.append((list_kind, text))
            elif blk_tag == "figcaption":
                self.tokens.append(("figcaption", text))
            else:
                if _CALLOUT_PREFIX_RE.match(text):
                    self.tokens.append(("callout", _CALLOUT_PREFIX_RE.sub("", text).strip()))
                    return
                is_bold = "font-weight: 700" in style or "font-weight:700" in style or "font-weight: bold" in style
                is_numbered_h2 = bool(_WECHAT_NUMBERED_H2_RE.match(text)) and 3 <= len(text) <= 40 and not text.endswith("。")
                if is_numbered_h2 or (
                    is_bold
                    and 3 <= len(text) <= 32
                    and not text.endswith(("。", "！", "？"))
                ):
                    self.tokens.append(("h2", text))
                else:
                    self.tokens.append(("p", text))
        elif t in self._CONTAINER_BLOCKS and self._container_stack:
            _, style, buf = self._container_stack.pop()
            text = re.sub(r"[ \t]+", " ", "".join(buf)).strip()
            if len(text) >= 2:
                is_heading_style = (
                    "font-weight: 700" in style
                    or "font-weight:700" in style
                    or "font-weight:bold" in style
                    or "background-color: #2b6cb0" in style
                    or "border-left-color" in style
                )
                is_numbered_h2 = bool(_WECHAT_NUMBERED_H2_RE.match(text)) and 3 <= len(text) <= 40 and not text.endswith("。")
                if is_numbered_h2 or (
                    is_heading_style
                    and len(text) <= 36
                    and not text.endswith(("。", "！", "？"))
                ):
                    self.tokens.append(("h2", text))
                elif _CALLOUT_PREFIX_RE.match(text):
                    self.tokens.append(("callout", _CALLOUT_PREFIX_RE.sub("", text).strip()))
                elif _is_soft_callout_style(style) and len(text) <= 500:
                    self.tokens.append(("callout", text))
                else:
                    self.tokens.append(("p", text))

    def handle_data(self, data: str) -> None:
        if self._skip_tags:
            return
        if self._current_cell_buf is not None:
            self._current_cell_buf.append(data)
            return
        if self._block_stack:
            self._block_stack[-1][2].append(data)
            return
        if self._container_stack and data.strip():
            self._container_stack[-1][2].append(data)


# ----------------------------------------------------------- Image Handling


def _prefetch_remote_images(urls: list[str], *, max_workers: int = 6) -> dict[str, bytes | None]:
    """Download unique HTTP(S) image URLs in parallel while keeping failure isolated per URL."""

    unique: list[str] = []
    seen: set[str] = set()
    for u in urls:
        s = (u or "").strip()
        if not s or s in seen:
            continue
        parsed = urlparse(s)
        if parsed.scheme in ("http", "https"):
            seen.add(s)
            unique.append(s)
    if not unique:
        return {}

    def _fetch_one(url: str) -> tuple[str, bytes | None]:
        parsed = urlparse(url)
        referer = (
            "https://mp.weixin.qq.com/"
            if ("mmbiz.qpic.cn" in parsed.netloc or "qq.com" in parsed.netloc)
            else f"{parsed.scheme}://{parsed.netloc}/"
        )
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "Mozilla/5.0", "Referer": referer},
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                return (url, resp.read())
        except Exception:
            return (url, None)

    out: dict[str, bytes | None] = {}
    workers = max(1, min(max_workers, len(unique)))
    if workers == 1:
        u0, b0 = _fetch_one(unique[0])
        out[u0] = b0
        return out
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for url, blob in pool.map(_fetch_one, unique):
            out[url] = blob
    return out


def _resolve_image_file(
    *,
    src: str,
    idx: int,
    out_dir: Path | None,
    download_remote: bool,
    base_dir: Path | None = None,
    prefetched_bytes: dict[str, bytes | None] | None = None,
) -> tuple[str, str, int, int, bool]:
    """Copy local/relative image or download remote image into out_dir, returning (local_path, filename, w, h, download_failed)."""

    parsed = urlparse(src)
    ext = Path(parsed.path).suffix.lower()
    if ext not in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
        if "wx_fmt=png" in src:
            ext = ".png"
        elif "wx_fmt=jpeg" in src or "wx_fmt=jpg" in src:
            ext = ".jpg"
        else:
            ext = ".png"
    filename = Path(parsed.path).name or f"verified_img_{idx:02d}{ext}"
    if "." not in filename:
        filename = f"{filename}{ext}"

    if not out_dir:
        return ("", filename, 0, 0, False)
    out_dir.mkdir(parents=True, exist_ok=True)
    dest = out_dir / f"v_{idx:02d}_{filename}"

    if parsed.scheme in ("http", "https"):
        if not download_remote:
            return ("", filename, 0, 0, False)
        if prefetched_bytes is not None and src in prefetched_bytes:
            blob = prefetched_bytes[src]
            if blob is None:
                return ("", filename, 0, 0, True)
            try:
                dest.write_bytes(blob)
                with Image.open(dest) as im:
                    w, h = im.size
                return (str(dest), dest.name, w, h, False)
            except Exception:
                return ("", filename, 0, 0, True)
        referer = (
            "https://mp.weixin.qq.com/"
            if ("mmbiz.qpic.cn" in parsed.netloc or "qq.com" in parsed.netloc)
            else f"{parsed.scheme}://{parsed.netloc}/"
        )
        try:
            req = urllib.request.Request(
                src,
                headers={"User-Agent": "Mozilla/5.0", "Referer": referer},
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                blob = resp.read()
            dest.write_bytes(blob)
            with Image.open(dest) as im:
                w, h = im.size
            return (str(dest), dest.name, w, h, False)
        except Exception:
            return ("", filename, 0, 0, True)

    # Local relative or file:// path
    raw_rel = parsed.path if parsed.scheme == "file" else src
    local_candidate = Path(raw_rel)
    if not local_candidate.is_absolute() and base_dir is not None:
        rel_try = (base_dir / local_candidate).resolve()
        if rel_try.exists():
            local_candidate = rel_try
    if local_candidate.exists() and local_candidate.is_file():
        shutil.copy2(local_candidate, dest)
        try:
            with Image.open(dest) as im:
                w, h = im.size
        except Exception:
            w, h = (0, 0)
        return (str(dest), dest.name, w, h, False)
    return ("", filename, 0, 0, False)


def _finalize_section_ordered_blocks(tree: VerifiedArticleTree) -> None:
    """Coalesce adjacent image blocks into 2-4 col galleries inside each section."""

    img_map = {im.image_id: im for im in tree.images}
    for sec in tree.sections:
        if not sec.ordered_blocks:
            continue
        merged: list[dict[str, Any]] = []
        img_run: list[str] = []
        g_idx = 0

        def _flush_img_run() -> None:
            nonlocal g_idx
            if not img_run:
                return
            if len(img_run) >= 2:
                g_idx += 1
                gid = f"{sec.section_id}_g{g_idx}"
                for iid in img_run:
                    if iid in img_map:
                        img_map[iid].gallery_group = gid
                merged.append({"type": "image_gallery", "image_ids": list(img_run)})
            else:
                merged.append({"type": "image", "image_id": img_run[0]})
            img_run.clear()

        for blk in sec.ordered_blocks:
            if blk.get("type") == "image":
                img_run.append(str(blk.get("image_id") or ""))
            else:
                _flush_img_run()
                merged.append(blk)
        _flush_img_run()
        sec.ordered_blocks = merged


def _append_ordered_item(sec: VerifiedSection, blk: dict[str, Any]) -> None:
    """Append an item into sec.ordered_blocks, coalescing adjacent list items."""

    btype = blk.get("type")
    if btype in ("bullets", "ordered_list") and sec.ordered_blocks and sec.ordered_blocks[-1].get("type") == btype:
        sec.ordered_blocks[-1]["items"].extend(blk.get("items") or [])
    else:
        sec.ordered_blocks.append(blk)


def _clean_media_url(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    s = s.replace("\\x26amp;", "&").replace("\\x26", "&").replace("&amp;", "&").replace("\\u0026", "&")
    return s


def _is_low_variance_decorative_image(path: str | Path) -> bool:
    """Detect nearly blank / soft pastel watercolor background strips from remote WeChat/Xiumi assets."""

    try:
        from PIL import ImageStat

        with Image.open(path) as im:
            small = im.convert("RGB").resize((64, 64), Image.Resampling.BILINEAR)
            stat = ImageStat.Stat(small)
            max_std = max(stat.stddev)
            mean_luma = sum(stat.mean) / 3.0
            if max_std < 11.0:
                return True
            if mean_luma > 210.0 and max_std < 18.0:
                return True
    except Exception:
        return False
    return False


def _resolve_video_assets(
    *,
    vid_idx: int,
    poster_url: str,
    mp4_url: str,
    videos_out_dir: Path | None,
    download_remote: bool,
    asset_url_prefix: str,
) -> tuple[str, str, str, str]:
    """Download video poster and MP4 stream locally when available; return (poster_path, poster_url, mp4_path, mp4_url)."""

    if not videos_out_dir or not download_remote:
        return ("", "", "", "")
    videos_out_dir.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Referer": "https://mp.weixin.qq.com/"}

    poster_path_str = ""
    poster_url_str = ""
    if poster_url.startswith(("http://", "https://")):
        p_dest = videos_out_dir / f"vid_{vid_idx:02d}_poster.jpg"
        try:
            req = urllib.request.Request(_clean_media_url(poster_url), headers=headers)
            with urllib.request.urlopen(req, timeout=12) as resp:
                blob = resp.read()
            if blob and not blob[:32].lstrip().startswith(b"<"):
                p_dest.write_bytes(blob)
                poster_path_str = str(p_dest)
                poster_url_str = f"{asset_url_prefix}/videos/{p_dest.name}" if asset_url_prefix else str(p_dest)
        except Exception:
            pass

    mp4_path_str = ""
    mp4_url_str = ""
    if mp4_url.startswith(("http://", "https://")):
        v_dest = videos_out_dir / f"vid_{vid_idx:02d}.mp4"
        try:
            req = urllib.request.Request(_clean_media_url(mp4_url), headers=headers)
            with urllib.request.urlopen(req, timeout=30) as resp:
                ctype = (resp.headers.get("Content-Type") or "").lower()
                if "text/html" not in ctype:
                    chunks: list[bytes] = []
                    total = 0
                    max_bytes = 50 * 1024 * 1024
                    while True:
                        chunk = resp.read(262144)
                        if not chunk:
                            break
                        total += len(chunk)
                        if total > max_bytes:
                            chunks.clear()
                            break
                        chunks.append(chunk)
                    if chunks:
                        v_dest.write_bytes(b"".join(chunks))
                        mp4_path_str = str(v_dest)
                        mp4_url_str = f"{asset_url_prefix}/videos/{v_dest.name}" if asset_url_prefix else str(v_dest)
        except Exception:
            pass

    return (poster_path_str, poster_url_str, mp4_path_str, mp4_url_str)


def _sentence_boundary_summary(paragraphs: list[str], fallback_title: str) -> str:
    """Build a complete, non-truncated summary at natural sentence boundaries without slicing mid-clause."""

    clean_paras = [p.strip() for p in paragraphs if len(p.strip()) >= 20]
    if not clean_paras:
        return fallback_title
    candidate_text = " ".join(clean_paras[:3])
    sentences = [s.strip() for s in re.split(r"(?<=[。！？])", candidate_text) if len(s.strip()) >= 12]
    if not sentences:
        first = clean_paras[0]
        return first if len(first) <= 105 else (first[:102].rstrip("，、；： ") + "。")
    acc = ""
    for sent in sentences:
        if not acc:
            acc = sent
        elif len(acc) + len(sent) <= 98:
            acc += sent
        else:
            break
    if len(acc) > 108:
        parts = [c.strip() for c in re.split(r"(?<=[，；])", acc) if c.strip()]
        trimmed = ""
        for c in parts:
            if len(trimmed) + len(c) <= 95:
                trimmed += c
            else:
                break
        acc = (trimmed or acc[:95]).rstrip("，；： ") + "。"
    return acc


def _guess_metadata_offline(tree: VerifiedArticleTree) -> tuple[str, str, str, list[str]]:
    """Infer collection, template_id, lead_summary, content_tags deterministically from verified text."""

    full_text = tree.title + "\n" + "\n".join(p for s in tree.sections for p in s.paragraphs)
    if any(k in full_text for k in ("NCT", "Ⅲ期", "临床试验", "在研药物", "受理")):
        tpl, col, tags = "medical_briefing", "前沿进展", ["在研进展", "临床试验", "医疗科普"]
    elif any(k in full_text for k in ("访谈", "圆桌", "深谈", "家长提到")):
        tpl, col, tags = "interview_journal", "患者关爱", ["家庭访谈", "患者关爱", "一线声音"]
    elif any(k in full_text for k in ("准备清单", "护理要点", "注意事项", "指南", "手册")):
        tpl, col, tags = "care_handbook", "照护科普", ["照护指南", "实用手册"]
    else:
        tpl, col, tags = "event_report", "活动回顾", ["公益活动", "交流回顾"]

    all_paras = [p for s in tree.sections for p in s.paragraphs]
    summary = tree.lead_summary or _sentence_boundary_summary(all_paras, tree.title)
    return col, tpl, summary, tags


def _extract_wechat_videos_meta(page_html: str) -> dict[str, dict[str, Any]]:
    """Parse videoPageInfos JS array from a public WeChat article page to recover MP4 URLs, titles, and posters."""

    meta_map: dict[str, dict[str, Any]] = {}
    marker = "var videoPageInfos = ["
    start = page_html.find(marker)
    if start == -1:
        return meta_map
    end = page_html.find("window.__videoPageInfos", start)
    block = page_html[start : (end if end != -1 else start + 24000)]

    id_matches = list(re.finditer(r"video_id\s*:\s*['\"](wxv_[^'\"]+)['\"]", block))
    for idx, m in enumerate(id_matches):
        vid = m.group(1).strip()
        seg_start = m.start()
        seg_end = id_matches[idx + 1].start() if idx + 1 < len(id_matches) else len(block)
        seg = block[seg_start:seg_end]

        title_m = re.search(r"content_noencode\s*:\s*['\"]([^'\"]*)['\"]", seg)
        cover_m = re.search(r"cover_url(?:_16_9)?\s*:\s*['\"](https?://[^'\"]+)['\"]", seg)

        # Pick best MP4 entry from mp_video_trans_info (prefer ~720p f10002 or first valid mp4)
        trans_entries = re.findall(
            r"duration_ms\s*:\s*['\"](\d+)['\"].*?format_id\s*:\s*['\"](\d+)['\"].*?height\s*:\s*['\"](\d+)['\"].*?url\s*:\s*\(['\"](https?://[^'\"]+)['\"].*?width\s*:\s*['\"](\d+)['\"]",
            seg,
            flags=re.S,
        )
        best_url = ""
        best_w = 0
        best_h = 0
        best_dur = 0
        for dur_s, fmt_id, h_s, raw_u, w_s in trans_entries:
            clean_u = _clean_media_url(raw_u)
            if not best_url or fmt_id == "10002":
                best_url = clean_u
                best_w = int(w_s or 0)
                best_h = int(h_s or 0)
                best_dur = max(0, int(dur_s or 0) // 1000)
                if fmt_id == "10002":
                    break
        if not best_url:
            fallback_u = re.search(r"url\s*:\s*\(?['\"](https?://mpvideo\.qpic\.cn/[^'\"]+)['\"]", seg)
            if fallback_u:
                best_url = _clean_media_url(fallback_u.group(1))

        meta_map[vid] = {
            "video_id": vid,
            "title": (title_m.group(1).strip() if title_m else "") or "内嵌视频",
            "poster": _clean_media_url(cover_m.group(1)) if cover_m else "",
            "mp4_url": best_url,
            "width": best_w,
            "height": best_h,
            "duration_sec": best_dur,
        }
    return meta_map


# --------------------------------------------------------------- Public Parser


def fetch_wechat_article_url(url: str) -> dict[str, str]:
    """Fetch a public mp.weixin.qq.com/s/... article page and extract title, publish_date, and js_content HTML."""

    clean_url = (url or "").strip()
    if not re.match(r"^https?://mp\.weixin\.qq\.com/s\b", clean_url, re.I):
        raise ValueError("仅支持以 https://mp.weixin.qq.com/s 开头的微信公众号文章链接")

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "zh-CN,zh;q=0.9",
    }
    req = urllib.request.Request(clean_url, headers=headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        page_html = resp.read().decode("utf-8", errors="replace")

    from bs4 import BeautifulSoup
    from datetime import datetime, timezone, timedelta

    soup = BeautifulSoup(page_html, "html.parser")
    jc = soup.find(id="js_content")
    h1 = soup.find(id="activity-name")
    m_title = re.search(r"var\s+msg_title\s*=\s*['\"]([^'\"]+)['\"]", page_html)
    title = (
        h1.get_text(" ", strip=True)
        if h1 and h1.get_text(strip=True)
        else (m_title.group(1).strip() if m_title else "")
    )
    if "环境异常" in page_html or jc is None:
        raise ValueError("微信页面触发访问验证或无法读取正文，请改为在微信/浏览器全选正文后直接粘贴到输入框。")

    publish_date = "2026-12-05"
    ct_m = re.search(r"var\s+ct\s*=\s*['\"]?(\d{10})['\"]?", page_html)
    if ct_m:
        tz = timezone(timedelta(hours=8))
        publish_date = datetime.fromtimestamp(int(ct_m.group(1)), tz=tz).strftime("%Y-%m-%d")

    return {
        "title": title,
        "publish_date": publish_date,
        "content_html": jc.decode_contents(),
        "source_url": clean_url,
        "videos_meta": _extract_wechat_videos_meta(page_html),
    }


def parse_xiumi_or_wechat_html(
    raw_html: str,
    *,
    images_out_dir: str | Path | None = None,
    videos_out_dir: str | Path | None = None,
    download_remote_images: bool = False,
    title_override: str = "",
    publish_date_override: str = "",
    videos_meta: dict[str, dict[str, Any]] | None = None,
    asset_url_prefix: str = "",
) -> VerifiedArticleTree:
    """De-shell Xiumi/WeChat/Webpage HTML cleanly without altering author wording or image order."""

    lowered = raw_html.lower()
    if "powered-by=\"xiumi.us\"" in lowered or "xiumi.us" in lowered:
        source_kind = "xiumi_html"
    elif "mmbiz.qpic.cn" in lowered or "rich_media_content" in lowered:
        source_kind = "wechat_html"
    else:
        source_kind = "webpage_html"

    parser = _VerifiedHTMLParser()
    parser.feed(raw_html)
    parser.close()

    tokens = parser.tokens
    out_dir = Path(images_out_dir) if images_out_dir else None

    title = title_override.strip()
    lead_summary = ""
    publish_date = publish_date_override.strip() or "2026-12-05"
    sections: list[VerifiedSection] = []
    tables: list[ExtractedTable] = []
    images: list[VerifiedImageRef] = []
    references: list[str] = []
    stripped_boilerplate: list[str] = []
    disclaimer_parts: list[str] = []

    def _ensure_section(default_heading: str = "正文详情") -> VerifiedSection:
        if not sections:
            sections.append(VerifiedSection(section_id="sec_01", heading=default_heading))
        return sections[-1]

    tbl_counter = 0
    img_counter = 0
    vid_counter = 0
    seen_img_srcs: set[str] = set()
    v_meta_lookup = videos_meta or {}
    in_references = False

    prefetched_images: dict[str, bytes | None] = {}
    if download_remote_images and out_dir is not None:
        cand_urls: list[str] = []
        for tk_kind, tk_val in tokens:
            if tk_kind != "image" or not isinstance(tk_val, dict):
                continue
            c_src = str(tk_val.get("src") or "").strip()
            c_parsed = urlparse(c_src)
            if c_parsed.scheme not in ("http", "https"):
                continue
            c_low = c_src.lower()
            c_alt = str(tk_val.get("alt") or "").strip()
            if any(h in c_parsed.netloc.lower() for h in _DECORATIVE_IMAGE_HOSTS):
                continue
            if any(k in c_low for k in _SKIP_IMAGE_KEYWORDS):
                continue
            if (".gif" in c_parsed.path.lower() or "wx_fmt=gif" in c_low) and len(c_alt) < 6:
                continue
            c_ratio = float(tk_val.get("ratio") or 0.0)
            if c_ratio > 0 and (c_ratio < 0.28 or c_ratio > 3.5):
                continue
            cw, ch = int(tk_val.get("width") or 0), int(tk_val.get("height") or 0)
            if cw > 0 and ch > 0 and (cw < 150 or ch < 80 or (cw / ch) > 3.5 or (ch / cw) > 3.5):
                continue
            cand_urls.append(c_src)
        if len(cand_urls) > 1:
            prefetched_images = _prefetch_remote_images(cand_urls, max_workers=6)

    i = 0
    while i < len(tokens):
        kind, val = tokens[i]
        cur_idx = i
        i += 1

        if kind == "h1":
            in_references = False
            if not title:
                title = str(val).strip()
            else:
                sections.append(VerifiedSection(section_id=f"sec_{len(sections) + 1:02d}", heading=str(val).strip()))
            continue

        if kind == "h2":
            heading = str(val).strip()
            if _REF_HEADING_RE.match(heading):
                in_references = True
                continue
            in_references = False
            if _is_boilerplate_text(heading):
                stripped_boilerplate.append(heading)
                continue
            if heading in ("专业提示与免责声明", "医学信息说明"):
                continue
            if (
                sections
                and not sections[-1].paragraphs
                and not sections[-1].bullets
                and not sections[-1].ordered_list
                and not sections[-1].images
                and not sections[-1].ordered_blocks
                and sections[-1].heading == "正文详情"
            ):
                sections[-1].heading = heading
            else:
                sections.append(VerifiedSection(section_id=f"sec_{len(sections) + 1:02d}", heading=heading))
            continue

        if kind == "h3":
            sub_h = str(val).strip()
            if _REF_HEADING_RE.match(sub_h):
                in_references = True
                continue
            sec = _ensure_section()
            sec.subheadings.append(sub_h)
            _append_ordered_item(sec, {"type": "h3", "text": sub_h})
            continue

        if kind == "divider":
            if sections and sections[-1].ordered_blocks:
                _append_ordered_item(sections[-1], {"type": "divider"})
            continue

        if kind == "video":
            vid_counter += 1
            sec = _ensure_section("图文视频")
            mpvid = str(val.get("mpvid") or "").strip()
            meta = v_meta_lookup.get(mpvid, {}) if mpvid else {}
            v_title = str(meta.get("title") or val.get("title") or "原文内嵌视频").strip()
            if v_title in ("原文内嵌视频", "内嵌视频", "") and meta.get("title"):
                v_title = str(meta["title"]).strip()
            mp4_direct = str(meta.get("mp4_url") or "").strip()
            v_url = mp4_direct or str(val.get("url") or "").strip()
            v_poster = _clean_media_url(str(meta.get("poster") or val.get("poster") or ""))
            p_path, p_url, m_path, m_url = _resolve_video_assets(
                vid_idx=vid_counter,
                poster_url=v_poster,
                mp4_url=mp4_direct,
                videos_out_dir=videos_out_dir,
                download_remote=download_remote_images,
                asset_url_prefix=asset_url_prefix,
            )
            dur_sec = int(meta.get("duration_sec") or 0)
            vw = int(meta.get("width") or 0)
            vh = int(meta.get("height") or 0)
            vref = VerifiedVideoRef(
                video_id=f"vid_{vid_counter:02d}",
                title=v_title,
                poster_src=v_poster,
                source_url=v_url,
                section_id=sec.section_id,
                local_path=m_path,
                local_url=m_url,
                poster_local_path=p_path,
                poster_local_url=p_url,
                duration_sec=dur_sec,
                width=vw,
                height=vh,
            )
            sec.videos.append(vref)
            _append_ordered_item(
                sec,
                {
                    "type": "video",
                    "video_id": vref.video_id,
                    "title": v_title,
                    "url": v_url,
                    "poster": v_poster,
                    "local_url": m_url,
                    "poster_local_url": p_url,
                    "duration_sec": dur_sec,
                },
            )
            continue

        if kind == "table":
            in_references = False
            rows: list[list[str]] = val
            if rows:
                tbl_counter += 1
                tid = f"tbl_{tbl_counter:02d}"
                headers = rows[0]
                body_rows = rows[1:] if len(rows) > 1 else []
                tables.append(
                    ExtractedTable(
                        table_id=tid,
                        headers=headers,
                        rows=body_rows,
                        markdown=table_to_markdown(headers, body_rows),
                        near_paragraph_index=max(0, sum(len(s.paragraphs) for s in sections) - 1),
                    )
                )
                sec = _ensure_section("核心对比与数据")
                sec.table_ref = tid
                _append_ordered_item(sec, {"type": "table", "table_id": tid})
            continue

        if kind == "image":
            src = str(val["src"]).strip()
            src_lower = src.lower()
            parsed_src = urlparse(src)
            alt_txt = str(val.get("alt") or "").strip()

            # Layer 1: Skip known decorative hosts (mmecoa.qpic.cn borders/backgrounds), GIF stickers & decorative keywords
            if any(h in parsed_src.netloc.lower() for h in _DECORATIVE_IMAGE_HOSTS):
                stripped_boilerplate.append(f"[装饰素材] {src[:60]}")
                continue
            if any(k in src_lower for k in _SKIP_IMAGE_KEYWORDS):
                stripped_boilerplate.append(f"[装饰图] {src[:60]}")
                continue
            if (".gif" in parsed_src.path.lower() or "wx_fmt=gif" in src_lower) and len(alt_txt) < 6:
                stripped_boilerplate.append(f"[GIF装饰动图] {src[:60]}")
                continue

            # Layer 2: Skip extreme aspect-ratio banners / dividers (e.g. calligraphy header data-ratio=0.172)
            raw_ratio = float(val.get("ratio") or 0.0)
            if raw_ratio > 0 and (raw_ratio < 0.28 or raw_ratio > 3.5):
                stripped_boilerplate.append(f"[极端宽高比装饰图 ratio={raw_ratio:.2f}] {src[:60]}")
                continue

            w = int(val.get("width") or 0)
            h = int(val.get("height") or 0)
            if w > 0 and h > 0 and (w < 150 or h < 80):
                stripped_boilerplate.append(f"[小尺寸装饰图 {w}x{h}] {src[:60]}")
                continue
            if w > 0 and h > 0 and ((w / h) > 3.5 or (h / w) > 3.5):
                stripped_boilerplate.append(f"[细长横幅或分割线 {w}x{h}] {src[:60]}")
                continue

            # Layer 3: Deduplicate repeated image URLs within the same article
            dedup_key = src.split("#", 1)[0]
            if dedup_key in seen_img_srcs:
                stripped_boilerplate.append(f"[重复配图] {src[:60]}")
                continue
            seen_img_srcs.add(dedup_key)

            img_counter += 1
            local_path, fname, real_w, real_h, dl_failed = _resolve_image_file(
                src=src,
                idx=img_counter,
                out_dir=out_dir,
                download_remote=download_remote_images,
                prefetched_bytes=prefetched_images,
            )
            final_w = real_w or w
            final_h = real_h or h
            if final_w > 0 and final_h > 0 and (final_w < 150 or final_h < 80):
                if local_path:
                    Path(local_path).unlink(missing_ok=True)
                img_counter -= 1
                stripped_boilerplate.append(f"[下载后过小图标 {final_w}x{final_h}] {fname}")
                continue
            if final_w > 0 and final_h > 0 and ((final_w / final_h) > 3.5 or (final_h / final_w) > 3.5):
                if local_path:
                    Path(local_path).unlink(missing_ok=True)
                img_counter -= 1
                stripped_boilerplate.append(f"[下载后细长装饰图 {final_w}x{final_h}] {fname}")
                continue

            # Layer 4: Filter remote pastel/blank watercolor background textures (only for http/https without explicit alt)
            if (
                local_path
                and parsed_src.scheme in ("http", "https")
                and not alt_txt
                and _is_low_variance_decorative_image(local_path)
            ):
                Path(local_path).unlink(missing_ok=True)
                img_counter -= 1
                stripped_boilerplate.append(f"[纯色/低信息背景底纹] {fname}")
                continue

            # Strip trailing WeChat square QR code when adjacent to footer boilerplate/contact lines
            is_near_tail = cur_idx >= max(0, len(tokens) - 10)
            is_square_qr = final_w > 0 and final_h > 0 and 0.82 <= (final_w / final_h) <= 1.22 and final_w <= 500
            nearby_window = " ".join(
                str(tval)
                for tkind, tval in tokens[max(0, cur_idx - 2) : min(len(tokens), cur_idx + 4)]
                if isinstance(tval, str)
            )
            if is_near_tail and is_square_qr and any(cue in nearby_window for cue in _TAIL_QR_CUES):
                if local_path:
                    Path(local_path).unlink(missing_ok=True)
                img_counter -= 1
                stripped_boilerplate.append(f"[尾部二维码 {final_w}x{final_h}] {fname}")
                continue

            # Look ahead 1 token for adjacent caption (<figcaption> or short ▲/图： paragraph)
            caption = alt_txt
            if i < len(tokens):
                nxt_kind, nxt_val = tokens[i]
                if nxt_kind == "figcaption":
                    caption = re.sub(r"^[▲\s]+", "", str(nxt_val)).strip()
                    i += 1
                elif nxt_kind == "p":
                    nxt_txt = str(nxt_val).strip()
                    is_cap = len(nxt_txt) <= 42 and (
                        nxt_txt.startswith(("▲", "图：", "图:", "（图", "(图"))
                        or (not nxt_txt.endswith(("。", "！", "？")) and any(k in nxt_txt for k in ("致辞", "分享", "合影", "现场", "截图")))
                    )
                    if is_cap:
                        caption = re.sub(r"^[▲\s]+", "", nxt_txt).strip()
                        i += 1

            sec = _ensure_section("图文报道")
            img_url_val = f"{asset_url_prefix}/images/{Path(local_path).name}" if (asset_url_prefix and local_path) else ""
            img_ref = VerifiedImageRef(
                image_id=f"vimg_{img_counter:02d}",
                src=src,
                local_path=local_path,
                local_url=img_url_val,
                filename=fname,
                caption=caption,
                width=final_w,
                height=final_h,
                section_id=sec.section_id,
                download_failed=dl_failed,
            )
            sec.images.append(img_ref)
            images.append(img_ref)
            _append_ordered_item(sec, {"type": "image", "image_id": img_ref.image_id})
            continue

        txt = str(val).strip()
        if _is_boilerplate_text(txt):
            stripped_boilerplate.append(txt)
            continue
        if _is_disclaimer_text(txt):
            disclaimer_parts.append(txt)
            continue
        if _REF_HEADING_RE.match(txt):
            in_references = True
            continue
        if in_references:
            references.append(txt)
            continue
        # Extract date or lead summary line from webpage header metadata
        date_m = re.search(r"发布日期[:：]\s*(\d{4}-\d{2}-\d{2})", txt)
        if date_m:
            publish_date = date_m.group(1)
            continue
        if txt.startswith("导读：") or txt.startswith("导读｜"):
            lead_summary = re.sub(r"^导读[:：｜]\s*", "", txt).strip()
            continue
        if txt.startswith("官方专题档案"):
            continue
        if len(txt) <= 24 and ("卓蔚宝贝支持中心" in txt or "医疗信息档案" in txt):
            continue

        sec = _ensure_section()
        if kind == "callout":
            if sec.callout is None:
                sec.callout = txt
            _append_ordered_item(sec, {"type": "callout", "text": txt})
        elif kind == "quote":
            sec.quotes.append(txt)
            _append_ordered_item(sec, {"type": "quote", "text": txt})
        elif kind == "ol_li":
            sec.ordered_list.append(txt)
            _append_ordered_item(sec, {"type": "ordered_list", "items": [txt]})
        elif kind == "li":
            sec.bullets.append(txt)
            _append_ordered_item(sec, {"type": "bullets", "items": [txt]})
        else:
            sec.paragraphs.append(txt)
            _append_ordered_item(sec, {"type": "paragraph", "text": txt})

    # Drop empty placeholder sections
    sections = [
        s
        for s in sections
        if s.paragraphs or s.bullets or s.ordered_list or s.quotes or s.callout or s.images or s.videos or s.table_ref
    ]
    if not title and sections:
        title = sections[0].heading

    tree = VerifiedArticleTree(
        source_kind=source_kind,
        title=title or "卓蔚宝贝专题内容",
        publish_date=publish_date,
        lead_summary=lead_summary,
        sections=sections,
        tables=tables,
        images=images,
        references=references,
        disclaimer=" ".join(disclaimer_parts).strip(),
        stripped_boilerplate=stripped_boilerplate,
    )
    _finalize_section_ordered_blocks(tree)
    col, tpl, summary, tags = _guess_metadata_offline(tree)
    tree.collection = col
    tree.template_id = tpl
    tree.lead_summary = summary
    tree.content_tags = tags
    return tree


# ----------------------------------------- Markdown & DOCX Lossless Parsers


def _build_fact_tree_final(
    *,
    source_kind: str,
    title: str,
    publish_date: str,
    lead_summary: str,
    collection_override: str,
    template_override: str,
    tags_override: list[str],
    sections: list[VerifiedSection],
    tables: list[ExtractedTable],
    images: list[VerifiedImageRef],
    references: list[str],
    detected_input_mode: str,
    disclaimer: str = "",
    stripped_boilerplate: list[str] | None = None,
) -> VerifiedArticleTree:
    cleaned_sections = [
        s
        for s in sections
        if s.paragraphs or s.bullets or s.ordered_list or s.quotes or s.callout or s.images or s.videos or s.table_ref
    ]
    resolved_title = title.strip() or (cleaned_sections[0].heading if cleaned_sections else "卓蔚宝贝专题内容")
    tree = VerifiedArticleTree(
        source_kind=source_kind,
        title=resolved_title,
        publish_date=publish_date or "2026-12-05",
        lead_summary=lead_summary.strip(),
        sections=cleaned_sections,
        tables=tables,
        images=images,
        references=references,
        detected_input_mode=detected_input_mode,
        disclaimer=disclaimer.strip(),
        stripped_boilerplate=stripped_boilerplate or [],
    )
    _finalize_section_ordered_blocks(tree)
    col, tpl, summary, tags = _guess_metadata_offline(tree)
    tree.collection = collection_override or col
    tree.template_id = template_override if template_override in PRESET_TEMPLATES else tpl
    if not tree.lead_summary:
        tree.lead_summary = summary
    tree.content_tags = tags_override or tags
    return tree


def parse_markdown_to_verified_tree(
    raw_markdown: str,
    *,
    images_out_dir: str | Path | None = None,
    base_dir: str | Path | None = None,
    download_remote_images: bool = False,
) -> VerifiedArticleTree:
    """Losslessly parse Markdown (with optional YAML frontmatter, tables, images, callouts) into VerifiedArticleTree."""

    text = raw_markdown.replace("\r\n", "\n").lstrip("\ufeff")
    fm_meta: dict[str, Any] = {}
    if text.startswith("---\n"):
        end_idx = text.find("\n---\n", 4)
        if 0 < end_idx < 1500:
            fm_raw = text[4:end_idx]
            if ":" in fm_raw:
                for raw_ln in fm_raw.splitlines():
                    if ":" not in raw_ln:
                        continue
                    k, v = raw_ln.split(":", 1)
                    key = k.strip().lower()
                    val = v.strip().strip('"').strip("'")
                    if key == "tags" and val.startswith("[") and val.endswith("]"):
                        fm_meta["tags"] = [t.strip().strip('"').strip("'") for t in val[1:-1].split(",") if t.strip()]
                    else:
                        fm_meta[key] = val
                text = text[end_idx + 5 :]

    lines = text.splitlines()
    transcript_hits = sum(1 for ln in lines if _TRANSCRIPT_LINE_RE.match(ln.strip()))
    detected_mode = "transcript" if transcript_hits >= 3 else "confirmed"

    out_dir = Path(images_out_dir) if images_out_dir else None
    resolved_base = Path(base_dir) if base_dir else None

    title = str(fm_meta.get("title") or "").strip()
    publish_date = str(fm_meta.get("date") or fm_meta.get("publish_date") or "2026-12-05").strip()
    lead_summary = str(fm_meta.get("summary") or "").strip()
    collection_ov = str(fm_meta.get("collection") or "").strip()
    template_ov = str(fm_meta.get("template") or fm_meta.get("template_id") or "").strip()
    tags_ov = list(fm_meta.get("tags") or []) if isinstance(fm_meta.get("tags"), list) else []

    sections: list[VerifiedSection] = []
    tables: list[ExtractedTable] = []
    images: list[VerifiedImageRef] = []
    references: list[str] = []
    stripped_boilerplate: list[str] = []

    def _ensure_section(default_heading: str = "正文详情") -> VerifiedSection:
        if not sections:
            sections.append(VerifiedSection(section_id="sec_01", heading=default_heading))
        return sections[-1]

    tbl_counter = 0
    img_counter = 0
    in_references = False
    para_buf: list[str] = []

    def _flush_para() -> None:
        if not para_buf:
            return
        body = "\n".join(para_buf).strip()
        para_buf.clear()
        if not body:
            return
        if in_references:
            references.append(re.sub(r"^(?:[-*•]|\d+[.)])\s+", "", body).strip())
            return
        sec = _ensure_section()
        sec.paragraphs.append(body)
        _append_ordered_item(sec, {"type": "paragraph", "text": body})

    prefetched_md_images: dict[str, bytes | None] = {}
    if download_remote_images and out_dir is not None:
        md_urls: list[str] = []
        for raw_ln in lines:
            m_cand = re.match(r"^!\[[^\]]*\]\(([^)]+)\)\s*$", raw_ln.strip())
            if m_cand:
                u = m_cand.group(1).strip().split()[0]
                if u.startswith(("http://", "https://")):
                    md_urls.append(u)
        if len(md_urls) > 1:
            prefetched_md_images = _prefetch_remote_images(md_urls, max_workers=6)

    i = 0
    n = len(lines)
    while i < n:
        raw_ln = lines[i]
        stripped = raw_ln.strip()

        # Skip fenced code markers cleanly
        if stripped.startswith("```"):
            _flush_para()
            i += 1
            code_lines: list[str] = []
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            i += 1
            if code_lines:
                sec = _ensure_section()
                code_txt = "\n".join(code_lines).strip()
                sec.paragraphs.append(code_txt)
                _append_ordered_item(sec, {"type": "paragraph", "text": code_txt})
            continue

        if not stripped:
            _flush_para()
            i += 1
            continue

        # Truncate internal review-reminder section
        if re.match(r"^##\s+(?:待核实与发布提醒|待核实与注意事项)\s*$", stripped):
            _flush_para()
            stripped_boilerplate.append("已剥离内部【待核实与发布提醒】审稿区")
            break

        # Divider (peek ahead: if next section is internal reminder, skip divider too)
        if re.match(r"^(?:---+|\*\*\*+)\s*$", stripped):
            _flush_para()
            j = i + 1
            while j < n and not lines[j].strip():
                j += 1
            if j < n and re.match(r"^##\s+(?:待核实与发布提醒|待核实与注意事项)\s*$", lines[j].strip()):
                stripped_boilerplate.append("已剥离内部【待核实与发布提醒】审稿区")
                break
            if sections and sections[-1].ordered_blocks:
                _append_ordered_item(sections[-1], {"type": "divider"})
            i += 1
            continue

        # H1
        m_h1 = re.match(r"^#\s+(.+)$", stripped)
        if m_h1:
            _flush_para()
            in_references = False
            h1_txt = m_h1.group(1).strip()
            if not title:
                title = h1_txt
            else:
                sections.append(VerifiedSection(section_id=f"sec_{len(sections) + 1:02d}", heading=h1_txt))
            i += 1
            continue

        # H2
        m_h2 = re.match(r"^##\s+(.+)$", stripped)
        if m_h2:
            _flush_para()
            h2_txt = m_h2.group(1).strip()
            if _REF_HEADING_RE.match(h2_txt):
                in_references = True
                i += 1
                continue
            in_references = False
            if (
                sections
                and not sections[-1].paragraphs
                and not sections[-1].bullets
                and not sections[-1].ordered_list
                and not sections[-1].images
                and not sections[-1].ordered_blocks
                and sections[-1].heading == "正文详情"
            ):
                sections[-1].heading = h2_txt
            else:
                sections.append(VerifiedSection(section_id=f"sec_{len(sections) + 1:02d}", heading=h2_txt))
            i += 1
            continue

        # H3+
        m_h3 = re.match(r"^#{3,4}\s+(.+)$", stripped)
        if m_h3:
            _flush_para()
            h3_txt = m_h3.group(1).strip()
            if _REF_HEADING_RE.match(h3_txt):
                in_references = True
                i += 1
                continue
            sec = _ensure_section()
            sec.subheadings.append(h3_txt)
            _append_ordered_item(sec, {"type": "h3", "text": h3_txt})
            i += 1
            continue

        # Markdown Table
        if stripped.startswith("|") and i + 1 < n and re.match(r"^\|[\s:\-|]+\|?$", lines[i + 1].strip()):
            _flush_para()
            in_references = False
            tbl_lines: list[str] = []
            while i < n and lines[i].strip().startswith("|"):
                tbl_lines.append(lines[i].strip())
                i += 1
            parsed_rows: list[list[str]] = []
            for r_idx, tln in enumerate(tbl_lines):
                if r_idx == 1:
                    continue
                cells = [c.strip() for c in tln.strip("|").split("|")]
                parsed_rows.append(cells)
            if parsed_rows:
                tbl_counter += 1
                tid = f"tbl_{tbl_counter:02d}"
                headers = parsed_rows[0]
                body_rows = parsed_rows[1:] if len(parsed_rows) > 1 else []
                tables.append(
                    ExtractedTable(
                        table_id=tid,
                        headers=headers,
                        rows=body_rows,
                        markdown=table_to_markdown(headers, body_rows),
                        near_paragraph_index=max(0, sum(len(s.paragraphs) for s in sections) - 1),
                    )
                )
                sec = _ensure_section("核心对比与数据")
                sec.table_ref = tid
                _append_ordered_item(sec, {"type": "table", "table_id": tid})
            continue

        # Image line ![caption](src)
        m_img = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)\s*$", stripped)
        if m_img:
            _flush_para()
            in_references = False
            raw_cap = m_img.group(1).strip()
            raw_src = m_img.group(2).strip().split()[0]
            i += 1
            # Optional italicized caption line right after image
            if i < n and re.match(r"^\*([^*\n]+)\*\s*$", lines[i].strip()):
                cap_line = re.match(r"^\*([^*\n]+)\*\s*$", lines[i].strip()).group(1).strip()  # type: ignore[union-attr]
                if not raw_cap:
                    raw_cap = cap_line
                i += 1
            img_counter += 1
            local_path, fname, rw, rh, dl_failed = _resolve_image_file(
                src=raw_src,
                idx=img_counter,
                out_dir=out_dir,
                download_remote=download_remote_images,
                base_dir=resolved_base,
                prefetched_bytes=prefetched_md_images,
            )
            sec = _ensure_section("图文内容")
            img_ref = VerifiedImageRef(
                image_id=f"vimg_{img_counter:02d}",
                src=raw_src,
                local_path=local_path,
                filename=fname,
                caption=raw_cap or sec.heading,
                width=rw,
                height=rh,
                section_id=sec.section_id,
                download_failed=dl_failed,
            )
            sec.images.append(img_ref)
            images.append(img_ref)
            _append_ordered_item(sec, {"type": "image", "image_id": img_ref.image_id})
            continue

        # Blockquote / Callout (> ...)
        if stripped.startswith(">"):
            _flush_para()
            q_parts: list[str] = []
            while i < n and lines[i].strip().startswith(">"):
                q_parts.append(re.sub(r"^>\s?", "", lines[i].strip()))
                i += 1
            q_text = "\n".join(q_parts).strip()
            q_plain_prefix = re.sub(r"^\*\*([^*]+)\*\*[:：]\s*", r"\1：", q_text)
            if re.match(r"^导读[:：]", q_plain_prefix) and not lead_summary:
                lead_summary = re.sub(r"^导读[:：]\s*", "", q_plain_prefix).strip()
            elif _CALLOUT_PREFIX_RE.match(q_plain_prefix):
                clean_callout = _CALLOUT_PREFIX_RE.sub("", q_plain_prefix).strip()
                sec = _ensure_section()
                if sec.callout is None:
                    sec.callout = clean_callout
                _append_ordered_item(sec, {"type": "callout", "text": clean_callout})
            else:
                sec = _ensure_section()
                sec.quotes.append(q_text)
                _append_ordered_item(sec, {"type": "quote", "text": q_text})
            continue

        # Unordered list
        m_ul = re.match(r"^[-*•]\s+(.+)$", stripped)
        if m_ul:
            _flush_para()
            item_txt = m_ul.group(1).strip()
            if in_references:
                references.append(item_txt)
            else:
                sec = _ensure_section()
                sec.bullets.append(item_txt)
                _append_ordered_item(sec, {"type": "bullets", "items": [item_txt]})
            i += 1
            continue

        # Ordered list
        m_ol = re.match(r"^(\d+)[.)、]\s+(.+)$", stripped)
        if m_ol:
            _flush_para()
            item_txt = m_ol.group(2).strip()
            if in_references:
                references.append(item_txt)
            else:
                sec = _ensure_section()
                sec.ordered_list.append(item_txt)
                _append_ordered_item(sec, {"type": "ordered_list", "items": [item_txt]})
            i += 1
            continue

        para_buf.append(stripped)
        i += 1

    _flush_para()

    return _build_fact_tree_final(
        source_kind="markdown",
        title=title,
        publish_date=publish_date,
        lead_summary=lead_summary,
        collection_override=collection_ov,
        template_override=template_ov,
        tags_override=tags_ov,
        sections=sections,
        tables=tables,
        images=images,
        references=references,
        detected_input_mode=detected_mode,
        disclaimer="",
        stripped_boilerplate=stripped_boilerplate,
    )


def _is_docx_bold_heading(para: Paragraph, text: str) -> bool:
    if not (2 <= len(text) <= 32) or text.endswith(("。", "！", "？")):
        return False
    runs = [r for r in para.runs if r.text.strip()]
    return bool(runs) and all(bool(r.bold) for r in runs)


def parse_docx_to_verified_tree(
    docx_path: str | Path,
    *,
    images_out_dir: str | Path | None = None,
) -> VerifiedArticleTree:
    """Losslessly parse a .docx file (preserving headings, lists, quotes, tables, embedded images & captions) into VerifiedArticleTree."""

    src = Path(docx_path)
    out_dir = Path(images_out_dir) if images_out_dir else None
    if out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)

    doc = Document(str(src))
    title = ""
    lead_summary = ""
    sections: list[VerifiedSection] = []
    tables: list[ExtractedTable] = []
    images: list[VerifiedImageRef] = []
    references: list[str] = []
    stripped_boilerplate: list[str] = []

    def _ensure_section(default_heading: str = "正文详情") -> VerifiedSection:
        if not sections:
            sections.append(VerifiedSection(section_id="sec_01", heading=default_heading))
        return sections[-1]

    tbl_counter = 0
    img_counter = 0
    in_references = False
    transcript_hits = 0
    last_image_ref: VerifiedImageRef | None = None
    seen_first_block = False

    for child in doc.element.body.iterchildren():
        if isinstance(child, CT_P):
            para = Paragraph(child, doc)
            text = para.text.strip()
            style_name = (para.style.name if para.style else "") or ""
            style_lower = style_name.lower()

            rids: list[str] = []
            for blip in child.iter(_BLIP_NS):
                rid = blip.attrib.get(_REL_ATTR)
                if rid:
                    rids.append(rid)

            if text:
                if _TRANSCRIPT_LINE_RE.match(text):
                    transcript_hits += 1

                # Bind adjacent caption paragraph right after an embedded image
                is_caption_para = last_image_ref is not None and (
                    len(text) <= 42
                    and (
                        text.startswith(("▲", "图：", "图:", "（图", "(图"))
                        or (
                            not text.endswith(("。", "！", "？"))
                            and any(k in text for k in ("致辞", "分享", "合影", "现场", "截图", "图片"))
                        )
                    )
                )
                if is_caption_para and last_image_ref is not None:
                    last_image_ref.caption = re.sub(r"^[▲\s]+", "", text).strip()
                    last_image_ref = None
                    continue

                last_image_ref = None

                if style_lower == "title" or (
                    not title
                    and not seen_first_block
                    and (style_lower == "heading 1" or (len(text) <= 45 and not text.endswith(("。", "！", "？"))))
                ):
                    title = text
                    seen_first_block = True
                elif style_lower in ("heading 1", "heading 2") or _is_docx_bold_heading(para, text):
                    seen_first_block = True
                    if _REF_HEADING_RE.match(text):
                        in_references = True
                    else:
                        in_references = False
                        if (
                            sections
                            and not sections[-1].paragraphs
                            and not sections[-1].bullets
                            and not sections[-1].ordered_list
                            and not sections[-1].images
                            and not sections[-1].ordered_blocks
                            and sections[-1].heading == "正文详情"
                        ):
                            sections[-1].heading = text
                        else:
                            sections.append(
                                VerifiedSection(section_id=f"sec_{len(sections) + 1:02d}", heading=text)
                            )
                elif style_lower in ("heading 3", "heading 4"):
                    seen_first_block = True
                    if _REF_HEADING_RE.match(text):
                        in_references = True
                    else:
                        sec = _ensure_section()
                        sec.subheadings.append(text)
                        _append_ordered_item(sec, {"type": "h3", "text": text})
                elif _REF_HEADING_RE.match(text):
                    in_references = True
                    seen_first_block = True
                elif in_references:
                    references.append(re.sub(r"^(?:[-*•]|\d+[.)、])\s+", "", text).strip())
                elif "list bullet" in style_lower or text.startswith(("• ", "- ")):
                    seen_first_block = True
                    item = re.sub(r"^[•▪\-]\s*", "", text).strip()
                    sec = _ensure_section()
                    sec.bullets.append(item)
                    _append_ordered_item(sec, {"type": "bullets", "items": [item]})
                elif "list number" in style_lower or re.match(r"^\d+[.)、]\s+", text):
                    seen_first_block = True
                    item = re.sub(r"^\d+[.)、]\s*", "", text).strip()
                    sec = _ensure_section()
                    sec.ordered_list.append(item)
                    _append_ordered_item(sec, {"type": "ordered_list", "items": [item]})
                elif "quote" in style_lower:
                    seen_first_block = True
                    sec = _ensure_section()
                    sec.quotes.append(text)
                    _append_ordered_item(sec, {"type": "quote", "text": text})
                elif text.startswith(("导读：", "导读｜")) and not lead_summary:
                    seen_first_block = True
                    lead_summary = re.sub(r"^导读[:：｜]\s*", "", text).strip()
                elif _CALLOUT_PREFIX_RE.match(text):
                    seen_first_block = True
                    clean_c = _CALLOUT_PREFIX_RE.sub("", text).strip()
                    sec = _ensure_section()
                    if sec.callout is None:
                        sec.callout = clean_c
                    _append_ordered_item(sec, {"type": "callout", "text": clean_c})
                else:
                    seen_first_block = True
                    sec = _ensure_section()
                    sec.paragraphs.append(text)
                    _append_ordered_item(sec, {"type": "paragraph", "text": text})

            for rid in rids:
                part = doc.part.related_parts.get(rid)
                if part is None:
                    continue
                img_counter += 1
                ext = Path(str(part.partname)).suffix or ".png"
                filename = f"docx_img_{img_counter:02d}{ext}"
                local_path = ""
                w, h = 0, 0
                if out_dir:
                    dest = out_dir / filename
                    dest.write_bytes(part.blob)
                    w, h = read_image_dimensions(dest)
                    if w > 0 and h > 0 and (w < 80 or h < 80):
                        dest.unlink(missing_ok=True)
                        img_counter -= 1
                        stripped_boilerplate.append(f"[DOCX 小图标 {w}x{h}] {filename}")
                        continue
                    local_path = str(dest)
                sec = _ensure_section("图文内容")
                img_ref = VerifiedImageRef(
                    image_id=f"vimg_{img_counter:02d}",
                    src=local_path or filename,
                    local_path=local_path,
                    filename=filename,
                    caption=text[:40] if (text and not _is_docx_bold_heading(para, text)) else sec.heading,
                    width=w,
                    height=h,
                    section_id=sec.section_id,
                )
                sec.images.append(img_ref)
                images.append(img_ref)
                _append_ordered_item(sec, {"type": "image", "image_id": img_ref.image_id})
                last_image_ref = img_ref

        elif isinstance(child, CT_Tbl):
            last_image_ref = None
            tbl = Table(child, doc)
            parsed_rows = [[" ".join(cell.text.split()) for cell in row.cells] for row in tbl.rows]
            if parsed_rows:
                tbl_counter += 1
                tid = f"tbl_{tbl_counter:02d}"
                headers = parsed_rows[0]
                body_rows = parsed_rows[1:] if len(parsed_rows) > 1 else []
                tables.append(
                    ExtractedTable(
                        table_id=tid,
                        headers=headers,
                        rows=body_rows,
                        markdown=table_to_markdown(headers, body_rows),
                        near_paragraph_index=max(0, sum(len(s.paragraphs) for s in sections) - 1),
                    )
                )
                sec = _ensure_section("核心对比与数据")
                sec.table_ref = tid
                _append_ordered_item(sec, {"type": "table", "table_id": tid})

    detected_mode = "transcript" if transcript_hits >= 3 else "confirmed"
    return _build_fact_tree_final(
        source_kind="docx",
        title=title or src.stem,
        publish_date="2026-12-05",
        lead_summary=lead_summary,
        collection_override="",
        template_override="",
        tags_override=[],
        sections=sections,
        tables=tables,
        images=images,
        references=references,
        detected_input_mode=detected_mode,
        disclaimer="",
        stripped_boilerplate=stripped_boilerplate,
    )


# ----------------------------------------- Path 2A: 3 Formats -> Webpage


def _fill_metadata_live(tree: VerifiedArticleTree) -> dict[str, Any] | None:
    """Lightweight metadata-only LLM call (never touches body wording)."""

    offline_locked = os.getenv("ZHUOWEI_OFFLINE_ONLY", "").lower() in ("1", "true", "yes")
    api_key, base_url, model = _resolve_live_credentials()
    if offline_locked or not api_key:
        return None
    try:
        from openai import OpenAI

        client = OpenAI(api_key=api_key, base_url=base_url or None, timeout=60.0)
        excerpt = "\n".join(
            [f"标题：{tree.title}"]
            + [f"小节：{s.heading} | " + " ".join(s.paragraphs[:1])[:120] for s in tree.sections[:6]]
        )
        prompt = (
            "你是公益官网档案编辑。以下文章已是审定成品，严禁改写正文，仅为其补充官网归档元数据，严格返回JSON：\n"
            '{"collection": "患者关爱|前沿进展|活动回顾|照护科普", '
            '"template_id": "interview_journal|medical_briefing|event_report|care_handbook", '
            '"content_tags": ["标签1", "标签2", "标签3"], '
            '"lead_summary": "60~90字客观导读"}'
        )
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "system", "content": prompt}, {"role": "user", "content": excerpt}],
            temperature=0.2,
        )
        return _extract_json_object(resp.choices[0].message.content or "")
    except Exception:
        return None


def generate_article_lead_summary(tree: VerifiedArticleTree, *, live: bool = True) -> str:
    """Generate a concise 55~85 char editorial lead summary using the few-shot prompt, or clean sentence-boundary fallback."""

    all_paras = [p.strip() for s in tree.sections for p in s.paragraphs if len(p.strip()) >= 15]
    if not all_paras:
        return tree.lead_summary or tree.title

    offline_locked = os.getenv("ZHUOWEI_OFFLINE_ONLY", "").lower() in ("1", "true", "yes")
    api_key, base_url, model = _resolve_live_credentials()
    if live and not offline_locked and api_key:
        try:
            from openai import OpenAI

            client = OpenAI(api_key=api_key, base_url=base_url or None, timeout=20.0, max_retries=0)
            sampled_parts: list[str] = []
            total = 0
            for sec in tree.sections:
                chunk = f"[{sec.heading}] " + " ".join(sec.paragraphs[:3])
                chunk = chunk.strip()
                if not chunk:
                    continue
                sampled_parts.append(chunk[:420])
                total += min(len(chunk), 420)
                if total >= 1800:
                    break
            user_msg = f"原文标题：{tree.title}\n发布日期：{tree.publish_date}\n正文内容节选：\n" + "\n".join(sampled_parts)
            kwargs: dict[str, Any] = {
                "model": model,
                "messages": [
                    {"role": "system", "content": LEAD_SUMMARY_PROMPT},
                    {"role": "user", "content": user_msg},
                ],
                "temperature": 0.3,
                "max_tokens": 220,
            }
            if os.getenv("ZHUOWEI_DISABLE_THINKING", "1").strip().lower() not in ("0", "false", "no", "off"):
                kwargs["extra_body"] = {"thinking": {"type": "disabled"}}
            try:
                resp = client.chat.completions.create(**kwargs)
            except Exception:
                kwargs.pop("extra_body", None)
                resp = client.chat.completions.create(**kwargs)
            raw = (resp.choices[0].message.content or "").strip()
            raw = re.sub(r"^(?:导读[:：｜]\s*|[\"「『])", "", raw).strip().rstrip("」』\"")
            raw = raw.replace("**", "").strip()
            if 28 <= len(raw) <= 130:
                return raw
        except Exception:
            pass

    return _sentence_boundary_summary(all_paras, tree.title)


def convert_tree_to_webpage(
    tree: VerifiedArticleTree,
    *,
    live: bool = False,
    template_override: str | None = None,
    image_src_resolver_override: dict[str, str] | None = None,
) -> tuple[VerifiedArticleTree, WebArticleResult, str]:
    """Compile any VerifiedArticleTree (xiumi_html / markdown / docx) into responsive HTML5 Webpage."""

    mode_label = "verified_lossless_migration"
    if live:
        lead = generate_article_lead_summary(tree, live=True)
        if lead:
            tree.lead_summary = lead
            mode_label = "verified_live_metadata"
        elif template_override != "official_plain":
            meta = _fill_metadata_live(tree)
            if meta:
                if meta.get("collection"):
                    tree.collection = str(meta["collection"])
                if meta.get("template_id") in PRESET_TEMPLATES:
                    tree.template_id = str(meta["template_id"])
                if isinstance(meta.get("content_tags"), list) and meta["content_tags"]:
                    tree.content_tags = [str(t) for t in meta["content_tags"][:5] if t]
                if meta.get("lead_summary"):
                    tree.lead_summary = str(meta["lead_summary"])
                mode_label = "verified_live_metadata"

    web_sections: list[WebSection] = []
    matches: list[SectionImageMatch] = []
    clarity_reports: list[ImageClarityReport] = []
    resolver: dict[str, str] = {}

    for sec in tree.sections:
        web_sections.append(
            WebSection(
                section_id=sec.section_id,
                heading=sec.heading,
                subheadings=sec.subheadings,
                paragraphs=sec.paragraphs,
                bullets=sec.bullets,
                callout=sec.callout,
                quote=sec.quotes[0] if sec.quotes else None,
                table_ref=sec.table_ref,
                photo_cue=PhotoCue(wanted_scene="none", keywords=[], purpose="已保留原文审定配图位置"),
                ordered_blocks=sec.ordered_blocks,
            )
        )
        for im in sec.images:
            src_resolved = (image_src_resolver_override or {}).get(im.image_id) or im.local_url or im.local_path or im.src
            resolver[im.image_id] = src_resolved
            clarity_reports.append(
                ImageClarityReport(
                    image_id=im.image_id,
                    filename=im.filename,
                    width=im.width,
                    height=im.height,
                    sharpness_score=10.0,
                    passed=True,
                    reason="原稿配图，保真迁移保留",
                )
            )
            matches.append(
                SectionImageMatch(
                    image_id=im.image_id,
                    filename=im.filename,
                    file_path=im.local_path or im.src,
                    section_id=sec.section_id,
                    section_heading=sec.heading,
                    scene_type="verified_original",
                    caption=im.caption,
                    match_reason="保留原作者图文对应位置",
                    match_score=1.0,
                    needs_name_confirm=False,
                )
            )

    fact_sheet = FactSheet(
        detected_genre="event_recap",
        template_id=tree.template_id,
        content_tags=tree.content_tags,
        title_candidates=[tree.title],
        publish_date=tree.publish_date,
        disclaimer_needed=bool(tree.disclaimer),
    )
    total_chars = sum(len(p) for s in web_sections for p in s.paragraphs)
    article = WebArticleResult(
        title=tree.title,
        collection=tree.collection,
        template_id=_route_template_id(fact_sheet),
        content_tags=tree.content_tags,
        publish_date=tree.publish_date,
        reading_minutes=max(1, round(total_chars / 350)),
        lead_summary=tree.lead_summary,
        sections=web_sections,
        tables=tree.tables,
        references=tree.references,
        source_format=tree.source_kind,
        disclaimer=tree.disclaimer,
        fact_sheet=fact_sheet,
        clarity_reports=clarity_reports,
        image_matches=matches,
        unused_images=[],
        skills_used=["three_format_lossless_converter", "05-webpage-design-spec"],
        mode=mode_label,
    )
    html_out = render_website_article_html(
        article,
        image_src_resolver=resolver,
        template_override=template_override,
    )
    return tree, article, html_out


def convert_verified_html_to_webpage(
    raw_html: str,
    *,
    images_out_dir: str | Path,
    live: bool = False,
    download_remote_images: bool = False,
    template_override: str | None = None,
) -> tuple[VerifiedArticleTree, WebArticleResult, str]:
    """Path 2A: Convert verified Xiumi/WeChat/Web HTML into responsive Webpage without rewriting prose."""

    tree = parse_xiumi_or_wechat_html(
        raw_html,
        images_out_dir=images_out_dir,
        download_remote_images=download_remote_images,
    )
    return convert_tree_to_webpage(
        tree,
        live=live,
        template_override=template_override,
    )


def convert_source_to_webpage(
    *,
    source_format: str,
    images_out_dir: str | Path,
    videos_out_dir: str | Path | None = None,
    asset_url_prefix: str = "",
    raw_html: str = "",
    raw_markdown: str = "",
    docx_path: str | Path | None = None,
    wechat_url: str = "",
    base_dir: str | Path | None = None,
    download_remote_images: bool = True,
    template_override: str | None = None,
    live: bool = False,
) -> tuple[VerifiedArticleTree, WebArticleResult, str]:
    """Unified lossless webpage converter supporting `wechat_url`, `xiumi_html`, `markdown`, and `docx`."""

    fmt = source_format.strip().lower()
    if fmt == "wechat_url":
        if not wechat_url.strip():
            raise ValueError("Missing url for source_format='wechat_url'")
        fetched = fetch_wechat_article_url(wechat_url)
        tree = parse_xiumi_or_wechat_html(
            fetched["content_html"],
            images_out_dir=images_out_dir,
            videos_out_dir=videos_out_dir,
            download_remote_images=download_remote_images,
            title_override=fetched.get("title", ""),
            publish_date_override=fetched.get("publish_date", ""),
            videos_meta=fetched.get("videos_meta") or {},
            asset_url_prefix=asset_url_prefix,
        )
    elif fmt in ("xiumi", "xiumi_html", "wechat", "wechat_html", "html"):
        tree = parse_xiumi_or_wechat_html(
            raw_html,
            images_out_dir=images_out_dir,
            videos_out_dir=videos_out_dir,
            download_remote_images=download_remote_images,
            asset_url_prefix=asset_url_prefix,
        )
    elif fmt in ("markdown", "md"):
        tree = parse_markdown_to_verified_tree(
            raw_markdown,
            images_out_dir=images_out_dir,
            base_dir=base_dir,
            download_remote_images=download_remote_images,
        )
    elif fmt == "docx":
        if not docx_path:
            raise ValueError("Missing docx_path for source_format='docx'")
        tree = parse_docx_to_verified_tree(
            docx_path,
            images_out_dir=images_out_dir,
        )
    else:
        raise ValueError(f"Unsupported source_format: {source_format}. Expected xiumi_html, markdown, or docx.")

    return convert_tree_to_webpage(
        tree,
        live=live,
        template_override=template_override,
    )


def compile_draft_to_webpage_html(
    *,
    draft: ChannelDraft,
    canonical: CanonicalArticle,
    images: list[AssetImage],
    image_src_mode: str = "relative",
    api_base_url: str = "",
    project_id: str = "",
    template_override: str | None = None,
) -> tuple[WebArticleResult, str]:
    """Compile a live edited ChannelDraft (from workbench UI) into responsive Website HTML5."""

    img_map = {im.image_id: im for im in images}
    web_sections: list[WebSection] = []
    matches: list[SectionImageMatch] = []
    resolver: dict[str, str] = {}

    def _cur_sec() -> WebSection:
        if not web_sections:
            web_sections.append(WebSection(section_id="sec_01", heading=draft.title or "正文详情"))
        return web_sections[-1]

    for blk in draft.blocks:
        if blk.block_type == "h2":
            web_sections.append(WebSection(section_id=f"sec_{len(web_sections) + 1:02d}", heading=blk.text or "小节"))
        elif blk.block_type == "h3":
            sec = _cur_sec()
            sec.subheadings.append(blk.text)
            sec.ordered_blocks.append({"type": "h3", "text": blk.text})
        elif blk.block_type == "paragraph":
            sec = _cur_sec()
            sec.paragraphs.append(blk.text)
            sec.ordered_blocks.append({"type": "paragraph", "text": blk.text})
        elif blk.block_type == "bullets":
            items = [ln.lstrip("•▪- ").strip() for ln in blk.text.splitlines() if ln.strip()]
            if items:
                sec = _cur_sec()
                sec.bullets.extend(items)
                sec.ordered_blocks.append({"type": "bullets", "items": items})
        elif blk.block_type == "ordered_list":
            items = [re.sub(r"^\d+[.)、]\s*", "", ln.strip()) for ln in blk.text.splitlines() if ln.strip()]
            if items:
                sec = _cur_sec()
                sec.ordered_blocks.append({"type": "ordered_list", "items": items})
        elif blk.block_type == "callout":
            sec = _cur_sec()
            if sec.callout is None:
                sec.callout = blk.text
            sec.ordered_blocks.append({"type": "callout", "text": blk.text})
        elif blk.block_type == "quote":
            sec = _cur_sec()
            if sec.quote is None:
                sec.quote = blk.text
            sec.ordered_blocks.append({"type": "quote", "text": blk.text})
        elif blk.block_type == "divider":
            sec = _cur_sec()
            sec.ordered_blocks.append({"type": "divider"})
        elif blk.block_type == "table":
            sec = _cur_sec()
            sec.table_ref = blk.table_id
            sec.ordered_blocks.append({"type": "table", "table_id": blk.table_id})
        elif blk.block_type == "video":
            sec = _cur_sec()
            meta = blk.meta or {}
            sec.ordered_blocks.append(
                {
                    "type": "video",
                    "title": blk.caption or blk.text or "内嵌视频",
                    "url": str(meta.get("source_url") or ""),
                    "poster": str(meta.get("poster_src") or ""),
                    "local_url": str(meta.get("local_url") or ""),
                    "poster_local_url": str(meta.get("poster_local_url") or ""),
                    "duration_sec": int(meta.get("duration_sec") or 0),
                }
            )
        elif blk.block_type == "image":
            im = img_map.get(blk.image_id)
            if not im:
                continue
            sec = _cur_sec()
            cap = blk.caption or im.micro_label or im.visual_summary or im.filename
            src_url = (
                f"{api_base_url}/api/projects/{project_id}/images/{im.image_id}/file"
                if image_src_mode == "api_url" and project_id
                else f"images/{im.filename}"
            )
            resolver[im.image_id] = src_url
            matches.append(
                SectionImageMatch(
                    image_id=im.image_id,
                    filename=im.filename,
                    file_path=src_url,
                    section_id=sec.section_id,
                    section_heading=sec.heading,
                    scene_type=im.scene_type,
                    caption=cap,
                    match_reason="工作台编辑预览",
                    match_score=1.0,
                    needs_name_confirm=False,
                )
            )
            sec.ordered_blocks.append({"type": "image", "image_id": im.image_id})

    fact_sheet = FactSheet(
        detected_genre="event_recap",
        template_id=template_override or "interview_journal",
        content_tags=[],
        title_candidates=[draft.title or canonical.title],
        publish_date=canonical.publish_date,
        disclaimer_needed=bool(canonical.disclaimer),
    )
    total_chars = sum(len(p) for s in web_sections for p in s.paragraphs)
    article = WebArticleResult(
        title=draft.title or canonical.title,
        collection=canonical.collection,
        template_id=fact_sheet.template_id if fact_sheet.template_id in PRESET_TEMPLATES else "interview_journal",
        content_tags=[],
        publish_date=canonical.publish_date,
        reading_minutes=max(1, round(total_chars / 350)),
        lead_summary=draft.summary or canonical.summary,
        sections=web_sections,
        tables=canonical.tables,
        disclaimer="",
        fact_sheet=fact_sheet,
        image_matches=matches,
        skills_used=["workbench_live_preview", "05-webpage-design-spec"],
        mode="workbench_preview",
    )
    html_out = render_website_article_html(
        article,
        image_src_resolver=resolver,
        template_override=template_override,
    )
    return article, html_out


# ------------------------------------------ Bidirectional: Verified -> Xiumi


def _tree_to_canonical_and_assets(tree: VerifiedArticleTree, project_id: str) -> tuple[CanonicalArticle, list[AssetImage]]:
    canon_paras: list[CanonicalParagraph] = []
    placements: list[ImagePlacement] = []
    assets: list[AssetImage] = []
    order = 0

    for sec in tree.sections:
        sec_text_parts = list(sec.paragraphs)
        if sec.bullets:
            sec_text_parts.append("\n".join(f"• {b}" for b in sec.bullets))
        if not sec_text_parts and sec.quotes:
            sec_text_parts.append(sec.quotes[0])
        if not sec_text_parts:
            sec_text_parts.append(sec.heading)

        first_pid = ""
        for p_idx, p_txt in enumerate(sec_text_parts):
            order += 1
            pid = f"p_{order:02d}"
            if p_idx == 0:
                first_pid = pid
            canon_paras.append(
                CanonicalParagraph(
                    paragraph_id=pid,
                    order=order,
                    heading=sec.heading if p_idx == 0 else "",
                    text=p_txt,
                    visual_slot_need="materials" if sec.images else "none",
                    table_ref=sec.table_ref if p_idx == 0 else None,
                )
            )
        for im in sec.images:
            assets.append(
                AssetImage(
                    image_id=im.image_id,
                    project_id=project_id,
                    filename=im.filename,
                    file_path=im.local_path or im.src,
                    width=im.width,
                    height=im.height,
                    scene_type="verified_original",
                    visual_summary=im.caption,
                    micro_label=im.caption,
                    near_paragraph_index=max(0, order - 1),
                    approval_status="APPROVED",
                    extra={"original_src": im.src},
                )
            )
            placements.append(
                ImagePlacement(
                    image_id=im.image_id,
                    filename=im.filename,
                    paragraph_id=first_pid or f"p_{order:02d}",
                    match_score=1.0,
                    match_reason="保留原文图文位置",
                    contextual_caption=im.caption,
                )
            )

    canonical = CanonicalArticle(
        title=tree.title,
        summary=tree.lead_summary,
        publish_date=tree.publish_date,
        collection=tree.collection,
        paragraphs=canon_paras,
        tables=tree.tables,
        fact_atoms=[
            FactAtom(
                fact_id=f"vf_{idx + 1:02d}",
                category="general",
                statement=p.text[:160],
                source_paragraph_id=p.paragraph_id,
            )
            for idx, p in enumerate(canon_paras[:10])
        ],
        placements=placements,
        disclaimer=tree.disclaimer,
    )
    return canonical, assets


def convert_verified_to_canonical_and_xiumi(
    tree: VerifiedArticleTree,
    *,
    compiler: XiumiCompiler,
    theme_id: str = "zhuowei_warm",
    image_src_mode: str = "relative",
) -> dict[str, Any]:
    """Compile verified article/webpage HTML directly into Xiumi inline HTML & Markdown (stripping outbound links)."""

    canonical, assets = _tree_to_canonical_and_assets(tree, project_id="xiumi_direct")
    blocks: list[ChannelBlock] = []
    stripped_links = 0
    pid_counter = 0

    for sec in tree.sections:
        pid_counter += 1
        ref_id = f"p_{pid_counter:02d}"
        if sec.heading:
            blocks.append(ChannelBlock(block_type="h2", text=sec.heading, source_paragraph_ids=[ref_id]))
        for p in sec.paragraphs:
            cleaned, n = strip_external_urls(p)
            stripped_links += n
            blocks.append(ChannelBlock(block_type="paragraph", text=cleaned, source_paragraph_ids=[ref_id]))
        if sec.bullets:
            blocks.append(
                ChannelBlock(
                    block_type="bullets",
                    text="\n".join(sec.bullets),
                    source_paragraph_ids=[ref_id],
                )
            )
        if sec.callout:
            blocks.append(ChannelBlock(block_type="callout", text=sec.callout, source_paragraph_ids=[ref_id]))
        for q in sec.quotes:
            blocks.append(ChannelBlock(block_type="quote", text=q, source_paragraph_ids=[ref_id]))
        if sec.table_ref:
            blocks.append(ChannelBlock(block_type="table", table_id=sec.table_ref, source_paragraph_ids=[ref_id]))
        for im in sec.images:
            blocks.append(
                ChannelBlock(
                    block_type="image",
                    image_id=im.image_id,
                    caption=im.caption,
                    source_paragraph_ids=[ref_id],
                )
            )

    if tree.disclaimer:
        blocks.append(ChannelBlock(block_type="disclaimer", text=tree.disclaimer, source_paragraph_ids=["p_01"]))

    clean_summary, lead_stripped = strip_external_urls(tree.lead_summary)
    stripped_links += lead_stripped

    draft = ChannelDraft(
        channel="wechat",
        title=tree.title,
        summary=clean_summary,
        blocks=blocks,
        body_markdown=blocks_to_markdown(blocks),
        external_links_stripped=stripped_links,
        disclaimer_present=bool(tree.disclaimer),
    )
    compiled = compiler.compile_wechat_xiumi(
        draft=draft,
        canonical=canonical,
        images=assets,
        theme_id=theme_id,
        image_src_mode=image_src_mode,
    )
    compiled["external_links_stripped"] = stripped_links
    return compiled


# ------------------------------------ Path 2B: Verified -> Workbench & Drafts


def _tree_to_lossless_website_draft(
    tree: VerifiedArticleTree,
    canonical: CanonicalArticle,
) -> ChannelDraft:
    """Build a lossless website ChannelDraft from VerifiedArticleTree, keeping headings, lists, images & local videos."""

    img_by_id = {im.image_id: im for im in tree.images}
    tbl_by_id = {t.table_id: t for t in tree.tables}
    all_pids = [p.paragraph_id for p in canonical.paragraphs] or ["p_01"]
    blocks: list[ChannelBlock] = []
    para_cursor = 0

    for sec in tree.sections:
        vid_by_id = {v.video_id: v for v in sec.videos}
        sec_ref_id = all_pids[min(para_cursor, len(all_pids) - 1)]
        if sec.heading:
            blocks.append(ChannelBlock(block_type="h2", text=sec.heading, source_paragraph_ids=[sec_ref_id]))

        if sec.ordered_blocks:
            for ob in sec.ordered_blocks:
                otype = str(ob.get("type") or "")
                ref_id = all_pids[min(para_cursor, len(all_pids) - 1)]
                if otype == "h3":
                    blocks.append(ChannelBlock(block_type="h3", text=str(ob.get("text") or ""), source_paragraph_ids=[ref_id]))
                elif otype == "paragraph":
                    txt = str(ob.get("text") or "")
                    blocks.append(ChannelBlock(block_type="paragraph", text=txt, source_paragraph_ids=[ref_id]))
                    para_cursor += 1
                elif otype == "bullets":
                    items = [str(it).strip() for it in (ob.get("items") or []) if str(it).strip()]
                    if items:
                        blocks.append(ChannelBlock(block_type="bullets", text="\n".join(items), source_paragraph_ids=[ref_id]))
                elif otype == "ordered_list":
                    items = [str(it).strip() for it in (ob.get("items") or []) if str(it).strip()]
                    if items:
                        blocks.append(
                            ChannelBlock(
                                block_type="ordered_list",
                                text="\n".join(f"{idx + 1}. {it}" for idx, it in enumerate(items)),
                                source_paragraph_ids=[ref_id],
                            )
                        )
                elif otype == "callout":
                    blocks.append(ChannelBlock(block_type="callout", text=str(ob.get("text") or ""), source_paragraph_ids=[ref_id]))
                elif otype == "quote":
                    blocks.append(ChannelBlock(block_type="quote", text=str(ob.get("text") or ""), source_paragraph_ids=[ref_id]))
                elif otype == "divider":
                    blocks.append(ChannelBlock(block_type="divider", text="", source_paragraph_ids=[ref_id]))
                elif otype == "table":
                    tid = str(ob.get("table_id") or "")
                    tbl = tbl_by_id.get(tid)
                    if tbl:
                        blocks.append(ChannelBlock(block_type="table", table_id=tid, text=tbl.markdown, source_paragraph_ids=[ref_id]))
                elif otype == "image":
                    iid = str(ob.get("image_id") or "")
                    im = img_by_id.get(iid)
                    if im:
                        blocks.append(ChannelBlock(block_type="image", image_id=iid, caption=im.caption, source_paragraph_ids=[ref_id]))
                elif otype == "image_gallery":
                    for gid in ob.get("image_ids") or []:
                        im = img_by_id.get(str(gid))
                        if im:
                            blocks.append(ChannelBlock(block_type="image", image_id=im.image_id, caption=im.caption, source_paragraph_ids=[ref_id]))
                elif otype == "video":
                    vid = str(ob.get("video_id") or "")
                    v = vid_by_id.get(vid)
                    v_title = (v.title if v else str(ob.get("title") or "内嵌视频")).strip()
                    blocks.append(
                        ChannelBlock(
                            block_type="video",
                            text=v_title,
                            caption=v_title,
                            meta={
                                "video_id": vid,
                                "local_url": v.local_url if v else str(ob.get("local_url") or ""),
                                "poster_local_url": v.poster_local_url if v else str(ob.get("poster_local_url") or ""),
                                "source_url": v.source_url if v else str(ob.get("url") or ""),
                                "poster_src": v.poster_src if v else str(ob.get("poster") or ""),
                                "duration_sec": v.duration_sec if v else int(ob.get("duration_sec") or 0),
                            },
                            source_paragraph_ids=[ref_id],
                        )
                    )
        else:
            for p in sec.paragraphs:
                ref_id = all_pids[min(para_cursor, len(all_pids) - 1)]
                blocks.append(ChannelBlock(block_type="paragraph", text=p, source_paragraph_ids=[ref_id]))
                para_cursor += 1
            for im in sec.images:
                blocks.append(ChannelBlock(block_type="image", image_id=im.image_id, caption=im.caption, source_paragraph_ids=[sec_ref_id]))
            for v in sec.videos:
                blocks.append(
                    ChannelBlock(
                        block_type="video",
                        text=v.title,
                        caption=v.title,
                        meta={
                            "video_id": v.video_id,
                            "local_url": v.local_url,
                            "poster_local_url": v.poster_local_url,
                            "source_url": v.source_url,
                            "poster_src": v.poster_src,
                            "duration_sec": v.duration_sec,
                        },
                        source_paragraph_ids=[sec_ref_id],
                    )
                )

    if tree.disclaimer:
        blocks.append(ChannelBlock(block_type="disclaimer", text=tree.disclaimer, source_paragraph_ids=[all_pids[-1]]))

    return ChannelDraft(
        channel="website",
        title=tree.title,
        alternative_titles=[],
        summary=tree.lead_summary or canonical.summary,
        blocks=blocks,
        body_markdown=blocks_to_markdown(blocks),
        hashtags=list(tree.content_tags[:5]),
        review_flags=[],
        source_paragraph_ids=all_pids,
        disclaimer_present=bool(tree.disclaimer),
    )


def import_source_into_workbench(
    service: WorkbenchService,
    *,
    source_format: str,
    raw_html: str = "",
    raw_markdown: str = "",
    docx_path: str | Path | None = None,
    wechat_url: str = "",
    base_dir: str | Path | None = None,
    project_name: str = "",
    channels: list[str] | None = None,
    download_remote_images: bool = True,
) -> dict[str, Any]:
    """Import any verified source (`wechat_url` / `xiumi_html` / `markdown` / `docx`) into Workbench without prose or media loss."""

    temp_root = service.storage_dir / f"_verified_import_{uuid4().hex[:8]}"
    temp_imgs = temp_root / "images"
    temp_vids = temp_root / "videos"
    fmt = source_format.strip().lower()
    if fmt == "wechat_url":
        fetched = fetch_wechat_article_url(wechat_url)
        tree = parse_xiumi_or_wechat_html(
            fetched["content_html"],
            images_out_dir=temp_imgs,
            videos_out_dir=temp_vids,
            download_remote_images=download_remote_images,
            title_override=fetched.get("title", ""),
            publish_date_override=fetched.get("publish_date", ""),
            videos_meta=fetched.get("videos_meta") or {},
        )
    elif fmt in ("xiumi", "xiumi_html", "wechat", "wechat_html", "html"):
        tree = parse_xiumi_or_wechat_html(
            raw_html,
            images_out_dir=temp_imgs,
            videos_out_dir=temp_vids,
            download_remote_images=download_remote_images,
        )
    elif fmt in ("markdown", "md"):
        tree = parse_markdown_to_verified_tree(
            raw_markdown,
            images_out_dir=temp_imgs,
            base_dir=base_dir,
            download_remote_images=download_remote_images,
        )
    elif fmt == "docx":
        if not docx_path:
            raise ValueError("Missing docx_path for source_format='docx'")
        tree = parse_docx_to_verified_tree(docx_path, images_out_dir=temp_imgs)
    else:
        raise ValueError(f"Unsupported source_format: {source_format}")

    proj = service.create_project(
        name=project_name or tree.title,
        input_mode="confirmed",
        contains_patient_story=any(k in tree.title for k in ("患者", "家长", "故事", "访谈")),
    )
    final_imgs_dir = service.storage_dir / proj.project_id / "images"
    final_imgs_dir.mkdir(parents=True, exist_ok=True)
    img_id_remap: dict[str, str] = {}
    for im in tree.images:
        old_id = im.image_id
        new_id = f"{proj.project_id}_{old_id}" if not old_id.startswith(proj.project_id) else old_id
        img_id_remap[old_id] = new_id
        im.image_id = new_id
        if im.local_path and Path(im.local_path).exists():
            dest = final_imgs_dir / Path(im.local_path).name
            shutil.move(im.local_path, dest)
            im.local_path = str(dest)

    final_vids_dir = service.storage_dir / proj.project_id / "videos"
    for sec in tree.sections:
        for sim in sec.images:
            if sim.image_id in img_id_remap:
                sim.image_id = img_id_remap[sim.image_id]
        for v in sec.videos:
            if v.local_path and Path(v.local_path).exists():
                final_vids_dir.mkdir(parents=True, exist_ok=True)
                vdest = final_vids_dir / Path(v.local_path).name
                shutil.move(v.local_path, vdest)
                v.local_path = str(vdest)
                v.local_url = f"/api/projects/{proj.project_id}/videos/{vdest.name}"
            if v.poster_local_path and Path(v.poster_local_path).exists():
                final_vids_dir.mkdir(parents=True, exist_ok=True)
                pdest = final_vids_dir / Path(v.poster_local_path).name
                shutil.move(v.poster_local_path, pdest)
                v.poster_local_path = str(pdest)
                v.poster_local_url = f"/api/projects/{proj.project_id}/videos/{pdest.name}"
        for ob in sec.ordered_blocks:
            if ob.get("type") == "image" and ob.get("image_id") in img_id_remap:
                ob["image_id"] = img_id_remap[ob["image_id"]]
            elif ob.get("type") == "image_gallery" and isinstance(ob.get("image_ids"), list):
                ob["image_ids"] = [img_id_remap.get(gid, gid) for gid in ob["image_ids"]]
            elif ob.get("type") == "video":
                match_v = next((x for x in sec.videos if x.video_id == ob.get("video_id")), None)
                if match_v:
                    ob["local_url"] = match_v.local_url
                    ob["poster_local_url"] = match_v.poster_local_url

    if temp_root.exists():
        shutil.rmtree(temp_root, ignore_errors=True)

    canonical, assets = _tree_to_canonical_and_assets(tree, project_id=proj.project_id)
    raw_paras = [p.text for p in canonical.paragraphs]
    service.store.update_project_raw_input(
        proj.project_id,
        raw_title=tree.title,
        raw_text="\n\n".join(raw_paras),
        raw_paragraphs=raw_paras,
        tables=tree.tables,
        input_mode="confirmed",
    )
    if assets:
        service.store.replace_project_images(proj.project_id, assets)

    service.store.save_artifact_version(
        project_id=proj.project_id,
        channel="canonical",
        payload=canonical.model_dump(),
        status="CONFIRMED",
        created_by="HUMAN",
        source_paragraph_ids=[p.paragraph_id for p in canonical.paragraphs],
    )

    requested = list(channels or ["website", "wechat", "xiaohongshu"])
    draft_channels_done: list[str] = []
    if "website" in requested:
        web_draft = _tree_to_lossless_website_draft(tree, canonical)
        service.store.save_artifact_version(
            project_id=proj.project_id,
            channel="website",
            payload=web_draft.model_dump(),
            status="CONFIRMED",
            created_by="HUMAN",
            source_paragraph_ids=web_draft.source_paragraph_ids,
        )
        draft_channels_done.append("website")

    other_channels = [c for c in requested if c != "website"]
    if other_channels:
        other_drafts = service.generate_channel_drafts(proj.project_id, channels=other_channels)
        draft_channels_done.extend(other_drafts.keys())

    return {
        "verified_tree": tree.model_dump(),
        "bundle": service.get_project_bundle(proj.project_id),
        "draft_channels": draft_channels_done,
    }


def import_verified_into_workbench(
    service: WorkbenchService,
    *,
    raw_html: str,
    project_name: str = "",
    channels: list[str] | None = None,
    download_remote_images: bool = False,
) -> dict[str, Any]:
    """Path 2B: Import Xiumi/WeChat verified article into Workbench cleanly without prose distortion, then distribute."""

    return import_source_into_workbench(
        service,
        source_format="xiumi_html",
        raw_html=raw_html,
        project_name=project_name,
        channels=channels,
        download_remote_images=download_remote_images,
    )
