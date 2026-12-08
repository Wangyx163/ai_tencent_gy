"""Emotional AI director voiceover generator (Doubao Seed Audio 1.5 + Edge-TTS fallback) and curated video references."""

from __future__ import annotations

import asyncio
import json
import os
import re
import urllib.request
from pathlib import Path
from typing import Any, Callable

from .domain import ChannelDraft

VOICE_PRESETS: dict[str, dict[str, str]] = {
    "zh-CN-XiaoxiaoNeural": {"label": "晓晓（温和清晰女声 · 推荐）", "rate": "+5%"},
    "zh-CN-YunxiNeural": {"label": "云希（沉稳叙事男声）", "rate": "+5%"},
    "zh-CN-XiaoyiNeural": {"label": "晓伊（亲切青年女声）", "rate": "+5%"},
    "en-US-JennyNeural": {"label": "Jenny (Warm US English Female)", "rate": "+0%"},
}

AUDIO_DIRECTOR_PRESETS: dict[str, dict[str, Any]] = {
    "parent_story": {
        "id": "parent_story",
        "channel": "douyin",
        "language": "zh",
        "label": "家长亲身经历 · 温暖克制女声",
        "fallback_voice": "zh-CN-XiaoxiaoNeural",
        "bgm_open": "音频以极轻柔克制的深夜钢琴单音开场，氛围真诚温暖、略带呼吸空间感，完全不抢人声。",
        "bgm_outro": "结尾钢琴单音轻柔延音并自然淡出，留下平实而坚定的余韵。",
        "voice_persona": "三十岁出头的普通妈妈（声音温和自然、带轻微真实鼻音与呼吸停顿、吐字平实诚恳）",
        "beat_cues": [
            "语气低沉真诚、带一点回忆时的轻轻叹息，语速偏慢",
            "语气转为平稳而清晰的讲述，重音落在真实细节上，不刻意煽情",
            "声音温和坚定，像在同路人耳边轻声交代重点",
            "放缓语速，温暖平实地发出邀请，结尾轻微上扬留出沟通感",
        ],
    },
    "doctor_science": {
        "id": "doctor_science",
        "channel": "douyin",
        "language": "zh",
        "label": "临床科普解读 · 沉稳可信男声",
        "fallback_voice": "zh-CN-YunxiNeural",
        "bgm_open": "音频以极简现代大提琴微弱低音铺底开场，营造专业、冷静、可信赖的医疗科普氛围，人声绝对清晰在前。",
        "bgm_outro": "结尾背景氛围音轻微收束并干净淡出，凸显临床边界提醒的严肃性。",
        "voice_persona": "三十八岁左右沉稳可信的儿科科普讲述者（普通话标准、吐字有力、关键数字与否定边界略微重读）",
        "beat_cues": [
            "开门见山、语调略带警示与反问张力，立刻抓住注意力",
            "节奏利落明快、层次清晰，关键名词后留出 0.3 秒微停顿",
            "语速略放慢，逐词咬准临床边界与慎用提醒，严谨可信",
            "声音温和诚恳，回归鼓励与医嘱沟通提醒",
        ],
    },
    "family_companionship": {
        "id": "family_companionship",
        "channel": "douyin",
        "language": "zh",
        "label": "家属日常陪伴 · 亲切松弛女声",
        "fallback_voice": "zh-CN-XiaoyiNeural",
        "bgm_open": "音频以温暖舒缓的原声木吉他轻拨和弦开场，呈现明亮而有生活气息的家庭陪伴感。",
        "bgm_outro": "结尾吉他和弦温柔渐弱，轻松收尾。",
        "voice_persona": "二十八岁左右亲切松弛的青年女性志愿者（像面对面和朋友聊天、声音清亮有韧性、口语停顿自然）",
        "beat_cues": [
            "用贴近日常的口吻切入生活场景，自然微带温度",
            "语速舒缓顺畅，像分享自家经验一样把细节说透",
            "语气轻快但恳切，强调可马上落地的照护小动作",
            "亲切地向镜头外提问，留下友好开放的结尾",
        ],
    },
    "tiktok_en_empathy": {
        "id": "tiktok_en_empathy",
        "channel": "tiktok",
        "language": "en",
        "label": "TikTok Empathy · Warm Female (EN)",
        "fallback_voice": "en-US-JennyNeural",
        "bgm_open": "Starts with a sparse, warm acoustic piano progression and soft vinyl room tone, leaving generous headroom for spoken intimacy.",
        "bgm_outro": "Piano holds one gentle final chord and fades out smoothly.",
        "voice_persona": "A 29-year-old warm, empathetic American woman (natural breath pauses, conversational cadence, earnest and grounded without melodrama)",
        "beat_cues": [
            "speaks softly with quiet emotional weight and an unhurried opening pause",
            "continues clearly and conversationally, validating the caregiver experience",
            "shifts to an informative yet gentle tone, emphasizing the core medical takeaway",
            "slows down warmly for an inviting community callout",
        ],
    },
    "tiktok_en_science": {
        "id": "tiktok_en_science",
        "channel": "tiktok",
        "language": "en",
        "label": "TikTok Science · Clear Educator (EN)",
        "fallback_voice": "en-US-JennyNeural",
        "bgm_open": "Opens with a clean minimalist ambient synth pulse and crisp micro-chime, creating a modern medical-explainer feel.",
        "bgm_outro": "Ambient synth resolves cleanly and fades to silence.",
        "voice_persona": "A 33-year-old articulate health science communicator in neutral English (crisp articulation, confident pacing, clear emphasis on distinctions)",
        "beat_cues": [
            "opens with an intriguing pattern-interrupt tone that stops the scroll",
            "explains the mechanism briskly in plain English with natural micro-pauses",
            "delivers the practical clinical boundary clearly and thoughtfully",
            "closes calmly with a save-and-consult reminder",
        ],
    },
}

