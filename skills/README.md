# 卓蔚宝贝 · 官网文章生成 Skills 链路指南（v2）

本目录存放面向 **「散乱原始文档 + 无名现场图 ➔ 官网多模板成品网页」** 的全流程 Prompt Skill 资产。全链路由 `DeepSeek-V4.1-Flash-1017`（文本推理 + 原生多模态识图）驱动，离线环境下保留确定性兜底测试能力。

## 五阶段处理链路

| 阶段 | Skill 文件 | 核心职责与设计亮点 |
| :--- | :--- | :--- |
| **Step 1：打标路由与事实抽取** | [01-fact-extractor.md](01-fact-extractor.md) | 对文稿打标签并路由至 4 套模板之一，抽取出可溯源事实清单、原话金句与隐私标红（与后续外部术语表解耦） |
| **Step 2：双输入分体裁成稿** | [02a-web-writer-interview.md](02a-web-writer-interview.md) / [02b-web-writer-medical.md](02b-web-writer-medical.md) / [02c-web-writer-event-guide.md](02c-web-writer-event-guide.md) | **同时输入「Step 1 事实清单 + 仅经过去时间戳/去短废话初洗的原文」**，兼顾零遗漏与现场温度感，输出配图意图 `photo_cue` |
| **Step 3：清晰度筛查 + 多模态识图配对** | [03-image-narrative-aligner.md](03-image-narrative-aligner.md) | Pillow 先过清晰度门槛；`DeepSeek-V4.1-Flash-1017` 多模态识别图中场景、人物与可见文字，再全局对齐章节并写出防瞎编图例 |
| **Step 4：后置去 AI 味统一润色** | [04-humanizer-charity-polish.md](04-humanizer-charity-polish.md) | 在基础文稿与图例**均已就位之后**统一执行，清除套话与长段压迫感并顺滑图文衔接，100% 锁死事实与人名安全边界 |
| **Step 5：四套预制模板路由渲染** | [05-webpage-design-spec.md](05-webpage-design-spec.md) | 按 `template_id` 渲染 `interview_journal` / `medical_briefing` / `event_report` / `care_handbook` 四套响应式 HTML5 网页 |

> 关于领域术语表：目前各 Skill 已与术语表完全解耦；后续如有人工校对好的权威术语/药物对照表，只需通过可插拔参数注入 Step 1，无需修改核心流程与写作者框架。

## 参考的 GitHub 开源 Skills 生态
- **去 AI 味润色**：`blader/humanizer`、`Aboudjem/humanizer-skill` ➔ 演化为后置执行的 `04-humanizer-charity-polish.md`。
- **新闻通稿骨架**：`pm-claude-skills` (`press-release/SKILL.md`) ➔ 吸收进 `02c-web-writer-event-guide.md`。
- **独立网页阅读排版**：`md-to-html`、`NimaChu/html-design` ➔ 对齐 `05-webpage-design-spec.md` 四套自适应模板。
- **公众号/秀米内联排版**：`JimLiu/baoyu-skills`、`lqshow/wechat-article-skills` ➔ 用于工作台公众号导出编译器。
