"""Deterministic responsive HTML5 webpage compiler with 4 preset templates implementing Skill 05."""

from __future__ import annotations

import html
import re

from .domain import ExtractedTable
from .web_skills import SectionImageMatch, WebArticleResult


def _render_inline_markdown(text: str) -> str:
    """Safely render inline Markdown (**bold**, *italic*, `code`, [text](https://...)) after HTML-escaping."""

    escaped = html.escape(str(text or ""))
    # Only allow http/https links
    escaped = re.sub(
        r"\[([^\]]+)\]\((https?://[^\s)]+)\)",
        r'<a href="\2" target="_blank" rel="noopener noreferrer">\1</a>',
        escaped,
    )
    escaped = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", escaped)
    escaped = re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped)
    return escaped


def _render_figure_html(
    m: SectionImageMatch,
    img_paths: dict[str, str],
    *,
    extra_cls: str = "article-figure",
) -> str:
    src = img_paths.get(m.image_id) or f"assets/{m.filename}"
    cap_clean = (m.caption or "").strip()
    badge = "<span class=\"confirm-badge\">待核对人名/授权</span>" if m.needs_name_confirm else ""
    figcap = (
        f"<figcaption><span class=\"cap-arrow\">▲</span> {html.escape(cap_clean)} {badge}</figcaption>"
        if (cap_clean or badge)
        else ""
    )
    return (
        f"<figure class=\"{extra_cls}\">"
        f"<img src=\"{html.escape(src)}\" alt=\"{html.escape(cap_clean or '文章配图')}\" loading=\"lazy\" />"
        f"{figcap}"
        "</figure>"
    )


def _render_video_html(blk: dict[str, str]) -> str:
    title = html.escape(str(blk.get("title") or "原文内嵌视频"))
    local_url = str(blk.get("local_url") or "").strip()
    url = str(blk.get("url") or "").strip()
    poster = str(blk.get("poster_local_url") or blk.get("poster") or "").strip()
    dur_sec = int(blk.get("duration_sec") or 0) if str(blk.get("duration_sec") or "").isdigit() else 0

    play_src = local_url or (url if ".mp4" in url.lower() else "")
    if play_src:
        poster_attr = f' poster="{html.escape(poster)}"' if poster else ""
        dur_tag = f"（{dur_sec} 秒）" if dur_sec > 0 else ""
        return (
            "<div class=\"video-player-card\">"
            f"<video class=\"article-video\" controls preload=\"metadata\" playsinline{poster_attr}>"
            f"<source src=\"{html.escape(play_src)}\" type=\"video/mp4\" />"
            "</video>"
            f"<div class=\"video-caption\"><span class=\"video-badge\">▶ 原文视频</span> <span>{title}{dur_tag}</span></div>"
            "</div>"
        )

    poster_html = (
        f"<img class=\"video-poster\" src=\"{html.escape(poster)}\" alt=\"{title}\" loading=\"lazy\" />"
        if poster
        else ""
    )
    link_html = (
        f"<a class=\"video-link\" href=\"{html.escape(url)}\" target=\"_blank\" rel=\"noopener noreferrer\">查看原视频地址</a>"
        if url.startswith(("http://", "https://"))
        else "<span class=\"video-note\">原推文内嵌视频，官网归档请按需补传视频源文件</span>"
    )
    return (
        "<div class=\"video-card\">"
        f"{poster_html}"
        "<div class=\"video-meta\">"
        "<span class=\"video-badge\">▶ 内嵌视频</span>"
        f"<div class=\"video-title\">{title}</div>"
        f"{link_html}"
        "</div>"
        "</div>"
    )

OFFICIAL_PLAIN_TEMPLATE: dict[str, str] = {
    "name": "官网原文直出",
    "paper": "#ffffff",
    "brand": "#1d5b8c",
    "brand_soft": "#eef5fb",
    "lead_bg": "#faf7f1",
    "header_accent": "#1d5b8c",
}

