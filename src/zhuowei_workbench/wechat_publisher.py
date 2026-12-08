"""General document-to-WeChat converter and official WeChat Draft Box API publisher."""

from __future__ import annotations

import base64
import io
import json
import mimetypes
import os
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from .domain import AssetImage, CanonicalArticle, ChannelDraft
from .ingestion import read_image_dimensions
from .xiumi_compiler import XiumiCompiler
from .xiumi_importer import (
    VerifiedImageRef,
    VerifiedSection,
    convert_verified_to_canonical_and_xiumi,
    parse_docx_to_verified_tree,
    parse_markdown_to_verified_tree,
    parse_xiumi_or_wechat_html,
)


def _encode_multipart(field_name: str, filename: str, data: bytes, content_type: str) -> tuple[bytes, str]:
    boundary = f"----ZhuoweiBoundary{uuid4().hex[:12]}"
    lines = [
        f"--{boundary}".encode("ascii"),
        f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"'.encode("utf-8"),
        f"Content-Type: {content_type}".encode("ascii"),
        b"",
        data,
        f"--{boundary}--".encode("ascii"),
        b"",
    ]
    body = b"\r\n".join(lines)
    return body, f"multipart/form-data; boundary={boundary}"


def _fallback_cover_jpeg() -> bytes:
    """Create a tiny valid 900x500 warm banner JPEG if the user pushes a draft without cover images."""

    from PIL import Image as PILImage

    img = PILImage.new("RGB", (900, 500), (242, 247, 252))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


