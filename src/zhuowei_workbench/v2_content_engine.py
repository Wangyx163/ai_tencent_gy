"""V1-inspired two-skill content engine (Information Processing -> Content Production with full-text corpus)."""

from __future__ import annotations

import csv
import os
import re
import time
from pathlib import Path
from typing import Any

from .prompt_isolation import PromptGuardrailStore
from .web_skills import _resolve_live_credentials


def _load_dotenv_if_needed(project_root: Path) -> None:
    """Populate environment variables from `.env` when running standalone scripts."""

    env_path = project_root / ".env"
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        key = k.strip()
        val = v.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, val)


def _prepare_transcript_for_skill1(paragraphs: list[str], *, max_chars: int = 32000) -> str:
    """Keep speaker labels and HH:MM:SS timestamps intact while stripping empty/<=4-char filler lines."""

    selected: list[str] = []
    total_chars = 0
    for raw in paragraphs:
        txt = raw.strip()
        if not txt:
            continue
        body_after_ts = re.sub(r"^[A-Za-z]\(\d{2}:\d{2}:\d{2}\)\s*[:：]\s*", "", txt).strip()
        if len(body_after_ts) <= 4:
            continue
        if total_chars + len(txt) + 1 > max_chars:
            break
        selected.append(txt)
        total_chars += len(txt) + 1
    return "\n".join(selected)


def _load_skill_body(skill_path: Path) -> str:
    """Read a SKILL.md file and strip leading YAML frontmatter (`--- ... ---`), returning the body."""

    text = skill_path.read_text(encoding="utf-8").strip()
    if text.startswith("---"):
        match = re.match(r"^---\s*\n.*?\n---\s*\n?(.*)$", text, flags=re.DOTALL)
        if match:
            return match.group(1).strip()
    return text


def _normalize_article_type(article_type: str) -> tuple[str, str]:
    """Normalize article type into ('feature'|'news', Chinese label)."""

    lowered = article_type.strip().lower()
    if lowered in ("feature", "公益探索纪实稿", "纪实稿"):
        return "feature", "公益探索纪实稿"
    return "news", "访谈后通稿"


def _build_character_fact_anchors(material_pack_md: str, *, max_chars: int = 550) -> str:
    """Build a compact role-to-fact quick reference table from material blocks within ~550 chars."""

    blocks = re.split(r"(?=^##\s+M\d+)", material_pack_md, flags=re.MULTILINE)
    lines: list[str] = []
    total = 0
    for blk in blocks:
        blk = blk.strip()
        if not blk.startswith("## M"):
            continue
        raw_lines = [ln.strip() for ln in blk.splitlines() if ln.strip()]
        heading = raw_lines[0].lstrip("# ").strip()
        first_body = next(
            (ln for ln in raw_lines[1:] if not ln.startswith("来源：") and not ln.startswith("#")),
            "",
        )
        first_sentence = re.split(r"[。！？]", first_body, maxsplit=1)[0].strip()
        if len(first_sentence) > 24:
            first_sentence = first_sentence[:24] + "…"
        entry = f"- {heading}：{first_sentence}" if first_sentence else f"- {heading}"
        if total + len(entry) + 1 > max_chars:
            break
        lines.append(entry)
        total += len(entry) + 1
    return "\n".join(lines)


def _extract_fact_anchors_from_draft(draft_md: str) -> str:
    """Extract the trailing reminder section from a draft as concise editing anchors."""

    marker = "## 待核实与发布提醒"
    if marker in draft_md:
        tail = draft_md.split(marker, 1)[1].strip()
        lines = [ln.strip() for ln in tail.splitlines() if ln.strip()][:8]
        if lines:
            return "\n".join(lines)
    return (
        "- 保持文中所有阶段与边界限定（设想阶段、数据异常时间点而非发作起止、不构成诊疗建议）。\n"
        "- 不新增初稿以外的事实，不把一户家庭的经历或数字混挂到另一户身上。"
    )


def _build_zh_terminology_hint_block(guardrails: PromptGuardrailStore) -> str:
    """Build Chinese-only terminology & ASR hint list without English parenthetical glosses."""

    terms = "\n".join(
        f"- {item['zh']}（{item.get('note', '')}）"
        for item in guardrails.dravet_terminology
    )
    asr = "\n".join(
        f"- 常见误听「{item['wrong']}」 ➔ 规范参考「{item['correct']}」"
        for item in guardrails.asr_correction_hints
    )
    return (
        "=== 【按需加载：Dravet综合征领域术语与语音错词参考（仅供校准，保持原意）】 ===\n"
        f"{terms}\n\n语音同音错词提示：\n{asr}\n"
        "中文药名与医学词保持纯中文表达，不在中文后附英文括号注释。\n"
        "=== 【术语参考结束】 ==="
    )