PRESET_TEMPLATES: dict[str, dict[str, str]] = {
    "interview_journal": {
        "name": "访谈纪实·温暖手记风",
        "paper": "#f7f5f0",
        "brand": "#1d5b8c",
        "brand_soft": "#eef5fb",
        "lead_bg": "#faf7f1",
        "header_accent": "#1d5b8c",
    },
    "medical_briefing": {
        "name": "医疗进展·严谨简报风",
        "paper": "#f4f7fb",
        "brand": "#144a75",
        "brand_soft": "#e8f1fa",
        "lead_bg": "#f0f5fb",
        "header_accent": "#0f3c61",
    },
    "event_report": {
        "name": "活动回顾·公益报道风",
        "paper": "#f8f9fa",
        "brand": "#1f4e78",
        "brand_soft": "#edf3f8",
        "lead_bg": "#f6f8fa",
        "header_accent": "#111827",
    },
    "care_handbook": {
        "name": "照护科普·实用手册风",
        "paper": "#f4f7f5",
        "brand": "#1a6b63",
        "brand_soft": "#e9f4f2",
        "lead_bg": "#f1f8f6",
        "header_accent": "#155750",
    },
}


def _render_table_html(tbl: ExtractedTable) -> str:
    ths = "".join(f"<th>{html.escape(h)}</th>" for h in tbl.headers)
    rows_html = []
    for r in tbl.rows:
        tds = "".join(f"<td>{html.escape(c)}</td>" for c in r)
        rows_html.append(f"<tr>{tds}</tr>")
    return (
        "<div class=\"table-scroll\">"
        "<table class=\"data-table\">"
        f"<thead><tr>{ths}</tr></thead>"
        f"<tbody>{''.join(rows_html)}</tbody>"
        "</table>"
        "</div>"
    )


