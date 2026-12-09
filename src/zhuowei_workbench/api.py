"""Headless JSON REST API server with CORS for decoupled frontend integration."""

from __future__ import annotations

import base64
import email.policy
import hmac
import io
import json
import mimetypes
import os
import threading
import zipfile
from collections import OrderedDict
from email.parser import BytesParser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

from .cover_generator import (
    DEFAULT_SEEDREAM_PROMPT,
    build_cover_prompt_parts,
    build_default_cover_prompt,
    generate_ai_cover_pair,
    generate_seedream_asset,
)
from .domain import AssetImage, CORE_P0_CHANNELS, CanonicalArticle, ChannelBlock, ChannelDraft
from .exporter import export_project_zip
from .pipeline import WorkbenchService
from .web_renderer import PRESET_TEMPLATES, render_website_article_html
from .web_skills import SkillRegistry, run_web_generation_pipeline
from .voiceover import (
    AUDIO_DIRECTOR_PRESETS,
    VOICE_PRESETS,
    build_seed_audio_prompt,
    extract_spoken_script,
    generate_director_voiceover,
    list_curated_inspirations,
    synthesize_edge_tts_mp3,
)
from .wechat_publisher import WeChatDraftPublisher, render_general_document_to_wechat
from .xiumi_compiler import XiumiCompiler
from .xiumi_importer import (
    compile_draft_to_webpage_html,
    convert_source_to_webpage,
    convert_verified_html_to_webpage,
    convert_verified_to_canonical_and_xiumi,
    fetch_wechat_article_url,
    import_source_into_workbench,
    import_verified_into_workbench,
    parse_docx_to_verified_tree,
    parse_markdown_to_verified_tree,
    parse_xiumi_or_wechat_html,
)


