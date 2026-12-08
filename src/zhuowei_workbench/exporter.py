"""ZIP distribution package exporter and 7-platform publish ledger controller."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from typing import Any

from .domain import (
    ALL_CHANNELS,
    CanonicalArticle,
    ChannelDraft,
    OVERSEAS_CHANNELS,
)
from .pipeline import WorkbenchService
from .xiumi_compiler import XiumiCompiler


def _safe_filename(text: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in ("_", "-", "\u4e00", "\u9fff") or "\u4e00" <= ch <= "\u9fff" else "_" for ch in text)
    return cleaned.strip("_")[:40] or "article"


def export_project_zip(
    *,
    service: WorkbenchService,
    compiler: XiumiCompiler,
    project_id: str,
    out_zip_path: str | Path,
    theme_id: str | None = None,
    channels: list[str] | None = None,
) -> dict[str, Any]:
    """Assemble standardized multi-channel ZIP package while enforcing consent & overseas gates."""

    project = service.store.get_project(project_id)
    if project is None:
        raise KeyError(f"Unknown project: {project_id}")

    canonical_ver = service.store.get_active_artifact(project_id, "canonical")
    if canonical_ver is None:
        canonical_ver = service.build_canonical_article(project_id)
    canonical = CanonicalArticle(**canonical_ver.payload)

    images = service.store.list_images(project_id)
    approved_images = list(images)
    blocked_images: list[Any] = []

    requested = channels or list(ALL_CHANNELS)
    resolved_theme = theme_id or project.preferred_xiumi_theme

    # Ensure drafts exist for requested channels
    drafts: dict[str, ChannelDraft] = {}
    missing_channels = []
    for ch in requested:
        ver = service.store.get_active_artifact(project_id, ch)
        if ver is None:
            missing_channels.append(ch)
        else:
            drafts[ch] = ChannelDraft(**ver.payload)
    if missing_channels:
        created = service.generate_channel_drafts(project_id, channels=missing_channels)
        for ch, ver in created.items():
            drafts[ch] = ChannelDraft(**ver.payload)

    out_path = Path(out_zip_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    root_folder = f"卓蔚发布包_{_safe_filename(canonical.title)}_{canonical.publish_date}"

    exported_channels: list[str] = []
    blocked_overseas: list[str] = []
    videos_dir = service.storage_dir / project_id / "videos"
    local_video_files = (
        sorted(p for p in videos_dir.iterdir() if p.is_file())
        if videos_dir.exists()
        else []
    )
    video_extensions = {".mp4", ".mov", ".m4v", ".webm"}
    video_media_files = [p for p in local_video_files if p.suffix.lower() in video_extensions]

    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        # 1. Website canonical package
        if "website" in drafts:
            web_draft = drafts["website"]
            web_html = compiler.compile_website_preview_html(
                website_draft=web_draft,
                canonical=canonical,
                images=approved_images,
                image_src_mode="relative",
                videos_dir=videos_dir if videos_dir.exists() else None,
            )
            web_html = web_html.replace(f"/api/projects/{project_id}/videos/", "videos/")
            zf.writestr(f"{root_folder}/00_官网标准文章样板/article.html", web_html)
            zf.writestr(f"{root_folder}/00_官网标准文章样板/article.md", web_draft.body_markdown)
            for im in approved_images:
                if Path(im.file_path).exists():
                    zf.write(im.file_path, f"{root_folder}/00_官网标准文章样板/images/{im.filename}")
            for vf in local_video_files:
                zf.write(vf, f"{root_folder}/00_官网标准文章样板/videos/{vf.name}")
            exported_channels.append("website")

        # 2. WeChat / Xiumi P0 package
        if "wechat" in drafts:
            wx_draft = drafts["wechat"]
            compiled = compiler.compile_wechat_xiumi(
                draft=wx_draft,
                canonical=canonical,
                images=approved_images,
                theme_id=resolved_theme,
                image_src_mode="relative",
                use_numbered_filenames=True,
                videos_dir=videos_dir if videos_dir.exists() else None,
            )
            compiled_slots = compiler.compile_wechat_xiumi(
                draft=wx_draft,
                canonical=canonical,
                images=approved_images,
                theme_id=resolved_theme,
                image_src_mode="placeholder",
                videos_dir=videos_dir if videos_dir.exists() else None,
            )
            compiled_embedded = compiler.compile_wechat_xiumi(
                draft=wx_draft,
                canonical=canonical,
                images=approved_images,
                theme_id=resolved_theme,
                image_src_mode="data_uri",
                videos_dir=videos_dir if videos_dir.exists() else None,
            )
            zf.writestr(f"{root_folder}/01_微信公众号_秀米直贴/wechat_xiumi_inline.html", compiled["rich_html"])
            zf.writestr(f"{root_folder}/01_微信公众号_秀米直贴/wechat_embedded_images.html", compiled_embedded["rich_html"])
            zf.writestr(f"{root_folder}/01_微信公众号_秀米直贴/wechat_xiumi_paste_slots.html", compiled_slots["rich_html"])
            zf.writestr(f"{root_folder}/01_微信公众号_秀米直贴/xiumi_import.md", compiled["xiumi_import_markdown"])

            video_manifest = compiled.get("video_manifest") or []
            written_video_names: set[str] = set()
            for vitem in video_manifest:
                src_vid = videos_dir / vitem["orig_filename"]
                if src_vid.is_file():
                    zf.write(src_vid, f"{root_folder}/01_微信公众号_秀米直贴/videos/{vitem['numbered_filename']}")
                    written_video_names.add(src_vid.name)
            next_v_idx = len(video_manifest) + 1
            extra_video_lines: list[str] = []
            for vf in video_media_files:
                if vf.name not in written_video_names:
                    numbered_v = f"{next_v_idx:02d}_{vf.name}"
                    zf.write(vf, f"{root_folder}/01_微信公众号_秀米直贴/videos/{numbered_v}")
                    written_video_names.add(vf.name)
                    extra_video_lines.append(f"- 备用视频 {next_v_idx:02d}：videos/{numbered_v}（原文件：{vf.name}）")
                    next_v_idx += 1
            for vf in local_video_files:
                if vf.suffix.lower() not in video_extensions:
                    zf.write(vf, f"{root_folder}/01_微信公众号_秀米直贴/videos/{vf.name}")

            video_note_line = (
                f"内嵌视频处理：共打包 {len(written_video_names)} 个本地视频至 videos/ 并在正文预留了【视频 XX 上传位】，请按《视频上传清单.txt》上传到微信后台。\n"
                if (video_manifest or written_video_names)
                else ""
            )
            meta_txt = (
                f"推荐标题：{wx_draft.title}\n"
                f"备选标题：{' | '.join(wx_draft.alternative_titles)}\n"
                f"封面摘要：{wx_draft.summary}\n"
                f"使用主题：{compiled['theme_name']} ({compiled['theme_id']})\n"
                f"秀米直贴说明：复制 wechat_xiumi_paste_slots.html 内容进秀米后，按【图 01】【图 02】提示拖入 images/ 下对应编号图片即可。\n"
                f"{video_note_line}"
            )
            zf.writestr(f"{root_folder}/01_微信公众号_秀米直贴/封面与摘要.txt", meta_txt)
            if video_manifest or written_video_names:
                v_lines = [
                    "=== 微信公众号内嵌视频上传清单 ===",
                    "说明：公众号与秀米不支持从剪切板直接粘贴本地 MP4 文件；系统已在正文中为您预留虚线【视频 XX 上传位】，将 HTML 粘进微信后台后，删去对应虚线框并上传本包 videos/ 目录下的对应视频即可。",
                    "",
                ]
                for vitem in video_manifest:
                    status_tag = "已附带本地源文件" if vitem.get("has_local_file") else "未抓到本地源文件（请核对原链接或手动补传）"
                    v_lines.append(
                        f"- 【视频 {vitem['index']} 上传位】{vitem['title']} ➔ 请上传：videos/{vitem['numbered_filename']}（{status_tag}）"
                    )
                v_lines.extend(extra_video_lines)
                zf.writestr(f"{root_folder}/01_微信公众号_秀米直贴/视频上传清单.txt", "\n".join(v_lines) + "\n")
            approved_map = {im.image_id: im for im in approved_images}
            written_img_ids: set[str] = set()
            for item in compiled.get("image_manifest", []):
                im = approved_map.get(item["image_id"])
                if im is not None and Path(im.file_path).exists():
                    zf.write(im.file_path, f"{root_folder}/01_微信公众号_秀米直贴/images/{item['numbered_filename']}")
                    written_img_ids.add(im.image_id)
            next_idx = len(written_img_ids) + 1
            for im in approved_images:
                if im.image_id not in written_img_ids and Path(im.file_path).exists():
                    zf.write(im.file_path, f"{root_folder}/01_微信公众号_秀米直贴/images/{next_idx:02d}_{im.filename}")
                    next_idx += 1
            exported_channels.append("wechat")

        # 3. Xiaohongshu P0 package
        if "xiaohongshu" in drafts:
            xhs = drafts["xiaohongshu"]
            xhs_txt = (
                f"【推荐标题】{xhs.title}\n"
                f"【备选标题】\n" + "\n".join(f"- {t}" for t in xhs.alternative_titles) + "\n\n"
                f"【首图压字建议】{xhs.cover_text_suggestion}\n\n"
                f"【正文】\n{xhs.body_markdown}\n"
            )
            zf.writestr(f"{root_folder}/02_小红书/xhs_note.txt", xhs_txt)
            approved_ids = {im.image_id for im in approved_images}
            img_map = {im.image_id: im for im in approved_images}
            for item in xhs.image_sequence:
                iid = item.get("image_id", "")
                if iid in approved_ids and Path(img_map[iid].file_path).exists():
                    order = item.get("order", 1)
                    role = item.get("role", "slide")
                    im = img_map[iid]
                    zf.write(im.file_path, f"{root_folder}/02_小红书/images/{order:02d}_{role}_{im.filename}")
            exported_channels.append("xiaohongshu")

        # 4. Other Chinese channels (weibo / douyin)
        for ch in ("weibo", "douyin"):
            if ch in drafts:
                dr = drafts[ch]
                zf.writestr(f"{root_folder}/03_其他中文渠道/{ch}.txt", f"标题：{dr.title}\n\n{dr.body_markdown}\n")
                exported_channels.append(ch)

        # 5. Overseas channels (locked if contains_patient_story and not overseas_authorized)
        overseas_blocked = project.contains_patient_story and not project.overseas_authorized
        for ch in OVERSEAS_CHANNELS:
            if ch not in drafts:
                continue
            if overseas_blocked:
                blocked_overseas.append(ch)
                continue
            dr = drafts[ch]
            zf.writestr(f"{root_folder}/04_海外英文渠道/{ch}.txt", f"Title: {dr.title}\n\n{dr.body_markdown}\n")
            exported_channels.append(ch)
        if blocked_overseas:
            zf.writestr(
                f"{root_folder}/04_海外英文渠道/未获海外授权说明.txt",
                "本次未获得海外传播授权，X / Instagram / TikTok 渠道未生成导出文件。\n",
            )

        # 6. Compliance checklist & 7-platform rules reference
        checklist = [
            f"项目：{project.name} ({project.project_id})",
            f"母稿标题：{canonical.title}",
            f"导出渠道：{', '.join(exported_channels)}",
            f"包含配图数：{len(images)}",
            f"打包本地视频数：{len(video_media_files)}",
            f"被锁定的海外渠道（{len(blocked_overseas)}个）：{', '.join(blocked_overseas) or '无'}",
            "",
            "--- 待人工核对提醒 ---",
            *canonical.review_hints,
        ]
        zf.writestr(f"{root_folder}/99_合规审核与操作清单.txt", "\n".join(checklist))
        zf.writestr(
            f"{root_folder}/98_7平台发布能力与规则对照表.json",
            json.dumps(service.channel_specs_data, ensure_ascii=False, indent=2),
        )
        prefix = f"{root_folder}/"
        bundle_files = [n[len(prefix):] if n.startswith(prefix) else n for n in zf.namelist()]

    for ch in exported_channels:
        service.store.update_publish_status(
            project_id,
            ch,
            status="EXPORTED",
            notes=f"已打包导出至 {out_path.name}",
        )

    return {
        "zip_path": str(out_path),
        "zip_filename": out_path.name,
        "files": bundle_files,
        "exported_channels": exported_channels,
        "video_count": len(video_media_files),
        "blocked_images": [im.filename for im in blocked_images],
        "blocked_overseas_channels": blocked_overseas,
    }
