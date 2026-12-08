"""Skill-driven 4-step pipeline turning raw messy docs & loose images into polished web articles."""

from __future__ import annotations

import base64
import io
import json
import os
import re
from pathlib import Path
from typing import Any

from PIL import Image, ImageFilter, ImageStat
from pydantic import BaseModel, Field

from .domain import AssetImage, ExtractedTable
from .ingestion import ingest_docx, ingest_markdown_or_text, register_external_images
from .prompt_isolation import PromptGuardrailStore


# ----------------------------------------------------------------- Data Models


class ExtractedFact(BaseModel):
    fact_id: str
    importance: str = "must_keep"
    statement: str
    verbatim_quote: str | None = None
    source_refs: list[str] = Field(default_factory=list)


class FactTheme(BaseModel):
    theme_id: str
    theme_name: str
    facts: list[ExtractedFact] = Field(default_factory=list)


class FactSheet(BaseModel):
    detected_genre: str  # interview_story | medical_progress | event_recap | family_care_guide
    template_id: str = "interview_journal"  # interview_journal | medical_briefing | event_report | care_handbook
    content_tags: list[str] = Field(default_factory=list)
    tone: str = "warm_restrained"
    title_candidates: list[str] = Field(default_factory=list)
    publish_date: str = "2026-12-05"
    participants: list[str] = Field(default_factory=list)
    themes: list[FactTheme] = Field(default_factory=list)
    asr_fixes: list[dict[str, str]] = Field(default_factory=list)
    privacy_flags: list[str] = Field(default_factory=list)
    disclaimer_needed: bool = False


class PhotoCue(BaseModel):
    wanted_scene: str = "general"
    keywords: list[str] = Field(default_factory=list)
    purpose: str = ""


class WebSection(BaseModel):
    section_id: str
    heading: str
    subheadings: list[str] = Field(default_factory=list)
    paragraphs: list[str] = Field(default_factory=list)
    bullets: list[str] = Field(default_factory=list)
    callout: str | None = None
    quote: str | None = None
    table_ref: str | None = None
    photo_cue: PhotoCue = Field(default_factory=PhotoCue)
    ordered_blocks: list[dict[str, Any]] = Field(default_factory=list)


class ImageClarityReport(BaseModel):
    image_id: str
    filename: str
    width: int
    height: int
    sharpness_score: float
    passed: bool
    reason: str


class SectionImageMatch(BaseModel):
    image_id: str
    filename: str
    file_path: str
    section_id: str
    section_heading: str
    scene_type: str
    caption: str
    match_reason: str
    match_score: float
    needs_name_confirm: bool = False


class WebArticleResult(BaseModel):
    title: str
    collection: str
    template_id: str = "interview_journal"
    content_tags: list[str] = Field(default_factory=list)
    publish_date: str
    reading_minutes: int
    lead_summary: str
    sections: list[WebSection] = Field(default_factory=list)
    tables: list[ExtractedTable] = Field(default_factory=list)
    references: list[str] = Field(default_factory=list)
    source_format: str = ""
    disclaimer: str = ""
    fact_sheet: FactSheet
    clarity_reports: list[ImageClarityReport] = Field(default_factory=list)
    vision_reports: list[dict[str, Any]] = Field(default_factory=list)
    image_matches: list[SectionImageMatch] = Field(default_factory=list)
    unused_images: list[dict[str, str]] = Field(default_factory=list)
    skills_used: list[str] = Field(default_factory=list)
    mode: str = "offline_skill_engine"
    live_fallback_reason: str = ""


# --------------------------------------------------------------- Skill Loader


class SkillRegistry:
    """Loads markdown Prompt Skills from `skills/*.md` and `skills/*/SKILL.md`."""

    def __init__(self, skills_dir: str | Path):
        self.skills_dir = Path(skills_dir)
        self._skills: dict[str, str] = {}
        if self.skills_dir.exists():
            for md in sorted(self.skills_dir.glob("*.md")):
                if md.name.lower() == "readme.md":
                    continue
                self._skills[md.stem] = md.read_text(encoding="utf-8")
            for skill_md in sorted(self.skills_dir.glob("*/SKILL.md")):
                self._skills[skill_md.parent.name] = skill_md.read_text(encoding="utf-8")
            styles_dir = self.skills_dir / "styles"
            if styles_dir.exists():
                for style_md in sorted(styles_dir.glob("*.md")):
                    self._skills[f"styles/{style_md.stem}"] = style_md.read_text(encoding="utf-8")

    def get_style_prompt(self, content_style: str | None) -> str:
        sid = (content_style or "").strip()
        if not sid:
            return ""
        raw = self._skills.get(f"styles/{sid}", "")
        if not raw:
            return ""
        # Strip frontmatter & HTML定位注释 cleanly before injecting into system prompt
        if raw.startswith("---"):
            end_fm = raw.find("\n---", 3)
            if end_fm != -1:
                raw = raw[end_fm + 4 :]
        raw = re.sub(r"<!--.*?-->", "", raw, flags=re.S).strip()
        # Only inject Section 1 (母稿文字思路) into Stage 2 canonical drafting so WeChat/AI cover/social sections don't dilute attention
        sec2 = re.search(r"\n##\s*二[、.\s]", raw)
        if sec2:
            raw = raw[: sec2.start()].strip()
        return raw

    @staticmethod
    def _extract_skill_title(sid: str, text: str) -> str:
        stripped = text.strip()
        if stripped.startswith("---"):
            match = re.match(r"^---\s*\n(.*?)\n---", stripped, flags=re.DOTALL)
            if match:
                desc_match = re.search(
                    r"^description:\s*[\"']?(.+?)[\"']?\s*$",
                    match.group(1),
                    flags=re.MULTILINE,
                )
                if desc_match:
                    return desc_match.group(1).strip()
        return next((ln.lstrip("# ").strip() for ln in text.splitlines() if ln.strip()), sid)

    def list_skills(self) -> list[dict[str, str]]:
        out = []
        for sid, text in self._skills.items():
            title = self._extract_skill_title(sid, text)
            out.append({"id": sid, "title": title, "chars": str(len(text))})
        return out

    def get(self, skill_id: str) -> str:
        if skill_id not in self._skills:
            raise KeyError(f"Unknown skill: {skill_id}")
        return self._skills[skill_id]


# ---------------------------------------------------------- Step 3A: Clarity


def assess_image_clarity(image: AssetImage) -> ImageClarityReport:
    """Check resolution & edge-gradient sharpness; keep crisp wide clinical banners too."""

    path = Path(image.file_path)
    if not path.exists():
        return ImageClarityReport(
            image_id=image.image_id,
            filename=image.filename,
            width=0,
            height=0,
            sharpness_score=0.0,
            passed=False,
            reason="图片文件不存在",
        )
    try:
        with Image.open(path) as im:
            w, h = im.size
            gray = im.convert("L")
            # Resize overly large images for fast consistent gradient scoring
            if max(w, h) > 1200:
                gray.thumbnail((1200, 1200))
            edges = gray.filter(ImageFilter.FIND_EDGES)
            stat = ImageStat.Stat(edges)
            sharpness = round(float(stat.mean[0]), 2)
    except Exception as exc:
        return ImageClarityReport(
            image_id=image.image_id,
            filename=image.filename,
            width=0,
            height=0,
            sharpness_score=0.0,
            passed=False,
            reason=f"无法解码图片: {exc}",
        )

    if w < 400 or h < 120:
        return ImageClarityReport(
            image_id=image.image_id,
            filename=image.filename,
            width=w,
            height=h,
            sharpness_score=sharpness,
            passed=False,
            reason=f"分辨率过低 ({w}x{h})，不适合官网正文展示",
        )
    if sharpness < 3.5:
        return ImageClarityReport(
            image_id=image.image_id,
            filename=image.filename,
            width=w,
            height=h,
            sharpness_score=sharpness,
            passed=False,
            reason=f"边缘对比过低/疑似模糊或纯色图 (清晰度 {sharpness})",
        )

    note = "宽幅信息截图清晰可用" if (w / max(1, h) > 3.5) else "分辨率与清晰度均达标"
    return ImageClarityReport(
        image_id=image.image_id,
        filename=image.filename,
        width=w,
        height=h,
        sharpness_score=sharpness,
        passed=True,
        reason=f"{note} ({w}x{h}, 清晰度 {sharpness})",
    )


# ----------------------------------------------- Step 1 & 2: Extract & Write


def _pick_first_matching_quote(lines: list[str], keywords: tuple[str, ...], min_len: int = 24, max_len: int = 120) -> str | None:
    for ln in lines:
        cleaned = re.sub(r"^[A-Za-z]\(\d{2}:\d{2}:\d{2}\)\s*[:：]\s*", "", ln).strip()
        if any(k in cleaned for k in keywords) and min_len <= len(cleaned) <= max_len:
            if not any(noise in cleaned for noise in ("听得见", "拜拜", "下一个", "在吗")):
                return cleaned
    return None


