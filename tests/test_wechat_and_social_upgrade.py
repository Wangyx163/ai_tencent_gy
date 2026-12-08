from __future__ import annotations

import base64
import io
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from PIL import Image

from zhuowei_workbench.api import run_server
from zhuowei_workbench.domain import AssetImage, CanonicalArticle, CanonicalParagraph, ChannelBlock, ChannelDraft
from zhuowei_workbench.model_client import OfflineDeterministicModelClient
from zhuowei_workbench.pipeline import WorkbenchService
from zhuowei_workbench.prompt_isolation import PromptGuardrailStore
from zhuowei_workbench.store import WorkbenchStore
from zhuowei_workbench.voiceover import extract_spoken_script
from zhuowei_workbench.wechat_publisher import WeChatDraftPublisher
from zhuowei_workbench.xiumi_compiler import XiumiCompiler

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONFIGS_DIR = PROJECT_ROOT / "configs"


def _make_sample_png_bytes() -> bytes:
    img = Image.new("RGB", (160, 120), (43, 108, 176))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class TestWeChatAndSocialUpgrade(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["ZHUOWEI_OFFLINE_ONLY"] = "1"
        self._orig_wx_id = os.environ.get("WECHAT_APP_ID")
        self._orig_wx_secret = os.environ.get("WECHAT_APP_SECRET")

    def tearDown(self) -> None:
        for k, orig in (("WECHAT_APP_ID", self._orig_wx_id), ("WECHAT_APP_SECRET", self._orig_wx_secret)):
            if orig is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = orig

    def test_four_wechat_themes_and_data_uri_image_embedding(self) -> None:
        compiler = XiumiCompiler(CONFIGS_DIR / "xiumi_themes.json")
        theme_ids = {t["id"] for t in compiler.list_themes()}
        self.assertEqual(
            theme_ids,
            {"zhuowei_warm", "cyber_zen_clean", "zhuowei_frontier", "zhuowei_story", "zhuowei_care"},
        )

        with tempfile.TemporaryDirectory() as tmp:
            img_path = Path(tmp) / "sample.png"
            img_path.write_bytes(_make_sample_png_bytes())

            canonical = CanonicalArticle(
                title="前沿进展与家庭记录测试",
                summary="这是一段导读测试文字。",
                publish_date="2026-12-08",
                collection="前沿进展",
                paragraphs=[CanonicalParagraph(paragraph_id="p_01", order=1, heading="01｜测试章节", text="正文内容。")],
            )
            asset = AssetImage(
                image_id="img_t1",
                project_id="proj_t",
                filename="sample.png",
                file_path=str(img_path),
                width=160,
                height=120,
            )
            draft = ChannelDraft(
                channel="wechat",
                title="前沿进展与家庭记录测试",
                summary="这是一段导读测试文字。",
                blocks=[
                    ChannelBlock(block_type="h2", text="01｜测试章节", source_paragraph_ids=["p_01"]),
                    ChannelBlock(block_type="paragraph", text="正文内容。", source_paragraph_ids=["p_01"]),
                    ChannelBlock(block_type="image", image_id="img_t1", caption="现场配图", source_paragraph_ids=["p_01"]),
                ],
            )

            res_frontier = compiler.compile_wechat_xiumi(
                draft=draft,
                canonical=canonical,
                images=[asset],
                theme_id="zhuowei_frontier",
                image_src_mode="data_uri",
            )
            self.assertTrue(res_frontier["stats"]["inline_style_safe"])
            self.assertIn("#0e7e67", res_frontier["rich_html"])
            self.assertIn("data:image/jpeg;base64,", res_frontier["rich_html"])

            res_story = compiler.compile_wechat_xiumi(
                draft=draft,
                canonical=canonical,
                images=[asset],
                theme_id="zhuowei_story",
                image_src_mode="data_uri",
            )
            self.assertTrue(res_story["stats"]["inline_style_safe"])
            self.assertIn("#6fb794", res_story["rich_html"])
            self.assertIn("#fffdf7", res_story["rich_html"])
            self.assertIn("data:image/jpeg;base64,", res_story["rich_html"])

    def test_general_wechat_render_endpoint_and_push_draft(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            store = WorkbenchStore(tmp_path / "wx.sqlite3")
            offline = OfflineDeterministicModelClient(PromptGuardrailStore(CONFIGS_DIR / "prompt_guardrails.json"))
            service = WorkbenchService(
                store=store,
                configs_dir=CONFIGS_DIR,
                storage_dir=tmp_path / "storage",
                model_client=offline,
            )
            compiler = XiumiCompiler(CONFIGS_DIR / "xiumi_themes.json")
            server = run_server(
                service=service,
                compiler=compiler,
                exports_dir=tmp_path / "exports",
                host="127.0.0.1",
                port=0,
                web_dir=PROJECT_ROOT / "web",
            )
            port = server.server_address[1]
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            base = f"http://127.0.0.1:{port}"
            try:
                png_b64 = base64.b64encode(_make_sample_png_bytes()).decode("ascii")
                req = Request(
                    f"{base}/api/wechat/render-general",
                    data=json.dumps(
                        {
                            "source_format": "markdown",
                            "title": "高温天气护理记录",
                            "theme_id": "zhuowei_frontier",
                            "content": "# 高温天气护理记录\n\n## 第一部分\n夏季需关注体温变化。",
                            "uploaded_images": [{"filename": "temp.png", "base64": png_b64, "caption": "夏季护理提示"}],
                        }
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urlopen(req, timeout=10) as resp:
                    rendered = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(rendered["theme_id"], "zhuowei_frontier")
                self.assertIn("data:image/jpeg;base64,", rendered["rich_html"])
                self.assertGreaterEqual(rendered["image_count"], 1)

                # Unconfigured push-draft fails clearly with 400
                os.environ.pop("WECHAT_APP_ID", None)
                os.environ.pop("WECHAT_APP_SECRET", None)
                bundle = service.create_from_official_fixture("A")
                pid = bundle["project"]["project_id"]
                req_push = Request(
                    f"{base}/api/projects/{pid}/wechat/push-draft",
                    data=json.dumps({"theme_id": "zhuowei_frontier"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(HTTPError) as ctx:
                    urlopen(req_push, timeout=10)
                self.assertEqual(ctx.exception.code, 400)
            finally:
                server.shutdown()
                server.server_close()
                store.close()

    def test_mocked_wechat_draft_publisher_uploads_images_and_submits_draft(self) -> None:
        calls: list[str] = []

        class _FakeResp:
            def __init__(self, payload: dict[str, object]) -> None:
                self._raw = json.dumps(payload).encode("utf-8")

            def read(self) -> bytes:
                return self._raw

            def __enter__(self) -> _FakeResp:
                return self

            def __exit__(self, *_: object) -> None:
                return None

        def _fake_urlopen(req: Request, timeout: int = 20) -> _FakeResp:
            calls.append(req.full_url)
            if "cgi-bin/token" in req.full_url:
                return _FakeResp({"access_token": "tok_123", "expires_in": 7200})
            if "cgi-bin/media/uploadimg" in req.full_url:
                return _FakeResp({"url": "https://mmbiz.qpic.cn/mmbiz_jpg/mock_img/0"})
            if "cgi-bin/material/add_material" in req.full_url:
                return _FakeResp({"media_id": "thumb_456"})
            if "cgi-bin/draft/add" in req.full_url:
                return _FakeResp({"media_id": "draft_789"})
            raise AssertionError(f"Unexpected URL: {req.full_url}")

        with tempfile.TemporaryDirectory() as tmp:
            img_path = Path(tmp) / "cover.png"
            img_path.write_bytes(_make_sample_png_bytes())
            compiler = XiumiCompiler(CONFIGS_DIR / "xiumi_themes.json")
            canonical = CanonicalArticle(
                title="测试草稿推送",
                summary="摘要",
                publish_date="2026-12-08",
                paragraphs=[CanonicalParagraph(paragraph_id="p_01", order=1, text="正文")],
            )
            asset = AssetImage(
                image_id="img_1",
                project_id="p",
                filename="cover.png",
                file_path=str(img_path),
                width=160,
                height=120,
            )
            draft = ChannelDraft(
                channel="wechat",
                title="测试草稿推送",
                summary="摘要",
                blocks=[
                    ChannelBlock(block_type="paragraph", text="正文", source_paragraph_ids=["p_01"]),
                    ChannelBlock(block_type="image", image_id="img_1", caption="配图", source_paragraph_ids=["p_01"]),
                ],
            )
            pub = WeChatDraftPublisher("wx_app", "wx_secret", urlopen_fn=_fake_urlopen)
            res = pub.push_draft(draft=draft, canonical=canonical, images=[asset], compiler=compiler, theme_id="zhuowei_story")
            self.assertTrue(res["ok"])
            self.assertEqual(res["media_id"], "draft_789")
            self.assertEqual(res["uploaded_images"], 1)
            self.assertTrue(any("draft/add" in u for u in calls))

    def test_social_skills_spoken_extraction_and_frontend_checks(self) -> None:
        for name in ("wechat-publisher", "xiaohongshu-writer", "douyin-writer", "weibo-writer"):
            p = PROJECT_ROOT / "skills" / name / "SKILL.md"
            self.assertTrue(p.exists(), f"Missing skill file: {p}")
            self.assertGreater(len(p.read_text(encoding="utf-8")), 300)

        dy_draft = ChannelDraft(
            channel="douyin",
            title="45秒讲清核心要点",
            blocks=[
                ChannelBlock(block_type="h2", text="图文卡片"),
                ChannelBlock(block_type="bullets", text="P1 封面钩子"),
                ChannelBlock(
                    block_type="paragraph",
                    text="画面建议：竖版封面停留3秒\n口播：很多家长最近都在问这个问题……我们先把事实理清楚。",
                ),
                ChannelBlock(block_type="disclaimer", text="请遵医嘱"),
            ],
        )
        spoken = extract_spoken_script(dy_draft)
        self.assertIn("很多家长最近都在问这个问题", spoken)
        self.assertNotIn("画面建议", spoken)
        self.assertNotIn("P1 封面钩子", spoken)

        main_js = (PROJECT_ROOT / "web" / "scripts" / "main.js").read_text(encoding="utf-8")
        self.assertNotIn("location.port === '8780'", main_js)
        self.assertIn("REDLINE_RULES", main_js)
        self.assertIn("zhuowei_frontier", main_js)
        self.assertIn("zhuowei_story", main_js)
        self.assertIn("toggleOverseasTabs", main_js)
        self.assertIn("{ channels: [ch] }", main_js)


if __name__ == "__main__":
    unittest.main()
