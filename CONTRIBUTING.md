# 参与贡献指南（Contributing）

感谢你关注「蔚笙 WeiS · 卓蔚宝贝公益内容工作台」。无论你是熟悉罕见病科普的公益志愿者，还是擅长前后端与 AI 工程的开发者，都可以通过以下方式参与共建。

## 1. 无需写代码的贡献方式（适合公益志愿者与医学/编辑顾问）

仓库将**机构规则与软件代码分离存放**，你可以直接通过 Issue 或 Pull Request 完善以下文本配置：

- **补充医学词表与语音错词纠偏**：编辑 [`configs/prompt_guardrails.json`](configs/prompt_guardrails.json)，补充 Dravet 综合征或癫痫领域中英文术语、常见 ASR 语音转写错词及禁令提示词。
- **优化写作风格与平台规则**：编辑 [`skills/`](skills/) 下对应的 Markdown 规范文件（如 4 种题材风格或 8 个平台的改写约束）。
- **微调秀米版式与机构档案**：调整 [`configs/xiumi_themes.json`](configs/xiumi_themes.json) 或 [`configs/org_profile.json`](configs/org_profile.json)。
- **反馈体验问题或提出新场景**：使用对应的 [Issue 模板](https://github.com/Wangyx163/ai_tencent_gy/issues/new/choose) 提交反馈。

## 2. 开发与提交代码流程

1. Fork 本仓库并创建功能分支（例如 `feat/add-glossary-terms` 或 `fix/xiumi-video-slot`）。
2. 在本地运行离线自动化测试，确保既有流程未被破坏：
   ```powershell
   $env:PYTHONPATH = "src"
   python -m unittest discover -s tests -v
   ```
3. 提交前自查：
   - 确认未包含 `.env`、真实 API Key、`var/` 运行缓存或未脱敏的患儿/家长原始素材；
   - 涉及 `README.md` 修改时，请**保留文件最顶部 4 行魔搭创空间 YAML 元数据**（`sdk: docker` / `app_port: 7860`）。
4. 发起 Pull Request，按模板填写改动背景与验证方式。

## 3. 行为准则

所有参与者请遵守 [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md)，尊重罕见病患儿家庭、医学专业边界与每一位业余付出的志愿者。
