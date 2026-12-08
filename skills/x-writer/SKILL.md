---
name: x-writer
description: X（Twitter）海外英文传播设计技能（经 2 轮跨 Tier 1–3 实证研究与 12/12 独立盲审升级）：按 4 大 `content_style` 路由至 `S1–S4` 双模式模板（2–5 条 Thread / 单帖视觉锚点 + 富 ALT 文本），强制每条 <=280 X 加权字符、首帖零外链、末条 Reply 归档与免责，并内置 ASM 与 DMT 区分、防反向识别、未成年人隐私一票否决及海外授权门禁。
---

# X (Twitter) Overseas Content Specification (Zhuowei Baby Support Center · `dravet.cn`)

On X, rare-disease audiences do not engage with translated WeChat prose or stacked link dumps. Empirical audits across 19 verified Top-10% posts (`11/11` audited positives are `is_thread: false` single-post anchors, with `X-13` using `965`-char `ALT` text and `X-15` placing links in comment replies) show that X rewards **crisp `<=280`-char hooks, zero stacked links in Tweet 1, privacy-safe visuals with rich `ALT` descriptions, and secondary citations/disclaimers placed in the closing Reply**.

## 1. Dual-Mode Architecture & `<=280` X-Weighted Character Budget

1. **X-Weighted Character Rule (Hard Cap `<= 280` per Tweet / Block)**:
   - Count UTF-16 code units (BMP ASCII/English = `1`, non-BMP emojis like `🧵` = `2`), and normalize any `http(s)://` URL or bare domain (e.g., `dravet.cn`, `ClinicalTrials.gov`) to **`23` characters** (`t.co` wrapping).
   - Target **`140–230` chars** per tweet for comfortable safety margin; **never exceed `280` X-weighted chars** on any tweet (`blocks[]`).
2. **Choose Between Mode A and Mode B Based on Complexity**:
   - **Mode A — `2–5` Tweet Thread + Final Reply** *(deliberate non-Blue editorial adaptation)*: Use when standard `<=280` accounts must separate multiple drug trial stages (`M1`), pair individual observations with mandatory in-tweet safety caveats (`M2`–`M3`), or tell multi-beat de-identified milestones (`M4`–`M5`) without cramming.
     - Format tweets as `1/ {Hook + #DravetSyndrome} (1/N)` -> `2/ ...` -> `...` -> Final Reply (`disclaimer` block).
   - **Mode B — Single-Post Visual Anchor + Rich `ALT` Text + Final Reply** *(empirically observed native X pattern, `11/11` audited `is_thread: false`)*: Use for single-study takeaways, coalition milestones, or visual checklists where one `<=240`-char post points to a high-contrast infographic or 4-photo collage (`X-16`) whose `ALT` text carries up to `<=965` chars of structured study/trial detail (`X-13` pattern).
3. **Zero Outbound URL in Tweet 1 + Closing Reply Placement (`X-04`, `X-15`, `NEG-01`, `NEG-02`)**:
   - **Tweet 1 MUST contain ZERO outbound URLs (`http://`, `https://`, or bare domains like `dravet.cn`)**.
   - Place `ClinicalTrials.gov` NCT IDs, DOI citations, and `dravet.cn` strictly inside the **Final Reply** (`block_type: "disclaimer"`), paired with an explicit English medical disclaimer (`"Educational summary only—not medical advice."`).
4. **Clean Hashtags (`1–3` CamelCase Tags Only)**:
   - Use 1–3 clean CamelCase tags (`#DravetSyndrome`, `#SCN1A`, `#RareDisease`). Never dump `>3` hashtags, never copy Chinese `#癫痫[超话]#` tags, and never use promotional spam tags.

## 2. Four Scenarios & `content_style` Routing (`S1`–`S4` / `T1`–`T4`)

