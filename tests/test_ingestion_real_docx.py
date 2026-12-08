from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from zhuowei_workbench.ingestion import chunk_paragraphs_by_cjk_budget, ingest_docx
from zhuowei_workbench.prompt_isolation import PromptGuardrailStore

PROJECT_ROOT = Path(__file__).resolve().parents[1]
OFFICIAL_DIR = PROJECT_ROOT / "fixtures" / "official_assets" / "图片和附件"
CONFIGS_DIR = PROJECT_ROOT / "configs"


class TestRealDocxIngestion(unittest.TestCase):
    def test_ingest_jinzhan_docx_extracts_table_and_three_images(self) -> None:
        docx_path = OFFICIAL_DIR / "引进进展.docx"
        self.assertTrue(docx_path.exists(), f"Missing fixture: {docx_path}")
        with tempfile.TemporaryDirectory() as tmp:
            doc, images = ingest_docx(docx_path, project_id="proj_jz", images_out_dir=tmp)
            self.assertGreaterEqual(len(doc.tables), 1)
            self.assertIn("Zorevunersen", doc.tables[0].markdown)
            self.assertEqual(len(images), 3)
            for im in images:
                self.assertTrue(Path(im.file_path).exists())
                self.assertGreater(im.width, 80)

    def test_ingest_transcript_docx_and_asr_correction(self) -> None:
        docx_path = OFFICIAL_DIR / "20261115185958-G预定的会议-逐字稿文本-1.docx"
        self.assertTrue(docx_path.exists(), f"Missing fixture: {docx_path}")
        with tempfile.TemporaryDirectory() as tmp:
            doc, _ = ingest_docx(docx_path, project_id="proj_tr", images_out_dir=tmp)
            self.assertGreater(len(doc.raw_paragraphs), 300)
            chunks = chunk_paragraphs_by_cjk_budget(doc.raw_paragraphs, max_chars_per_chunk=3500)
            self.assertGreater(len(chunks), 3)

            guardrails = PromptGuardrailStore(CONFIGS_DIR / "prompt_guardrails.json")
            corrected, applied = guardrails.apply_asr_corrections(doc.raw_text)
            wrong_tokens = {a["wrong"] for a in applied}
            self.assertIn("头泰", wrong_tokens)
            self.assertIn("卢米娜", wrong_tokens)
            self.assertIn("妥泰", corrected)


if __name__ == "__main__":
    unittest.main()
