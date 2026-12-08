from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from zhuowei_workbench.domain import AssetImage, CanonicalArticle, CanonicalParagraph, FactAtom
from zhuowei_workbench.grounding import evaluate_image_eligibility_for_channel, select_images_for_channel
from zhuowei_workbench.model_client import (
    OfflineDeterministicModelClient,
    OpenAICompatibleModelClient,
    normalize_weibo_draft,
    resolve_weibo_mode,
)
from zhuowei_workbench.pipeline import WorkbenchService
from zhuowei_workbench.prompt_isolation import PromptGuardrailStore
from zhuowei_workbench.store import WorkbenchStore

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONFIGS_DIR = PROJECT_ROOT / "configs"


class TestWeiboIntegrationAndPhotoGate(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["ZHUOWEI_OFFLINE_ONLY"] = "1"

    def _make_img(
        self,
        image_id: str,
        filename: str,
        *,
        scene_type: str = "materials",
        width: int = 1080,
        height: int = 1440,
        approval_status: str = "APPROVED",
        has_clear_face: bool = False,
        micro_label: str = "",
        nearby_caption_hint: str = "",
        visual_summary: str = "",
    ) -> AssetImage:
        return AssetImage(
            image_id=image_id,
            project_id="proj_wb",
            filename=filename,
            file_path=f"/tmp/{filename}",
            width=width,
            height=height,
            scene_type=scene_type,
            approval_status=approval_status,  # type: ignore[arg-type]
            has_clear_face=has_clear_face,
            micro_label=micro_label,
            nearby_caption_hint=nearby_caption_hint,
            visual_summary=visual_summary,
        )

    def test_three_tier_photo_eligibility_gate_for_weibo(self) -> None:
        article = CanonicalArticle(
            title="夜间陪护家长访谈手记",
            summary="整理多位Dravet家庭夜间观察痛点与复诊记录建议。",
            publish_date="2026-12-08",
            paragraphs=[CanonicalParagraph(paragraph_id="p_01", order=1, heading="要点", text="夜间观察与复诊记录细节。")],
        )
        images = [
            self._make_img("img_qr", "wechat_qrcode.png", micro_label="扫码关注公众号二维码"),
            self._make_img("img_chat", "chat_01.png", nearby_caption_hint="微信聊天记录截图"),
            self._make_img("img_banner", "divider.png", width=800, height=60),
            self._make_img("img_pending", "pending.jpg", scene_type="venue_overview", approval_status="PENDING"),
            self._make_img("img_face", "kid.jpg", scene_type="group_photo", has_clear_face=True, approval_status="APPROVED"),
            self._make_img("img_info", "care_card.png", scene_type="materials", visual_summary="三步观察信息长图"),
            self._make_img("img_venue", "hall.jpg", scene_type="venue_overview", visual_summary="研讨会空镜现场"),
        ]

        report_story: dict = {}
        seq_story = select_images_for_channel(
            "weibo",
            article,
            images,
            content_style="interview_journal",
            report_out=report_story,
        )
        selected_ids_story = [it["image_id"] for it in seq_story]
        self.assertEqual(selected_ids_story, ["img_info", "img_venue"])
        blocked_ids_story = {b["image_id"] for b in report_story["blocked"]}
        self.assertEqual(blocked_ids_story, {"img_qr", "img_chat", "img_banner", "img_pending", "img_face"})
        self.assertEqual(seq_story[0]["eligibility"], "allow")
        self.assertEqual(seq_story[0]["role"], "recommended_cover")

        # On event_report, an approved non-minor speaker/group_photo passes into "review" with review_note
        speaker_ok = self._make_img(
            "img_speaker",
            "speaker.jpg",
            scene_type="speaker",
            has_clear_face=True,
            approval_status="APPROVED",
            visual_summary="研讨会专家发言现场",
        )
        verdict_event = evaluate_image_eligibility_for_channel(speaker_ok, channel="weibo", content_style="event_report")
        self.assertEqual(verdict_event["decision"], "review")

        report_event: dict = {}
        seq_event = select_images_for_channel(
            "weibo",
            article,
            [images[5], speaker_ok],
            content_style="event_report",
            report_out=report_event,
        )
        self.assertEqual([it["image_id"] for it in seq_event], ["img_info", "img_speaker"])
        self.assertEqual(seq_event[1]["eligibility"], "review")
        self.assertIn("不含未授权患儿正脸", seq_event[1]["review_note"])
        self.assertEqual(len(report_event["review_needed"]), 1)

    def test_weibo_normalization_strips_banned_supertopic_and_flags_overflow(self) -> None:
        article = CanonicalArticle(
            title="Dravet在研新药进展",
            summary="STK-001已获受理，贝卡色林已在招募，EPX-100即将招募。",
            publish_date="2026-12-08",
            paragraphs=[CanonicalParagraph(paragraph_id="p_01", order=1, heading="进展", text="三款药物处于不同阶段。")],
        )
        dirty = {
            "channel": "weibo",
            "title": "进展速览",
            "blocks": [
                {
                    "block_type": "paragraph",
                    "text": "【截至2026年】" + ("这是一段故意写得很长很长的内容用来测试超过一百三十六字符折叠线检测的句子" * 4) + " #癫痫[超话]#",
                    "source_paragraph_ids": ["p_01"],
                }
            ],
            "hashtags": ["癫痫[超话]", "Dravet综合征", "罕见病新药", "多余话题"],
            "review_flags": [],
        }
        norm = normalize_weibo_draft(dirty, article=article, content_style="medical_briefing")
        self.assertEqual(norm["hashtags"], ["Dravet综合征", "罕见病新药"])
        self.assertNotIn("癫痫[超话]", norm["blocks"][0]["text"])
        joined_flags = "\n".join(norm["review_flags"])
        self.assertIn("超话合规拦截", joined_flags)
        self.assertIn("140字折叠线", joined_flags)

    def test_workbench_pipeline_weibo_respects_fold_budget_across_styles_and_photo_gate(self) -> None:
        for style_id in ("medical_briefing", "care_handbook", "interview_journal", "event_report"):
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
                tmp_path = Path(tmp)
                store = WorkbenchStore(tmp_path / "wb.sqlite3")
                guardrails = PromptGuardrailStore(CONFIGS_DIR / "prompt_guardrails.json")
                service = WorkbenchService(
                    store=store,
                    model_client=OfflineDeterministicModelClient(guardrails),
                    storage_dir=tmp_path / "storage",
                    configs_dir=CONFIGS_DIR,
                )
                proj = service.create_project(name=f"WB {style_id}", content_style=style_id)
                service.ingest_from_files_or_text(
                    proj.project_id,
                    raw_title="Dravet综合征专题资料",
                    raw_text="STK-001已获受理，贝卡色林已在招募，EPX-100即将招募。\n日常照护需结合主治医生评估制定方案。",
                    input_mode="confirmed",
                )
                # Inject one unsafe minor-face photo and one QR photo so all photos get blocked on sensitive styles
                store.replace_project_images(
                    proj.project_id,
                    [
                        AssetImage(
                            image_id="img_qr_1",
                            project_id=proj.project_id,
                            filename="gongzhonghao_qrcode.png",
                            file_path=str(tmp_path / "qr.png"),
                            width=600,
                            height=600,
                            scene_type="materials",
                            micro_label="文末关注公众号二维码",
                        ),
                        AssetImage(
                            image_id="img_face_1",
                            project_id=proj.project_id,
                            filename="child_front.jpg",
                            file_path=str(tmp_path / "child.jpg"),
                            width=800,
                            height=600,
                            scene_type="group_photo",
                            has_clear_face=True,
                            approval_status="APPROVED",
                            nearby_caption_hint="患儿正脸照片",
                        ),
                    ]
                )
                drafts = service.generate_channel_drafts(proj.project_id, channels=["weibo"])
                wb = drafts["weibo"].payload
                first_para = next(
                    b["text"]
                    for b in wb["blocks"]
                    if b["block_type"] not in ("disclaimer", "image", "video", "divider")
                )
                tags = wb["hashtags"]
                self.assertEqual(len(tags), 2)
                self.assertFalse(any("癫痫" in t and "超话" in t for t in tags))
                first_screen = f"{first_para} " + " ".join(f"#{t}#" for t in tags)
                self.assertLessEqual(len(first_screen), 136, f"{style_id} exceeded 136 chars: {first_screen}")
                flags_text = "\n".join(wb["review_flags"])
                self.assertIn("dravet.cn", flags_text)
                self.assertIn("图片准入拦截", flags_text)
                self.assertEqual(wb["image_sequence"], [])

    def test_weibo_mode_files_and_base_skill_exist(self) -> None:
        wb_dir = PROJECT_ROOT / "skills" / "weibo-writer"
        base_text = (wb_dir / "SKILL.md").read_text(encoding="utf-8")
        self.assertGreater(len(base_text), 500)
        self.assertNotIn("T1", base_text)
        self.assertNotIn("结尾用 1 句轻量互动问句", base_text)

        for mode_name in ("paper_digest", "pipeline_brief", "care_checklist", "story_excerpt", "advocacy_node"):
            mode_file = wb_dir / "modes" / f"{mode_name}.md"
            self.assertTrue(mode_file.exists(), f"Missing mode prompt file: {mode_file}")
            self.assertGreater(len(mode_file.read_text(encoding="utf-8")), 300)

    def test_resolve_weibo_mode_routes_all_five_modes(self) -> None:
        paper_article = CanonicalArticle(
            title="高温天气为什么可能影响Dravet患儿的癫痫发作？",
            summary="Aledo-Serrano et al. 发表于 DMCN 期刊的定性研究梳理了22位受访照护者报告的热浪诱因。",
            publish_date="2026-12-08",
            paragraphs=[
                CanonicalParagraph(
                    paragraph_id="p_01",
                    order=1,
                    heading="01｜研究怎么开展",
                    text="该研究团队对22位受访家庭开展访谈研究，因属小样本定性研究，未实测脑电数据。",
                )
            ],
            fact_atoms=[
                FactAtom(fact_id="f_01", category="clinical", statement="DMCN 2026 定性研究显示高温暴露可能增加发作波动。", source_paragraph_id="p_01")
            ],
        )
        pipeline_article = CanonicalArticle(
            title="Dravet在研新药国内引进进展",
            summary="STK-001 临床申请获受理，贝卡色林正在招募中，EPX-100 即将招募。",
            publish_date="2026-12-08",
            paragraphs=[
                CanonicalParagraph(
                    paragraph_id="p_01",
                    order=1,
                    heading="进展",
                    text="STK-001 (NCT04442295) 临床Ⅲ期研究与贝卡色林处于不同阶段。",
                )
            ],
        )
        mixed_paper_article = CanonicalArticle(
            title="SCN1A基因治疗双AAV载体机制研究",
            summary="Epilepsia 期刊发表小鼠模型研究探讨 STK-001 之外的递送机制，样本量为18只实验鼠。",
            publish_date="2026-12-08",
            paragraphs=[
                CanonicalParagraph(
                    paragraph_id="p_01",
                    order=1,
                    heading="机制文献",
                    text="本研究发表于国际期刊（DOI 10.1111/test），属动物实验机制研究，尚处临床前阶段。",
                )
            ],
        )
        self.assertEqual(resolve_weibo_mode("medical_briefing", paper_article), "paper_digest")
        self.assertEqual(resolve_weibo_mode("medical_briefing", pipeline_article), "pipeline_brief")
        self.assertEqual(resolve_weibo_mode("medical_briefing", mixed_paper_article), "paper_digest")
        self.assertEqual(resolve_weibo_mode("care_handbook", paper_article), "care_checklist")
        self.assertEqual(resolve_weibo_mode("interview_journal", paper_article), "story_excerpt")
        self.assertEqual(resolve_weibo_mode("event_report", paper_article), "advocacy_node")

    def test_weibo_paper_digest_relaxes_length_strips_viral_assumptions_and_tags(self) -> None:
        guardrails = PromptGuardrailStore(CONFIGS_DIR / "prompt_guardrails.json")
        offline = OfflineDeterministicModelClient(guardrails)
        paper_article = CanonicalArticle(
            title="高温天气为什么可能影响Dravet患儿的癫痫发作？",
            summary="西班牙团队在 DMCN 发表针对 22 位 Dravet 综合征照护者的定性研究，分析非感染性高温暴露与发作波动关联。",
            publish_date="2026-12-08",
            paragraphs=[
                CanonicalParagraph(
                    paragraph_id="p_01",
                    order=1,
                    heading="研究开展",
                    text="研究团队在 DMCN 期刊开展定性访谈研究。",
                ),
                CanonicalParagraph(
                    paragraph_id="p_02",
                    order=2,
                    heading="核心发现",
                    text="空调房温差、热浪与偏热洗浴环境均被受访者频繁提及，多数家庭采取物理降温与避热习惯。",
                ),
            ],
            fact_atoms=[
                FactAtom(
                    fact_id="f_01",
                    category="clinical",
                    statement="DMCN 2026 定性研究分析了22位照护者报告的非感染性高温诱因",
                    source_paragraph_id="p_01",
                ),
                FactAtom(
                    fact_id="f_02",
                    category="clinical",
                    statement="持续热浪与冷热温差可能伴随发作频次上升，但未测脑电数据",
                    source_paragraph_id="p_02",
                ),
            ],
        )
        draft = offline.generate_channel_draft(
            channel="weibo",
            channel_spec={"id": "weibo", "name": "微博", "language": "zh"},
            article=paper_article,
            images=[],
            system_prompt="test",
            content_style="medical_briefing",
        )
        body_texts = [b["text"] for b in draft["blocks"] if b["block_type"] not in ("disclaimer", "image", "video", "divider")]
        joined_body = "\n".join(body_texts)
        tags_str = " ".join(f"#{t}#" for t in draft["hashtags"])
        full_len = len(f"{joined_body} {tags_str}".strip())
        self.assertGreaterEqual(full_len, 160)
        self.assertLessEqual(full_len, 280)
        self.assertEqual(draft["hashtags"], ["Dravet综合征"])
        self.assertNotIn("罕见病新药", draft["hashtags"])
        self.assertNotIn("！", joined_body)
        self.assertNotIn("转发", joined_body)
        self.assertFalse(joined_body.rstrip().endswith(("？", "?")))
        flags_joined = "\n".join(draft["review_flags"])
        self.assertIn("paper_digest", flags_joined)
        self.assertIn("dravet.cn", flags_joined)
        self.assertNotIn("140字折叠线", flags_joined)

        # 200-char calm paper digest should NOT trigger fold-line warning, and keeps empty tags to 1 calm tag
        calm_200 = {
            "channel": "weibo",
            "title": "文献速读",
            "blocks": [
                {
                    "block_type": "paragraph",
                    "text": "【文献速读｜DMCN 2026】西班牙团队针对22位Dravet综合征照护者的定性研究梳理了非感染性高温暴露与发作波动的关联。",
                    "source_paragraph_ids": ["p_01"],
                },
                {
                    "block_type": "paragraph",
                    "text": "受访家庭普遍报告热浪、温差与偏热洗浴环境伴随发作变化。该研究属小样本定性访谈，未纳入脑电或体温实测数据。",
                    "source_paragraph_ids": ["p_02"],
                },
            ],
            "hashtags": ["Dravet综合征", "癫痫[超话]"],
            "review_flags": [],
        }
        norm_calm = normalize_weibo_draft(calm_200, article=paper_article, content_style="medical_briefing")
        self.assertEqual(norm_calm["hashtags"], ["Dravet综合征"])
        norm_calm_flags = "\n".join(norm_calm["review_flags"])
        self.assertIn("超话合规拦截", norm_calm_flags)
        self.assertNotIn("140字折叠线", norm_calm_flags)
        self.assertNotIn("论文导读篇幅", norm_calm_flags)
        self.assertNotIn("去传播腔", norm_calm_flags)

        # Over-length (>280) or viral phrasing triggers paper-specific checks
        viral_over = {
            "channel": "weibo",
            "title": "文献速读",
            "blocks": [
                {
                    "block_type": "paragraph",
                    "text": "【文献速读】" + ("科研人员分析了高温环境对发作的影响与日常护理边界。" * 10) + "转发让更多人知道！你家最怕哪种高温？",
                    "source_paragraph_ids": ["p_01"],
                }
            ],
            "hashtags": [],
            "review_flags": [],
        }
        norm_viral = normalize_weibo_draft(viral_over, article=paper_article, content_style="medical_briefing")
        norm_viral_flags = "\n".join(norm_viral["review_flags"])
        self.assertIn("论文导读篇幅", norm_viral_flags)
        self.assertIn("去传播腔", norm_viral_flags)
        self.assertEqual(norm_viral["hashtags"], ["Dravet综合征"])

    def test_weibo_care_checklist_allows_up_to_180_and_story_avoids_forced_question(self) -> None:
        guardrails = PromptGuardrailStore(CONFIGS_DIR / "prompt_guardrails.json")
        offline = OfflineDeterministicModelClient(guardrails)
        sample_article = CanonicalArticle(
            title="夜间陪护观察手记",
            summary="记录发作时长与体温变化，方便复诊时和主治医生对齐边界。",
            publish_date="2026-12-08",
            paragraphs=[CanonicalParagraph(paragraph_id="p_01", order=1, heading="观察", text="家长坚持手工记录发作节律。")],
        )

        # care_checklist allows <=180 chars without warning, flags >180
        care_160 = {
            "channel": "weibo",
            "title": "照护清单",
            "blocks": [
                {
                    "block_type": "paragraph",
                    "text": "【夜间照护｜看清3条边界】1.记录发作时长与诱因；2.确认急救用药门槛；3.家长自用退热药或监测数值仅为个体经验，因人而异，切勿作判断标准。你家最关心哪步？",
                    "source_paragraph_ids": ["p_01"],
                }
            ],
            "hashtags": ["Dravet综合征", "儿童癫痫照护"],
            "review_flags": [],
        }
        care_ok = normalize_weibo_draft(care_160, article=sample_article, content_style="care_handbook")
        self.assertNotIn("140字折叠线", "\n".join(care_ok["review_flags"]))

        care_195 = {
            "channel": "weibo",
            "title": "照护清单",
            "blocks": [
                {
                    "block_type": "paragraph",
                    "text": care_160["blocks"][0]["text"] + ("补充超长冗余操作步骤用来触发一百八十字符校验阈值。" * 4),
                    "source_paragraph_ids": ["p_01"],
                }
            ],
            "hashtags": ["Dravet综合征", "儿童癫痫照护"],
            "review_flags": [],
        }
        care_flagged = normalize_weibo_draft(care_195, article=sample_article, content_style="care_handbook")
        self.assertIn("140字折叠线", "\n".join(care_flagged["review_flags"]))

        # story_excerpt and pipeline_brief avoid forced questions; advocacy_node keeps sharing CTA
        story_draft = offline.generate_channel_draft(
            channel="weibo",
            channel_spec={"id": "weibo", "name": "微博", "language": "zh"},
            article=sample_article,
            images=[],
            system_prompt="test",
            content_style="interview_journal",
        )
        story_body = story_draft["blocks"][0]["text"]
        self.assertNotIn("？", story_body)
        self.assertNotIn("勇敢", story_body)

        pipeline_article = CanonicalArticle(
            title="引进进展",
            summary="STK-001 临床申请获受理，贝卡色林正在招募中。",
            publish_date="2026-12-08",
            paragraphs=[CanonicalParagraph(paragraph_id="p_01", order=1, heading="进展", text="多款在研药物推进中。")],
        )
        pipe_draft = offline.generate_channel_draft(
            channel="weibo",
            channel_spec={"id": "weibo", "name": "微博", "language": "zh"},
            article=pipeline_article,
            images=[],
            system_prompt="test",
            content_style="medical_briefing",
        )
        self.assertNotIn("？", pipe_draft["blocks"][0]["text"])

        adv_draft = offline.generate_channel_draft(
            channel="weibo",
            channel_spec={"id": "weibo", "name": "微博", "language": "zh"},
            article=sample_article,
            images=[],
            system_prompt="test",
            content_style="event_report",
        )
        self.assertIn("转发", adv_draft["blocks"][0]["text"])

    def test_live_weibo_prompt_injects_only_matched_mode_without_cross_contamination(self) -> None:
        captured_prompts: list[str] = []
        guardrails = PromptGuardrailStore(CONFIGS_DIR / "prompt_guardrails.json")
        fallback = OfflineDeterministicModelClient(guardrails)
        live_client = OpenAICompatibleModelClient.__new__(OpenAICompatibleModelClient)
        live_client.fallback = fallback
        live_client.text_model = "dummy-text"
        live_client.kernel = None

        def _fake_chat_json(*, system_prompt: str, user_content: object, model: str, disable_thinking: bool = True) -> dict:
            captured_prompts.append(str(user_content))
            return {
                "channel": "weibo",
                "title": "测试草稿",
                "alternative_titles": [],
                "summary": "摘要",
                "blocks": [
                    {
                        "block_type": "paragraph",
                        "text": "【文献速读｜DMCN 2026】西班牙团队发表关于Dravet综合征非感染性高温诱因的定性研究，受访者反馈热浪与温差关联发作波动。属小样本访谈，未纳入脑电实测数据。",
                        "source_paragraph_ids": ["p_01"],
                    }
                ],
                "hashtags": ["Dravet综合征"],
                "review_flags": [],
            }

        live_client._chat_json = _fake_chat_json  # type: ignore[method-assign]

        paper_article = CanonicalArticle(
            title="高温诱因论文",
            summary="DMCN 2026 发表定性研究，样本量22位照护者。",
            publish_date="2026-12-08",
            paragraphs=[CanonicalParagraph(paragraph_id="p_01", order=1, heading="研究", text="期刊文献访谈研究。")],
        )
        live_client.generate_channel_draft(
            channel="weibo",
            channel_spec={"id": "weibo", "name": "微博", "language": "zh", "rule_basis": "base", "target_length": "old"},
            article=paper_article,
            images=[],
            system_prompt="sys",
            content_style="medical_briefing",
        )
        self.assertEqual(len(captured_prompts), 1)
        paper_prompt = captured_prompts[0]
        self.assertIn("微博场景子模式：学术论文 / 科研解读（`paper_digest`）", paper_prompt)
        self.assertIn("冷静文献速读卡 / 科研笔记体", paper_prompt)
        self.assertNotIn("微博场景子模式：活动回顾与国际知晓日倡导", paper_prompt)
        self.assertNotIn("微博场景子模式：在研新药", paper_prompt)
        self.assertNotIn("微博场景子模式：家庭访谈与照护手记", paper_prompt)
        self.assertNotIn("唯一强“传播向”形态", paper_prompt)

        event_article = CanonicalArticle(
            title="国际知晓日研讨会回顾",
            summary="公益伙伴与家长代表展开对话。",
            publish_date="2026-12-08",
            paragraphs=[CanonicalParagraph(paragraph_id="p_01", order=1, heading="倡导", text="多方交流支持家庭。")],
        )
        live_client.generate_channel_draft(
            channel="weibo",
            channel_spec={"id": "weibo", "name": "微博", "language": "zh", "rule_basis": "base", "target_length": "old"},
            article=event_article,
            images=[],
            system_prompt="sys",
            content_style="event_report",
        )
        self.assertEqual(len(captured_prompts), 2)
        event_prompt = captured_prompts[1]
        self.assertIn("微博场景子模式：活动回顾与国际知晓日倡导（`advocacy_node`）", event_prompt)
        self.assertIn("唯一强“传播向”形态", event_prompt)
        self.assertNotIn("微博场景子模式：学术论文 / 科研解读", event_prompt)
        self.assertNotIn("微博场景子模式：在研新药", event_prompt)
        self.assertNotIn("冷静文献速读卡 / 科研笔记体", event_prompt)


if __name__ == "__main__":
    unittest.main()
