# 卓蔚宝贝内容工作台 · 前端设计需求与接口契约（V3）

> 本文档面向前端设计与页面实现，定义工作台的核心业务路径、无语法 Markdown 按钮审稿交互、三格式转网页能力以及后端 REST API 契约。后端现已就绪，可直接对接。

---

## 一、两大核心工作路径（入口层）

工作台服务两类明确场景，建议在首页或顶部导航直接清晰分流：

1. **路径 A｜原始素材 ➔ AI 成稿 ➔ 审稿与多平台分发**
   - **适用输入**：会议/访谈逐字稿、调研资料（`.docx` / `.md` / `.txt` / 纯文本），支持选择稿件体裁（访谈后通稿 / 公益探索纪实稿）。
   - **产出**：母稿（Canonical）＋ 多平台草稿（官网 / 公众号 / 小红书 / 微博 / 抖音 / 海外三平台）。
2. **路径 B｜成熟文章直转在线网页 & 社媒（无损保真）**
   - **只接收三种格式**：
     1. **秀米 / 微信复制格式（HTML）**：粘贴秀米/公众号文章富文本或上传 `.html`；
     2. **Markdown**：粘贴文本或上传 `.md`；
     3. **Word 文档（`.docx`）**：上传含样式、表格与内嵌图片的 `.docx`。
   - **处理边界**：严格保留原作者措辞、段落层级、列表、表格、配图及图注位置；若检测到输入为逐字稿时间戳格式（`detected_input_mode === "transcript"`），在前端友好提示“检测到该文本可能是访谈逐字稿，建议改走路径 A 进行整理成稿”，同时仍允许继续操作。
   - **直接去向**：
     - 直接输出响应式官网 HTML5 页面（支持 4 套官网模板切换 + 桌面/手机视口预览 + 导出）；
     - 一键导入工作台项目，拆分为公众号 / 小红书 / 微博等社媒草稿。

---

## 二、审稿编辑区：无语法 Markdown Review + 按钮交互

### 1. 交互原则
- **前端零 Markdown 语法展示**：正文区不显示 `#`、`**`、`>`、`- `、`1. `、`---` 等原始语法标记，所有内容按最终阅读排版直接呈现；
- **全按钮化控制**：通过顶部工具栏与段落行内操作按钮完成全部排版与结构调整，无需记忆任何快捷键或 Markdown 语法；底层统一同步为结构化 `blocks[]` 与标准 Markdown 供多端导出；
- **已移除的功能**：界面**不再包含**“免责说明”块新建与“图片授权（PENDING/APPROVED）”卡点，保持流程顺畅。
- **保留现有「出处」机制**：由机器生成的段落保留右侧轻按钮 **`出处`**，点击后在段落下方展开母稿原文（`canonical.paragraphs`）及对应的事实原子卡片（`fact_atoms`）；人工新建或自由转换的段落不显示 `出处` 按钮。

### 2. 支持的块类型清单（与后端 `ChannelBlock.block_type` 一一对应）

| `block_type` | 显示名称 | 前端渲染形态 | 底层导出 Markdown | 说明 |
| --- | --- | --- | --- | --- |
| `paragraph` | 正文 | 普通阅读段落（支持加粗/斜体/行内链接） | 普通段落 | 默认文本块 |
| `h2` | 二级标题 | 左侧竖线/主题色条标题块 | `## 标题` | 章节主标题 |
| `h3` | 三级标题 | 紧凑子标题样式 | `### 标题` | 章节内小节 |
| `bullets` | 无序列表 | 圆点缩进列表卡片 | `- 条目` | 每行一条 |
| `ordered_list` | 有序列表 | 数字序号列表卡片 | `1. 条目` | 每行一条 |
| `quote` | 引用 | 左侧细边框引言块 | `> 引言` | 家长/专家原话 |
| `callout` | 重点/导读卡 | 浅色底纹重点提示卡片 | `> **重点**：内容` | 科普要点、摘要卡 |
| `divider` | 分割线 | 居中虚线/细线分隔 | `---` | 视觉节段分隔 |
| `table` | 数据表格 | 横向可滚动数据表 | 标准管道表格 | 通过 `table_id` 关联 |
| `image` | 图片 + 图注 | 大图预览 + 可编辑图注框 | `![图注](images/id)` | 支持 `+ 插入图片` 上传 |
| `video` | 视频占位卡 | 带“内嵌视频”标签与原链接提示卡 | `[视频：标题](url)` | 主要来自微信/秀米导入 |