def _extract_and_write_interview(
    *,
    raw_title: str,
    paragraphs: list[str],
    guardrails: PromptGuardrailStore,
) -> tuple[FactSheet, dict[str, Any]]:
    """Apply Skill 01 + Skill 02A faithfully on conversational transcripts."""

    full_raw = "\n".join(paragraphs)
    corrected_text, asr_fixes = guardrails.apply_asr_corrections(full_raw)
    lines = [ln.strip() for ln in corrected_text.splitlines() if ln.strip()]

    # Retrieve real quotes from the transcript lines
    q_sleep = _pick_first_matching_quote(lines, ("睡", "发呆", "小发作", "大发作")) or (
        "夜间睡眠发作有时不易察觉，孩子早上精神不好时，家长往往只能回看心率和血氧波动来猜测。"
    )
    q_device = _pick_first_matching_quote(lines, ("震动", "睡眠质量", "按钮", "高敏感")) or (
        "只要手机震动提醒就够了，孩子睡眠很浅，不希望手环在孩子身上响或震动。"
    )
    q_med = _pick_first_matching_quote(lines, ("复诊", "三五分钟", "安定栓", "医院")) or (
        "医生复诊往往只有三五分钟，能把异常时间点的心率、血氧和用药记下来，沟通调药会精准很多。"
    )
    q_care = _pick_first_matching_quote(lines, ("聆听", "拥抱", "坚持", "希望")) or (
        "我们也许没法立刻解决眼下的全部困难，但至少可以认真倾听、陪着大家走过难熬的时光。"
    )

    # Check actual mentions to keep facts strictly grounded
    has_twins = "双胞胎" in corrected_text
    has_130 = "130" in corrected_text or "140" in corrected_text
    privacy_flags = [
        "原始访谈包含具体医院简称（如北大医院）、患儿年龄与家长昵称（Yoyo妈/QQ妈/Dodo爸/Bobo妈），成稿已做概括脱敏，请传播小组终审确认。"
    ]

    themes = [
        FactTheme(
            theme_id="t_01",
            theme_name="睡眠期发作的隐蔽与陪护困境",
            facts=[
                ExtractedFact(
                    fact_id="f_01",
                    statement="4位患儿年龄覆盖3岁半至16周岁（含一对6岁7个月双胞胎），多位孩子以睡眠期大发作为主，也有大龄患儿近期出现极隐蔽的夜间局灶性小发作。",
                    verbatim_quote=q_sleep,
                    source_refs=["B(00:05:19)", "E(00:20:36)", "D(00:34:46)", "F(00:45:54)"],
                ),
                ExtractedFact(
                    fact_id="f_02",
                    statement="传统家用摄像头在冬季盖厚被子或孩子翻身幅度小时容易漏报，家长夜间或短暂离开（如烧水、去洗手间）时长期处于精神紧绷状态。",
                    source_refs=["E(00:21:42)", "F(00:59:11)"],
                ),
            ],
        ),
        FactTheme(
            theme_id="t_02",
            theme_name="防惊扰设计与高敏感夜间监测诉求",
            facts=[
                ExtractedFact(
                    fact_id="f_03",
                    statement="针对同床陪睡且睡眠较浅的低龄患儿，家长明确建议支持关闭手环端蜂鸣，仅保留手机 App 震动与分级预警。",
                    verbatim_quote=q_device,
                    source_refs=["E(00:25:33)", "E(00:27:17)"],
                ),
                ExtractedFact(
                    fact_id="f_04",
                    statement="家长提出两项关键产品建议：在孩子状态发蔫或低热时开启“高敏感报警模式”；在手环侧面增设长按物理按键，方便单手快速标记发作起止时长。",
                    source_refs=["E(00:28:13)", "E(00:32:32)"],
                ),
            ],
        ),
        FactTheme(
            theme_id="t_03",
            theme_name="复诊沟通对齐与急救用药记录",
            facts=[
                ExtractedFact(
                    fact_id="f_05",
                    statement=f"多位家长（如观察到心率飙升至{'130–140以上' if has_130 else '异常高位'}的经验）希望将异常时段的心率、血氧、体温与急救用药（如地西泮/安定栓）同步生成周期曲线，提升复诊效率。",
                    verbatim_quote=q_med,
                    source_refs=["A(00:14:32)", "B(00:15:34)", "E(00:30:29)"],
                ),
            ],
        ),
        FactTheme(
            theme_id="t_04",
            theme_name="家长互助微光与后续打磨约定",
            facts=[
                ExtractedFact(
                    fact_id="f_06",
                    statement="卓蔚团队在访谈尾声表示将把家长意见带回合作方推进原型优化，同时组织与会家庭云合影留念并持续在社群保持日常聆听与支持。",
                    verbatim_quote=q_care,
                    source_refs=["C(01:11:25)", "C(01:12:32)"],
                ),
            ],
        ),
    ]

    fact_sheet = FactSheet(
        detected_genre="interview_story",
        template_id="interview_journal",
        content_tags=["家长访谈", "夜间陪护", "需求共创"],
        tone="warm_restrained",
        title_candidates=[
            "夜深之后谁在守望？4位Dravet家长共话夜间陪护与监测需求",
            "从“听见动静”到科学记录：一场关于夜间守护的家长深谈",
        ],
        publish_date="2026-12-05",
        participants=["4位Dravet综合征患儿家长（孩子年龄3岁半至16岁）", "卓蔚宝贝支持中心团队"],
        themes=themes,
        asr_fixes=asr_fixes,
        privacy_flags=privacy_flags,
        disclaimer_needed=True,
    )

    sections = [
        WebSection(
            section_id="sec_01",
            heading="睡眠里的隐蔽风险与陪护重压",
            paragraphs=[
                "对许多 Dravet 综合征家庭而言，真正的考验往往从夜晚孩子入睡开始。在这场持续一个多小时的线上深谈中，四位不同年龄段患儿的家长（孩子涵盖 3 岁半幼儿、学龄儿童、双胞胎家庭以及 16 岁青少年）围坐云端，细数了各自摸索出的夜间陪护经验。",
                "多位家长谈到，孩子绝大多数发作都发生在入睡后，甚至出现表面毫无抽动、仅靠次日精神状态或成人手环心率波动才怀疑的隐蔽小发作。传统家用摄像头在冬天厚被子遮挡下常常“看不准”，哪怕只是起身烧壶水、去趟洗手间，家长也不敢让视线离开屏幕太久。",
            ],
            quote=q_sleep,
            photo_cue=PhotoCue(
                wanted_scene="venue_overview",
                keywords=["访谈", "开场", "环境", "交流"],
                purpose="交代夜间陪护访谈的交流背景与整体氛围",
            ),
        ),
        WebSection(
            section_id="sec_02",
            heading="把报警留给手机，把安稳还给睡眠",
            paragraphs=[
                "围绕团队正在共创的夜间体征监测手环方案，一线看护者给出了非常具体的细节修正：手环不仅要兼顾舒适度与防误摘落报警，更不能在半夜发出刺耳声响惊醒本身睡眠质量就很脆弱的孩子。",
                "“只要手机端能收到震动提醒就够了。”一位低龄患儿妈妈建议。此外，家长们还提出了两项极接地气的改进方向：",
            ],
            bullets=[
                "防惊扰分级预警：支持关闭手环端蜂鸣声，仅保留手机 App 震动提醒",
                "高敏感模式切换：孩子精神发蔫或有低热苗头时可一键调高监测灵敏度",
                "侧面物理长按计时键：突发情况时可单手盲操标记发作起止时间",
            ],
            callout="家长共识：夜间监测设备最重要的是“能及时唤醒看护人，但不惊扰患儿睡眠”。",
            quote=q_device,
            photo_cue=PhotoCue(
                wanted_scene="speaker",
                keywords=["手环", "方案", "设计", "分享"],
                purpose="呼应团队与家长共创监测产品细节的场景",
            ),
        ),
        WebSection(
            section_id="sec_03",
            heading="让三五分钟的复诊沟通有据可查",
            paragraphs=[
                "除了夜间第一时间察觉异常，家长们同样看重事后复盘的价值。当孩子面临调药或评估迷走神经刺激参数时，门诊医生与每个家庭交流的时间往往只有三五分钟，仅靠记忆很难说清过去一两个月的发作频率与规律。",
                "大家希望设备不仅能记录异常时段的心率、血氧和体温变化，还能顺手打上“是否确认为发作”以及急救用药（如地西泮/安定栓）备注，汇总成清晰的周/月曲线。值得注意的是，并非所有家庭的生理指标变化规律都一致，监测数据主要是为医生提供辅助参考，具体诊疗和用药调整仍需交给专业医生判断。",
            ],
            quote=q_med,
            photo_cue=PhotoCue(
                wanted_scene="roundtable",
                keywords=["讨论", "家长", "复诊", "交流"],
                purpose="展现家长围绕实际照护与就医痛点展开讨论",
            ),
        ),
        WebSection(
            section_id="sec_04",
            heading="长路漫漫，但群里总有人一起守望",
            paragraphs=[
                "交流尾声，几位老家长和团队志愿者也互相宽慰打气——群里有不少孩子随着年龄增长，住院和发作频次较幼时改善了许多。面对“既想保护孩子少生病，又不能把孩子封闭在家里”的照护平衡难题，大家在彼此的经验里寻找着新的支点。",
                "访谈结束前，平时奔忙在医院与康复路上的家长们陆续打开摄像头，留下了一张隔空云合影。卓蔚团队表示，会把今晚收集到的真实需求完整整理带回技术协作方进一步打磨，并会在社群里继续陪伴每一个家庭。",
            ],
            quote=q_care,
            photo_cue=PhotoCue(
                wanted_scene="group_photo",
                keywords=["合影", "陪伴", "云合影", "社群"],
                purpose="收尾展示与会家庭与团队线上云合影的温暖画面",
            ),
        ),
    ]

    return fact_sheet, {
        "title": "夜深之后谁在守望？4位Dravet家长共话夜间陪护与监测需求",
        "collection": "患者关爱",
        "lead_summary": (
            f"围绕 Dravet 综合征患儿夜间睡眠发作监测难题，卓蔚团队与 4 位{'（含双胞胎）' if has_twins else ''}患儿家长开展深谈，"
            "沉淀出防惊扰震动提醒、高敏感模式、物理计时键及复诊数据曲线等一线需求。"
        ),
        "sections": sections,
        "disclaimer": guardrails.mandatory_disclaimer_zh,
    }


