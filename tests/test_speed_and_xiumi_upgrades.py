from __future__ import annotations

import io
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, urlopen

import fitz
from docx import Document
from PIL import Image, ImageDraw

from zhuowei_workbench.api import run_server
from zhuowei_workbench.domain import AssetImage, CanonicalParagraph, ChannelBlock, ChannelDraft, CanonicalArticle
from zhuowei_workbench.grounding import align_images_to_paragraphs
from zhuowei_workbench.ingestion import ingest_pdf
from zhuowei_workbench.model_client import OfflineDeterministicModelClient
from zhuowei_workbench.pipeline import WorkbenchService
from zhuowei_workbench.prompt_isolation import PromptGuardrailStore
from zhuowei_workbench.store import WorkbenchStore
from zhuowei_workbench.web_skills import WebSection, align_and_caption_images
from zhuowei_workbench.xiumi_compiler import XiumiCompiler
from zhuowei_workbench.xiumi_importer import parse_xiumi_or_wechat_html

ROOT = Path(__file__).resolve().parents[1]


def _make_docx_bytes(text: str) -> bytes:
    doc = Document()
    doc.add_paragraph(text)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _make_large_multi_page_pdf(pdf_path: Path) -> None:
    doc = fitz.open()
    for page_i in range(4):
        page = doc.new_page()
        page.insert_text(
            (72, 72),
            f"Dravet Syndrome Clinical Study Section {page_i + 1}\n\n"
            "Detailed cohort follow-up across 42 pediatric patients showed structured monitoring improved readiness.",
            fontsize=11,
        )
        # Wide 1800x900 distinct figure on each page so PDF keeps distinct xrefs
        im = Image.new("RGB", (1800, 900), color=(235, 242, 250))
        draw = ImageDraw.Draw(im)
        draw.rectangle([40, 40, 1760, 860], outline=(29, 91, 140), width=8)
        draw.rectangle([120 + page_i * 60, 120, 420 + page_i * 60, 320], fill=(40 * page_i + 30, 100, 180))
        draw.line([100, 700, 600, 420, 1100, 260, 1650, 140], fill=(14, 126, 103), width=8)
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        page.insert_image(fitz.Rect(72, 160, 472, 360), stream=buf.getvalue())
    doc.save(str(pdf_path))
    doc.close()


