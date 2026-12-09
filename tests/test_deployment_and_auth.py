from __future__ import annotations

import base64
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from zhuowei_workbench.api import run_server
from zhuowei_workbench.domain import AssetImage, CORE_P0_CHANNELS
from zhuowei_workbench.model_client import OfflineDeterministicModelClient, OpenAICompatibleModelClient
from zhuowei_workbench.pipeline import WorkbenchService
from zhuowei_workbench.prompt_isolation import PromptGuardrailStore
from zhuowei_workbench.store import WorkbenchStore
from zhuowei_workbench.v2_content_engine import _thinking_extra_body
from zhuowei_workbench.xiumi_compiler import XiumiCompiler

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONFIGS_DIR = PROJECT_ROOT / "configs"


class TestDeploymentAndAuth(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["ZHUOWEI_OFFLINE_ONLY"] = "1"
        self._orig_pwd = os.environ.get("ZHUOWEI_ACCESS_PASSWORD")
        self._orig_usr = os.environ.get("ZHUOWEI_ACCESS_USER")
        self._orig_think = os.environ.get("ZHUOWEI_DISABLE_THINKING")
        self._orig_vision = os.environ.get("ZHUOWEI_ENABLE_VISION")

    def tearDown(self) -> None:
        for key, orig in (
            ("ZHUOWEI_ACCESS_PASSWORD", self._orig_pwd),
            ("ZHUOWEI_ACCESS_USER", self._orig_usr),
            ("ZHUOWEI_DISABLE_THINKING", self._orig_think),
            ("ZHUOWEI_ENABLE_VISION", self._orig_vision),
        ):
            if orig is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = orig

    def test_modelscope_docker_files_and_readme_frontmatter(self) -> None:
        dockerfile = (PROJECT_ROOT / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("EXPOSE 7860", dockerfile)
        self.assertIn("0.0.0.0", dockerfile)
        self.assertIn("--port", dockerfile)
        self.assertIn("COPY zhuowei-demo/", dockerfile)

        reqs = (PROJECT_ROOT / "requirements.txt").read_text(encoding="utf-8")
        self.assertIn("PyMuPDF", reqs)

        vercel_cfg = json.loads((PROJECT_ROOT / "vercel.json").read_text(encoding="utf-8"))
        self.assertEqual(vercel_cfg.get("outputDirectory"), "zhuowei-demo")

        dockerignore = (PROJECT_ROOT / ".dockerignore").read_text(encoding="utf-8")
        self.assertIn(".env", dockerignore)
        self.assertIn("var/", dockerignore)

        readme = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertTrue(readme.startswith("---\n"))
        self.assertIn("sdk: docker", readme)
        self.assertIn("app_port: 7860", readme)

    def test_thinking_extra_body_env_toggle(self) -> None:
        os.environ.pop("ZHUOWEI_DISABLE_THINKING", None)
        self.assertEqual(_thinking_extra_body(), {"thinking": {"type": "disabled"}})
        self.assertIsNone(_thinking_extra_body(disable_thinking=False))
        os.environ["ZHUOWEI_DISABLE_THINKING"] = "1"
        self.assertEqual(_thinking_extra_body(disable_thinking=True), {"thinking": {"type": "disabled"}})
        self.assertIsNone(_thinking_extra_body(disable_thinking=False))
        os.environ["ZHUOWEI_DISABLE_THINKING"] = "0"
        self.assertIsNone(_thinking_extra_body())
        os.environ["ZHUOWEI_DISABLE_THINKING"] = "false"
        self.assertIsNone(_thinking_extra_body())

    def test_vision_disabled_by_default_skips_multimodal_call(self) -> None:
        class _FailIfCalledClient:
            class chat:
                class completions:
                    @staticmethod
                    def create(**_: object) -> object:
                        raise AssertionError("Multimodal vision call must be skipped when ZHUOWEI_ENABLE_VISION is off")

        with tempfile.TemporaryDirectory() as tmp:
            img_file = Path(tmp) / "venue.jpg"
            img_file.write_bytes(b"\xff\xd8\xff\xe0dummy-jpeg")
            guardrails = PromptGuardrailStore(CONFIGS_DIR / "prompt_guardrails.json")
            fallback = OfflineDeterministicModelClient(guardrails)
            live_client = OpenAICompatibleModelClient.__new__(OpenAICompatibleModelClient)
            live_client.fallback = fallback
            live_client.vision_model = "dummy-vision"
            live_client._client = _FailIfCalledClient()

            os.environ.pop("ZHUOWEI_ENABLE_VISION", None)
            res = live_client.analyze_image(
                AssetImage(
                    image_id="img_01",
                    project_id="proj_test",
                    filename="venue.jpg",
                    file_path=str(img_file),
                    width=1200,
                    height=800,
                ),
                system_prompt="test",
            )
            self.assertIn("scene_type", res)
            self.assertIn("visual_summary", res)

    def test_drafts_endpoint_defaults_to_core_p0_and_supports_on_demand_channel(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            store = WorkbenchStore(tmp_path / "p0.sqlite3")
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
                os.environ.pop("ZHUOWEI_ACCESS_PASSWORD", None)
                req_create = Request(
                    f"{base}/api/projects",
                    data=json.dumps({"name": "Speed P0 Test"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urlopen(req_create, timeout=10) as resp:
                    pid = json.loads(resp.read().decode("utf-8"))["project"]["project_id"]

                req_ingest = Request(
                    f"{base}/api/projects/{pid}/ingest",
                    data=json.dumps(
                        {
                            "raw_title": "家庭沟通记录",
                            "raw_text": "我们在近期与家属沟通了长期随访计划，整理了照护观察。",
                            "input_mode": "transcript",
                        }
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urlopen(req_ingest, timeout=10) as resp:
                    self.assertEqual(resp.status, 200)

                req_canon = Request(
                    f"{base}/api/projects/{pid}/canonical",
                    data=b"{}",
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urlopen(req_canon, timeout=10) as resp:
                    self.assertEqual(resp.status, 200)

                # Default drafts POST with {} generates only CORE_P0_CHANNELS
                req_p0 = Request(
                    f"{base}/api/projects/{pid}/drafts",
                    data=b"{}",
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urlopen(req_p0, timeout=10) as resp:
                    drafts_p0 = json.loads(resp.read().decode("utf-8"))["drafts"]
                self.assertEqual(set(drafts_p0.keys()), set(CORE_P0_CHANNELS))

                # On-demand single secondary channel still works cleanly
                req_weibo = Request(
                    f"{base}/api/projects/{pid}/drafts",
                    data=json.dumps({"channels": ["weibo"]}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urlopen(req_weibo, timeout=10) as resp:
                    drafts_weibo = json.loads(resp.read().decode("utf-8"))["drafts"]
                self.assertIn("weibo", drafts_weibo)
            finally:
                server.shutdown()
                server.server_close()
                store.close()

    def test_optional_access_password_protection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            store = WorkbenchStore(tmp_path / "auth.sqlite3")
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
                os.environ["ZHUOWEI_ACCESS_USER"] = "zhuowei"
                os.environ["ZHUOWEI_ACCESS_PASSWORD"] = "secret-2026"

                # Health check remains accessible for platform probes
                with urlopen(f"{base}/api/health", timeout=10) as resp:
                    self.assertEqual(resp.status, 200)

                # Web root and API projects blocked without credentials
                for path in ("/", "/api/projects"):
                    with self.assertRaises(HTTPError) as ctx:
                        urlopen(f"{base}{path}", timeout=10)
                    self.assertEqual(ctx.exception.code, 401)
                    self.assertIn("Basic", ctx.exception.headers.get("WWW-Authenticate", ""))

                # Basic Auth accepted
                cred = base64.b64encode(b"zhuowei:secret-2026").decode("ascii")
                req_basic = Request(f"{base}/api/projects", headers={"Authorization": f"Basic {cred}"})
                with urlopen(req_basic, timeout=10) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertIn("projects", json.loads(resp.read().decode("utf-8")))

                # Bearer token accepted
                req_bearer = Request(f"{base}/api/projects", headers={"Authorization": "Bearer secret-2026"})
                with urlopen(req_bearer, timeout=10) as resp:
                    self.assertEqual(resp.status, 200)

                # Clearing password restores open local mode
                os.environ.pop("ZHUOWEI_ACCESS_PASSWORD", None)
                with urlopen(f"{base}/api/projects", timeout=10) as resp:
                    self.assertEqual(resp.status, 200)
            finally:
                server.shutdown()
                server.server_close()
                store.close()


if __name__ == "__main__":
    unittest.main()
