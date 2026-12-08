/* ============================================================
   Instagram (4:5) & 抖音 / TikTok (9:16) 高清视觉渲染与导出器
   ------------------------------------------------------------
   · Instagram 4:5 (1080×1350)：杂志感英语罕见病科普轮播卡，高留白 + 强对比标题
   · 抖音 / TikTok 9:16 (1080×1920)：深色沉浸氛围节奏卡，底部预留安全字幕区
   · 内置标准 .srt 字幕文件导出 + 零依赖 Store ZIP 打包导出
   ============================================================ */

export const IG_W = 1080;
export const IG_H = 1350;
export const REEL_W = 1080;
export const REEL_H = 1920;

const SERIF =
  '"Source Serif 4", "Noto Serif SC", "Songti SC", Georgia, serif';
const SANS =
  '"Noto Sans SC", "PingFang SC", "Helvetica Neue", "Microsoft YaHei UI", sans-serif';

export const IG_THEMES = {
  ig_editorial: {
    id: "ig_editorial",
    name: "Editorial Cobalt",
    bg: "#faf8f4",
    accent: "#1a4d7c",
    accentWash: "rgba(26, 77, 124, 0.08)",
    ink: "#1c2228",
    muted: "#5f6b76",
    rule: "rgba(28, 34, 40, 0.12)",
    swatch: "#1a4d7c",
  },
  ig_sage: {
    id: "ig_sage",
    name: "Calm Sage",
    bg: "#f6faf8",
    accent: "#195e52",
    accentWash: "rgba(25, 94, 82, 0.09)",
    ink: "#1b2421",
    muted: "#546b63",
    rule: "rgba(27, 36, 33, 0.12)",
    swatch: "#195e52",
  },
};

export function ensureSocialCards(draft, channel) {
  if (draft && Array.isArray(draft.cards) && draft.cards.length > 0) {
    return draft.cards;
  }
  const title = String(draft?.title || "").trim();
  const sum = String(draft?.summary || "").trim();
  if (channel === "instagram") {
    return [
      {
        id: "scard_01",
        type: "cover",
        num: "01",
        tag: "DRAVET SYNDROME · GUIDE",
        headline: "Dravet Syndrome:\nWhat Families Need to Know",
        subtext: "Clear clinical boundaries and everyday readiness takeaways. Swipe →",
        callout: "",
      },
      {
        id: "scard_02",
        type: "slide",
        num: "02",
        tag: "WHY IT MATTERS",
        headline: "Mild temperature shifts matter",
        subtext: "SCN1A channel sensitivity means warm baths, hot rooms, or low-grade fevers can trigger seizures faster than expected.",
        callout: "",
      },
      {
        id: "scard_03",
        type: "slide",
        num: "03",
        tag: "APPOINTMENT PREP",
        headline: "3 things for your next visit",
        subtext: "Bring your SCN1A report, last 3 months of seizure logs, and an updated emergency rescue threshold.",
        callout: "",
      },
      {
        id: "scard_04",
        type: "slide",
        num: "04",
        tag: "SAVE & SHARE",
        headline: "Share with night caregivers",
        subtext: "Keep shared family caregivers aligned on triggers, timing thresholds, and emergency plans.",
        callout: "Educational information only — always personalize decisions with your pediatric neurologist.",
      },
    ];
  }
  if (channel === "tiktok") {
    return [
      {
        id: "scard_01",
        type: "cover",
        num: "01",
        tag: "0-4s · HOOK",
        headline: "When a mild fever turns urgent",
        subtext: "Caregiving takeaways for families living with Dravet syndrome (SCN1A).",
      },
      {
        id: "scard_02",
        type: "slide",
        num: "02",
        tag: "4-18s · INSIGHT",
        headline: "Channel sensitivity, not ordinary fever",
        subtext: sum.slice(0, 110) || "Understanding triggers & clinical status boundaries removes guesswork.",
      },
      {
        id: "scard_03",
        type: "slide",
        num: "03",
        tag: "18-30s · PREP",
        headline: "Keep your rescue card handy",
        subtext: "Write down daily meds, rescue timing rules, and contraindicated sodium-channel blockers.",
      },
      {
        id: "scard_04",
        type: "slide",
        num: "04",
        tag: "30-40s · CARE",
        headline: "Always plan with your specialist",
        subtext: "Educational info only — discuss every change with your pediatric neurologist.",
      },
    ];
  }
  // Douyin 9:16
  return [
    {
      id: "scard_01",
      type: "cover",
      num: "01",
      tag: "0-4s · 黄金钩子",
      headline: (title || "夜里守夜最怕的信息差").slice(0, 16),
      subtext: "看清真实边界与阶段进展，少走弯路。",
    },
    {
      id: "scard_02",
      type: "slide",
      num: "02",
      tag: "4-20s · 核心事实",
      headline: "分清临床状态与照护关键点",
      subtext: sum.slice(0, 42) || "把真正决定怎么行动的核心信息先理顺。",
    },
    {
      id: "scard_03",
      type: "slide",
      num: "03",
      tag: "20-34s · 实用边界",
      headline: "提前和主治医生对齐方案",
      subtext: "带齐发作记录与急救阈值，复诊三分钟问到点上。",
    },
    {
      id: "scard_04",
      type: "slide",
      num: "04",
      tag: "34-44s · 温暖提醒",
      headline: "转给家里一起陪护的亲人",
      subtext: "科普仅供参考，具体诊疗与用药请由医生共同决定。",
    },
  ];
}

