"""CLI entrypoint: serve headless API, run real-docx demo, or run dataset eval."""

from __future__ import annotations

import argparse
import json
import os
import shutil
from pathlib import Path

from .api import run_server
from .eval_runner import run_dataset_evaluation
from .exporter import export_project_zip
from .pipeline import WorkbenchService
from .store import WorkbenchStore
from .web_renderer import render_website_article_html
from .web_skills import run_web_generation_pipeline
from .xiumi_compiler import XiumiCompiler
from .xiumi_importer import convert_verified_html_to_webpage


def _load_dotenv_if_present(project_root: Path) -> None:
    env_file = project_root / ".env"
    if not env_file.exists():
        return
    override_prefixes = ("ZHUOWEI_", "OPENAI_", "DEEPSEEK_")
    for line in env_file.read_text(encoding="utf-8").splitlines():
        ln = line.strip()
        if not ln or ln.startswith("#") or "=" not in ln:
            continue
        k, v = ln.split("=", 1)
        key = k.strip()
        val = v.strip()
        if key == "ZHUOWEI_OFFLINE_ONLY" and os.environ.get(key) == "1":
            continue
        if key.startswith(override_prefixes) and val:
            os.environ[key] = val
        else:
            os.environ.setdefault(key, val)


def main(argv: list[str] | None = None) -> int:
    project_root = Path(__file__).resolve().parents[2]
    _load_dotenv_if_present(project_root)

    parser = argparse.ArgumentParser(prog="zhuowei-workbench")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_serve = sub.add_parser("serve", help="Start headless REST API server")
    p_serve.add_argument("--host", default=os.getenv("ZHUOWEI_HOST", "127.0.0.1"))
    p_serve.add_argument(
        "--port",
        type=int,
        default=int(os.getenv("PORT") or os.getenv("ZHUOWEI_PORT") or "8780"),
    )
    p_serve.add_argument("--db", default=str(project_root / "var" / "zhuowei_workbench.sqlite3"))

    p_demo = sub.add_parser("demo-run", help="Run end-to-end smoke test on official 引进进展.docx")
    p_demo.add_argument("--theme", default="zhuowei_warm")
    p_demo.add_argument("--live", action="store_true", help="Use live LLM API instead of deterministic offline mode")

    p_eval = sub.add_parser("eval", help="Run alignment regression eval on 公益图文素材集")
    p_eval.add_argument(
        "--dataset",
        default=str(project_root.parent / "公益图文素材集"),
    )
    p_eval.add_argument("--limit", type=int, default=10)
    p_eval.add_argument("--live", action="store_true")

    p_web = sub.add_parser("build-web", help="Build polished official HTML5 webpages from official docx fixtures")
    p_web.add_argument("--out-dir", default=str(project_root / "var" / "web_outputs"))
    p_web.add_argument("--live", action="store_true", help="Use live OpenAI-compatible LLM skills if configured")

    p_import_xm = sub.add_parser("import-xiumi", help="Losslessly migrate Xiumi/WeChat HTML to official webpage HTML5")
    p_import_xm.add_argument("--input", required=True, help="Path to saved Xiumi or WeChat HTML file")
    p_import_xm.add_argument("--out", default=str(project_root / "var" / "web_outputs" / "xiumi_migrated.html"))
    p_import_xm.add_argument("--live", action="store_true", help="Use live LLM to infer lead summary & template tags")
    p_import_xm.add_argument("--download-images", action="store_true", help="Download remote images locally")

    args = parser.parse_args(argv)
    configs_dir = project_root / "configs"
    storage_dir = project_root / "var" / "storage"
    exports_dir = project_root / "var" / "exports"

    if args.cmd == "serve":
        store = WorkbenchStore(args.db)
        service = WorkbenchService(store=store, configs_dir=configs_dir, storage_dir=storage_dir)
        compiler = XiumiCompiler(configs_dir / "xiumi_themes.json")
        env_web = os.getenv("ZHUOWEI_WEB_DIR", "").strip()
        if env_web:
            web_dir = Path(env_web)
        elif (project_root / "zhuowei-demo" / "index.html").exists():
            web_dir = project_root / "zhuowei-demo"
        else:
            web_dir = project_root / "web"
        server = run_server(
            service=service,
            compiler=compiler,
            exports_dir=exports_dir,
            host=args.host,
            port=args.port,
            web_dir=web_dir,
        )
        print(f"Zhuowei Workbench listening on http://{args.host}:{args.port}/ (API: /api/health, provider={service.model_client.provider_name})")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
            store.close()
        return 0

    if args.cmd == "demo-run":
        db_path = project_root / "var" / "demo_smoke.sqlite3"
        if db_path.exists():
            db_path.unlink()
        store = WorkbenchStore(db_path)
        if not args.live:
            os.environ["ZHUOWEI_OFFLINE_ONLY"] = "1"
        service = WorkbenchService(store=store, configs_dir=configs_dir, storage_dir=storage_dir)
        compiler = XiumiCompiler(configs_dir / "xiumi_themes.json")
        docx_path = project_root / "fixtures" / "official_assets" / "图片和附件" / "引进进展.docx"

        proj = service.create_project(name="DravetⅢ期在研药物国内引进进展", input_mode="confirmed")
        ingested = service.ingest_from_files_or_text(proj.project_id, docx_path=docx_path)
        canonical_ver = service.build_canonical_article(proj.project_id)
        drafts = service.generate_channel_drafts(proj.project_id)
        zip_out = exports_dir / "demo_jinzhan_bundle.zip"
        exp = export_project_zip(
            service=service,
            compiler=compiler,
            project_id=proj.project_id,
            out_zip_path=zip_out,
            theme_id=args.theme,
        )
        tel = service.get_telemetry_summary(proj.project_id)
        print(
            json.dumps(
                {
                    "project_id": proj.project_id,
                    "images_extracted": len(ingested["images"]),
                    "tables_extracted": len(ingested["tables"]),
                    "canonical_paragraphs": len(canonical_ver.payload.get("paragraphs", [])),
                    "channels_generated": list(drafts.keys()),
                    "export": exp,
                    "telemetry_spans": tel["total_spans"],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        store.close()
        return 0

    if args.cmd == "eval":
        res = run_dataset_evaluation(
            dataset_root=args.dataset,
            configs_dir=configs_dir,
            work_dir=project_root / "var" / "eval_run",
            limit=args.limit,
            live=args.live,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "build-web":
        out_dir = Path(args.out_dir)
        assets_dir = out_dir / "assets"
        work_tmp_dir = out_dir / "_work_extracted"
        out_dir.mkdir(parents=True, exist_ok=True)
        assets_dir.mkdir(parents=True, exist_ok=True)

        official_dir = project_root / "fixtures" / "official_assets" / "图片和附件"
        logo_file = official_dir / "logo.png"
        if logo_file.exists():
            shutil.copy2(logo_file, assets_dir / "logo.png")

        targets = [
            (
                "interview",
                "20261115185958-G预定的会议-逐字稿文本-1.docx",
                "夜间陪护访谈_官网成品.html",
            ),
            (
                "jinzhan",
                "引进进展.docx",
                "引进进展_官网成品.html",
            ),
        ]

        report_items: list[dict[str, object]] = []
        for slug, docx_name, out_html_name in targets:
            src_docx = official_dir / docx_name
            if not src_docx.exists():
                raise FileNotFoundError(f"Missing official fixture: {src_docx}")
            res = run_web_generation_pipeline(
                project_root=project_root,
                docx_path=src_docx,
                work_images_dir=work_tmp_dir / slug,
                live=bool(args.live),
            )
            resolver: dict[str, str] = {}
            for m in res.image_matches:
                src_img = Path(m.file_path)
                if src_img.exists():
                    safe_name = f"{slug}_{src_img.name}"
                    shutil.copy2(src_img, assets_dir / safe_name)
                    resolver[m.image_id] = f"assets/{safe_name}"

            html_str = render_website_article_html(
                res,
                logo_src="assets/logo.png",
                image_src_resolver=resolver,
            )
            out_html = out_dir / out_html_name
            out_html.write_text(html_str, encoding="utf-8")

            report_items.append(
                {
                    "slug": slug,
                    "source_docx": docx_name,
                    "title": res.title,
                    "template_id": res.template_id,
                    "content_tags": res.content_tags,
                    "mode": res.mode,
                    "live_fallback_reason": res.live_fallback_reason,
                    "skills_used": res.skills_used,
                    "sections_count": len(res.sections),
                    "asr_fixes_count": len(res.fact_sheet.asr_fixes),
                    "clarity_reports": [c.model_dump() for c in res.clarity_reports],
                    "vision_reports": res.vision_reports,
                    "image_matches": [
                        {
                            "section_id": m.section_id,
                            "section_heading": m.section_heading,
                            "filename": m.filename,
                            "asset_src": resolver.get(m.image_id, ""),
                            "scene_type": m.scene_type,
                            "caption": m.caption,
                            "match_reason": m.match_reason,
                            "match_score": m.match_score,
                            "needs_name_confirm": m.needs_name_confirm,
                        }
                        for m in res.image_matches
                    ],
                    "unused_images": res.unused_images,
                    "output_html": str(out_html),
                }
            )

        report_path = out_dir / "pipeline_report.json"
        report_payload = {"articles": report_items}
        report_path.write_text(json.dumps(report_payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(
            json.dumps(
                {
                    "report_path": str(report_path),
                    "articles": [
                        {
                            "title": item["title"],
                            "mode": item["mode"],
                            "live_fallback_reason": item["live_fallback_reason"],
                            "sections_count": item["sections_count"],
                            "matched_images": len(item["image_matches"]),
                            "output_html": item["output_html"],
                        }
                        for item in report_items
                    ],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if args.cmd == "import-xiumi":
        src_html = Path(args.input).read_text(encoding="utf-8")
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        _, article, html_str = convert_verified_html_to_webpage(
            src_html,
            images_out_dir=out_path.parent / "assets",
            live=bool(args.live),
            download_remote_images=bool(args.download_images),
        )
        out_path.write_text(html_str, encoding="utf-8")
        print(
            json.dumps(
                {
                    "title": article.title,
                    "mode": article.mode,
                    "template_id": article.template_id,
                    "sections": len(article.sections),
                    "images": len(article.image_matches),
                    "output_html": str(out_path),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
