from __future__ import annotations

import os
import re
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from zhuowei_workbench.domain import AssetImage
from zhuowei_workbench.web_renderer import PRESET_TEMPLATES, render_website_article_html
from zhuowei_workbench.web_skills import (
    FactSheet,
    PhotoCue,
    SkillRegistry,
    WebArticleResult,
    WebSection,
    _build_lightly_cleaned_text,
    _sanitize_fact_sheet_payload,
    _sanitize_section_payload,
    align_and_caption_images,
    assess_image_clarity,
    run_web_generation_pipeline,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
OFFICIAL_ASSETS_DIR = PROJECT_ROOT / "fixtures" / "official_assets" / "图片和附件"


def _make_crisp_test_image(path: Path, size: tuple[int, int]) -> None:
    im = Image.new("RGB", size, color=(248, 249, 250))
    draw = ImageDraw.Draw(im)
    w, h = size
    for x in range(10, w - 10, 40):
        draw.line([(x, 8), (x, h - 8)], fill=(30, 70, 120), width=3)
    draw.rectangle([(12, 12), (w - 12, h - 12)], outline=(15, 23, 42), width=4)
    im.save(path)


class TestWebSkillsPipeline(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["ZHUOWEI_OFFLINE_ONLY"] = "1"

    def test_skill_registry_loads_all_seven_v2_skills(self) -> None:
        registry = SkillRegistry(PROJECT_ROOT / "skills")
        loaded_ids = {item["id"] for item in registry.list_skills()}
        expected = {
            "01-fact-extractor",
            "02a-web-writer-interview",
            "02b-web-writer-medical",
            "02c-web-writer-event-guide",
            "03-image-narrative-aligner",
            "04-humanizer-charity-polish",
            "05-webpage-design-spec",
        }
        self.assertTrue(expected.issubset(loaded_ids), f"Missing skills: {expected - loaded_ids}")

    def test_image_clarity_filters_low_res_and_blurry_but_keeps_wide_banner(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)

            tiny_path = tmp_path / "tiny.png"
            _make_crisp_test_image(tiny_path, (150, 100))
            tiny_rep = assess_image_clarity(
                AssetImage(image_id="im_tiny", project_id="p", filename="tiny.png", file_path=str(tiny_path))
            )
            self.assertFalse(tiny_rep.passed)

            flat_path = tmp_path / "flat_blur.png"
            Image.new("RGB", (800, 600), color=(200, 200, 200)).save(flat_path)
            flat_rep = assess_image_clarity(
                AssetImage(image_id="im_flat", project_id="p", filename="flat_blur.png", file_path=str(flat_path))
            )
            self.assertFalse(flat_rep.passed)

            banner_path = tmp_path / "banner.png"
            _make_crisp_test_image(banner_path, (1404, 170))
            banner_rep = assess_image_clarity(
                AssetImage(image_id="im_banner", project_id="p", filename="banner.png", file_path=str(banner_path))
            )
            self.assertTrue(banner_rep.passed)

            normal_path = tmp_path / "normal.png"
            _make_crisp_test_image(normal_path, (800, 600))
            normal_rep = assess_image_clarity(
                AssetImage(image_id="im_norm", project_id="p", filename="normal.png", file_path=str(normal_path))
            )
            self.assertTrue(normal_rep.passed)

    def test_interview_docx_pipeline_cleans_timestamps_and_asr_typos(self) -> None:
        docx_path = OFFICIAL_ASSETS_DIR / "20261115185958-G预定的会议-逐字稿文本-1.docx"
        self.assertTrue(docx_path.exists())

        with tempfile.TemporaryDirectory() as tmp:
            res = run_web_generation_pipeline(
                project_root=PROJECT_ROOT,
                docx_path=docx_path,
                work_images_dir=Path(tmp) / "imgs",
                live=False,
            )
            html_str = render_website_article_html(res)

        self.assertGreaterEqual(len(res.sections), 3)
        for sec in res.sections:
            self.assertLessEqual(len(sec.heading), 20, f"Heading too long: {sec.heading}")

        self.assertGreater(len(res.fact_sheet.asr_fixes), 0)
        body_text = "\n".join(p for s in res.sections for p in s.paragraphs)
        self.assertFalse(re.search(r"[A-Za-z]\(\d{2}:\d{2}:\d{2}\)", body_text))
        self.assertFalse(re.search(r"[A-Za-z]\(\d{2}:\d{2}:\d{2}\)", html_str))
        for bad_typo in ("安定霜", "头泰", "专位"):
            self.assertNotIn(bad_typo, body_text)

        self.assertIn("<!DOCTYPE html>", html_str)
        self.assertIn('<section class="article-section"', html_str)
        self.assertIn("<blockquote>", html_str)

    def test_medical_jinzhan_docx_pipeline_aligns_three_images_and_disclaimer(self) -> None:
        docx_path = OFFICIAL_ASSETS_DIR / "引进进展.docx"
        self.assertTrue(docx_path.exists())

        with tempfile.TemporaryDirectory() as tmp:
            res = run_web_generation_pipeline(
                project_root=PROJECT_ROOT,
                docx_path=docx_path,
                work_images_dir=Path(tmp) / "imgs",
                live=False,
            )
            html_str = render_website_article_html(res)

        self.assertEqual(len(res.clarity_reports), 3)
        self.assertTrue(all(rep.passed for rep in res.clarity_reports))
        self.assertEqual(len(res.image_matches), 3)

        matched_sections = {m.section_id for m in res.image_matches}
        self.assertEqual(len(matched_sections), 3)

        for sec in res.sections:
            self.assertLessEqual(len(sec.heading), 35, f"Heading too long: {sec.heading}")

        self.assertIn("与专业医生共同作出决定", html_str)
        self.assertIn('<table class="data-table">', html_str)

    def test_caption_never_invents_unknown_names(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            img_path = Path(tmp) / "speaker_01.png"
            _make_crisp_test_image(img_path, (900, 600))
            img = AssetImage(
                image_id="im_spk",
                project_id="p",
                filename="speaker_01.png",
                file_path=str(img_path),
            )
            sec = WebSection(
                section_id="sec_01",
                heading="夜间陪护痛点",
                paragraphs=["家长围绕夜间监测方案展开交流。"],
                photo_cue=PhotoCue(wanted_scene="speaker", keywords=["分享"], purpose="主讲分享"),
            )
            _, matches, _ = align_and_caption_images(sections=[sec], images=[img])

        self.assertEqual(len(matches), 1)
        self.assertTrue(matches[0].needs_name_confirm)
        self.assertNotIn("张三", matches[0].caption)

    def test_live_payload_sanitizers_handle_null_fields(self) -> None:
        raw_fact = {
            "detected_genre": None,
            "publish_date": None,
            "participants": None,
            "themes": [
                {
                    "theme_id": None,
                    "theme_name": None,
                    "facts": [
                        {
                            "fact_id": None,
                            "importance": None,
                            "statement": "核心事实一条",
                            "verbatim_quote": None,
                            "source_refs": None,
                        }
                    ],
                }
            ],
            "asr_fixes": None,
            "privacy_flags": None,
            "disclaimer_needed": None,
        }
        fact_sheet = FactSheet(**_sanitize_fact_sheet_payload(raw_fact))
        self.assertEqual(fact_sheet.publish_date, "2026-12-05")
        self.assertEqual(fact_sheet.themes[0].facts[0].statement, "核心事实一条")

        raw_sec = {
            "section_id": None,
            "heading": "测试小节",
            "paragraphs": ["第一段"],
            "bullets": None,
            "callout": "   ",
            "quote": None,
            "table_ref": None,
            "photo_cue": None,
        }
        sec = WebSection(**_sanitize_section_payload(raw_sec, 1))
        self.assertEqual(sec.section_id, "sec_01")
        self.assertEqual(sec.bullets, [])
        self.assertIsNone(sec.callout)
        self.assertEqual(sec.photo_cue.wanted_scene, "general")

    def test_all_four_preset_templates_render_distinct_layouts(self) -> None:
        base_fs = FactSheet(detected_genre="event_recap", template_id="event_report", content_tags=["公益活动", "患者关爱"])
        base_article = WebArticleResult(
            title="四套预制模板渲染验证",
            collection="活动回顾",
            template_id="event_report",
            content_tags=["公益活动", "患者关爱"],
            publish_date="2026-12-06",
            reading_minutes=2,
            lead_summary="验证四套预制模板各自样式与标签渲染。",
            sections=[
                WebSection(
                    section_id="sec_01",
                    heading="第一节标题",
                    paragraphs=["第一段正文内容。"],
                    bullets=["核心要点一", "核心要点二"],
                    callout="一句重点提示卡",
                ),
                WebSection(section_id="sec_02", heading="第二节标题", paragraphs=["第二段正文内容。"]),
            ],
            fact_sheet=base_fs,
        )
        for tpl_id, tpl_meta in PRESET_TEMPLATES.items():
            html_out = render_website_article_html(base_article, template_override=tpl_id)
            self.assertIn(f'data-template="{tpl_id}"', html_out)
            self.assertIn(tpl_meta["name"], html_out)
            self.assertIn("#公益活动", html_out)
            self.assertIn('<ul class="section-bullets">', html_out)
            self.assertIn('<div class="section-callout">', html_out)
            if tpl_id == "care_handbook":
                self.assertIn('<nav class="toc-nav"', html_out)
            else:
                self.assertNotIn('<nav class="toc-nav"', html_out)

    def test_dual_input_lightly_cleaned_text_strips_timestamps_and_filler(self) -> None:
        raw_lines = [
            "A(00:01:02): 嗯",
            "B(00:01:05): 听得见",
            "A(00:01:12): 我们家孩子三岁半，主要是夜间睡眠中容易发作。",
            "拜拜",
        ]
        cleaned = _build_lightly_cleaned_text(raw_lines)
        self.assertNotIn("00:01:", cleaned)
        self.assertNotIn("听得见", cleaned)
        self.assertNotIn("拜拜", cleaned)
        self.assertIn("A：我们家孩子三岁半，主要是夜间睡眠中容易发作。", cleaned)


if __name__ == "__main__":
    unittest.main()