/* ---------------- 通用换行绘制 ---------------- */

function wrapParagraph(ctx, text, maxW, font) {
  ctx.font = font;
  const paragraphs = String(text || "").split("\n");
  const lines = [];
  for (const para of paragraphs) {
    const clean = para.replace(/\*\*/g, "").trim();
    if (!clean) continue;
    const isAsciiHeavy = /^[\x00-\x7F\s]+$/.test(clean);
    if (isAsciiHeavy) {
      const words = clean.split(/\s+/);
      let line = "";
      for (const w of words) {
        const next = line ? `${line} ${w}` : w;
        if (ctx.measureText(next).width > maxW && line) {
          lines.push(line);
          line = w;
        } else {
          line = next;
        }
      }
      if (line) lines.push(line);
    } else {
      const tokens = clean.match(/[A-Za-z0-9][A-Za-z0-9._/%+-]*|\s+|./gu) || [];
      let line = "";
      for (const t of tokens) {
        if (!line && /^\s+$/.test(t)) continue;
        const next = line + t;
        if (ctx.measureText(next).width > maxW && line) {
          lines.push(line);
          line = /^\s+$/.test(t) ? "" : t;
        } else {
          line = next;
        }
      }
      if (line) lines.push(line);
    }
  }
  return lines;
}

function drawLines(ctx, lines, x, y, step, { color, font, align = "left" }) {
  ctx.font = font;
  ctx.fillStyle = color;
  ctx.textAlign = align;
  let cy = y;
  for (const ln of lines) {
    ctx.fillText(ln, x, cy);
    cy += step;
  }
  ctx.textAlign = "left";
  return cy;
}

/* ---------------- Instagram 4:5 (1080×1350) 渲染 ---------------- */

