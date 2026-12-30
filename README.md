---
sdk: docker
app_port: 7860
---

<div align="center">

<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/weis_logo_dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/assets/weis_logo.png" />
    <img src="docs/assets/weis_logo.png" height="44" alt="蔚笙 WeiS" />
  </picture>
  &nbsp;&nbsp;&nbsp;&nbsp;
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/zhuowei_logo_dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/assets/zhuowei_logo.png" />
    <img src="docs/assets/zhuowei_logo.png" height="40" alt="卓蔚宝贝支持中心" />
  </picture>
</p>

<h1>蔚笙 WeiS · 卓蔚宝贝公益内容工作台</h1>

<p>
  <strong>把内容交给机器，把判断留给自己</strong><br />
  面向罕见病公益组织的低门槛多端内容生产与历史文章迁移工作台
</p>

<p>
  <a href="https://ai-tencent-gy-git-main-me-1011.vercel.app/"><img src="https://img.shields.io/badge/Live_Demo-Vercel-1D4E89?style=flat-square&logo=vercel&logoColor=white" alt="Live Demo on Vercel" /></a>
  <a href="https://doubanifw-zhuowei-moda.ms.show"><img src="https://img.shields.io/badge/Backend-ModelScope_Docker-2A6F97?style=flat-square" alt="ModelScope Docker Backend" /></a>
  <img src="https://img.shields.io/badge/Python-3.12+-334155?style=flat-square&logo=python&logoColor=white" alt="Python 3.12+" />
  <img src="https://img.shields.io/badge/21_Skills-8_Channels-0F766E?style=flat-square" alt="21 Skills and 8 Channels" />
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-475569?style=flat-square" alt="MIT License" /></a>
</p>

<p>
  <a href="#demo">在线体验</a> ·
  <a href="docs/PRODUCT_PITCH.md">产品 Pitch</a> ·
  <a href="docs/产品文档_卓蔚宝贝公益内容工作台.md">产品文档</a> ·
  <a href="docs/志愿者操作手册_卓蔚宝贝公益内容工作台.md">志愿者手册</a> ·
  <a href="#gallery">界面一览</a> ·
  <a href="#architecture">系统架构</a> ·
  <a href="#structure">快速启动</a>
</p>

<br />

<img src="docs/assets/hero_banner.png" width="92%" alt="蔚笙 WeiS 卓蔚宝贝公益内容工作台主视觉" />

</div>

---

<a id="demo"></a>

## 🌐 在线体验

> [!TIP]
> 无需本地部署，点击下方链接即可体验完整工作台。首次试用建议直接点击首页左下角 **「添加真实样本」**，快速感受从原始素材到审稿、排版与多端生成的过程。
>
> - **在线工作台（Vercel 前端）**：https://ai-tencent-gy-git-main-me-1011.vercel.app/
> - **云端服务（魔搭创空间 Docker 后端）**：https://doubanifw-zhuowei-moda.ms.show
>
> *说明：免费云端容器在休眠重启后不保留本地磁盘，审稿完成后请及时点击「发布 → 导出发布包」下载 `.zip` 文件保存至本地。*

---

## 💡 项目简介与公益背景

