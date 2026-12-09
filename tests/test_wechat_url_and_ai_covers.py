from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, urlopen

from PIL import Image

from zhuowei_workbench.api import run_server
from zhuowei_workbench.model_client import OfflineDeterministicModelClient
from zhuowei_workbench.pipeline import WorkbenchService
from zhuowei_workbench.prompt_isolation import PromptGuardrailStore
from zhuowei_workbench.store import WorkbenchStore
from zhuowei_workbench.cover_generator import build_cover_prompt_parts
from zhuowei_workbench.xiumi_compiler import XiumiCompiler
from zhuowei_workbench.xiumi_importer import (
    LEAD_SUMMARY_PROMPT,
    _extract_wechat_videos_meta,
    _sentence_boundary_summary,
    parse_xiumi_or_wechat_html,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONFIGS_DIR = PROJECT_ROOT / "configs"
_REPO_DEMO = PROJECT_ROOT / "zhuowei-demo"
DEMO_ROOT = _REPO_DEMO if _REPO_DEMO.exists() else Path(r"C:\Users\25841\WorkBuddy\2026-12-05-21-13-02\zhuowei-demo")


class TestWeChatUrlAndAiCovers(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["ZHUOWEI_OFFLINE_ONLY"] = "1"

    def test_parse_wechat_html_preserves_data_src_images_and_numbered_headings(self) -> None:
        html = """
        <section style="font-size:16px;line-height:2;color:#3e3e3e;">
          <section style="border-left-color: rgb(14, 126, 103);"><p>01｜研究人员如何开展调查？</p></section>
          <p>这是一项定性研究，访谈了19名家长。</p>
          <img data-src="https://mmbiz.qpic.cn/mmbiz_png/test_pic/640" alt="研究配图" width="800" height="500" />
        </section>
        """
        tree = parse_xiumi_or_wechat_html(
            html,
            title_override="高温天气为什么可能影响患儿发作？",
            publish_date_override="2026-03-01",
            download_remote_images=False,
        )
        self.assertEqual(tree.title, "高温天气为什么可能影响患儿发作？")
        self.assertEqual(tree.publish_date, "2026-03-01")
        headings = [s.heading for s in tree.sections]
        self.assertTrue(any("01｜研究人员如何开展调查？" in h for h in headings))
        self.assertEqual(len(tree.images), 1)
        self.assertIn("mmbiz.qpic.cn", tree.images[0].src)
        # Explicit alt preserved; no fake section-heading fallback when alt/figcaption absent
        self.assertEqual(tree.images[0].caption, "研究配图")

    def test_decorative_image_filtering_and_video_meta_and_few_shot_lead(self) -> None:
        html = """
        <section>
          <p>01｜十年记录</p>
          <p>2015年底二宝出生，经历了多次惊厥后确诊Dravet综合征。十年来家里人互相支持。</p>
          <img data-src="https://mmecoa.qpic.cn/mmecoa_png/decor_border/640?wx_fmt=png" />
          <img data-src="https://mmbiz.qpic.cn/sz_mmbiz_gif/flower/640?wx_fmt=gif" />
          <img data-src="https://mmbiz.qpic.cn/sz_mmbiz_jpg/calligraphy/640" data-ratio="0.172" />
          <img data-src="https://mmbiz.qpic.cn/sz_mmbiz_jpg/photo_real/640" width="800" height="600" />
          <img data-src="https://mmbiz.qpic.cn/sz_mmbiz_jpg/photo_real/640" width="800" height="600" />
          <iframe class="video_iframe" data-mpvid="wxv_12345" data-cover="http%3A%2F%2Fmmbiz.qpic.cn%2Fcover.jpg"></iframe>
        </section>
        """
        vmeta = {
            "wxv_12345": {
                "video_id": "wxv_12345",
                "title": "万物皆有时，花迟亦有期！",
                "poster": "http://mmbiz.qpic.cn/cover.jpg",
                "mp4_url": "http://mpvideo.qpic.cn/demo.f10002.mp4",
                "width": 720,
                "height": 1280,
                "duration_sec": 8,
            }
        }
        tree = parse_xiumi_or_wechat_html(html, videos_meta=vmeta, download_remote_images=False)
        self.assertEqual(len(tree.images), 1)
        self.assertIn("photo_real", tree.images[0].src)
        self.assertEqual(tree.images[0].caption, "")
        self.assertEqual(len(tree.sections[0].videos), 1)
        self.assertEqual(tree.sections[0].videos[0].title, "万物皆有时，花迟亦有期！")
        self.assertIn("demo.f10002.mp4", tree.sections[0].videos[0].source_url)
        self.assertEqual(tree.sections[0].videos[0].poster_src, "http://mmbiz.qpic.cn/cover.jpg")

        # Sentence-boundary summary never slices mid-clause
        s = _sentence_boundary_summary(
            ["记得2015年那个夜晚，亲戚朋友们发来开放二胎的信息，似乎之前的理由都不再是理由。思前想后，为了我的孩子，我做出了决定。"],
            "默认标题",
        )
        self.assertTrue(s.endswith(("。", "！", "？")))
        self.assertIn("【参考示例（Few-Shot）】", LEAD_SUMMARY_PROMPT)

        # Video JS metadata parser handles unescaped &amp;
        raw_js = """var videoPageInfos = [{ video_id: 'wxv_99' || '', content_noencode: '花迟亦有期' || '', cover_url: 'http://mmbiz.qpic.cn/c.jpg' || '', mp_video_trans_info: [{ duration_ms: '8000' * 1, format_id: '10002' * 1, height: '1280' * 1, url: ('http://mpvideo.qpic.cn/a.mp4?a=1\\x26amp;b=2'), width: '720' * 1 }] }]; window.__videoPageInfos = [];"""
        parsed_v = _extract_wechat_videos_meta(raw_js)
        self.assertEqual(parsed_v["wxv_99"]["title"], "花迟亦有期")
        self.assertEqual(parsed_v["wxv_99"]["mp4_url"], "http://mpvideo.qpic.cn/a.mp4?a=1&b=2")

    def test_four_style_skills_and_two_part_cover_prompts(self) -> None:
        styles_dir = PROJECT_ROOT / "skills" / "styles"
        for sid in ("interview_journal", "medical_briefing", "event_report", "care_handbook"):
            p = styles_dir / f"{sid}.md"
            self.assertTrue(p.exists(), f"Missing style skill: {p}")
            txt = p.read_text(encoding="utf-8")
            self.assertIn("赛博禅心极简科普", txt)
            self.assertIn("<!-- 核心内容与定位：", txt)

        parts = build_cover_prompt_parts(
            title="夜间陪护监测讨论",
            summary="总结家庭夜间监测需求。",
            channel="xiaohongshu",
            content_style="care_handbook",
        )
        self.assertIn("青松绿", parts["style_prompt"])
        self.assertIn("夜间陪护监测讨论", parts["content_prompt"])

        compiler = XiumiCompiler(CONFIGS_DIR / "xiumi_themes.json")
        self.assertEqual(compiler.list_themes()[0]["id"], "cyber_zen_clean")
        self.assertEqual(compiler.list_themes()[0]["name"], "默认模板")
        self.assertEqual(compiler.style_theme_map["interview_journal"]["paired"], "")

    def test_api_convert_wechat_url_and_generate_ai_cover_pair(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            store = WorkbenchStore(tmp_path / "cov.sqlite3")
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
                fake_fetch = {
                    "title": "前沿进展｜高温测试文章",
                    "publish_date": "2026-12-01",
                    "content_html": "<p>01｜研究方法</p><p>访谈记录了夏季温度对日常照护的影响。</p>",
                    "source_url": "https://mp.weixin.qq.com/s/test123",
                }
                with patch("zhuowei_workbench.xiumi_importer.fetch_wechat_article_url", return_value=fake_fetch):
                    req_conv = Request(
                        f"{base}/api/convert/webpage",
                        data=json.dumps(
                            {
                                "source_format": "wechat_url",
                                "url": "https://mp.weixin.qq.com/s/test123",
                                "download_remote_images": False,
                            }
                        ).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urlopen(req_conv, timeout=10) as resp:
                        conv = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(conv["verified_tree"]["title"], "前沿进展｜高温测试文章")
                self.assertIn("访谈记录了夏季温度对日常照护的影响", conv["html"])

                # Test /api/converted-assets Range streaming and bundle.zip
                run_id = conv["run_id"]
                asset_dir = tmp_path / "storage" / "_convert_runs" / run_id / "videos"
                asset_dir.mkdir(parents=True, exist_ok=True)
                (asset_dir / "vid_01.mp4").write_bytes(b"0123456789ABCDEF")
                req_rng = Request(f"{base}/api/converted-assets/{run_id}/videos/vid_01.mp4", headers={"Range": "bytes=4-7"})
                with urlopen(req_rng, timeout=10) as rresp:
                    self.assertEqual(rresp.status, 206)
                    self.assertEqual(rresp.read(), b"4567")
                with urlopen(f"{base}/api/converted-assets/{run_id}/bundle.zip", timeout=10) as zresp:
                    self.assertEqual(zresp.status, 200)
                    self.assertTrue(zresp.read().startswith(b"PK"))

                # AI Cover pair (4:3 + 3:4) with two-part prompts + project content_style
                req_proj = Request(
                    f"{base}/api/projects",
                    data=json.dumps({"name": "风格联动测试", "content_style": "care_handbook"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urlopen(req_proj, timeout=10) as presp:
                    pdata = json.loads(presp.read().decode("utf-8"))
                self.assertEqual(pdata["project"]["content_style"], "care_handbook")
                self.assertEqual(pdata["project"]["preferred_xiumi_theme"], "cyber_zen_clean")

                pid = pdata["project"]["project_id"]
                req_cov = Request(
                    f"{base}/api/projects/{pid}/covers/generate",
                    data=json.dumps(
                        {
                            "channel": "wechat",
                            "style_prompt": "主风格测试",
                            "content_prompt": "画面内容测试",
                            "variant_index": 1,
                        }
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urlopen(req_cov, timeout=10) as resp:
                    cov = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(cov["ok"])
                self.assertEqual(cov["style_prompt"], "主风格测试")
                self.assertEqual(cov["content_prompt"], "画面内容测试")
                self.assertEqual((cov["landscape"]["width"], cov["landscape"]["height"]), (1200, 900))
                self.assertEqual((cov["portrait"]["width"], cov["portrait"]["height"]), (900, 1200))

                # Verify real PNG bytes served via image URL
                with urlopen(f"{base}{cov['landscape']['url']}", timeout=10) as img_resp:
                    raw_png = img_resp.read()
                with Image.open(tmp_path / "storage" / pid / "images" / f"ai_cover_4x3_{cov['landscape']['image_id'].split('_')[-1]}.png") as im:
                    self.assertEqual(im.size, (1200, 900))
                self.assertGreater(len(raw_png), 5000)

                # Test target="project" preserves embedded video + local MP4 + webpage <video> + HTTP 206 Range
                vid_fetch = {
                    "title": "含视频文章导入工作台测试",
                    "publish_date": "2026-12-08",
                    "content_html": (
                        "<p>01｜视频段落</p><p>这是一段测试正文，用于验证导入工作台保留本地视频。</p>"
                        '<iframe class="video_iframe" data-mpvid="wxv_777" data-cover="http://mmbiz.qpic.cn/p.jpg"></iframe>'
                    ),
                    "source_url": "https://mp.weixin.qq.com/s/vidtest",
                    "videos_meta": {
                        "wxv_777": {
                            "video_id": "wxv_777",
                            "title": "测试原生视频",
                            "poster": "http://mmbiz.qpic.cn/p.jpg",
                            "mp4_url": "http://mpvideo.qpic.cn/test.mp4",
                            "width": 720,
                            "height": 1280,
                            "duration_sec": 6,
                        }
                    },
                }

                def _fake_resolve_video(*, vid_idx, poster_url, mp4_url, videos_out_dir, download_remote, asset_url_prefix):
                    videos_out_dir.mkdir(parents=True, exist_ok=True)
                    p_path = videos_out_dir / f"vid_{vid_idx:02d}_poster.jpg"
                    m_path = videos_out_dir / f"vid_{vid_idx:02d}.mp4"
                    p_path.write_bytes(b"FAKEJPG")
                    m_path.write_bytes(b"0123456789ABCDEF")
                    return (str(p_path), "", str(m_path), "")

                with (
                    patch("zhuowei_workbench.xiumi_importer.fetch_wechat_article_url", return_value=vid_fetch),
                    patch("zhuowei_workbench.xiumi_importer._resolve_video_assets", side_effect=_fake_resolve_video),
                ):
                    req_imp = Request(
                        f"{base}/api/convert/webpage",
                        data=json.dumps(
                            {
                                "source_format": "wechat_url",
                                "url": "https://mp.weixin.qq.com/s/vidtest",
                                "target": "project",
                                "channels": ["website", "wechat"],
                                "download_remote_images": True,
                            }
                        ).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urlopen(req_imp, timeout=15) as imp_resp:
                        imp_data = json.loads(imp_resp.read().decode("utf-8"))
                imp_pid = imp_data["bundle"]["project"]["project_id"]
                web_blocks = imp_data["bundle"]["drafts"]["website"]["payload"]["blocks"]
                vblocks = [b for b in web_blocks if b["block_type"] == "video"]
                self.assertEqual(len(vblocks), 1)
                local_vurl = vblocks[0]["meta"]["local_url"]
                self.assertEqual(local_vurl, f"/api/projects/{imp_pid}/videos/vid_01.mp4")

                with urlopen(f"{base}/api/projects/{imp_pid}/webpage", timeout=10) as wresp:
                    whtml = json.loads(wresp.read().decode("utf-8"))["html"]
                self.assertIn('<video class="article-video"', whtml)
                self.assertIn(local_vurl, whtml)

                with urlopen(Request(f"{base}{local_vurl}", headers={"Range": "bytes=2-5"}), timeout=10) as rresp:
                    self.assertEqual(rresp.status, 206)
                    self.assertEqual(rresp.read(), b"2345")
            finally:
                server.shutdown()
                server.server_close()
                store.close()

    def test_zhuowei_demo_ux_upgrades_present(self) -> None:
        if not DEMO_ROOT.exists():
            self.skipTest("zhuowei-demo folder not present")
        css = (DEMO_ROOT / "styles" / "components.css").read_text(encoding="utf-8")
        self.assertIn('.blk[data-human="true"] {\r\n  border-left-color: transparent;' if "\r\n" in css else '.blk[data-human="true"] {\n  border-left-color: transparent;', css)
        self.assertIn(".blk-gap-plus", css)
        self.assertIn(".aicv-box", css)
        self.assertIn("max-width: 520px", css)
        self.assertIn(".btn-deep", css)

        html = (DEMO_ROOT / "index.html").read_text(encoding="utf-8")
        self.assertIn("aiPromptModal", html)
        self.assertIn("aiStylePromptInput", html)
        self.assertIn("aiContentPromptInput", html)
        self.assertIn("aiPromptGenerate", html)
        self.assertIn("立即生成", html)
        self.assertIn("mp.weixin.qq.com", html)
        self.assertIn("内容风格", html)
        self.assertIn("webFullModal", html)
        self.assertIn("workFullBtn", html)
        self.assertIn("workQuickFull", html)
        self.assertNotIn("bTplSeg", html)

        editor_js = (DEMO_ROOT / "scripts" / "editor.js").read_text(encoding="utf-8")
        self.assertIn("title-roll-btn", editor_js)
        self.assertIn("blk-video-player", editor_js)
        self.assertIn("0.75", editor_js)
        self.assertIn("0.25", editor_js)

        pathb_js = (DEMO_ROOT / "scripts" / "pathb.js").read_text(encoding="utf-8")
        self.assertNotIn("已剥离", pathb_js)


if __name__ == "__main__":
    unittest.main()
