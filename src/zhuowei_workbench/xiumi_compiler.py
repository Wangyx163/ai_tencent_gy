"""P0 Xiumi-compatible inline-CSS rich-text compiler, Markdown exporter, and mobile website previewer."""

from __future__ import annotations

import base64
import html
import io
import json
import mimetypes
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from .domain import AssetImage, CanonicalArticle, ChannelDraft, ExtractedTable


def image_file_to_data_uri(file_path: str | Path, *, max_width: int = 1080) -> str:
    """Convert a local image file to a lightweight base64 data URI for WeChat/Xiumi rich-text paste."""

    path = Path(file_path)
    if not path.exists():
        return ""
    try:
        from PIL import Image as PILImage

        with PILImage.open(path) as img:
            if img.mode in ("RGBA", "LA", "P"):
                bg = PILImage.new("RGB", img.size, (255, 255, 255))
                if img.mode == "P":
                    img = img.convert("RGBA")
                bg.paste(img, mask=img.split()[-1] if "A" in img.mode else None)
                img = bg
            elif img.mode != "RGB":
                img = img.convert("RGB")
            if max_width > 0 and img.width > max_width:
                ratio = max_width / float(img.width)
                img = img.resize((max_width, max(1, int(img.height * ratio))), PILImage.Resampling.LANCZOS)
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=85, optimize=True)
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            return f"data:image/jpeg;base64,{b64}"
    except Exception:
        mime, _ = mimetypes.guess_type(path.name)
        b64 = base64.b64encode(path.read_bytes()).decode("ascii")
        return f"data:{mime or 'image/png'};base64,{b64}"