export function renderInstagramCard(card, idx, total, themeId = "ig_editorial") {
  const thm = IG_THEMES[themeId] || IG_THEMES.ig_editorial;
  const canvas = document.createElement("canvas");
  canvas.width = IG_W;
  canvas.height = IG_H;
  const ctx = canvas.getContext("2d");

  const isCover = idx === 0 || card?.type === "cover";
  const padX = 86;
  const maxW = IG_W - padX * 2;

  ctx.fillStyle = thm.bg;
  ctx.fillRect(0, 0, IG_W, IG_H);

  // Subtle architectural top bar & hairline grid
  ctx.fillStyle = thm.accent;
  ctx.fillRect(0, 0, IG_W, 14);
  ctx.strokeStyle = thm.rule;
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.moveTo(padX, 140);
  ctx.lineTo(IG_W - padX, 140);
  ctx.moveTo(padX, IG_H - 120);
  ctx.lineTo(IG_W - padX, IG_H - 120);
  ctx.stroke();

  ctx.textBaseline = "top";
  // Eyebrow + slide badge
  ctx.font = `600 24px ${SANS}`;
  ctx.fillStyle = thm.accent;
  ctx.fillText(String(card?.tag || "DRAVET SYNDROME · GUIDE").toUpperCase(), padX, 82);

  const badge = `${String(idx + 1).padStart(2, "0")} / ${String(Math.max(1, total)).padStart(2, "0")}`;
  ctx.font = `600 24px ${SERIF}`;
  const bw = ctx.measureText(badge).width;
  ctx.fillStyle = thm.muted;
  ctx.fillText(badge, IG_W - padX - bw, 82);

  // Main Headline
  const headFontSize = isCover ? 82 : 66;
  const headFont = `700 ${headFontSize}px ${SERIF}`;
  const headLines = wrapParagraph(ctx, card?.headline || "", maxW, headFont);
  let y = isCover ? 260 : 230;
  y = drawLines(ctx, headLines, padX, y, headFontSize * 1.18, {
    color: isCover ? thm.accent : thm.ink,
    font: headFont,
  });

  // Short accent divider
  y += 38;
  ctx.fillStyle = thm.accent;
  ctx.fillRect(padX, y, 88, 5);
  y += 46;

  // Body / Subtext
  const subFont = `400 ${isCover ? 38 : 40}px ${SANS}`;
  const subLines = wrapParagraph(ctx, card?.subtext || "", maxW, subFont);
  y = drawLines(ctx, subLines, padX, y, (isCover ? 38 : 40) * 1.52, {
    color: thm.ink,
    font: subFont,
  });

  // Optional final callout disclaimer box
  const callout = String(card?.callout || "").trim();
  if (callout) {
    const cFont = `400 26px ${SANS}`;
    const cLines = wrapParagraph(ctx, callout, maxW - 44, cFont);
    const boxH = cLines.length * 42 + 40;
    const boxY = Math.max(y + 42, IG_H - 150 - boxH);
    ctx.fillStyle = thm.accentWash;
    ctx.fillRect(padX, boxY, maxW, boxH);
    ctx.fillStyle = thm.accent;
    ctx.fillRect(padX, boxY, 6, boxH);
    drawLines(ctx, cLines, padX + 26, boxY + 20, 42, { color: thm.ink, font: cFont });
  }

  // Bottom bar
  ctx.font = `500 22px ${SANS}`;
  ctx.fillStyle = thm.muted;
  ctx.fillText("@zhuoweibaby · Dravet Syndrome Educational Series", padX, IG_H - 86);
  const swipeHint = idx < total - 1 ? "Swipe →" : "Save & Share";
  const sw = ctx.measureText(swipeHint).width;
  ctx.fillStyle = thm.accent;
  ctx.fillText(swipeHint, IG_W - padX - sw, IG_H - 86);

  return { canvas, dataUrl: canvas.toDataURL("image/png") };
}

/* ---------------- Douyin & TikTok 9:16 (1080×1920) 氛围节奏卡 ---------------- */

