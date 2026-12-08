from __future__ import annotations

import json
import os
import re
import tempfile
import unittest
from pathlib import Path

from zhuowei_workbench.domain import AssetImage, CanonicalArticle, CanonicalParagraph, FactAtom
from zhuowei_workbench.model_client import (
    OfflineDeterministicModelClient,
    normalize_x_draft,
    x_weighted_char_len,
)
from zhuowei_workbench.pipeline import WorkbenchService
from zhuowei_workbench.prompt_isolation import PromptGuardrailStore
from zhuowei_workbench.store import WorkbenchStore
from zhuowei_workbench.web_skills import SkillRegistry

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONFIGS_DIR = PROJECT_ROOT / "configs"
SKILLS_DIR = PROJECT_ROOT / "skills"


class TestXIntegrationAndCompliance(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["ZHUOWEI_OFFLINE_ONLY"] = "1"

    def test_x_writer_skill_exists_and_loads_cleanly(self) -> None:
        skill_path = SKILLS_DIR / "x-writer" / "SKILL.md"
        self.assertTrue(skill_path.exists(), "skills/x-writer/SKILL.md missing")
        raw = skill_path.read_text(encoding="utf-8")
        self.assertTrue(raw.startswith("---\n"))
        fm_match = re.match(r"^---\s*\n(.*?)\n---", raw, flags=re.DOTALL)
        self.assertIsNotNone(fm_match)
        fm_body = fm_match.group(1)
        self.assertRegex(fm_body, r"(?m)^name:\s*x-writer\s*$")
        self.assertRegex(fm_body, r"(?m)^description:\s*\S+")

        registry = SkillRegistry(SKILLS_DIR)
        loaded = registry.get("x-writer")
        self.assertIn("280", loaded)
        self.assertIn("Mode A", loaded)
        self.assertIn("Mode B", loaded)
        self.assertIn("OVERSEAS X CONSENT GATE", loaded)

    def test_channel_specs_and_styles_aligned_with_x_writer(self) -> None:
        specs = json.loads((CONFIGS_DIR / "channel_specs.json").read_text(encoding="utf-8"))
        x_spec = next(c for c in specs["channels"] if c["id"] == "x_twitter")
        self.assertEqual(x_spec["language"], "en")
        self.assertTrue(x_spec["requires_overseas_auth"])
        self.assertFalse(x_spec["allow_external_links"])
        self.assertIn("280", x_spec["rule_basis"])
        self.assertIn("Mode A", x_spec["target_length"])
        self.assertIn("Mode B", x_spec["target_length"])

        for style_name in ("medical_briefing", "care_handbook", "interview_journal", "event_report"):
            txt = (SKILLS_DIR / "styles" / f"{style_name}.md").read_text(encoding="utf-8")
            self.assertIn("x-writer", txt)
            self.assertIn("[待结合社区 Skills 调研细化]", txt)

    def test_normalize_x_draft_strips_tweet1_urls_flags_280_overflow_and_caps_tags(self) -> None:
        article = CanonicalArticle(
            title="Dravet Phase 3 Pipeline Update",
            summary="STK-001 accepted, LP352 recruiting, EPX-100 upcoming.",
            publish_date="2026-12-08",
            paragraphs=[CanonicalParagraph(paragraph_id="p_01", order=1, heading="Pipeline", text="Three drugs in separate stages.")],
        )
        # Test emoji UTF-16 & t.co weighting
        self.assertEqual(x_weighted_char_len("🧵 https://example.com/very/long/path"), 2 + 1 + 23)

        dirty = {
            "channel": "x_twitter",
            "title": "Dirty X Draft",
            "blocks": [
                {
                    "block_type": "paragraph",
                    "text": "1/ Breaking #DravetSyndrome update at https://dravet.cn/news/123 for families!",
                    "source_paragraph_ids": ["p_01"],
                },
                {
                    "block_type": "paragraph",
                    "text": "2/ " + ("This second tweet is intentionally padded to exceed 280 X weighted characters. " * 5),
                    "source_paragraph_ids": ["p_01"],
                },
            ],
            "hashtags": ["癫痫[超话]", "DravetSyndrome", "dravetsyndrome", "SCN1A", "RareDisease", "ExtraTag"],
            "review_flags": [],
        }
        norm = normalize_x_draft(dirty, article=article, content_style="medical_briefing")
        self.assertEqual(norm["hashtags"], ["DravetSyndrome", "SCN1A", "RareDisease"])
        self.assertNotIn("https://", norm["blocks"][0]["text"])
        self.assertNotIn("dravet.cn", norm["blocks"][0]["text"].lower())

        flags_joined = "\n".join(norm["review_flags"])
        self.assertIn("Tweet 1 外链已剥离", flags_joined)
        self.assertIn("280字符超限", flags_joined)
        self.assertEqual(norm["blocks"][-1]["block_type"], "disclaimer")
        self.assertIn("not medical advice", norm["blocks"][-1]["text"].lower())

        # Missing disclaimer without URL relocation triggers warning flag
        no_disc = normalize_x_draft(
            {
                "channel": "x_twitter",
                "title": "No Disclaimer",
                "blocks": [{"block_type": "paragraph", "text": "1/ Short update on #DravetSyndrome", "source_paragraph_ids": ["p_01"]}],
                "hashtags": ["DravetSyndrome"],
                "review_flags": [],
            },
            article=article,
            content_style="medical_briefing",
        )
        self.assertIn("not medical advice", "\n".join(no_disc["review_flags"]).lower())

    def test_workbench_pipeline_x_twitter_all_styles_and_photo_gate(self) -> None:
        url_check = re.compile(r"(https?://|www\.|\b[a-z0-9-]+\.(?:cn|com|org|net|io)\b)", re.I)
        for style_id in ("medical_briefing", "care_handbook", "interview_journal", "event_report"):
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
                tmp_path = Path(tmp)
                store = WorkbenchStore(tmp_path / "wb.sqlite3")
                guardrails = PromptGuardrailStore(CONFIGS_DIR / "prompt_guardrails.json")
                service = WorkbenchService(
                    store=store,
                    model_client=OfflineDeterministicModelClient(guardrails),
                    storage_dir=tmp_path / "storage",
                    configs_dir=CONFIGS_DIR,
                )
                proj = service.create_project(name=f"X {style_id}", content_style=style_id)
                service.ingest_from_files_or_text(
                    proj.project_id,
                    raw_title="Dravet综合征三期在研药物与夜间照护专题",
                    raw_text=(
                        "Zorevunersen (STK-001, NCT06872125) 在国内已获受理；"
                        "Bexicaserin (LP352, NCT06660394) 已在招募；"
                        "EPX-100 (NCT04462770) 即将招募。日常照护需结合主治医生评估。"
                    ),
                    input_mode="confirmed",
                )
                store.replace_project_images(
                    proj.project_id,
                    [
                        AssetImage(
                            image_id="img_qr_1",
                            project_id=proj.project_id,
                            filename="wechat_qrcode.png",
                            file_path=str(tmp_path / "qr.png"),
                            width=600,
                            height=600,
                            scene_type="materials",
                            micro_label="扫码关注公众号二维码",
                        ),
                        AssetImage(
                            image_id="img_face_1",
                            project_id=proj.project_id,
                            filename="child_front.jpg",
                            file_path=str(tmp_path / "child.jpg"),
                            width=800,
                            height=600,
                            scene_type="group_photo",
                            has_clear_face=True,
                            approval_status="APPROVED",
                            nearby_caption_hint="患儿正脸照片",
                        ),
                        AssetImage(
                            image_id="img_chart_1",
                            project_id=proj.project_id,
                            filename="pipeline_table.png",
                            file_path=str(tmp_path / "table.png"),
                            width=1200,
                            height=675,
                            scene_type="data_chart",
                            approval_status="APPROVED",
                            visual_summary="Phase 3 trial comparison table",
                        ),
                    ],
                )
                drafts = service.generate_channel_drafts(proj.project_id, channels=["x_twitter"])
                xd = drafts["x_twitter"].payload
                blocks = xd["blocks"]
                self.assertGreaterEqual(len(blocks), 3)

                # Tweet 1 must have zero outbound URLs or domains
                first_tweet = blocks[0]["text"]
                self.assertIsNone(url_check.search(first_tweet), f"{style_id} leaked URL in Tweet 1: {first_tweet}")

                # Every block strictly <= 280 X-weighted chars
                for blk in blocks:
                    self.assertLessEqual(
                        x_weighted_char_len(blk["text"]),
                        280,
                        f"{style_id} exceeded 280 chars: {blk['text']}",
                    )

                # Final disclaimer block present with 'not medical advice' and dravet.cn
                self.assertEqual(blocks[-1]["block_type"], "disclaimer")
                self.assertIn("not medical advice", blocks[-1]["text"].lower())
                self.assertIn("dravet.cn", blocks[-1]["text"].lower())

                # Clean CamelCase hashtags (1..3)
                self.assertGreaterEqual(len(xd["hashtags"]), 1)
                self.assertLessEqual(len(xd["hashtags"]), 3)
                for tag in xd["hashtags"]:
                    self.assertRegex(tag, r"^[A-Za-z0-9_]+$")

                # Review flags include ALT & overseas consent gate
                flags_text = "\n".join(xd["review_flags"])
                self.assertIn("ALT Text Spec", flags_text)
                self.assertIn("OVERSEAS X CONSENT GATE", flags_text)

                # Unsafe QR & minor-face photos filtered out; safe data_chart kept
                selected_ids = [it["image_id"] for it in xd["image_sequence"]]
                self.assertEqual(selected_ids, ["img_chart_1"])


if __name__ == "__main__":
    unittest.main()