> 注：历史或导入数据中的旧 `disclaimer` 块如存在仍可显示与编辑，但“新建块/类型切换”菜单不提供“免责说明”入口。

### 3. 建议的前端按钮布局（精简、低门槛）
- **顶部常驻精简工具栏**：
  - 块类型一键切换：`正文` ｜ `二级标题` ｜ `三级标题` ｜ `无序列表` ｜ `有序列表` ｜ `引用` ｜ `重点卡`
  - 行内样式：`B 加粗` ｜ `I 斜体` ｜ `清除格式`
  - 编辑辅助：`撤销` ｜ `重做`
- **每块轻量操作条（悬停或聚焦时出现）**：
  - `＋ 在下方插入` ➔ 下拉/弹出按钮选择：`正文` / `重点卡` / `分割线` / `上传图片`
  - `↑` 上移 ｜ `↓` 下移 ｜ `🗑` 删除
  - 原生溯源段右侧保留：`出处` 按钮

### 4. 编辑态与预览态切换
建议在审稿区顶部提供三态切换：
1. **审稿编辑**：无语法 Markdown 按钮审稿 + `出处` 溯源；
2. **官网效果预览**：直接通过 `iframe` 加载 `/api/projects/{project_id}/webpage?raw=1&template=...`，支持右上角切换 4 套官网模板 + **桌面（760px）/ 手机（375px）** 视口模拟；
3. **秀米/微信效果预览**：展示纯内联 CSS 预览并支持“一键复制富文本进秀米”。

---

## 三、视觉与品牌一致性参考

工作台保持**克制清爽的中性纸感工作区**（低干扰、聚焦审稿），官网预览与成品导出按内容类型自动适配 4 套主题色板（参考 `web_renderer.py` 与公众号常用视觉）：

| 模板 ID | 模板名称 | 适用内容 | 页面底色 (`--paper`) | 主强调色 (`--brand`) |
| --- | --- | --- | --- | --- |
| `interview_journal` | 访谈纪实·温暖手记风 | 人物故事、家长访谈 | `#f7f5f0` | `#1d5b8c`（深海蓝） |
| `medical_briefing` | 医疗进展·严谨简报风 | 新药进展、临床试验数据 | `#f4f7fb` | `#144a75`（稳重藏蓝） |
| `event_report` | 活动回顾·公益报道风 | 研讨会、行业交流、倡议活动 | `#f8f9fa` | `#1f4e78`（新闻蓝） |
| `care_handbook` | 照护科普·实用手册风 | 居家护理、照护指南（含快捷目录 + 参考资料折叠区） | `#f4f7f5` | `#1a6b63`（温和松石绿） |

秀米/公众号主题（`configs/xiumi_themes.json`）：默认提供 `zhuowei_warm`（卓蔚温情公益）与 `cyber_zen_clean`（极简科普），如后续需新增公众号绿/紫色系主题，后端可直接按同样槽位模板扩展。

---

## 四、后端 REST API 契约速查（默认端口 `8780`，已开启 CORS）