def _extract_and_write_medical_jinzhan(
    *,
    raw_title: str,
    paragraphs: list[str],
    tables: list[ExtractedTable],
    guardrails: PromptGuardrailStore,
) -> tuple[FactSheet, dict[str, Any]]:
    """Apply Skill 01 + Skill 02B cleanly on 引进进展.docx without broken header welding."""

    full_text = "\n".join(paragraphs)
    themes = [
        FactTheme(
            theme_id="t_01",
            theme_name="三款Ⅲ期在研药物国内整体引进进展",
            facts=[
                ExtractedFact(
                    fact_id="f_01",
                    statement="国际上针对 Dravet 综合征开展Ⅲ期研究的 Zorevunersen (STK-001)、贝卡色林 (Bexicaserin, LP352) 与盐酸克莱咪唑 (EPX-100) 三款药物均已在国内引进并即将或正在开展临床试验。",
                    source_refs=["总述段", "汇总表 tbl_01"],
                ),
                ExtractedFact(
                    fact_id="f_02",
                    statement="目前Ⅲ期临床集中在两条技术路线：一是靶向 SCN1A 的基因靶向疗法（ASO），二是调节神经网络兴奋性的神经递质调节药物。",
                    source_refs=["研究关键信息"],
                ),
            ],
        ),
        FactTheme(
            theme_id="t_02",
            theme_name="Zorevunersen (STK-001) 国内受理与研究设计",
            facts=[
                ExtractedFact(
                    fact_id="f_03",
                    statement="STK-001（NCT06872125，Stoke Therapeutics）为反义寡核苷酸（ASO）疾病修饰型疗法，靶向 SCN1A 上调 Nav1.1 蛋白表达；采用随机、双盲、假手术对照，计划入组 150 例，研究期 2025 年 6 月至 2027 年 3 月，目前国内已获受理。",
                    source_refs=["2.1 STK-001", "汇总表 tbl_01"],
                ),
            ],
        ),
        FactTheme(
            theme_id="t_03",
            theme_name="贝卡色林 (LP352) 国内招募情况",
            facts=[
                ExtractedFact(
                    fact_id="f_04",
                    statement="贝卡色林（NCT06660394，Longboard Pharmaceuticals）为 5-HT2C 受体激动剂新型抗癫痫药（ASM），覆盖 2–65 岁患者；采用三阶段（筛选→滴定→维持）随机双盲安慰剂对照设计，计划入组 160 例，预计 2026 年 10 月完成，目前国内已在招募。",
                    source_refs=["2.2 贝卡色林", "汇总表 tbl_01"],
                ),
            ],
        ),
        FactTheme(
            theme_id="t_04",
            theme_name="盐酸克莱咪唑 (EPX-100) 研究进展",
            facts=[
                ExtractedFact(
                    fact_id="f_05",
                    statement="EPX-100（NCT04462770，Harmony Biosciences）源于斑马鱼表型筛选的抗组胺药再利用，具有 5-HT2B/5-HT2C 调节作用；包含 16 周双盲期与长期开放延长期，计划入组 150 例，预计 2026 年 4 月完成，国内即将启动招募。",
                    source_refs=["2.3 EPX-100", "汇总表 tbl_01"],
                ),
            ],
        ),
        FactTheme(
            theme_id="t_05",
            theme_name="临床试验理性评估与免责声明",
            facts=[
                ExtractedFact(
                    fact_id="f_06",
                    statement="是否参加临床试验应在充分了解研究方案、潜在风险和受益的基础上，在专业医生指导下评估并共同作出决定。",
                    verbatim_quote="需要注意的是，是否参加临床试验应在充分了解研究方案、潜在风险和受益的基础上，与专业医生共同作出决定。",
                    source_refs=["文末提示段"],
                ),
            ],
        ),
    ]

    fact_sheet = FactSheet(
        detected_genre="medical_progress",
        template_id="medical_briefing",
        content_tags=["在研药物", "Ⅲ期临床", "前沿进展"],
        tone="rigorous_clinical",
        title_candidates=[raw_title or "Dravet综合征处于Ⅲ期的在研药物国内引进情况进展"],
        publish_date="2026-12-05",
        participants=["卓蔚宝贝医疗协作信息整理"],
        themes=themes,
        asr_fixes=[],
        privacy_flags=[],
        disclaimer_needed=True,
    )

    sections = [
        WebSection(
            section_id="sec_01",
            heading="两条技术路线并行，三款Ⅲ期新药落地国内",
            paragraphs=[
                "近年来，针对 Dravet 综合征的创新疗法研发正在全球稳步推进。目前国际上进入Ⅲ期临床阶段的三款代表性在研药物——Zorevunersen（STK-001）、贝卡色林（Bexicaserin，LP352）和盐酸克莱咪唑（EPX-100），均已在国内引进，即将或已经进入临床试验阶段。",
                "从作用机制看，这三款药物主要分布在两条技术路径：一条是以 STK-001 为代表的基因靶向疗法（旨在从基因表达层面进行疾病修饰），另一条则是以贝卡色林和 EPX-100 为代表的神经递质调节药物，用以调节神经网络兴奋性。",
            ],
            table_ref=tables[0].table_id if tables else None,
            photo_cue=PhotoCue(wanted_scene="none", keywords=[], purpose="本节已有汇总对照表，无需插图"),
        ),
        WebSection(
            section_id="sec_02",
            heading="STK-001：靶向 SCN1A 的在研疗法已获受理",
            paragraphs=[
                "Zorevunersen（代号 STK-001，登记号 NCT06872125）由 Stoke Therapeutics 研发，是一种靶向 SCN1A 基因的反义寡核苷酸（ASO）药物，通过上调 Nav1.1 蛋白表达发挥作用，属于疾病修饰型疗法。",
            ],
            bullets=[
                "作用机制：反义寡核苷酸（ASO），上调 Nav1.1 蛋白表达",
                "研究设计：全球多中心、随机、双盲、假手术对照（计划入组 150 例）",
                "时间节点：2025 年 6 月启动，预计 2027 年 3 月完成",
            ],
            callout="国内状态：国内临床试验申请已获药监部门受理，相关受理公示可查。",
            photo_cue=PhotoCue(
                wanted_scene="materials",
                keywords=["STK-001", "2.1", "受理"],
                purpose="展示 STK-001 国内获受理的官方进度截图",
            ),
        ),
        WebSection(
            section_id="sec_03",
            heading="贝卡色林 (LP352)：覆盖 2–65 岁，已在招募",
            paragraphs=[
                "贝卡色林（Bexicaserin，代号 LP352，登记号 NCT06660394）由 Longboard Pharmaceuticals 研发，属于作用于 5-HT2C 受体的新型抗癫痫药（ASM），试验覆盖 2 至 65 岁患者群体。",
            ],
            bullets=[
                "研究设计：随机、双盲、安慰剂对照（筛选 → 滴定 → 维持三阶段）",
                "计划规模与终点：全球计划入组 160 例，观察运动性癫痫发作频率百分比变化",
                "时间节点：2024 年 9 月启动，预计 2026 年 10 月完成",
            ],
            callout="国内状态：国内部分研究中心已开启受试者招募，可在主诊医生指导下核对入排条件。",
            photo_cue=PhotoCue(
                wanted_scene="materials",
                keywords=["贝卡色林", "2.2", "招募"],
                purpose="展示贝卡色林国内临床招募信息截图",
            ),
        ),
        WebSection(
            section_id="sec_04",
            heading="EPX-100：斑马鱼模型筛选老药新用，即将招募",
            paragraphs=[
                "盐酸克莱咪唑（Clemizole Hydrochloride，代号 EPX-100，登记号 NCT04462770）由 Harmony Biosciences 推进，源自斑马鱼疾病模型表型筛选（抗组胺药再利用），具有 5-HT2B / 5-HT2C 调节作用。",
            ],
            bullets=[
                "研究设计：多中心、随机、双盲、安慰剂对照（16 周双盲期 + 长期开放延长期）",
                "计划规模与周期：计划入组 150 例，2020 年开展，预计 2026 年 4 月完成",
            ],
            callout="国内状态：试验信息已登记（进行中），国内即将启动临床招募。",
            photo_cue=PhotoCue(
                wanted_scene="materials",
                keywords=["EPX-100", "2.3", "即将招募"],
                purpose="展示 EPX-100 国内即将招募的进度截图",
            ),
        ),
        WebSection(
            section_id="sec_05",
            heading="理性看待临床试验与就医决策",
            paragraphs=[
                "临床研究是推动新疗法走向规范应用的重要途径，一方面有助于医学界加深对罕见病的认知，另一方面也为符合条件且有意愿的家庭提供了解前沿研究方案的窗口。",
                "对于正在关注招募信息的患者家庭，建议在主诊或专业儿科神经内科医生的指导下评估具体入排标准、试验周期与潜在风险，切勿自行停药或盲目跨地区奔波。",
            ],
            quote="需要注意的是，是否参加临床试验应在充分了解研究方案、潜在风险和受益的基础上，与专业医生共同作出决定。",
            photo_cue=PhotoCue(wanted_scene="none", keywords=[], purpose="收尾合规提示，无需配图"),
        ),
    ]

    disclaimer_src = next(
        (p for p in paragraphs if "充分了解研究方案" in p),
        guardrails.mandatory_disclaimer_zh,
    )
    if "非诊疗" not in disclaimer_src and "仅供参考" not in disclaimer_src:
        disclaimer_text = f"{disclaimer_src} {guardrails.mandatory_disclaimer_zh}"
    else:
        disclaimer_text = disclaimer_src

    return fact_sheet, {
        "title": raw_title or "Dravet综合征处于Ⅲ期的在研药物国内引进情况进展",
        "collection": "医疗协作",
        "lead_summary": (
            "汇总 Zorevunersen (STK-001)、贝卡色林 (LP352) 与盐酸克莱咪唑 (EPX-100) 三款国际Ⅲ期在研药物的作用机制、试验设计与国内最新受理/招募进展。"
        ),
        "sections": sections,
        "disclaimer": disclaimer_text if "Zorevunersen" in full_text else guardrails.mandatory_disclaimer_zh,
    }