| `content_style` | X Scenario | Template Structure & `ALT` / Reply Focus |
|---|---|---|
| `medical_briefing` | **S1｜Plain-Language Science & Trial Pipeline** | **T1**: Hook/counter-intuitive contrast -> Study design/sample OR separate Drug 1 / Drug 2 / Drug 3 China & global statuses -> Study limits + **ASM vs. DMT precision** (`X-19`) -> Final Reply (NCT/DOI + `dravet.cn` + `"not medical advice"`). Visual: comparison table / figure + structured `ALT` (`<=965` chars). |
| `care_handbook` | **S2｜Caregiving Guides, Monitoring & Triggers** | **T2**: Practical caregiving question (`X-14`) or urgent symptom cue (`X-05`) -> De-identified parent/clinical observation -> 2–3 non-drug steps or monitoring gaps (no brands) -> Safety redline (no unsupervised antipyretics / exploratory device disclaimer) -> Final Reply (`dravet.cn` + `"not medical advice"`). |
| `interview_journal` | **S3｜De-Identified Community Voices & Volunteers** | **T3**: Anonymized quote or adult volunteer/translator spotlight (`X-03`, `X-15`) -> Concrete lived moment without PII -> Shared resilience & family support -> Final Reply (de-identification + `[OVERSEAS X CONSENT GATE]` note + `dravet.cn` + `"not medical advice"`). |
| `event_report` | **S4｜Coalition Milestones & Cross-Border Advocacy** | **T4**: Date-anchored milestone (`Nov 2022 Beijing`) or linkless partner shoutout (`X-04`, `X-16`) -> Patient-population context (`30,000–50,000` est. in China) -> Outcomes/roundtables -> Dignity & partnership call -> Final Reply (historical archive anchor + `dravet.cn` + `"not medical advice"`). |

## 3. Hard Compliance Redlines (Block Immediately if Violated)

1. **ASM vs. Disease-Modifying Therapy (DMT) Precision (`X-19` Guardrail)**: Never copy `"no approved therapies"` unqualified. Explicitly distinguish **approved symptomatic antiseizure medications (ASMs)** from **investigational disease-modifying therapies (DMTs)**.
2. **Per-Drug Trial Stage Separation & Anti-PR Tone (`NEG-06`)**: Never merge drug stages (`STK-001` application accepted vs. `LP352` recruiting vs. `EPX-100` upcoming). Avoid corporate investor-territory PR tone or commercial trial recruitment urgency (`"spots limited"`, `"cure"`).
3. **Antipyretic & Individual Threshold Redlines**: Never recommend giving fever-reducers without fever or medical guidance (frame parent self-use strictly as unverified anecdote). Pair any parent-reported physiological figure (e.g., heart rate `130–140 bpm`) **in the same tweet** with `"not a seizure threshold"`; label any discussed wearable `"early concept, NOT an approved medical device"`.
4. **Anti-Re-Identification for Focus Groups**: Never co-expose exact participant count + child age span + interview duration in the same post/thread. Strip all real/nicknames, hospitals, cities, provinces, and commercial wearable brand names.
5. **Absolute Minor-Privacy Override (`NEG-01`, `NEG-04`, `NEG-05`)**: High engagement never overrides minor protection. Zero unblurred minor faces or videos, zero real child first names/ages/schools/hospitals.
6. **Mandatory `[OVERSEAS X CONSENT GATE]`**: Before any Chinese family memoir, photo, or video is adapted for public `x.com` distribution, verify documented written consent specifically authorizing overseas English X redistribution (`review_flags` must flag this blocker explicitly).
7. **Historical Event Date Anchor**: When referencing past milestones (e.g., the November 2022 Beijing seminar), anchor `Nov 2022` explicitly across Tweet 1, body, and Final Reply so historical drug discussions are never mistaken for current trial status.
8. **Natural Native English**: Write crisp, human, idiomatic English; forbid AI-slop filler (`"It is worth noting"`, `"beacon of hope"`, `"testament to"`, `"delve into"`).
