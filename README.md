---
sdk: docker
app_port: 7860
---

# ai_tencent_gy · 卓蔚宝贝 · 公益内容工作台（前后端统一工程）

本目录为前后端一体化项目根目录：
- **`zhuowei-demo/`**：最新升级版原生免构建交互工作台（支持「笔记详情 ⇄ 浏览页」、Demo 1 手账清单卡 & Demo 4 纸纹双色大字报、得意黑等 5 套字体、原稿实拍图选图/全选/拖拽排序、实时分步进度条、Seedream 贴纸预设、可滚动项目管理与全屏官网直转；可直接运行 `python zhuowei-demo/serve_demo.py`）。
- **`web/`**：基础版原生免构建前端工作台（支持双击 `web/index.html` 纯离线快照打开，也可同源连接后端）。
- **`src/zhuowei_workbench/`**：Python 3.12 模块化单体后端（运行内核 `kernel/` + `RunLog` 耗时统计 + `ArtifactVersion` 版本溯源 + SQLite 存储 + 秀米富文本编译 + Prompt 隔离医疗合规护栏）。

```text
zhuowei_workbench/
├── zhuowei-demo/            # 最新版前端交互工作台 (python zhuowei-demo/serve_demo.py)
├── web/                     # 基础版前端工作台 (index.html / styles / scripts / assets)
├── src/zhuowei_workbench/   # 后端引擎与 REST API
├── skills/                  # 18+ 内容风格、排版与多平台写作 Skill
├── configs/                 # 医疗护栏 / 7平台规范 / 秀米主题槽位模板
├── fixtures/official_assets/# 卓蔚官方真实样本与素材
├── tests/                   # 离线自动化单元测试
├── start.ps1                # 一键启动全栈服务 (http://127.0.0.1:8780/)
└── README.md
```

---

## 一、核心技术设计亮点

1. **P0 秀米直贴与「赛博禅心」双引擎排版（`xiumi_compiler.py` + `configs/xiumi_themes.json`）**
   - 秀米编辑器不支持直接粘贴源码字符串，但支持 **富文本剪贴板（`text/html`）粘贴** 与 **顶部菜单「导入 Markdown」**，微信后台原生支持纯内联 `<section style="...">` 富文本。
   - 编译器内置两套可插拔 `<section powered-by="xiumi.us" style="...">` 槽位模板：**`zhuowei_warm`（卓蔚温情公益模板）** 与 **`cyber_zen_clean`（赛博禅心极简科普模板）**，一次性输出：
     1. `rich_html`：0 `<style>` 标签、0 `<link>`、纯内联样式的富文本 HTML；
     2. `xiumi_import_markdown`：可直接用于秀米「导入 Markdown」的清洗版 `.md`；
     3. `website_preview_html`：4G 手机端自适应官网文章样板。
2. **医疗词与禁令词 Prompt 隔离层（`prompt_isolation.py` + `configs/prompt_guardrails.json`）**
   - Dravet 中英术语表、ASR 语音同音错词表（`头泰→妥泰`、`安定霜→安定栓`等）、医疗禁令红线独立存放在配置中，通过 `PromptGuardrailStore` 在模型调用 System Prompt 层严格隔离注入，不写重型规则代码。
3. **P2 预留扩展点**
   - 真人人脸识别、打码/换脸、定时放行等低优需求已剥离出主路径，仅在 `kernel/hooks.py` 声明 `ASSET_PRIVACY_TRANSFORM` 扩展钩子。

---

## 二、快速启动与命令行工具

```powershell
cd c:\Users\25841\Documents\deepseek-harness\default-workspace\zhuowei_workbench
$env:PYTHONPATH = "src"

# 1. 运行全套离线单元测试
python -m unittest discover -s tests -v

# 2. 用官方真实样本《引进进展.docx》跑一次端到端冒烟
python -m zhuowei_workbench demo-run

# 3. 用爬取的《公益图文素材集》跑图文匹配回归评测
python -m zhuowei_workbench eval --limit 10

# 4. 启动全栈服务：前端 http://127.0.0.1:8780/ + 后端 API（或直接运行 ./start.ps1）
python -m zhuowei_workbench serve --port 8780
```

