from __future__ import annotations

import os
import tempfile
import unittest
import zipfile
from pathlib import Path

from zhuowei_workbench.domain import (
    AssetImage,
    CanonicalArticle,
    CanonicalParagraph,
    ChannelBlock,
    ChannelDraft,
)
from zhuowei_workbench.exporter import export_project_zip
from zhuowei_workbench.model_client import OfflineDeterministicModelClient, _extract_style_section
from zhuowei_workbench.pipeline import WorkbenchService
from zhuowei_workbench.prompt_isolation import PromptGuardrailStore
from zhuowei_workbench.store import WorkbenchStore
from zhuowei_workbench.xiumi_compiler import XiumiCompiler

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONFIGS_DIR = PROJECT_ROOT / "configs"
SKILLS_DIR = PROJECT_ROOT / "skills"


class TestWeChatTemplatesAndVideoExport(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["ZHUOWEI_OFFLINE_ONLY"] = "1"

    def test_five_themes_exact_cloning_and_style_theme_map(self) -> None:
        compiler = XiumiCompiler(CONFIGS_DIR / "xiumi_themes.json")
        self.assertEqual(compiler.style_theme_map["medical_briefing"]["paired"], "zhuowei_frontier")
        self.assertEqual(compiler.style_theme_map["interview_journal"]["paired"], "zhuowei_story")
        self.assertEqual(compiler.style_theme_map["event_report"]["paired"], "zhuowei_warm")
        self.assertEqual(compiler.style_theme_map["care_handbook"]["paired"], "zhuowei_care")

        canonical = CanonicalArticle(
            title="模板复刻测试标题",
            summary="测试导读内容。",
            publish_date="2026-12-08",
            collection="前沿进展",
            paragraphs=[CanonicalParagraph(paragraph_id="p_01", order=1, heading="01｜研究怎么开展", text="测试正文段落。")],
        )
        draft = ChannelDraft(
            channel="wechat",
            title="模板复刻测试标题",
            summary="测试导读内容。",
            blocks=[
                ChannelBlock(block_type="h2", text="01｜研究怎么开展", source_paragraph_ids=["p_01"]),
                ChannelBlock(block_type="paragraph", text="测试正文段落。", source_paragraph_ids=["p_01"]),
                ChannelBlock(block_type="bullets", text="条目一\n条目二", source_paragraph_ids=["p_01"]),
                ChannelBlock(block_type="callout", text="编者提示边界。", source_paragraph_ids=["p_01"]),
                ChannelBlock(block_type="disclaimer", text="仅作科研科普参考。", source_paragraph_ids=["p_01"]),
            ],
        )

        # 1. zhuowei_frontier 1:1 clone tokens from art1
        res_f = compiler.compile_wechat_xiumi(draft=draft, canonical=canonical, images=[], theme_id="zhuowei_frontier")
        h_f = res_f["rich_html"]
        self.assertIn("#0e7e67", h_f)
        self.assertIn("rgb(0, 82, 255)", h_f)
        self.assertIn("rgba(95, 156, 239, 0.24)", h_f)
        self.assertIn("rgb(190, 200, 255)", h_f)
        self.assertIn("rgb(80, 21, 108)", h_f)
        self.assertIn("rgba(192, 179, 231, 0.28)", h_f)

        # 2. zhuowei_care 1:1 clone tokens from art3 + art4
        res_c = compiler.compile_wechat_xiumi(draft=draft, canonical=canonical, images=[], theme_id="zhuowei_care")
        h_c = res_c["rich_html"]
        self.assertIn("rgb(39, 150, 213)", h_c)
        self.assertIn("rgb(161, 54, 214)", h_c)
        self.assertIn("rgb(93, 142, 216)", h_c)
        self.assertIn("rgb(241, 128, 133)", h_c)

        # 3. zhuowei_warm tokens from sample_08 charity event
        res_w = compiler.compile_wechat_xiumi(draft=draft, canonical=canonical, images=[], theme_id="zhuowei_warm")
        h_w = res_w["rich_html"]
        self.assertIn("NEWS", h_w)
        self.assertIn("rgb(231, 237, 243)", h_w)
        self.assertIn("rgb(36, 147, 248)", h_w)

    def test_extract_style_section_preserves_full_wechat_section(self) -> None:
        for style_id in ("interview_journal", "medical_briefing", "event_report", "care_handbook"):
            raw = (SKILLS_DIR / "styles" / f"{style_id}.md").read_text(encoding="utf-8")
            sec2 = _extract_style_section(raw, "## 二、")
            self.assertTrue(sec2.startswith("## 二、"), f"{style_id} failed to slice section 2")
            self.assertNotIn("## 三、", sec2)
            self.assertGreater(len(sec2), 80)

    def test_video_zip_packaging_and_wechat_upload_slot(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            tmp_path = Path(tmp)
            store = WorkbenchStore(tmp_path / "vid.sqlite3")
            guardrails = PromptGuardrailStore(CONFIGS_DIR / "prompt_guardrails.json")
            service = WorkbenchService(
                store=store,
                configs_dir=CONFIGS_DIR,
                storage_dir=tmp_path / "storage",
                model_client=OfflineDeterministicModelClient(guardrails),
            )
            compiler = XiumiCompiler(CONFIGS_DIR / "xiumi_themes.json")

            proj = service.create_project(
                name="Video Export Test",
                content_style="event_report",
                preferred_xiumi_theme="zhuowei_warm",
            )
            pid = proj.project_id
            vdir = service.storage_dir / pid / "videos"
            vdir.mkdir(parents=True, exist_ok=True)
            mp4_file = vdir / "vid_01.mp4"
            mp4_file.write_bytes(b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom")

            canonical = CanonicalArticle(
                title="公益活动现场视频测试",
                summary="包含视频的活动报道测试。",
                publish_date="2026-12-08",
                collection="活动回顾",
                paragraphs=[CanonicalParagraph(paragraph_id="p_01", order=1, heading="现场直击", text="活动现场记录。")],
            )
            service.store.save_artifact_version(
                project_id=pid,
                channel="canonical",
                payload=canonical.model_dump(),
                status="CONFIRMED",
                created_by="HUMAN",
                source_paragraph_ids=["p_01"],
            )
            vid_block = ChannelBlock(
                block_type="video",
                text="现场实录视频",
                caption="公益交流会现场开场视频",
                meta={
                    "video_id": "vid_01",
                    "local_url": f"/api/projects/{pid}/videos/vid_01.mp4",
                    "duration": "01:25",
                },
                source_paragraph_ids=["p_01"],
            )
            for ch in ("website", "wechat"):
                draft = ChannelDraft(
                    channel=ch,
                    title="公益活动现场视频测试",
                    summary="包含视频的活动报道测试。",
                    blocks=[
                        ChannelBlock(block_type="h2", text="现场直击", source_paragraph_ids=["p_01"]),
                        ChannelBlock(block_type="paragraph", text="活动现场记录。", source_paragraph_ids=["p_01"]),
                        vid_block,
                    ],
                    body_markdown="活动现场记录。",
                    source_paragraph_ids=["p_01"],
                )
                service.store.save_artifact_version(
                    project_id=pid,
                    channel=ch,
                    payload=draft.model_dump(),
                    status="DRAFT",
                    created_by="MODEL",
                    source_paragraph_ids=["p_01"],
                )

            zip_out = tmp_path / "out.zip"
            res = export_project_zip(
                service=service,
                compiler=compiler,
                project_id=pid,
                out_zip_path=zip_out,
                theme_id="zhuowei_warm",
                channels=["website", "wechat"],
            )
            self.assertEqual(res["video_count"], 1)
            files_joined = "\n".join(res["files"])
            self.assertIn("00_官网标准文章样板/videos/vid_01.mp4", files_joined)
            self.assertIn("01_微信公众号_秀米直贴/videos/01_vid_01.mp4", files_joined)
            self.assertIn("01_微信公众号_秀米直贴/视频上传清单.txt", files_joined)

            with zipfile.ZipFile(zip_out, "r") as zf:
                slots_name = [n for n in zf.namelist() if n.endswith("wechat_xiumi_paste_slots.html")][0]
                slots_html = zf.read(slots_name).decode("utf-8")
                self.assertIn("【视频 01 上传位】", slots_html)
                self.assertIn("videos/01_vid_01.mp4", slots_html)

                web_name = [n for n in zf.namelist() if n.endswith("00_官网标准文章样板/article.html")][0]
                web_html = zf.read(web_name).decode("utf-8")
                self.assertIn("<video controls", web_html)
                self.assertIn("videos/vid_01.mp4", web_html)


if __name__ == "__main__":
    unittest.main()