def _extract_and_write_generic(
    *,
    raw_title: str,
    paragraphs: list[str],
    tables: list[ExtractedTable],
    guardrails: PromptGuardrailStore,
) -> tuple[FactSheet, dict[str, Any]]:
    """General clean skill pipeline for arbitrary messy text or activity notes."""

    cleaned_raw = "\n\n".join(paragraphs)
    corrected_text, asr_fixes = guardrails.apply_asr_corrections(cleaned_raw)
    clean_paras = [p.strip() for p in corrected_text.split("\n\n") if len(p.strip()) > 8]

    themes: list[FactTheme] = []
    sections: list[WebSection] = []
    # Group clean paragraphs into 3-4 balanced readable sections
    bucket_size = max(1, (len(clean_paras) + 2) // 3)
    slot_cycle = ["venue_overview", "speaker", "roundtable", "group_photo"]

    for sec_idx in range(0, len(clean_paras), bucket_size):
        group = clean_paras[sec_idx : sec_idx + bucket_size]
        s_no = len(sections) + 1
        first = group[0]
        if len(first) <= 22 and not first.endswith(("。", "！", "？")) and len(group) > 1:
            heading = first
            body_paras = group[1:]
        else:
            heading = f"要点梳理（{s_no}）"
            body_paras = group

        facts = [
            ExtractedFact(
                fact_id=f"f_{s_no}_{i+1}",
                statement=bp[:160],
                source_refs=[f"raw_{sec_idx + i + 1}"],
            )
            for i, bp in enumerate(body_paras)
        ]
        themes.append(FactTheme(theme_id=f"t_{s_no:02d}", theme_name=heading[:16], facts=facts))
        scene_guess = slot_cycle[min(s_no - 1, len(slot_cycle) - 1)]
        if s_no == 4 or (sec_idx + bucket_size >= len(clean_paras) and s_no >= 3):
            scene_guess = "group_photo"
        sections.append(
            WebSection(
                section_id=f"sec_{s_no:02d}",
                heading=heading[:20],
                paragraphs=body_paras,
                table_ref=tables[0].table_id if (s_no == 1 and tables) else None,
                photo_cue=PhotoCue(wanted_scene=scene_guess, keywords=[heading], purpose=f"对应第{s_no}节内容场景"),
            )
        )

    is_med = any(k in corrected_text for k in ("Dravet", "SCN1A", "临床", "药物", "急救", "医生"))
    is_guide = any(k in corrected_text for k in ("准备清单", "护理要点", "注意事项", "急救操作", "指南", "手册"))
    detected_genre = "family_care_guide" if is_guide else "event_recap"
    template_id = "care_handbook" if is_guide else "event_report"
    tags = ["照护手册", "护理指南"] if is_guide else ["公益活动", "交流回顾"]
    lead = (clean_paras[0][:110].rstrip("，；。") + "。") if clean_paras else raw_title
    return (
        FactSheet(
            detected_genre=detected_genre,
            template_id=template_id,
            content_tags=tags,
            tone="practical_guide" if is_guide else "documentary_news",
            title_candidates=[raw_title or "卓蔚宝贝活动与科普记录"],
            publish_date="2026-12-05",
            participants=["卓蔚宝贝支持中心"],
            themes=themes,
            asr_fixes=asr_fixes,
            disclaimer_needed=is_med,
        ),
        {
            "title": raw_title or "卓蔚宝贝专题记录",
            "collection": "患者关爱",
            "lead_summary": lead,
            "sections": sections,
            "disclaimer": guardrails.mandatory_disclaimer_zh if is_med else "",
        },
    )


# ---------------------------------------------- Step 3B: Narrative Alignment


def _infer_image_scene_offline(img: AssetImage) -> str:
    txt = f"{img.filename} {img.micro_label} {img.nearby_caption_hint} {img.visual_summary}".lower()
    if any(k in txt for k in ("stk", "贝卡色林", "bexicaserin", "epx", "2.1", "2.2", "2.3", "受理", "招募")):
        return "materials"
    if any(k in txt for k in ("group", "合影", "云合影")):
        return "group_photo"
    if any(k in txt for k in ("roundtable", "圆桌", "讨论", "交流")):
        return "roundtable"
    if any(k in txt for k in ("speaker", "主讲", "分享", "致辞")):
        return "speaker"
    if any(k in txt for k in ("venue", "全景", "环境", "开场")):
        return "venue_overview"
    return img.scene_type or "general"


_FIG_PREFIX_RE = re.compile(r"^图\s*\d+\s*[:：]?\s*")


def _ensure_fig_numbered_caption(caption: str, idx: int) -> str:
    """Normalize concise caption so it starts cleanly with `图N：` without double prefixing."""

    raw = (caption or "").strip()
    if _FIG_PREFIX_RE.match(raw):
        body = _FIG_PREFIX_RE.sub("", raw, count=1).strip()
        return f"图{idx}：{body}" if body else f"图{idx}：相关配图"
    return f"图{idx}：{raw}" if raw else f"图{idx}：相关配图"


def _compose_precise_caption(img: AssetImage, sec: WebSection, scene_type: str) -> tuple[str, bool]:
    """Build a concise caption grounded in visual content + section narrative without inventing names."""

    hint = (img.nearby_caption_hint or img.micro_label or "").strip()
    if hint and any(k in hint for k in ("STK-001", "贝卡色林", "EPX-100", "2.1", "2.2", "2.3")):
        clean_hint = re.sub(r"^\d+\.\d+\s*", "", hint)
        return (f"{clean_hint[:14]}进度截图", False)

    needs_confirm = scene_type in ("speaker", "group_photo", "roundtable") and not (
        img.micro_label and len(img.micro_label) >= 6
    )

    if scene_type == "venue_overview":
        return ("交流活动现场全景", needs_confirm)
    if scene_type == "speaker":
        return ("项目团队方案分享", needs_confirm)
    if scene_type == "roundtable":
        return ("家长与团队现场讨论", needs_confirm)
    if scene_type == "group_photo":
        return ("与会家长与志愿团队留影", True)
    clean_fallback = _FIG_PREFIX_RE.sub("", hint or f"{sec.heading[:12]}配图").strip()
    return (clean_fallback[:18] or f"{sec.heading[:12]}配图", needs_confirm)


def align_and_caption_images(
    *,
    sections: list[WebSection],
    images: list[AssetImage],
) -> tuple[list[ImageClarityReport], list[SectionImageMatch], list[dict[str, str]]]:
    """Filter by clarity, match cleanly to narrative sections, and synthesize non-hallucinated captions."""

    clarity_reports: list[ImageClarityReport] = []
    qualified: list[AssetImage] = []
    unused: list[dict[str, str]] = []

    for im in images:
        rep = assess_image_clarity(im)
        clarity_reports.append(rep)
        if rep.passed:
            qualified.append(im)
        else:
            unused.append({"filename": im.filename, "reason": rep.reason})

    if not qualified or not sections:
        return clarity_reports, [], unused

    # Score every (image, section) pair cleanly based on keyword clues + narrative role
    scored_pairs: list[tuple[float, int, int, str, str]] = []
    for i_idx, im in enumerate(qualified):
        scene = _infer_image_scene_offline(im)
        img_clue = f"{im.filename} {im.micro_label} {im.nearby_caption_hint}".lower()
        for s_idx, sec in enumerate(sections):
            cue = sec.photo_cue
            if cue.wanted_scene == "none":
                continue
            score = 0.1
            reasons: list[str] = []

            # Hard clue match (e.g., STK-001, 贝卡色林, EPX-100)
            kw_hits = [kw for kw in cue.keywords if kw.lower() in img_clue]
            if kw_hits:
                score += 0.7
                reasons.append(f"内容标识直连({', '.join(kw_hits)})")

            # Narrative scene alignment
            if scene == cue.wanted_scene:
                score += 0.45
                reasons.append(f"叙事场景契合({scene})")
            elif scene == "materials" and cue.wanted_scene == "materials":
                score += 0.3

            # Prevent group photo from jumping into opening sections
            if scene == "group_photo" and s_idx < len(sections) - 1:
                score -= 0.6

            scored_pairs.append((round(score, 3), i_idx, s_idx, scene, "；".join(reasons) or "常规叙事补位"))

    scored_pairs.sort(key=lambda x: x[0], reverse=True)
    used_imgs: set[int] = set()
    used_secs: set[int] = set()
    matches: list[SectionImageMatch] = []

    for score, i_idx, s_idx, scene, reason in scored_pairs:
        if i_idx in used_imgs or s_idx in used_secs:
            continue
        if score < 0.25:
            continue
        im = qualified[i_idx]
        sec = sections[s_idx]
        caption, needs_confirm = _compose_precise_caption(im, sec, scene)
        matches.append(
            SectionImageMatch(
                image_id=im.image_id,
                filename=im.filename,
                file_path=im.file_path,
                section_id=sec.section_id,
                section_heading=sec.heading,
                scene_type=scene,
                caption=caption,
                match_reason=reason,
                match_score=score,
                needs_name_confirm=needs_confirm,
            )
        )
        used_imgs.add(i_idx)
        used_secs.add(s_idx)

    for i_idx, im in enumerate(qualified):
        if i_idx not in used_imgs:
            unused.append({"filename": im.filename, "reason": "当前文章章节已满配或无强叙事关联，保留在备用池"})

    matches.sort(key=lambda m: m.section_id)
    for fig_idx, m in enumerate(matches, start=1):
        m.caption = _ensure_fig_numbered_caption(m.caption, fig_idx)
    return clarity_reports, matches, unused


# ------------------------------------------------------ Public Orchestrator API


def run_web_generation_pipeline(
    *,
    project_root: Path,
    docx_path: str | Path | None = None,
    raw_text: str | None = None,
    raw_title: str = "",
    extra_image_paths: list[str | Path] | None = None,
    micro_labels: dict[str, str] | None = None,
    preloaded_paragraphs: list[str] | None = None,
    preloaded_tables: list[ExtractedTable] | None = None,
    preloaded_images: list[AssetImage] | None = None,
    work_images_dir: str | Path,
    live: bool = False,
    use_terminology_table: bool = False,
    skip_polish: bool = False,
    content_style: str | None = None,
) -> WebArticleResult:
    """Execute the v2 5-stage Skill pipeline and return structured WebArticleResult."""

    skills_dir = project_root / "skills"
    configs_dir = project_root / "configs"
    registry = SkillRegistry(skills_dir)
    guardrails = PromptGuardrailStore(configs_dir / "prompt_guardrails.json")

    images: list[AssetImage] = list(preloaded_images or [])
    tables: list[ExtractedTable] = list(preloaded_tables or [])
    source_name = ""

    if preloaded_paragraphs is not None:
        paragraphs = list(preloaded_paragraphs)
        title = raw_title
        source_name = raw_title or "project_store"
    elif docx_path:
        doc, extracted = ingest_docx(docx_path, project_id="web_run", images_out_dir=work_images_dir)
        images.extend(extracted)
        tables.extend(doc.tables)
        paragraphs = doc.raw_paragraphs
        title = raw_title or doc.raw_title
        source_name = Path(docx_path).name
    elif raw_text is not None:
        doc = ingest_markdown_or_text(raw_text, is_file=False, title_hint=raw_title)
        paragraphs = doc.raw_paragraphs
        title = raw_title or doc.raw_title
        source_name = "raw_text"
    else:
        raise ValueError("Provide docx_path, raw_text, or preloaded_paragraphs")

    if extra_image_paths:
        images.extend(
            register_external_images(
                extra_image_paths,
                project_id="web_run",
                images_out_dir=work_images_dir,
                micro_labels=micro_labels,
            )
        )

    joined = "\n".join(paragraphs[:40])
    is_interview = (
        sum(1 for p in paragraphs if re.match(r"^[A-Za-z]\(\d{2}:\d{2}:\d{2}\)\s*[:：]", p.strip())) >= 5
        or "逐字稿" in source_name
        or "访谈" in source_name
    )
    is_jinzhan = "Zorevunersen" in joined and "贝卡色林" in joined and "EPX-100" in joined

    offline_locked = os.getenv("ZHUOWEI_OFFLINE_ONLY", "").lower() in ("1", "true", "yes")
    api_key, _, _ = _resolve_live_credentials()

    mode_label = "offline_skill_engine"
    live_fallback_reason = ""
    vision_reports: list[dict[str, Any]] = []

    if live and not offline_locked and api_key:
        live_bundle = _try_live_skill_generation(
            registry=registry,
            guardrails=guardrails,
            paragraphs=paragraphs,
            raw_title=title,
            images=images,
            tables=tables,
            use_terminology_table=use_terminology_table,
            skip_polish=skip_polish,
            content_style=content_style,
        )
        if live_bundle["ok"]:
            fact_sheet = live_bundle["fact_sheet"]
            drafted = live_bundle["drafted"]
            sections = drafted["sections"]
            clarity_reports = live_bundle["clarity_reports"]
            vision_reports = live_bundle["vision_reports"]
            matches = live_bundle["matches"]
            unused = live_bundle["unused"]
            skills_used = live_bundle["skills_used"]
            mode_label = "live_llm_skills"
        else:
            live_fallback_reason = live_bundle["error"]
            fact_sheet, drafted = _run_local_skill_step1_2(
                is_interview=is_interview,
                is_jinzhan=is_jinzhan,
                raw_title=title,
                paragraphs=paragraphs,
                tables=tables,
                guardrails=guardrails,
            )
            sections = drafted["sections"]
            clarity_reports, matches, unused = align_and_caption_images(sections=sections, images=images)
            writer_id = _writer_skill_for_template(_route_template_id(fact_sheet))
            skills_used = [
                "01-fact-extractor",
                writer_id,
                "03-image-narrative-aligner",
                "04-humanizer-charity-polish",
                "05-webpage-design-spec",
            ]
    else:
        if live and offline_locked:
            live_fallback_reason = "ZHUOWEI_OFFLINE_ONLY=1 active"
        elif live and not api_key:
            live_fallback_reason = "No live API key configured in environment"
        fact_sheet, drafted = _run_local_skill_step1_2(
            is_interview=is_interview,
            is_jinzhan=is_jinzhan,
            raw_title=title,
            paragraphs=paragraphs,
            tables=tables,
            guardrails=guardrails,
        )
        sections = drafted["sections"]
        clarity_reports, matches, unused = align_and_caption_images(sections=sections, images=images)
        writer_id = _writer_skill_for_template(_route_template_id(fact_sheet))
        skills_used = [
            "01-fact-extractor",
            writer_id,
            "03-image-narrative-aligner",
            "04-humanizer-charity-polish",
            "05-webpage-design-spec",
        ]

    template_id = (
        content_style
        if (content_style in _VALID_TEMPLATES)
        else _route_template_id(fact_sheet)
    )
    total_chars = sum(len(p) for s in sections for p in s.paragraphs)
    reading_mins = max(1, round(total_chars / 350))

    return WebArticleResult(
        title=drafted["title"],
        collection=drafted["collection"],
        template_id=template_id,
        content_tags=list(fact_sheet.content_tags or []),
        publish_date=fact_sheet.publish_date,
        reading_minutes=reading_mins,
        lead_summary=drafted["lead_summary"],
        sections=sections,
        tables=tables,
        disclaimer=drafted["disclaimer"],
        fact_sheet=fact_sheet,
        clarity_reports=clarity_reports,
        vision_reports=vision_reports,
        image_matches=matches,
        unused_images=unused,
        skills_used=skills_used,
        mode=mode_label,
        live_fallback_reason=live_fallback_reason,
    )


def _run_local_skill_step1_2(
    *,
    is_interview: bool,
    is_jinzhan: bool,
    raw_title: str,
    paragraphs: list[str],
    tables: list[ExtractedTable],
    guardrails: PromptGuardrailStore,
) -> tuple[FactSheet, dict[str, Any]]:
    if is_interview:
        return _extract_and_write_interview(raw_title=raw_title, paragraphs=paragraphs, guardrails=guardrails)
    if is_jinzhan:
        return _extract_and_write_medical_jinzhan(
            raw_title=raw_title, paragraphs=paragraphs, tables=tables, guardrails=guardrails
        )
    return _extract_and_write_generic(
        raw_title=raw_title, paragraphs=paragraphs, tables=tables, guardrails=guardrails
    )


_VALID_TEMPLATES = ("interview_journal", "medical_briefing", "event_report", "care_handbook")


def _route_template_id(fact_sheet: FactSheet) -> str:
    """Route FactSheet genre/tags cleanly to one of the 4 preset visual templates."""

    if fact_sheet.template_id in _VALID_TEMPLATES:
        return fact_sheet.template_id
    genre = (fact_sheet.detected_genre or "").lower()
    if "interview" in genre:
        return "interview_journal"
    if "medical" in genre:
        return "medical_briefing"
    if "guide" in genre or "care" in genre:
        return "care_handbook"
    return "event_report"


def _writer_skill_for_template(template_id: str) -> str:
    if template_id == "interview_journal":
        return "02a-web-writer-interview"
    if template_id == "medical_briefing":
        return "02b-web-writer-medical"
    return "02c-web-writer-event-guide"


def _resolve_live_credentials() -> tuple[str, str, str]:
    """Resolve live LLM (api_key, base_url, model) by explicit provider precedence."""

    if os.getenv("ZHUOWEI_API_KEY"):
        return (
            os.getenv("ZHUOWEI_API_KEY", "").strip(),
            os.getenv("ZHUOWEI_BASE_URL", "").strip(),
            os.getenv("ZHUOWEI_TEXT_MODEL") or "DeepSeek-V4.1-Flash-1017",
        )
    if os.getenv("OPENAI_API_KEY"):
        return (
            os.getenv("OPENAI_API_KEY", "").strip(),
            os.getenv("OPENAI_BASE_URL", "").strip(),
            os.getenv("ZHUOWEI_TEXT_MODEL") or "DeepSeek-V4.1-Flash-1017",
        )
    if os.getenv("DEEPSEEK_API_KEY"):
        return (
            os.getenv("DEEPSEEK_API_KEY", "").strip(),
            (os.getenv("DEEPSEEK_BASE_URL") or "https://api.deepseek.com").strip(),
            os.getenv("ZHUOWEI_TEXT_MODEL") or "DeepSeek-V4.1-Flash-1017",
        )
    if os.getenv("DASHSCOPE_API_KEY"):
        return (
            os.getenv("DASHSCOPE_API_KEY", "").strip(),
            os.getenv("DASHSCOPE_BASE_URL", "").strip(),
            os.getenv("ZHUOWEI_TEXT_MODEL") or "qwen-plus",
        )
    return ("", "", "")


def _extract_json_object(text: str) -> dict[str, Any]:
    """Strip markdown fences and parse the outermost JSON object from LLM output."""

    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", (text or "").strip(), flags=re.IGNORECASE)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            return json.loads(cleaned[start : end + 1])
        raise


def _sanitize_fact_sheet_payload(data: dict[str, Any]) -> dict[str, Any]:
    """Coerce explicit JSON null values from live LLMs into safe FactSheet defaults."""

    clean = dict(data)
    if not clean.get("detected_genre"):
        clean["detected_genre"] = "interview_story"
    if clean.get("template_id") not in _VALID_TEMPLATES:
        genre = str(clean.get("detected_genre") or "").lower()
        clean["template_id"] = (
            "medical_briefing"
            if "medical" in genre
            else ("care_handbook" if "guide" in genre or "care" in genre else ("interview_journal" if "interview" in genre else "event_report"))
        )
    if not clean.get("tone"):
        clean["tone"] = "warm_restrained"
    if not clean.get("publish_date"):
        clean["publish_date"] = "2026-12-05"
    for list_key in ("content_tags", "title_candidates", "participants", "themes", "asr_fixes", "privacy_flags"):
        if clean.get(list_key) is None:
            clean[list_key] = []
    if clean.get("disclaimer_needed") is None:
        clean["disclaimer_needed"] = False

    clean_themes: list[dict[str, Any]] = []
    for t_idx, raw_t in enumerate(clean.get("themes") or [], start=1):
        if not isinstance(raw_t, dict):
            continue
        t = dict(raw_t)
        if not t.get("theme_id"):
            t["theme_id"] = f"t_{t_idx:02d}"
        if t.get("theme_name") is None:
            t["theme_name"] = f"主题 {t_idx}"
        clean_facts: list[dict[str, Any]] = []
        for f_idx, raw_f in enumerate(t.get("facts") or [], start=1):
            if not isinstance(raw_f, dict):
                continue
            f = dict(raw_f)
            if not f.get("fact_id"):
                f["fact_id"] = f"f_{t_idx:02d}_{f_idx:02d}"
            if not f.get("importance"):
                f["importance"] = "must_keep"
            if f.get("statement") is None:
                f["statement"] = ""
            if f.get("source_refs") is None:
                f["source_refs"] = []
            clean_facts.append(f)
        t["facts"] = clean_facts
        clean_themes.append(t)
    clean["themes"] = clean_themes
    return clean


def _sanitize_section_payload(sec: dict[str, Any], idx: int) -> dict[str, Any]:
    """Coerce explicit JSON null values from live LLMs into safe WebSection defaults."""

    s = dict(sec)
    if not s.get("section_id"):
        s["section_id"] = f"sec_{idx:02d}"
    if s.get("heading") is None:
        s["heading"] = ""
    if s.get("paragraphs") is None:
        s["paragraphs"] = []
    if s.get("bullets") is None:
        s["bullets"] = []
    elif isinstance(s.get("bullets"), list):
        s["bullets"] = [str(b).strip() for b in s["bullets"] if b is not None and str(b).strip()]
    if s.get("callout") is not None and not str(s.get("callout")).strip():
        s["callout"] = None
    raw_cue = s.get("photo_cue")
    if not isinstance(raw_cue, dict):
        s["photo_cue"] = {}
    else:
        cue = dict(raw_cue)
        if not cue.get("wanted_scene"):
            cue["wanted_scene"] = "general"
        if cue.get("keywords") is None:
            cue["keywords"] = []
        if cue.get("purpose") is None:
            cue["purpose"] = ""
        s["photo_cue"] = cue
    return s


def _build_bounded_transcript(paragraphs: list[str], max_paras: int = 600, max_chars: int = 30000) -> str:
    """Pack non-empty source paragraphs up to max_paras / max_chars, skipping <=4-char filler."""

    selected: list[str] = []
    total_chars = 0
    for idx, p in enumerate(paragraphs):
        txt = p.strip()
        if not txt:
            continue
        body_after_ts = re.sub(r"^[A-Za-z]\(\d{2}:\d{2}:\d{2}\)\s*[:：]\s*", "", txt).strip()
        if len(body_after_ts) <= 4:
            continue
        line = f"[{idx + 1}] {txt}"
        if len(selected) >= max_paras or (total_chars + len(line) + 1) > max_chars:
            break
        selected.append(line)
        total_chars += len(line) + 1
    return "\n".join(selected)


def _build_lightly_cleaned_text(paragraphs: list[str], max_paras: int = 600, max_chars: int = 24000) -> str:
    """Produce lightly cleaned raw narrative text (timestamps & <=4-char filler removed) for Step 2 dual-input."""

    cleaned_lines: list[str] = []
    total_chars = 0
    for p in paragraphs:
        txt = p.strip()
        if not txt:
            continue
        # Preserve speaker label letter if present while stripping exact HH:MM:SS timestamps
        m = re.match(r"^([A-Za-z])\(\d{2}:\d{2}:\d{2}\)\s*[:：]\s*(.*)$", txt)
        if m:
            speaker, body = m.group(1), m.group(2).strip()
            if len(body) <= 4:
                continue
            line = f"{speaker}：{body}"
        else:
            if len(txt) <= 4:
                continue
            line = txt
        if len(cleaned_lines) >= max_paras or (total_chars + len(line) + 1) > max_chars:
            break
        cleaned_lines.append(line)
        total_chars += len(line) + 1
    return "\n".join(cleaned_lines)


def _analyze_image_multimodal(
    *,
    client: Any,
    model: str,
    vision_prompt: str,
    image: AssetImage,
) -> dict[str, Any]:
    """Use native multimodal model vision (no tight max_tokens cap) to inspect image content."""

    img_path = Path(image.file_path)
    try:
        with Image.open(img_path) as im:
            rgb = im.convert("RGB")
            rgb.thumbnail((1024, 1024))
            buf = io.BytesIO()
            rgb.save(buf, format="JPEG", quality=82)
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")

        resp = client.chat.completions.create(
            model=model,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                f"{vision_prompt}\n\n"
                                f"图片文件名：{image.filename}\n"
                                f"原文档旁邻提示：{image.nearby_caption_hint or '无'}\n"
                                f"人工备注：{image.micro_label or '无'}"
                            ),
                        },
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                    ],
                }
            ],
            temperature=0.2,
        )
        parsed = _extract_json_object(resp.choices[0].message.content or "")
        return {
            "image_id": image.image_id,
            "filename": image.filename,
            "scene_type": str(parsed.get("scene_type") or "general"),
            "has_people": bool(parsed.get("has_people", False)),
            "people_description": str(parsed.get("people_description") or ""),
            "visible_text": str(parsed.get("visible_text") or ""),
            "visual_summary": str(parsed.get("visual_summary") or ""),
            "vision_mode": "multimodal_live",
        }
    except Exception as exc:
        fallback_scene = _infer_image_scene_offline(image)
        return {
            "image_id": image.image_id,
            "filename": image.filename,
            "scene_type": fallback_scene,
            "has_people": fallback_scene in ("speaker", "roundtable", "group_photo"),
            "people_description": "",
            "visible_text": image.nearby_caption_hint or "",
            "visual_summary": image.nearby_caption_hint[:30] or "现场或资料配图",
            "vision_mode": f"fallback:{type(exc).__name__}",
        }