CURATED_VIDEO_INSPIRATIONS: list[dict[str, Any]] = [
    {
        "id": "wb_pipeline_01",
        "channel": "weibo",
        "persona": "医学科普 · 进展速览",
        "title": "@不神经的神经叨 · 临床试验拆解与误区纠偏",
        "url": "https://m.weibo.cn/status/5360896746718594",
        "metrics_badge": "260 互动 · 合规 Top 1/21",
        "format_tag": "S1 · 折叠线前136字",
        "style_tags": ["medical_briefing"],
        "hook_formula": "时间节点 + 一句话破除误区/逐药拆清状态（100字内）+ 2个精准话题 + 末句轻提问",
        "emotion_arc": "生活化误区破冰 ➔ 逐药拆清阶段与依据 ➔ 主治医生评估提醒",
        "bgm_style": "纯图文信息流",
        "why_it_works": "用生活化切入打破“临床试验=小白鼠”焦虑，把多药不同分期和专业边界拆干净，不搞商业招揽。",
        "neg_pitfall": "避开 NEG-01（小时级连发纯术语公文0互动）与 NEG-03（药企“名额有限/补贴”招募硬广）；绝不把多款在研药混写成“均已引进”。",
        "gold_excerpt": "截至目前，Dravet综合征3款国际III期在研药在华进度各不相同：STK-001(Zorevunersen)已获受理、LP352招募中、EPX-100即将招募。逐药核对看长图，具体入组请由主治医生评估。你最关心哪一款？#Dravet综合征# #罕见病新药#",
        "recommended_preset": "",
    },
    {
        "id": "wb_care_02",
        "channel": "weibo",
        "persona": "急救科普 · 避坑清单",
        "title": "@央视新闻 × 王荃主任 · 热性惊厥三做三不做（配首评答疑）",
        "url": "https://m.weibo.cn/status/4848777821425491",
        "metrics_badge": "8,377 互动 · 568万播 Top 2/20",
        "format_tag": "S2 · 三做三不做",
        "style_tags": ["care_handbook"],
        "hook_formula": "高危误区反常识起手（“千万别塞手指/别硬等发烧”）+ 可执行的3步清单 + 5分钟送医红线",
        "emotion_arc": "紧急纠偏危险动作 ➔ 3步安全处置口诀 ➔ 评论区首评答疑互动",
        "bgm_style": "纯图文信息流",
        "why_it_works": "直接纠偏最危险的居家动作，家长看完立刻收藏转发给家人；配合 @急诊夜鹰 式首评答疑最易撬动评论区。",
        "neg_pitfall": "默认禁用已被民营医院SEO和转药污染的 #癫痫[超话]#；涉及个体经验或退烧药习惯须同句标明“因人而异，切勿无医嘱用药”。",
        "gold_excerpt": "发作突发别往嘴里塞勺子或硬按四肢！记住三做三不做：侧卧保气道、记录发作时长、超5分钟按医嘱急救或送医。具体预案务必提前与主治医生确认。家里长辈最容易踩哪个误区？#Dravet综合征# #儿童惊厥急救#",
        "recommended_preset": "",
    },
    {
        "id": "wb_advocacy_03",
        "channel": "weibo",
        "persona": "患者组织 · 节点倡导",
        "title": "@病痛挑战基金会 · 罕见病日双问破题与多方联动",
        "url": "https://m.weibo.cn/detail/5271220653130966",
        "metrics_badge": "1.71万+ 互动 · 主页 Top 1/22",
        "format_tag": "S3/S4 · 双问金句",
        "style_tags": ["event_report", "interview_journal"],
        "hook_formula": "具体陪伴细节或数字锚点起手 + 去苦情化尊严金句 + 双问句引发病友与公众转发",
        "emotion_arc": "具体生活切面 ➔ 平实尊严金句 ➔ 开放双问激发多方共鸣",
        "bgm_style": "纯图文信息流",
        "why_it_works": "把真实生活韧性放进前140字而不是把企业致谢/赞助名单放首屏，天然适合公益伙伴与媒体二次转发。",
        "neg_pitfall": "避开 NEG-02（前140字堆满企业感谢与善款结算导致0互动）和 NEG-04/06/07（严禁曝光未打码患儿正脸、真名实姓与苦情消费）。",
        "gold_excerpt": "熬过无数次守夜后，罕见病家庭想要的从不是同情，而是被看见、被理解，与医生科研团队并肩前行。从居家照护到校园融入，哪一刻曾给过你继续向前的力量？#Dravet综合征# #罕见病关爱#",
        "recommended_preset": "",
    },
    {
        "id": "x_science_alt_01",
        "channel": "x_twitter",
        "persona": "Pediatric Neuro · Rich ALT",
        "title": "@IngoHelbig · 反常识科研钩子 + 965字结构化图表 ALT",
        "url": "https://x.com/IngoHelbig/status/2031832973281017860",
        "metrics_badge": "18 互动 · Top 2/15 · 965字ALT",
        "format_tag": "S1 · Mode B 科研图注",
        "style_tags": ["medical_briefing"],
        "hook_formula": "Plain-English research takeaway (<=240 chars, 0 URLs) + Clean figure with rich <=965-char ALT + NCT/DOI & disclaimer in Final Reply",
        "emotion_arc": "Clear research distinction ➔ Structured ALT evidence ➔ Transparent Final Reply",
        "bgm_style": "Text & Figure Anchor",
        "why_it_works": "11/11 audited X positives are single-post visual anchors; detailed ALT carries study sample, NCT IDs & limits without crowding Tweet 1.",
        "neg_pitfall": "Avoid NEG-02 (dry journal abstract copy-paste, 0 engagement) & NEG-06 (biotech PR tone); ALWAYS distinguish approved symptomatic ASMs from investigational DMTs (X-19 guardrail).",
        "gold_excerpt": "Three Phase 3 #DravetSyndrome candidates sit at distinct stages in China—do NOT merge timelines: Zorevunersen (STK-001, investigational DMT, accepted), Bexicaserin (ASM, recruiting), EPX-100 (upcoming). Details in figure ALT & reply.",
        "recommended_preset": "",
    },
    {
        "id": "x_advocacy_nolink_02",
        "channel": "x_twitter",
        "persona": "Patient Org · Zero-Link Hook",
        "title": "@EpilepsyFdn · 首帖零外链里程碑官宣",
        "url": "https://x.com/EpilepsyFdn/status/2127536952995922250",
        "metrics_badge": "61 互动 · Tier 1 最高 #1/20",
        "format_tag": "S4/S2 · 首帖零外链",
        "style_tags": ["event_report", "care_handbook"],
        "hook_formula": "Zero outbound URLs in Tweet 1 (<=260 chars) + Actionable coalition milestone or checklist visual + dravet.cn & medical disclaimer in Final Reply",
        "emotion_arc": "Urgent coalition signal ➔ Clear community standard ➔ Clean archive link in reply",
        "bgm_style": "Text & Visual Collage",
        "why_it_works": "Keeping outbound links out of Tweet 1 prevents feed reach suppression and invites Quote Retweets from peer rare-disease organizations.",
        "neg_pitfall": "Avoid NEG-01 (stacking two tr.ee outbound links + naming a 6-year-old child -> 0 engagement & minor privacy violation); never @ clinicians as endorsement.",
        "gold_excerpt": "Rare-disease families do not ask for pity—they ask to be seen, understood, and included as equal partners alongside clinicians and researchers shaping #DravetSyndrome care across borders. #RareDisease #PatientAdvocacy",
        "recommended_preset": "",
    },
    {
        "id": "x_voice_reply_03",
        "channel": "x_twitter",
        "persona": "Caregiver Scientist · Reply Links",
        "title": "@TracyDixonSalaz · 真实照护声音 + 评论区附3条资源链",
        "url": "https://x.com/TracyDixonSalaz/status/1101216564425052160",
        "metrics_badge": "217 互动 · 全库最高 #1/15",
        "format_tag": "S3 · 脱敏声量+评论附链",
        "style_tags": ["interview_journal"],
        "hook_formula": "De-identified first-person caregiver reflection (<=220 chars) + Quote card / abstract graphic + Resource links & consent-gated archive in Reply",
        "emotion_arc": "Honest lived detail ➔ Peer solidarity ➔ Reply-hosted resource archive",
        "bgm_style": "Quote Card / De-identified Story",
        "why_it_works": "Authentic adult caregiver voice triggers high replies & community solidarity, while moving resource links to replies keeps Tweet 1 clean.",
        "neg_pitfall": "Avoid NEG-04 & NEG-05 (even 639-engagement unblurred minor videos are an absolute veto); ALWAYS enforce [OVERSEAS X CONSENT GATE] and strip names/hospitals/cities.",
        "gold_excerpt": "\"Even stepping out for one minute feels daunting when seizures arrive silently in sleep.\" De-identified caregiver voices from China's #DravetSyndrome community on why structured logs and peer support matter.",
        "recommended_preset": "",
    },
    {
        "id": "xhs_demo1_journal",
        "channel": "xiaohongshu",
        "persona": "手账衬线清单 · Demo 1",
        "title": "卓蔚小红书 Demo 1 · 温暖手账分点干货卡",
        "url": "",
        "metrics_badge": "工作台高收藏版式",
        "format_tag": "Demo 1 · 3:4手账卡",
        "style_tags": ["interview_journal", "care_handbook"],
        "hook_formula": "10–18字双行断句主标 + 32–55字共情导语 + 每页1–2条高保真动作卡片（尾页附医生边界提醒）",
        "emotion_arc": "照护共情引入 ➔ 居家可抄行动卡 ➔ 主治医生确认边界",
        "bgm_style": "3:4 手账图文卡",
        "why_it_works": "兼顾温度与收藏价值，家长刷到首图能秒懂“讲给我的”，翻页直接拿走居家照护清单。",
        "neg_pitfall": "严禁在卡片里放微信二维码/外部网址，严禁写“家人们谁懂啊”等AI营销腔，严禁凑母稿未提及的空泛条款。",
        "gold_excerpt": "封面主标：夜里守夜最怕的\\n不是累，是抓不住规律｜01 睡前核对：把发作时长、诱因与急救药用量写在一张床头卡上，复诊3分钟直接递给医生。",
        "recommended_preset": "",
    },
    {
        "id": "xhs_demo4_poster",
        "channel": "xiaohongshu",
        "persona": "纸纹大字报 · Demo 4",
        "title": "卓蔚小红书 Demo 4 · 反常识科研/误区双色海报卡",
        "url": "",
        "metrics_badge": "工作台强吸睛版式",
        "format_tag": "Demo 4 · 双色大字报",
        "style_tags": ["medical_briefing", "event_report"],
        "hook_formula": "高对比双色纸纹封面 + 每页仅1条10–20字大字胶囊短句 + 精准数据/分期拆解",
        "emotion_arc": "反差痛点胶囊句 ➔ 精准数字拆解 ➔ 截止日期与医生边界",
        "bgm_style": "3:4 双色大字报",
        "why_it_works": "极低阅读阻力，把难懂的临床分期或高温诱因研究拆成一滑一张的视觉重点，收藏率与转发给家属率高。",
        "neg_pitfall": "单页正文严禁堆成大段论文摘要；多款在研药必须逐药写清国内阶段并注明信息截止时间。",
        "gold_excerpt": "封面主标：3款国际新药进展\\n别把阶段混为一谈｜胶囊句：已获受理 ≠ 已招募 ≠ 已上市，看清每款药当前真实节点。",
        "recommended_preset": "",
    },
    {
        "id": "dy_parent_story_01",
        "channel": "douyin",
        "persona": "亲身经历",
        "title": "患儿家长亲身经历（用户收藏标杆）",
        "url": "https://v.douyin.com/Sx959gRRVYQ/",
        "metrics_badge": "用户收藏真实标杆",
        "format_tag": "9:16 守夜手记口播",
        "style_tags": ["interview_journal", "event_report"],
        "hook_formula": "情绪/深夜具体画面直入（0-3s）+ 误解与现实反差",
        "emotion_arc": "深夜孤立无援 ➔ 摸索中找到规律与同伴 ➔ 给同路人一句实在话",
        "bgm_style": "极轻柔克制钢琴单音，人声呼吸感清晰",
        "why_it_works": "完全不喊苦情口号、不讲大段术语，只靠一个具体夜晚或动作让同路人一秒落泪与转发。",
        "neg_pitfall": "严禁出现医院抢救、哭泣特写、患儿正脸或真名城市；结尾切忌喊空泛捐款口号。",
        "gold_excerpt": "【口播 [0-4s]】守过漫长夜晚的家长都懂……很多时候熬不住的不是辛苦，而是找不到一个能对照的真实参照。",
        "recommended_preset": "parent_story",
    },
    {
        "id": "dy_doctor_myth_02",
        "channel": "douyin",
        "persona": "医生科普纠偏",
        "title": "儿神科反常识误区纠偏（热敏感与慎用边界）",
        "url": "",
        "metrics_badge": "",
        "format_tag": "9:16 科普纠偏口播",
        "style_tags": ["medical_briefing"],
        "hook_formula": "“别按普通发烧硬等39度！”强对比打破直觉",
        "emotion_arc": "破除常见误判 ➔ 1句机制人话拆解 ➔ 提前准备急诊/慎用卡",
        "bgm_style": "极简低音大提琴铺底，留白突出关键词重音",
        "why_it_works": "直击“以为没事其实高危”的认知偏差，家长看完会立刻转发给共同看护的配偶或老人。",
        "neg_pitfall": "绝不以“大家好欢迎来到本期科普”开场；严禁把在研阶段混为一谈或替代面诊医嘱。",
        "gold_excerpt": "【口播 [0-4s]】很多家长以为“新药有进展”就等于马上能用……其实三款III期新药在国内正处在完全不同的审批节点。",
        "recommended_preset": "doctor_science",
    },
    {
        "id": "dy_family_care_03",
        "channel": "douyin",
        "persona": "家属日常陪伴",
        "title": "夜间照护交接与急救包准备实录",
        "url": "",
        "metrics_badge": "",
        "format_tag": "9:16 居家动作示范",
        "style_tags": ["care_handbook"],
        "hook_formula": "动作特写切入（如床头记事本/温度计/病情卡）",
        "emotion_arc": "换班怕漏细节的紧张 ➔ 3件随手固定物品 ➔ 让家人轮班有章可循",
        "bgm_style": "温暖原声木吉他轻拨，克制且有生活温度",
        "why_it_works": "给出立刻可抄的居家动作与交接标准，评论区天然聚拢“我家也用这招”的实战交流。",
        "neg_pitfall": "禁止把受访者个人手环提醒或退热药习惯当成通用医疗标准，同句必须带医生确认边界。",
        "gold_excerpt": "【口播 [0-4s]】家里老人和另一半轮流守夜，最怕交接时漏掉关键细节……床头固定放好这三样东西就够了。",
        "recommended_preset": "family_companionship",
    },
    {
        "id": "ig_carousel_v5_01",
        "channel": "instagram",
        "persona": "V5 · 4:5 知识轮播",
        "title": "V5 高收藏 4:5 医学/照护轮播卡 (1080×1350)",
        "url": "",
        "metrics_badge": "零拍摄成本 · 高Save/Share",
        "format_tag": "V5 · 5页4:5轮播",
        "style_tags": ["medical_briefing", "care_handbook", "event_report"],
        "hook_formula": "Slide 1 bold contrast headline (<=10 words) -> Slides 2–4 single fact/action (<32 words/card) -> Slide 5 clinic questions + disclaimer",
        "emotion_arc": "Scroll-stopping myth ➔ Clear visual contrast ➔ Doctor appointment checklist",
        "bgm_style": "Silent visual carousel (Save & Share driver)",
        "why_it_works": "Directly reuses Workbench 4:5 card rendering with zero child-face exposure; optimized for Saves and DM shares among family caregivers.",
        "neg_pitfall": "Never dump dense paragraphs onto a slide, never include clickable URLs in caption, and never mix approved ASMs with investigational DMTs.",
        "gold_excerpt": "Slide 1: 3 Dravet Trials — Don't Merge Timelines | Slide 2: Approved ASMs treat seizures; investigational DMTs target SCN1A biology | Slide 5: 3 questions to bring to your pediatric neurologist.",
        "recommended_preset": "ig_editorial",
    },
    {
        "id": "ig_reel_v3_02",
        "channel": "instagram",
        "persona": "V3 · 温和空镜 Reels",
        "title": "V3 克制生活空镜 B-Roll + 家庭旁白 Reels (35–45s)",
        "url": "",
        "metrics_badge": "零露脸 · 1人手机可拍",
        "format_tag": "V3 · 空镜+克制旁白",
        "style_tags": ["interview_journal"],
        "hook_formula": "2–3s calm B-roll clips (bedside lamp, notebook back-page, sunlight) + 115–130 WPM warm voiceover with [PAUSE 0.5s] cadence",
        "emotion_arc": "Quiet caregiver night ➔ Bedside resilience & structured log ➔ Solidarity without pity",
        "bgm_style": "Sparse acoustic piano with unhurried room tone",
        "why_it_works": "Honors caregiver resilience with dignity while strictly banning hospital distress footage or minor face exposure.",
        "neg_pitfall": "Zero crying/ER footage, zero minor faces or real names, zero melodramatic pity framing; enforce [OVERSEAS IG CONSENT GATE].",
        "gold_excerpt": "Caption Hook: Quiet nights teach rare-disease parents a language no one sees. VO: Every note in this bedside journal [PAUSE 0.5s] is one more calm answer ready for a 3-minute clinic visit.",
        "recommended_preset": "ig_warm_paper",
    },
    {
        "id": "tk_pov_v1_01",
        "channel": "tiktok",
        "persona": "V1 · 桌面手部POV",
        "title": "V1 零露脸桌面手部实操 Demo + 口播 (35–45s)",
        "url": "",
        "metrics_badge": "1人手机俯拍 · 零露脸",
        "format_tag": "V1 · Hands-Only POV",
        "style_tags": ["care_handbook", "interview_journal"],
        "hook_formula": "0–3s visual prop interrupt (thermometer/seizure log/med card on desk) + Myth-buster spoken hook (8–14 words/beat, [PAUSE 0.5s])",
        "emotion_arc": "Hands-only prop interrupt ➔ Plain-English SCN1A insight ➔ Concrete ER/night-watch readiness",
        "bgm_style": "Sparse acoustic piano with intimate spoken cadence",
        "why_it_works": "Any parent volunteer can film on a desk with a phone lamp—high completion rate and zero minor privacy risk.",
        "neg_pitfall": "Never start with 'In today's video...' or 'Did you know Dravet is rare...'; keep subtitles out of right/bottom TikTok UI zones; state personal habits are NOT medical advice.",
        "gold_excerpt": "[0-4s | Overhead shot placing thermometer & rescue card on desk] VO: Stop waiting for a *high* fever [PAUSE 0.5s] when a child has Dravet syndrome.",
        "recommended_preset": "tiktok_en_empathy",
    },
    {
        "id": "tk_screen_v2_02",
        "channel": "tiktok",
        "persona": "V2 · 文献录屏划重点",
        "title": "V2 论文/临床表格录屏划重点 + 科普口播 (35–45s)",
        "url": "",
        "metrics_badge": "屏幕录制 · 零出镜成本",
        "format_tag": "V2 · Screen-Record VO",
        "style_tags": ["medical_briefing", "event_report"],
        "hook_formula": "0–3s highlighter circling a trial stage or study line + Crisp 135–155 WPM plain-English breakdown + Clear ASM vs. DMT boundary",
        "emotion_arc": "Visual highlighter hook ➔ Stage/evidence breakdown ➔ Clear medical boundary & save CTA",
        "bgm_style": "Minimalist ambient pulse with crisp vocal clarity",
        "why_it_works": "Turns dense clinical tables or DMCN papers into crystal-clear 35-second explainers families bookmark and re-watch.",
        "neg_pitfall": "Avoid academic transition words (Moreover/Furthermore/Consequently); never overpromise cure timelines; read a crisp spoken boundary line at the end.",
        "gold_excerpt": "[0-4s | Screen-record highlighting 3 separate Phase 3 rows] VO: Three Phase 3 Dravet trials in China [PAUSE 0.5s] do *not* share one timeline.",
        "recommended_preset": "tiktok_en_science",
    },
]

