"""Tests for Xiaohongshu Demo 1 + Demo 4 cards, Seedream integration (mocked HTTP), and scenario copy."""

from __future__ import annotations

import base64
import io
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from zhuowei_workbench.api import run_server  # noqa: E402
from zhuowei_workbench.cover_generator import (  # noqa: E402
    DEFAULT_SEEDREAM_PROMPT,
    call_seedream_image_api,
    generate_seedream_asset,
)
from zhuowei_workbench.domain import CanonicalArticle, CanonicalParagraph, ChannelDraft, FactAtom  # noqa: E402
from zhuowei_workbench.model_client import OfflineDeterministicModelClient, normalize_xhs_cards  # noqa: E402
from zhuowei_workbench.pipeline import WorkbenchService  # noqa: E402
from zhuowei_workbench.prompt_isolation import PromptGuardrailStore  # noqa: E402
from zhuowei_workbench.store import WorkbenchStore  # noqa: E402
from zhuowei_workbench.xiumi_compiler import XiumiCompiler  # noqa: E402


def _make_rgba_patch_bytes() -> bytes:
    im = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


class XhsEditorialCardTests(unittest.TestCase):
    def setUp(self) -> None:
        self._orig_env = {
            k: os.environ.get(k)
            for k in ("ZHUOWEI_OFFLINE_ONLY", "SEEDREAM_API_URL", "SEEDREAM_API_KEY", "SEEDREAM_MODEL")
        }

    def tearDown(self) -> None:
        for k, v in self._orig_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_channel_draft_defaults_backward_compatible(self) -> None:
        draft = ChannelDraft(channel="xiaohongshu", title="测试标题")
        self.assertEqual(draft.card_template, "editorial_list")
        self.assertEqual(draft.card_theme, "rose_journal")
        self.assertEqual(draft.card_style, {})
        self.assertEqual(draft.cards, [])

    def test_normalize_cards_supports_demo1_and_demo4_and_strips_urls(self) -> None:
        article = CanonicalArticle(
            title="Dravet 综合征国内引进进展",
            summary="近期三款在研新药临床阶段同步更新，部分品种已提交上市申请或进入招募阶段。",
            publish_date="2026-12-08",
            collection="医疗协作",
            paragraphs=[
                CanonicalParagraph(
                    paragraph_id="p_01",
                    order=1,
                    heading="核心进度",
                    text="截至 2026 年 12 月，已有品种进入关键试验阶段 https://example.com/secret 。",
                ),
                CanonicalParagraph(
                    paragraph_id="p_02",
                    order=2,
                    heading="入组提示",
                    text="具体入组标准与获益风险需由主治医生评估后共同决定。",
                ),
            ],
            fact_atoms=[
                FactAtom(fact_id="fact_01", category="clinical", statement="STK-001：海外注册研究推进中，国内正关注衔接路径。", source_paragraph_id="p_01"),
                FactAtom(fact_id="fact_02", category="clinical", statement="EPX-100：多项多中心临床同步评估持续发作控制表现。", source_paragraph_id="p_01"),
                FactAtom(fact_id="fact_03", category="clinical", statement="LP352：相关通道调节剂在研进度持续跟踪中。", source_paragraph_id="p_02"),
            ],
            disclaimer="本文仅作科普交流，不替代面诊；诊疗方案请由主治医生决定。",
        )
        cards_d1 = normalize_xhs_cards(None, title=article.title, summary=article.summary, article=article, content_style="medical_briefing", template="editorial_list")
        self.assertGreaterEqual(len(cards_d1), 2)
        self.assertEqual(cards_d1[0]["type"], "cover")
        self.assertIn("pill_text", cards_d1[0]["items"][0])

        cards_d4 = normalize_xhs_cards(None, title=article.title, summary=article.summary, article=article, content_style="interview_journal", template="paper_bold")
        self.assertEqual(len(cards_d4), 3)  # Demo 4 renders 1 item per card
        self.assertTrue(all(len(c["items"]) == 1 for c in cards_d4))
        serialized = json.dumps(cards_d1 + cards_d4, ensure_ascii=False)
        self.assertNotIn("https://example.com", serialized)

    def test_scenario_specific_promotional_copy_sample_a_and_b(self) -> None:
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
            try:
                bundle_a = service.create_from_official_fixture("A")
                xhs_a = bundle_a["drafts"]["xiaohongshu"]["payload"]
                self.assertEqual(xhs_a["card_template"], "editorial_list")
                self.assertIn("审评受理", xhs_a["body_markdown"])
                self.assertNotIn("把最关键的真实信息梳理成几张小卡片", xhs_a["body_markdown"])
                self.assertIn("seedreamPrompt", xhs_a["card_style"])

                bundle_b = service.create_from_official_fixture("B")
                xhs_b = bundle_b["drafts"]["xiaohongshu"]["payload"]
                self.assertEqual(xhs_b["card_template"], "paper_bold")
                self.assertEqual(xhs_b["card_theme"], "steel_poster")
                self.assertIn("个体经验", xhs_b["body_markdown"])
            finally:
                store.close()

    def test_seedream_api_payload_and_disabled_auto_call(self) -> None:
        os.environ["ZHUOWEI_OFFLINE_ONLY"] = "0"
        os.environ["SEEDREAM_API_URL"] = "https://ark.cn-beijing.volces.com/api/v3/images/generations"
        os.environ["SEEDREAM_API_KEY"] = "test-seedream-key"
        os.environ["SEEDREAM_MODEL"] = "doubao-seedream-5-5-261028"

        captured_reqs: list[tuple[str, dict[str, str], dict[str, object]]] = []
        png_bytes = _make_rgba_patch_bytes()

        class _FakeResp:
            def __init__(self, raw: bytes) -> None:
                self._raw = raw

            def read(self) -> bytes:
                return self._raw

            def __enter__(self) -> _FakeResp:
                return self

            def __exit__(self, *_: object) -> None:
                return None

        def _fake_urlopen(req_or_url: object, timeout: float = 90.0) -> _FakeResp:
            if isinstance(req_or_url, urllib.request.Request):
                captured_reqs.append(
                    (
                        req_or_url.full_url,
                        {k.lower(): v for k, v in req_or_url.header_items()},
                        json.loads((req_or_url.data or b"{}").decode("utf-8")),
                    )
                )
                return _FakeResp(json.dumps({"data": [{"url": "https://cdn.example/patch.png"}]}).encode("utf-8"))
            return _FakeResp(png_bytes)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
                # allow_live=False must NEVER hit remote URL
                res_off = generate_seedream_asset(
                    storage_dir=tmp_dir,
                    project_id="p_sd",
                    allow_live=False,
                )
                self.assertEqual(res_off["engine"], "seedream_configured_preview")
                self.assertEqual(len(captured_reqs), 0)

                # allow_live=True sends exact payload & Bearer token and downloads transparent PNG
                res_live = generate_seedream_asset(
                    storage_dir=tmp_dir,
                    project_id="p_sd",
                    allow_live=True,
                )
                self.assertEqual(res_live["engine"], "seedream")
                self.assertEqual(len(captured_reqs), 1)
                url, hdrs, body = captured_reqs[0]
                self.assertEqual(url, "https://ark.cn-beijing.volces.com/api/v3/images/generations")
                self.assertEqual(hdrs.get("authorization"), "Bearer test-seedream-key")
                self.assertEqual(body["model"], "doubao-seedream-5-5-261028")
                self.assertEqual(body["prompt"], DEFAULT_SEEDREAM_PROMPT)
                self.assertEqual(body["size"], "2K")
                self.assertEqual(body["response_format"], "url")
                self.assertEqual(body["output_format"], "png")
                self.assertEqual(body["background"], "transparent")
                self.assertEqual(body["stream"], False)
                self.assertEqual(body["watermark"], True)

                # Also test direct base64 fallback path on call_seedream_image_api
                b64_str = base64.b64encode(png_bytes).decode("ascii")
                with patch("urllib.request.urlopen", return_value=_FakeResp(json.dumps({"data": [{"b64_json": b64_str}]}).encode("utf-8"))):
                    out_bytes = call_seedream_image_api(prompt=DEFAULT_SEEDREAM_PROMPT)
                with Image.open(io.BytesIO(out_bytes)) as im:
                    self.assertEqual(im.mode, "RGBA")

    def test_api_endpoints_cards_and_seedream_preview(self) -> None:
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
            bundle = service.create_from_official_fixture("A")
            pid = bundle["project"]["project_id"]

            server = run_server(service=service, compiler=compiler, exports_dir=tmp_dir / "exports", port=0)
            host, port = server.server_address
            th = threading.Thread(target=server.serve_forever, daemon=True)
            th.start()
            try:
                req = urllib.request.Request(
                    f"http://{host}:{port}/api/projects/{pid}/xiaohongshu/cards",
                    data=json.dumps({"template": "paper_bold", "theme": "steel_poster"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=10) as resp:
                    self.assertEqual(resp.status, 200)
                    data = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(data["ok"])
                self.assertEqual(data["card_template"], "paper_bold")

                # allow_live=False returns configured transparent preview PNG without hitting external API
                req_sd = urllib.request.Request(
                    f"http://{host}:{port}/api/projects/{pid}/xiaohongshu/seedream",
                    data=json.dumps({"allow_live": False}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req_sd, timeout=10) as resp_sd:
                    self.assertEqual(resp_sd.status, 200)
                    sd = json.loads(resp_sd.read().decode("utf-8"))
                self.assertTrue(sd["ok"])
                self.assertEqual(sd["engine"], "seedream_configured_preview")
                self.assertEqual(sd["prompt_used"], DEFAULT_SEEDREAM_PROMPT)
            finally:
                server.shutdown()
                server.server_close()
                store.close()


if __name__ == "__main__":
    unittest.main()
