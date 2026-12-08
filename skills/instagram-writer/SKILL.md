---
name: instagram-writer
description: >
  卓蔚宝贝支持中心（Zhuowei Baby Support Center, dravet.cn）Instagram 英文内容与 4:5 轮播/温和 Reels 规范。
  强调零患儿正脸、V5 4:5 轮播知识卡与 V3 克制空镜 Reels 双引擎、高收藏/转发钩子、去翻译腔英文表达及医疗合规红线。
---

# Zhuowei Baby Support Center · Instagram Writing & Visual Demo Skill

> **Organization**: Zhuowei Baby Support Center (`dravet.cn`), China's Dravet syndrome (`SCN1A`) rare-disease family support organization.
> **Core Principle**: Build high-save educational visual assets and dignified caregiver storytelling — NEVER paste raw Chinese-to-English essays, NEVER expose unblurred minor faces or hospital distress footage.

---

## 1. Dual Zero-Minor-Face Formats (Match Team Capacity)

1. **`V5` — 4:5 Swipeable Educational Carousel (`1080×1350`, 5 Slides)** — *Default for `medical_briefing`, `care_handbook`, `event_report`*:
   - **Slide 1 (`cover`)**: Bold contrast headline (`<= 10 words`) + crisp subtitle (`<= 14 words`). Stop the scroll without clickbait or cure claims.
   - **Slides 2–4 (`slide`)**: **One single core fact, comparison, or care step per card (`<= 32 words` body)** — preserve exact NCT IDs, separate per-drug trial phases, or actionable checklists.
   - **Slide 5 (`slide` + `callout`)**: 2–3 concrete questions to bring to a pediatric neurologist + Save/Share prompt for shared caregivers + mandatory `callout` medical disclaimer.

2. **`V3` — Restrained Living-Detail B-Roll Reels (30–45s)** — *Option for `interview_journal`*:
   - **Visual**: 2–3s calm ambient clips (warm bedside lamp, closed notebook back-page, adult hands holding tea or writing a schedule, morning window light). **STRICT BAN**: hospital ER distress, crying close-ups, unblurred minor faces, or city/hospital identifying signs.
   - **Narration**: `115–130 WPM` warm, grounded voiceover with `[PAUSE 0.5s]` breath cues alongside complementary 5-slide visual archive cards.

---

## 2. Caption, Hook & Link Rules

- **First 2 Lines (`<= 125 chars`)**: Deliver the core tension or practical takeaway BEFORE Instagram's `...more` fold. Ban `"In today's post..."`, `"Hello everyone"`, `"Did you know Dravet is a rare..."`.
- **Total Caption Length**: `75–150 words` across short scannable paragraphs; 5–6 targeted hashtags at the bottom (`#DravetSyndrome`, `#SCN1A`, `#RareDiseaseAwareness`, `#PediatricEpilepsy`, `#CaregiverSupport`).
- **Zero Outbound URLs**: Instagram captions do not support clickable links; never include `http(s)://` URLs inside `blocks` or `cards`. Reference `dravet.cn (link in bio)` in plain text only when needed.

---

## 3. Anti-Translationese & Medical/Privacy Redlines

- **Native Caregiver Phrasing**: Use everyday parent-searched English (`fever & heat triggers`, `rescue med plan`, `seizure diary`, `what NOT to do`) instead of literal Chinese-English (`rare disease ecosystem`, `symptom observation standard`). Ban academic connectors (`Moreover`, `Furthermore`, `Consequently`).
- **ASM vs. DMT & Per-Drug Separation**: Never blur approved symptomatic anti-seizure medications (ASMs) with investigational disease-modifying therapies (DMTs). Never merge distinct Phase III trial statuses (`accepted` vs. `recruiting` vs. `upcoming`).
- **Individual Anecdote Boundary**: Mark parent wearable/fever habits explicitly as personal experiences (`one family's routine — not a clinical threshold`).
- **Mandatory Overseas Gate & Disclaimer**: Keep `[OVERSEAS IG CONSENT GATE]` check active and include `"Educational information only — not medical advice; consult your pediatric neurologist."`

---

## 4. Required JSON Output Structure

- Include `blocks`:
  1. One `callout` block starting with `【Visual Demo · V5 4:5 Carousel】` or `【Visual Demo · V3 Restrained B-Roll】` detailing the exact zero-face visual plan.
  2. One to two `paragraph` blocks containing the Instagram Caption (`<= 150 words`, zero URLs).
  3. One `disclaimer` block containing the concise English medical disclaimer.
- Include `cards`: 5 concise 4:5 `scard_01`–`scard_05` objects matching the selected style (`tag`, `headline`, `subtext`, and final-slide `callout`).
