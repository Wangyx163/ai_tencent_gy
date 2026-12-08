from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.request import Request, urlopen

from zhuowei_workbench.api import run_server
from zhuowei_workbench.model_client import OfflineDeterministicModelClient
from zhuowei_workbench.pipeline import WorkbenchService
from zhuowei_workbench.prompt_isolation import PromptGuardrailStore
from zhuowei_workbench.store import WorkbenchStore
from zhuowei_workbench.xiumi_compiler import XiumiCompiler
from zhuowei_workbench.xiumi_importer import (
    convert_verified_html_to_webpage,
    convert_verified_to_canonical_and_xiumi,
    import_verified_into_workbench,
    parse_xiumi_or_wechat_html,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONFIGS_DIR = PROJECT_ROOT / "configs"

SAMPLE_XIUMI_HTML = """
<section powered-by="xiumi.us" style="padding:10px;background:#fff;">
  <p>点击上方蓝字关注我们</p>
  <section style="margin-bottom:16px;">
    <h1>卓蔚宝贝行稳致远交流会圆满回顾</h1>
    <p>发布日期：2026-11-20</p>
  </section>
  <section style="background-color: #2b6cb0; font-weight: 700;">一、多方代表交流进展</section>
  <section>
    <p>来自多地的临床医生与患儿家长代表齐聚一堂，围绕步态康复与日常照护经验展开务实交流，详见 https://example.org/out 。</p>
    <ul>
      <li>步态训练需在康复师指导下循序渐进</li>
      <li>日常记录发作频率有助于复诊评估</li>
    </ul>
    <blockquote>“只要一步一步坚持练习，孩子站稳的那一刻全家都很欣慰。”</blockquote>
    <img data-src="https://mmbiz.qpic.cn/mmbiz_png/demo_speaker.png" width="900" height="600" alt="交流会现场" />
    <p>▲ 临床专家与家长代表在交流会现场讨论</p>
    <img src="https://img.xiumi.us/spacer.png" width="16" height="16" alt="" />
  </section>
  <section style="font-weight:bold;">二、活动对比数据</section>
  <table>
    <thead><tr><th>项目阶段</th><th>覆盖家庭</th><th>支持形式</th></tr></thead>
    <tbody><tr><td>第一期</td><td>40个家庭</td><td>康复评估与器械指导</td></tr></tbody>
  </table>
  <p>扫码关注公众号 · 往期推荐</p>
  <p>阅读原文</p>
</section>
"""


class TestXiumiImporter(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["ZHUOWEI_OFFLINE_ONLY"] = "1"

    def test_parse_nested_xiumi_html_strips_boilerplate_and_keeps_image_binding(self) -> None:
        tree = parse_xiumi_or_wechat_html(SAMPLE_XIUMI_HTML, download_remote_images=False)
        self.assertEqual(tree.source_kind, "xiumi_html")
        self.assertEqual(tree.title, "卓蔚宝贝行稳致远交流会圆满回顾")
        self.assertEqual(tree.publish_date, "2026-11-20")
        self.assertGreaterEqual(len(tree.sections), 2)
        self.assertEqual(len(tree.tables), 1)
        # Spacer 16x16 must be skipped; only real image remains bound to section 1
        self.assertEqual(len(tree.images), 1)
        self.assertEqual(tree.images[0].section_id, tree.sections[0].section_id)
        self.assertEqual(tree.images[0].caption, "临床专家与家长代表在交流会现场讨论")
        # Boilerplate recorded & stripped from body
        all_body = "\n".join(p for s in tree.sections for p in s.paragraphs)
        self.assertIn("步态康复与日常照护经验展开务实交流", all_body)
        self.assertNotIn("点击上方蓝字", all_body)
        self.assertNotIn("往期推荐", all_body)
        self.assertTrue(any("点击上方蓝字" in b for b in tree.stripped_boilerplate))

    def test_xiumi_to_webpage_preserves_exact_text_and_renders_html5(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _, article, html_out = convert_verified_html_to_webpage(
                SAMPLE_XIUMI_HTML,
                images_out_dir=Path(tmp) / "imgs",
                live=False,
                download_remote_images=False,
            )
        self.assertEqual(article.mode, "verified_lossless_migration")
        self.assertIn("<!DOCTYPE html>", html_out)
        self.assertIn("围绕步态康复与日常照护经验展开务实交流", html_out)
        self.assertIn('<ul class="section-bullets">', html_out)
        self.assertIn('<table class="data-table">', html_out)
        self.assertIn("临床专家与家长代表在交流会现场讨论", html_out)

    def test_webpage_html_roundtrip_to_xiumi_strips_external_urls(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _, _, webpage_html = convert_verified_html_to_webpage(
                SAMPLE_XIUMI_HTML,
                images_out_dir=Path(tmp) / "imgs",
                live=False,
                download_remote_images=False,
            )
        tree = parse_xiumi_or_wechat_html(webpage_html, download_remote_images=False)
        compiler = XiumiCompiler(CONFIGS_DIR / "xiumi_themes.json")
        compiled = convert_verified_to_canonical_and_xiumi(tree, compiler=compiler, theme_id="zhuowei_warm")
        self.assertGreater(compiled["external_links_stripped"], 0)
        self.assertIn('powered-by="xiumi.us"', compiled["rich_html"])
        self.assertTrue(compiled["stats"]["inline_style_safe"])
        self.assertNotIn("https://example.org/out", compiled["rich_html"])
        self.assertIn("- 步态训练需在康复师指导下循序渐进", compiled["xiumi_import_markdown"])

    def test_verified_xiumi_import_into_workbench_generates_xiaohongshu_draft(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            store = WorkbenchStore(tmp_path / "imp.sqlite3")
            offline = OfflineDeterministicModelClient(
                PromptGuardrailStore(CONFIGS_DIR / "prompt_guardrails.json")
            )
            service = WorkbenchService(
                store=store,
                configs_dir=CONFIGS_DIR,
                storage_dir=tmp_path / "storage",
                model_client=offline,
            )
            try:
                res = import_verified_into_workbench(
                    service,
                    raw_html=SAMPLE_XIUMI_HTML,
                    channels=["website", "wechat", "xiaohongshu"],
                    download_remote_images=False,
                )
                bundle = res["bundle"]
                canon_paras = bundle["canonical"]["payload"]["paragraphs"]
                self.assertTrue(any("步态康复与日常照护经验展开务实交流" in p["text"] for p in canon_paras))
                xhs = bundle["drafts"]["xiaohongshu"]["payload"]
                self.assertNotIn("https://example.org/out", xhs["body_markdown"])
                self.assertGreater(len(xhs["hashtags"]), 0)
            finally:
                store.close()

    def test_rest_api_import_xiumi_endpoint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            store = WorkbenchStore(tmp_path / "api_imp.sqlite3")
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
            server = run_server(
                service=service,
                compiler=compiler,
                exports_dir=tmp_path / "exports",
                host="127.0.0.1",
                port=0,
            )
            port = server.server_address[1]
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                base = f"http://127.0.0.1:{port}"
                req1 = Request(
                    f"{base}/api/import/xiumi",
                    data=json.dumps({"html": SAMPLE_XIUMI_HTML, "target": "webpage", "live": False}).encode("utf-8"),
                    method="POST",
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(req1, timeout=10) as resp1:
                    d1 = json.loads(resp1.read().decode("utf-8"))
                self.assertIn("<!DOCTYPE html>", d1["html"])
                self.assertEqual(d1["verified_tree"]["title"], "卓蔚宝贝行稳致远交流会圆满回顾")

                req2 = Request(
                    f"{base}/api/import/xiumi",
                    data=json.dumps({"html": d1["html"], "target": "xiumi", "theme_id": "cyber_zen_clean"}).encode("utf-8"),
                    method="POST",
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(req2, timeout=10) as resp2:
                    d2 = json.loads(resp2.read().decode("utf-8"))
                self.assertIn('powered-by="xiumi.us"', d2["xiumi"]["rich_html"])
            finally:
                server.shutdown()
                server.server_close()
                store.close()


if __name__ == "__main__":
    unittest.main()
