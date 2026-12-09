"""AI Cover Pair generator (Landscape 4:3 + Portrait 3:4) with OpenAI Image API option and Pillow editorial renderer."""

from __future__ import annotations

import base64
import io
import json
import os
import textwrap
import urllib.request
from pathlib import Path
from typing import Any
from uuid import uuid4

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

from .domain import AssetImage

DEFAULT_SEEDREAM_PROMPT = (
    "极简手绘扁平公益科普角标贴纸，透明背景。清雅暖米与青蓝色调，细腻纸感笔触，"
    "包含柔和圆角徽章、星光、绿叶、温润心形与记录本等守护与希望意象，"
    "边缘干净利落、无杂乱英文水印，适合儿童健康科普图文卡片装饰。"
)

_FONT_BOLD_CANDIDATES = (
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\msyh.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
)
_FONT_REG_CANDIDATES = (
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simsun.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
)

_PALETTES = [
    {"bg": (253, 249, 241), "accent": (111, 183, 148), "sub": (29, 91, 140), "ink": (38, 44, 48), "muted": (96, 108, 104)},
    {"bg": (244, 247, 251), "accent": (20, 74, 117), "sub": (14, 126, 103), "ink": (23, 35, 52), "muted": (88, 102, 124)},
    {"bg": (248, 249, 250), "accent": (31, 78, 120), "sub": (43, 108, 176), "ink": (24, 30, 38), "muted": (94, 104, 116)},
    {"bg": (244, 247, 245), "accent": (26, 107, 99), "sub": (76, 145, 128), "ink": (28, 38, 36), "muted": (88, 104, 100)},
]

_STYLE_PALETTE_INDEX = {
    "interview_journal": 0,
    "medical_briefing": 1,
    "event_report": 2,
    "care_handbook": 3,
}

_STYLE_VISUAL_ANCHORS = {
    "interview_journal": "暖杏手记纪实插画风（#fffdf7 暖米纸感与 #6fb794 清绿点缀），柔和窗台晨光、植物与家庭陪伴意象，留白克制，严禁医院抢救或夸张哭泣画面",
    "medical_briefing": "极简医学科普信息图插画风（#f4f7fb 冷白灰底 + #0e7e67/#144a75 临床蓝青色块与细腻几何线条），科学秩序感、高对比留白，严禁浮夸发光特效与药丸堆砌",
    "event_report": "明快公益新闻专题视觉风（#f8f9fa 纯净白 + #1f4e78 品牌海蓝），温和秩序感的交流空间与柔和光影，留足干净留白区，避免廉价大红横幅",
    "care_handbook": "清朗实用手册扁平插画风（#f4f7f5 暖白 + #1a6b63 青松绿），极简生活守护符号（床头暖灯、记录本、温湿度意象），温暖减压视觉",
}

_CHANNEL_COMPOSITION_HINTS = {
    "website": "官网专题视觉封面，主体重心微偏右，四周留白宽裕",
    "wechat": "微信公众号纯净视觉封面，无边框、居中柔和构图、四边预留安全裁切区",
    "xiaohongshu": "小红书 3:4 竖版纯净编辑插画，顶部 35% 保持浅色干净留白以便后续排版",
    "weibo": "微博广场速览首图，单焦点主体明确，小尺寸缩略图下依然清晰可辨",
    "douyin": "抖音竖版知识卡视觉底图，上下保留安全区，主体集中在中部视觉中心",
}


def build_cover_prompt_parts(
    *,
    title: str,
    summary: str = "",
    channel: str = "wechat",
    content_style: str = "interview_journal",
) -> dict[str, str]:
    """Build two-stage AI cover prompts: Part 1 (Style Anchor = content_style x channel) + Part 2 (Article Content)."""

    style_key = content_style if content_style in _STYLE_VISUAL_ANCHORS else "interview_journal"
    style_desc = _STYLE_VISUAL_ANCHORS[style_key]
    ch_desc = _CHANNEL_COMPOSITION_HINTS.get(channel, "多平台公益科普编辑封面，安全区留白充足")
    no_text_rule = (
        "纯画面编辑插画/摄影质感，画面内严禁出现任何文字、字母、数字、表格截图或水印。"
        if channel in ("wechat", "website")
        else "画面干净统一、无杂乱乱码英文水印。"
    )
    style_prompt = f"{style_desc}；构图：{ch_desc}。{no_text_rule}"

    clean_title = (title or "卓蔚宝贝专题内容").strip()[:46]
    clean_sum = (summary or "").strip()[:80]
    content_prompt = f"围绕主题《{clean_title}》提取温和象征意象绘制单幅主视觉画面，光影柔和、细节克制。"
    if clean_sum:
        content_prompt += f" 意象线索：{clean_sum}"

    return {
        "style_prompt": style_prompt,
        "content_prompt": content_prompt,
        "combined_prompt": f"【主风格】{style_prompt}\n【本文画面】{content_prompt}",
        "seedream_default_prompt": DEFAULT_SEEDREAM_PROMPT,
    }


