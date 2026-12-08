from __future__ import annotations

import base64
import io
import json
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from urllib.request import Request, urlopen

from zhuowei_workbench.api import run_server
from zhuowei_workbench.model_client import OfflineDeterministicModelClient
from zhuowei_workbench.pipeline import WorkbenchService
from zhuowei_workbench.prompt_isolation import PromptGuardrailStore
from zhuowei_workbench.store import WorkbenchStore
from zhuowei_workbench.xiumi_compiler import XiumiCompiler

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONFIGS_DIR = PROJECT_ROOT / "configs"


class TestHeadlessAPI(unittest.TestCase):
    def _req(self, base: str, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        req = Request(f"{base}{path}", data=data, method=method, headers=headers)
        with urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def test_end_to_end_rest_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            store = WorkbenchStore(tmp_path / "api.sqlite3")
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
                with urlopen(f"{base}/", timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    html_txt = resp.read().decode("utf-8")
                    self.assertIn("卓蔚宝贝", html_txt)

                with urlopen(f"{base}/scripts/main.js", timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertIn("probeApi", resp.read().decode("utf-8"))

                code, health = self._req(base, "GET", "/api/health")
                self.assertEqual(code, 200)
                self.assertTrue(health["ok"])

                _, created = self._req(base, "POST", "/api/projects", {"name": "API测试活动"})
                pid = created["project"]["project_id"]

                _, ing = self._req(
                    base,
                    "POST",
                    f"/api/projects/{pid}/ingest",
                    {
                        "raw_title": "儿童健康公益活动回顾",
                        "raw_text": "12月5日，卓蔚宝贝支持中心举办线上医患对话会，120位家庭参与。\n\n专家就Dravet综合征夜间发作与日常照护进行交流，建议所有调药决策与医生共同制定。",
                    },
                )
                self.assertEqual(len(ing["project"]["raw_paragraphs"]), 2)

                _, canon = self._req(base, "POST", f"/api/projects/{pid}/canonical", {})
                self.assertEqual(canon["canonical"]["channel"], "canonical")

                _, drafts = self._req(
                    base,
                    "POST",
                    f"/api/projects/{pid}/drafts",
                    {"channels": ["website", "wechat", "xiaohongshu"]},
                )
                self.assertIn("wechat", drafts["drafts"])

                _, xiumi = self._req(base, "GET", f"/api/projects/{pid}/xiumi?theme=cyber_zen_clean")
                self.assertEqual(xiumi["theme_id"], "cyber_zen_clean")
                self.assertIn("powered-by=\"xiumi.us\"", xiumi["rich_html"])
                self.assertIn("<!DOCTYPE html>", xiumi["website_preview_html"])

                wx_payload = drafts["drafts"]["wechat"]["payload"]
                wx_payload["title"] = "人工修订后的标题"
                wx_payload["blocks"][1]["html"] = "这是<b>重点加粗</b>和<u>下划线</u><script>alert(1)</script>测试"
                _, rev = self._req(
                    base,
                    "PUT",
                    f"/api/projects/{pid}/drafts/wechat",
                    {"payload": wx_payload, "confirm": True},
                )
                self.assertEqual(rev["artifact"]["status"], "CONFIRMED")
                self.assertEqual(rev["artifact"]["version_no"], 2)

                _, xiumi_rich = self._req(base, "GET", f"/api/projects/{pid}/xiumi?theme=zhuowei_warm")
                self.assertIn('<strong style="font-weight:700;">重点加粗</strong>', xiumi_rich["rich_html"])
                self.assertIn('<span style="text-decoration:underline;">下划线</span>', xiumi_rich["rich_html"])
                self.assertNotIn("<script", xiumi_rich["rich_html"].lower())

                _, ledger = self._req(
                    base,
                    "PUT",
                    f"/api/projects/{pid}/ledger/wechat",
                    {"status": "PUBLISHED", "notes": "已粘入秀米并群发"},
                )
                self.assertEqual(ledger["ledger_item"]["status"], "PUBLISHED")

                _, exp = self._req(base, "POST", f"/api/projects/{pid}/export", {})
                self.assertTrue(Path(exp["zip_path"]).exists())
                self.assertIn("download_url", exp)
                self.assertTrue(any(f.endswith("wechat_xiumi_inline.html") for f in exp["files"]))

                with urlopen(f"{base}{exp['download_url']}", timeout=5) as dl_resp:
                    self.assertEqual(dl_resp.status, 200)
                    zip_bytes = dl_resp.read()
                    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
                        self.assertTrue(any(n.endswith("wechat_xiumi_inline.html") for n in zf.namelist()))

                # 2. Test base64 .docx upload ingestion
                official_dir = PROJECT_ROOT / "fixtures" / "official_assets" / "图片和附件"
                b64_docx = base64.b64encode((official_dir / "引进进展.docx").read_bytes()).decode("ascii")
                _, up_proj = self._req(base, "POST", "/api/projects", {"name": "Base64上传测试"})
                up_pid = up_proj["project"]["project_id"]
                _, up_ing = self._req(
                    base,
                    "POST",
                    f"/api/projects/{up_pid}/ingest",
                    {"file_name": "引进进展.docx", "docx_base64": b64_docx},
                )
                self.assertEqual(len(up_ing["images"]), 3)
                self.assertGreaterEqual(len(up_ing["tables"]), 1)

                # 3. Test from-fixture sample B (transcript + privacy; image approval gate removed)
                _, fix_b = self._req(base, "POST", "/api/projects/from-fixture", {"sample": "B"})
                self.assertEqual(fix_b["project"]["input_mode"], "transcript")
                self.assertGreater(len(fix_b["privacy_entities"]), 0)
                self.assertGreater(len(fix_b["asr_corrections"]), 0)
                self.assertGreater(len(fix_b["images"]), 0)
                self.assertTrue(all(im["approval_status"] != "PENDING" for im in fix_b["images"]))
            finally:
                server.shutdown()
                server.server_close()
                store.close()


if __name__ == "__main__":
    unittest.main()