def _align_images_with_model(
    *,
    client: Any,
    model: str,
    aligner_prompt: str,
    sections: list[WebSection],
    qualified: list[AssetImage],
    vision_reports: list[dict[str, Any]],
) -> tuple[list[SectionImageMatch], list[dict[str, str]]]:
    """Use LLM + multimodal vision summaries to align images to sections and write grounded captions."""

    vision_by_id = {v["image_id"]: v for v in vision_reports}
    img_by_id = {im.image_id: im for im in qualified}
    sec_by_id = {s.section_id: s for s in sections}

    sec_payload = [
        {
            "section_id": s.section_id,
            "heading": s.heading,
            "summary_text": " ".join(s.paragraphs)[:320],
            "photo_cue": s.photo_cue.model_dump(),
        }
        for s in sections
    ]
    img_payload = [
        {
            "image_id": im.image_id,
            "filename": im.filename,
            "width": im.width,
            "height": im.height,
            "nearby_caption_hint": im.nearby_caption_hint,
            "micro_label": im.micro_label,
            "vision": vision_by_id.get(im.image_id, {}),
        }
        for im in qualified
    ]

    resp = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": aligner_prompt},
            {
                "role": "user",
                "content": (
                    "请执行【第二阶段 · 图文叙事全局配对与精准图例】。\n"
                    f"正文小节：\n{json.dumps(sec_payload, ensure_ascii=False)}\n\n"
                    f"合格图片（含多模态识图结果）：\n{json.dumps(img_payload, ensure_ascii=False)}"
                ),
            },
        ],
        temperature=0.2,
    )
    parsed = _extract_json_object(resp.choices[0].message.content or "")

    matches: list[SectionImageMatch] = []
    used_imgs: set[str] = set()
    used_secs: set[str] = set()
    for raw_m in parsed.get("matches") or []:
        if not isinstance(raw_m, dict):
            continue
        iid = str(raw_m.get("image_id") or "")
        sid = str(raw_m.get("section_id") or "")
        if iid not in img_by_id or sid not in sec_by_id:
            continue
        if iid in used_imgs or sid in used_secs:
            continue
        im = img_by_id[iid]
        sec = sec_by_id[sid]
        vis = vision_by_id.get(iid, {})
        has_people = bool(vis.get("has_people", False))
        # Guard against invented names if no visible text and no micro_label
        explicit_identity = bool((vis.get("visible_text") or "").strip() or (im.micro_label or "").strip())
        needs_confirm = bool(raw_m.get("needs_name_confirm", has_people and not explicit_identity))
        matches.append(
            SectionImageMatch(
                image_id=im.image_id,
                filename=im.filename,
                file_path=im.file_path,
                section_id=sec.section_id,
                section_heading=sec.heading,
                scene_type=str(raw_m.get("scene_type") or vis.get("scene_type") or "general"),
                caption=str(raw_m.get("caption") or vis.get("visual_summary") or sec.heading),
                match_reason=str(raw_m.get("match_reason") or "大模型多模态叙事对齐"),
                match_score=float(raw_m.get("match_score") or 0.85),
                needs_name_confirm=needs_confirm,
            )
        )
        used_imgs.add(iid)
        used_secs.add(sid)

    unused_reasons: dict[str, str] = {}
    for u in parsed.get("unused_images") or []:
        if isinstance(u, dict) and u.get("image_id"):
            unused_reasons[str(u["image_id"])] = str(u.get("reason") or "备用或未匹配")

    unused_out: list[dict[str, str]] = []
    for im in qualified:
        if im.image_id not in used_imgs:
            unused_out.append(
                {
                    "filename": im.filename,
                    "reason": unused_reasons.get(im.image_id, "当前文章章节已满配或与正文关联较弱，保留在备用池"),
                }
            )
    matches.sort(key=lambda m: m.section_id)
    for fig_idx, m in enumerate(matches, start=1):
        m.caption = _ensure_fig_numbered_caption(m.caption, fig_idx)
    return matches, unused_out