def render_website_article_html(
    article: WebArticleResult,
    *,
    logo_src: str = "assets/logo.png",
    image_src_resolver: dict[str, str] | None = None,
    template_override: str | None = None,
) -> str:
    """Compile WebArticleResult into one of 4 responsive preset HTML5 webpage templates."""

    if template_override == "official_plain":
        tpl_id = "official_plain"
        tpl = OFFICIAL_PLAIN_TEMPLATE
    else:
        tpl_id = template_override if (template_override in PRESET_TEMPLATES) else article.template_id
        if tpl_id not in PRESET_TEMPLATES:
            tpl_id = "interview_journal"
        tpl = PRESET_TEMPLATES[tpl_id]

    img_paths = image_src_resolver or {}
    match_by_section: dict[str, list[SectionImageMatch]] = {}
    for m in article.image_matches:
        match_by_section.setdefault(m.section_id, []).append(m)
    table_map = {t.table_id: t for t in article.tables}

    toc_html = ""
    if tpl_id == "care_handbook" and article.sections:
        toc_links = "".join(
            f"<a class=\"toc-pill\" href=\"#{html.escape(s.section_id)}\">{html.escape(s.heading)}</a>"
            for s in article.sections
        )
        toc_html = f"<nav class=\"toc-nav\" aria-label=\"章节快捷导航\"><span class=\"toc-label\">快捷目录：</span>{toc_links}</nav>"

    tags_html = ""
    if article.content_tags:
        pills = "".join(f"<span class=\"tag-pill\">#{html.escape(t)}</span>" for t in article.content_tags[:5])
        tags_html = f"<div class=\"tags-row\">{pills}</div>"

    section_chunks: list[str] = []
    for sec in article.sections:
        sec_cls = "article-section handbook-card" if tpl_id == "care_handbook" else "article-section"
        sec_html = [f"<section class=\"{sec_cls}\" id=\"{html.escape(sec.section_id)}\">"]
        sec_html.append(f"<h2>{html.escape(sec.heading)}</h2>")

        sec_matches = match_by_section.get(sec.section_id, [])
        match_by_id = {m.image_id: m for m in sec_matches}

        if sec.ordered_blocks:
            rendered_img_ids: set[str] = set()
            for blk in sec.ordered_blocks:
                btype = str(blk.get("type") or "paragraph")
                if btype == "h3":
                    sec_html.append(f"<h3>{_render_inline_markdown(str(blk.get('text') or ''))}</h3>")
                elif btype == "paragraph":
                    sec_html.append(f"<p>{_render_inline_markdown(str(blk.get('text') or ''))}</p>")
                elif btype == "bullets":
                    items = blk.get("items") or []
                    if items:
                        lis = "".join(f"<li>{_render_inline_markdown(str(b))}</li>" for b in items)
                        sec_html.append(f"<ul class=\"section-bullets\">{lis}</ul>")
                elif btype == "ordered_list":
                    items = blk.get("items") or []
                    if items:
                        lis = "".join(f"<li>{_render_inline_markdown(str(b))}</li>" for b in items)
                        sec_html.append(f"<ol class=\"section-bullets ordered-list\">{lis}</ol>")
                elif btype == "callout":
                    tag = html.escape(str(blk.get("tag") or "核心要点"))
                    sec_html.append(
                        "<div class=\"section-callout\">"
                        f"<span class=\"callout-tag\">{tag}</span>"
                        f"<span>{_render_inline_markdown(str(blk.get('text') or ''))}</span>"
                        "</div>"
                    )
                elif btype == "quote":
                    sec_html.append(f"<blockquote>{_render_inline_markdown(str(blk.get('text') or ''))}</blockquote>")
                elif btype == "divider":
                    sec_html.append("<hr class=\"section-divider\" />")
                elif btype == "table":
                    tref = str(blk.get("table_id") or "")
                    if tref in table_map:
                        sec_html.append(_render_table_html(table_map[tref]))
                elif btype == "video":
                    sec_html.append(_render_video_html(blk))
                elif btype == "image_gallery":
                    g_ids = [str(gid) for gid in (blk.get("image_ids") or []) if str(gid) in match_by_id]
                    if g_ids:
                        figs = "".join(_render_figure_html(match_by_id[gid], img_paths, extra_cls="gallery-figure") for gid in g_ids)
                        rendered_img_ids.update(g_ids)
                        sec_html.append(f"<div class=\"gallery-grid\">{figs}</div>")
                elif btype == "image":
                    iid = str(blk.get("image_id") or "")
                    if iid in match_by_id:
                        rendered_img_ids.add(iid)
                        sec_html.append(_render_figure_html(match_by_id[iid], img_paths))
            for m in sec_matches:
                if m.image_id not in rendered_img_ids:
                    sec_html.append(_render_figure_html(m, img_paths))
        else:
            for sub in getattr(sec, "subheadings", []) or []:
                sec_html.append(f"<h3>{_render_inline_markdown(sub)}</h3>")
            for para in sec.paragraphs:
                sec_html.append(f"<p>{_render_inline_markdown(para)}</p>")
            if sec.bullets:
                lis = "".join(f"<li>{_render_inline_markdown(b)}</li>" for b in sec.bullets)
                sec_html.append(f"<ul class=\"section-bullets\">{lis}</ul>")
            if sec.callout:
                sec_html.append(
                    "<div class=\"section-callout\">"
                    "<span class=\"callout-tag\">核心要点</span>"
                    f"<span>{_render_inline_markdown(sec.callout)}</span>"
                    "</div>"
                )
            if sec.quote:
                sec_html.append(f"<blockquote>{_render_inline_markdown(sec.quote)}</blockquote>")
            if sec.table_ref and sec.table_ref in table_map:
                sec_html.append(_render_table_html(table_map[sec.table_ref]))

            for m in sec_matches:
                sec_html.append(_render_figure_html(m, img_paths))
        sec_html.append("</section>")
        section_chunks.append("\n".join(sec_html))

    references_html = ""
    refs = getattr(article, "references", []) or []
    if refs:
        ref_items = "".join(f"<li>{_render_inline_markdown(r)}</li>" for r in refs)
        references_html = (
            "<details class=\"ref-box\">"
            f"<summary>参考资料与文献（{len(refs)} 条）</summary>"
            f"<ol>{ref_items}</ol>"
            "</details>"
        )

    disclaimer_html = ""
    if article.disclaimer:
        disclaimer_html = (
            "<aside class=\"disclaimer-box\" aria-label=\"专业提示与免责声明\">"
            "<div class=\"disclaimer-title\">专业提示与免责声明</div>"
            f"<p>{html.escape(article.disclaimer)}</p>"
            "</aside>"
        )

    title_esc = html.escape(article.title)
    lead_esc = html.escape(article.lead_summary)
    col_esc = html.escape(article.collection)
    date_esc = html.escape(article.publish_date)
    tpl_name_esc = html.escape(tpl["name"])

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{title_esc} · 卓蔚宝贝支持中心</title>
  <style>
    :root {{
      --paper: {tpl["paper"]};
      --surface: #ffffff;
      --ink: #1f2328;
      --ink-soft: #4b5563;
      --ink-muted: #6b7280;
      --brand: {tpl["brand"]};
      --brand-soft: {tpl["brand_soft"]};
      --lead-bg: {tpl["lead_bg"]};
      --header-accent: {tpl["header_accent"]};
      --border: #e5e0d5;
      --warn-bg: #fff9ed;
      --warn-border: #f3c677;
      --warn-ink: #8a4b08;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      background: var(--paper);
      color: var(--ink);
      font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
      line-height: 1.85;
      -webkit-font-smoothing: antialiased;
    }}
    .site-header {{
      background: var(--surface);
      border-top: 3px solid var(--header-accent);
      border-bottom: 1px solid var(--border);
      position: sticky;
      top: 0;
      z-index: 10;
    }}
    .header-inner {{
      max-width: 820px;
      margin: 0 auto;
      padding: 12px 20px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
    }}
    .brand {{
      display: flex;
      align-items: center;
      gap: 10px;
      text-decoration: none;
      color: var(--ink);
      font-weight: 700;
      font-size: 15px;
    }}
    .brand img {{
      height: 30px;
      width: auto;
      border-radius: 6px;
    }}
    .col-pill {{
      background: var(--brand-soft);
      color: var(--brand);
      font-size: 12px;
      font-weight: 600;
      padding: 4px 12px;
      border-radius: 999px;
    }}
    .page-main {{
      max-width: 760px;
      margin: 26px auto 56px;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 36px 40px 44px;
      box-shadow: 0 4px 20px rgba(24, 34, 48, 0.04);
    }}
    .eyebrow {{
      font-size: 13px;
      color: var(--brand);
      font-weight: 600;
      letter-spacing: 0.4px;
      margin-bottom: 10px;
    }}
    h1 {{
      margin: 0 0 12px;
      font-family: "Source Han Serif SC", "Noto Serif SC", "Songti SC", Georgia, serif;
      font-size: 28px;
      line-height: 1.38;
      color: #14181d;
    }}
    body[data-template="medical_briefing"] h1,
    body[data-template="event_report"] h1 {{
      font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif;
      font-weight: 800;
    }}
    .tags-row {{
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      margin-bottom: 12px;
    }}
    .tag-pill {{
      font-size: 12px;
      color: var(--brand);
      background: var(--brand-soft);
      padding: 2px 10px;
      border-radius: 6px;
    }}
    .meta-line {{
      font-size: 13px;
      color: var(--ink-muted);
      margin-bottom: 20px;
      padding-bottom: 16px;
      border-bottom: 1px solid var(--border);
    }}
    .lead-card {{
      background: var(--lead-bg);
      border-left: 4px solid var(--brand);
      border-radius: 0 8px 8px 0;
      padding: 14px 18px;
      margin-bottom: 26px;
      font-size: 15px;
      color: #374151;
    }}
    .lead-card strong {{ color: var(--brand); }}
    .toc-nav {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 8px;
      margin-bottom: 26px;
      padding: 12px 14px;
      background: var(--brand-soft);
      border-radius: 10px;
    }}
    .toc-label {{
      font-size: 12.5px;
      font-weight: 700;
      color: var(--brand);
    }}
    .toc-pill {{
      font-size: 12.5px;
      color: var(--brand);
      background: #ffffff;
      border: 1px solid #cce3df;
      padding: 3px 10px;
      border-radius: 999px;
      text-decoration: none;
    }}
    .article-section {{ margin-bottom: 32px; }}
    .handbook-card {{
      padding: 16px 20px 10px;
      border: 1px solid #e2ece9;
      border-radius: 10px;
      background: #fcfefd;
    }}
    .article-section h2 {{
      font-size: 19px;
      line-height: 1.45;
      color: #152232;
      margin: 24px 0 14px;
      padding-left: 12px;
      border-left: 4px solid var(--brand);
    }}
    .article-section h3 {{
      font-size: 16.5px;
      line-height: 1.45;
      color: var(--brand);
      margin: 18px 0 10px;
      font-weight: 700;
    }}
    .handbook-card h2 {{ margin-top: 4px; }}
    .article-section p a, .section-bullets a {{
      color: var(--brand);
      text-decoration: underline;
      text-underline-offset: 2px;
    }}
    .article-section code {{
      background: #f1f5f9;
      padding: 1px 5px;
      border-radius: 4px;
      font-size: 0.9em;
    }}
    .ordered-list {{ padding-left: 36px; }}
    .section-divider {{
      border: none;
      border-top: 1px dashed #d5dce3;
      margin: 24px 0;
    }}
    .gallery-grid {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 12px;
      margin: 20px 0 24px;
    }}
    .gallery-figure {{
      margin: 0;
      text-align: center;
    }}
    .gallery-figure img {{
      width: 100%;
      height: 220px;
      object-fit: cover;
      display: block;
      border-radius: 8px;
      border: 1px solid #e6e2d8;
    }}
    .gallery-figure figcaption {{
      margin-top: 6px;
      font-size: 12.5px;
      line-height: 1.45;
      color: var(--ink-muted);
    }}
    .video-card {{
      margin: 20px 0 24px;
      padding: 14px 16px;
      border: 1px solid #cbd5e1;
      border-radius: 10px;
      background: var(--brand-soft);
      display: flex;
      align-items: center;
      gap: 14px;
    }}
    .video-poster {{
      width: 120px;
      height: 76px;
      object-fit: cover;
      border-radius: 6px;
      flex-shrink: 0;
    }}
    .video-badge {{
      display: inline-block;
      font-size: 11.5px;
      font-weight: 700;
      color: #ffffff;
      background: var(--brand);
      padding: 2px 8px;
      border-radius: 4px;
      margin-bottom: 4px;
    }}
    .video-title {{
      font-size: 15px;
      font-weight: 600;
      color: var(--ink);
      margin-bottom: 4px;
    }}
    .video-link, .video-note {{
      font-size: 12.5px;
      color: var(--ink-soft);
    }}
    .video-player-card {{
      margin: 22px 0 26px;
      background: #f8fafc;
      border: 1px solid #d9e2ec;
      border-radius: 12px;
      overflow: hidden;
      padding: 12px 12px 10px;
    }}
    .article-video {{
      width: 100%;
      max-height: 540px;
      display: block;
      background: #0f172a;
      border-radius: 8px;
    }}
    .video-caption {{
      display: flex;
      align-items: center;
      gap: 8px;
      margin-top: 10px;
      font-size: 13.5px;
      color: var(--ink);
      font-weight: 600;
    }}
    body[data-template="official_plain"] .page-main {{
      border: none;
      box-shadow: none;
      margin-top: 14px;
      padding: 28px 24px 44px;
    }}
    .ref-box {{
      margin-top: 28px;
      padding: 12px 16px;
      background: #f8fafc;
      border: 1px solid #e2e8f0;
      border-radius: 8px;
      font-size: 13.5px;
      color: var(--ink-soft);
    }}
    .ref-box summary {{
      cursor: pointer;
      font-weight: 600;
      color: var(--brand);
    }}
    .ref-box ol {{
      margin: 10px 0 2px;
      padding-left: 20px;
    }}
    .ref-box li {{ margin: 4px 0; }}
    .article-section p {{
      margin: 0 0 16px;
      font-size: 16px;
      color: var(--ink);
      text-align: justify;
    }}
    .section-bullets {{
      margin: 8px 0 18px;
      padding: 12px 18px 12px 34px;
      background: #fafbfc;
      border: 1px solid #e6ebf0;
      border-radius: 8px;
    }}
    .section-bullets li {{
      margin: 6px 0;
      font-size: 15px;
      line-height: 1.7;
      color: var(--ink-soft);
    }}
    .section-bullets li::marker {{ color: var(--brand); }}
    .section-callout {{
      margin: 14px 0 18px;
      padding: 12px 16px;
      background: var(--lead-bg);
      border-left: 4px solid var(--brand);
      border-radius: 0 8px 8px 0;
      font-size: 14.5px;
      line-height: 1.68;
      color: var(--ink);
      display: flex;
      align-items: flex-start;
      gap: 10px;
    }}
    .callout-tag {{
      flex-shrink: 0;
      font-size: 11.5px;
      font-weight: 700;
      color: #ffffff;
      background: var(--brand);
      padding: 2px 8px;
      border-radius: 4px;
      margin-top: 2px;
    }}
    blockquote {{
      margin: 18px 0 20px;
      padding: 14px 18px;
      background: var(--brand-soft);
      border-left: 3px solid var(--brand);
      border-radius: 0 8px 8px 0;
      font-family: "Source Han Serif SC", "Noto Serif SC", Georgia, serif;
      font-size: 15.5px;
      color: #213c57;
    }}
    .article-figure {{
      margin: 22px 0 26px;
      text-align: center;
    }}
    .article-figure img {{
      max-width: 100%;
      max-height: 520px;
      width: auto;
      height: auto;
      display: block;
      margin: 0 auto;
      border-radius: 10px;
      border: 1px solid #e6e2d8;
      box-shadow: 0 3px 12px rgba(0, 0, 0, 0.05);
    }}
    .article-figure figcaption {{
      margin-top: 9px;
      font-size: 13px;
      line-height: 1.55;
      color: var(--ink-muted);
    }}
    .cap-arrow {{ color: var(--brand); font-size: 11px; }}
    .confirm-badge {{
      display: inline-block;
      margin-left: 6px;
      padding: 1px 7px;
      border-radius: 4px;
      background: var(--warn-bg);
      border: 1px solid var(--warn-border);
      color: var(--warn-ink);
      font-size: 11px;
    }}
    .table-scroll {{
      overflow-x: auto;
      margin: 20px 0 24px;
      border-radius: 8px;
      border: 1px solid #d5dce3;
    }}
    .data-table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 13.5px;
      line-height: 1.55;
      min-width: 560px;
    }}
    .data-table th {{
      background: var(--brand-soft);
      color: var(--brand);
      font-weight: 700;
      padding: 10px 12px;
      text-align: left;
      border-bottom: 1px solid #cbd5e0;
    }}
    .data-table td {{
      padding: 10px 12px;
      border-bottom: 1px solid #edf0f4;
      color: var(--ink-soft);
    }}
    .disclaimer-box {{
      margin-top: 34px;
      padding: 16px 18px;
      background: var(--warn-bg);
      border: 1px solid var(--warn-border);
      border-radius: 10px;
    }}
    .disclaimer-title {{
      font-size: 13.5px;
      font-weight: 700;
      color: var(--warn-ink);
      margin-bottom: 6px;
    }}
    .disclaimer-box p {{
      margin: 0;
      font-size: 13.5px;
      line-height: 1.7;
      color: #713f12;
    }}
    .site-footer {{
      text-align: center;
      font-size: 12.5px;
      color: var(--ink-muted);
      padding-bottom: 32px;
    }}
    @media (max-width: 640px) {{
      .page-main {{
        margin: 0;
        border-radius: 0;
        border-left: none;
        border-right: none;
        padding: 22px 16px 32px;
      }}
      h1 {{ font-size: 22px; }}
      .article-section p {{ font-size: 15.5px; }}
      .gallery-grid {{ grid-template-columns: 1fr; }}
      .video-card {{ flex-direction: column; align-items: flex-start; }}
    }}
  </style>