> 配置真实大模型 API：复制 `.env.example` 为 `.env`，填入 `DASHSCOPE_API_KEY` 或 `OPENAI_API_KEY` 即可自动切换至在线多模态 + 文本大模型模式；未配置时自动以确定性离线双胞胎模式运行。

---

## 三、无头 REST API 接口契约（供前端对接）

所有接口均已开启全域 CORS（`Access-Control-Allow-Origin: *`），请求与响应统一为 `application/json`。

| 方法与路由 | 作用说明 | 请求体 / 参数示例 |
| :--- | :--- | :--- |
| `GET /api/health` | 健康检查、当前模型通道与可用秀米主题 | — |
| `GET /api/specs` | 获取 7 平台规则对照表与秀米主题列表 | — |
| `POST /api/projects` | 创建内容项目并初始化 7 平台状态台账 | `{"name":"...","input_mode":"confirmed\|transcript","contains_patient_story":false,"overseas_authorized":false}` |
| `GET /api/projects` | 列出所有项目 | — |
| `GET /api/projects/{id}` | 获取项目详情、图片列表、母稿、草稿与台账 | — |
| `POST /api/projects/{id}/ingest` | 导入 `.docx` / `.md` / 粘贴文本与外部图片 | `{"docx_path":"..."}` 或 `{"raw_title":"...","raw_text":"...","extra_image_paths":[...]}` |
| `PUT /api/projects/{id}/images/{img_id}` | 更新图片微标签或授权状态 | `{"micro_label":"...","approval_status":"APPROVED\|DESENSITIZED\|PENDING"}` |
| `PUT /api/projects/{id}/settings` | 切换海外授权开关、秀米默认主题 | `{"overseas_authorized":true,"preferred_xiumi_theme":"cyber_zen_clean"}` |
| `POST /api/projects/{id}/canonical` | 生成母稿 SSOT 与双向图文配位 | `{}` |
| `POST /api/projects/{id}/drafts` | 生成多平台草稿并校验原文段落溯源 | `{"channels":["website","wechat","xiaohongshu"]}`（不传则生成全部8端） |
| `PUT /api/projects/{id}/drafts/{ch}` | 保存人工编辑并晋升为 `CONFIRMED` 版本 | `{"payload":{...},"confirm":true}` |
| `GET /api/projects/{id}/xiumi?theme=...` | **P0核心**：编译返回秀米直贴 `rich_html`、Markdown 及官网 `website_preview_html` | Query `theme=zhuowei_warm\|cyber_zen_clean` |
| `POST /api/projects/{id}/export` | 按门禁打包导出 `.zip`（传 `return_binary:true` 直接返回文件流） | `{"theme_id":"zhuowei_warm","return_binary":false}` |
| `PUT /api/projects/{id}/ledger/{ch}` | 手动登记平台状态与失败原因 | `{"status":"PUBLISHED\|FAILED\|PENDING_REVIEW","failure_reason":"...","notes":"..."}` |
| `GET /api/projects/{id}/telemetry` | 从 `run_log` 投影各步骤耗时与 Token 消耗 | — |
| `GET /api/projects/{id}/images/{img_id}/file` | 读取图片文件流（供前端渲染预览） | — |

---

## 四、魔搭创空间（ModelScope Studio）免费部署

本项目已内置魔搭社区 **Docker SDK（7860 端口）** 所需配置，可将前端工作台与 Python 后端一并 0 元部署为免费在线容器（默认免登录直接打开工作台界面）：

1. **创建空间**：在魔搭社区创建创空间，SDK 选择 **`Docker`**，云资源选免费 **`CPU basic`**。
2. **按需配置模型环境变量（Secrets，不填也能直接离线演示工作台）**：
   - `OPENAI_API_KEY` / `OPENAI_BASE_URL` / `ZHUOWEI_TEXT_MODEL`
   - `ZHUOWEI_DISABLE_THINKING=1`（默认开启，关闭隐藏思考链提速 3～5 倍）
3. **推送代码**：`.dockerignore` 已自动排除 `.env`、`var/` 与测试文件，直接 `git push` 到创空间仓库等待构建完成即可（默认暴露 `0.0.0.0:7860`）。
4. **使用提示**：免费容器休眠重启后不保留本地磁盘，请在审稿完成后及时点击导出 ZIP 发布包保存至本地。
