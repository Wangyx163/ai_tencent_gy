from __future__ import annotations

import base64
import io
import json
import os
import re
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import fitz
from PIL import Image, ImageDraw

from zhuowei_workbench.api import run_server
from zhuowei_workbench.ingestion import ingest_pdf
from zhuowei_workbench.model_client import OfflineDeterministicModelClient
from zhuowei_workbench.pipeline import WorkbenchService
from zhuowei_workbench.prompt_isolation import PromptGuardrailStore
from zhuowei_workbench.store import WorkbenchStore
from zhuowei_workbench.web_skills import SkillRegistry
from zhuowei_workbench.xiumi_compiler import XiumiCompiler

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONFIGS_DIR = PROJECT_ROOT / "configs"
SKILLS_DIR = PROJECT_ROOT / "skills"
DEMO_ROOT = Path(r"C:\Users\25841\WorkBuddy\2026-12-05-21-13-02\zhuowei-demo")


def _build_sample_paper_pdf(pdf_path: Path) -> None:
    doc = fitz.open()
    page1 = doc.new_page()
    page1.insert_text(
        (72, 72),
        "Heat Exposure and Seizure Triggers in Dravet Syndrome",
        fontsize=18,
    )
    page1.insert_text(
        (72, 115),
        (
            "Background: Ambient heat and fever are frequently reported seizure triggers in families "
            "caring for children with Dravet syndrome.\n\n"
            "Methods: This study interviewed 19 caregivers and analyzed 12 months of seizure logs across three seasons."
        ),
        fontsize=11,
    )
    # Add a valid figure PNG (> 180x120)
    im = Image.new("RGB", (320, 200), color=(240, 248, 255))
    draw = ImageDraw.Draw(im)
    draw.rectangle([20, 20, 300, 180], outline=(14, 126, 103), width=4)
    draw.line([40, 140, 120, 90, 220, 60, 280, 45], fill=(31, 78, 120), width=4)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    page1.insert_image(fitz.Rect(72, 230, 392, 430), stream=buf.getvalue())

    page2 = doc.new_page()
    page2.insert_text(
        (72, 72),
        (
            "Results: Approximately 73 percent of caregivers reported increased seizure frequency when "
            "outdoor temperatures exceeded 30 degrees Celsius.\n\n"
            "Discussion: Proactive cooling strategies and hydration routines help caregivers prepare for summer months.\n\n"
            "References\n\n"
            "1. Smith et al. Journal of Rare Epilepsy, 2024.\n"
            "2. Doe et al. Pediatric Neurology Review, 2023."
        ),
        fontsize=11,
    )
    doc.set_metadata({"title": "Heat Exposure and Seizure Triggers in Dravet Syndrome", "creator": "Adobe Photoshop CS3"})
    doc.save(str(pdf_path))
    doc.close()


def _build_scanned_empty_pdf(pdf_path: Path) -> None:
    doc = fitz.open()
    doc.new_page()
    doc.set_metadata({"title": "ScannedDoc.pdf", "creator": "Adobe Photoshop CS3 Windows"})
    doc.save(str(pdf_path))
    doc.close()