杭州**卓蔚宝贝支持中心**（[dravet.cn](https://dravet.cn)）是一家长期服务 Dravet 综合征（婴儿严重肌阵挛性癫痫）患儿家庭的罕见病公益组织。团队凝聚了 50 余位骨干，并积累了 **150 余份家长问卷**、**数十场医患访谈与医疗讲座素材**，但日常内容整理、校对和排版主要由 **1 位学生志愿者** 和 **10 人审核小组** 业余承担。

志愿者普遍时间有限——不熟悉 AI 协作开发的同学不知道如何切入，熟悉开发的同学从零搭建工具又需要投入大量时间。

**「蔚笙 WeiS」** 依据卓蔚宝贝日常生产的 **4 种内容题材**（访谈纪实、医疗进展、活动回顾、照护科普），定制开发了 **4 套共 21 个专业 Skills** 的内容生产体系，并围绕 **国内官网、微信公众号（秀米）、小红书、微博、抖音，以及海外 X、Instagram、TikTok 等 8 个平台** 进行风格化适配；同时提供 **存量历史文章无损直转官网** 链路，帮助多年积累的公众号推文沉淀为可检索的独立官网档案。

通过自动化减少素材整理、多端改写、排版编译与基础合规初筛等重复劳动，把医学准确性判断与患者隐私把关留给人工，让有限的志愿者人力回归真正需要人的公益服务。

---

## 📑 文档与路演中心

| 文档 | 适用读者 | 在线阅读 | PDF 下载 |
| :--- | :--- | :--- | :--- |
| 🎬 **产品 Pitch（10 页提案）** | 评委、合作方、公益机构 | [在线图文浏览](docs/PRODUCT_PITCH.md) | [下载 PDF](docs/pdfs/卓蔚宝贝_公益内容工作台_Pitch.pdf) |
| 📐 **产品设计文档** | 产品经理、设计/研发协作者 | [在线 Markdown](docs/产品文档_卓蔚宝贝公益内容工作台.md) | [下载 PDF](docs/pdfs/蔚笙WeiS_产品设计文档.pdf) |
| 📘 **志愿者操作手册** | 公益志愿者、运维接手同学 | [在线 Markdown](docs/志愿者操作手册_卓蔚宝贝公益内容工作台.md) | [下载 PDF（含 UML 架构图）](docs/pdfs/蔚笙WeiS_志愿者操作手册.pdf) |

---

<a id="gallery"></a>

## 🖼️ 产品界面一览

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/assets/01_home_entry.png" width="100%" alt="双入口首页与 4 种内容风格" /><br />
      <b>1. 双入口首页与 4 种内容风格</b><br />
      <sub>新素材成稿与存量文章直转独立分流，按题材前置写作规则</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/assets/02_editor_and_rail.png" width="100%" alt="块级审稿编辑与待你拍板核对栏" /><br />
      <b>2. 块级审稿编辑与「待你拍板」核对栏</b><br />
      <sub>段落级编辑与字数提示，右侧汇总医学与隐私人工核对项</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/assets/04_xiumi_preview.png" width="100%" alt="微信公众号与秀米一键复制直贴" /><br />
      <b>3. 微信公众号与秀米一键复制直贴</b><br />
      <sub>内置复刻历史推文版式，一键复制富文本并跳转秀米编辑器</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/assets/05_xhs_studio.png" width="100%" alt="小红书图文卡片工坊" /><br />
      <b>4. 小红书图文卡片工坊</b><br />
      <sub>本地 Canvas 渲染 3:4 图卡，支持多套字体、手账排版与实拍混排</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/assets/06c_social_weibo.jpg" width="100%" alt="微博多图排序与场景化自动护盾" /><br />
      <b>5. 微博多图排序与场景化自动护盾</b><br />
      <sub>5 类场景形态自动匹配，支持拖拽排序与首评/避雷提示</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/assets/07_migrate_convert.png" width="100%" alt="存量历史推文无损直转官网网页" /><br />
      <b>6. 存量历史推文无损直转官网网页</b><br />
      <sub>接收微信链接/秀米/Word/Markdown，保留原文并本地化图片与视频</sub>
    </td>
  </tr>
</table>

<details>
<summary>📸 <b>展开查看更多界面截图</b>（实时解析进度、官网封面预览、抖音分镜配音、海外渠道门禁、导出门禁）</summary>
<br />
<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/assets/01b_progress_pipeline.jpg" width="100%" alt="实时 4 步解析进度条" /><br />
      <b>实时 4 步解析与生成进度条</b>
    </td>
    <td width="50%" align="center">
      <img src="docs/assets/03_website_preview_cover.png" width="100%" alt="官网标准预览与封面工坊" /><br />
      <b>官网标准预览与封面工坊</b>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/assets/06_social_douyin.png" width="100%" alt="抖音分镜卡片与配音导出" /><br />
      <b>抖音分镜脚本、配音与字幕导出</b>
    </td>
    <td width="50%" align="center">
      <img src="docs/assets/06b_overseas_instagram.png" width="100%" alt="海外 Instagram 轮播卡与授权门禁" /><br />
      <b>海外 Instagram 英文轮播卡与授权门禁</b>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/assets/08_publish_drawer.png" width="100%" alt="发布抽屉与导出门禁拦截" /><br />
      <b>发布抽屉与未确认导出门禁</b>
    </td>
    <td width="50%" align="center">
      <sub>其余 10 页完整演示图见 <a href="docs/PRODUCT_PITCH.md">产品 Pitch（在线图文版）</a></sub>
    </td>
  </tr>
</table>
</details>

---

## ✨ 核心特性

- **双链路内容工作流**：区分「增量新素材成稿」（支持 `.docx` / `.pdf` / `.md` / `.txt` 与粘贴文本，先构建标准底稿再拆解 8 端草稿）与「存量文章无损直转官网」（保留正文措辞、表格、图片与视频，自动清理引导语并支持二次拆稿），避免把性质不同的任务混在一条流水线里。
- **医疗术语护栏与人工拍板门禁**：将 Dravet 中英术语表、语音同音错词表（如「专位→卓蔚」「安定酸→安定栓」等）与医学禁令红线独立存放在配置层；涉及患儿隐私、剂量与临床表述的待确认项集中在右侧「待你拍板」栏，未完成确认或海外授权前限制导出。
- **兼容秀米习惯的 8 端风格化分发**：复刻卓蔚过往推文配色与导语结构，支持纯内联 `<section>` 富文本复制并跳转秀米编辑器（含视频文章自动预留上传提示框）；同时产出官网独立网页、小红书 3:4 图卡、微博短帖、抖音口播分镜/配音/字幕及 X、Instagram、TikTok 英文科普素材包。
- **配置化 Skills 体系与跨组织复用**：通用软件引擎与机构专属规则（21 个 Skills `.md` 文件 + 4 份 `.json` 配置）分离维护，更换病种词表、写作规则与模板配色后可适配其他公益组织，无需重写核心代码。

---

<a id="architecture"></a>

## 🏗️ 四层系统架构

```mermaid
flowchart TB
    subgraph L1["接入层 · 双链路输入"]
        A1["原始素材\nWord / 论文 PDF / 录音转写 / 会议纪要"]
        A2["存量成熟文章\n微信链接 / 秀米富文本 / 定稿 Word / MD"]
    end

    subgraph L2["技能编排层 · 4 套共 21 个专业 Skills"]
        B1["基础处理与底稿构建\n信息清洗 · 事实提取 · 图文对齐 · 去 AI 润色"]
        B2["4 种题材内容风格\n访谈纪实 · 医疗进展 · 活动回顾 · 照护科普"]
        B3["8 端平台风格化改写\n官网 · 公众号 · 小红书 · 微博(5 形态) · 抖音 · X/IG/TT"]
        B1 --> B2 --> B3
    end

    subgraph L3["风险控制层 · 规则隔离与人工确认"]
        C1["Prompt 隔离护栏\nDravet 词表 · ASR 纠偏 · 禁令红线"]
        C2["待你拍板人工审核\n隐私脱敏核验 · 医学数字溯源"]
        C3["导出与出海门禁\n未确认拦截 · 海外授权开关"]
    end

    subgraph L4["多端分发层 · 成品交付"]
        D1["官网独立网页\n桌面/手机自适应 HTML + 离线媒体"]
        D2["公众号 / 秀米\n纯内联富文本直贴 + Markdown 导入"]
        D3["社媒与海外素材包\n图卡 PNG · 配音 MP3 · 字幕 SRT · ZIP 归档"]
    end

    A1 --> B1
    A2 --> D1
    A2 -. "可选二次拆稿" .-> B1
    B2 --> C1
    C1 --> C2
    B3 --> C2
    C2 --> C3
    C3 --> D1
    C3 --> D2
    C3 --> D3
```

---

<a id="structure"></a>

## 📂 仓库结构与工程指南

```text
zhuowei_workbench/
├── .github/                   # Issue 表单模板与 PR 自查清单
├── zhuowei-demo/              # 新版交互工作台前端（免构建原生 HTML/CSS/JS，Vercel 托管目录）
├── web/                       # 基础版离线前端工作台
├── src/zhuowei_workbench/     # Python 3.12 模块化后端（kernel / API / 秀米编译 / Prompt 隔离）
├── skills/                    # 21 个专业 Skills（含 4 种风格与微博 5 类子形态）
├── configs/                   # 4 套核心 JSON 配置（机构画像 / 平台规范 / 医疗护栏 / 秀米模板）
├── docs/                      # 产品文档、志愿者手册、Pitch 图文版、PDF 与演示素材
│   ├── archive/               # 早期过程文档归档
│   ├── assets/                # 双主题 Logo、主视觉、界面截图与 Pitch 幻灯片渲染图
│   └── pdfs/                  # 定稿 PDF（Pitch、产品设计文档、志愿者操作手册）
├── fixtures/official_assets/  # 脱敏真实样本与参考素材
├── tests/                     # 离线自动化单元测试
├── Dockerfile                 # 魔搭创空间 Docker 部署文件（端口 7860）
├── vercel.json                # Vercel 静态前端托管配置（指向 zhuowei-demo/）
├── LICENSE                    # MIT 开源协议
├── CONTRIBUTING.md            # 志愿者与开发者参与贡献指南
├── SECURITY.md                # 安全漏洞与患儿隐私披露说明
└── CODE_OF_CONDUCT.md         # 社区行为准则
```

<details>
<summary>🧩 <b>21 个专业 Skills 与 4 套核心配置清单</b></summary>
<br />

仓库 `skills/` 目录下包含 **21 个正式 Skill 文档**（另附微博 5 类场景子形态说明与历史语料参考），`configs/` 目录下包含 **4 份独立配置**：

| 分类 | 文件路径 | 作用 |
| :--- | :--- | :--- |
| **流程与图文基础（7 个）** | `skills/01-fact-extractor.md` | 从原稿提取事实、时间线与引语依据 |
| | `skills/02a-web-writer-interview.md` | 官网长文撰写：访谈纪实 |
| | `skills/02b-web-writer-medical.md` | 官网长文撰写：医疗进展 |
| | `skills/02c-web-writer-event-guide.md` | 官网长文撰写：活动回顾与指南 |
| | `skills/03-image-narrative-aligner.md` | 图文语义匹配与简明图注生成 |
| | `skills/04-humanizer-charity-polish.md` | 公益语境润色与去除套话 |
| | `skills/05-webpage-design-spec.md` | 官网独立网页排版结构规范 |
| **通用生产与编辑（3 个）** | `skills/info-processing/SKILL.md` | 多源素材清洗、转写纠偏与脱敏预审 |
| | `skills/content-production/SKILL.md` | 标准底稿生产与语料范例约束 |
| | `skills/article-editor/SKILL.md` | 块级审稿编辑与修订协作 |
| **4 种内容风格（4 个）** | `skills/styles/interview_journal.md` | 访谈纪实（温暖手记风） |
| | `skills/styles/medical_briefing.md` | 医疗进展（严谨简报风） |
| | `skills/styles/event_report.md` | 活动回顾（公益报道风） |
| | `skills/styles/care_handbook.md` | 照护科普（实用手册风） |
| **7 端渠道写作（7 个）** | `skills/wechat-publisher/SKILL.md` | 微信公众号与秀米排版适配 |
| | `skills/xiaohongshu-writer/SKILL.md` | 小红书 3:4 图卡与正文适配 |
| | `skills/weibo-writer/SKILL.md` | 微博短帖适配（含 `modes/` 下 5 类子形态：`advocacy_node` / `care_checklist` / `paper_digest` / `pipeline_brief` / `story_excerpt`） |
| | `skills/douyin-writer/SKILL.md` | 抖音 45 秒口播分镜脚本与配音文案 |
| | `skills/x-writer/SKILL.md` | 海外 X 英文 Thread 推文串 |
| | `skills/instagram-writer/SKILL.md` | 海外 Instagram 英文轮播卡文案 |
| | `skills/tiktok-writer/SKILL.md` | 海外 TikTok 英文短视频脚本 |
| **核心配置（4 份）** | `configs/org_profile.json` | 机构定位、免责声明与基础信息 |
| | `configs/channel_specs.json` | 8 平台字数、比例与规范参数 |
| | `configs/prompt_guardrails.json` | Dravet 术语表、同音错词表与禁令红线 |
| | `configs/xiumi_themes.json` | 秀米主题槽位模板配置（5 套配置，前台展示常用 4 套） |

</details>

<details>
<summary>🚀 <b>本地快速启动与测试命令</b></summary>
<br />

```powershell
# 进入仓库根目录
cd zhuowei_workbench
$env:PYTHONPATH = "src"

# 1. 运行离线自动化单元测试
python -m unittest discover -s tests -v

# 2. 使用官方脱敏样本《引进进展.docx》跑一次端到端冒烟
python -m zhuowei_workbench demo-run

# 3. 跑图文匹配回归评测
python -m zhuowei_workbench eval --limit 10

# 4. 启动本地全栈服务：http://127.0.0.1:8780/ （或直接执行 ./start.ps1）
python -m zhuowei_workbench serve --port 8780
```

> **配置真实大模型 API**：复制 `.env.example` 为 `.env`，按需填入 `OPENAI_API_KEY` / `DASHSCOPE_API_KEY`、`SEEDREAM_API_KEY`（封面与配图）或 `ZHUOWEI_AUDIO_API_KEY`（抖音配音）即可切换至在线模型模式；未配置时自动以确定性离线模式运行。请勿将 `.env` 提交至仓库。

</details>

<details>
<summary>🔌 <b>无头 REST API 接口契约</b></summary>
<br />

所有接口均已开启全域 CORS（`Access-Control-Allow-Origin: *`），请求与响应统一为 `application/json`：

| 方法与路由 | 作用说明 | 请求体 / 参数示例 |
| :--- | :--- | :--- |
| `GET /api/health` | 健康检查、当前模型通道与可用秀米主题 | — |
| `GET /api/specs` | 获取 8 平台规则对照表与秀米主题列表 | — |
| `POST /api/projects` | 创建内容项目并初始化各平台状态台账 | `{"name":"...","input_mode":"confirmed\|transcript","contains_patient_story":false,"overseas_authorized":false}` |
| `GET /api/projects` | 列出所有项目 | — |
| `GET /api/projects/{id}` | 获取项目详情、图片列表、底稿、草稿与台账 | — |
| `POST /api/projects/{id}/ingest` | 导入 `.docx` / `.pdf` / `.md` / 粘贴文本与外部图片 | `{"docx_path":"..."}` 或 `{"raw_title":"...","raw_text":"...","extra_image_paths":[...]}` |
| `PUT /api/projects/{id}/images/{img_id}` | 更新图片微标签或授权状态 | `{"micro_label":"...","approval_status":"APPROVED\|DESENSITIZED\|PENDING"}` |
| `PUT /api/projects/{id}/settings` | 切换海外授权开关、秀米默认主题 | `{"overseas_authorized":true,"preferred_xiumi_theme":"..."}` |
| `POST /api/projects/{id}/canonical` | 生成标准底稿与双向图文配位 | `{}` |
| `POST /api/projects/{id}/drafts` | 生成多平台草稿并校验原文段落溯源 | `{"channels":["website","wechat","xiaohongshu"]}`（不传则生成全部 8 端） |
| `PUT /api/projects/{id}/drafts/{ch}` | 保存人工编辑并晋升为确认版本 | `{"payload":{...},"confirm":true}` |
| `GET /api/projects/{id}/xiumi?theme=...` | 编译返回秀米直贴 `rich_html`、Markdown 及官网预览 | Query `theme=...` |
| `POST /api/projects/{id}/export` | 按门禁打包导出 `.zip`（传 `return_binary:true` 直接返回文件流） | `{"theme_id":"...","return_binary":false}` |
| `PUT /api/projects/{id}/ledger/{ch}` | 手动登记平台状态与失败原因 | `{"status":"PUBLISHED\|FAILED\|PENDING_REVIEW","failure_reason":"...","notes":"..."}` |
| `GET /api/projects/{id}/telemetry` | 从运行日志投影各步骤耗时与 Token 消耗 | — |
| `GET /api/projects/{id}/images/{img_id}/file` | 读取图片文件流（供前端渲染预览） | — |

</details>

<details>
<summary>☁️ <b>魔搭创空间（Docker 后端）+ Vercel（静态前端）部署指南</b></summary>
<br />

仓库已内置 `Dockerfile`、`requirements.txt` 与 `vercel.json`，支持单容器全栈运行或前后端分离托管：

1. **部署后端至魔搭创空间（ModelScope Studio）**
   - 新建创空间，SDK 选择 **`Docker`**（端口 `7860`，对应本 `README.md` 顶部 YAML 元数据），关联本仓库。
   - 在创空间 **环境变量 / Secrets** 中按需配置（不填也可离线演示）：
     - `OPENAI_API_KEY` / `OPENAI_BASE_URL` / `ZHUOWEI_TEXT_MODEL`
     - `SEEDREAM_API_KEY` / `SEEDREAM_API_URL` / `SEEDREAM_MODEL`
     - `ZHUOWEI_AUDIO_API_KEY` / `ZHUOWEI_AUDIO_API_URL` / `ZHUOWEI_AUDIO_MODEL`
     - `ZHUOWEI_DISABLE_THINKING=1`、`ZHUOWEI_ACCESS_PASSWORD`（可选访问密码）
   - 启动为 `Running` 后获得直链（如 `https://<owner>-<space>.ms.show`）。
2. **部署前端至 Vercel**
   - 在 Vercel 导入本仓库，`vercel.json` 已自动将静态目录指向 `zhuowei-demo/`（免构建），直接点击 **Deploy**。
   - 绑定后端地址：可在首页弹出的连接框填写魔搭直链，或通过 `?api=https://你的魔搭直链.ms.show` 指定，或修改 `zhuowei-demo/scripts/config.js` 的 `DEFAULT_API_BASE` 永久生效。
3. **存储提示**：免费容器休眠重启后不保留本地磁盘，请在完成审稿后及时导出 `.zip` 发布包。

</details>

---

## 🤝 参与共建与开源协议

欢迎公益志愿者、医学科普顾问与开发者通过 [CONTRIBUTING.md](CONTRIBUTING.md) 参与完善词表、Skills 或前后端能力。涉及安全隐患或患儿隐私风险时，请通过 [SECURITY.md](SECURITY.md) 指引的私密渠道披露。本项目基于 [MIT License](LICENSE) 开源，遵循 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。

---

## 🤍 公益声明与致谢

> [!CAUTION]
> **医疗与隐私免责声明**：本工作台及仓库内所有示例仅用于公益科普整理、信息归档与经验交流辅助，**不构成任何临床诊疗建议**。涉及具体用药、剂量调整、疾病诊断与患儿隐私的内容，必须由医疗专业人员或机构审核人员人工确认后方可对外发布。

本项目为「AI 向善提案挑战 · 机构命题」共创作品，谨向 **杭州卓蔚宝贝支持中心（[dravet.cn](https://dravet.cn)）** 以及所有长期用业余时间守护罕见病家庭的志愿者致以敬意。
