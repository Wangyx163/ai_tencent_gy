from __future__ import annotations

import base64
import io
import json
import os
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from urllib.request import Request, urlopen

from PIL import Image

from zhuowei_workbench.api import run_server
from zhuowei_workbench.domain import CanonicalArticle, ChannelDraft
from zhuowei_workbench.exporter import export_project_zip
from zhuowei_workbench.model_client import OfflineDeterministicModelClient
from zhuowei_workbench.pipeline import WorkbenchService, strip_raw_html_tags
from zhuowei_workbench.prompt_isolation import PromptGuardrailStore
from zhuowei_workbench.store import WorkbenchStore
from zhuowei_workbench.xiumi_compiler import XiumiCompiler

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONFIGS_DIR = PROJECT_ROOT / "configs"


def _make_png_base64(size: tuple[int, int] = (320, 240)) -> str:
    im = Image.new("RGB", size, color=(43, 108, 176))
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


class TestWorkbenchUpgrades(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["ZHUOWEI_OFFLINE_ONLY"] = "1"

    def test_org_profile_injection_and_chinese_bilingual_gloss_suppression(self) -> None:
        guardrails = PromptGuardrailStore(CONFIGS_DIR / "prompt_guardrails.json")

        zh_prompt = guardrails.build_isolated_system_prompt(task_role="官网编辑", language="zh")
        self.assertIn("杭州卓蔚宝贝支持中心", zh_prompt)
        self.assertIn("卓蔚宝贝", zh_prompt)
        self.assertIn("我们", zh_prompt)
        self.assertIn("严禁在中文药名或医学名词后自动附加英文括号译注", zh_prompt)
        self.assertNotIn("-> phenobarbital", zh_prompt)
        self.assertNotIn("-> status epilepticus", zh_prompt)

        en_prompt = guardrails.build_isolated_system_prompt(task_role="Global Editor", language="en")
        self.assertIn("Hangzhou Zhuowei Baby Support Center", en_prompt)
        self.assertIn("-> phenobarbital", en_prompt)

        fixed, applied = guardrails.apply_asr_corrections("专位和哲位都是服务家庭的。")
        self.assertEqual(fixed, "卓蔚宝贝和卓蔚宝贝都是服务家庭的。")
        self.assertEqual({item["wrong"] for item in applied}, {"专位", "哲位"})

    def test_strip_raw_html_tags_keeps_channel_specs_intact(self) -> None:
        raw = "<section style='font-size:15px;line-height:1.85;'>第一段内容<br/>第二行</section>"
        self.assertEqual(strip_raw_html_tags(raw), "第一段内容\n第二行")

        # Confirm configs/channel_specs.json was intentionally not altered for Q3
        specs = json.loads((CONFIGS_DIR / "channel_specs.json").read_text(encoding="utf-8"))
        wechat_spec = next(c for c in specs["channels"] if c["id"] == "wechat")
        self.assertIn("<section style>", wechat_spec["rule_basis"])

    def test_inline_image_upload_insertion_and_xiumi_placeholder_slots(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            store = WorkbenchStore(tmp_path / "up.sqlite3")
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
                web_dir=PROJECT_ROOT / "web",
            )
            port = server.server_address[1]
            base = f"http://127.0.0.1:{port}"
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                def req(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
                    data = json.dumps(body).encode("utf-8") if body is not None else None
                    headers = {"Content-Type": "application/json"} if body is not None else {}
                    r = Request(f"{base}{path}", data=data, method=method, headers=headers)
                    with urlopen(r, timeout=10) as resp:
                        return resp.status, json.loads(resp.read().decode("utf-8"))

                _, created = req("POST", "/api/projects", {"name": "手动插图与秀米占位测试"})
                pid = created["project"]["project_id"]
                req(
                    "POST",
                    f"/api/projects/{pid}/ingest",
                    {
                        "raw_title": "家庭夜间陪伴分享",
                        "raw_text": "卓蔚宝贝与患儿家庭围绕夜间监测进行了深入交流。\n\n家长建议保持设备佩戴舒适且不要惊扰睡眠。",
                    },
                )
                req("POST", f"/api/projects/{pid}/canonical", {})
                _, drafts_res = req("POST", f"/api/projects/{pid}/drafts", {"channels": ["website", "wechat"]})

                # Upload manual inline image
                status, img_res = req(
                    "POST",
                    f"/api/projects/{pid}/images",
                    {
                        "filename": "night_watch.png",
                        "base64": _make_png_base64((400, 300)),
                        "caption": "家长记录的夜间观察笔记",
                    },
                )
                self.assertEqual(status, 200)
                img_id = img_res["image"]["image_id"]
                saved_filename = img_res["image"]["filename"]
                self.assertEqual(img_res["image"]["width"], 400)

                # Verify image is served via GET
                with urlopen(f"{base}{img_res['url']}", timeout=5) as img_resp:
                    self.assertEqual(img_resp.status, 200)
                    self.assertTrue(len(img_resp.read()) > 50)

                # Insert raw <section> code into one block + insert uploaded image into wechat blocks
                wx_payload = drafts_res["drafts"]["wechat"]["payload"]
                wx_payload["blocks"][1]["text"] = "<section style='color:#333'>清洗后的一段话</section>"
                wx_payload["blocks"].insert(
                    2,
                    {
                        "block_type": "image",
                        "text": "",
                        "image_id": img_id,
                        "caption": "现场手写记录",
                        "table_id": "",
                        "source_paragraph_ids": [],
                    },
                )
                _, rev_res = req(
                    "PUT",
                    f"/api/projects/{pid}/drafts/wechat",
                    {"payload": wx_payload, "confirm": True},
                )
                saved_blocks = rev_res["artifact"]["payload"]["blocks"]
                self.assertEqual(saved_blocks[1]["text"], "清洗后的一段话")
                self.assertNotIn("<section", saved_blocks[1]["text"])

                # Verify bundle sanitizes & returns uploaded image
                _, bundle = req("GET", f"/api/projects/{pid}")
                self.assertEqual(len(bundle["images"]), 1)
                self.assertNotIn("<section", bundle["drafts"]["wechat"]["payload"]["blocks"][1]["text"])

                # Verify Xiumi placeholder compilation & ZIP numbered export
                canon_obj = CanonicalArticle(**bundle["canonical"]["payload"])
                wx_obj = ChannelDraft(**bundle["drafts"]["wechat"]["payload"])
                images = service.store.list_images(pid)
                ph_res = compiler.compile_wechat_xiumi(
                    draft=wx_obj,
                    canonical=canon_obj,
                    images=images,
                    theme_id="zhuowei_warm",
                    image_src_mode="placeholder",
                )
                self.assertIn("【图 01 插图位】", ph_res["rich_html"])
                self.assertIn(f"01_{saved_filename}", ph_res["rich_html"])
                self.assertIn("▲ 现场手写记录", ph_res["rich_html"])
                self.assertEqual(len(ph_res["image_manifest"]), 1)

                zip_path = tmp_path / "numbered_bundle.zip"
                export_project_zip(
                    service=service,
                    compiler=compiler,
                    project_id=pid,
                    out_zip_path=zip_path,
                )
                with zipfile.ZipFile(zip_path, "r") as zf:
                    names = zf.namelist()
                    self.assertTrue(any(n.endswith("wechat_xiumi_paste_slots.html") for n in names))
                    self.assertTrue(
                        any(n.endswith(f"01_微信公众号_秀米直贴/images/01_{saved_filename}") for n in names)
                    )
            finally:
                server.shutdown()
                server.server_close()
                store.close()


if __name__ == "__main__":
    unittest.main()