def load_corpus_v2_references(corpus_dir: Path, article_type: str) -> tuple[str, list[str]]:
    """Load full-text reference articles directly per `语料索引.csv`, avoiding token bloat from N04."""

    index_path = corpus_dir / "语料索引.csv"
    rows: list[dict[str, str]] = []
    if index_path.exists():
        with index_path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                if row.get("编号"):
                    rows.append({k.strip(): (v or "").strip() for k, v in row.items() if k})

    by_id = {r["编号"]: r for r in rows}
    is_feature = article_type.lower() in ("feature", "公益探索纪实稿", "纪实稿")

    if is_feature:
        target_ids = ["P01", "P02", "P03", "A01"]
        summary_only_ids: list[str] = []
    else:
        target_ids = ["N01", "N02", "N03"]
        summary_only_ids = ["N04"]

    sections: list[str] = []
    loaded_ids: list[str] = []

    for sid in target_ids:
        meta = by_id.get(sid)
        if not meta:
            continue
        fpath = corpus_dir / meta["文件"]
        if not fpath.exists():
            continue
        full_text = fpath.read_text(encoding="utf-8").strip()
        sections.append(
            f"### 参考范文 {sid}｜{meta['标题']}（原机构：{meta['机构']}，仅参考写法，事实只取自本次素材包）\n"
            f"- 保留理由（学什么）：{meta['保留理由']}\n"
            f"- 迁移限制（注意边界）：{meta['迁移限制']}\n\n"
            f"```markdown\n{full_text}\n```"
        )
        loaded_ids.append(sid)

    for sid in summary_only_ids:
        meta = by_id.get(sid)
        if not meta:
            continue
        sections.append(
            f"### 参考索引 {sid}｜{meta['标题']}（{meta['机构']}官网历史新闻摘要提示）\n"
            f"- 保留理由（学什么）：{meta['保留理由']}\n"
            f"- 迁移限制（注意边界）：{meta['迁移限制']}\n"
            "（因原文嘉宾名单极长已省略正文，迁移其会议导语与医患议题组织思路即可。）"
        )
        loaded_ids.append(sid)

    return "\n\n".join(sections), loaded_ids


def _count_material_blocks(material_pack_md: str) -> int:
    return len(re.findall(r"^##\s+M\d+", material_pack_md, flags=re.MULTILINE))


def _thinking_extra_body(disable_thinking: bool = True) -> dict[str, Any] | None:
    """Return extra_body disabling hidden reasoning when requested unless ZHUOWEI_DISABLE_THINKING is off."""

    if not disable_thinking:
        return None
    raw = os.getenv("ZHUOWEI_DISABLE_THINKING", "1").strip().lower()
    if raw in ("0", "false", "no", "off"):
        return None
    return {"thinking": {"type": "disabled"}}


def _call_chat_streaming(
    *,
    client: Any,
    model: str,
    system_prompt: str,
    user_msg: str,
    temperature: float,
    disable_thinking: bool = True,
) -> tuple[str, dict[str, Any]]:
    """Use SSE streaming so long completions do not hit proxy disconnects, disabling reasoning when requested."""

    extra = _thinking_extra_body(disable_thinking=disable_thinking)
    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            kwargs: dict[str, Any] = {
                "model": model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_msg},
                ],
                "temperature": temperature,
                "stream": True,
            }
            if extra is not None:
                kwargs["extra_body"] = extra
            try:
                stream = client.chat.completions.create(**kwargs)
            except Exception as first_exc:
                msg = str(first_exc).lower()
                if extra is not None and any(k in msg for k in ("extra", "thinking", "unknown", "unsupported", "400")):
                    kwargs.pop("extra_body", None)
                    stream = client.chat.completions.create(**kwargs)
                else:
                    raise
            parts: list[str] = []
            usage: dict[str, Any] = {}
            for chunk in stream:
                if getattr(chunk, "usage", None) is not None:
                    usage = chunk.usage.model_dump()
                choices = getattr(chunk, "choices", None) or []
                if not choices:
                    continue
                delta = getattr(choices[0], "delta", None)
                if delta is None:
                    continue
                piece = getattr(delta, "content", None)
                if piece:
                    parts.append(piece)
            return "".join(parts).strip(), usage
        except Exception as exc:
            last_exc = exc
            if attempt == 0:
                time.sleep(2.0)
                continue
            raise
    assert last_exc is not None
    raise last_exc


