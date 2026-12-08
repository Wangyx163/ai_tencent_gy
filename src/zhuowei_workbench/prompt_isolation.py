"""Prompt-isolated medical terminology, ASR corrections, and compliance guardrails."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .kernel import Context, MODEL_BEFORE_REQUEST


DEFAULT_ORG_PROFILE: dict[str, Any] = {
    "org_full_name": "杭州卓蔚宝贝支持中心",
    "org_short_name": "卓蔚宝贝",
    "first_person_ref": "我们",
    "disease_focus": "Dravet综合征",
    "asr_org_aliases": ["专位", "哲位", "卓位", "卓伟", "桌位", "卓维"],
    "deterministic_asr_org_aliases": ["专位", "哲位", "卓位"],
    "forbidden_generic_refs": ["机构", "该机构", "项目组", "主办方团队", "某组织"],
    "identity_rule_zh": (
        "本次内容发布主体固定为「杭州卓蔚宝贝支持中心」（对外简称「卓蔚宝贝」，可使用第一人称「我们」）。"
        "正文与小标题一律使用「卓蔚宝贝」或「我们」，严禁使用「机构」「该机构」「项目组」「主办方团队」「某组织」等模糊代称；"
        "原文若出现语音识别错词「专位」「哲位」「卓位」「卓伟」均统一校准为「卓蔚宝贝」。"
    ),
    "identity_rule_en": (
        "The publishing organization is always Hangzhou Zhuowei Baby Support Center "
        "(short name: Zhuowei Baby, first-person plural: we). Use 'Zhuowei Baby' or 'we' consistently."
    ),
}


class PromptGuardrailStore:
    """Loads medical terminology & prohibition rules purely for prompt-level isolation."""

    def __init__(self, config_path: str | Path):
        self.config_path = Path(config_path)
        self.data: dict[str, Any] = json.loads(self.config_path.read_text(encoding="utf-8"))
        org_path = self.config_path.parent / "org_profile.json"
        if org_path.exists():
            self.org_profile: dict[str, Any] = json.loads(org_path.read_text(encoding="utf-8"))
        else:
            self.org_profile = dict(DEFAULT_ORG_PROFILE)

    def build_org_identity_block(self, language: str = "zh") -> str:
        """Render mandatory publishing organization identity rules injected before prompts."""

        p = self.org_profile
        if language == "en":
            return (
                "=== [Publishing Organization Identity (Mandatory)] ===\n"
                f"- Full Name: {p.get('org_full_name', 'Hangzhou Zhuowei Baby Support Center')}\n"
                f"- Preferred Name: Zhuowei Baby / we\n"
                f"- Rule: {p.get('identity_rule_en', DEFAULT_ORG_PROFILE['identity_rule_en'])}\n"
                "=== [End Organization Identity] ==="
            )
        aliases = "、".join(p.get("asr_org_aliases", []))
        forbidden = "、".join(p.get("forbidden_generic_refs", []))
        return (
            "=== 【发稿主体身份前置标注（最高优先级，强制生效）】 ===\n"
            f"- 机构全称：{p.get('org_full_name', '杭州卓蔚宝贝支持中心')}\n"
            f"- 对外常用简称与视角：{p.get('org_short_name', '卓蔚宝贝')}（或第一人称「{p.get('first_person_ref', '我们')}」）\n"
            f"- 严禁代称：{forbidden}\n"
            f"- 语音错词校准：{aliases} ➔ 卓蔚宝贝\n"
            f"- 执行要求：{p.get('identity_rule_zh', DEFAULT_ORG_PROFILE['identity_rule_zh'])}\n"
            "=== 【主体身份标注结束】 ==="
        )

    @property
    def dravet_terminology(self) -> list[dict[str, str]]:
        return list(self.data.get("dravet_terminology", []))

    @property
    def asr_correction_hints(self) -> list[dict[str, str]]:
        return list(self.data.get("asr_correction_hints", []))

    @property
    def medical_prohibitions(self) -> list[str]:
        return list(self.data.get("medical_prohibitions", []))

    @property
    def style_blacklist(self) -> list[str]:
        return list(self.data.get("style_blacklist", []))

    @property
    def mandatory_disclaimer_zh(self) -> str:
        return str(self.data.get("mandatory_disclaimer_zh", ""))

    @property
    def mandatory_disclaimer_en(self) -> str:
        return str(self.data.get("mandatory_disclaimer_en", ""))

    def build_isolated_system_prompt(self, *, task_role: str, language: str = "zh") -> str:
        """Compile an isolated System Prompt block keeping medical/compliance rules outside user content."""

        org_block = self.build_org_identity_block(language=language)
        if language == "en":
            terms_lines = "\n".join(
                f"- {item['zh']} -> {item['en']} ({item.get('note', '')})"
                for item in self.dravet_terminology
            )
            bilingual_rule = ""
        else:
            terms_lines = "\n".join(
                f"- {item['zh']}（{item.get('note', '')}）"
                for item in self.dravet_terminology
            )
            bilingual_rule = (
                "\n- 中文成稿正文严禁在中文药名或医学名词后自动附加英文括号译注"
                "（如禁止写「苯巴比妥（phenobarbital）」「癫痫持续状态（status epilepticus）」「发热（febrile seizures）」），"
                "仅保留原文自带缩写（如 Dravet、VNS、EEG、STK-001）。"
            )
        asr_lines = "\n".join(
            f"- 误听「{item['wrong']}」 -> 规范词「{item['correct']}」"
            for item in self.asr_correction_hints
        )
        prohibition_lines = "\n".join(f"- {rule}" for rule in self.medical_prohibitions)
        blacklist_str = "、".join(self.style_blacklist)

        disclaimer = (
            self.mandatory_disclaimer_en if language == "en" else self.mandatory_disclaimer_zh
        )

        org_short = self.org_profile.get("org_short_name", "卓蔚宝贝")
        org_full = self.org_profile.get("org_full_name", "杭州卓蔚宝贝支持中心")
        return (
            f"你正在担任{org_full}（简称「{org_short}」，服务Dravet综合征患者家庭的公益机构）的{task_role}。\n\n"
            f"{org_block}\n\n"
            "=== 【隔离层：医学术语与合规红线约束（最高优先级）】 ===\n"
            "1. 核心医学与疾病专有名词必须统一且准确：\n"
            f"{terms_lines}{bilingual_rule}\n\n"
            "2. 语音速记/口语同音错词参考（仅作语义纠偏，禁止改变原意）：\n"
            f"{asr_lines}\n\n"
            "3. 绝对合规红线（违反任一条均视为不合格）：\n"
            f"{prohibition_lines}\n\n"
            "4. 表达风格与去AI味黑名单（禁止在成稿中使用）：\n"
            f"禁用词：{blacklist_str}\n\n"
            "5. 医疗科普与临床进展类内容文末必须附带免责声明：\n"
            f"{disclaimer}\n"
            "=== 【隔离层结束】 ==="
        )

    def apply_asr_corrections(self, text: str) -> tuple[str, list[dict[str, str]]]:
        """Apply conservative deterministic ASR typo fixes for known Dravet terms."""

        updated = text
        applied: list[dict[str, str]] = []
        seen_wrongs: set[str] = set()
        short_org = str(self.org_profile.get("org_short_name") or "卓蔚宝贝")
        for alias in self.org_profile.get("deterministic_asr_org_aliases", []):
            seen_wrongs.add(alias)
            if alias in updated:
                count = updated.count(alias)
                updated = re.sub(re.escape(alias), short_org, updated)
                applied.append({"wrong": alias, "correct": short_org, "count": str(count)})

        for item in self.asr_correction_hints:
            wrong = item["wrong"]
            correct = item["correct"]
            if wrong in seen_wrongs:
                continue
            if "（" in correct:
                # Skip advisory notes like 大妈（志愿者代称） during literal replacement
                continue
            if wrong in updated:
                count = updated.count(wrong)
                updated = re.sub(re.escape(wrong), correct, updated)
                applied.append({"wrong": wrong, "correct": correct, "count": str(count)})
        return updated, applied


class PromptGuardrailPlugin:
    """Kernel plugin that ensures prompt guardrail isolation metadata is recorded on model calls."""

    name = "guardrail.prompt_isolation"
    inject: tuple[str, ...] = ()
    Config = None

    @staticmethod
    def apply(ctx: Context, config: Any) -> None:
        def _before_request(payload: dict[str, Any]) -> None:
            span = payload.get("span")
            if span is not None:
                span.set("prompt_isolated", True)

        ctx.on(MODEL_BEFORE_REQUEST, _before_request)
