from __future__ import annotations

import os
import re
import tempfile
import unittest
from pathlib import Path

from zhuowei_workbench.domain import ChannelDraft
from zhuowei_workbench.model_client import OfflineDeterministicModelClient
from zhuowei_workbench.pipeline import WorkbenchService
from zhuowei_workbench.prompt_isolation import PromptGuardrailStore
from zhuowei_workbench.store import WorkbenchStore
from zhuowei_workbench.voiceover import extract_spoken_script, list_curated_inspirations
from zhuowei_workbench.web_skills import SkillRegistry

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONFIGS_DIR = PROJECT_ROOT / "configs"
SKILLS_DIR = PROJECT_ROOT / "skills"


class TestReferencesAndIgTiktokUpgrade(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["ZHUOWEI_OFFLINE_ONLY"] = "1"

    def test_curated_inspirations_cover_all_six_social_channels_with_verified_fields(self) -> None:
        items = list_curated_inspirations()
        by_ch: dict[str, list[dict]] = {}
        for it in items:
            by_ch.setdefault(it["channel"], []).append(it)
            self.assertTrue(it.get("hook_formula"))
            self.assertTrue(it.get("why_it_works"))
            self.assertTrue(it.get("neg_pitfall"))
            self.assertTrue(it.get("gold_excerpt"))

        for ch in ("weibo", "x_twitter", "xiaohongshu", "douyin", "instagram", "tiktok"):
            self.assertGreaterEqual(len(by_ch.get(ch, [])), 2, f"Missing references for {ch}")

        for wb in by_ch["weibo"]:
            self.assertRegex(wb["url"], r"^https://m\.weibo\.cn/(?:status|detail)/\d+$")
        for xw in by_ch["x_twitter"]:
            self.assertRegex(xw["url"], r"^https://x\.com/[A-Za-z0-9_]+/status/\d+$")

    def test_ig_and_tiktok_skills_exist_and_contain_demo_specs(self) -> None:
        registry = SkillRegistry(SKILLS_DIR)
        ig_skill = registry.get("instagram-writer")
        tk_skill = registry.get("tiktok-writer")
        self.assertIn("V5", ig_skill)
        self.assertIn("V3", ig_skill)
        self.assertIn("V1", tk_skill)
        self.assertIn("V2", tk_skill)
        self.assertIn("[PAUSE", tk_skill)
        self.assertIn("ZERO", tk_skill)

    def test_strategy_brief_and_ig_tiktok_offline_generation_plus_tts_cleaning(self) -> None:
        scenarios = [
            (
                "medical_briefing",
                "Zorevunersen (STK-001, NCT06872125) 在国内已获受理；Bexicaserin (LP352, NCT06660394) 招募中；EPX-100 即将招募。",
                "V5",
                "V2",
            ),
            (
                "care_handbook",
                "夜间睡眠期发作特点、床头温度计与急救卡准备及不向嘴里塞勺子的居家注意事项，具体阈值请遵医嘱。",
                "V5",
                "V1",
            ),
        ]
        for style_id, raw_text, expected_ig_tag, expected_tk_tag in scenarios:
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
                proj = service.create_project(name=f"RefDemo {style_id}", content_style=style_id)
                service.ingest_from_files_or_text(
                    proj.project_id,
                    raw_title="Dravet 综合征进展与夜间照护实操",
                    raw_text=raw_text,
                    input_mode="confirmed",
                )
                target_channels = ["weibo", "x_twitter", "xiaohongshu", "douyin", "instagram", "tiktok"]
                drafts = service.generate_channel_drafts(proj.project_id, channels=target_channels)

                for ch in target_channels:
                    payload = drafts[ch].payload
                    brief = payload.get("strategy_brief") or {}
                    self.assertTrue(brief.get("reference_id"), f"{ch} missing strategy_brief.reference_id")
                    self.assertTrue(brief.get("reference_title"), f"{ch} missing strategy_brief.reference_title")
                    self.assertTrue(brief.get("hook_rationale"), f"{ch} missing strategy_brief.hook_rationale")
                    self.assertTrue(brief.get("pitfalls_avoided"), f"{ch} missing strategy_brief.pitfalls_avoided")
                    self.assertTrue(brief.get("auto_shields"), f"{ch} missing strategy_brief.auto_shields")

                ig_payload = drafts["instagram"].payload
                self.assertEqual(len(ig_payload["cards"]), 5)
                self.assertEqual(ig_payload["blocks"][0]["block_type"], "callout")
                self.assertIn(expected_ig_tag, ig_payload["blocks"][0]["text"])
                self.assertEqual(ig_payload["external_links_stripped"], 0)
                for blk in ig_payload["blocks"]:
                    self.assertNotRegex(blk["text"], r"https?://")

                tk_payload = drafts["tiktok"].payload
                self.assertEqual(len(tk_payload["cards"]), 4)
                self.assertEqual(tk_payload["blocks"][1]["block_type"], "callout")
                self.assertIn(expected_tk_tag, tk_payload["blocks"][1]["text"])
                beat_texts = [b["text"] for b in tk_payload["blocks"] if b["block_type"] == "paragraph"]
                self.assertEqual(len(beat_texts), 4)
                self.assertTrue(any("[PAUSE" in t for t in beat_texts))
                for blk in tk_payload["blocks"]:
                    self.assertNotRegex(blk["text"], r"https?://")

                # Verify TTS spoken extraction strips shooting callout, [PAUSE], and *stress* markers
                spoken = extract_spoken_script(ChannelDraft(**tk_payload))
                self.assertNotIn("Shooting Demo", spoken)
                self.assertNotIn("[PAUSE", spoken)
                self.assertNotIn("*", spoken)
                self.assertNotIn("0-4s | Shot", spoken)
                self.assertIn("educational information only", spoken.lower())
                self.assertIn("pediatric neurologist", spoken.lower())


if __name__ == "__main__":
    unittest.main()
