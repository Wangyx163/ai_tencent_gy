"""Bounded 2-round autonomous Generator -> Editorial Critic -> Skill Refinement loop for XHS/Douyin/Weibo + Edge-TTS check."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from zhuowei_workbench.domain import AssetImage, CanonicalArticle, ChannelBlock, ChannelDraft
from zhuowei_workbench.model_client import build_model_client_from_env
from zhuowei_workbench.pipeline import blocks_to_markdown
from zhuowei_workbench.prompt_isolation import PromptGuardrailStore
from zhuowei_workbench.v2_content_engine import _load_dotenv_if_needed
from zhuowei_workbench.voiceover import extract_spoken_script, synthesize_edge_tts_mp3

TARGET_CHANNELS = ("xiaohongshu", "douyin", "weibo")


def _load_snapshot_samples() -> list[tuple[str, CanonicalArticle, list[AssetImage]]]:
    snap_raw = (PROJECT_ROOT / "web" / "scripts" / "snapshot.js").read_text(encoding="utf-8")
    prefix = "window.__SNAPSHOT__ = "
    idx = snap_raw.find(prefix)
    if idx == -1:
        raise RuntimeError("Could not parse snapshot.js")
    json_str = snap_raw[idx + len(prefix) :].strip().rstrip(";")
    data = json.loads(json_str)

    samples: list[tuple[str, CanonicalArticle, list[AssetImage]]] = []
    for key, label in (("primary", "SampleA_医疗进展"), ("scenarioB", "SampleB_夜间陪护访谈")):
        src = data if key == "primary" else data["scenarioB"]
        can = CanonicalArticle(**src["artifacts"]["canonical"])
        imgs = [
            AssetImage(
                image_id=im["image_id"],
                project_id=src["project"]["project_id"],
                filename=im["filename"],
                file_path=im.get("file_path", ""),
                width=int(im.get("width", 0) or 0),
                height=int(im.get("height", 0) or 0),
                scene_type=im.get("scene_type", "general"),
                visual_summary=im.get("visual_summary", ""),
                micro_label=im.get("micro_label", ""),
                approval_status=im.get("approval_status", "APPROVED"),
            )
            for im in src.get("images", [])
        ]
        samples.append((label, can, imgs))
    return samples


def _critic_evaluate_round(
    client: Any,
    *,
    round_num: int,
    drafts_summary: list[dict[str, Any]],
) -> dict[str, Any]:
    critic_system = (
        "你是一位严苛的资深新媒体内容总监兼罕见病公益伦理审校专家。"
        "你必须站在独立第三方视角挑刺：重点检查是否出现自说自话的公式化AI腔、"
        "是否真的符合各平台（小红书/抖音/微博）的原生阅读节奏和产品机制、"
        "是否忠实原稿事实、是否守住医疗和隐私红线。"
        "严格输出JSON，不得输出Markdown代码块外多余文字。"
    )
    user_msg = (
        f"请审阅第 {round_num} 轮生成的 3 个平台草稿（每个平台含 1 篇科研进展 + 1 篇夜间访谈故事），并分别按 5 个维度打分（1-10分，整数或0.5精度）及给出具体可执行的 Skill 改进建议。\n"
        "请只输出严格合法的纯 JSON（字符串内部严禁出现未转义英文双引号，如需引号请改用中文引号「」）：\n"
        '{"scores": {"xiaohongshu": {"platform_fit": 8.0, "accuracy": 9.0, "story_rhythm": 8.0, "anti_ai": 8.0, "safety": 9.5, "avg": 8.5, "flaws": ["具体缺点1"], "skill_patch": "需要写入 skills/xiaohongshu-writer/SKILL.md 的具体硬性规则（1-3条，用\\n分隔）"}, '
        '"douyin": {"platform_fit": 8.0, "accuracy": 9.0, "story_rhythm": 8.0, "anti_ai": 8.0, "safety": 9.5, "avg": 8.5, "flaws": ["..."], "skill_patch": "..."}, '
        '"weibo": {"platform_fit": 8.0, "accuracy": 9.0, "story_rhythm": 8.0, "anti_ai": 8.0, "safety": 9.5, "avg": 8.5, "flaws": ["..."], "skill_patch": "..."}}, '
        '"overall_comment": "一句话总结本轮质量"}\n\n'
        f"本轮待审稿件：\n{json.dumps(drafts_summary, ensure_ascii=False)}"
    )
    resp = client._client.chat.completions.create(
        model=client.text_model,
        messages=[
            {"role": "system", "content": critic_system},
            {"role": "user", "content": user_msg},
        ],
        temperature=0.2,
        response_format={"type": "json_object"},
    )
    raw_txt = (resp.choices[0].message.content or "").strip()
    start, end = raw_txt.find("{"), raw_txt.rfind("}")
    if start != -1 and end > start:
        raw_txt = raw_txt[start : end + 1]
    return json.loads(raw_txt)


def _append_skill_refinement(channel: str, patch_text: str) -> None:
    clean_patch = (patch_text or "").strip()
    if not clean_patch:
        return
    skill_path = PROJECT_ROOT / "skills" / f"{channel}-writer" / "SKILL.md"
    existing = skill_path.read_text(encoding="utf-8")
    marker = "## 四、自主迭代补充规范（Critic 审校修正）"
    addition = f"\n\n{marker}\n{clean_patch}\n"
    if marker in existing:
        existing = existing.split(marker)[0].rstrip() + addition
    else:
        existing = existing.rstrip() + addition
    skill_path.write_text(existing, encoding="utf-8")


def main() -> int:
    _load_dotenv_if_needed(PROJECT_ROOT)
    guardrails = PromptGuardrailStore(PROJECT_ROOT / "configs" / "prompt_guardrails.json")
    specs_raw = json.loads((PROJECT_ROOT / "configs" / "channel_specs.json").read_text(encoding="utf-8"))
    specs = {c["id"]: c for c in specs_raw["channels"]}

    client = build_model_client_from_env(guardrails)
    if client.provider_name == "offline_deterministic":
        print("NO_LIVE_API_KEY: skipping live 2-round refinement")
        return 1

    samples = _load_snapshot_samples()
    report: dict[str, Any] = {
        "model": client.text_model,
        "provider": client.provider_name,
        "rounds": [],
        "edge_tts": {},
    }

    for round_num in (1, 2):
        t0 = time.time()
        round_items: list[dict[str, Any]] = []
        raw_drafts_store: dict[str, ChannelDraft] = {}

        for label, canonical, imgs in samples:
            for ch in TARGET_CHANNELS:
                spec = specs[ch]
                sys_prompt = guardrails.build_isolated_system_prompt(
                    task_role=f"{spec['name']}内容改编主编",
                    language="zh",
                )
                raw = client.generate_channel_draft(
                    channel=ch,
                    channel_spec=spec,
                    article=canonical,
                    images=imgs,
                    system_prompt=sys_prompt,
                )
                blks = [ChannelBlock(**b) if isinstance(b, dict) else b for b in raw.get("blocks", [])]
                draft = ChannelDraft(
                    channel=ch,
                    title=str(raw.get("title") or canonical.title),
                    alternative_titles=list(raw.get("alternative_titles") or []),
                    summary=str(raw.get("summary") or ""),
                    blocks=blks,
                    body_markdown=blocks_to_markdown(blks, hashtags=list(raw.get("hashtags") or [])),
                    hashtags=list(raw.get("hashtags") or []),
                    cover_text_suggestion=str(raw.get("cover_text_suggestion") or ""),
                )
                raw_drafts_store[f"{label}:{ch}"] = draft
                round_items.append(
                    {
                        "sample": label,
                        "channel": ch,
                        "title": draft.title,
                        "alternative_titles": draft.alternative_titles,
                        "cover_text_suggestion": draft.cover_text_suggestion,
                        "body_markdown": draft.body_markdown,
                    }
                )

        critic = _critic_evaluate_round(client, round_num=round_num, drafts_summary=round_items)
        elapsed = round(time.time() - t0, 2)
        report["rounds"].append(
            {
                "round": round_num,
                "elapsed_sec": elapsed,
                "critic": critic,
                "samples": round_items,
            }
        )
        print(f"Round {round_num} done in {elapsed}s: overall={critic.get('overall_comment', '')}")
        scores = critic.get("scores") or {}
        for ch in TARGET_CHANNELS:
            ch_score = scores.get(ch) or {}
            print(f"  [{ch}] avg={ch_score.get('avg')} flaws={ch_score.get('flaws')}")
            if round_num == 1 and ch_score.get("skill_patch"):
                _append_skill_refinement(ch, str(ch_score["skill_patch"]))
                print(f"  -> Applied skill_patch to skills/{ch}-writer/SKILL.md")

        # On Round 2, test real Edge-TTS synthesis on Sample A Douyin spoken script
        if round_num == 2:
            dy_draft = raw_drafts_store.get("SampleA_医疗进展:douyin")
            if dy_draft:
                spoken = extract_spoken_script(dy_draft)
                mp3_out = PROJECT_ROOT / "var" / "evals" / "douyin_sample_a.mp3"
                try:
                    tts_res = synthesize_edge_tts_mp3(text=spoken, out_path=mp3_out)
                    tts_res["spoken_script"] = spoken
                    report["edge_tts"] = tts_res
                    print(f"Edge-TTS verified: {tts_res['audio_bytes']} bytes -> {mp3_out}")
                except Exception as exc:
                    report["edge_tts"] = {"ok": False, "error": str(exc), "spoken_script": spoken}
                    print(f"Edge-TTS failed: {exc}")

    out_path = PROJECT_ROOT / "var" / "evals" / "social_skill_refinement_report.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved report to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