class WeChatDraftPublisher:
    """Minimal zero-dependency client for WeChat Official Account Draft Box (`draft/add` + `uploadimg`)."""

    API_BASE = "https://api.weixin.qq.com"

    def __init__(
        self,
        app_id: str | None = None,
        app_secret: str | None = None,
        *,
        urlopen_fn: Callable[..., Any] | None = None,
    ) -> None:
        self.app_id = (app_id if app_id is not None else os.getenv("WECHAT_APP_ID", "")).strip()
        self.app_secret = (app_secret if app_secret is not None else os.getenv("WECHAT_APP_SECRET", "")).strip()
        self._urlopen = urlopen_fn or urllib.request.urlopen
        self._token_cache: tuple[str, float] | None = None

    @property
    def configured(self) -> bool:
        return bool(self.app_id and self.app_secret)

    def _request_json(self, url: str, *, data: bytes | None = None, headers: dict[str, str] | None = None) -> dict[str, Any]:
        req = urllib.request.Request(url, data=data, headers=headers or {})
        with self._urlopen(req, timeout=20) as resp:
            raw = resp.read().decode("utf-8")
        parsed = json.loads(raw) if raw else {}
        if parsed.get("errcode", 0) not in (0, None):
            raise RuntimeError(f"WeChat API error {parsed.get('errcode')}: {parsed.get('errmsg', 'unknown error')}")
        return parsed

    def get_access_token(self) -> str:
        if not self.configured:
            raise ValueError("WECHAT_APP_ID and WECHAT_APP_SECRET are not configured")
        now = time.time()
        if self._token_cache and now < self._token_cache[1]:
            return self._token_cache[0]
        qs = urllib.parse.urlencode(
            {"grant_type": "client_credential", "appid": self.app_id, "secret": self.app_secret}
        )
        res = self._request_json(f"{self.API_BASE}/cgi-bin/token?{qs}")
        token = str(res.get("access_token") or "")
        if not token:
            raise RuntimeError("WeChat token response missing access_token")
        expires_in = int(res.get("expires_in") or 7200)
        self._token_cache = (token, now + max(60, expires_in - 300))
        return token

    def upload_inline_image(self, file_path: str | Path) -> str:
        path = Path(file_path)
        token = self.get_access_token()
        mime, _ = mimetypes.guess_type(path.name)
        body, ctype = _encode_multipart("media", path.name, path.read_bytes(), mime or "image/jpeg")
        res = self._request_json(
            f"{self.API_BASE}/cgi-bin/media/uploadimg?access_token={urllib.parse.quote(token)}",
            data=body,
            headers={"Content-Type": ctype},
        )
        url = str(res.get("url") or "")
        if not url:
            raise RuntimeError("WeChat media/uploadimg did not return url")
        return url

    def upload_cover_material(self, *, filename: str, data: bytes, content_type: str = "image/jpeg") -> str:
        token = self.get_access_token()
        body, ctype = _encode_multipart("media", filename, data, content_type)
        res = self._request_json(
            f"{self.API_BASE}/cgi-bin/material/add_material?access_token={urllib.parse.quote(token)}&type=image",
            data=body,
            headers={"Content-Type": ctype},
        )
        media_id = str(res.get("media_id") or "")
        if not media_id:
            raise RuntimeError("WeChat add_material did not return thumb_media_id")
        return media_id

    def push_draft(
        self,
        *,
        draft: ChannelDraft,
        canonical: CanonicalArticle,
        images: list[AssetImage],
        compiler: XiumiCompiler,
        theme_id: str = "zhuowei_warm",
        author: str = "卓蔚宝贝",
        content_source_url: str = "https://dravet.cn/",
    ) -> dict[str, Any]:
        """Upload images to WeChat CDN and create a draft inside the Official Account Draft Box."""

        url_overrides: dict[str, str] = {}
        first_valid_img: AssetImage | None = None
        for im in images:
            p = Path(im.file_path)
            if p.exists() and p.is_file():
                if first_valid_img is None:
                    first_valid_img = im
                url_overrides[im.image_id] = self.upload_inline_image(p)

        compiled = compiler.compile_wechat_xiumi(
            draft=draft,
            canonical=canonical,
            images=images,
            theme_id=theme_id,
            image_src_mode="data_uri",
            image_url_overrides=url_overrides,
        )

        if first_valid_img is not None:
            cover_path = Path(first_valid_img.file_path)
            mime, _ = mimetypes.guess_type(cover_path.name)
            thumb_media_id = self.upload_cover_material(
                filename=cover_path.name,
                data=cover_path.read_bytes(),
                content_type=mime or "image/jpeg",
            )
        else:
            thumb_media_id = self.upload_cover_material(
                filename="zhuowei_cover.jpg",
                data=_fallback_cover_jpeg(),
                content_type="image/jpeg",
            )

        article_payload = {
            "articles": [
                {
                    "title": draft.title[:64],
                    "author": author[:8],
                    "digest": (draft.summary or draft.title)[:120],
                    "content": compiled["rich_html"],
                    "content_source_url": content_source_url,
                    "thumb_media_id": thumb_media_id,
                    "need_open_comment": 0,
                    "only_fans_can_comment": 0,
                }
            ]
        }
        token = self.get_access_token()
        res = self._request_json(
            f"{self.API_BASE}/cgi-bin/draft/add?access_token={urllib.parse.quote(token)}",
            data=json.dumps(article_payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json; charset=utf-8"},
        )
        return {
            "ok": True,
            "media_id": res.get("media_id", ""),
            "theme_id": compiled["theme_id"],
            "uploaded_images": len(url_overrides),
            "thumb_media_id": thumb_media_id,
        }


def render_general_document_to_wechat(
    *,
    compiler: XiumiCompiler,
    work_dir: str | Path,
    source_format: str = "markdown",
    content: str = "",
    docx_path: str | Path | None = None,
    title: str = "",
    theme_id: str = "zhuowei_warm",
    uploaded_images: list[dict[str, str]] | None = None,
    image_src_mode: str = "data_uri",
) -> dict[str, Any]:
    """Convert any Markdown, plain text, .docx, or HTML document (with images) into themed WeChat inline HTML."""

    work_path = Path(work_dir)
    imgs_dir = work_path / "images"
    imgs_dir.mkdir(parents=True, exist_ok=True)

    fmt = source_format.strip().lower()
    if fmt == "docx":
        if not docx_path:
            raise ValueError("Missing docx_path for source_format='docx'")
        tree = parse_docx_to_verified_tree(docx_path, images_out_dir=imgs_dir)
    elif fmt in ("xiumi", "xiumi_html", "wechat", "wechat_html", "html"):
        tree = parse_xiumi_or_wechat_html(content, images_out_dir=imgs_dir, download_remote_images=False)
    else:
        raw_md = content.strip()
        if fmt in ("text", "txt") and "#" not in raw_md[:80] and title.strip():
            raw_md = f"# {title.strip()}\n\n{raw_md}"
        tree = parse_markdown_to_verified_tree(raw_md, images_out_dir=imgs_dir, download_remote_images=False)

    if title.strip() and (not tree.title or tree.title == "卓蔚宝贝专题内容"):
        tree.title = title.strip()

    # Attach any extra uploaded images if not already referenced inside the tree
    existing_names = {im.filename for im in tree.images}
    for idx, item in enumerate(uploaded_images or [], 1):
        raw_b64 = str(item.get("base64") or "").strip()
        if not raw_b64:
            continue
        if "," in raw_b64 and raw_b64.startswith("data:"):
            raw_b64 = raw_b64.split(",", 1)[1]
        fname = Path(str(item.get("filename") or f"upload_{idx}.png")).name
        if fname in existing_names:
            continue
        dest = imgs_dir / fname
        dest.write_bytes(base64.b64decode(raw_b64))
        w, h = read_image_dimensions(dest)
        caption = str(item.get("caption") or "").strip() or Path(fname).stem
        if not tree.sections:
            tree.sections.append(VerifiedSection(section_id="sec_01", heading="图文内容"))
        sec = tree.sections[-1]
        img_ref = VerifiedImageRef(
            image_id=f"gen_img_{len(tree.images) + 1:02d}",
            src=str(dest),
            local_path=str(dest),
            filename=fname,
            caption=caption,
            width=w,
            height=h,
            section_id=sec.section_id,
        )
        sec.images.append(img_ref)
        tree.images.append(img_ref)

    compiled = convert_verified_to_canonical_and_xiumi(
        tree,
        compiler=compiler,
        theme_id=theme_id,
        image_src_mode=image_src_mode,
    )
    compiled["title"] = tree.title
    compiled["image_count"] = len(tree.images)
    return compiled
