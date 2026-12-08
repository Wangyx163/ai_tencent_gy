from __future__ import annotations

import os
import unittest
from pathlib import Path

from zhuowei_workbench.v2_content_engine import (
    _build_character_fact_anchors,
    _load_skill_body,
    _prepare_transcript_for_skill1,
    load_corpus_v2_references,
    run_skill1_info_processing,
    run_skill2_content_production,
    run_skill3_article_editor,
)
from zhuowei_workbench.web_skills import SkillRegistry

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CORPUS_DIR = PROJECT_ROOT / "skills" / "content-production" / "references"


class TestV2ContentEngine(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["ZHUOWEI_OFFLINE_ONLY"] = "1"

    def test_standard_skill_packages_and_no_defensive_wording(self) -> None:
        expected_skills = ("info-processing", "content-production", "article-editor")
        forbidden_defensive = ("严禁", "绝不允许", "绝对禁止", "不得", "切忌", "禁止")
        self.assertTrue((PROJECT_ROOT / "skills" / "info-processing" / "examples" / "material_block.md").exists())

        registry = SkillRegistry(PROJECT_ROOT / "skills")
        listed_ids = {item["id"] for item in registry.list_skills()}

        for name in expected_skills:
            skill_md = PROJECT_ROOT / "skills" / name / "SKILL.md"
            self.assertTrue(skill_md.exists(), f"Missing {skill_md}")
            text = skill_md.read_text(encoding="utf-8")
            self.assertTrue(text.startswith("---\n"), f"{name} missing YAML frontmatter")
            self.assertIn(f"name: {name}", text)
            self.assertIn("description:", text)
            body = _load_skill_body(skill_md)
            self.assertGreater(len(body), 100)
            for bad in forbidden_defensive:
                self.assertNotIn(bad, text, f"Defensive token '{bad}' found in {name}/SKILL.md")
            self.assertIn(name, listed_ids)
            self.assertIn("description:", registry.get(name))

    def test_corpus_v2_extracted_and_loaded_by_article_type(self) -> None:
        self.assertTrue((CORPUS_DIR / "语料索引.csv").exists())

        news_block, news_ids = load_corpus_v2_references(CORPUS_DIR, "news")
        self.assertEqual(news_ids, ["N01", "N02", "N03", "N04"])
        self.assertIn("首都儿科研究所", news_block)  # N01 full text loaded
        self.assertIn("深圳国际公益学院", news_block)  # N02 full text loaded
        self.assertIn("天宇妈妈", news_block)  # N03 full text loaded
        self.assertIn("迁移限制（注意边界）", news_block)
        # N04 full guest list omitted while preserving summary guidance
        self.assertNotIn("12位来自美、加、澳、法、英", news_block)

        feat_block, feat_ids = load_corpus_v2_references(CORPUS_DIR, "feature")
        self.assertEqual(feat_ids, ["P01", "P02", "P03", "A01"])
        self.assertIn("小手牵银发", feat_block)  # P01 full text
        self.assertIn("甜甜", feat_block)  # P02 full text
        self.assertIn("羲仔", feat_block)  # P03 full text
        self.assertIn("罕见遗传代谢类疾病", feat_block)  # A01 full text

    def test_prepare_transcript_keeps_timestamps_and_strips_short_filler(self) -> None:
        lines = [
            "A(00:01:00): 对",
            "B(00:01:05): 好的嗯",
            "C(00:01:12): 孩子只要睡觉，家里就会安排一个人守在旁边看摄像头。",
        ]
        prepared = _prepare_transcript_for_skill1(lines)
        self.assertNotIn("A(00:01:00)", prepared)
        self.assertNotIn("B(00:01:05)", prepared)
        self.assertIn("C(00:01:12): 孩子只要睡觉", prepared)

    def test_offline_three_skill_pipeline_roundtrip(self) -> None:
        s1 = run_skill1_info_processing(
            project_root=PROJECT_ROOT,
            paragraphs=[
                "A(00:10:00): 晚上发作时家里都会守在旁边，摄像头有时看不到小动作。",
                "B(00:12:00): 我希望能把异常心率时间点记下来，复诊时方便给医生看。",
            ],
            raw_title="夜间陪护访谈",
            live=False,
        )
        self.assertEqual(s1["mode"], "offline_v2_skill1")
        self.assertGreaterEqual(s1["block_count"], 1)
        self.assertIn("## M01", s1["material_pack_md"])

        s2_news = run_skill2_content_production(
            project_root=PROJECT_ROOT,
            material_pack_md=s1["material_pack_md"],
            article_type="news",
            live=False,
        )
        self.assertEqual(s2_news["article_type"], "news")
        self.assertEqual(s2_news["article_type_label"], "访谈后通稿")
        self.assertEqual(s2_news["references_used"], ["N01", "N02", "N03", "N04"])
        self.assertIn("访谈后通稿", s2_news["article_md"])

        s3_news = run_skill3_article_editor(
            project_root=PROJECT_ROOT,
            draft_md=s2_news["article_md"],
            article_type="news",
            live=False,
        )
        self.assertEqual(s3_news["mode"], "offline_v2_skill3")
        self.assertEqual(s3_news["article_type"], "news")
        self.assertEqual(s3_news["article_type_label"], "访谈后通稿")
        self.assertIn("offline_v2_skill3:news", s3_news["article_md"])

        s2_feat = run_skill2_content_production(
            project_root=PROJECT_ROOT,
            material_pack_md=s1["material_pack_md"],
            article_type="feature",
            live=False,
        )
        self.assertEqual(s2_feat["article_type"], "feature")
        self.assertEqual(s2_feat["references_used"], ["P01", "P02", "P03", "A01"])
        self.assertIn("公益探索纪实稿", s2_feat["article_md"])

        s3_feat = run_skill3_article_editor(
            project_root=PROJECT_ROOT,
            draft_md=s2_feat["article_md"],
            article_type="feature",
            material_pack_md=s1["material_pack_md"],
            live=False,
        )
        self.assertEqual(s3_feat["mode"], "offline_v2_skill3")
        self.assertEqual(s3_feat["article_type"], "feature")
        self.assertIn("offline_v2_skill3:feature", s3_feat["article_md"])

    def test_build_character_fact_anchors_extracts_role_mapping_compactly(self) -> None:
        sample_pack = (
            "## M02｜B家庭：16岁患儿\n"
            "一位妈妈说孩子6岁后多为睡眠发作，有时隔墙能听见大叫。\n"
            "来源：逐字稿\n\n"
            "## M09｜D家庭：7岁患儿午睡发作\n"
            "一位爸爸提到中午睡20分钟就可能出现大发作。\n"
            "来源：逐字稿\n"
        )
        anchors = _build_character_fact_anchors(sample_pack)
        self.assertIn("M02｜B家庭：16岁患儿", anchors)
        self.assertIn("M09｜D家庭：7岁患儿午睡发作", anchors)
        self.assertLessEqual(len(anchors), 550)


if __name__ == "__main__":
    unittest.main()