_SPOKEN_PREFIX_RE = re.compile(r"(?:口播(?:台词|文稿)?|VO|Spoken)\s*[:：]\s*(.+)", re.S | re.IGNORECASE)
_STAGE_DIRECTION_RE = re.compile(r"(?:【[^】]{1,50}】|\[[^\]]{1,80}\])\s*")
_VISUAL_LINE_RE = re.compile(r"^\s*(?:画面(?:建议)?|镜头|BGM|字幕|花字|图文卡片|P[1-4]|Scene\s*\d+[^:：]*|Visual)\s*[:：].*$", re.M | re.IGNORECASE)
_PAUSE_MARKER_RE = re.compile(r"\[PAUSE(?:\s+[\d.]+s?)?\]", re.IGNORECASE)
_STRESS_ASTERISK_RE = re.compile(r"\*([^*\n]{1,40})\*")


def list_curated_inspirations(channel: str = "", persona: str = "") -> list[dict[str, Any]]:
    """Return curated video/carousel references optionally filtered by channel or persona."""

    items = CURATED_VIDEO_INSPIRATIONS
    ch = (channel or "").strip().lower()
    per = (persona or "").strip().lower()
    if ch:
        items = [it for it in items if it["channel"].lower() == ch]
    if per:
        items = [it for it in items if per in it["persona"].lower()]
    return items


