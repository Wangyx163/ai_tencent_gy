from __future__ import annotations

import unittest
from pathlib import Path

from zhuowei_workbench.kernel import ASSET_PRIVACY_TRANSFORM, Kernel, RunLog
from zhuowei_workbench.kernel.runlog import sanitize
from zhuowei_workbench.prompt_isolation import PromptGuardrailPlugin, PromptGuardrailStore
from zhuowei_workbench.store import WorkbenchStore


class TestKernelAndStore(unittest.TestCase):
    def setUp(self) -> None:
        self.store = WorkbenchStore(":memory:")

    def tearDown(self) -> None:
        self.store.close()

    def test_runlog_sanitizes_content_keys(self) -> None:
        clean, dropped = sanitize(
            {
                "duration_ms": 120,
                "system_prompt": "secret prompt should drop",
                "raw_text": "long body should drop",
                "channel": "wechat",
            }
        )
        self.assertEqual(dropped, 2)
        self.assertIn("duration_ms", clean)
        self.assertIn("channel", clean)
        self.assertNotIn("system_prompt", clean)
        self.assertNotIn("raw_text", clean)

    def test_kernel_plugin_and_p2_hook_exist(self) -> None:
        runlog = RunLog(self.store)
        kernel = Kernel()
        kernel.provide("runlog", runlog)
        kernel.use(PromptGuardrailPlugin)
        self.assertIn("guardrail.prompt_isolation", kernel.plugins)

        captured = []
        kernel.on(ASSET_PRIVACY_TRANSFORM, lambda p: captured.append(p))
        kernel.emit(ASSET_PRIVACY_TRANSFORM, {"project_id": "p1", "image_count": 3})
        self.assertEqual(len(captured), 1)

        with kernel.span("test_step", "step", episode_id="proj_test") as sp:
            sp.set("tokens", 42)
        rows = self.store.list_run_log_rows("proj_test")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["type"], "span/start")
        self.assertEqual(rows[1]["type"], "span/end")

    def test_artifact_version_lineage_and_publish_ledger(self) -> None:
        proj = self.store.create_project(name="测试项目")
        v1 = self.store.save_artifact_version(
            project_id=proj.project_id,
            channel="wechat",
            payload={"title": "v1"},
            status="DRAFT",
            created_by="MODEL",
            source_paragraph_ids=["p_01"],
        )
        v2 = self.store.save_artifact_version(
            project_id=proj.project_id,
            channel="wechat",
            payload={"title": "v2"},
            status="CONFIRMED",
            created_by="HUMAN",
            source_paragraph_ids=["p_01", "p_02"],
        )
        self.assertEqual(v1.version_no, 1)
        self.assertEqual(v2.version_no, 2)
        self.assertEqual(v2.parent_version_id, v1.version_id)
        active = self.store.get_active_artifact(proj.project_id, "wechat")
        self.assertIsNotNone(active)
        assert active is not None
        self.assertEqual(active.version_id, v2.version_id)
        self.assertEqual(active.status, "CONFIRMED")

        ledger = {t.channel: t for t in self.store.get_publish_ledger(proj.project_id)}
        self.assertEqual(ledger["wechat"].status, "PENDING_REVIEW")
        updated = self.store.update_publish_status(
            proj.project_id, "xiaohongshu", status="FAILED", failure_reason="含疑似医疗词"
        )
        self.assertEqual(updated.status, "FAILED")
        self.assertEqual(updated.failure_reason, "含疑似医疗词")


if __name__ == "__main__":
    unittest.main()