def run_skill1_info_processing(
    *,
    project_root: Path,
    paragraphs: list[str],
    raw_title: str = "",
    source_label: str = "",
    live: bool = True,
) -> dict[str, Any]:
    """Run Skill ① (Information Processing): noisy raw materials -> complete structured Markdown material pack."""

    _load_dotenv_if_needed(project_root)
    guardrails = PromptGuardrailStore(project_root / "configs" / "prompt_guardrails.json")
    skill_dir = project_root / "skills" / "info-processing"
    skill_md = _load_skill_body(skill_dir / "SKILL.md")
    example_path = skill_dir / "examples" / "material_block.md"
    example_block = (
        f"\n\n### 单块示例（./examples/material_block.md）\n{example_path.read_text(encoding='utf-8').strip()}"
        if example_path.exists()
        else ""
    )

    org_block = guardrails.build_org_identity_block("zh")
    terms_block = _build_zh_terminology_hint_block(guardrails)
    system_prompt = f"{org_block}\n\n{skill_md}{example_block}\n\n{terms_block}"

    prepared = _prepare_transcript_for_skill1(paragraphs)
    source_hint = source_label or raw_title or "原始输入资料"

    t0 = time.time()
    offline_locked = os.getenv("ZHUOWEI_OFFLINE_ONLY", "").lower() in ("1", "true", "yes")
    api_key, base_url, model = _resolve_live_credentials()

    if live and not offline_locked and api_key:
        from openai import OpenAI

        client = OpenAI(api_key=api_key, base_url=base_url or None, timeout=180.0, max_retries=0)
        user_msg = (
            f"资料名称：{source_hint}\n"
            f"共 {len(paragraphs)} 段原始内容（已去除空行与4字以内纯应答，保留说话人与时间戳）：\n\n"
            f"{prepared}"
        )
        content, usage = _call_chat_streaming(
            client=client,
            model=model,
            system_prompt=system_prompt,
            user_msg=user_msg,
            temperature=0.2,
            disable_thinking=True,
        )
        return {
            "mode": "live_v2_skill1",
            "model": model,
            "material_pack_md": content,
            "block_count": _count_material_blocks(content),
            "elapsed_sec": round(time.time() - t0, 2),
            "usage": usage,
        }

    # Deterministic offline fallback
    sample_lines = [p.strip() for p in prepared.splitlines() if p.strip()][:6]
    body_text = "\n\n".join(sample_lines) or "（无正文输入）"
    offline_md = (
        "# 全局背景\n"
        f"- 资料来源与性质：{source_hint}（离线模拟输出）\n"
        "- 机构主体约定：卓蔚宝贝（或我们）\n"
        "- 阶段与状态边界：离线测试模式，未经大模型重排\n\n"
        "# 完整素材块\n\n"
        "## M01｜原始材料核心记录\n"
        f"{body_text}\n\n"
        f"来源：{source_hint}\n\n"
        "# 待核实与注意事项\n"
        "- 【保密与授权】发布前需人工确认原始材料对外发布授权。\n"
    )
    return {
        "mode": "offline_v2_skill1",
        "model": "offline",
        "material_pack_md": offline_md,
        "block_count": _count_material_blocks(offline_md),
        "elapsed_sec": round(time.time() - t0, 2),
        "usage": {},
    }