def extract_spoken_script(draft: ChannelDraft) -> str:
    """Extract clean spoken narration lines from a Douyin or TikTok draft for direct TTS synthesis."""

    lines: list[str] = []
    is_en = draft.channel in ("tiktok", "x_twitter", "instagram")
    for blk in draft.blocks:
        if blk.block_type in ("image", "video", "table", "h2", "h3", "bullets", "divider"):
            continue
        raw = (blk.text or "").strip()
        if not raw:
            continue
        if blk.block_type == "callout" and re.search(r"shooting\s*demo|visual\s*demo|filming\s*setup|拍摄|机位|道具", raw, re.IGNORECASE):
            continue
        if blk.block_type == "quote" and any(k in raw for k in ("【发布配文】", "发布配文", "[Caption]", "Caption:")):
            continue
        # Handle inline "Scene 1 (...): ... VO: ..." format cleanly
        vo_inline = re.search(r"\b(?:VO|Spoken)\s*:\s*(.+)$", raw, re.IGNORECASE | re.S)
        m = _SPOKEN_PREFIX_RE.search(raw)
        if vo_inline:
            spoken = vo_inline.group(1).strip()
        elif m:
            spoken = m.group(1).strip()
        elif blk.block_type == "disclaimer":
            spoken = (
                "Educational information only. Please consult your pediatric neurologist before making medical decisions."
                if is_en
                else "最后提醒大家，以上内容仅作公益科普，具体诊疗请和专业医生共同决定。"
            )
        else:
            cleaned = _STAGE_DIRECTION_RE.sub("", raw)
            cleaned = _VISUAL_LINE_RE.sub("", cleaned).strip()
            spoken = cleaned
        spoken = _PAUSE_MARKER_RE.sub("... ", spoken)
        spoken = _STRESS_ASTERISK_RE.sub(r"\1", spoken)
        spoken = re.sub(r"\s+", " ", spoken).strip()
        if spoken:
            lines.append(spoken)

    if not lines and draft.summary:
        lines.append(draft.summary.strip())
    return "\n".join(lines).strip()