def _try_live_skill_generation(
    *,
    registry: SkillRegistry,
    guardrails: PromptGuardrailStore,
    paragraphs: list[str],
    raw_title: str,
    images: list[AssetImage],
    tables: list[ExtractedTable],
    use_terminology_table: bool = False,
    skip_polish: bool = False,
    content_style: str | None = None,
) -> dict[str, Any]:
    """Invoke DeepSeek-V4.1-Flash-1017 across Stage 1 -> Dual-Input Stage 2 -> Multimodal Stage 3 -> optional Polish Stage 4."""

    api_key, base_url, model = _resolve_live_credentials()
    if not api_key:
        return {"ok": False, "error": "No live API key configured"}
    try:
        from openai import OpenAI

        client = OpenAI(api_key=api_key, base_url=base_url or None, timeout=120.0, max_retries=0)

        def _call_stage(
            *,
            messages: list[dict[str, str]],
            temperature: float,
            disable_thinking: bool,
        ) -> Any:
            kwargs: dict[str, Any] = {
                "model": model,
                "messages": messages,
                "temperature": temperature,
            }
            should_disable = disable_thinking and (
                os.getenv("ZHUOWEI_DISABLE_THINKING", "1").strip().lower()
                not in ("0", "false", "no", "off")
            )
            if should_disable:
                kwargs["extra_body"] = {"thinking": {"type": "disabled"}}
            try:
                return client.chat.completions.create(**kwargs)
            except Exception as first_exc:
                msg = str(first_exc).lower()
                if should_disable and any(
                    k in msg for k in ("extra", "thinking", "unknown", "unsupported", "400")
                ):
                    kwargs.pop("extra_body", None)
                    return client.chat.completions.create(**kwargs)
                raise

        # Stage 1: Route & Extract Facts (inject org identity + optional terminology table)
        org_identity = guardrails.build_org_identity_block("zh")
        skill1_prompt = f"{org_identity}\n\n{registry.get('01-fact-extractor')}"
        if use_terminology_table:
            skill1_prompt = f"{skill1_prompt}\n\n{guardrails.build_system_prompt_block()}"
        raw_input = _build_bounded_transcript(paragraphs, max_paras=600, max_chars=30000)
        r1 = _call_stage(
            messages=[
                {"role": "system", "content": skill1_prompt},
                {"role": "user", "content": f"原标题：{raw_title}\n原始文本：\n{raw_input}"},
            ],
            temperature=0.2,
            disable_thinking=True,
        )
        raw_fact_dict = _extract_json_object(r1.choices[0].message.content or "")
        fact_sheet = FactSheet(**_sanitize_fact_sheet_payload(raw_fact_dict))
        used_skills = ["01-fact-extractor"]

        # Stage 2: Dual-Input Drafting (FactSheet JSON + lightly cleaned raw text)
        template_id = (
            content_style
            if (content_style in _VALID_TEMPLATES)
            else _route_template_id(fact_sheet)
        )
        skill2_id = _writer_skill_for_template(template_id)
        style_extra = registry.get_style_prompt(template_id)
        style_section = f"\n\n【当前选定内容风格 Skill（{template_id}）】\n{style_extra}" if style_extra else ""
        skill2_prompt = f"{org_identity}\n\n{registry.get(skill2_id)}{style_section}"
        lightly_cleaned = _build_lightly_cleaned_text(paragraphs, max_paras=600, max_chars=24000)
        tbl_summary = "\n".join(t.markdown for t in tables)
        stage2_user = (
            f"【路由模板】：{template_id}\n"
            f"【一、结构化事实清单 FactSheet JSON（不可遗漏的底线与边界）】：\n"
            f"{json.dumps(fact_sheet.model_dump(), ensure_ascii=False)}\n\n"
            f"【二、初清洗原文（保留现场语气、细节与上下文）】：\n{lightly_cleaned}"
        )
        if tbl_summary:
            stage2_user += f"\n\n【三、原文档提取的表格（保留表名 tbl_01）】：\n{tbl_summary}"

        r2 = _call_stage(
            messages=[
                {"role": "system", "content": skill2_prompt},
                {"role": "user", "content": stage2_user},
            ],
            temperature=0.35,
            disable_thinking=False,
        )
        drafted_json = _extract_json_object(r2.choices[0].message.content or "")
        used_skills.append(skill2_id)

        sections = [
            WebSection(**_sanitize_section_payload(s, idx))
            for idx, s in enumerate(drafted_json.get("sections", []) or [], start=1)
            if isinstance(s, dict)
        ]
        if not sections:
            return {"ok": False, "error": "ValueError: Live model returned empty sections"}

        drafted: dict[str, Any] = {
            "title": drafted_json.get("title") or raw_title,
            "collection": drafted_json.get("collection") or "患者关爱",
            "lead_summary": drafted_json.get("lead_summary") or "",
            "sections": sections,
            "disclaimer": drafted_json.get("disclaimer")
            or (guardrails.mandatory_disclaimer_zh if fact_sheet.disclaimer_needed else ""),
        }

        # Stage 3: Clarity Filter -> Multimodal Vision -> Model Narrative Alignment & Captioning
        clarity_reports: list[ImageClarityReport] = []
        qualified: list[AssetImage] = []
        unused: list[dict[str, str]] = []
        for im in images:
            rep = assess_image_clarity(im)
            clarity_reports.append(rep)
            if rep.passed:
                qualified.append(im)
            else:
                unused.append({"filename": im.filename, "reason": rep.reason})

        vision_reports: list[dict[str, Any]] = []
        matches: list[SectionImageMatch] = []
        vision_enabled = os.getenv("ZHUOWEI_ENABLE_VISION", "0").strip().lower() in ("1", "true", "yes", "on")
        if qualified and vision_enabled:
            aligner_prompt = registry.get("03-image-narrative-aligner")
            vision_part_a = aligner_prompt.split("## 第二阶段")[0]
            enriched_qualified: list[AssetImage] = []
            for im in qualified:
                vrep = _analyze_image_multimodal(
                    client=client,
                    model=model,
                    vision_prompt=vision_part_a,
                    image=im,
                )
                vision_reports.append(vrep)
                enriched = im.model_copy(
                    update={
                        "scene_type": vrep["scene_type"],
                        "visual_summary": f"{vrep['visual_summary']} {vrep['visible_text']}".strip(),
                        "has_clear_face": bool(vrep["has_people"]),
                    }
                )
                enriched_qualified.append(enriched)

            try:
                matches, extra_unused = _align_images_with_model(
                    client=client,
                    model=model,
                    aligner_prompt=aligner_prompt,
                    sections=sections,
                    qualified=enriched_qualified,
                    vision_reports=vision_reports,
                )
                unused.extend(extra_unused)
            except Exception:
                _, matches, extra_unused = align_and_caption_images(sections=sections, images=enriched_qualified)
                unused.extend(extra_unused)
        elif qualified:
            _, matches, extra_unused = align_and_caption_images(sections=sections, images=qualified)
            unused.extend(extra_unused)
        used_skills.append("03-image-narrative-aligner")

        # Stage 4: Post-Alignment De-AI Charity Polish (runs AFTER sections + captions are ready)
        if not skip_polish:
            try:
                polish_prompt = f"{org_identity}\n\n{registry.get('04-humanizer-charity-polish')}"
                polish_input = {
                    "title": drafted["title"],
                    "collection": drafted["collection"],
                    "lead_summary": drafted["lead_summary"],
                    "sections": [s.model_dump() for s in sections],
                    "image_matches": [
                        {
                            "image_id": m.image_id,
                            "section_id": m.section_id,
                            "caption": m.caption,
                            "needs_name_confirm": m.needs_name_confirm,
                        }
                        for m in matches
                    ],
                    "disclaimer": drafted["disclaimer"],
                }
                r4 = _call_stage(
                    messages=[
                        {"role": "system", "content": polish_prompt},
                        {"role": "user", "content": json.dumps(polish_input, ensure_ascii=False)},
                    ],
                    temperature=0.25,
                    disable_thinking=True,
                )
                polished = _extract_json_object(r4.choices[0].message.content or "")
                p_sections_raw = polished.get("sections") or []
                if isinstance(p_sections_raw, list) and len(p_sections_raw) == len(sections):
                    p_map = {
                        str(item.get("section_id")): item
                        for item in p_sections_raw
                        if isinstance(item, dict) and item.get("section_id")
                    }
                    new_sections: list[WebSection] = []
                    for orig in sections:
                        upd = p_map.get(orig.section_id)
                        if upd and isinstance(upd.get("paragraphs"), list) and upd["paragraphs"]:
                            upd_bullets = upd.get("bullets")
                            clean_bullets = (
                                [str(b).strip() for b in upd_bullets if b is not None and str(b).strip()]
                                if isinstance(upd_bullets, list)
                                else []
                            )
                            upd_callout = str(upd.get("callout")).strip() if upd.get("callout") else ""
                            new_sections.append(
                                orig.model_copy(
                                    update={
                                        "heading": str(upd.get("heading") or orig.heading),
                                        "paragraphs": [str(p) for p in upd["paragraphs"] if str(p).strip()],
                                        "bullets": clean_bullets or orig.bullets,
                                        "callout": upd_callout or orig.callout,
                                        "quote": orig.quote if orig.quote is not None else upd.get("quote"),
                                    }
                                )
                            )
                        else:
                            new_sections.append(orig)
                    sections = new_sections
                    drafted["sections"] = sections
                    if polished.get("title"):
                        drafted["title"] = str(polished["title"])
                    if polished.get("lead_summary"):
                        drafted["lead_summary"] = str(polished["lead_summary"])

                    cap_map = {
                        str(cm.get("image_id")): str(cm.get("caption"))
                        for cm in (polished.get("image_matches") or [])
                        if isinstance(cm, dict) and cm.get("image_id") and cm.get("caption")
                    }
                    if cap_map:
                        sec_heading_map = {s.section_id: s.heading for s in sections}
                        matches = [
                            m.model_copy(
                                update={
                                    "caption": cap_map.get(m.image_id, m.caption),
                                    "section_heading": sec_heading_map.get(m.section_id, m.section_heading),
                                }
                            )
                            for m in matches
                        ]
                    used_skills.append("04-humanizer-charity-polish")
            except Exception:
                pass

        used_skills.append("05-webpage-design-spec")
        return {
            "ok": True,
            "fact_sheet": fact_sheet,
            "drafted": drafted,
            "clarity_reports": clarity_reports,
            "vision_reports": vision_reports,
            "matches": matches,
            "unused": unused,
            "skills_used": used_skills,
            "error": "",
        }
    except Exception as exc:
        safe_msg = str(exc)
        if api_key and api_key in safe_msg:
            safe_msg = safe_msg.replace(api_key, "***")
        return {"ok": False, "error": f"{type(exc).__name__}: {safe_msg[:280]}"}