class _SafeInlineRichHTMLParser(HTMLParser):
    """Sanitize editor rich HTML into WeChat/Xiumi inline-styled tags only."""

    _TAG_MAP = {
        "b": ('<strong style="font-weight:700;">', "</strong>"),
        "strong": ('<strong style="font-weight:700;">', "</strong>"),
        "i": ('<em style="font-style:italic;">', "</em>"),
        "em": ('<em style="font-style:italic;">', "</em>"),
        "u": ('<span style="text-decoration:underline;">', "</span>"),
        "s": ('<span style="text-decoration:line-through;">', "</span>"),
        "strike": ('<span style="text-decoration:line-through;">', "</span>"),
        "del": ('<span style="text-decoration:line-through;">', "</span>"),
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._out: list[str] = []
        self._stack: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t == "br":
            self._out.append("<br />")
        elif t in self._TAG_MAP:
            open_tag, _ = self._TAG_MAP[t]
            self._out.append(open_tag)
            self._stack.append(t)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self._TAG_MAP and self._stack and self._stack[-1] == t:
            self._stack.pop()
            _, close_tag = self._TAG_MAP[t]
            self._out.append(close_tag)

    def handle_data(self, data: str) -> None:
        self._out.append(html.escape(data, quote=True))

    def result(self) -> str:
        while self._stack:
            t = self._stack.pop()
            self._out.append(self._TAG_MAP[t][1])
        return "".join(self._out)


def render_safe_inline_rich_html(raw_html: str) -> str:
    parser = _SafeInlineRichHTMLParser()
    parser.feed(raw_html)
    parser.close()
    return parser.result()


class XiumiCompiler:
    """Compile structured drafts into inline-styled <section> HTML safe for Xiumi/WeChat paste."""

    def __init__(self, themes_path: str | Path):
        self.themes_path = Path(themes_path)
        self._data: dict[str, Any] = json.loads(self.themes_path.read_text(encoding="utf-8"))
        self.themes: dict[str, dict[str, Any]] = dict(self._data.get("themes", {}))
        self.style_theme_map: dict[str, Any] = dict(self._data.get("style_theme_map", {}))

    def list_themes(self) -> list[dict[str, str]]:
        return [
            {
                "id": tid,
                "name": str(t.get("name", tid)),
                "description": str(t.get("description", "")),
            }
            for tid, t in self.themes.items()
            if not t.get("hidden")
        ]

    def get_theme(self, theme_id: str, custom_theme: dict[str, Any] | None = None) -> dict[str, Any]:
        if custom_theme and "slots" in custom_theme:
            return custom_theme
        if theme_id not in self.themes:
            raise KeyError(f"Unknown Xiumi theme: {theme_id}")
        return self.themes[theme_id]

    @staticmethod
    def _render_slot(template: str, *, raw_keys: set[str] | None = None, **kwargs: str) -> str:
        out = template
        raw = raw_keys or set()
        for k, v in kwargs.items():
            val = v if k in raw else html.escape(v, quote=True)
            out = out.replace("{{" + k + "}}", val)
        return out

    @staticmethod
    def _block_inner_html(blk: Any) -> str:
        if getattr(blk, "html", None):
            return render_safe_inline_rich_html(str(blk.html))
        return html.escape(blk.text, quote=True)

    def _render_table_html(self, slots: dict[str, str], table: ExtractedTable) -> str:
        parts = [slots["table_wrapper_open"]]
        if table.headers:
            ths = "".join(self._render_slot(slots["table_th"], text=h) for h in table.headers)
            parts.append(f"<thead><tr>{ths}</tr></thead>")
        if table.rows:
            body_rows = []
            for r in table.rows:
                tds = "".join(self._render_slot(slots["table_td"], text=c) for c in r)
                body_rows.append(f"<tr>{tds}</tr>")
            parts.append("<tbody>" + "".join(body_rows) + "</tbody>")
        parts.append(slots["table_wrapper_close"])
        return "".join(parts)

    def compile_wechat_xiumi(
        self,
        *,
        draft: ChannelDraft,
        canonical: CanonicalArticle,
        images: list[AssetImage],
        theme_id: str = "zhuowei_warm",
        custom_theme: dict[str, Any] | None = None,
        image_src_mode: str = "relative",  # relative | api_url | placeholder | data_uri
        image_url_overrides: dict[str, str] | None = None,
        use_numbered_filenames: bool = False,
        api_base_url: str = "",
        project_id: str = "",
        videos_dir: str | Path | None = None,
        video_render_mode: str = "placeholder",  # placeholder | player
    ) -> dict[str, Any]:
        """Compile WeChat/Xiumi draft into inline <section> rich HTML + clean Markdown for Xiumi import."""

        theme = self.get_theme(theme_id, custom_theme=custom_theme)
        slots: dict[str, str] = theme["slots"]
        img_map = {im.image_id: im for im in images}
        table_map = {tb.table_id: tb for tb in canonical.tables}

        html_chunks: list[str] = [slots["root_open"]]
        html_chunks.append(
            self._render_slot(
                slots["header_banner"],
                badge=f"卓蔚宝贝支持中心 · {canonical.collection}",
                title=draft.title,
                meta=f"发布日期：{canonical.publish_date} ｜ Dravet综合征公益信息档案",
            )
        )

        if draft.summary:
            html_chunks.append(self._render_slot(slots["lead_card"], text=draft.summary))

        md_lines: list[str] = [
            f"# {draft.title}",
            "",
            f"> **导读**：{draft.summary}" if draft.summary else "",
            "",
        ]

        compiled_image_count = 0
        compiled_video_count = 0
        compiled_table_count = 0
        image_manifest: list[dict[str, str]] = []
        video_manifest: list[dict[str, Any]] = []
        videos_root = Path(videos_dir) if videos_dir else None

        for blk in draft.blocks:
            if blk.block_type == "h2":
                html_chunks.append(self._render_slot(slots["h2"], raw_keys={"text"}, text=self._block_inner_html(blk)))
                md_lines.extend([f"## {blk.text}", ""])
            elif blk.block_type == "h3":
                h3_tpl = slots.get("h3") or '<h3 style="margin:18px 0 8px;font-size:16px;font-weight:700;color:#2b4c6f;">{{text}}</h3>'
                html_chunks.append(self._render_slot(h3_tpl, raw_keys={"text"}, text=self._block_inner_html(blk)))
                md_lines.extend([f"### {blk.text}", ""])
            elif blk.block_type == "divider":
                html_chunks.append('<hr style="border:none;border-top:1px solid #e2e8f0;margin:22px 0;" />')
                md_lines.extend(["---", ""])
            elif blk.block_type == "video":
                compiled_video_count += 1
                v_idx_str = f"{compiled_video_count:02d}"
                v_meta = getattr(blk, "meta", {}) or {}
                v_title = blk.caption or blk.text or str(v_meta.get("title") or "原文内嵌视频")
                vid_id = str(v_meta.get("video_id") or f"vid_{v_idx_str}")
                local_url = str(v_meta.get("local_url") or "")
                poster_local_url = str(v_meta.get("poster_local_url") or v_meta.get("poster_url") or "")
                source_url = str(v_meta.get("source_url") or "")
                duration = str(v_meta.get("duration") or "")
                orig_filename = Path(local_url.split("?", 1)[0]).name if local_url else f"{vid_id}.mp4"
                if not orig_filename.lower().endswith((".mp4", ".mov", ".m4v", ".webm")):
                    orig_filename = f"{vid_id}.mp4"
                numbered_filename = f"{v_idx_str}_{orig_filename}"
                has_local_file = bool(videos_root and (videos_root / orig_filename).is_file())

                if video_render_mode == "player" and (has_local_file or local_url or ".mp4" in source_url.lower()):
                    if image_src_mode == "relative" and (has_local_file or local_url):
                        play_src = f"videos/{orig_filename}"
                    else:
                        play_src = local_url or source_url
                    poster_attr = ""
                    if poster_local_url:
                        p_rel = f"videos/{Path(poster_local_url.split('?', 1)[0]).name}" if image_src_mode == "relative" else poster_local_url
                        poster_attr = f' poster="{html.escape(p_rel, quote=True)}"'
                    html_chunks.append(
                        '<section style="margin:18px 0;padding:12px;border:1px solid #cbd5e1;border-radius:10px;background:#f8fafc;">'
                        f'<video controls preload="metadata" playsinline style="width:100%;max-height:460px;border-radius:8px;background:#0f172a;display:block;"{poster_attr}>'
                        f'<source src="{html.escape(play_src, quote=True)}" type="video/mp4" /></video>'
                        f'<p style="margin:8px 0 0 0;font-size:13px;font-weight:600;color:#1e3a8a;">▶ 原文视频：{html.escape(v_title, quote=True)}</p></section>'
                    )
                else:
                    poster_html = ""
                    if poster_local_url and videos_root:
                        p_candidate = videos_root / Path(poster_local_url.split("?", 1)[0]).name
                        if p_candidate.is_file() and image_src_mode == "data_uri":
                            p_uri = image_file_to_data_uri(p_candidate, max_width=640)
                            if p_uri:
                                poster_html = (
                                    f'<img src="{html.escape(p_uri, quote=True)}" alt="{html.escape(v_title, quote=True)}" '
                                    'style="max-width:260px;max-height:150px;width:auto;height:auto;border-radius:6px;display:block;margin:0 auto 10px auto;" />'
                                )
                    notes: list[str] = []
                    if duration:
                        notes.append(f"时长 {duration}")
                    if has_local_file:
                        notes.append("已随发布包附带本地视频源文件，直接上传即可")
                    elif source_url:
                        notes.append(f"来源提示：{source_url}")
                    else:
                        notes.append("请在微信后台选择视频上传替换此占位框")
                    v_slot_tpl = slots.get("video_placeholder") or (
                        '<section style="margin: 20px 0; border: 2px dashed #2b6cb0; background: #f2f7fc; border-radius: 8px; padding: 18px 14px; text-align: center;">'
                        '{{poster_html}}'
                        '<p style="margin: 0 0 6px; font-size: 14px; font-weight: 700; color: #2b6cb0;">▶ 【视频 {{index}} 上传位】{{title}}</p>'
                        '<p style="margin: 0 0 4px; font-size: 12px; color: #374151;">请在公众号后台上传发布包 videos/{{filename}} 替换此框</p>'
                        '<p style="margin: 0; font-size: 11.5px; color: #64748b;">{{note}}</p></section>'
                    )
                    html_chunks.append(
                        self._render_slot(
                            v_slot_tpl,
                            raw_keys={"poster_html"},
                            index=v_idx_str,
                            filename=numbered_filename,
                            title=v_title,
                            poster_html=poster_html,
                            note=" ｜ ".join(notes),
                        )
                    )
                md_lines.extend([f"[视频 {v_idx_str}] {v_title}（请上传发布包 videos/{numbered_filename}）", ""])
                video_manifest.append(
                    {
                        "index": v_idx_str,
                        "video_id": vid_id,
                        "orig_filename": orig_filename,
                        "numbered_filename": numbered_filename,
                        "title": v_title,
                        "source_url": source_url,
                        "has_local_file": has_local_file,
                        "download_url": (
                            f"{api_base_url}/api/projects/{project_id}/videos/{orig_filename}"
                            if (has_local_file and project_id)
                            else ""
                        ),
                    }
                )
            elif blk.block_type == "ordered_list":
                items = [re.sub(r"^\d+[.)、]\s*", "", ln.strip()) for ln in blk.text.splitlines() if ln.strip()]
                for idx_ol, it in enumerate(items, 1):
                    html_chunks.append(self._render_slot(slots["paragraph"], text=f"{idx_ol}. {it}"))
                    md_lines.append(f"{idx_ol}. {it}")
                if items:
                    md_lines.append("")
            elif blk.block_type == "quote":
                # Avoid duplicating lead card if identical
                if blk.text.strip() == draft.summary.strip():
                    continue
                html_chunks.append(self._render_slot(slots["quote"], raw_keys={"text"}, text=self._block_inner_html(blk)))
                md_lines.extend([f"> {blk.text}", ""])
            elif blk.block_type == "paragraph":
                html_chunks.append(self._render_slot(slots["paragraph"], raw_keys={"text"}, text=self._block_inner_html(blk)))
                md_lines.extend([blk.text, ""])
            elif blk.block_type == "bullets":
                items = [ln.strip("•▪- ").strip() for ln in blk.text.splitlines() if ln.strip()]
                if items:
                    if "bullets_open" in slots and "bullets_item" in slots and "bullets_close" in slots:
                        html_chunks.append(slots["bullets_open"])
                        for it in items:
                            html_chunks.append(self._render_slot(slots["bullets_item"], text=it))
                            md_lines.append(f"- {it}")
                        html_chunks.append(slots["bullets_close"])
                    else:
                        for it in items:
                            html_chunks.append(self._render_slot(slots["paragraph"], text=f"• {it}"))
                            md_lines.append(f"- {it}")
                    md_lines.append("")
            elif blk.block_type == "callout":
                slot_tpl = slots.get("callout") or slots["quote"]
                html_chunks.append(self._render_slot(slot_tpl, raw_keys={"text"}, text=self._block_inner_html(blk)))
                md_lines.extend([f"> **核心要点**：{blk.text}", ""])
            elif blk.block_type == "table":
                tbl = table_map.get(blk.table_id)
                if tbl is not None:
                    html_chunks.append(self._render_table_html(slots, tbl))
                    md_lines.extend([tbl.markdown, ""])
                    compiled_table_count += 1
                elif blk.text:
                    html_chunks.append(self._render_slot(slots["paragraph"], raw_keys={"text"}, text=self._block_inner_html(blk)))
                    md_lines.extend([blk.text, ""])
            elif blk.block_type == "image":
                img = img_map.get(blk.image_id)
                if img is None:
                    continue
                compiled_image_count += 1
                idx_str = f"{compiled_image_count:02d}"
                numbered_filename = f"{idx_str}_{img.filename}"
                caption = blk.caption or img.micro_label or img.visual_summary or img.filename
                if image_src_mode == "placeholder" and not (image_url_overrides and img.image_id in image_url_overrides):
                    slot_tpl = slots.get("image_placeholder") or (
                        '<section style="margin: 20px 0; border: 2px dashed #90cdf4; background: #f7fbff; padding: 18px; text-align: center;">'
                        '<p style="margin: 0 0 6px; font-weight: 700;">【图 {{index}} 插图位】</p>'
                        '<p style="margin: 0; font-size: 12px;">请从发布包 images/ 拖入 {{filename}}</p>'
                        '<p style="margin: 8px 0 0; font-size: 12px; color: #718096;">▲ {{caption}}</p></section>'
                    )
                    html_chunks.append(
                        self._render_slot(slot_tpl, index=idx_str, filename=numbered_filename, caption=caption)
                    )
                    src = f"images/{numbered_filename}"
                else:
                    if image_url_overrides and img.image_id in image_url_overrides:
                        src = image_url_overrides[img.image_id]
                    elif image_src_mode == "data_uri" and img.file_path and Path(img.file_path).exists():
                        src = image_file_to_data_uri(img.file_path)
                    elif image_src_mode == "api_url" and project_id:
                        src = f"{api_base_url}/api/projects/{project_id}/images/{img.image_id}/file"
                    elif use_numbered_filenames:
                        src = f"images/{numbered_filename}"
                    else:
                        src = f"images/{img.filename}"
                    html_chunks.append(
                        self._render_slot(slots["image_figure"], src=src, caption=caption)
                    )
                md_lines.extend([f"![{caption}]({src})", f"*{caption}*", ""])
                image_manifest.append(
                    {
                        "index": idx_str,
                        "image_id": img.image_id,
                        "filename": img.filename,
                        "numbered_filename": numbered_filename,
                        "caption": caption,
                    }
                )
            elif blk.block_type == "disclaimer":
                html_chunks.append(self._render_slot(slots["disclaimer_card"], raw_keys={"text"}, text=self._block_inner_html(blk)))
                md_lines.extend(["---", f"**专业提示**：{blk.text}", ""])

        if "footer_read_more" in slots:
            html_chunks.append(slots["footer_read_more"])

        html_chunks.append(slots["root_close"])
        rich_html = "\n".join(html_chunks)

        # Deterministic validation: WeChat/Xiumi paste strips <style> and <link>
        has_forbidden_style_tag = "<style" in rich_html.lower() or "<link" in rich_html.lower()
        return {
            "theme_id": theme.get("id", theme_id),
            "theme_name": theme.get("name", theme_id),
            "rich_html": rich_html,
            "xiumi_import_markdown": "\n".join(ln for ln in md_lines if ln is not None).strip(),
            "image_manifest": image_manifest,
            "video_manifest": video_manifest,
            "stats": {
                "images_embedded": compiled_image_count,
                "videos_embedded": compiled_video_count,
                "tables_embedded": compiled_table_count,
                "inline_style_safe": not has_forbidden_style_tag,
                "html_bytes": len(rich_html.encode("utf-8")),
            },
        }

    def compile_website_preview_html(
        self,
        *,
        website_draft: ChannelDraft,
        canonical: CanonicalArticle,
        images: list[AssetImage],
        image_src_mode: str = "relative",
        api_base_url: str = "",
        project_id: str = "",
        videos_dir: str | Path | None = None,
    ) -> str:
        """Render standalone mobile-friendly 4G website article template HTML."""

        compiled = self.compile_wechat_xiumi(
            draft=website_draft,
            canonical=canonical,
            images=images,
            theme_id="zhuowei_warm",
            image_src_mode=image_src_mode,
            api_base_url=api_base_url,
            project_id=project_id,
            videos_dir=videos_dir,
            video_render_mode="player",
        )
        inner = compiled["rich_html"]
        title_esc = html.escape(website_draft.title)
        return (
            "<!DOCTYPE html>\n"
            "<html lang=\"zh-CN\">\n"
            "<head>\n"
            "  <meta charset=\"utf-8\" />\n"
            "  <meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0\" />\n"
            f"  <title>{title_esc} - 卓蔚宝贝支持中心</title>\n"
            "  <style>\n"
            "    body { margin: 0; background: #f4f6f9; color: #1f2937; font-family: -apple-system, BlinkMacSystemFont, 'PingFang SC', sans-serif; }\n"
            "    .topbar { background: #1e4e8c; color: #fff; padding: 12px 16px; font-size: 14px; font-weight: 600; display: flex; justify-content: space-between; }\n"
            "    .container { max-width: 720px; margin: 16px auto; background: #fff; padding: 18px 16px 28px; border-radius: 10px; box-shadow: 0 2px 12px rgba(15,23,42,0.06); }\n"
            "    @media (max-width: 600px) { .container { margin: 0; border-radius: 0; padding: 14px 12px 24px; } }\n"
            "  </style>\n"
            "</head>\n"
            "<body>\n"
            "  <div class=\"topbar\"><span>卓蔚宝贝支持中心 · dravet.cn</span><span>官网文章样板</span></div>\n"
            f"  <main class=\"container\">{inner}</main>\n"
            "</body>\n"
            "</html>"
        )
