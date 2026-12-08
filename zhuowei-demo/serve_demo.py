"""演示用后端启动器：复用仓库最新代码，但用独立的数据库副本与端口。

不触碰正在 8780 上运行的旧进程，也不写入真实数据库。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

DEMO = Path(__file__).resolve().parent
_CANDIDATE_REPO = DEMO.parent
REPO = (
    _CANDIDATE_REPO
    if (_CANDIDATE_REPO / "src" / "zhuowei_workbench").exists()
    else Path(r"C:\Users\25841\Documents\deepseek-harness\default-workspace\zhuowei_workbench")
)

sys.path.insert(0, str(REPO / "src"))

from zhuowei_workbench.api import run_server  # noqa: E402
from zhuowei_workbench.pipeline import WorkbenchService  # noqa: E402
from zhuowei_workbench.store import WorkbenchStore  # noqa: E402
from zhuowei_workbench.xiumi_compiler import XiumiCompiler  # noqa: E402


def _load_env() -> None:
    env_file = REPO / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        ln = line.strip()
        if not ln or ln.startswith("#") or "=" not in ln:
            continue
        key, val = ln.split("=", 1)
        if key.startswith(("ZHUOWEI_", "OPENAI_", "DEEPSEEK_", "SEEDREAM_")) and val:
            os.environ[key] = val
        else:
            os.environ.setdefault(key, val)


def main() -> int:
    _load_env()
    port = int(os.environ.get("DEMO_PORT", "8781"))
    store = WorkbenchStore(str(DEMO / "var" / "demo.sqlite3"))
    service = WorkbenchService(
        store=store,
        configs_dir=REPO / "configs",
        storage_dir=DEMO / "var" / "storage",
    )
    compiler = XiumiCompiler(REPO / "configs" / "xiumi_themes.json")
    server = run_server(
        service=service,
        compiler=compiler,
        exports_dir=DEMO / "var" / "exports",
        host="127.0.0.1",
        port=port,
        web_dir=DEMO,
    )
    print(f"demo server on http://127.0.0.1:{port}/  provider={service.model_client.provider_name}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