export function renderVerticalReelCard(card, idx, total, channel = "douyin") {
  const canvas = document.createElement("canvas");
  canvas.width = REEL_W;
  canvas.height = REEL_H;
  const ctx = canvas.getContext("2d");

  // Deep atmospheric backdrop (night-sky charcoal-navy gradient, calm and editorial)
  const bgGrad = ctx.createLinearGradient(0, 0, 0, REEL_H);
  bgGrad.addColorStop(0, idx === 0 ? "#142234" : "#121a26");
  bgGrad.addColorStop(0.55, "#171f2c");
  bgGrad.addColorStop(1, "#0d1118");
  ctx.fillStyle = bgGrad;
  ctx.fillRect(0, 0, REEL_W, REEL_H);

  // Subtle warm top glow
  const glow = ctx.createRadialGradient(REEL_W * 0.5, 480, 40, REEL_W * 0.5, 480, 560);
  glow.addColorStop(0, idx === 0 ? "rgba(63, 128, 184, 0.22)" : "rgba(56, 138, 122, 0.16)");
  glow.addColorStop(1, "rgba(15, 22, 32, 0)");
  ctx.fillStyle = glow;
  ctx.fillRect(0, 0, REEL_W, REEL_H);

  // Subtle frame lines leaving bottom 28% clear for synced subtitles & platform UI
  const padX = 92;
  const maxW = REEL_W - padX * 2;
  ctx.strokeStyle = "rgba(255, 255, 255, 0.11)";
  ctx.lineWidth = 2;
  ctx.strokeRect(52, 190, REEL_W - 104, 1140);

  ctx.textBaseline = "top";
  // Top beat badge
  const tagText = `${String(idx + 1).padStart(2, "0")}/${String(Math.max(1, total)).padStart(2, "0")} · ${String(card?.tag || (channel === "tiktok" ? "KEY POINT" : "核心片段")).toUpperCase()}`;
  ctx.font = `600 28px ${SANS}`;
  const tw = ctx.measureText(tagText).width;
  ctx.fillStyle = "rgba(255, 255, 255, 0.12)";
  ctx.fillRect(padX, 260, tw + 36, 54);
  ctx.fillStyle = "#e8d5b5";
  ctx.fillText(tagText, padX + 18, 273);

  // Main kinetic headline
  const isEn = channel === "tiktok";
  const headSz = isEn ? 72 : 76;
  const headFont = `700 ${headSz}px ${SERIF}`;
  const headLines = wrapParagraph(ctx, card?.headline || "", maxW - 20, headFont);
  let y = 410;
  y = drawLines(ctx, headLines, padX, y, headSz * 1.25, {
    color: "#ffffff",
    font: headFont,
  });

  y += 42;
  ctx.fillStyle = "#e8d5b5";
  ctx.fillRect(padX, y, 96, 5);
  y += 48;

  // Subtext
  const subSz = isEn ? 40 : 42;
  const subFont = `400 ${subSz}px ${SANS}`;
  const subLines = wrapParagraph(ctx, card?.subtext || "", maxW - 20, subFont);
  drawLines(ctx, subLines, padX, y, subSz * 1.6, {
    color: "rgba(244, 246, 248, 0.88)",
    font: subFont,
  });

  // Subtle org watermark inside frame bottom
  ctx.font = `400 24px ${SANS}`;
  ctx.fillStyle = "rgba(255, 255, 255, 0.45)";
  ctx.fillText(
    isEn ? "Zhuowei Baby Support Center · Rare Disease Advocacy" : "卓蔚宝贝支持中心 · 罕见病公益科普",
    padX,
    1265
  );

  return { canvas, dataUrl: canvas.toDataURL("image/png") };
}

/* ---------------- .srt 字幕生成与极简 ZIP 打包 ---------------- */

function fmtSrtTime(sec) {
  const totalMs = Math.max(0, Math.round(Number(sec || 0) * 1000));
  const h = Math.floor(totalMs / 3600000);
  const m = Math.floor((totalMs % 3600000) / 60000);
  const s = Math.floor((totalMs % 60000) / 1000);
  const ms = totalMs % 1000;
  const p = (n, w = 2) => String(n).padStart(w, "0");
  return `${p(h)}:${p(m)}:${p(s)},${p(ms, 3)}`;
}