def run_skill2_content_production(
    *,
    project_root: Path,
    material_pack_md: str,
    article_type: str = "news",
    writing_brief: str = "",
    live: bool = True,
) -> dict[str, Any]:
    """Run Skill ② (Content Production): complete material pack + direct reference corpus -> publishable Markdown draft."""

    _load_dotenv_if_needed(project_root)
    guardrails = PromptGuardrailStore(project_root / "configs" / "prompt_guardrails.json")
    skill_dir = project_root / "skills" / "content-production"
    skill_md = _load_skill_body(skill_dir / "SKILL.md")
    org_block = guardrails.build_org_identity_block("zh")

    normalized_type, type_label = _normalize_article_type(article_type)
    ref_block, loaded_ids = load_corpus_v2_references(skill_dir / "references", normalized_type)

    brief = writing_brief.strip() or (
        f"请面向官网与公众号读者撰写一篇【{type_label}】，篇幅约 1200～1800 字，事实全部取自下方完整素材包。"
    )
    system_prompt = f"{org_block}\n\n{skill_md}"
    user_msg = (
        f"【本次写作要求】\n"
        f"- 目标稿件类型：{type_label}\n"
        f"- 具体需求：{brief}\n\n"
        f"【一、参考语料（仅参考组织骨架与表达节奏，事实只取自本次素材包）】\n"
        f"{ref_block}\n\n"
        f"【二、Skill ① 产出的完整素材包（本文全部事实来源）】\n"
        f"{material_pack_md}"
    )

    t0 = time.time()
    offline_locked = os.getenv("ZHUOWEI_OFFLINE_ONLY", "").lower() in ("1", "true", "yes")
    api_key, base_url, model = _resolve_live_credentials()

    if live and not offline_locked and api_key:
        from openai import OpenAI

        client = OpenAI(api_key=api_key, base_url=base_url or None, timeout=180.0, max_retries=0)
        content, usage = _call_chat_streaming(
            client=client,
            model=model,
            system_prompt=system_prompt,
            user_msg=user_msg,
            temperature=0.35,
            disable_thinking=False,
        )
        # Strip accidental markdown outer code fence if model wraps entire response
        if content.startswith("```markdown") and content.endswith("```"):
            content = content[len("```markdown") : -3].strip()
        return {
            "mode": "live_v2_skill2",
            "model": model,
            "article_type": normalized_type,
            "article_type_label": type_label,
            "references_used": loaded_ids,
            "article_md": content,
            "elapsed_sec": round(time.time() - t0, 2),
            "usage": usage,
        }

    # Deterministic offline fallback
    offline_article = (
        f"# 卓蔚宝贝【{type_label}】离线样例草稿\n\n"
        "围绕本次整理的核心素材，卓蔚宝贝（我们）将结合家庭反馈持续推进后续支持。\n\n"
        "---\n"
        "## 待核实与发布提醒\n"
        "- 当前为离线占位输出，请在启用实时大模型后生成完整稿件。\n"
    )
    return {
        "mode": "offline_v2_skill2",
        "model": "offline",
        "article_type": normalized_type,
        "article_type_label": type_label,
        "references_used": loaded_ids,
        "article_md": offline_article,
        "elapsed_sec": round(time.time() - t0, 2),
        "usage": {},
    }


def run_skill3_article_editor(
    *,
    project_root: Path,
    draft_md: str,
    article_type: str = "news",
    fact_anchors: str = "",
    material_pack_md: str = "",
    live: bool = True,
) -> dict[str, Any]:
    """Run Skill ③ (Article Editor): lightweight editorial refinement to eliminate fact-listing."""

    _load_dotenv_if_needed(project_root)
    guardrails = PromptGuardrailStore(project_root / "configs" / "prompt_guardrails.json")
    skill_md = _load_skill_body(project_root / "skills" / "article-editor" / "SKILL.md")
    org_block = guardrails.build_org_identity_block("zh")

    normalized_type, type_label = _normalize_article_type(article_type)
    anchor_parts: list[str] = []
    if fact_anchors.strip():
        anchor_parts.append(fact_anchors.strip())
    else:
        if material_pack_md.strip():
            role_table = _build_character_fact_anchors(material_pack_md)
            if role_table:
                anchor_parts.append(f"人物-事实归属速查：\n{role_table}")
        anchor_parts.append(_extract_fact_anchors_from_draft(draft_md))
    anchors_text = "\n\n".join(part for part in anchor_parts if part)

    system_prompt = f"{org_block}\n\n{skill_md}"
    user_msg = (
        f"【稿件类型】{type_label}\n\n"
        f"【不可改破的事实与边界锚点】\n{anchors_text}\n\n"
        f"【待加工初稿】\n{draft_md}"
    )

    t0 = time.time()
    offline_locked = os.getenv("ZHUOWEI_OFFLINE_ONLY", "").lower() in ("1", "true", "yes")
    api_key, base_url, model = _resolve_live_credentials()

    if live and not offline_locked and api_key:
        from openai import OpenAI

        client = OpenAI(api_key=api_key, base_url=base_url or None, timeout=180.0, max_retries=0)
        content, usage = _call_chat_streaming(
            client=client,
            model=model,
            system_prompt=system_prompt,
            user_msg=user_msg,
            temperature=0.3,
            disable_thinking=True,
        )
        if content.startswith("```markdown") and content.endswith("```"):
            content = content[len("```markdown") : -3].strip()
        return {
            "mode": "live_v2_skill3",
            "model": model,
            "article_type": normalized_type,
            "article_type_label": type_label,
            "article_md": content,
            "elapsed_sec": round(time.time() - t0, 2),
            "usage": usage,
        }

    offline_edited = (
        f"{draft_md.strip()}\n\n"
        f"<!-- offline_v2_skill3:{normalized_type} -->"
    )
    return {
        "mode": "offline_v2_skill3",
        "model": "offline",
        "article_type": normalized_type,
        "article_type_label": type_label,
        "article_md": offline_edited,
        "elapsed_sec": round(time.time() - t0, 2),
        "usage": {},
    }
