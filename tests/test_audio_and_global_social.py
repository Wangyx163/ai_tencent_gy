"""Tests for Doubao Seed Audio 1.5 director engine, upgraded Skills, inspirations API, and IG/TikTok/Douyin cards."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from zhuowei_workbench.api import run_server  # noqa: E402
from zhuowei_workbench.domain import CanonicalArticle, CanonicalParagraph, ChannelBlock, ChannelDraft  # noqa: E402
from zhuowei_workbench.model_client import OfflineDeterministicModelClient  # noqa: E402
from zhuowei_workbench.pipeline import WorkbenchService  # noqa: E402
from zhuowei_workbench.prompt_isolation import PromptGuardrailStore  # noqa: E402
from zhuowei_workbench.store import WorkbenchStore  # noqa: E402
from zhuowei_workbench.voiceover import (  # noqa: E402
    build_seed_audio_prompt,
    extract_spoken_script,
    synthesize_seed_audio_wav,
)
from zhuowei_workbench.xiumi_compiler import XiumiCompiler  # noqa: E402


class AudioAndGlobalSocialTests(unittest.TestCase):
    def setUp(self) -> None:
        self._orig_offline = os.environ.get("ZHUOWEI_OFFLINE_ONLY")
        os.environ["ZHUOWEI_OFFLINE_ONLY"] = "1"

    def tearDown(self) -> None:
        if self._orig_offline is None:
            os.environ.pop("ZHUOWEI_OFFLINE_ONLY", None)
        else:
            os.environ["ZHUOWEI_OFFLINE_ONLY"] = self._orig_offline

    def test_upgraded_skills_present_with_yaml_frontmatter(self) -> None:
        for rel in (
            "skills/douyin-writer/SKILL.md",
            "skills/tiktok-writer/SKILL.md",
            "skills/instagram-writer/SKILL.md",
            "skills/article-editor/SKILL.md",
        ):
            p = ROOT / rel
            self.assertTrue(p.exists(), f"Missing {rel}")
            txt = p.read_text(encoding="utf-8")
            self.assertTrue(txt.startswith("---\n"))
            self.assertIn("name:", txt)
            self.assertIn("description:", txt)
        self.assertIn("跨题材硬事实保护", (ROOT / "skills/article-editor/SKILL.md").read_text(encoding="utf-8"))

    def test_build_seed_audio_prompt_zh_and_en_segments(self) -> None:
        zh = build_seed_audio_prompt(
            "夜里摸到孩子额头烫那一秒。\n核心资料理顺清楚了。\n记得找主治医生对齐方案。",
            preset_id="parent_story",
            channel="douyin",
        )
        self.assertIn("“夜里摸到孩子额头烫那一秒。”", zh["director_prompt"])
        self.assertEqual(len(zh["segments"]), 3)
        self.assertLess(zh["segments"][0]["start_s"], zh["segments"][1]["start_s"])

        en = build_seed_audio_prompt(
            "When a child has Dravet syndrome, mild triggers matter.\nAlways ask your pediatric neurologist.",
            preset_id="tiktok_en_empathy",
            channel="tiktok",
        )
        self.assertEqual(en["language"], "en")
        self.assertIn('"When a child has Dravet syndrome, mild triggers matter."', en["director_prompt"])

    def test_synthesize_seed_audio_wav_mocked_download(self) -> None:
        class _FakeResp:
            def __init__(self, data: bytes) -> None:
                self._data = data

            def read(self) -> bytes:
                return self._data

            def __enter__(self) -> _FakeResp:
                return self

            def __exit__(self, *_: object) -> None:
                return None

        def _fake_urlopen(req: urllib.request.Request, timeout: int = 120) -> _FakeResp:
            if "contents/generations" in req.full_url:
                return _FakeResp(
                    json.dumps(
                        {
                            "model": "doubao-seed-audio-1-5-261128",
                            "content": {"audios": [{"url": "https://tos.local/demo.wav"}]},
                            "usage": {"duration_ms": 18500},
                        }
                    ).encode("utf-8")
                )
            return _FakeResp(b"RIFFdemo_wav_bytes")

        with tempfile.TemporaryDirectory() as tmp:
            out_wav = Path(tmp) / "vo.wav"
            res = synthesize_seed_audio_wav(
                prompt='温柔声线说道：[0.8s:3.2s]“夜里守夜不必硬扛。”',
                out_path=out_wav,
                api_key="test_key",
                urlopen_fn=_fake_urlopen,
            )
            self.assertTrue(res["ok"])
            self.assertEqual(res["engine"], "doubao_seed_audio_1_5")
            self.assertEqual(res["duration_ms"], 18500)
            self.assertEqual(out_wav.read_bytes(), b"RIFFdemo_wav_bytes")

    def test_extract_spoken_script_handles_tiktok_and_offline_cards_plus_api(self) -> None:
        tk_draft = ChannelDraft(
            channel="tiktok",
            title="Dravet Awareness",
            blocks=[
                ChannelBlock(block_type="quote", text="Caption: Share this guide. #DravetSyndrome"),
                ChannelBlock(block_type="paragraph", text="Scene 1 (0-4s): Warm home light. VO: Mild fever shifts fast."),
                ChannelBlock(block_type="paragraph", text="VO: Plan rescue steps with your doctor."),
            ],
        )
        spoken = extract_spoken_script(tk_draft)
        self.assertIn("Mild fever shifts fast.", spoken)
        self.assertIn("Plan rescue steps with your doctor.", spoken)
        self.assertNotIn("Caption:", spoken)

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
            proj = service.create_project(name="GlobalTest", overseas_authorized=True, content_style="medical_briefing")
            service.ingest_from_files_or_text(
                proj.project_id,
                raw_title="Dravet Ⅲ期药物与热敏感防护要点",
                raw_text="STK-001 国内已获受理，LP352 已启动招募，截至 2026 年 12 月。\n日常需提前准备退热预案并与主治医生沟通决定。",
            )
            service.build_canonical_article(proj.project_id)
            drafts = service.generate_channel_drafts(proj.project_id, channels=["douyin", "instagram", "tiktok"])

            for ch in ("douyin", "instagram", "tiktok"):
                cards = drafts[ch].payload["cards"]
                self.assertGreaterEqual(len(cards), 4, f"{ch} cards should have >=4 slides")
                self.assertNotIn("http://", json.dumps(cards, ensure_ascii=False))

            server = run_server(service=service, compiler=compiler, exports_dir=tmp_dir / "exports", port=0)
            host, port = server.server_address
            th = threading.Thread(target=server.serve_forever, daemon=True)
            th.start()
            try:
                with urllib.request.urlopen(f"http://{host}:{port}/api/inspirations?channel=douyin", timeout=10) as resp:
                    insp_data = json.loads(resp.read().decode("utf-8"))
                self.assertGreaterEqual(len(insp_data["inspirations"]), 2)
                self.assertTrue(any("Sx959gRRVYQ" in (it.get("url") or "") for it in insp_data["inspirations"]))

                req = urllib.request.Request(
                    f"http://{host}:{port}/api/projects/{proj.project_id}/audio/generate",
                    data=json.dumps({"channel": "douyin", "preset_id": "parent_story", "preview_prompt_only": True}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=10) as resp2:
                    p_res = json.loads(resp2.read().decode("utf-8"))
                self.assertTrue(p_res["preview_only"])
                self.assertIn("director_prompt", p_res)
                self.assertGreaterEqual(len(p_res["segments"]), 2)
            finally:
                server.shutdown()
                server.server_close()
                store.close()


class ExportHistoryAndThemeNamesTests(unittest.TestCase):
    def setUp(self) -> None:
        self._orig_offline = os.environ.get("ZHUOWEI_OFFLINE_ONLY")
        os.environ["ZHUOWEI_OFFLINE_ONLY"] = "1"

    def tearDown(self) -> None:
        if self._orig_offline is None:
            os.environ.pop("ZHUOWEI_OFFLINE_ONLY", None)
        else:
            os.environ["ZHUOWEI_OFFLINE_ONLY"] = self._orig_offline

    def test_theme_list_and_persistent_export_history_api(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            store = WorkbenchStore(tmp_dir / "exp.sqlite3")
            guardrails = PromptGuardrailStore(ROOT / "configs" / "prompt_guardrails.json")
            service = WorkbenchService(
                store=store,
                configs_dir=ROOT / "configs",
                storage_dir=tmp_dir / "storage",
                model_client=OfflineDeterministicModelClient(guardrails),
            )
            compiler = XiumiCompiler(ROOT / "configs" / "xiumi_themes.json")
            proj = service.create_project(name="导出历史测试", input_mode="confirmed", content_style="medical_briefing")
            service.ingest_from_files_or_text(
                proj.project_id,
                raw_title="Dravet 前沿药物进展",
                raw_text="一项研究评估了 SCN1A 基因修饰治疗对发作频率的影响，团队整理了多维度随访数据。",
            )
            service.build_canonical_article(proj.project_id)
            service.generate_channel_drafts(proj.project_id, channels=["website", "wechat", "xiaohongshu"])

            server = run_server(service=service, compiler=compiler, exports_dir=tmp_dir / "exports", port=0)
            host, port = server.server_address
            th = threading.Thread(target=server.serve_forever, daemon=True)
            th.start()
            try:
                base = f"http://{host}:{port}"
                with urllib.request.urlopen(f"{base}/api/health", timeout=10) as resp:
                    health = json.loads(resp.read().decode("utf-8"))
                theme_names = {t["id"]: t["name"] for t in health["themes"]}
                self.assertEqual(theme_names["cyber_zen_clean"], "默认模板")
                self.assertEqual(theme_names["zhuowei_frontier"], "前沿进展")
                self.assertEqual(theme_names["zhuowei_warm"], "卓蔚公益活动模板")
                self.assertEqual(theme_names["zhuowei_care"], "卓蔚照护科普模板")
                self.assertNotIn("zhuowei_story", theme_names)

                # Initially no exports
                with urllib.request.urlopen(f"{base}/api/projects/{proj.project_id}/exports", timeout=10) as resp:
                    empty_hist = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(empty_hist["exports"], [])

                # Server ZIP export automatically creates history entry + downloadable archive
                req_exp = urllib.request.Request(
                    f"{base}/api/projects/{proj.project_id}/export",
                    data=json.dumps({"channels": ["wechat"]}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req_exp, timeout=15) as resp:
                    exp_res = json.loads(resp.read().decode("utf-8"))
                self.assertIn("export_record", exp_res)
                rec = exp_res["export_record"]
                self.assertEqual(rec["channel"], "wechat")
                self.assertEqual(rec["export_type"], "channel_zip")
                dl_url = f"{base}{rec['download_url']}"
                with urllib.request.urlopen(dl_url, timeout=10) as dl_resp:
                    self.assertEqual(dl_resp.status, 200)
                    zip_blob = dl_resp.read()
                self.assertTrue(zip_blob.startswith(b"PK"))

                # Client-side channel export recording endpoint
                req_cli = urllib.request.Request(
                    f"{base}/api/projects/{proj.project_id}/exports",
                    data=json.dumps({
                        "channel": "xiaohongshu",
                        "export_type": "xhs_cards_zip",
                        "title": "小红书图文成套包 (.zip)",
                        "filename": "demo_xhs.zip",
                        "summary": "包含 4 张 1080×1440 PNG",
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req_cli, timeout=10) as resp:
                    cli_res = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(cli_res["ok"])

                # Bundle + /exports both return newest-first
                with urllib.request.urlopen(f"{base}/api/projects/{proj.project_id}", timeout=10) as resp:
                    bundle = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(len(bundle["exports"]), 2)
                self.assertEqual(bundle["exports"][0]["channel"], "xiaohongshu")
                self.assertEqual(bundle["exports"][1]["channel"], "wechat")
            finally:
                server.shutdown()
                server.server_close()
                store.close()


if __name__ == "__main__":
    unittest.main()
