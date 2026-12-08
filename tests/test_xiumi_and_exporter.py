from __future__ import annotations

import tempfile
import unittest
import zipfile
from pathlib import Path

from zhuowei_workbench.domain import CanonicalArticle, ChannelDraft
from zhuowei_workbench.exporter import export_project_zip
from zhuowei_workbench.model_client import OfflineDeterministicModelClient
from zhuowei_workbench.pipeline import WorkbenchService
from zhuowei_workbench.prompt_isolation import PromptGuardrailStore
from zhuowei_workbench.store import WorkbenchStore
from zhuowei_workbench.xiumi_compiler import XiumiCompiler

PROJECT_ROOT = Path(__file__).resolve().parents[1]
OFFICIAL_DIR = PROJECT_ROOT / "fixtures" / "official_assets" / "图片和附件"
CONFIGS_DIR = PROJECT_ROOT / "configs"


class TestXiumiCompilerAndExporter(unittest.TestCase):
    def test_xiumi_themes_produce_inline_section_html_and_export_gates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            store = WorkbenchStore(tmp_path / "test.sqlite3")
            offline = OfflineDeterministicModelClient(
                PromptGuardrailStore(CONFIGS_DIR / "prompt_guardrails.json")
            )
            service = WorkbenchService(
                store=store,
                configs_dir=CONFIGS_DIR,
                storage_dir=tmp_path / "storage",
                model_client=offline,
            )
            compiler = XiumiCompiler(CONFIGS_DIR / "xiumi_themes.json")
            try:
                proj = service.create_project(
                    name="秀米与导出测试",
                    input_mode="confirmed",
                    contains_patient_story=True,
                    overseas_authorized=False,
                )
                service.ingest_from_files_or_text(proj.project_id, docx_path=OFFICIAL_DIR / "引进进展.docx")
                canon_ver = service.build_canonical_article(proj.project_id)
                drafts = service.generate_channel_drafts(proj.project_id)

                images = service.store.list_images(proj.project_id)
                canon_obj = CanonicalArticle(**canon_ver.payload)
                wx_obj = ChannelDraft(**drafts["wechat"].payload)
                for theme_id in ("zhuowei_warm", "cyber_zen_clean"):
                    res = compiler.compile_wechat_xiumi(
                        draft=wx_obj,
                        canonical=canon_obj,
                        images=images,
                        theme_id=theme_id,
                    )
                    self.assertTrue(res["stats"]["inline_style_safe"])
                    self.assertIn('powered-by="xiumi.us"', res["rich_html"])
                    self.assertIn("<table style=", res["rich_html"])
                    self.assertNotIn("<style", res["rich_html"].lower())
                    self.assertIn("# ", res["xiumi_import_markdown"])

                zip_path = tmp_path / "bundle.zip"
                exp = export_project_zip(
                    service=service,
                    compiler=compiler,
                    project_id=proj.project_id,
                    out_zip_path=zip_path,
                    theme_id="cyber_zen_clean",
                )
                self.assertEqual(exp["blocked_images"], [])
                self.assertEqual(set(exp["blocked_overseas_channels"]), {"x_twitter", "instagram", "tiktok"})
                self.assertTrue(zip_path.exists())

                with zipfile.ZipFile(zip_path, "r") as zf:
                    names = zf.namelist()
                    self.assertTrue(any(n.endswith("wechat_xiumi_inline.html") for n in names))
                    self.assertTrue(any(n.endswith("xiumi_import.md") for n in names))
                    for im in images:
                        self.assertTrue(any(n.endswith(f"00_官网标准文章样板/images/{im.filename}") for n in names))
                    self.assertTrue(any(n.endswith("04_海外英文渠道/未获海外授权说明.txt") for n in names))
                    for ch in ("x_twitter.txt", "instagram.txt", "tiktok.txt"):
                        self.assertFalse(any(n.endswith(ch) for n in names))
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