def create_headless_handler(
    service: WorkbenchService,
    compiler: XiumiCompiler,
    exports_dir: Path,
    web_dir: Path | None = None,
) -> type[BaseHTTPRequestHandler]:
    exports_dir.mkdir(parents=True, exist_ok=True)
    resolved_web_dir = web_dir.resolve() if (web_dir and web_dir.exists()) else None
    project_root = Path(service.configs_dir).parent
    skill_registry = SkillRegistry(project_root / "skills")
    _preview_cache: OrderedDict[tuple[Any, ...], Any] = OrderedDict()
    _preview_cache_lock = threading.Lock()
    _PREVIEW_CACHE_MAX = 64

    def _preview_cache_get(key: tuple[Any, ...]) -> Any:
        with _preview_cache_lock:
            val = _preview_cache.get(key)
            if val is not None:
                _preview_cache.move_to_end(key)
            return val

    def _preview_cache_put(key: tuple[Any, ...], value: Any) -> None:
        with _preview_cache_lock:
            _preview_cache[key] = value
            _preview_cache.move_to_end(key)
            while len(_preview_cache) > _PREVIEW_CACHE_MAX:
                _preview_cache.popitem(last=False)

    class HeadlessAPIHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_cors_headers(self) -> None:
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, PATCH, DELETE, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Access-Token, Range")
            self.send_header("Access-Control-Expose-Headers", "Content-Disposition, Content-Range, Content-Length")
            self.send_header("Access-Control-Max-Age", "86400")

        def _check_access_auth(self, *, path: str) -> bool:
            pwd = os.getenv("ZHUOWEI_ACCESS_PASSWORD", "").strip()
            if not pwd or path == "/api/health":
                return True

            token_hdr = (self.headers.get("X-Access-Token") or "").strip()
            if token_hdr and hmac.compare_digest(token_hdr, pwd):
                return True

            auth = (self.headers.get("Authorization") or "").strip()
            if auth.lower().startswith("bearer "):
                bearer_tok = auth[7:].strip()
                if hmac.compare_digest(bearer_tok, pwd):
                    return True
            elif auth.lower().startswith("basic "):
                try:
                    decoded = base64.b64decode(auth[6:].strip()).decode("utf-8")
                    basic_user, basic_pwd = decoded.split(":", 1)
                    expected_user = os.getenv("ZHUOWEI_ACCESS_USER", "zhuowei").strip()
                    user_ok = bool(basic_user.strip()) and (
                        not expected_user or basic_user == expected_user or len(basic_user.strip()) > 0
                    )
                    if user_ok and hmac.compare_digest(basic_pwd, pwd):
                        return True
                except Exception:
                    pass

            body = json.dumps({"error": "Unauthorized"}, ensure_ascii=False).encode("utf-8")
            self.send_response(HTTPStatus.UNAUTHORIZED)
            self._send_cors_headers()
            self.send_header("WWW-Authenticate", 'Basic realm="Zhuowei Workbench", charset="UTF-8"')
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return False

        def _send_json(self, status: int, payload: Any) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self._send_cors_headers()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _serve_file_with_range(self, target_asset: Path) -> None:
            file_size = target_asset.stat().st_size
            ext = target_asset.suffix.lower()
            ctype = mimetypes.guess_type(str(target_asset))[0] or (
                "video/mp4" if ext == ".mp4" else ("audio/wav" if ext == ".wav" else "application/octet-stream")
            )
            if ext == ".wav":
                ctype = "audio/wav"
            elif ext == ".mp3":
                ctype = "audio/mpeg"
            range_hdr = (self.headers.get("Range") or "").strip()
            if range_hdr.startswith("bytes=") and file_size > 0:
                spec = range_hdr[6:].split(",")[0].strip()
                start_s, _, end_s = spec.partition("-")
                start = int(start_s) if start_s else 0
                end = int(end_s) if end_s else (file_size - 1)
                start = max(0, min(start, file_size - 1))
                end = max(start, min(end, file_size - 1))
                length = end - start + 1
                with target_asset.open("rb") as fh:
                    fh.seek(start)
                    chunk = fh.read(length)
                self.send_response(206)
                self._send_cors_headers()
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
                self.send_header("Content-Length", str(len(chunk)))
                self.end_headers()
                self.wfile.write(chunk)
                return
            blob = target_asset.read_bytes()
            self.send_response(200)
            self._send_cors_headers()
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Content-Length", str(len(blob)))
            self.end_headers()
            self.wfile.write(blob)

        def _read_json_body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or "0")
            if length <= 0:
                return {}
            raw = self.rfile.read(length)
            return json.loads(raw.decode("utf-8"))

        def _read_multipart_form(self) -> tuple[dict[str, str], list[dict[str, Any]]]:
            length = int(self.headers.get("Content-Length") or "0")
            if length <= 0:
                return ({}, [])
            raw_body = self.rfile.read(length)
            ctype = self.headers.get("Content-Type") or "multipart/form-data"
            header_bytes = f"Content-Type: {ctype}\r\nMIME-Version: 1.0\r\n\r\n".encode("latin-1")
            msg = BytesParser(policy=email.policy.default).parsebytes(header_bytes + raw_body)
            fields: dict[str, str] = {}
            files: list[dict[str, Any]] = []
            for part in msg.iter_parts():
                name = part.get_param("name", header="content-disposition")
                if not name:
                    continue
                filename = part.get_filename()
                payload = part.get_payload(decode=True)
                if payload is None:
                    raw_val = part.get_payload()
                    payload = raw_val.encode("utf-8") if isinstance(raw_val, str) else b""
                if filename is not None:
                    files.append(
                        {
                            "field": name,
                            "filename": filename,
                            "content_type": part.get_content_type(),
                            "data": payload,
                        }
                    )
                else:
                    fields[name] = payload.decode("utf-8", errors="replace")
            return (fields, files)

        def do_OPTIONS(self) -> None:
            self.send_response(HTTPStatus.NO_CONTENT)
            self._send_cors_headers()
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"
            query = parse_qs(parsed.query)
            if not self._check_access_auth(path=path):
                return
            try:
                if path == "/api/health":
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "provider": service.model_client.provider_name,
                            "model": getattr(service.model_client, "text_model", "offline"),
                            "themes": compiler.list_themes(),
                            "style_theme_map": compiler.style_theme_map,
                            "wechat_draft_configured": WeChatDraftPublisher().configured,
                        },
                    )
                    return

                if path == "/api/themes":
                    self._send_json(
                        200,
                        {
                            "themes": compiler.themes,
                            "list": compiler.list_themes(),
                            "style_theme_map": compiler.style_theme_map,
                        },
                    )
                    return

                if path == "/api/specs":
                    self._send_json(
                        200,
                        {
                            "channels": service.channel_specs_data.get("channels", []),
                            "xiumi_themes": compiler.list_themes(),
                            "guardrails_version": service.guardrails.data.get("version", "1.0.0"),
                        },
                    )
                    return

                if path == "/api/skills":
                    self._send_json(200, {"skills": skill_registry.list_skills()})
                    return

                if path == "/api/inspirations":
                    ch_filter = query.get("channel", [""])[0]
                    persona_filter = query.get("persona", [""])[0]
                    self._send_json(
                        200,
                        {
                            "inspirations": list_curated_inspirations(channel=ch_filter, persona=persona_filter),
                            "presets": list(AUDIO_DIRECTOR_PRESETS.values()),
                            "note": "官方平台推荐算法/星图未向个人工具开放免授权检索接口，此处为精选有温度的公益/科普结构标杆。",
                        },
                    )
                    return

                if path == "/api/projects":
                    projects = [p.model_dump() for p in service.store.list_projects()]
                    self._send_json(200, {"projects": projects})
                    return

                parts = [seg for seg in path.split("/") if seg]
                if len(parts) >= 4 and parts[0] == "api" and parts[1] == "converted-assets":
                    run_id = "".join(c for c in parts[2] if c.isalnum() or c in ("-", "_"))
                    run_dir = (service.storage_dir / "_convert_runs" / run_id).resolve()
                    if not run_dir.exists():
                        self._send_json(404, {"error": "Converted run assets not found"})
                        return
                    if parts[3] == "bundle.zip":
                        html_file = run_dir / "index.html"
                        if not html_file.exists():
                            self._send_json(404, {"error": "Converted HTML not found"})
                            return
                        raw_html = html_file.read_text(encoding="utf-8")
                        rel_html = raw_html.replace(f"/api/converted-assets/{run_id}/", "")
                        zbuf = io.BytesIO()
                        with zipfile.ZipFile(zbuf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                            zf.writestr("index.html", rel_html.encode("utf-8"))
                            for folder in ("images", "videos"):
                                sub_dir = run_dir / folder
                                if sub_dir.exists():
                                    for fpath in sorted(sub_dir.iterdir()):
                                        if fpath.is_file():
                                            zf.write(fpath, arcname=f"{folder}/{fpath.name}")
                        zbytes = zbuf.getvalue()
                        self.send_response(200)
                        self._send_cors_headers()
                        self.send_header("Content-Type", "application/zip")
                        self.send_header("Content-Disposition", f'attachment; filename="zhuowei_{run_id}.zip"')
                        self.send_header("Content-Length", str(len(zbytes)))
                        self.end_headers()
                        self.wfile.write(zbytes)
                        return
                    rel_asset = "/".join(parts[3:])
                    target_asset = (run_dir / rel_asset).resolve()
                    if not target_asset.is_relative_to(run_dir) or not target_asset.is_file():
                        self._send_json(404, {"error": "Asset file not found"})
                        return
                    self._serve_file_with_range(target_asset)
                    return

                if len(parts) >= 3 and parts[0] == "api" and parts[1] == "projects":
                    project_id = parts[2]
                    project = service.store.get_project(project_id)
                    if project is None:
                        self._send_json(404, {"error": f"Project not found: {project_id}"})
                        return

                    if len(parts) == 3:
                        self._send_json(200, service.get_project_bundle(project_id))
                        return

                    sub = parts[3]
                    if sub == "videos" and len(parts) == 5:
                        videos_dir = (service.storage_dir / project_id / "videos").resolve()
                        target_vid = (videos_dir / parts[4]).resolve()
                        if not target_vid.is_relative_to(videos_dir) or not target_vid.is_file():
                            self._send_json(404, {"error": "Video file not found"})
                            return
                        self._serve_file_with_range(target_vid)
                        return
                    if sub == "exports" and len(parts) == 4:
                        self._send_json(200, {"exports": service.store.list_exports(project_id)})
                        return
                    if sub == "exports" and len(parts) == 6 and parts[5] == "download":
                        rec = service.store.get_export_record(project_id, parts[4])
                        if not rec or not rec.get("file_path"):
                            self._send_json(404, {"error": "Export file record not found"})
                            return
                        target_file = Path(rec["file_path"]).resolve()
                        allowed_roots = [exports_dir.resolve(), (service.storage_dir / project_id).resolve()]
                        if not any(target_file.is_relative_to(r) for r in allowed_roots) or not target_file.is_file():
                            self._send_json(404, {"error": "Exported file not found on disk"})
                            return
                        blob = target_file.read_bytes()
                        mime, _ = mimetypes.guess_type(target_file.name)
                        self.send_response(200)
                        self._send_cors_headers()
                        self.send_header("Content-Type", mime or "application/octet-stream")
                        self.send_header("Content-Disposition", f'attachment; filename="{target_file.name}"')
                        self.send_header("Content-Length", str(len(blob)))
                        self.end_headers()
                        self.wfile.write(blob)
                        return
                    if sub == "export" and len(parts) == 5 and parts[4] == "download":
                        zip_file = exports_dir / f"{project_id}_bundle.zip"
                        if not zip_file.exists():
                            self._send_json(404, {"error": "Export bundle not found; call POST /export first"})
                            return
                        blob = zip_file.read_bytes()
                        self.send_response(200)
                        self._send_cors_headers()
                        self.send_header("Content-Type", "application/zip")
                        self.send_header("Content-Disposition", f'attachment; filename="{zip_file.name}"')
                        self.send_header("Content-Length", str(len(blob)))
                        self.end_headers()
                        self.wfile.write(blob)
                        return
                    if sub == "audio" and len(parts) == 5 and parts[4] == "file":
                        raw_name = Path(query.get("name", [""])[0]).name
                        proj_dir = (service.storage_dir / project_id).resolve()
                        audio_file = (proj_dir / raw_name).resolve()
                        if not raw_name or not audio_file.is_relative_to(proj_dir) or not audio_file.is_file():
                            self._send_json(404, {"error": "Audio file not found"})
                            return
                        self._serve_file_with_range(audio_file)
                        return
                    if sub == "douyin" and len(parts) == 6 and parts[4] == "voiceover" and parts[5] == "audio":
                        voice = query.get("voice", ["zh-CN-XiaoxiaoNeural"])[0]
                        safe_voice = "".join(c for c in voice if c.isalnum() or c in ("-", "_")) or "zh-CN-XiaoxiaoNeural"
                        mp3_file = service.storage_dir / project_id / f"douyin_vo_{safe_voice}.mp3"
                        if not mp3_file.exists():
                            self._send_json(404, {"error": "Voiceover MP3 not found; call POST /douyin/voiceover first"})
                            return
                        blob = mp3_file.read_bytes()
                        self.send_response(200)
                        self._send_cors_headers()
                        self.send_header("Content-Type", "audio/mpeg")
                        self.send_header("Content-Disposition", f'inline; filename="{project_id}_douyin.mp3"')
                        self.send_header("Content-Length", str(len(blob)))
                        self.end_headers()
                        self.wfile.write(blob)
                        return
                    if sub == "xiumi":
                        theme_id = query.get("theme", [project.preferred_xiumi_theme])[0]
                        image_mode = query.get("image_mode", ["api_url"])[0]
                        if image_mode not in ("api_url", "data_uri", "placeholder", "relative"):
                            image_mode = "api_url"
                        canonical_ver = service.store.get_active_artifact(project_id, "canonical")
                        wechat_ver = service.store.get_active_artifact(project_id, "wechat")
                        website_ver = service.store.get_active_artifact(project_id, "website")
                        if not canonical_ver or not wechat_ver:
                            self._send_json(400, {"error": "Generate canonical and wechat drafts first"})
                            return

                        images = service.store.list_images(project_id)
                        videos_dir = service.storage_dir / project_id / "videos"
                        videos_sig = tuple(sorted(p.name for p in videos_dir.iterdir())) if videos_dir.exists() else ()
                        images_sig = tuple((im.image_id, im.approval_status, im.micro_label) for im in images)
                        cache_key = (
                            "xiumi",
                            project_id,
                            canonical_ver.version_no,
                            wechat_ver.version_no,
                            website_ver.version_no if website_ver else 0,
                            theme_id,
                            image_mode,
                            images_sig,
                            videos_sig,
                        )
                        cached_res = _preview_cache_get(cache_key)
                        if cached_res is not None:
                            self._send_json(200, cached_res)
                            return

                        canonical_obj = CanonicalArticle(**canonical_ver.payload)
                        wechat_obj = ChannelDraft(**wechat_ver.payload)
                        compiled = compiler.compile_wechat_xiumi(
                            draft=wechat_obj,
                            canonical=canonical_obj,
                            images=images,
                            theme_id=theme_id,
                            image_src_mode=image_mode,
                            project_id=project_id,
                            videos_dir=videos_dir if videos_dir.exists() else None,
                        )
                        preview_html = ""
                        if website_ver:
                            preview_html = compiler.compile_website_preview_html(
                                website_draft=ChannelDraft(**website_ver.payload),
                                canonical=canonical_obj,
                                images=images,
                                image_src_mode="api_url",
                                project_id=project_id,
                                videos_dir=videos_dir if videos_dir.exists() else None,
                            )
                        res_payload = {**compiled, "website_preview_html": preview_html}
                        _preview_cache_put(cache_key, res_payload)
                        self._send_json(200, res_payload)
                        return

                    if sub == "webpage":
                        template_id = query.get("template", [None])[0]
                        raw_flag = query.get("raw", ["0"])[0] in ("1", "true", "yes")
                        canonical_ver = service.store.get_active_artifact(project_id, "canonical")
                        website_ver = service.store.get_active_artifact(project_id, "website")
                        if not canonical_ver and not website_ver:
                            self._send_json(400, {"error": "Generate canonical or website draft first"})
                            return
                        images = service.store.list_images(project_id)
                        videos_dir = service.storage_dir / project_id / "videos"
                        videos_sig = tuple(sorted(p.name for p in videos_dir.iterdir())) if videos_dir.exists() else ()
                        images_sig = tuple((im.image_id, im.approval_status, im.micro_label) for im in images)
                        tpl_key = template_id or project.content_style or ""
                        cache_key = (
                            "webpage",
                            project_id,
                            canonical_ver.version_no if canonical_ver else 0,
                            website_ver.version_no if website_ver else 0,
                            tpl_key,
                            raw_flag,
                            images_sig,
                            videos_sig,
                        )
                        cached_res = _preview_cache_get(cache_key)
                        if cached_res is not None:
                            if raw_flag:
                                blob = cached_res
                                self.send_response(200)
                                self._send_cors_headers()
                                self.send_header("Content-Type", "text/html; charset=utf-8")
                                self.send_header("Cache-Control", "no-cache")
                                self.send_header("Content-Length", str(len(blob)))
                                self.end_headers()
                                self.wfile.write(blob)
                            else:
                                self._send_json(200, cached_res)
                            return

                        canonical_obj = (
                            CanonicalArticle(**canonical_ver.payload)
                            if canonical_ver
                            else CanonicalArticle(
                                title=project.raw_title or project.name,
                                summary="",
                                publish_date="2026-12-05",
                            )
                        )
                        if website_ver:
                            website_obj = ChannelDraft(**website_ver.payload)
                        else:
                            website_obj = ChannelDraft(
                                channel="website",
                                title=canonical_obj.title,
                                summary=canonical_obj.summary,
                                blocks=[
                                    ChannelBlock(
                                        block_type="paragraph",
                                        text=p.text,
                                        source_paragraph_ids=[p.paragraph_id],
                                    )
                                    for p in canonical_obj.paragraphs
                                ],
                            )
                        article_obj, html_out = compile_draft_to_webpage_html(
                            draft=website_obj,
                            canonical=canonical_obj,
                            images=images,
                            image_src_mode="api_url",
                            project_id=project_id,
                            template_override=template_id,
                        )
                        if raw_flag:
                            blob = html_out.encode("utf-8")
                            _preview_cache_put(cache_key, blob)
                            self.send_response(200)
                            self._send_cors_headers()
                            self.send_header("Content-Type", "text/html; charset=utf-8")
                            self.send_header("Cache-Control", "no-cache")
                            self.send_header("Content-Length", str(len(blob)))
                            self.end_headers()
                            self.wfile.write(blob)
                            return
                        json_res = {
                            "html": html_out,
                            "template_id": article_obj.template_id,
                            "templates": PRESET_TEMPLATES,
                            "title": article_obj.title,
                            "article": article_obj.model_dump(),
                        }
                        _preview_cache_put(cache_key, json_res)
                        self._send_json(200, json_res)
                        return

                    if sub == "telemetry":
                        self._send_json(200, service.get_telemetry_summary(project_id))
                        return

                    if sub == "images" and len(parts) == 6 and parts[5] == "file":
                        image_id = parts[4]
                        imgs = {im.image_id: im for im in service.store.list_images(project_id)}
                        img = imgs.get(image_id)
                        if img is None or not Path(img.file_path).exists():
                            self._send_json(404, {"error": "Image file not found"})
                            return
                        data = Path(img.file_path).read_bytes()
                        ctype = mimetypes.guess_type(img.file_path)[0] or "application/octet-stream"
                        self.send_response(200)
                        self._send_cors_headers()
                        self.send_header("Content-Type", ctype)
                        self.send_header("Cache-Control", "no-cache")
                        self.send_header("Content-Length", str(len(data)))
                        self.end_headers()
                        self.wfile.write(data)
                        return

                if not path.startswith("/api") and resolved_web_dir is not None:
                    rel = "index.html" if path == "/" else path.lstrip("/")
                    target_file = (resolved_web_dir / rel).resolve()
                    if target_file.is_relative_to(resolved_web_dir) and target_file.is_file():
                        data = target_file.read_bytes()
                        ctype = mimetypes.guess_type(str(target_file))[0] or "application/octet-stream"
                        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
                            ctype = f"{ctype}; charset=utf-8"
                        self.send_response(200)
                        self._send_cors_headers()
                        self.send_header("Content-Type", ctype)
                        self.send_header("Cache-Control", "no-cache")
                        self.send_header("Content-Length", str(len(data)))
                        self.end_headers()
                        self.wfile.write(data)
                        return

                self._send_json(404, {"error": f"Unknown route: {path}"})
            except Exception as exc:
                self._send_json(500, {"error": str(exc)})

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"
            if not self._check_access_auth(path=path):
                return
            try:
                ctype_hdr = (self.headers.get("Content-Type") or "").lower()
                parts = [seg for seg in path.split("/") if seg]
                if (
                    ctype_hdr.startswith("multipart/form-data")
                    and len(parts) == 4
                    and parts[0] == "api"
                    and parts[1] == "projects"
                    and parts[3] == "ingest"
                ):
                    project_id = parts[2]
                    fields, files = self._read_multipart_form()
                    uploads_dir = service.storage_dir / project_id / "uploads"
                    docx_path = fields.get("docx_path") or None
                    pdf_path = fields.get("pdf_path") or None
                    markdown_path = fields.get("markdown_path") or None
                    raw_title = str(fields.get("raw_title") or "")
                    extra_paths: list[str] = []

                    for f_item in files:
                        fname = Path(str(f_item.get("filename") or "uploaded.bin")).name
                        if not fname:
                            continue
                        uploads_dir.mkdir(parents=True, exist_ok=True)
                        saved_p = uploads_dir / fname
                        saved_p.write_bytes(f_item["data"])
                        ext = saved_p.suffix.lower()
                        if ext == ".docx":
                            docx_path = str(saved_p)
                        elif ext == ".pdf":
                            pdf_path = str(saved_p)
                        elif ext in (".md", ".markdown", ".txt"):
                            markdown_path = str(saved_p)
                            if not raw_title:
                                raw_title = saved_p.stem
                        elif ext in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
                            extra_paths.append(str(saved_p))

                    def _opt_bool(key: str) -> bool | None:
                        if key not in fields or fields[key] == "":
                            return None
                        return str(fields[key]).strip().lower() in ("1", "true", "yes", "on")

                    micro_labels = None
                    if fields.get("micro_labels"):
                        try:
                            micro_labels = json.loads(fields["micro_labels"])
                        except Exception:
                            micro_labels = None

                    res = service.ingest_from_files_or_text(
                        project_id,
                        docx_path=docx_path,
                        pdf_path=pdf_path,
                        markdown_path=markdown_path,
                        raw_text=fields.get("raw_text"),
                        raw_title=raw_title,
                        extra_image_paths=extra_paths or None,
                        micro_labels=micro_labels,
                        input_mode=fields.get("input_mode") or None,
                        contains_patient_story=_opt_bool("contains_patient_story"),
                        overseas_authorized=_opt_bool("overseas_authorized"),
                    )
                    self._send_json(200, res)
                    return

                body = self._read_json_body()
                if path == "/api/projects":
                    content_style = str(body.get("content_style") or body.get("template_id") or "interview_journal").strip()
                    proj = service.create_project(
                        name=str(body.get("name") or "未命名公益内容"),
                        input_mode=body.get("input_mode", "confirmed"),
                        contains_patient_story=bool(body.get("contains_patient_story", False)),
                        overseas_authorized=bool(body.get("overseas_authorized", False)),
                        content_style=content_style,
                        preferred_xiumi_theme=str(body.get("preferred_xiumi_theme") or "cyber_zen_clean"),
                    )
                    self._send_json(200, {"project": proj.model_dump()})
                    return

                if path == "/api/projects/from-fixture":
                    bundle = service.create_from_official_fixture(str(body.get("sample") or "A"))
                    self._send_json(200, bundle)
                    return

                if path == "/api/import/xiumi":
                    raw_html = str(body.get("html") or "")
                    if not raw_html.strip():
                        self._send_json(400, {"error": "Missing required field: html"})
                        return
                    target = str(body.get("target") or "webpage")
                    download_remote = bool(body.get("download_remote_images", False))
                    if target == "xiumi":
                        tree = parse_xiumi_or_wechat_html(raw_html, download_remote_images=False)
                        theme_id = str(body.get("theme_id") or "zhuowei_warm")
                        compiled = convert_verified_to_canonical_and_xiumi(tree, compiler=compiler, theme_id=theme_id)
                        self._send_json(200, {"verified_tree": tree.model_dump(), "xiumi": compiled})
                        return
                    if target == "project":
                        res = import_verified_into_workbench(
                            service,
                            raw_html=raw_html,
                            project_name=str(body.get("project_name") or ""),
                            channels=body.get("channels"),
                            download_remote_images=download_remote,
                        )
                        self._send_json(200, res)
                        return
                    # Default target == "webpage" (Path 2A lossless migration)
                    import_imgs_dir = service.storage_dir / "_xiumi_imports" / "images"
                    tree, article, html_str = convert_verified_html_to_webpage(
                        raw_html,
                        images_out_dir=import_imgs_dir,
                        live=bool(body.get("live", False)),
                        download_remote_images=download_remote,
                        template_override=body.get("template_id"),
                    )
                    self._send_json(
                        200,
                        {
                            "verified_tree": tree.model_dump(),
                            "article": article.model_dump(),
                            "html": html_str,
                        },
                    )
                    return

                if path == "/api/convert/webpage":
                    fmt = str(body.get("source_format") or "xiumi_html").strip().lower()
                    target = str(body.get("target") or "webpage").strip().lower()
                    download_remote = bool(body.get("download_remote_images", True))
                    raw_html = str(body.get("html") or "")
                    raw_markdown = str(body.get("markdown") or "")
                    wechat_url = str(body.get("url") or "").strip()
                    docx_path = body.get("docx_path")

                    # Auto-detect pasted mp.weixin.qq.com URL inside html/markdown
                    if not wechat_url:
                        cand = (raw_markdown or raw_html).strip()
                        if cand.startswith(("https://mp.weixin.qq.com/s", "http://mp.weixin.qq.com/s")) and "\n" not in cand:
                            wechat_url = cand
                            fmt = "wechat_url"

                    if not raw_markdown and body.get("file_base64") and fmt in ("markdown", "md"):
                        raw_b64 = str(body["file_base64"])
                        if "," in raw_b64 and raw_b64.startswith("data:"):
                            raw_b64 = raw_b64.split(",", 1)[1]
                        raw_markdown = base64.b64decode(raw_b64).decode("utf-8")

                    if body.get("docx_base64") and fmt == "docx":
                        uploads_dir = service.storage_dir / "_convert_uploads"
                        uploads_dir.mkdir(parents=True, exist_ok=True)
                        raw_b64 = str(body["docx_base64"])
                        if "," in raw_b64 and raw_b64.startswith("data:"):
                            raw_b64 = raw_b64.split(",", 1)[1]
                        fname = Path(str(body.get("file_name") or f"upload_{uuid4().hex[:6]}.docx")).name
                        saved_docx = uploads_dir / fname
                        saved_docx.write_bytes(base64.b64decode(raw_b64))
                        docx_path = str(saved_docx)

                    if fmt == "wechat_url" and not wechat_url:
                        self._send_json(400, {"error": "Missing required field: url"})
                        return
                    if fmt in ("xiumi", "xiumi_html", "wechat", "wechat_html", "html") and not raw_html.strip():
                        self._send_json(400, {"error": "Missing required field: html"})
                        return
                    if fmt in ("markdown", "md") and not raw_markdown.strip():
                        self._send_json(400, {"error": "Missing required field: markdown"})
                        return
                    if fmt == "docx" and not docx_path:
                        self._send_json(400, {"error": "Missing required field: docx_base64 or docx_path"})
                        return

                    if target == "project":
                        res = import_source_into_workbench(
                            service,
                            source_format=fmt,
                            raw_html=raw_html,
                            raw_markdown=raw_markdown,
                            docx_path=docx_path,
                            wechat_url=wechat_url,
                            project_name=str(body.get("project_name") or ""),
                            channels=body.get("channels"),
                            download_remote_images=download_remote,
                        )
                        self._send_json(200, res)
                        return

                    run_id = uuid4().hex[:10]
                    run_root = service.storage_dir / "_convert_runs" / run_id
                    import_imgs_dir = run_root / "images"
                    import_vids_dir = run_root / "videos"
                    asset_url_prefix = f"/api/converted-assets/{run_id}"
                    if target == "xiumi":
                        if fmt == "wechat_url":
                            fetched = fetch_wechat_article_url(wechat_url)
                            tree = parse_xiumi_or_wechat_html(
                                fetched["content_html"],
                                images_out_dir=import_imgs_dir,
                                videos_out_dir=import_vids_dir,
                                download_remote_images=download_remote,
                                title_override=fetched.get("title", ""),
                                publish_date_override=fetched.get("publish_date", ""),
                                videos_meta=fetched.get("videos_meta") or {},
                                asset_url_prefix=asset_url_prefix,
                            )
                        elif fmt in ("markdown", "md"):
                            tree = parse_markdown_to_verified_tree(
                                raw_markdown,
                                images_out_dir=import_imgs_dir,
                                download_remote_images=download_remote,
                            )
                        elif fmt == "docx":
                            tree = parse_docx_to_verified_tree(docx_path, images_out_dir=import_imgs_dir)
                        else:
                            tree = parse_xiumi_or_wechat_html(
                                raw_html,
                                images_out_dir=import_imgs_dir,
                                videos_out_dir=import_vids_dir,
                                download_remote_images=download_remote,
                                asset_url_prefix=asset_url_prefix,
                            )
                        theme_id = str(body.get("theme_id") or "cyber_zen_clean")
                        compiled = convert_verified_to_canonical_and_xiumi(tree, compiler=compiler, theme_id=theme_id)
                        self._send_json(200, {"verified_tree": tree.model_dump(), "xiumi": compiled})
                        return

                    tpl_req = body.get("template_id")
                    use_live = bool(body["live"]) if "live" in body else True
                    tree, article, html_str = convert_source_to_webpage(
                        source_format=fmt,
                        raw_html=raw_html,
                        raw_markdown=raw_markdown,
                        docx_path=docx_path,
                        wechat_url=wechat_url,
                        images_out_dir=import_imgs_dir,
                        videos_out_dir=import_vids_dir,
                        asset_url_prefix=asset_url_prefix,
                        download_remote_images=download_remote,
                        template_override=str(tpl_req) if tpl_req else "official_plain",
                        live=use_live,
                    )
                    run_root.mkdir(parents=True, exist_ok=True)
                    (run_root / "index.html").write_text(html_str, encoding="utf-8")
                    has_videos = any(bool(s.videos) for s in tree.sections)
                    has_local_videos = any(bool(v.local_path) for s in tree.sections for v in s.videos)
                    self._send_json(
                        200,
                        {
                            "run_id": run_id,
                            "verified_tree": tree.model_dump(),
                            "article": article.model_dump(),
                            "html": html_str,
                            "has_videos": has_videos,
                            "has_local_videos": has_local_videos,
                            "zip_download_url": f"/api/converted-assets/{run_id}/bundle.zip",
                            "detected_input_mode": tree.detected_input_mode,
                            "template_options": PRESET_TEMPLATES,
                        },
                    )
                    return

                if path == "/api/wechat/render-general":
                    fmt = str(body.get("source_format") or "markdown").strip().lower()
                    content = str(body.get("content") or body.get("markdown") or body.get("html") or "")
                    theme_id = str(body.get("theme_id") or "zhuowei_warm").strip()
                    title_override = str(body.get("title") or "").strip()
                    docx_path = body.get("docx_path")
                    if body.get("docx_base64") and fmt == "docx":
                        uploads_dir = service.storage_dir / "_wechat_general_uploads"
                        uploads_dir.mkdir(parents=True, exist_ok=True)
                        raw_b64 = str(body["docx_base64"])
                        if "," in raw_b64 and raw_b64.startswith("data:"):
                            raw_b64 = raw_b64.split(",", 1)[1]
                        fname = Path(str(body.get("file_name") or f"doc_{uuid4().hex[:6]}.docx")).name
                        saved_docx = uploads_dir / fname
                        saved_docx.write_bytes(base64.b64decode(raw_b64))
                        docx_path = str(saved_docx)
                    work_dir = service.storage_dir / "_wechat_general" / uuid4().hex[:8]
                    res = render_general_document_to_wechat(
                        compiler=compiler,
                        work_dir=work_dir,
                        source_format=fmt,
                        content=content,
                        docx_path=docx_path,
                        title=title_override,
                        theme_id=theme_id,
                        uploaded_images=body.get("uploaded_images") or [],
                        image_src_mode=str(body.get("image_mode") or "data_uri"),
                    )
                    self._send_json(200, res)
                    return

                parts = [seg for seg in path.split("/") if seg]
                if len(parts) == 5 and parts[0] == "api" and parts[1] == "projects":
                    project_id = parts[2]
                    section, sub_action = parts[3], parts[4]
                    if section == "wechat" and sub_action == "push-draft":
                        project = service.store.get_project(project_id)
                        if project is None:
                            self._send_json(404, {"error": f"Project not found: {project_id}"})
                            return
                        publisher = WeChatDraftPublisher()
                        if not publisher.configured:
                            self._send_json(
                                400,
                                {
                                    "ok": False,
                                    "configured": False,
                                    "error": "未配置 WECHAT_APP_ID / WECHAT_APP_SECRET。可先使用「带图复制到公众号/秀米」，或在 .env 中配置公众号开发者凭据后推送至草稿箱。",
                                },
                            )
                            return
                        canonical_ver = service.store.get_active_artifact(project_id, "canonical")
                        wechat_ver = service.store.get_active_artifact(project_id, "wechat")
                        if not canonical_ver or not wechat_ver:
                            self._send_json(400, {"error": "请先生成母稿与公众号草稿"})
                            return
                        res = publisher.push_draft(
                            draft=ChannelDraft(**wechat_ver.payload),
                            canonical=CanonicalArticle(**canonical_ver.payload),
                            images=service.store.list_images(project_id),
                            compiler=compiler,
                            theme_id=str(body.get("theme_id") or project.preferred_xiumi_theme),
                        )
                        self._send_json(200, res)
                        return
                    if (section == "douyin" and sub_action == "voiceover") or (section == "audio" and sub_action == "generate"):
                        req_channel = str(body.get("channel") or ("douyin" if section == "douyin" else "douyin")).strip()
                        ch_ver = service.store.get_active_artifact(project_id, req_channel)
                        if not ch_ver:
                            self._send_json(400, {"error": f"请先生成 {req_channel} 渠道草稿"})
                            return
                        ch_draft = ChannelDraft(**ch_ver.payload)
                        spoken = str(body.get("text") or "").strip() or extract_spoken_script(ch_draft)
                        preset_id = str(
                            body.get("preset_id") or ("tiktok_en_empathy" if req_channel == "tiktok" else "parent_story")
                        ).strip()
                        custom_prompt = str(body.get("director_prompt") or "").strip()
                        if body.get("preview_prompt_only"):
                            p_info = build_seed_audio_prompt(
                                spoken,
                                preset_id=preset_id,
                                channel=req_channel,
                                custom_prompt=custom_prompt,
                            )
                            self._send_json(
                                200,
                                {
                                    "ok": True,
                                    "preview_only": True,
                                    "channel": req_channel,
                                    "spoken_script": spoken,
                                    "presets": [v for v in AUDIO_DIRECTOR_PRESETS.values() if v["channel"] == req_channel],
                                    **p_info,
                                },
                            )
                            return

                        out_dir = service.storage_dir / project_id
                        res = generate_director_voiceover(
                            draft=ch_draft,
                            out_dir=out_dir,
                            preset_id=preset_id,
                            channel=req_channel,
                            custom_text=spoken,
                            custom_prompt=custom_prompt,
                            engine=str(body.get("engine") or "auto"),
                            speech_rate=int(body.get("speech_rate") or 0),
                            voice=str(body.get("voice") or ""),
                        )
                        fname = Path(res["audio_path"]).name
                        res["audio_url"] = f"/api/projects/{project_id}/audio/file?name={fname}"
                        res["voice_presets"] = VOICE_PRESETS
                        res["presets"] = [v for v in AUDIO_DIRECTOR_PRESETS.values() if v["channel"] == req_channel]
                        self._send_json(200, res)
                        return
                    if section == "xiaohongshu" and sub_action == "seedream":
                        project = service.store.get_project(project_id)
                        if project is None:
                            self._send_json(404, {"error": f"Project not found: {project_id}"})
                            return
                        res = generate_seedream_asset(
                            storage_dir=service.storage_dir,
                            project_id=project_id,
                            prompt=str(body.get("prompt") or ""),
                            size=str(body.get("size") or "2K"),
                            output_format=str(body.get("output_format") or "png"),
                            background=str(body.get("background") or "transparent"),
                            watermark=bool(body.get("watermark", True)),
                            allow_live=bool(body.get("allow_live", False)),
                        )
                        saved = service.store.add_project_image(project_id, res["asset"])
                        self._send_json(
                            200,
                            {
                                "ok": True,
                                "engine": res["engine"],
                                "prompt_used": res["prompt_used"],
                                "default_prompt": res["default_prompt"],
                                "background": res["background"],
                                "size": res["size"],
                                "image_id": saved.image_id,
                                "url": f"/api/projects/{project_id}/images/{saved.image_id}/file",
                                "width": saved.width,
                                "height": saved.height,
                            },
                        )
                        return
                    if section == "xiaohongshu" and sub_action == "cards":
                        tpl = str(body.get("template") or "editorial_list").strip()
                        thm = str(body.get("theme") or "rose_journal").strip()
                        ver = service.regenerate_xiaohongshu_cards(project_id, template=tpl, theme=thm)
                        self._send_json(
                            200,
                            {
                                "ok": True,
                                "artifact": ver.model_dump(),
                                "cards": ver.payload.get("cards", []),
                                "card_template": ver.payload.get("card_template", tpl),
                                "card_theme": ver.payload.get("card_theme", thm),
                            },
                        )
                        return
                    if section == "covers" and sub_action == "generate":
                        project = service.store.get_project(project_id)
                        if project is None:
                            self._send_json(404, {"error": f"Project not found: {project_id}"})
                            return
                        canonical_ver = service.store.get_active_artifact(project_id, "canonical")
                        channel = str(body.get("channel") or "wechat").strip()
                        ch_ver = service.store.get_active_artifact(project_id, channel)
                        ch_title = (
                            (ch_ver.payload.get("title") if ch_ver else "")
                            or (canonical_ver.payload.get("title") if canonical_ver else "")
                            or project.raw_title
                            or project.name
                        )
                        ch_summary = (
                            (ch_ver.payload.get("summary") if ch_ver else "")
                            or (canonical_ver.payload.get("summary") if canonical_ver else "")
                            or ""
                        )
                        c_style = getattr(project, "content_style", "interview_journal") or "interview_journal"
                        pair = generate_ai_cover_pair(
                            storage_dir=service.storage_dir,
                            project_id=project_id,
                            title=str(ch_title),
                            summary=str(ch_summary),
                            prompt=str(body.get("prompt") or ""),
                            style_prompt=str(body.get("style_prompt") or ""),
                            content_prompt=str(body.get("content_prompt") or ""),
                            channel=channel,
                            content_style=c_style,
                            variant_index=int(body.get("variant_index") or 0),
                            source_images=service.store.list_images(project_id),
                            allow_live=bool(body.get("allow_live", False)),
                        )
                        l_saved = service.store.add_project_image(project_id, pair["landscape"]["asset"])
                        p_saved = service.store.add_project_image(project_id, pair["portrait"]["asset"])
                        parts_def = build_cover_prompt_parts(
                            title=str(ch_title),
                            summary=str(ch_summary),
                            channel=channel,
                            content_style=c_style,
                        )
                        self._send_json(
                            200,
                            {
                                "ok": True,
                                "engine": pair["engine"],
                                "style_prompt": pair["style_prompt"],
                                "content_prompt": pair["content_prompt"],
                                "default_style_prompt": parts_def["style_prompt"],
                                "default_content_prompt": parts_def["content_prompt"],
                                "seedream_default_prompt": DEFAULT_SEEDREAM_PROMPT,
                                "prompt_used": pair["prompt_used"],
                                "default_prompt": parts_def["combined_prompt"],
                                "landscape": {
                                    "image_id": l_saved.image_id,
                                    "url": f"/api/projects/{project_id}/images/{l_saved.image_id}/file",
                                    "width": l_saved.width,
                                    "height": l_saved.height,
                                    "ratio": "4:3",
                                },
                                "portrait": {
                                    "image_id": p_saved.image_id,
                                    "url": f"/api/projects/{project_id}/images/{p_saved.image_id}/file",
                                    "width": p_saved.width,
                                    "height": p_saved.height,
                                    "ratio": "3:4",
                                },
                            },
                        )
                        return

                if len(parts) == 4 and parts[0] == "api" and parts[1] == "projects":
                    project_id = parts[2]
                    action = parts[3]

                    if action == "ingest":
                        docx_path = body.get("docx_path")
                        pdf_path = body.get("pdf_path")
                        uploads_dir = service.storage_dir / project_id / "uploads"
                        if body.get("docx_base64"):
                            uploads_dir.mkdir(parents=True, exist_ok=True)
                            raw_b64 = str(body["docx_base64"])
                            if "," in raw_b64 and raw_b64.startswith("data:"):
                                raw_b64 = raw_b64.split(",", 1)[1]
                            fname = Path(str(body.get("file_name") or "uploaded.docx")).name
                            target_docx = uploads_dir / fname
                            target_docx.write_bytes(base64.b64decode(raw_b64))
                            docx_path = str(target_docx)
                        if body.get("pdf_base64"):
                            uploads_dir.mkdir(parents=True, exist_ok=True)
                            raw_b64 = str(body["pdf_base64"])
                            if "," in raw_b64 and raw_b64.startswith("data:"):
                                raw_b64 = raw_b64.split(",", 1)[1]
                            fname = Path(str(body.get("file_name") or "uploaded.pdf")).name
                            target_pdf = uploads_dir / fname
                            target_pdf.write_bytes(base64.b64decode(raw_b64))
                            pdf_path = str(target_pdf)

                        extra_paths = list(body.get("extra_image_paths") or [])
                        for item in body.get("uploaded_images") or []:
                            uploads_dir.mkdir(parents=True, exist_ok=True)
                            raw_b64 = str(item.get("base64") or "")
                            if "," in raw_b64 and raw_b64.startswith("data:"):
                                raw_b64 = raw_b64.split(",", 1)[1]
                            iname = Path(str(item.get("filename") or "upload.png")).name
                            ip = uploads_dir / iname
                            ip.write_bytes(base64.b64decode(raw_b64))
                            extra_paths.append(str(ip))

                        res = service.ingest_from_files_or_text(
                            project_id,
                            docx_path=docx_path,
                            pdf_path=pdf_path,
                            markdown_path=body.get("markdown_path"),
                            raw_text=body.get("raw_text"),
                            raw_title=str(body.get("raw_title") or ""),
                            extra_image_paths=extra_paths or None,
                            micro_labels=body.get("micro_labels"),
                            input_mode=body.get("input_mode"),
                            contains_patient_story=body.get("contains_patient_story"),
                            overseas_authorized=body.get("overseas_authorized"),
                        )
                        self._send_json(200, res)
                        return

                    if action == "canonical":
                        ver = service.build_canonical_article(project_id)
                        self._send_json(200, {"canonical": ver.model_dump()})
                        return

                    if action == "drafts":
                        requested_channels = body.get("channels")
                        if requested_channels is None and not body.get("all_channels"):
                            requested_channels = list(CORE_P0_CHANNELS)
                        versions = service.generate_channel_drafts(
                            project_id, channels=requested_channels
                        )
                        self._send_json(
                            200, {"drafts": {ch: v.model_dump() for ch, v in versions.items()}}
                        )
                        return

                    if action == "exports":
                        project = service.store.get_project(project_id)
                        if project is None:
                            self._send_json(404, {"error": f"Project not found: {project_id}"})
                            return
                        rec = service.store.record_export(
                            project_id,
                            channel=str(body.get("channel") or "all"),
                            export_type=str(body.get("export_type") or "client_export"),
                            title=str(body.get("title") or "渠道导出"),
                            filename=str(body.get("filename") or ""),
                            download_url=str(body.get("download_url") or ""),
                            size_bytes=int(body.get("size_bytes") or 0),
                            summary=str(body.get("summary") or ""),
                            meta=dict(body.get("meta") or {}) if isinstance(body.get("meta"), dict) else {},
                        )
                        self._send_json(200, {"ok": True, "export": rec})
                        return

                    if action == "export":
                        export_id = f"exp_{uuid4().hex[:12]}"
                        archived_zip = exports_dir / f"{project_id}_{export_id}.zip"
                        zip_file = exports_dir / f"{project_id}_bundle.zip"
                        req_channels = body.get("channels")
                        result = export_project_zip(
                            service=service,
                            compiler=compiler,
                            project_id=project_id,
                            out_zip_path=archived_zip,
                            theme_id=body.get("theme_id"),
                            channels=req_channels,
                        )
                        zip_bytes = archived_zip.read_bytes()
                        zip_file.write_bytes(zip_bytes)
                        rec_channel = (
                            str(req_channels[0])
                            if isinstance(req_channels, list) and len(req_channels) == 1
                            else "all"
                        )
                        exported_chs = result.get("exported_channels", [])
                        rec_title = (
                            f"{rec_channel} 单渠道发布包 (.zip)"
                            if rec_channel != "all"
                            else "全渠道发布包 (.zip)"
                        )
                        rec = service.store.record_export(
                            project_id,
                            export_id=export_id,
                            channel=rec_channel,
                            export_type="channel_zip" if rec_channel != "all" else "publish_zip",
                            title=rec_title,
                            filename=archived_zip.name,
                            download_url=f"/api/projects/{project_id}/exports/{export_id}/download",
                            file_path=str(archived_zip),
                            size_bytes=len(zip_bytes),
                            summary=f"包含 {len(exported_chs)} 个平台 · 主题 {result.get('theme_id', '')}",
                            meta={"exported_channels": exported_chs, "theme_id": result.get("theme_id", "")},
                        )
                        if body.get("return_binary"):
                            self.send_response(200)
                            self._send_cors_headers()
                            self.send_header("Content-Type", "application/zip")
                            self.send_header("Content-Disposition", f'attachment; filename="{archived_zip.name}"')
                            self.send_header("Content-Length", str(len(zip_bytes)))
                            self.end_headers()
                            self.wfile.write(zip_bytes)
                            return
                        result["export_record"] = rec
                        result["download_url"] = rec["download_url"]
                        self._send_json(200, result)
                        return

                    if action == "images":
                        project = service.store.get_project(project_id)
                        if project is None:
                            self._send_json(404, {"error": f"Project not found: {project_id}"})
                            return
                        raw_b64 = str(body.get("base64") or "").strip()
                        if not raw_b64:
                            self._send_json(400, {"error": "Missing required field: base64"})
                            return
                        if "," in raw_b64 and raw_b64.startswith("data:"):
                            raw_b64 = raw_b64.split(",", 1)[1]
                        try:
                            blob = base64.b64decode(raw_b64)
                        except Exception:
                            self._send_json(400, {"error": "Invalid base64 image payload"})
                            return
                        orig_name = Path(str(body.get("filename") or "image.png")).name
                        safe_stem = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in Path(orig_name).stem)[:32] or "img"
                        ext = Path(orig_name).suffix.lower()
                        if ext not in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
                            ext = ".png"
                        img_id = f"img_{uuid4().hex[:8]}"
                        saved_filename = f"{safe_stem}_{img_id[-4:]}{ext}"
                        images_dir = service.storage_dir / project_id / "images"
                        images_dir.mkdir(parents=True, exist_ok=True)
                        saved_path = images_dir / saved_filename
                        saved_path.write_bytes(blob)

                        try:
                            from PIL import Image as PILImage

                            with PILImage.open(saved_path) as pim:
                                w, h = pim.size
                        except Exception:
                            saved_path.unlink(missing_ok=True)
                            self._send_json(400, {"error": "Decoded file is not a valid image"})
                            return

                        caption = str(body.get("caption") or "").strip()
                        asset = AssetImage(
                            image_id=img_id,
                            project_id=project_id,
                            filename=saved_filename,
                            file_path=str(saved_path),
                            width=w,
                            height=h,
                            scene_type="general",
                            visual_summary=caption or Path(orig_name).stem,
                            micro_label=caption,
                            approval_status="APPROVED",
                            has_clear_face=False,
                        )
                        saved_img = service.store.add_project_image(project_id, asset)
                        self._send_json(
                            200,
                            {
                                "image": saved_img.model_dump(),
                                "url": f"/api/projects/{project_id}/images/{saved_img.image_id}/file",
                            },
                        )
                        return

                    if action == "webpage":
                        project = service.store.get_project(project_id)
                        if project is None:
                            self._send_json(404, {"error": f"Project not found: {project_id}"})
                            return
                        work_imgs_dir = service.storage_dir / project_id / "web_assets"
                        live_flag = bool(body.get("live", True))
                        if body.get("docx_path") or body.get("raw_text") is not None:
                            result = run_web_generation_pipeline(
                                project_root=project_root,
                                docx_path=body.get("docx_path"),
                                raw_text=body.get("raw_text"),
                                raw_title=str(body.get("raw_title") or project.raw_title or project.name),
                                work_images_dir=work_imgs_dir,
                                live=live_flag,
                            )
                            resolver = {m.image_id: f"assets/{Path(m.file_path).name}" for m in result.image_matches}
                        else:
                            stored_images = service.store.list_images(project_id)
                            result = run_web_generation_pipeline(
                                project_root=project_root,
                                preloaded_paragraphs=project.raw_paragraphs,
                                preloaded_tables=project.tables,
                                preloaded_images=stored_images,
                                raw_title=str(body.get("raw_title") or project.raw_title or project.name),
                                work_images_dir=work_imgs_dir,
                                live=live_flag,
                            )
                            resolver = {
                                im.image_id: f"/api/projects/{project_id}/images/{im.image_id}/file"
                                for im in stored_images
                            }
                        html_str = render_website_article_html(
                            result,
                            logo_src="/assets/images/logo.png" if resolved_web_dir else "assets/logo.png",
                            image_src_resolver=resolver,
                            template_override=body.get("template_id"),
                        )
                        self._send_json(200, {"article": result.model_dump(), "html": html_str})
                        return

                self._send_json(404, {"error": f"Unknown POST route: {path}"})
            except KeyError as exc:
                self._send_json(404, {"error": str(exc)})
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            except Exception as exc:
                self._send_json(500, {"error": str(exc)})

        def do_PUT(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"
            if not self._check_access_auth(path=path):
                return
            try:
                body = self._read_json_body()
                parts = [seg for seg in path.split("/") if seg]
                if len(parts) == 5 and parts[0] == "api" and parts[1] == "projects":
                    project_id, section, target = parts[2], parts[3], parts[4]
                    if section == "drafts":
                        ver = service.save_human_revision(
                            project_id,
                            target,
                            payload=body.get("payload", body),
                            confirm=bool(body.get("confirm", True)),
                        )
                        self._send_json(200, {"artifact": ver.model_dump()})
                        return
                    if section == "ledger":
                        task = service.store.update_publish_status(
                            project_id,
                            target,
                            status=body["status"],
                            failure_reason=str(body.get("failure_reason", "")),
                            notes=str(body.get("notes", "")),
                        )
                        self._send_json(200, {"ledger_item": task.model_dump()})
                        return
                    if section == "images":
                        updated = service.store.update_image_metadata(
                            project_id,
                            target,
                            micro_label=body.get("micro_label"),
                            approval_status=body.get("approval_status"),
                            scene_type=body.get("scene_type"),
                            visual_summary=body.get("visual_summary"),
                            has_clear_face=body.get("has_clear_face"),
                        )
                        self._send_json(200, {"image": updated.model_dump()})
                        return
                if len(parts) == 4 and parts[0] == "api" and parts[1] == "projects" and parts[3] == "settings":
                    proj = service.store.update_project_settings(
                        parts[2],
                        overseas_authorized=body.get("overseas_authorized"),
                        contains_patient_story=body.get("contains_patient_story"),
                        preferred_xiumi_theme=body.get("preferred_xiumi_theme"),
                    )
                    self._send_json(200, {"project": proj.model_dump()})
                    return

                self._send_json(404, {"error": f"Unknown PUT route: {path}"})
            except KeyError as exc:
                self._send_json(404, {"error": str(exc)})
            except Exception as exc:
                self._send_json(500, {"error": str(exc)})

    return HeadlessAPIHandler


def run_server(
    *,
    service: WorkbenchService,
    compiler: XiumiCompiler,
    exports_dir: Path,
    host: str = "127.0.0.1",
    port: int = 8780,
    web_dir: Path | None = None,
) -> ThreadingHTTPServer:
    handler_cls = create_headless_handler(service, compiler, exports_dir, web_dir=web_dir)
    server = ThreadingHTTPServer((host, port), handler_cls)
    server.daemon_threads = True
    return server