export function buildSrtContent(segments) {
  if (!Array.isArray(segments) || !segments.length) return "";
  return segments
    .map(
      (seg, i) =>
        `${i + 1}\n${fmtSrtTime(seg.start_s)} --> ${fmtSrtTime(seg.end_s)}\n${String(seg.text || "").trim()}`
    )
    .join("\n\n") + "\n";
}

export function downloadSrtSubtitles(segments, filename = "subtitles.srt") {
  const content = buildSrtContent(segments);
  if (!content) return;
  const blob = new Blob([content], { type: "text/plain;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

const CRC_TABLE = (() => {
  const tbl = new Uint32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    tbl[n] = c >>> 0;
  }
  return tbl;
})();

function crc32(bytes) {
  let c = 0xffffffff;
  for (let i = 0; i < bytes.length; i++) c = CRC_TABLE[(c ^ bytes[i]) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

function dataUrlToBytes(dataUrl) {
  const b64 = String(dataUrl || "").split(",", 2)[1] || "";
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

export function downloadSocialCardsZip(rendered, captionText, segments, prefix = "zhuowei_social") {
  const enc = new TextEncoder();
  const entries = (rendered || []).map((r, i) => ({
    name: `${String(i + 1).padStart(2, "0")}_${i === 0 ? "cover" : "slide"}.png`,
    bytes: dataUrlToBytes(r.dataUrl),
  }));
  if (captionText) {
    entries.push({ name: "caption.txt", bytes: enc.encode(captionText) });
  }
  const srt = buildSrtContent(segments);
  if (srt) {
    entries.push({ name: "subtitles.srt", bytes: enc.encode(srt) });
  }

  const localParts = [];
  const centralParts = [];
  let offset = 0;
  for (const { name, bytes } of entries) {
    const nb = enc.encode(name);
    const crc = crc32(bytes);
    const sz = bytes.length;
    const lfh = new ArrayBuffer(30 + nb.length);
    const lv = new DataView(lfh);
    lv.setUint32(0, 0x04034b50, true);
    lv.setUint16(4, 20, true);
    lv.setUint16(6, 0x0800, true);
    lv.setUint16(8, 0, true);
    lv.setUint32(14, crc, true);
    lv.setUint32(18, sz, true);
    lv.setUint32(22, sz, true);
    lv.setUint16(26, nb.length, true);
    new Uint8Array(lfh, 30).set(nb);
    const lfhU8 = new Uint8Array(lfh);
    localParts.push(lfhU8, bytes);

    const cdh = new ArrayBuffer(46 + nb.length);
    const cv = new DataView(cdh);
    cv.setUint32(0, 0x02014b50, true);
    cv.setUint16(4, 20, true);
    cv.setUint16(6, 20, true);
    cv.setUint16(8, 0x0800, true);
    cv.setUint16(10, 0, true);
    cv.setUint32(16, crc, true);
    cv.setUint32(20, sz, true);
    cv.setUint32(24, sz, true);
    cv.setUint16(28, nb.length, true);
    cv.setUint32(42, offset, true);
    new Uint8Array(cdh, 46).set(nb);
    centralParts.push(new Uint8Array(cdh));
    offset += lfhU8.length + sz;
  }
  const cdSize = centralParts.reduce((s, p) => s + p.length, 0);
  const eocd = new ArrayBuffer(22);
  const ev = new DataView(eocd);
  ev.setUint32(0, 0x06054b50, true);
  ev.setUint16(8, entries.length, true);
  ev.setUint16(10, entries.length, true);
  ev.setUint32(12, cdSize, true);
  ev.setUint32(16, offset, true);
  const blob = new Blob([...localParts, ...centralParts, new Uint8Array(eocd)], { type: "application/zip" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${(prefix || "zhuowei_social").replace(/[\\/:*?"<>|]/g, "_")}.zip`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