def _split_spoken_beats(spoken_text: str, *, language: str = "zh", target_beats: int = 4) -> list[str]:
    """Split narration text cleanly into 2-4 spoken beats with punctuation preserved."""

    raw_lines = [ln.strip() for ln in (spoken_text or "").splitlines() if ln.strip()]
    if len(raw_lines) >= 2:
        beats = raw_lines[:target_beats]
        if len(raw_lines) > target_beats:
            beats[-1] = " ".join([beats[-1]] + raw_lines[target_beats:])
        return beats

    single = raw_lines[0] if raw_lines else ""
    if not single:
        return []
    if language == "en":
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", single) if s.strip()]
    else:
        sentences = [s.strip() for s in re.split(r"(?<=[。！？])", single) if s.strip()]
    if len(sentences) <= 1:
        return [single]
    if len(sentences) <= target_beats:
        return sentences

    # Merge into roughly balanced beats
    chunk_size = max(1, len(sentences) // target_beats)
    merged: list[str] = []
    idx = 0
    for b_i in range(target_beats):
        if b_i == target_beats - 1:
            merged.append(" ".join(sentences[idx:]) if language == "en" else "".join(sentences[idx:]))
            break
        slice_end = min(len(sentences), idx + chunk_size)
        merged.append(" ".join(sentences[idx:slice_end]) if language == "en" else "".join(sentences[idx:slice_end]))
        idx = slice_end
    return [m for m in merged if m.strip()]


def build_seed_audio_prompt(
    spoken_text: str,
    *,
    preset_id: str = "parent_story",
    channel: str = "douyin",
    custom_prompt: str = "",
) -> dict[str, Any]:
    """Build a timestamped Volcengine Doubao Seed Audio 1.5 director prompt + synced subtitle segments."""

    default_id = "tiktok_en_empathy" if channel == "tiktok" else "parent_story"
    preset = AUDIO_DIRECTOR_PRESETS.get(preset_id) or AUDIO_DIRECTOR_PRESETS[default_id]
    lang = preset.get("language", "en" if channel == "tiktok" else "zh")
    beats = _split_spoken_beats(spoken_text, language=lang, target_beats=4)
    if not beats:
        raise ValueError("口播台词为空，无法构建语音导演提示词")

    segments: list[dict[str, Any]] = []
    cursor_s = 0.8
    beat_cues: list[str] = list(preset.get("beat_cues", []))
    role_names = (
        ["Hook", "Context", "Boundary", "Closing"]
        if lang == "en"
        else ["黄金钩子", "核心讲述", "临床边界", "温暖收口"]
    )
    prompt_parts: list[str] = [preset["bgm_open"]]

    for idx, beat in enumerate(beats):
        clean_beat = beat.replace('"', "'").replace("“", "").replace("”", "").strip()
        if lang == "en":
            words = max(1, len(clean_beat.split()))
            dur_s = max(2.2, round(words / 2.35 + 0.35, 1))
        else:
            zh_chars = len(re.sub(r"\s+", "", clean_beat))
            dur_s = max(2.2, round(zh_chars / 3.75 + 0.45, 1))
        start_s = round(cursor_s, 1)
        end_s = round(start_s + dur_s, 1)
        cursor_s = end_s + 0.7

        cue = beat_cues[min(idx, len(beat_cues) - 1)] if beat_cues else ""
        persona = preset["voice_persona"]
        if lang == "en":
            if idx == 0:
                prompt_parts.append(f'{persona} {cue}: [{start_s:.1f}s:{end_s:.1f}s]"{clean_beat}"')
            else:
                prompt_parts.append(f'The narrator {cue}: [{start_s:.1f}s:{end_s:.1f}s]"{clean_beat}"')
        else:
            if idx == 0:
                prompt_parts.append(f'{persona}，{cue}说道：[{start_s:.1f}s:{end_s:.1f}s]“{clean_beat}”')
            else:
                prompt_parts.append(f'讲述者{cue}地继续说道：[{start_s:.1f}s:{end_s:.1f}s]“{clean_beat}”')

        segments.append(
            {
                "index": idx + 1,
                "role": role_names[min(idx, len(role_names) - 1)],
                "start_s": start_s,
                "end_s": end_s,
                "text": beat.strip(),
            }
        )

    prompt_parts.append(preset["bgm_outro"])
    generated_prompt = " ".join(prompt_parts)
    final_prompt = custom_prompt.strip() if (custom_prompt or "").strip() else generated_prompt
    return {
        "director_prompt": final_prompt,
        "generated_prompt": generated_prompt,
        "segments": segments,
        "estimated_duration_s": round(cursor_s + 0.5, 1),
        "preset_id": preset["id"],
        "preset_label": preset["label"],
        "language": lang,
    }


def synthesize_seed_audio_wav(
    *,
    prompt: str,
    out_path: str | Path,
    api_key: str,
    base_url: str = "https://ark.cn-beijing.volces.com/api/v3/contents/generations",
    model: str = "doubao-seed-audio-1-5-261128",
    speech_rate: int = 0,
    timeout: int = 120,
    urlopen_fn: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Call Volcengine Ark Doubao Seed Audio 1.5 synchronous endpoint and download WAV locally."""

    clean_prompt = (prompt or "").strip()
    if not clean_prompt:
        raise ValueError("音频导演提示词为空")
    if not api_key:
        raise ValueError("未配置 ZHUOWEI_AUDIO_API_KEY")

    dest = Path(out_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    open_fn = urlopen_fn or urllib.request.urlopen

    payload = {
        "model": model,
        "content": [{"type": "text", "text": clean_prompt[:9800]}],
        "output_format": "wav",
        "audio_config": {
            "sample_rate": 44100,
            "speech_rate": max(-50, min(100, int(speech_rate or 0))),
            "loudness_rate": 0,
            "pitch_rate": 0,
        },
        "watermark": False,
    }
    req = urllib.request.Request(
        base_url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with open_fn(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    audios = (data.get("content") or {}).get("audios") or []
    if not audios or not audios[0].get("url"):
        raise RuntimeError(f"Seed Audio 1.5 未返回音频链接: {str(data)[:240]}")

    wav_url = str(audios[0]["url"])
    with open_fn(urllib.request.Request(wav_url, method="GET"), timeout=timeout) as wav_resp:
        wav_bytes = wav_resp.read()
    if not wav_bytes:
        raise RuntimeError("下载到的 Seed Audio WAV 文件为空")
    dest.write_bytes(wav_bytes)

    usage = data.get("usage") or {}
    duration_ms = int(usage.get("final_duration_ms") or usage.get("duration_ms") or 0)
    return {
        "ok": True,
        "engine": "doubao_seed_audio_1_5",
        "model": str(data.get("model") or model),
        "audio_path": str(dest),
        "audio_bytes": len(wav_bytes),
        "duration_ms": duration_ms,
    }


async def _run_edge_tts(text: str, out_path: Path, voice: str, rate: str) -> None:
    import edge_tts

    comm = edge_tts.Communicate(text=text, voice=voice, rate=rate)
    await comm.save(str(out_path))


def synthesize_edge_tts_mp3(
    *,
    text: str,
    out_path: str | Path,
    voice: str = "zh-CN-XiaoxiaoNeural",
    rate: str = "+5%",
) -> dict[str, Any]:
    """Synthesize spoken narration to an MP3 file using free Microsoft Edge-TTS (fallback)."""

    clean_text = (text or "").strip()
    if not clean_text:
        raise ValueError("口播台词为空，无法生成语音")

    dest = Path(out_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    chosen_voice = voice if voice in VOICE_PRESETS else "zh-CN-XiaoxiaoNeural"
    chosen_rate = rate or VOICE_PRESETS[chosen_voice]["rate"]

    try:
        asyncio.run(_run_edge_tts(clean_text, dest, chosen_voice, chosen_rate))
    except RuntimeError:
        loop = asyncio.new_event_loop()
        try:
            loop.run_until_complete(_run_edge_tts(clean_text, dest, chosen_voice, chosen_rate))
        finally:
            loop.close()

    size = dest.stat().st_size if dest.exists() else 0
    if size <= 0:
        raise RuntimeError("Edge-TTS 未返回有效音频字节")
    return {
        "ok": True,
        "engine": "edge_tts",
        "voice": chosen_voice,
        "voice_label": VOICE_PRESETS[chosen_voice]["label"],
        "rate": chosen_rate,
        "text_chars": len(clean_text),
        "audio_path": str(dest),
        "audio_bytes": size,
    }


def generate_director_voiceover(
    *,
    draft: ChannelDraft,
    out_dir: str | Path,
    preset_id: str = "",
    channel: str = "douyin",
    custom_text: str = "",
    custom_prompt: str = "",
    engine: str = "auto",
    speech_rate: int = 0,
    voice: str = "",
) -> dict[str, Any]:
    """Generate emotional director-grade voiceover via Seed Audio 1.5 with deterministic Edge-TTS fallback."""

    spoken = (custom_text or "").strip() or extract_spoken_script(draft)
    if not spoken:
        raise ValueError("口播台词为空，无法生成语音")

    chosen_preset_id = preset_id or ("tiktok_en_empathy" if channel == "tiktok" else "parent_story")
    prompt_info = build_seed_audio_prompt(
        spoken,
        preset_id=chosen_preset_id,
        channel=channel,
        custom_prompt=custom_prompt,
    )
    out_root = Path(out_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    safe_preset = "".join(c for c in prompt_info["preset_id"] if c.isalnum() or c in ("-", "_")) or "parent_story"
    api_key = (os.getenv("ZHUOWEI_AUDIO_API_KEY") or os.getenv("ARK_API_KEY") or "").strip()
    base_url = (
        os.getenv("ZHUOWEI_AUDIO_BASE_URL") or "https://ark.cn-beijing.volces.com/api/v3/contents/generations"
    ).strip()
    model = (os.getenv("ZHUOWEI_AUDIO_MODEL") or "doubao-seed-audio-1-5-261128").strip()

    fallback_reason = ""
    if engine != "edge_tts" and api_key:
        wav_path = out_root / f"voiceover_{channel}_{safe_preset}.wav"
        try:
            res = synthesize_seed_audio_wav(
                prompt=prompt_info["director_prompt"],
                out_path=wav_path,
                api_key=api_key,
                base_url=base_url,
                model=model,
                speech_rate=speech_rate,
            )
            return {
                **res,
                **prompt_info,
                "spoken_script": spoken,
                "text_chars": len(spoken),
                "fallback_reason": "",
            }
        except Exception as exc:
            fallback_reason = str(exc)

    fallback_voice = (
        voice
        or AUDIO_DIRECTOR_PRESETS.get(prompt_info["preset_id"], {}).get("fallback_voice")
        or ("en-US-JennyNeural" if channel == "tiktok" else "zh-CN-XiaoxiaoNeural")
    )
    safe_v = "".join(c for c in fallback_voice if c.isalnum() or c in ("-", "_")) or "zh-CN-XiaoxiaoNeural"
    mp3_path = out_root / f"{channel}_vo_{safe_v}.mp3"
    edge_res = synthesize_edge_tts_mp3(
        text=spoken,
        out_path=mp3_path,
        voice=fallback_voice,
        rate="+0%" if channel == "tiktok" else "+5%",
    )
    return {
        **edge_res,
        **prompt_info,
        "spoken_script": spoken,
        "fallback_reason": fallback_reason or ("未配置 Seed Audio 密钥，已自动回退 Edge-TTS" if not api_key else ""),
    }
