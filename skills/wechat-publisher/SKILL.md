---
name: wechat-publisher
description: 通用文稿转微信公众号排版与发布技能：支持将任意 Markdown / 纯文本 / .docx 转化为套用预制模板的纯内联 CSS 微信 HTML（图片通过 base64 内嵌直贴或微信官方 media/uploadimg 上传保留），并支持提交至微信公众平台官方草稿箱。
---

# 微信公众号通用排版与发布技能（WeChat Publisher）

## 一、定位与核心能力
本技能负责将卓蔚宝贝工作台生成的稿件，或任意通用文稿（Markdown / 纯文本 / `.docx`）及其中包含的图片，一键转化为**微信公众号后台 / 秀米可直接识别渲染的纯内联样式 HTML**，并保留全部图片与合规边界。

## 二、4 套预制公众号模板（`configs/xiumi_themes.json`）

| 模板 ID | 适用文稿类型 | 视觉特征 |
| :--- | :--- | :--- |
| `zhuowei_warm` | 通用公益与活动报道（默认） | 柔和海蓝标题条 `#2b6cb0`、暖米色导读卡 `#faf8f5`、醒目橙黄免责声明卡 |
| `cyber_zen_clean` | 极简技术科普 / 清爽政策速览 | 16px 深灰正文 `#222222`、底线一级标题、极简硬边框引用卡 |
| `zhuowei_frontier` | 前沿医学与科研进展（模板1） | 16px 行高 2 舒适阅读、深青 `#0e7e67` 左竖条标题、浅蓝 `#5f9cef` 导语与编者按框、志愿者小组虚线尾注 |
| `zhuowei_story` | 宝贝故事与家庭十年纪实（模板2） | 暖杏信纸底色 `#fffdf7`、清绿 `#6fb794` 居中标题、柔蓝边框导语卡、白边相册质感配图 |

## 三、图片全链路保留方案
微信公众号编辑器对跨站外链有严格防盗链限制，本技能采用双轨保障确保“文字 + 图片”同步到达后台：
1. **直贴带图富文本（`image_src_mode="data_uri"`）**：通过 Pillow 自动将大图压宽至 `<=1080px`、转成轻量化 JPEG 并编码为 `data:image/jpeg;base64,...` 写入 `<img>`，复制富文本进微信公众平台后台或秀米时图片随文一并带过去，导出压缩包内也同步附带 `wechat_embedded_images.html`。
2. **官方草稿箱接口直推（`WeChatDraftPublisher`）**：当 `.env` 配置了 `WECHAT_APP_ID` 与 `WECHAT_APP_SECRET` 时，自动调用：
   - `POST cgi-bin/media/uploadimg` 将正文图片上传为微信 `mmbiz.qpic.cn` 永久链接并替换 `<img src>`；
   - `POST cgi-bin/material/add_material?type=image` 上传封面图获取 `thumb_media_id`；
   - `POST cgi-bin/draft/add` 写入公众号草稿箱，**强制停留在草稿箱供人工终审扫码群发**，严禁无人值守全自动群发。

## 四、通用文稿转化接口
- 接口：`POST /api/wechat/render-general`
- 支持输入：`markdown` / `text` / `docx`（含内嵌图片）+ 额外上传图片 `uploaded_images` + 目标 `theme_id`。
- 产出：纯内联 `<section style>` HTML（零 `<style>`/`<link>`/`<script>` 标签）、图片清单与字节数统计。