def _encode_multipart(fields: dict[str, str], file_field: str, filename: str, file_bytes: bytes, mime: str) -> tuple[bytes, str]:
    boundary = "----ZhuoweiTestBoundary7f8a9c"
    parts: list[bytes] = []
    for k, v in fields.items():
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8")
        )
    parts.append(
        (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{file_field}\"; filename=\"{filename}\"\r\n"
            f"Content-Type: {mime}\r\n\r\n"
        ).encode("utf-8")
        + file_bytes
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


class TestSpeedAndXiumiUpgrades(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["ZHUOWEI_OFFLINE_ONLY"] = "1"

    def test_multipart_binary_ingest_docx_and_pdf_and_preview_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            store = WorkbenchStore(str(tmp_dir / "db.sqlite3"))
            guardrails = PromptGuardrailStore(ROOT / "configs" / "prompt_guardrails.json")
            service = WorkbenchService(
                store=store,
                configs_dir=ROOT / "configs",
                storage_dir=tmp_dir / "storage",
                model_client=OfflineDeterministicModelClient(guardrails),
            )
            compiler = XiumiCompiler(ROOT / "configs" / "xiumi_themes.json")
            server = run_server(service=service, compiler=compiler, exports_dir=tmp_dir / "exports", port=0)
            host, port = server.server_address
            th = threading.Thread(target=server.serve_forever, daemon=True)
            th.start()

            try:
                # 1. Create project + multipart .docx binary upload
                req_proj = Request(
                    f"http://{host}:{port}/api/projects",
                    data=json.dumps({"name": "MultipartDocx", "content_style": "interview_journal"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urlopen(req_proj, timeout=10) as r:
                    pid_docx = json.loads(r.read().decode("utf-8"))["project"]["project_id"]

                docx_bytes = _make_docx_bytes("这是一段测试访谈正文，包含夜间看护记录与就医沟通细节，总字数足够触发正常解析。")
                mp_body, mp_ctype = _encode_multipart(
                    {"input_mode": "confirmed"},
                    "file",
                    "sample.docx",
                    docx_bytes,
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
                req_ing = Request(
                    f"http://{host}:{port}/api/projects/{pid_docx}/ingest",
                    data=mp_body,
                    headers={"Content-Type": mp_ctype},
                    method="POST",
                )
                with urlopen(req_ing, timeout=10) as r:
                    ing_res = json.loads(r.read().decode("utf-8"))
                self.assertGreaterEqual(len(ing_res["project"]["raw_paragraphs"]), 1)

                # 2. Create project + multipart .pdf binary upload
                req_proj2 = Request(
                    f"http://{host}:{port}/api/projects",
                    data=json.dumps({"name": "MultipartPdf", "content_style": "medical_briefing"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urlopen(req_proj2, timeout=10) as r:
                    pid_pdf = json.loads(r.read().decode("utf-8"))["project"]["project_id"]

                pdf_path = tmp_dir / "paper.pdf"
                _make_large_multi_page_pdf(pdf_path)
                mp_pdf, mp_pdf_ctype = _encode_multipart(
                    {"input_mode": "confirmed"},
                    "file",
                    "paper.pdf",
                    pdf_path.read_bytes(),
                    "application/pdf",
                )
                req_ing2 = Request(
                    f"http://{host}:{port}/api/projects/{pid_pdf}/ingest",
                    data=mp_pdf,
                    headers={"Content-Type": mp_pdf_ctype},
                    method="POST",
                )
                with urlopen(req_ing2, timeout=15) as r:
                    ing_pdf_res = json.loads(r.read().decode("utf-8"))
                self.assertGreaterEqual(len(ing_pdf_res["images"]), 1)

                # 3. Preview cache hit & invalidation on PUT draft revision
                service.build_canonical_article(pid_pdf)
                service.generate_channel_drafts(pid_pdf, channels=["website", "wechat"])

                with patch.object(compiler, "compile_wechat_xiumi", wraps=compiler.compile_wechat_xiumi) as spy_xm:
                    with urlopen(f"http://{host}:{port}/api/projects/{pid_pdf}/xiumi?theme=zhuowei_frontier", timeout=10) as r1:
                        d1 = json.loads(r1.read().decode("utf-8"))
                    count_after_first = spy_xm.call_count
                    with urlopen(f"http://{host}:{port}/api/projects/{pid_pdf}/xiumi?theme=zhuowei_frontier", timeout=10) as r2:
                        d2 = json.loads(r2.read().decode("utf-8"))
                    self.assertEqual(spy_xm.call_count, count_after_first)
                    self.assertEqual(d1["rich_html"], d2["rich_html"])

                    # Modify wechat draft -> version bumps -> cache invalidated cleanly
                    wechat_ver = service.store.get_active_artifact(pid_pdf, "wechat")
                    updated_payload = dict(wechat_ver.payload)
                    updated_payload["title"] = "修订后的前沿科普标题"
                    put_req = Request(
                        f"http://{host}:{port}/api/projects/{pid_pdf}/drafts/wechat",
                        data=json.dumps({"payload": updated_payload, "confirm": False}).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="PUT",
                    )
                    with urlopen(put_req, timeout=10) as pr:
                        self.assertEqual(pr.status, 200)

                    with urlopen(f"http://{host}:{port}/api/projects/{pid_pdf}/xiumi?theme=zhuowei_frontier", timeout=10) as r3:
                        d3 = json.loads(r3.read().decode("utf-8"))
                    self.assertGreater(spy_xm.call_count, count_after_first)
                    self.assertIn("修订后的前沿科普标题", d3["rich_html"])
            finally:
                server.shutdown()
                server.server_close()
                store.close()

    def test_large_pdf_image_cap_and_jpeg_downscale(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            pdf_path = tmp_dir / "multi.pdf"
            _make_large_multi_page_pdf(pdf_path)

            doc, imgs = ingest_pdf(
                pdf_path,
                project_id="p_pdf_cap",
                images_out_dir=tmp_dir / "imgs",
                max_images=10,
                max_image_pages=2,
            )
            self.assertEqual(len(imgs), 2)
            self.assertGreaterEqual(len(doc.raw_paragraphs), 4)
            for im in imgs:
                self.assertTrue(im.filename.endswith(".jpg"))
                self.assertLessEqual(im.width, 1400)
                self.assertTrue(Path(im.file_path).exists())

    def test_parallel_remote_image_prefetch_preserves_order(self) -> None:
        urls = [
            "https://example.org/img_a.png",
            "https://example.org/img_b.png",
            "https://example.org/img_c.png",
        ]
        colors = {
            urls[0]: (210, 40, 40),
            urls[1]: (40, 210, 40),
            urls[2]: (40, 40, 210),
        }
        delays = {urls[0]: 0.06, urls[1]: 0.01, urls[2]: 0.03}

        class _FakeImgResp:
            def __init__(self, data: bytes) -> None:
                self._data = data

            def read(self) -> bytes:
                return self._data

            def __enter__(self) -> "_FakeImgResp":
                return self

            def __exit__(self, *args) -> None:
                return None

        def _fake_urlopen(req, timeout=10):
            u = req.full_url if hasattr(req, "full_url") else str(req)
            time.sleep(delays.get(u, 0.0))
            im = Image.new("RGB", (260, 180), color=colors[u])
            ImageDraw.Draw(im).line([(0, 0), (260, 180)], fill=(255, 255, 255), width=6)
            buf = io.BytesIO()
            im.save(buf, format="PNG")
            return _FakeImgResp(buf.getvalue())

        raw_html = "".join(
            f'<section><h2>第{i}节</h2><p>正文测试段落内容足够完整。第{i}节描述细节。</p><img src="{u}" alt="图{i}"></section>'
            for i, u in enumerate(urls, start=1)
        )
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "imgs"
            with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
                tree = parse_xiumi_or_wechat_html(
                    raw_html,
                    images_out_dir=out_dir,
                    download_remote_images=True,
                )
            self.assertEqual([im.src for im in tree.images], urls)
            self.assertTrue(all(Path(im.local_path).exists() for im in tree.images))

    def test_few_shot_image_captions_and_no_double_prefix(self) -> None:
        skill_text = (ROOT / "skills" / "03-image-narrative-aligner.md").read_text(encoding="utf-8")
        self.assertIn("Few-Shot", skill_text)
        self.assertIn("图1：", skill_text)
        self.assertNotIn("15～28 字", skill_text)

        imgs = [
            AssetImage(
                image_id="img_1",
                project_id="p_cap",
                filename="stk.png",
                file_path="",
                width=800,
                height=500,
                nearby_caption_hint="STK-001",
            ),
            AssetImage(
                image_id="img_2",
                project_id="p_cap",
                filename="venue.png",
                file_path="",
                width=900,
                height=600,
                scene_type="venue_overview",
                micro_label="图9：重复前缀现场照",
            ),
        ]
        paras = [
            CanonicalParagraph(paragraph_id="p_01", order=1, heading="STK-001 进度", text="STK-001 国内受理。", visual_slot_need="materials"),
            CanonicalParagraph(paragraph_id="p_02", order=2, heading="圆桌开幕", text="多方交流现场。", visual_slot_need="venue_overview"),
        ]
        placements = align_images_to_paragraphs(imgs, paras)
        self.assertEqual(len(placements), 2)
        self.assertTrue(placements[0].contextual_caption.startswith("图1："))
        self.assertTrue(placements[1].contextual_caption.startswith("图2："))
        self.assertNotIn("图9：", placements[1].contextual_caption)

        secs = [
            WebSection(section_id="sec_01", heading="STK-001 受理"),
            WebSection(section_id="sec_02", heading="交流现场"),
        ]
        _, matches, _ = align_and_caption_images(sections=secs, images=imgs)
        for idx, m in enumerate(matches, start=1):
            self.assertTrue(m.caption.startswith(f"图{idx}："), f"unexpected caption: {m.caption}")
            self.assertLessEqual(len(m.caption), 24)

    def test_xiumi_video_manifest_includes_download_url(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vdir = Path(tmp) / "videos"
            vdir.mkdir()
            (vdir / "vid_01.mp4").write_bytes(b"fake-mp4-bytes")
            compiler = XiumiCompiler(ROOT / "configs" / "xiumi_themes.json")
            canon = CanonicalArticle(title="测试含视频文章", summary="导读", publish_date="2026-12-05")
            draft = ChannelDraft(
                channel="wechat",
                title="测试含视频文章",
                summary="导读",
                blocks=[
                    ChannelBlock(
                        block_type="video",
                        text="家长现场视频分享",
                        caption="家长现场视频分享",
                        meta={"video_id": "vid_01", "local_url": "/api/projects/p1/videos/vid_01.mp4"},
                    )
                ],
            )
            res = compiler.compile_wechat_xiumi(
                draft=draft,
                canonical=canon,
                images=[],
                theme_id="zhuowei_warm",
                image_src_mode="api_url",
                project_id="p1",
                videos_dir=vdir,
            )
            self.assertEqual(len(res["video_manifest"]), 1)
            self.assertEqual(res["video_manifest"][0]["download_url"], "/api/projects/p1/videos/vid_01.mp4")


if __name__ == "__main__":
    unittest.main()