</head>
<body data-template="{html.escape(tpl_id)}">
  <header class="site-header">
    <div class="header-inner">
      <a class="brand" href="#">
        <img src="{html.escape(logo_src)}" alt="卓蔚宝贝支持中心" onerror="this.style.display='none'" />
        <span>卓蔚宝贝支持中心 · dravet.cn</span>
      </a>
      <span class="col-pill">{col_esc}</span>
    </div>
  </header>

  <main class="page-main">
    <div class="eyebrow">官方专题档案 · {col_esc}</div>
    <h1>{title_esc}</h1>
    {tags_html}
    <div class="meta-line">发布日期：{date_esc} ｜ 预计阅读 {article.reading_minutes} 分钟{'' if tpl_id == 'official_plain' else f' ｜ 模板：{tpl_name_esc}'}</div>

    {f'<div class="lead-card"><strong>导读：</strong>{_render_inline_markdown(article.lead_summary)}</div>' if article.lead_summary else ''}
    {toc_html}

    {"".join(section_chunks)}

    {references_html}

    {disclaimer_html}
  </main>

  <footer class="site-footer">
    杭州卓蔚宝贝支持中心 · 聚焦 Dravet 综合征患者关爱、社会倡导与医疗协作
  </footer>
</body>
</html>
"""