def build_default_cover_prompt(
    *,
    title: str,
    summary: str = "",
    channel: str = "wechat",
    content_style: str = "interview_journal",
) -> str:
    """Build a unified editorial prompt combining Part 1 (style anchor) and Part 2 (article content)."""

    return build_cover_prompt_parts(
        title=title,
        summary=summary,
        channel=channel,
        content_style=content_style,
    )["combined_prompt"]


def _pick_font(size: int, *, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    paths = _FONT_BOLD_CANDIDATES if bold else _FONT_REG_CANDIDATES
    for p in paths:
        if Path(p).exists():
            try:
                return ImageFont.truetype(p, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _wrap_cjk(text: str, width_chars: int, max_lines: int) -> list[str]:
    clean = " ".join((text or "").split())
    if not clean:
        return []
    lines: list[str] = []
    cur = ""
    for ch in clean:
        cur += ch
        if len(cur) >= width_chars:
            lines.append(cur)
            cur = ""
            if len(lines) >= max_lines:
                break
    if cur and len(lines) < max_lines:
        lines.append(cur)
    if len(lines) == max_lines and len("".join(lines)) < len(clean):
        lines[-1] = lines[-1][:-1] + "…"
    return lines


def _render_single_editorial_poster(
    *,
    width: int,
    height: int,
    title: str,
    summary: str,
    prompt: str,
    palette: dict[str, tuple[int, int, int]],
    backdrop_path: Path | None,
    badge_text: str,
) -> bytes:
    canvas = Image.new("RGB", (width, height), palette["bg"])

    # Soft blurred image wash in corner/background if source photo exists
    if backdrop_path and backdrop_path.exists():
        try:
            with Image.open(backdrop_path) as src:
                bg_img = src.convert("RGB")
                scale = max(width / bg_img.width, height / bg_img.height)
                bg_img = bg_img.resize(
                    (max(1, int(bg_img.width * scale)), max(1, int(bg_img.height * scale))),
                    Image.Resampling.LANCZOS,
                )
                left = max(0, (bg_img.width - width) // 2)
                top = max(0, (bg_img.height - height) // 2)
                bg_img = bg_img.crop((left, top, left + width, top + height))
                bg_img = bg_img.filter(ImageFilter.GaussianBlur(radius=28))
                bg_img = ImageEnhance.Brightness(bg_img).enhance(1.15)
                canvas = Image.blend(canvas, bg_img, alpha=0.22)
        except Exception:
            pass

    draw = ImageDraw.Draw(canvas, "RGBA")
    accent = palette["accent"]
    sub = palette["sub"]
    ink = palette["ink"]
    muted = palette["muted"]

    # Subtle geometric editorial washes
    draw.ellipse(
        (int(width * 0.62), int(-height * 0.14), int(width * 1.18), int(height * 0.42)),
        fill=(*sub, 38),
    )
    draw.ellipse(
        (int(-width * 0.16), int(height * 0.68), int(width * 0.36), int(height * 1.16)),
        fill=(*accent, 26),
    )

    # Editorial paper card
    pad_x = int(width * 0.08)
    pad_y = int(height * 0.10)
    card_rect = (pad_x, pad_y, width - pad_x, height - pad_y)
    draw.rounded_rectangle(card_rect, radius=24, fill=(255, 255, 255, 228), outline=(*accent, 45), width=2)
    # Top accent bar inside card
    draw.rectangle((pad_x + 36, pad_y + 34, pad_x + 112, pad_y + 42), fill=(*accent, 255))

    is_portrait = height > width
    title_size = int(width * (0.056 if is_portrait else 0.048))
    sub_size = int(width * (0.032 if is_portrait else 0.025))
    badge_size = int(width * (0.026 if is_portrait else 0.020))

    f_badge = _pick_font(max(16, badge_size), bold=True)
    f_title = _pick_font(max(28, title_size), bold=True)
    f_sub = _pick_font(max(18, sub_size), bold=False)

    inner_x = pad_x + 38
    y = pad_y + 62
    draw.text((inner_x, y), badge_text, font=f_badge, fill=accent)
    y += int(badge_size * 1.9)

    chars_per_line = 12 if is_portrait else 16
    title_lines = _wrap_cjk(title or "卓蔚宝贝公益专题", chars_per_line, 4 if is_portrait else 3)
    for ln in title_lines:
        draw.text((inner_x, y), ln, font=f_title, fill=ink)
        y += int(title_size * 1.42)

    y += 16
    # Thin horizontal divider
    draw.line((inner_x, y, width - pad_x - 38, y), fill=(*sub, 140), width=2)
    y += 24

    sub_text = summary.strip() or prompt.strip()
    sub_chars = 19 if is_portrait else 28
    for ln in _wrap_cjk(sub_text, sub_chars, 4 if is_portrait else 2):
        draw.text((inner_x, y), ln, font=f_sub, fill=muted)
        y += int(sub_size * 1.6)

    # Bottom footer inside card
    foot_y = height - pad_y - 46
    draw.text((inner_x, foot_y), "卓蔚宝贝支持中心 · Dravet 综合征公益传播", font=f_badge, fill=muted)
    tag = "AI 封面 · 3:4 竖版" if is_portrait else "AI 封面 · 4:3 横版"
    draw.text((width - pad_x - 210, foot_y), tag, font=f_badge, fill=accent)

    buf = io.BytesIO()
    canvas.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def call_seedream_image_api(
    *,
    prompt: str,
    size: str = "2K",
    response_format: str = "url",
    output_format: str = "png",
    background: str = "transparent",
    stream: bool = False,
    watermark: bool = True,
    timeout_seconds: float = 90.0,
) -> bytes:
    """Call Volcengine Ark Seedream image generation API matching the configured curl specification."""

    api_url = (
        os.getenv("SEEDREAM_API_URL") or "https://ark.cn-beijing.volces.com/api/v3/images/generations"
    ).strip()
    api_key = os.getenv("SEEDREAM_API_KEY", "").strip()
    model = (os.getenv("SEEDREAM_MODEL") or "doubao-seedream-5-5-261028").strip()
    if not api_key:
        raise ValueError("Missing SEEDREAM_API_KEY configuration")

    payload = {
        "model": model,
        "prompt": prompt,
        "size": size,
        "response_format": response_format,
        "output_format": output_format,
        "background": background,
        "stream": stream,
        "watermark": watermark,
    }
    req = urllib.request.Request(
        api_url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
        raw_json = resp.read().decode("utf-8")
    parsed = json.loads(raw_json)
    items = parsed.get("data") or []
    if not items or not isinstance(items[0], dict):
        raise ValueError("Seedream API returned no image data")

    first = items[0]
    img_bytes = b""
    if first.get("url"):
        with urllib.request.urlopen(str(first["url"]), timeout=timeout_seconds) as img_resp:
            img_bytes = img_resp.read()
    elif first.get("b64_json"):
        img_bytes = base64.b64decode(str(first["b64_json"]))
    else:
        raise ValueError("Seedream response item contained neither url nor b64_json")

    with Image.open(io.BytesIO(img_bytes)) as im:
        converted = im.convert("RGBA") if background == "transparent" else im.convert("RGB")
        out = io.BytesIO()
        converted.save(out, format="PNG")
        return out.getvalue()


def _render_seedream_preview_patch(size_px: int = 512) -> bytes:
    """Deterministic local RGBA preview patch when live Seedream calls are paused."""

    canvas = Image.new("RGBA", (size_px, size_px), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas, "RGBA")
    pad = int(size_px * 0.08)
    # Scalloped cream-stitched backing ring
    draw.ellipse((pad, pad, size_px - pad, size_px - pad), fill=(250, 246, 238, 245), outline=(228, 220, 206, 255), width=6)
    inner = pad + 18
    draw.ellipse((inner, inner, size_px - inner, size_px - inner), fill=(58, 94, 146, 245), outline=(245, 202, 82, 255), width=4)
    # Dashed stitch accents
    inset = inner + 12
    draw.arc((inset, inset, size_px - inset, size_px - inset), start=0, end=360, fill=(247, 212, 108, 220), width=3)
    f_lbl = _pick_font(max(24, int(size_px * 0.095)), bold=True)
    f_sub = _pick_font(max(16, int(size_px * 0.055)), bold=False)
    draw.text((size_px // 2 - 96, size_px // 2 - 34), "Seedream", font=f_lbl, fill=(255, 251, 240, 255))
    draw.text((size_px // 2 - 84, size_px // 2 + 24), "透明贴纸预览槽", font=f_sub, fill=(247, 212, 108, 255))
    out = io.BytesIO()
    canvas.save(out, format="PNG")
    return out.getvalue()


def generate_seedream_asset(
    *,
    storage_dir: Path,
    project_id: str,
    prompt: str = "",
    size: str = "2K",
    output_format: str = "png",
    background: str = "transparent",
    watermark: bool = True,
    allow_live: bool = False,
) -> dict[str, Any]:
    """Generate or stage a Seedream asset (live call executes ONLY when allow_live=True)."""

    used_prompt = (prompt or "").strip() or DEFAULT_SEEDREAM_PROMPT
    offline = os.getenv("ZHUOWEI_OFFLINE_ONLY", "").lower() in ("1", "true", "yes")
    has_key = bool(os.getenv("SEEDREAM_API_KEY", "").strip())

    if allow_live and not offline and has_key:
        blob = call_seedream_image_api(
            prompt=used_prompt,
            size=size,
            response_format="url",
            output_format=output_format,
            background=background,
            stream=False,
            watermark=watermark,
        )
        engine = "seedream"
    else:
        blob = _render_seedream_preview_patch(512)
        engine = "seedream_configured_preview"

    images_dir = Path(storage_dir) / project_id / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    batch_id = uuid4().hex[:6]
    fname = f"seedream_{batch_id}.png"
    dest = images_dir / fname
    dest.write_bytes(blob)
    with Image.open(io.BytesIO(blob)) as im:
        w, h = im.size

    asset = AssetImage(
        image_id=f"img_sd_{batch_id}",
        project_id=project_id,
        filename=fname,
        file_path=str(dest),
        width=w,
        height=h,
        scene_type="xhs_sticker",
        visual_summary=f"Seedream 贴纸（{size} · {background}）",
        micro_label="Seedream贴纸",
        approval_status="APPROVED",
        has_clear_face=False,
        extra={"prompt": used_prompt, "background": background, "size": size, "engine": engine},
    )
    return {
        "ok": True,
        "engine": engine,
        "prompt_used": used_prompt,
        "default_prompt": DEFAULT_SEEDREAM_PROMPT,
        "background": background,
        "size": size,
        "asset": asset,
    }


def _try_live_image_model(
    *,
    prompt: str,
    width: int,
    height: int,
    allow_live: bool = False,
) -> tuple[bytes | None, str]:
    """Optional live image API hook (prefers Seedream when allow_live=True, otherwise OpenAI image model)."""

    offline = os.getenv("ZHUOWEI_OFFLINE_ONLY", "").lower() in ("1", "true", "yes")
    if offline or not allow_live:
        return None, ""

    live_errors: list[str] = []
    seedream_key = os.getenv("SEEDREAM_API_KEY", "").strip()
    if seedream_key:
        target_size = "2048x1536" if width >= height else "1536x2048"
        for attempt_size in (target_size, "2K"):
            try:
                raw = call_seedream_image_api(
                    prompt=prompt,
                    size=attempt_size,
                    response_format="url",
                    output_format="png",
                    background="opaque",
                    stream=False,
                    watermark=False,
                )
                with Image.open(io.BytesIO(raw)) as im:
                    fitted = ImageOps.fit(im.convert("RGB"), (width, height), method=Image.Resampling.LANCZOS)
                    out = io.BytesIO()
                    fitted.save(out, format="PNG")
                    return out.getvalue(), ""
            except Exception as exc:
                live_errors.append(f"Seedream({attempt_size}): {exc}")

    image_model = os.getenv("ZHUOWEI_IMAGE_MODEL", "").strip()
    api_key = (
        os.getenv("ZHUOWEI_API_KEY")
        or os.getenv("OPENAI_API_KEY")
        or os.getenv("DEEPSEEK_API_KEY")
        or ""
    ).strip()
    base_url = (os.getenv("ZHUOWEI_BASE_URL") or os.getenv("OPENAI_BASE_URL") or "").strip()
    if not image_model or not api_key:
        return None, "; ".join(live_errors)
    try:
        from openai import OpenAI

        client = OpenAI(api_key=api_key, base_url=base_url or None, timeout=60.0, max_retries=0)
        size = "1024x1792" if height > width else "1792x1024"
        resp = client.images.generate(model=image_model, prompt=prompt, size=size, response_format="b64_json", n=1)
        b64 = resp.data[0].b64_json
        if b64:
            raw = base64.b64decode(b64)
            with Image.open(io.BytesIO(raw)) as im:
                fitted = ImageOps.fit(im.convert("RGB"), (width, height), method=Image.Resampling.LANCZOS)
                out = io.BytesIO()
                fitted.save(out, format="PNG")
                return out.getvalue(), ""
    except Exception as exc:
        live_errors.append(f"OpenAIImage: {exc}")
        return None, "; ".join(live_errors)
    return None, "; ".join(live_errors)


def generate_ai_cover_pair(
    *,
    storage_dir: Path,
    project_id: str,
    title: str,
    summary: str = "",
    prompt: str = "",
    style_prompt: str = "",
    content_prompt: str = "",
    channel: str = "wechat",
    content_style: str = "interview_journal",
    variant_index: int = 0,
    source_images: list[AssetImage] | None = None,
    allow_live: bool = False,
) -> dict[str, Any]:
    """Generate a matched pair of AI covers (4:3 landscape + 3:4 portrait) using two-stage Style+Content prompts."""

    parts = build_cover_prompt_parts(
        title=title,
        summary=summary,
        channel=channel,
        content_style=content_style,
    )
    final_style_prompt = (style_prompt or "").strip() or parts["style_prompt"]
    final_content_prompt = (content_prompt or "").strip() or parts["content_prompt"]
    used_prompt = (prompt or "").strip() or f"【主风格】{final_style_prompt}\n【本文画面】{final_content_prompt}"

    base_idx = _STYLE_PALETTE_INDEX.get(content_style, 0)
    pal = _PALETTES[(base_idx + variant_index) % len(_PALETTES)]
    backdrop: Path | None = None
    for im in source_images or []:
        p = Path(im.file_path)
        if p.exists() and p.is_file() and not im.filename.startswith("ai_cover_"):
            backdrop = p
            break

    images_dir = Path(storage_dir) / project_id / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    batch_id = uuid4().hex[:6]

    specs = (
        ("landscape", 1200, 900, f"ai_cover_4x3_{batch_id}.png"),
        ("portrait", 900, 1200, f"ai_cover_3x4_{batch_id}.png"),
    )
    badge = {
        "website": "卓蔚官网专题",
        "wechat": "卓蔚公众号精选",
        "xiaohongshu": "小红书图文笔记",
        "weibo": "微博热点档案",
        "douyin": "抖音知识卡",
    }.get(channel, "卓蔚宝贝专题")

    out_assets: dict[str, dict[str, Any]] = {}
    engine = "editorial_poster"
    live_errors: list[str] = []
    for key, w, h, fname in specs:
        ratio_hint = "（横版 4:3 构图，勿拆分拼图）" if key == "landscape" else "（竖版 3:4 构图，勿拆分拼图）"
        live_bytes, err_msg = _try_live_image_model(
            prompt=f"{used_prompt}\n{ratio_hint}",
            width=w,
            height=h,
            allow_live=allow_live,
        )
        if err_msg:
            live_errors.append(err_msg)
        if live_bytes:
            blob = live_bytes
            engine = "seedream" if os.getenv("SEEDREAM_API_KEY", "").strip() else "openai_images"
        else:
            blob = _render_single_editorial_poster(
                width=w,
                height=h,
                title=title,
                summary=summary,
                prompt=used_prompt,
                palette=pal,
                backdrop_path=backdrop,
                badge_text=badge,
            )
        dest = images_dir / fname
        dest.write_bytes(blob)
        img_id = f"img_ai_{key[:4]}_{batch_id}"
        out_assets[key] = {
            "asset": AssetImage(
                image_id=img_id,
                project_id=project_id,
                filename=fname,
                file_path=str(dest),
                width=w,
                height=h,
                scene_type="ai_cover",
                visual_summary=f"AI生成封面（{'4:3横图' if key == 'landscape' else '3:4纵图'}）：{title[:24]}",
                micro_label=title[:20],
                approval_status="APPROVED",
                has_clear_face=False,
                extra={"prompt": used_prompt, "ratio": "4:3" if key == "landscape" else "3:4"},
            ),
            "ratio": "4:3" if key == "landscape" else "3:4",
        }

    return {
        "ok": True,
        "engine": engine,
        "live_error": "; ".join(live_errors),
        "style_prompt": final_style_prompt,
        "content_prompt": final_content_prompt,
        "default_style_prompt": parts["style_prompt"],
        "default_content_prompt": parts["content_prompt"],
        "seedream_default_prompt": DEFAULT_SEEDREAM_PROMPT,
        "prompt_used": used_prompt,
        "landscape": out_assets["landscape"],
        "portrait": out_assets["portrait"],
    }