class TestPdfAndSkillsUpgrade(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["ZHUOWEI_OFFLINE_ONLY"] = "1"

    def test_all_18_skills_have_unified_yaml_name_and_description(self) -> None:
        skill_files = sorted(
            [p for p in SKILLS_DIR.glob("*.md") if p.name.lower() != "readme.md"]
            + list(SKILLS_DIR.glob("*/SKILL.md"))
            + list((SKILLS_DIR / "styles").glob("*.md"))
        )
        self.assertGreaterEqual(len(skill_files), 18)
        for path in skill_files:
            content = path.read_text(encoding="utf-8")
            self.assertTrue(content.startswith("---\n"), f"{path} missing YAML frontmatter start")
            fm_match = re.match(r"^---\s*\n(.*?)\n---", content, flags=re.DOTALL)
            self.assertIsNotNone(fm_match, f"{path} missing closing YAML frontmatter ---")
            fm_body = fm_match.group(1)
            self.assertRegex(fm_body, r"(?m)^name:\s*\S+", f"{path} missing non-empty name:")
            self.assertRegex(fm_body, r"(?m)^description:\s*\S+", f"{path} missing non-empty description:")

    def test_get_style_prompt_slices_only_section_one_and_preserves_upgraded_rules(self) -> None:
        registry = SkillRegistry(SKILLS_DIR)
        for sid in ("interview_journal", "event_report", "medical_briefing", "care_handbook"):
            prompt = registry.get_style_prompt(sid)
            self.assertIn("## 一、母稿文字思路", prompt)
            self.assertNotIn("## 二、微信公众号", prompt)
            self.assertNotIn("## 三、AI 封面", prompt)
            self.assertNotIn("## 四、多平台", prompt)

        # Verify news / interview heading qualification & heading-driven structure rules
        for skill_id in ("02a-web-writer-interview", "02c-web-writer-event-guide", "styles/interview_journal", "styles/event_report"):
            raw = registry.get(skill_id)
            self.assertIn("小标题准入", raw)
            self.assertIn("以标题领篇", raw)
            self.assertIn("1000～1600", raw)

        # Verify medical dual-mode (clinical brief + academic PDF paper popular science)
        s02b = registry.get("02b-web-writer-medical")
        smed = registry.get("styles/medical_briefing")
        for text in (s02b, smed):
            self.assertIn("模式 A", text)
            self.assertIn("模式 B", text)
            self.assertIn("学术 PDF 论文", text)
            self.assertIn("01｜研究怎么开展", text)
            self.assertIn("04｜背后的机制解读与证据边界", text)

    def test_ingest_pdf_extracts_clean_text_figures_and_blocks_scanned_pdf(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            paper_pdf = tmp_path / "paper.pdf"
            _build_sample_paper_pdf(paper_pdf)

            doc, images = ingest_pdf(
                paper_pdf,
                project_id="proj_pdf",
                images_out_dir=tmp_path / "images",
            )
            self.assertEqual(doc.source_filename, "paper.pdf")
            self.assertIn("Heat Exposure", doc.raw_title)
            self.assertIn("19 caregivers", doc.raw_text)
            self.assertIn("73 percent", doc.raw_text)
            # References list folded rather than bloating text window
            self.assertNotIn("Pediatric Neurology Review, 2023", doc.raw_text)
            self.assertNotIn("Adobe Photoshop CS3", doc.raw_text)
            self.assertNotIn("%PDF-", doc.raw_text)
            self.assertEqual(len(images), 1)
            self.assertEqual((images[0].width, images[0].height), (320, 200))

            scanned_pdf = tmp_path / "scanned.pdf"
            _build_scanned_empty_pdf(scanned_pdf)
            with self.assertRaises(ValueError) as ctx:
                ingest_pdf(scanned_pdf, project_id="proj_pdf2", images_out_dir=tmp_path / "images2")
            self.assertIn("扫描件", str(ctx.exception))

    def test_api_ingest_pdf_base64_and_rejects_empty_pdf_with_400(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            tmp_path = Path(tmp)
            store = WorkbenchStore(tmp_path / "workbench.db")
            guardrails = PromptGuardrailStore(CONFIGS_DIR / "prompt_guardrails.json")
            service = WorkbenchService(
                store=store,
                model_client=OfflineDeterministicModelClient(guardrails),
                storage_dir=tmp_path / "storage",
                configs_dir=CONFIGS_DIR,
            )
            compiler = XiumiCompiler(CONFIGS_DIR / "xiumi_themes.json")
            server = run_server(
                service=service,
                compiler=compiler,
                exports_dir=tmp_path / "exports",
                host="127.0.0.1",
                port=0,
            )
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{port}"
                # Create project
                req = Request(
                    f"{base}/api/projects",
                    data=json.dumps({"name": "PDF Paper Test", "content_style": "medical_briefing"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urlopen(req, timeout=10) as resp:
                    proj = json.loads(resp.read().decode("utf-8"))["project"]
                pid = proj["project_id"]

                paper_pdf = tmp_path / "paper.pdf"
                _build_sample_paper_pdf(paper_pdf)
                b64_pdf = base64.b64encode(paper_pdf.read_bytes()).decode("ascii")

                req_ing = Request(
                    f"{base}/api/projects/{pid}/ingest",
                    data=json.dumps({"pdf_base64": b64_pdf, "file_name": "dravet_heat_2026.pdf"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urlopen(req_ing, timeout=10) as resp:
                    self.assertEqual(resp.status, 200)
                    data = json.loads(resp.read().decode("utf-8"))
                self.assertIn("Heat Exposure", data["project"]["raw_text"])
                self.assertEqual(len(data["images"]), 1)

                # Scanned/empty PDF returns clean 400 error
                scanned_pdf = tmp_path / "scanned.pdf"
                _build_scanned_empty_pdf(scanned_pdf)
                b64_bad = base64.b64encode(scanned_pdf.read_bytes()).decode("ascii")
                req_bad = Request(
                    f"{base}/api/projects/{pid}/ingest",
                    data=json.dumps({"pdf_base64": b64_bad, "file_name": "scanned.pdf"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(HTTPError) as http_err:
                    urlopen(req_bad, timeout=10)
                self.assertEqual(http_err.exception.code, 400)
                err_body = json.loads(http_err.exception.read().decode("utf-8"))
                self.assertIn("扫描件", err_body["error"])
            finally:
                server.shutdown()
                server.server_close()

    def test_frontend_demo_accepts_pdf_and_sends_pdf_base64(self) -> None:
        if not DEMO_ROOT.exists():
            self.skipTest("zhuowei-demo directory not found")
        idx_html = (DEMO_ROOT / "index.html").read_text(encoding="utf-8")
        main_js = (DEMO_ROOT / "scripts" / "main.js").read_text(encoding="utf-8")
        self.assertIn('.pdf', idx_html)
        self.assertIn('论文 PDF', idx_html)
        self.assertIn('kind: "pdf"', main_js)
        self.assertIn('ingestFormData', main_js)


if __name__ == "__main__":
    unittest.main()