### 1. 三格式直转网页 / 导入工作台（新增核心接口）
- **`POST /api/convert/webpage`**
  - **请求体（JSON）**：
    ```json
    {
      "source_format": "xiumi_html",   // "xiumi_html" | "markdown" | "docx"
      "target": "webpage",             // "webpage" (默认直接转网页) | "project" (建项目并拆多平台草稿) | "xiumi"
      "html": "<section>...</section>",// source_format=xiumi_html 时必填
      "markdown": "# 标题\n\n...",      // source_format=markdown 时必填（或传 file_base64）
      "docx_base64": "...",            // source_format=docx 时必填（data URI 或纯 base64）
      "file_name": "article.docx",
      "template_id": "care_handbook",  // 可选：覆盖自动识别的官网模板
      "download_remote_images": true,  // 默认 true，自动本地化防盗链微信图片
      "channels": ["website", "wechat", "xiaohongshu"] // target=project 时可选
    }
    ```
  - **`target="webpage"` 返回**：
    ```json
    {
      "verified_tree": { "...": "无损结构树，含 references / detected_input_mode / stripped_boilerplate" },
      "article": { "...": "WebArticleResult 结构，含 template_id / sections / image_matches" },
      "html": "<!DOCTYPE html>...",
      "detected_input_mode": "confirmed", // "confirmed" | "transcript"
      "template_options": { "interview_journal": {...}, "medical_briefing": {...}, "event_report": {...}, "care_handbook": {...} }
    }
    ```

### 2. 项目实时官网预览（编辑后即时看成品，新增）
- **`GET /api/projects/{project_id}/webpage?template=<template_id>&raw=<0|1>`**
  - `raw=0`（默认）：返回 JSON `{ "html": "<!DOCTYPE html>...", "template_id": "...", "templates": {...}, "title": "...", "article": {...} }`
  - `raw=1`：直接返回 `Content-Type: text/html; charset=utf-8`，前端 `<iframe src="/api/projects/{id}/webpage?raw=1&template=care_handbook">` 可零胶水代码直连预览。

### 3. 既有工作台核心接口清单（保持不变）
| 方法与路径 | 用途 |
| --- | --- |
| `GET /api/health` | 服务健康检查、模型状态与秀米主题列表 |
| `GET /api/specs` | 获取 8 个渠道规范（`channel_specs.json`）与主题元数据 |
| `GET /api/skills` | 列出工作区已注册的 Skills |
| `GET /api/projects` | 列出所有项目 |
| `POST /api/projects` | 创建空项目 |
| `POST /api/projects/from-fixture` | 从真实样本（`A` / `B`）快速创建演示项目 |
| `GET /api/projects/{id}` | 获取项目完整数据包（项目元信息、图片、母稿、各渠道草稿、发布台账） |
| `POST /api/projects/{id}/ingest` | 提交原始素材（`docx_base64` / `raw_text` / `uploaded_images`） |
| `POST /api/projects/{id}/canonical` | 提纯生成母稿（SSOT）与事实原子 |
| `POST /api/projects/{id}/drafts` | 生成指定渠道草稿（`{"channels": [...]}`） |
| `PUT /api/projects/{id}/drafts/{channel}` | 保存前端编辑后的草稿 `blocks[]` / `title` / `summary`（`{"payload": ..., "confirm": true}`） |
| `POST /api/projects/{id}/images` | 上传审稿区新插入图片（`{"filename": "...", "base64": "...", "caption": "..."}`），返回 `{image, url}` |
| `GET /api/projects/{id}/images/{image_id}/file` | 读取项目图片二进制流 |
| `PUT /api/projects/{id}/images/{image_id}` | 更新图片图注或场景元信息 |
| `GET /api/projects/{id}/xiumi?theme=<theme_id>` | 获取当前公众号草稿的秀米内联 HTML、带图位槽 HTML 及 Markdown |
| `POST /api/projects/{id}/export` | 生成完整发布包 ZIP，返回 `{download_url, exported_channels, ...}` |
| `GET /api/projects/{id}/export/download` | 下载 ZIP 发布包 |
| `PUT /api/projects/{id}/ledger/{channel}` | 更新渠道发布状态台账 |
| `PUT /api/projects/{id}/settings` | 更新海外授权开关、患者故事标记与首选秀米主题 |
