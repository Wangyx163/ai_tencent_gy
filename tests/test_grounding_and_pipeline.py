from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from zhuowei_workbench.domain import ALL_CHANNELS
from zhuowei_workbench.model_client import OfflineDeterministicModelClient
from zhuowei_workbench.pipeline import WorkbenchService, strip_external_urls
from zhuowei_workbench.prompt_isolation import PromptGuardrailStore
from zhuowei_workbench.store import WorkbenchStore

PROJECT_ROOT = Path(__file__).resolve().parents[1]
OFFICIAL_DIR = PROJECT_ROOT / "fixtures" / "official_assets" / "图片和附件"
CONFIGS_DIR = PROJECT_ROOT / "configs"


class TestGroundingAndPipeline(unittest.TestCase):
    def test_strip_external_urls(self) -> None:
        text = "详情见 https://example.com/a/b?x=1 和 http://test.org/path 请关注"
        cleaned, count = strip_external_urls(text)
        self.assertEqual(count, 2)
        self.assertNotIn("http", cleaned)

    def test_full_pipeline_on_jinzhan_and_transcript(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = WorkbenchStore(Path(tmp) / "test.sqlite3")
            offline = OfflineDeterministicModelClient(
                PromptGuardrailStore(CONFIGS_DIR / "prompt_guardrails.json")
            )
            service = WorkbenchService(
                store=store,
                configs_dir=CONFIGS_DIR,
                storage_dir=Path(tmp) / "storage",
                model_client=offline,
            )
            try:
                # 1. Confirmed medical docx flow
                proj = service.create_project(name="引进进展测试", input_mode="confirmed")
                service.ingest_from_files_or_text(proj.project_id, docx_path=OFFICIAL_DIR / "引进进展.docx")
                canonical = service.build_canonical_article(proj.project_id)
                self.assertEqual(len(canonical.payload["placements"]), 3)
                self.assertTrue(canonical.payload["disclaimer"])

                drafts = service.generate_channel_drafts(proj.project_id)
                self.assertEqual(set(drafts.keys()), set(ALL_CHANNELS))
                for ch, ver in drafts.items():
                    self.assertEqual(ver.payload["invalid_source_ids"], [])
                    self.assertGreater(len(ver.source_paragraph_ids), 0)

                # Verify telemetry recorded spans
                tel = service.get_telemetry_summary(proj.project_id)
                self.assertGreaterEqual(tel["total_spans"], 5)

                # 2. Transcript distillation flow
                proj2 = service.create_project(
                    name="夜间陪护访谈",
                    input_mode="transcript",
                    contains_patient_story=True,
                    overseas_authorized=False,
                )
                service.ingest_from_files_or_text(
                    proj2.project_id,
                    docx_path=OFFICIAL_DIR / "20261115185958-G预定的会议-逐字稿文本-1.docx",
                )
                canon2 = service.build_canonical_article(proj2.project_id)
                self.assertGreater(len(canon2.payload["asr_corrections_applied"]), 0)
                self.assertGreater(len(canon2.payload["review_hints"]), 0)
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
