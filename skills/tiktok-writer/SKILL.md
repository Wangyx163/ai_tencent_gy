---
name: tiktok-writer
description: >
  卓蔚宝贝支持中心（Zhuowei Baby Support Center, dravet.cn）TikTok 英文低成本拍摄 Demo 与节拍化口播规范。
  覆盖 V1 桌面手部实操 POV、V2 文献/表格录屏划重点、0-3s 双钩子、[PAUSE 0.5s] 重音口播及未成年人零露脸硬红线。
---

# Zhuowei Baby Support Center · TikTok Shooting Demo & Voiceover Skill

> **Organization**: Zhuowei Baby Support Center (`dravet.cn`), China's Dravet syndrome (`SCN1A`) patient support organization.
> **Core Principle**: Every TikTok draft must be immediately filmable by **1–2 parent volunteers with one smartphone and zero child-face exposure**, paired with native spoken English ready for Doubao Seed Audio 1.5 synthesis.

---

## 1. Zero-Minor-Face Shooting Demo Formats

1. **`V1` — Desktop Hands-Only POV Demo (35–45s)** — *Default for `care_handbook` & `interview_journal`*:
   - **Camera**: Top-down or 45-degree phone mount over a quiet desk/bedside table (hands only, ZERO faces).
   - **Everyday Props (pick 3)**: Digital thermometer, blank/de-identified bedside seizure notebook, soft pillow, highlighter + printed emergency checklist card, water bottle.
   - **Why**: Demonstrates concrete preparation (`what NOT to do during a seizure`, `night-watch handoff kit`, `heat trigger check`) with zero privacy risk.

2. **`V2` — Paper / Clinical-Table Screen-Record Highlight + VO (35–45s)** — *Default for `medical_briefing` & `event_report`*:
   - **Camera**: Clean screen recording of Workbench comparison chart or journal summary PDF lines + animated highlighter box + red-ink boundary note (`"Not medical advice"`).
   - **Why**: Translates complex Phase III differences (`STK-001` vs. `LP352` vs. `EPX-100`) or DMCN heatwave findings in 35 seconds without intimidating jargon.

---

## 2. 0–3s Double Hook & Beat-by-Beat Spoken Cadence

- **0–3s Visual + Spoken Hook**: Start mid-action (placing thermometer / circling `"accepted ≠ approved"` / sliding a warning card) alongside a direct myth-buster or lived scenario line.
  - **BANNED OPENERS**: `"In today's video..."`, `"Hello everyone..."`, `"Did you know Dravet syndrome is a rare..."`, `"Let's explore..."`.
- **4-Beat Rhythm (`32–45s`, `75–125` English words total, `8–14 words` per short clause)**:
  1. `0-4s | Hook` — Pattern-interrupt contrast or bedtime caregiving reality.
  2. `4-18s | Insight` — One plain-English mechanism, separate trial statuses, or concrete action (`135–155 WPM` for science; `115–130 WPM` for empathy).
  3. `18-30s | Boundary` — Exact safety/clinical distinction (e.g., `ASM vs. DMT`, `individual habit ≠ medical threshold`, `never medicate without doctor's plan`).
  4. `30-40s | Care CTA` — Save/share prompt for shared caregivers + open question in plain English.
- **Explicit TTS Direction Cues**: Insert `[PAUSE 0.5s]` at breath boundaries and `*STRESS*` around key contrast words (e.g., `"do *not* share one timeline"`). Strip these markers cleanly before subtitle card display or TTS rendering.
- **UI Safe Zone**: Keep burned-in big text away from TikTok's right `18%` action column and bottom `25%` caption overlay.

---

## 3. Compliance & Output Blocks

- **Zero Outbound URLs** in caption or scripts.
- **Medical & Privacy Redlines**: Zero minor faces/names/hospitals/cities; enforce `[OVERSEAS TIKTOK CONSENT GATE]`; never recommend dosages or off-label self-medication; always include a crisp spoken boundary (`"Educational info only — confirm changes with your pediatric neurologist"`).
- **Required JSON `blocks[]` & `cards[]`**:
  - `quote`: `Caption: ...` (<= 150 chars + 3–5 hashtags, zero URLs).
  - `callout`: `【Shooting Demo · V1 Desktop Hands POV】` or `【Shooting Demo · V2 Screen-Record Highlight】` (camera, 3 props/visuals, UI safe zone, WPM, `ZERO minor faces`).
  - 4 × `paragraph` blocks formatted as `[0-4s | Shot: ...] VO: ...`, `[4-18s | Shot: ...] VO: ...`, `[18-30s | Shot: ...] VO: ...`, `[30-40s | Shot: ...] VO: ...`.
  - `disclaimer`: Concise English medical boundary.
  - `cards[]`: 4 synced 9:16 rhythm cards (`0-4s · HOOK`, `4-18s · INSIGHT`, `18-30s · BOUNDARY`, `30-40s · CARE`).
