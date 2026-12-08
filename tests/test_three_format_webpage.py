from __future__ import annotations

import base64
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.request import Request, urlopen

from docx import Document
from docx.shared import Inches
from PIL import Image

from zhuowei_workbench.api import run_server
from zhuowei_workbench.model_client import OfflineDeterministicModelClient
from zhuowei_workbench.pipeline import WorkbenchService
from zhuowei_workbench.prompt_isolation import PromptGuardrailStore
from zhuowei_workbench.store import WorkbenchStore
from zhuowei_workbench.xiumi_compiler import XiumiCompiler
from zhuowei_workbench.xiumi_importer import (
    convert_source_to_webpage,
    parse_docx_to_verified_tree,
    parse_markdown_to_verified_tree,
    parse_xiumi_or_wechat_html,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONFIGS_DIR = PROJECT_ROOT / "configs"


def _make_png(path: Path, size: tuple[int, int] = (320, 220), color: tuple[int, int, int] = (50, 120, 170)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", size, color)
    img.save(path, format="PNG")
    return path


class TestThreeFormatWebpageConverter(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["ZHUOWEI_OFFLINE_ONLY"] = "1"

    def test_xiumi_html_supports_callout_video_gallery_references_and_qr_stripping(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            p1 = _make_png(tmp_path / "photo1.png", (600, 400))
            p2 = _make_png(tmp_path / "photo2.png", (600, 400))
            decor = _make_png(tmp_path / "leaf_bar.png", (600, 24))
            qr = _make_png(tmp_path / "qr_tail.png", (300, 300))

            rich_xiumi = f"""
            <section powered-by="xiumi.us">
              <h1>发烧与夜间照护实用指南</h1>
              <section style="background-color: #ebf8ff; border-radius: 8px; padding: 12px;">
                核心要点：孩子低热期间建议规律监测体温，并提前备好急救药物。
              </section>
              <h2>一、夜间观察怎么记</h2>
              <h3>1. 观察重点</h3>
              <ol>
                <li>记录发作前是否有发呆或大叫</li>
                <li>记录大动作开始到结束的时长</li>
              </ol>
              <hr />
              <iframe class="video_iframe" data-src="https://v.qq.com/txp/iframe/player.html?vid=abc" title="家长操作演示" data-cover=""></iframe>
              <img src="{p1.as_posix()}" width="600" height="400" alt="现场图一" />
              <img src="{p2.as_posix()}" width="600" height="400" alt="现场图二" />
              <h2>参考文献</h2>
              <p>1. 中国抗癫痫协会 Dravet 综合征诊疗共识（2024）</p>
              <img src="{decor.as_posix()}" width="600" height="24" alt="分隔条" />
              <p>扫码关注卓蔚宝贝支持中心</p>
              <img src="{qr.as_posix()}" width="300" height="300" alt="二维码" />
            </section>
            """
            tree, article, html_out = convert_source_to_webpage(
                source_format="xiumi_html",
                raw_html=rich_xiumi,
                images_out_dir=tmp_path / "out_imgs",
                download_remote_images=False,
            )
            self.assertEqual(tree.title, "发烧与夜间照护实用指南")
            self.assertEqual(len(tree.images), 2)
            self.assertEqual(len(tree.references), 1)
            self.assertEqual(article.disclaimer, "")
            self.assertNotIn('<aside class="disclaimer-box"', html_out)
            self.assertIn("section-callout", html_out)
            self.assertIn("<h3>1. 观察重点</h3>", html_out)
            self.assertIn("ordered-list", html_out)
            self.assertIn("video-card", html_out)
            self.assertIn("gallery-grid", html_out)
            self.assertIn('<details class="ref-box">', html_out)
            self.assertNotIn("qr_tail", html_out)
            self.assertNotIn("leaf_bar", html_out)

    def test_markdown_supports_frontmatter_tables_galleries_and_reminder_stripping(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            _make_png(tmp_path / "assets" / "a.png", (480, 320))
            _make_png(tmp_path / "assets" / "b.png", (480, 320))
            md = """---
title: 夜间发作访谈后的照护梳理
date: 2026-12-06
collection: 照护科普
tags: [夜间照护, 复诊记录]
template: care_handbook
---

> **核心要点**：本篇保留家庭照护具体细节，支持 **行内加粗** 与 [官网说明](https://dravet.cn/help)。

## 夜里靠什么发现异常

### 陪护与设备局限

- 大人轮流陪睡
- 摄像头动作太小不报警

1. 记下发作时间点
2. 记下持续时长

| 设备 | 优势 | 局限 |
| --- | --- | --- |
| 血氧仪 | 方便看数值 | 无法提前预测 |

![图一](assets/a.png)
![图二](assets/b.png)

## 参考资料

- 家庭访谈纪要编号 M01-M08

---

## 待核实与发布提醒

- 内部审稿备注不应出现在网页里
"""
            tree = parse_markdown_to_verified_tree(
                md,
                images_out_dir=tmp_path / "out",
                base_dir=tmp_path,
                download_remote_images=False,
            )
            self.assertEqual(tree.detected_input_mode, "confirmed")
            self.assertEqual(len(tree.tables), 1)
            self.assertEqual(len(tree.images), 2)
            self.assertTrue(all(im.gallery_group for im in tree.images))
            self.assertEqual(len(tree.references), 1)
            _, article, html_out = convert_source_to_webpage(
                source_format="markdown",
                raw_markdown=md,
                base_dir=tmp_path,
                images_out_dir=tmp_path / "out2",
                download_remote_images=False,
            )
            self.assertEqual(article.template_id, "care_handbook")
            self.assertIn("<strong>行内加粗</strong>", html_out)
            self.assertIn('href="https://dravet.cn/help"', html_out)
            self.assertIn("gallery-grid", html_out)
            self.assertIn("<table class=\"data-table\">", html_out)
            self.assertNotIn("内部审稿备注", html_out)
            self.assertNotIn('<aside class="disclaimer-box"', html_out)

            # Transcript detection check
            transcript_md = "\n".join(
                [
                    "A(00:01:10): 晚上一般是谁守着孩子？",
                    "B(00:02:00): 家里两个人轮流。",
                    "A(00:03:05): 摄像头能看到吗？",
                ]
            )
            tr_tree = parse_markdown_to_verified_tree(transcript_md)
            self.assertEqual(tr_tree.detected_input_mode, "transcript")

    def test_docx_losslessly_converts_headings_lists_table_and_images_to_webpage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            img_path = _make_png(tmp_path / "clinic.png", (500, 360))
            docx_file = tmp_path / "sample_article.docx"

            doc = Document()
            doc.add_heading("春季户外活动照护手册", level=0)
            p_head = doc.add_heading("一、出门前检查清单", level=1)
            self.assertIsNotNone(p_head)
            doc.add_heading("1. 随身物品", level=3)
            doc.add_paragraph("提前查看天气与步行时间。", style="List Bullet")
            doc.add_paragraph("随身携带急救用药。", style="List Bullet")
            doc.add_paragraph("首先观察孩子精神状态", style="List Number")
            doc.add_paragraph("其次控制连续行走时长", style="List Number")
            doc.add_picture(str(img_path), width=Inches(3.2))
            doc.add_paragraph("▲ 春季户外陪护示意图")
            tbl = doc.add_table(rows=2, cols=2)
            tbl.cell(0, 0).text = "项目"
            tbl.cell(0, 1).text = "建议"
            tbl.cell(1, 0).text = "步行"
            tbl.cell(1, 1).text = "分段休息"
            doc.add_heading("参考文献", level=1)
            doc.add_paragraph("家长照护经验汇编（2026）")
            doc.save(docx_file)

            tree = parse_docx_to_verified_tree(docx_file, images_out_dir=tmp_path / "docx_imgs")
            self.assertEqual(tree.source_kind, "docx")
            self.assertEqual(tree.title, "春季户外活动照护手册")
            self.assertEqual(len(tree.images), 1)
            self.assertEqual(tree.images[0].caption, "春季户外陪护示意图")
            self.assertEqual(len(tree.tables), 1)
            self.assertEqual(len(tree.references), 1)

            _, _, html_out = convert_source_to_webpage(
                source_format="docx",
                docx_path=docx_file,
                images_out_dir=tmp_path / "docx_web_imgs",
            )
            self.assertIn("春季户外活动照护手册", html_out)
            self.assertIn("<h3>1. 随身物品</h3>", html_out)
            self.assertIn("ordered-list", html_out)
            self.assertIn("春季户外陪护示意图", html_out)
            self.assertIn("data-table", html_out)
            self.assertIn("ref-box", html_out)
            self.assertNotIn('<aside class="disclaimer-box"', html_out)

    def test_rest_api_convert_webpage_and_project_live_webpage_preview(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            docx_file = tmp_path / "api_doc.docx"
            doc = Document()
            doc.add_heading("工作台直转测试文档", level=0)
            doc.add_heading("核心要点", level=1)
            doc.add_paragraph("核心要点：这是直接从 Word 转成的在线网页。")
            doc.save(docx_file)
            docx_b64 = base64.b64encode(docx_file.read_bytes()).decode("ascii")

            store = WorkbenchStore(tmp_path / "conv_api.sqlite3")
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
            )
            port = server.server_address[1]
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                base = f"http://127.0.0.1:{port}"

                # 1. Markdown -> Webpage via /api/convert/webpage
                req1 = Request(
                    f"{base}/api/convert/webpage",
                    data=json.dumps(
                        {
                            "source_format": "markdown",
                            "markdown": "# API 测试标题\n\n## 第一节\n\n正文 **加粗** 内容。",
                            "template_id": "care_handbook",
                            "download_remote_images": False,
                        }
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urlopen(req1, timeout=10) as resp:
                    body1 = json.loads(resp.read().decode("utf-8"))
                self.assertIn("<strong>加粗</strong>", body1["html"])
                self.assertIn('data-template="care_handbook"', body1["html"])

                # 2. DOCX base64 -> Project creation + multi-channel drafts
                req2 = Request(
                    f"{base}/api/convert/webpage",
                    data=json.dumps(
                        {
                            "source_format": "docx",
                            "target": "project",
                            "docx_base64": docx_b64,
                            "file_name": "api_doc.docx",
                            "channels": ["website", "wechat"],
                        }
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urlopen(req2, timeout=10) as resp:
                    body2 = json.loads(resp.read().decode("utf-8"))
                pid = body2["bundle"]["project"]["project_id"]

                # 3. Edit website draft with new block types (h3, ordered_list, divider) & preview via GET /webpage
                web_payload = dict(body2["bundle"]["drafts"]["website"]["payload"])
                web_payload["blocks"] = [
                    {"block_type": "h2", "text": "编辑后章节", "source_paragraph_ids": ["p_01"]},
                    {"block_type": "h3", "text": "无语法子标题", "source_paragraph_ids": []},
                    {"block_type": "ordered_list", "text": "第一步\n第二步", "source_paragraph_ids": []},
                    {"block_type": "divider", "text": "", "source_paragraph_ids": []},
                ]
                req3 = Request(
                    f"{base}/api/projects/{pid}/drafts/website",
                    data=json.dumps({"payload": web_payload, "confirm": True}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="PUT",
                )
                with urlopen(req3, timeout=10) as resp:
                    self.assertEqual(resp.status, 200)

                with urlopen(f"{base}/api/projects/{pid}/webpage?raw=1&template=medical_briefing", timeout=10) as resp:
                    ctype = resp.headers.get("Content-Type", "")
                    preview_html = resp.read().decode("utf-8")
                self.assertIn("text/html", ctype)
                self.assertIn('data-template="medical_briefing"', preview_html)
                self.assertIn("<h3>无语法子标题</h3>", preview_html)
                self.assertIn("ordered-list", preview_html)
                self.assertIn("section-divider", preview_html)
            finally:
                server.shutdown()
                server.server_close()
                store.close()


if __name__ == "__main__":
    unittest.main()
