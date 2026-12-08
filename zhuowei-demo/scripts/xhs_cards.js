/* ============================================================
   小红书高清图文渲染引擎（Demo 1 手账清单卡 + Demo 4 纸纹大字报 + 原稿实拍图混排）
   ------------------------------------------------------------
   支持：
     1) Demo 1 (editorial_list)：暖纸边框 + 植物线稿 + 衬线双行主标 + 弧形下划线编号清单
     2) Demo 4 (paper_bold)：揉皱纸纹底 + 机构眉题横杠 + 双色特粗居中主标 + 浅色胶囊副标 + 双色划重点正文 + 右上角 Seedream 透明贴纸角标
     3) 原稿实拍插图页 (type: "photo")：完整留白装裱 / 3:4 满幅裁切 + 拖拽重排
     4) 4 套本地已安装中文个性字体预设 + 字号档位 + 4 套配色方案 + 零依赖 ZIP 打包导出
   ============================================================ */

import { DEFAULT_SEEDREAM_PROMPT } from "./cover.js";

export { DEFAULT_SEEDREAM_PROMPT };

export const CARD_W = 1080;
export const CARD_H = 1440;

export const XHS_CARD_TEMPLATES = [
  { id: "editorial_list", name: "手账清单卡 (Demo 1)", desc: "多条参数对比 · 收藏对照", active: true },
  { id: "paper_bold", name: "纸纹大字报 (Demo 4)", desc: "单点纠偏破局 · 高完滑率", active: true },
];

export const XHS_FONT_PRESETS = {
  editorial_serif: {
    id: "editorial_serif",
    name: "人文雅宋",
    desc: "手账/科普书卷感",
    titleFont: '"Source Serif 4", "Noto Serif SC", "STZhongsong", Georgia, serif',
    bodyFont: '"Source Serif 4", "Noto Serif SC", "STSong", Georgia, serif',
    numFont: '"Source Serif 4", "Noto Serif SC", Georgia, serif',
    sansFont: '"Noto Sans SC", "Microsoft YaHei UI", sans-serif',
    titleWeight: 700,
    bodyWeight: 400,
  },
  poster_heavy: {
    id: "poster_heavy",
    name: "醒目特粗黑",
    desc: "Demo 4 信息流吸睛",
    titleFont: '"Noto Sans SC", "Microsoft YaHei UI", "SimHei", sans-serif',
    bodyFont: '"Noto Sans SC", "Microsoft YaHei UI", sans-serif',
    numFont: '"Source Serif 4", "Noto Sans SC", sans-serif',
    sansFont: '"Noto Sans SC", "Microsoft YaHei UI", sans-serif',
    titleWeight: 900,
    bodyWeight: 500,
  },
  magazine_zhongsong: {
    id: "magazine_zhongsong",
    name: "报刊中宋",
    desc: "稳重权威编辑感",
    titleFont: '"STZhongsong", "Noto Serif SC", Georgia, serif',
    bodyFont: '"Noto Sans SC", "Microsoft YaHei UI", sans-serif',
    numFont: '"Source Serif 4", "STZhongsong", serif',
    sansFont: '"Noto Sans SC", "Microsoft YaHei UI", sans-serif',
    titleWeight: 700,
    bodyWeight: 500,
  },
  warm_kaiti: {
    id: "warm_kaiti",
    name: "温润手写楷",
    desc: "手记共情温度感",
    titleFont: '"STKaiti", "KaiTi", "Noto Serif SC", serif',
    bodyFont: '"STKaiti", "KaiTi", "Noto Serif SC", serif',
    numFont: '"Source Serif 4", "STKaiti", serif',
    sansFont: '"Noto Sans SC", "Microsoft YaHei UI", sans-serif',
    titleWeight: 700,
    bodyWeight: 400,
  },
  smiley_sans: {
    id: "smiley_sans",
    name: "得意黑",
    desc: "窄斜美术字 · 醒目封面感",
    titleFont: '"Smiley Sans", "得意黑", "Noto Sans SC", "Microsoft YaHei UI", sans-serif',
    bodyFont: '"Noto Sans SC", "Microsoft YaHei UI", sans-serif',
    numFont: '"Smiley Sans", "得意黑", "Source Serif 4", sans-serif',
    sansFont: '"Noto Sans SC", "Microsoft YaHei UI", sans-serif',
    titleWeight: 400,
    bodyWeight: 500,
  },
};

export const XHS_FONT_SCALES = [
  { id: 0.92, label: "紧凑" },
  { id: 1.0, label: "标准" },
  { id: 1.1, label: "醒目大字" },
];

export const XHS_CARD_THEMES = {
  rose_journal: {
    id: "rose_journal",
    name: "豆沙手账",
    note: "Demo 1 原色",
    bg: "#fdfafc",
    accent: "#c82452",
    accentSoft: "rgba(200, 36, 82, 0.14)",
    pillBg: "#f7dce4",
    floral: "rgba(200, 36, 82, 0.09)",
    ink: "#262023",
    inkMuted: "rgba(138, 86, 102, 0.68)",
    calloutBg: "rgba(200, 36, 82, 0.055)",
    swatch: "#c82452",
  },
  steel_poster: {
    id: "steel_poster",
    name: "科普钢蓝",
    note: "Demo 4 原色",
    bg: "#f2f1ed",
    accent: "#386ea5",
    accentSoft: "rgba(56, 110, 165, 0.16)",
    pillBg: "#d3e4f2",
    floral: "rgba(56, 110, 165, 0.08)",
    ink: "#161616",
    inkMuted: "rgba(58, 72, 88, 0.68)",
    calloutBg: "rgba(56, 110, 165, 0.06)",
    swatch: "#386ea5",
  },
  zhuowei_blue: {
    id: "zhuowei_blue",
    name: "卓蔚深蓝",
    note: "医学进展简报",
    bg: "#fbfcfe",
    accent: "#1d5b8c",
    accentSoft: "rgba(29, 91, 140, 0.15)",
    pillBg: "#dceaf7",
    floral: "rgba(29, 91, 140, 0.08)",
    ink: "#1c232b",
    inkMuted: "rgba(56, 89, 118, 0.68)",
    calloutBg: "rgba(29, 91, 140, 0.055)",
    swatch: "#1d5b8c",
  },
  sage_care: {
    id: "sage_care",
    name: "静谧青黛",
    note: "家庭照护手册",
    bg: "#f8fbf9",
    accent: "#1e6b5e",
    accentSoft: "rgba(30, 107, 94, 0.15)",
    pillBg: "#d6ece5",
    floral: "rgba(30, 107, 94, 0.08)",
    ink: "#1d2623",
    inkMuted: "rgba(54, 98, 90, 0.68)",
    calloutBg: "rgba(30, 107, 94, 0.055)",
    swatch: "#1e6b5e",
  },
};

export function getCardTheme(themeId) {
  return XHS_CARD_THEMES[themeId] || XHS_CARD_THEMES.rose_journal;
}

export function getFontPreset(fontId, templateId = "editorial_list") {
  if (fontId && XHS_FONT_PRESETS[fontId]) return XHS_FONT_PRESETS[fontId];
  return templateId === "paper_bold" ? XHS_FONT_PRESETS.poster_heavy : XHS_FONT_PRESETS.editorial_serif;
}

export function getCardStyleConfig(draft) {
  const tpl = draft?.card_template || "editorial_list";
  const st = draft?.card_style && typeof draft.card_style === "object" ? draft.card_style : {};
  return {
    fontPreset: st.fontPreset && XHS_FONT_PRESETS[st.fontPreset] ? st.fontPreset : tpl === "paper_bold" ? "poster_heavy" : "editorial_serif",
    fontScale: Number(st.fontScale) > 0.7 ? Number(st.fontScale) : 1.0,
    stickerPos: st.stickerPos || "top-right", // "top-right" | "bottom-right" | "none"
    seedreamPrompt: st.seedreamPrompt || DEFAULT_SEEDREAM_PROMPT,
    stickerImageId: st.stickerImageId || "",
  };
}

/* ---------------- 同源图片预加载缓存 ---------------- */

const imageCache = new Map(); // url -> { status: 'loading'|'ok'|'err', img }

export function loadImageCached(url, onReady) {
  if (!url) return null;
  const hit = imageCache.get(url);
  if (hit) {
    if (hit.status === "ok") return hit.img;
    if (hit.status === "loading" && onReady) hit.waiters.add(onReady);
    return null;
  }
  const entry = { status: "loading", img: null, waiters: new Set(onReady ? [onReady] : []) };
  imageCache.set(url, entry);
  const im = new Image();
  im.crossOrigin = "anonymous";
  im.onload = () => {
    entry.status = "ok";
    entry.img = im;
    const cbs = [...entry.waiters];
    entry.waiters.clear();
    cbs.forEach((fn) => fn());
  };
  im.onerror = () => {
    entry.status = "err";
    entry.waiters.clear();
  };
  im.src = url;
  return null;
}

/* ---------------- 数据兜底与版式无缝转换 ---------------- */

function cleanText(s) {
  return String(s || "")
    .replace(/https?:\/\/[^\s)>]+/gi, "")
    .replace(/^#{1,6}\s*/gm, "")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

function splitTwoLineTitle(raw) {
  const s = cleanText(raw).replace(/\*\*/g, "");
  if (!s) return "Dravet 综合征\n关键要点梳理";
  if (s.includes("\n")) {
    const lines = s
      .split("\n")
      .map((x) => x.trim())
      .filter(Boolean);
    if (lines.length >= 2) return `${lines[0]}\n${lines[1]}`;
  }
  for (const sep of ["｜", "|", "：", ":", "——", "，", " "]) {
    const pos = s.indexOf(sep);
    if (pos > 0) {
      const a = s.slice(0, pos).trim();
      const b = s.slice(pos + sep.length).trim();
      if (a.length >= 3 && a.length <= 12 && b.length >= 3 && b.length <= 12) {
        return `${a}\n${b}`;
      }
    }
  }
  if (s.length <= 10) return s;
  const sub = s.slice(0, 18);
  const mid = Math.ceil(sub.length / 2);
  return `${sub.slice(0, mid)}\n${sub.slice(mid)}`;
}

function makePillText(leadTag, body) {
  const plain = cleanText(body).replace(/\*\*/g, "");
  for (const sep of ["。", "；", "，"]) {
    const idx = plain.indexOf(sep);
    if (idx >= 6 && idx <= 22) return plain.slice(0, idx).trim();
  }
  if (leadTag && leadTag.length >= 4) return leadTag.slice(0, 20);
  return plain.slice(0, 20);
}

export function ensureDraftCards(draft) {
  if (draft && Array.isArray(draft.cards) && draft.cards.length > 0) {
    return draft.cards;
  }
  const tpl = draft?.card_template || "editorial_list";
  const title = splitTwoLineTitle(draft?.title || "卓蔚宝贝专题梳理");
  const header = title.replace(/\n+/g, " · ").slice(0, 22);
  const lead = cleanText(
    draft?.summary || "围绕患儿家庭当前最关注的核心事实，拆清关键边界与实操参考。"
  ).slice(0, 72);
  const disclaimer =
    (draft?.blocks || []).find((b) => b.block_type === "disclaimer")?.text ||
    "本文仅作信息整理与公益交流，不替代专业医生面诊；具体方案请由主治医生评估决定。";

  const pts = [];
  for (const blk of draft?.blocks || []) {
    if (["disclaimer", "image", "video", "divider", "h2", "h3"].includes(blk.block_type)) continue;
    const raw = cleanText(blk.text || "").replace(/^(?:📌|💡|🌿|👉|💬|✅|\d+[、.)\s]+)\s*/, "");
    if (raw.length < 14 || raw.startsWith("想听听大家")) continue;
    let leadTag = `重点 ${pts.length + 1}`;
    let body = raw;
    for (const sep of ["：", ":", "｜", "|"]) {
      const idx = raw.indexOf(sep);
      if (idx >= 2 && idx <= 14 && raw.length - idx > 12) {
        leadTag = raw.slice(0, idx).replace(/\*\*/g, "").trim();
        body = raw.slice(idx + sep.length).trim();
        break;
      }
    }
    pts.push({
      num: String(pts.length + 1).padStart(2, "0"),
      lead_tag: leadTag,
      pill_text: makePillText(leadTag, body),
      body: body.slice(0, 110),
    });
    if (pts.length >= 5) break;
  }
  if (!pts.length) {
    const fallbackBody = cleanText(draft?.summary || draft?.title || "点击「本页文字」编辑此页重点内容。");
    pts.push({
      num: "01",
      lead_tag: "核心要点",
      pill_text: makePillText("核心要点", fallbackBody),
      body: fallbackBody,
    });
  }

  const cards = [
    {
      id: "card_01",
      type: "cover",
      eyebrow: "卓蔚宝贝 · 科普清单",
      title,
      lead,
      intro_line: "本次整理的关键重点如下：",
      items: [pts[0]],
      callout: pts.length === 1 ? cleanText(disclaimer).slice(0, 130) : "",
      footer: "卓蔚宝贝支持中心 · dravet.cn",
    },
  ];
  const rest = pts.slice(1);
  const step = tpl === "paper_bold" ? 1 : 2;
  for (let i = 0; i < rest.length; i += step) {
    const chunk = rest.slice(i, i + step);
    const isLast = i + step >= rest.length;
    cards.push({
      id: `card_${String(cards.length + 1).padStart(2, "0")}`,
      type: "list",
      eyebrow: "卓蔚宝贝 · 科普档案",
      title,
      header_title: header,
      items: chunk,
      callout: isLast ? cleanText(disclaimer).slice(0, 130) : "",
      footer: "卓蔚宝贝支持中心 · dravet.cn",
    });
  }
  return cards;
}

/**
 * 切换版式（Demo 1 手账清单 ⇄ Demo 4 纸纹大字报）：
 *   · 保留用户已插入的所有「原稿实拍图」页 (type === "photo") 不丢失；
 *   · 按目标版式重塑文字卡片数量（Demo 4 严格每页 1 条，Demo 1 为 P1 1 条 + 续页 2 条）；
 *   · 同步将默认字体与主题调整为最匹配目标版式的默认值（用户可继续个性化调整）。
 */
export function switchCardTemplate(draft, newTemplate) {
  if (!draft) return;
  const oldCards = ensureDraftCards(draft);
  const photoCards = oldCards.filter((c) => c.type === "photo");
  const textCards = oldCards.filter((c) => c.type !== "photo");

  const firstText = textCards[0] || {};
  const lastCallout =
    [...textCards].reverse().find((c) => c.callout)?.callout ||
    "本文仅作科普交流，不替代面诊；个体诊疗方案请由主治医生共同决定。";

  const allItems = [];
  for (const c of textCards) {
    for (const it of c.items || []) {
      allItems.push({
        num: it.num || String(allItems.length + 1).padStart(2, "0"),
        lead_tag: it.lead_tag || "重点",
        pill_text: it.pill_text || makePillText(it.lead_tag, it.body),
        body: it.body || "",
      });
    }
  }
  if (!allItems.length) {
    allItems.push({ num: "01", lead_tag: "核心要点", pill_text: "核心信息梳理", body: firstText.lead || draft.summary || "" });
  }

  const baseTitle = firstText.title || splitTwoLineTitle(draft.title);
  const headerTitle = firstText.header_title || baseTitle.replace(/\n+/g, " · ").slice(0, 22);
  const rebuiltText = [
    {
      id: "card_01",
      type: "cover",
      eyebrow: firstText.eyebrow || "卓蔚宝贝 · 科普档案",
      title: baseTitle,
      lead: firstText.lead || cleanText(draft.summary).slice(0, 72),
      intro_line: firstText.intro_line || "下面是本次重点关注的几个关键点：",
      items: [allItems[0]],
      callout: allItems.length === 1 ? lastCallout : "",
      footer: firstText.footer || "卓蔚宝贝支持中心 · dravet.cn",
    },
  ];
  const rest = allItems.slice(1);
  const step = newTemplate === "paper_bold" ? 1 : 2;
  for (let i = 0; i < rest.length; i += step) {
    const chunk = rest.slice(i, i + step);
    const isLast = i + step >= rest.length;
    rebuiltText.push({
      id: `card_${String(rebuiltText.length + 1).padStart(2, "0")}`,
      type: "list",
      eyebrow: firstText.eyebrow || "卓蔚宝贝 · 科普档案",
      title: baseTitle,
      header_title: headerTitle,
      items: chunk,
      callout: isLast ? lastCallout : "",
      footer: firstText.footer || "卓蔚宝贝支持中心 · dravet.cn",
    });
  }

  draft.card_template = newTemplate;
  draft.cards = [...rebuiltText, ...photoCards];
  draft.card_style = draft.card_style || {};
  if (newTemplate === "paper_bold") {
    draft.card_style.fontPreset = "poster_heavy";
    if (!draft.card_theme || draft.card_theme === "rose_journal") draft.card_theme = "steel_poster";
  } else {
    draft.card_style.fontPreset = "editorial_serif";
    if (draft.card_theme === "steel_poster") draft.card_theme = "rose_journal";
  }
}

/* ---------------- 纸纹肌理与揉皱特种纸缓存 ---------------- */

let cachedGrainPattern = null;
let cachedCrumpledCanvas = null;

function getGrainPattern(ctx) {
  if (cachedGrainPattern) return cachedGrainPattern;
  const tile = document.createElement("canvas");
  tile.width = 128;
  tile.height = 128;
  const tctx = tile.getContext("2d");
  const img = tctx.createImageData(128, 128);
  let seed = 1337;
  for (let i = 0; i < img.data.length; i += 4) {
    seed = (seed * 16807) % 2147483647;
    const v = seed % 2 === 0 ? 32 : 235;
    img.data[i] = v;
    img.data[i + 1] = v - 4;
    img.data[i + 2] = v;
    img.data[i + 3] = 5;
  }
  tctx.putImageData(img, 0, 0);
  cachedGrainPattern = ctx.createPattern(tile, "repeat");
  return cachedGrainPattern;
}

function getCrumpledPaperCanvas(bgHex) {
  if (cachedCrumpledCanvas && cachedCrumpledCanvas._bgHex === bgHex) {
    return cachedCrumpledCanvas;
  }
  const off = document.createElement("canvas");
  off.width = CARD_W;
  off.height = CARD_H;
  off._bgHex = bgHex;
  const octx = off.getContext("2d");

  octx.fillStyle = bgHex;
  octx.fillRect(0, 0, CARD_W, CARD_H);

  // 柔和多向折痕光照肌理（还原 Demo 4 特种纸触感）
  let seed = 4242;
  const rnd = () => {
    seed = (seed * 48271) % 2147483647;
    return (seed % 10000) / 10000;
  };
  for (let i = 0; i < 46; i++) {
    const x1 = rnd() * CARD_W;
    const y1 = rnd() * CARD_H;
    const angle = rnd() * Math.PI * 2;
    const len = 180 + rnd() * 540;
    const x2 = x1 + Math.cos(angle) * len;
    const y2 = y1 + Math.sin(angle) * len;
    const nx = -Math.sin(angle) * 48;
    const ny = Math.cos(angle) * 48;
    const grad = octx.createLinearGradient(x1 - nx, y1 - ny, x1 + nx, y1 + ny);
    grad.addColorStop(0, "rgba(0,0,0,0)");
    grad.addColorStop(0.45, i % 2 === 0 ? "rgba(0,0,0,0.028)" : "rgba(255,255,255,0.22)");
    grad.addColorStop(0.55, i % 2 === 0 ? "rgba(255,255,255,0.24)" : "rgba(0,0,0,0.022)");
    grad.addColorStop(1, "rgba(0,0,0,0)");

    octx.save();
    octx.fillStyle = grad;
    octx.beginPath();
    octx.moveTo(x1 - nx, y1 - ny);
    octx.lineTo(x2 - nx, y2 - ny);
    octx.lineTo(x2 + nx, y2 + ny);
    octx.lineTo(x1 + nx, y1 + ny);
    octx.closePath();
    octx.fill();
    octx.restore();
  }

  // 微细纸纤维颗粒
  const g = getGrainPattern(octx);
  if (g) {
    octx.save();
    octx.globalAlpha = 1.8;
    octx.fillStyle = g;
    octx.fillRect(0, 0, CARD_W, CARD_H);
    octx.restore();
  }

  cachedCrumpledCanvas = off;
  return off;
}

/* ---------------- Demo 1 植物角落线稿 ---------------- */

function drawPetalCluster(ctx, cx, cy, scale, rot) {
  ctx.save();
  ctx.translate(cx, cy);
  ctx.rotate(rot);
  ctx.scale(scale, scale);
  for (let i = 0; i < 5; i++) {
    ctx.save();
    ctx.rotate((i * Math.PI * 2) / 5);
    ctx.beginPath();
    ctx.moveTo(0, -6);
    ctx.bezierCurveTo(-18, -28, -22, -52, 0, -58);
    ctx.bezierCurveTo(22, -52, 18, -28, 0, -6);
    ctx.stroke();
    ctx.restore();
  }
  ctx.beginPath();
  ctx.arc(0, 0, 5, 0, Math.PI * 2);
  ctx.stroke();
  ctx.restore();
}

function drawLeafSprig(ctx, x, y, len, angle) {
  ctx.save();
  ctx.translate(x, y);
  ctx.rotate(angle);
  ctx.beginPath();
  ctx.moveTo(0, 0);
  ctx.quadraticCurveTo(len * 0.45, -len * 0.14, len, -len * 0.04);
  ctx.stroke();
  for (let t = 0.28; t <= 0.84; t += 0.28) {
    const lx = len * t;
    const ly = -len * 0.08 * Math.sin(t * Math.PI);
    const side = Math.round(t * 10) % 2 === 0 ? 1 : -1;
    ctx.beginPath();
    ctx.moveTo(lx, ly);
    ctx.quadraticCurveTo(lx + 16, ly + side * 24, lx + 38, ly + side * 12);
    ctx.quadraticCurveTo(lx + 20, ly - side * 4, lx, ly);
    ctx.stroke();
  }
  ctx.restore();
}

function drawBotanicalAccents(ctx, theme, slideIdx, isCover) {
  ctx.save();
  ctx.strokeStyle = theme.floral;
  ctx.lineWidth = 1.45;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  if (isCover) {
    drawPetalCluster(ctx, 118, 92, 0.95, 0.2);
    drawLeafSprig(ctx, 168, 86, 130, 0.12);
    drawPetalCluster(ctx, 520, 48, 0.78, -0.3);
    drawPetalCluster(ctx, 932, 112, 1.08, 0.45);
    drawLeafSprig(ctx, 835, 118, 120, 2.85);
    drawPetalCluster(ctx, 1022, 640, 0.92, 0.7);
    drawLeafSprig(ctx, 1030, 745, 110, 1.75);
    drawPetalCluster(ctx, 92, 1295, 0.8, 0.15);
    drawLeafSprig(ctx, 146, 1310, 95, -0.2);
  } else {
    const shift = (slideIdx % 3) * 45;
    drawPetalCluster(ctx, 895 - shift, 74, 0.85, 0.35 + slideIdx * 0.2);
    drawLeafSprig(ctx, 795 - shift, 78, 110, 0.05);
    drawPetalCluster(ctx, 1025, 480 + shift, 0.82, 0.8);
    drawLeafSprig(ctx, 78, 1288, 105, -0.22);
  }
  ctx.restore();
}

/* ---------------- 贴纸角标（支持 Seedream 透明 PNG 与轻量默认徽章） ---------------- */

function drawDefaultCornerMotif(ctx, cx, cy, theme) {
  // 对标 Demo 4 右上角淡黄/莫兰迪点缀贴纸质感（无 Seedream 实图时轻柔点缀）
  ctx.save();
  ctx.translate(cx, cy);
  ctx.rotate(0.18);
  ctx.fillStyle = "rgba(255, 252, 244, 0.92)";
  ctx.strokeStyle = theme.accentSoft;
  ctx.lineWidth = 4;
  ctx.beginPath();
  ctx.arc(0, 0, 56, 0, Math.PI * 2);
  ctx.fill();
  ctx.stroke();

  ctx.strokeStyle = theme.accent;
  ctx.lineWidth = 2.5;
  ctx.setLineDash([6, 5]);
  ctx.beginPath();
  ctx.arc(0, 0, 44, 0, Math.PI * 2);
  ctx.stroke();
  ctx.setLineDash([]);

  // 中心温和四瓣小花/星芒
  ctx.fillStyle = theme.pillBg;
  for (let i = 0; i < 6; i++) {
    ctx.save();
    ctx.rotate((i * Math.PI) / 3);
    ctx.beginPath();
    ctx.ellipse(0, -21, 9, 16, 0, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();
  }
  ctx.fillStyle = theme.accent;
  ctx.beginPath();
  ctx.arc(0, 0, 8, 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();
}

function drawStickerOverlay(ctx, styleCfg, theme, projectId, onAssetLoaded, titleRightX, titleTopY) {
  if (styleCfg.stickerPos === "none") return;
  const cx =
    styleCfg.stickerPos === "bottom-right"
      ? 920
      : Math.min(930, Math.max(760, (titleRightX || 820) + 26));
  const cy =
    styleCfg.stickerPos === "bottom-right" ? 1235 : Math.max(198, (titleTopY || 210) + 12);

  if (styleCfg.stickerImageId && projectId) {
    const url = `/api/projects/${projectId}/images/${styleCfg.stickerImageId}/file`;
    const im = loadImageCached(url, onAssetLoaded);
    if (im) {
      ctx.save();
      ctx.translate(cx, cy);
      ctx.rotate(0.14);
      ctx.shadowColor = "rgba(0,0,0,0.14)";
      ctx.shadowBlur = 14;
      ctx.shadowOffsetY = 5;
      const box = 142;
      const scale = Math.min(box / im.naturalWidth, box / im.naturalHeight);
      const dw = im.naturalWidth * scale;
      const dh = im.naturalHeight * scale;
      ctx.drawImage(im, -dw / 2, -dh / 2, dw, dh);
      ctx.restore();
      return;
    }
  }
  drawDefaultCornerMotif(ctx, cx, cy, theme);
}

/* ---------------- CJK + 混排富文本换行引擎 ---------------- */

const NO_LINE_START = new Set("，。、；：！？》）】”’.,;:!?)%");
const NO_LINE_END = new Set("《（【“‘([");

function tokenizeRich(text) {
  const tokens = [];
  const raw = String(text || "");
  const parts = raw.split(/(\*\*[^*]+\*\*)/g);
  for (const part of parts) {
    if (!part) continue;
    const isBold = part.startsWith("**") && part.endsWith("**") && part.length > 4;
    const content = isBold ? part.slice(2, -2) : part;
    const pieces = content.match(/[A-Za-z0-9][A-Za-z0-9._/%+~～\u2010-\u2015\u2212\uFF0D-]*|\s+|./gu) || [];
    for (const p of pieces) {
      if (p === "\n") tokens.push({ text: "\n", bold: isBold, newline: true });
      else tokens.push({ text: p, bold: isBold, newline: false });
    }
  }
  return tokens;
}

function setFont(ctx, size, weight, family) {
  ctx.font = `${weight} ${size}px ${family}`;
}

function measureRichLines(ctx, text, maxW, fontSize, fontFamily, { baseWeight = 400, boldWeight = 700, forceLines = false } = {}) {
  if (forceLines) {
    const manualLines = String(text || "")
      .split("\n")
      .map((s) => s.trim())
      .filter(Boolean);
    const out = [];
    for (const mline of manualLines) {
      out.push(...measureRichLines(ctx, mline, maxW, fontSize, fontFamily, { baseWeight, boldWeight, forceLines: false }));
    }
    return out;
  }

  const tokens = tokenizeRich(text);
  const lines = [];
  let current = [];
  let curW = 0;

  for (const tok of tokens) {
    if (tok.newline) {
      lines.push(current);
      current = [];
      curW = 0;
      continue;
    }
    if (!current.length && /^\s+$/.test(tok.text)) continue;

    setFont(ctx, fontSize, tok.bold ? boldWeight : baseWeight, fontFamily);
    const w = ctx.measureText(tok.text).width;
    if (curW + w > maxW && current.length > 0) {
      if (NO_LINE_START.has(tok.text.trim())) {
        current.push(tok);
        lines.push(current);
        current = [];
        curW = 0;
        continue;
      }
      let carried = null;
      if (current.length > 1 && NO_LINE_END.has(current[current.length - 1].text)) {
        carried = current.pop();
      }
      lines.push(current);
      current = carried ? [carried] : [];
      curW = carried
        ? (() => {
            setFont(ctx, fontSize, carried.bold ? boldWeight : baseWeight, fontFamily);
            return ctx.measureText(carried.text).width;
          })()
        : 0;
      if (/^\s+$/.test(tok.text)) continue;
    }
    current.push(tok);
    curW += w;
  }
  if (current.length || !lines.length) lines.push(current);
  return lines;
}

function measureLineWidth(ctx, line, fontSize, fontFamily, baseWeight, boldWeight) {
  let w = 0;
  for (const tok of line) {
    setFont(ctx, fontSize, tok.bold ? boldWeight : baseWeight, fontFamily);
    w += ctx.measureText(tok.text).width;
  }
  return w;
}

function drawRichLines(
  ctx,
  lines,
  x,
  startY,
  fontSize,
  lineHeight,
  fontFamily,
  { baseColor, boldColor, baseWeight = 400, boldWeight = 700, align = "left", centerX = CARD_W / 2 }
) {
  let y = startY;
  const step = fontSize * lineHeight;
  for (const line of lines) {
    const lw = measureLineWidth(ctx, line, fontSize, fontFamily, baseWeight, boldWeight);
    let cx = align === "center" ? centerX - lw / 2 : x;
    for (const tok of line) {
      setFont(ctx, fontSize, tok.bold ? boldWeight : baseWeight, fontFamily);
      ctx.fillStyle = tok.bold ? boldColor : baseColor;
      ctx.fillText(tok.text, cx, y);
      cx += ctx.measureText(tok.text).width;
    }
    y += step;
  }
  return startY + lines.length * step;
}

/* ---------------- 编号弧形下划线 ---------------- */

function drawNumberBadge(ctx, numStr, x, y, theme, fontCfg) {
  const label = String(numStr || "01").padStart(2, "0");
  ctx.save();
  setFont(ctx, 41, 700, fontCfg.numFont);
  ctx.fillStyle = theme.accent;
  ctx.textBaseline = "top";
  ctx.fillText(label, x, y);
  const w = ctx.measureText(label).width;
  const uy = y + 51;
  ctx.strokeStyle = theme.accent;
  ctx.lineWidth = 2.6;
  ctx.lineCap = "round";
  ctx.beginPath();
  ctx.moveTo(x - 2, uy + 1.5);
  ctx.quadraticCurveTo(x + w * 0.48, uy - 2.2, x + w + 4, uy + 0.5);
  ctx.stroke();
  ctx.restore();
}

/* ---------------- 原稿实拍图卡渲染 (type === "photo") ---------------- */

function renderPhotoSlide(ctx, card, idx, total, theme, fontCfg, projectId, onAssetLoaded) {
  ctx.fillStyle = theme.bg;
  ctx.fillRect(0, 0, CARD_W, CARD_H);
  const g = getGrainPattern(ctx);
  if (g) {
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, CARD_W, CARD_H);
  }

  const url = projectId && card.image_id ? `/api/projects/${projectId}/images/${card.image_id}/file` : "";
  const im = url ? loadImageCached(url, onAssetLoaded) : null;
  const fitMode = card.fit_mode || "contain";

  if (im && im.naturalWidth > 0) {
    if (fitMode === "cover") {
      const scale = Math.max(CARD_W / im.naturalWidth, CARD_H / im.naturalHeight);
      const dw = im.naturalWidth * scale;
      const dh = im.naturalHeight * scale;
      ctx.drawImage(im, (CARD_W - dw) / 2, (CARD_H - dh) / 2, dw, dh);
      // 底部微渐变字幕条
      if (card.caption) {
        const grad = ctx.createLinearGradient(0, CARD_H - 220, 0, CARD_H);
        grad.addColorStop(0, "rgba(0,0,0,0)");
        grad.addColorStop(1, "rgba(20,18,16,0.68)");
        ctx.fillStyle = grad;
        ctx.fillRect(0, CARD_H - 220, CARD_W, 220);
        ctx.save();
        ctx.textBaseline = "bottom";
        setFont(ctx, 28, 500, fontCfg.sansFont);
        ctx.fillStyle = "#ffffff";
        ctx.fillText(cleanText(card.caption).slice(0, 32), 56, CARD_H - 54);
        ctx.restore();
      }
    } else {
      // 编辑装裱风：细框线 + 完整原比例居中照片 + 图注
      ctx.save();
      ctx.strokeStyle = theme.accentSoft;
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.moveTo(46, 0);
      ctx.lineTo(46, CARD_H);
      ctx.moveTo(0, 128);
      ctx.lineTo(CARD_W, 128);
      ctx.moveTo(0, 1364);
      ctx.lineTo(CARD_W, 1364);
      ctx.stroke();
      ctx.restore();

      ctx.save();
      ctx.textBaseline = "top";
      setFont(ctx, 24, 500, fontCfg.sansFont);
      ctx.fillStyle = theme.inkMuted;
      ctx.fillText("卓蔚宝贝 · 现场原图", 78, 66);
      const pTxt = `${idx + 1}/${total}`;
      setFont(ctx, 26, 600, fontCfg.numFont);
      ctx.fillText(pTxt, 1002 - ctx.measureText(pTxt).width, 64);
      ctx.restore();

      const maxW = 920;
      const maxH = 1040;
      const scale = Math.min(maxW / im.naturalWidth, maxH / im.naturalHeight);
      const dw = im.naturalWidth * scale;
      const dh = im.naturalHeight * scale;
      const dx = (CARD_W - dw) / 2;
      const dy = 186 + (maxH - dh) / 2;

      ctx.save();
      ctx.fillStyle = "#ffffff";
      ctx.shadowColor = "rgba(27,24,21,0.10)";
      ctx.shadowBlur = 24;
      ctx.shadowOffsetY = 8;
      ctx.fillRect(dx - 12, dy - 12, dw + 24, dh + 24);
      ctx.restore();
      ctx.drawImage(im, dx, dy, dw, dh);

      if (card.caption) {
        ctx.save();
        ctx.textBaseline = "top";
        const capLines = measureRichLines(ctx, cleanText(card.caption), 860, 28, fontCfg.bodyFont);
        drawRichLines(ctx, capLines.slice(0, 2), 78, dy + dh + 32, 28, 1.5, fontCfg.bodyFont, {
          baseColor: theme.inkMuted,
          boldColor: theme.accent,
          align: "center",
        });
        ctx.restore();
      }
      ctx.save();
      ctx.textBaseline = "top";
      setFont(ctx, 21, 400, fontCfg.sansFont);
      ctx.fillStyle = theme.inkMuted;
      ctx.fillText("卓蔚宝贝支持中心 · dravet.cn", 78, 1390);
      ctx.restore();
    }
  } else {
    ctx.save();
    ctx.textBaseline = "middle";
    setFont(ctx, 30, 500, fontCfg.sansFont);
    ctx.fillStyle = theme.inkMuted;
    const msg = "正在加载原稿配图…";
    ctx.fillText(msg, (CARD_W - ctx.measureText(msg).width) / 2, CARD_H / 2);
    ctx.restore();
  }

  return { overflow: false };
}

/* ---------------- Demo 4 纸纹双色大字报渲染 ---------------- */

function renderPaperBoldCard(ctx, card, idx, total, theme, fontCfg, styleCfg, projectId, onAssetLoaded) {
  const crumpled = getCrumpledPaperCanvas(theme.bg);
  ctx.drawImage(crumpled, 0, 0);

  ctx.textBaseline = "top";
  const sc = styleCfg.fontScale;

  // 1. 顶部机构背书眉题 + 空心双线长横杠
  const eyebrow = cleanText(card?.eyebrow || "卓蔚宝贝支持中心 · 科普档案");
  ctx.save();
  setFont(ctx, 30, 500, fontCfg.sansFont);
  ctx.fillStyle = "#222222";
  ctx.fillText(eyebrow, 90, 96);
  const ew = ctx.measureText(eyebrow).width;
  const barX = 90 + ew + 22;
  const barW = Math.min(220, Math.max(96, 980 - barX));
  ctx.strokeStyle = "#3a3a3a";
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.roundRect(barX, 110, barW, 8, 4);
  ctx.stroke();

  const pTxt = `${idx + 1}/${Math.max(1, total)}`;
  setFont(ctx, 24, 600, fontCfg.numFont);
  ctx.fillStyle = theme.inkMuted;
  ctx.fillText(pTxt, 996 - ctx.measureText(pTxt).width, 98);
  ctx.restore();

  // 2. 居中双色特粗主标题（第一行主题彩色，第二行墨黑）
  const rawTitle = cleanText(card?.title || "Dravet 综合征\n关键认知纠偏").replace(/\*\*/g, "");
  const parts = rawTitle.split("\n").map((s) => s.trim()).filter(Boolean);
  const line1 = parts[0] || rawTitle;
  const line2 = parts[1] || "";

  let titleSize = Math.round(88 * sc);
  const maxTitleW = 900;
  while (titleSize > 56) {
    setFont(ctx, titleSize, fontCfg.titleWeight, fontCfg.titleFont);
    if (ctx.measureText(line1).width <= maxTitleW && (!line2 || ctx.measureText(line2).width <= maxTitleW)) break;
    titleSize -= 4;
  }

  let y = 205;
  setFont(ctx, titleSize, fontCfg.titleWeight, fontCfg.titleFont);
  const w1 = ctx.measureText(line1).width;
  const x1 = (CARD_W - w1) / 2;
  ctx.fillStyle = theme.accent;
  ctx.fillText(line1, x1, y);
  const titleRightX = x1 + w1;
  y += Math.round(titleSize * 1.24);

  if (line2) {
    const w2 = ctx.measureText(line2).width;
    ctx.fillStyle = "#141414";
    ctx.fillText(line2, (CARD_W - w2) / 2, y);
    y += Math.round(titleSize * 1.28);
  }

  // 右上角 Seedream 透明贴纸 / 轻点缀徽章（正好压在第一行标题肩部外缘，不挡文字）
  drawStickerOverlay(ctx, styleCfg, theme, projectId, onAssetLoaded, titleRightX, 200);

  // 3. 居中浅底高亮胶囊条（1、……）
  const item = (card?.items || [])[0] || {};
  const rawPill = cleanText(item.pill_text || item.lead_tag || "关键要点梳理");
  const numInt = parseInt(item.num || String(idx + 1), 10) || idx + 1;
  const pillLabel = /^\d+[、.)]/.test(rawPill) ? rawPill : `${numInt}、${rawPill}`;

  let pillSize = Math.round(45 * sc);
  let pillLines = measureRichLines(ctx, pillLabel, 820, pillSize, fontCfg.sansFont, { baseWeight: 700 });
  while (pillLines.length > 2 && pillSize > 32) {
    pillSize -= 3;
    pillLines = measureRichLines(ctx, pillLabel, 820, pillSize, fontCfg.sansFont, { baseWeight: 700 });
  }

  y += 38;
  const pillPadX = 28;
  const pillPadY = 12;
  const pillLineStep = Math.round(pillSize * 1.38);
  pillLines.forEach((pl, pIdx) => {
    const lw = measureLineWidth(ctx, pl, pillSize, fontCfg.sansFont, 700, 700);
    const rx = (CARD_W - lw) / 2 - pillPadX;
    const ry = y + pIdx * (pillLineStep + 6) - pillPadY * 0.4;
    ctx.save();
    ctx.fillStyle = theme.pillBg;
    ctx.fillRect(rx, ry, lw + pillPadX * 2, pillSize + pillPadY * 1.35);
    ctx.restore();
  });
  drawRichLines(ctx, pillLines, 0, y, pillSize, 1.44, fontCfg.sansFont, {
    baseColor: "#141414",
    boldColor: "#141414",
    baseWeight: 700,
    align: "center",
  });
  y += pillLines.length * Math.round(pillSize * 1.44) + 54;

  // 4. 双色重点强调大字报正文
  const bodyRaw = cleanText(item.body || card?.lead || "");
  const callout = cleanText(card?.callout || "").replace(/\*\*/g, "");
  const calloutReserve = callout ? 132 : 74;
  const safeBottom = CARD_H - calloutReserve;

  let bodySize = Math.round(42 * sc);
  const bodyMaxW = 860;
  let bodyLines = measureRichLines(ctx, bodyRaw, bodyMaxW, bodySize, fontCfg.bodyFont, {
    baseWeight: Math.max(fontCfg.bodyWeight, 500),
    boldWeight: 700,
  });
  while (bodyLines.length * bodySize * 1.74 > safeBottom - y && bodySize > 28) {
    bodySize -= 2;
    bodyLines = measureRichLines(ctx, bodyRaw, bodyMaxW, bodySize, fontCfg.bodyFont, {
      baseWeight: Math.max(fontCfg.bodyWeight, 500),
      boldWeight: 700,
    });
  }
  const overflow = bodyLines.length * bodySize * 1.74 > safeBottom - y;

  drawRichLines(ctx, bodyLines, 110, y, bodySize, 1.74, fontCfg.bodyFont, {
    baseColor: "#1b1b1b",
    boldColor: theme.accent,
    baseWeight: Math.max(fontCfg.bodyWeight, 500),
    boldWeight: 700,
    align: "left",
  });

  // 5. 末页免责提醒 + 署名
  if (callout) {
    const cLines = measureRichLines(ctx, callout, 860, 23, fontCfg.sansFont);
    const ch = cLines.length * 23 * 1.55 + 28;
    const cy = CARD_H - 64 - ch;
    ctx.save();
    ctx.fillStyle = theme.calloutBg;
    ctx.fillRect(110, cy, 860, ch);
    ctx.fillStyle = theme.accent;
    ctx.fillRect(110, cy, 5, ch);
    ctx.restore();
    drawRichLines(ctx, cLines, 130, cy + 14, 23, 1.55, fontCfg.sansFont, {
      baseColor: theme.inkMuted,
      boldColor: theme.accent,
    });
  }

  ctx.save();
  setFont(ctx, 21, 400, fontCfg.sansFont);
  ctx.fillStyle = theme.inkMuted;
  ctx.fillText(cleanText(card?.footer || "卓蔚宝贝支持中心 · dravet.cn"), 110, CARD_H - 44);
  ctx.restore();

  return { overflow };
}

/* ---------------- Demo 1 手账衬线清单卡渲染 ---------------- */

function renderEditorialListCard(ctx, card, idx, total, theme, fontCfg, styleCfg) {
  const isCover = idx === 0 || card?.type === "cover";
  const topLineY = isCover ? 216 : 136;
  const botLineY = 1364;
  const leftMarginX = 46;
  const contentX = 78;
  const bodyX = 186;
  const rightMarginX = 1002;
  const fullW = rightMarginX - contentX; // 924
  const bodyW = rightMarginX - bodyX; // 816
  const sc = styleCfg.fontScale;

  ctx.fillStyle = theme.bg;
  ctx.fillRect(0, 0, CARD_W, CARD_H);
  const grain = getGrainPattern(ctx);
  if (grain) {
    ctx.fillStyle = grain;
    ctx.fillRect(0, 0, CARD_W, CARD_H);
  }

  ctx.save();
  ctx.strokeStyle = theme.accentSoft;
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.moveTo(leftMarginX, 0);
  ctx.lineTo(leftMarginX, CARD_H);
  ctx.moveTo(0, topLineY);
  ctx.lineTo(CARD_W, topLineY);
  ctx.moveTo(0, botLineY);
  ctx.lineTo(CARD_W, botLineY);
  ctx.stroke();
  ctx.restore();

  drawBotanicalAccents(ctx, theme, idx, isCover);
  ctx.textBaseline = "top";
  let overflow = false;

  const headerLeft = isCover ? card?.eyebrow || "卓蔚宝贝 · 科普清单" : card?.header_title || "科普要点续览";
  ctx.save();
  setFont(ctx, 25, 500, fontCfg.sansFont);
  ctx.fillStyle = theme.inkMuted;
  ctx.fillText(cleanText(headerLeft), contentX, isCover ? 74 : 66);

  const pageLabel = `${idx + 1}/${Math.max(1, total)}`;
  setFont(ctx, 26, 600, fontCfg.numFont);
  ctx.fillText(pageLabel, rightMarginX - ctx.measureText(pageLabel).width, isCover ? 72 : 64);
  ctx.restore();

  if (isCover) {
    let y = 264;
    const rawTitle = cleanText(card?.title || "Dravet 综合征\n关键要点梳理").replace(/\*\*/g, "");
    let titleSize = Math.round(90 * sc);
    let titleLines = measureRichLines(ctx, rawTitle, fullW, titleSize, fontCfg.titleFont, {
      baseWeight: fontCfg.titleWeight,
      forceLines: true,
    });
    while (titleLines.length > 2 && titleSize > 66) {
      titleSize -= 6;
      titleLines = measureRichLines(ctx, rawTitle, fullW, titleSize, fontCfg.titleFont, {
        baseWeight: fontCfg.titleWeight,
        forceLines: true,
      });
    }
    y = drawRichLines(ctx, titleLines, contentX, y, titleSize, 1.24, fontCfg.titleFont, {
      baseColor: theme.accent,
      boldColor: theme.accent,
      baseWeight: fontCfg.titleWeight,
    });

    const leadText = cleanText(card?.lead || "").replace(/\*\*/g, "");
    if (leadText) {
      y += 40;
      const leadSize = Math.round(38 * sc);
      const leadLines = measureRichLines(ctx, leadText, fullW - 10, leadSize, fontCfg.bodyFont, { baseWeight: 500 });
      y = drawRichLines(ctx, leadLines, contentX, y, leadSize, 1.62, fontCfg.bodyFont, {
        baseColor: theme.accent,
        boldColor: theme.accent,
        baseWeight: 500,
      });
    }

    const introText = cleanText(card?.intro_line || "").replace(/\*\*/g, "");
    if (introText) {
      y += 44;
      const introSize = Math.round(35 * sc);
      const introLines = measureRichLines(ctx, introText, fullW, introSize, fontCfg.bodyFont, { baseWeight: 500 });
      y = drawRichLines(ctx, introLines, contentX, y, introSize, 1.5, fontCfg.bodyFont, {
        baseColor: theme.accent,
        boldColor: theme.accent,
        baseWeight: 500,
      });
    }

    const firstItem = (card?.items || [])[0];
    if (firstItem) {
      y += 34;
      const bodyStr = firstItem.lead_tag
        ? `**${firstItem.lead_tag}**｜${firstItem.body || ""}`
        : String(firstItem.body || "");
      let bodySize = Math.round(34 * sc);
      const availH = botLineY - 46 - y;
      let bodyLines = measureRichLines(ctx, bodyStr, bodyW, bodySize, fontCfg.bodyFont, {
        baseWeight: fontCfg.bodyWeight,
        boldWeight: 700,
      });
      while (bodyLines.length * bodySize * 1.72 > availH && bodySize > 26) {
        bodySize -= 2;
        bodyLines = measureRichLines(ctx, bodyStr, bodyW, bodySize, fontCfg.bodyFont, {
          baseWeight: fontCfg.bodyWeight,
          boldWeight: 700,
        });
      }
      if (bodyLines.length * bodySize * 1.72 > availH) overflow = true;

      drawNumberBadge(ctx, firstItem.num || "01", contentX, y + 4, theme, fontCfg);
      drawRichLines(ctx, bodyLines, bodyX, y, bodySize, 1.72, fontCfg.bodyFont, {
        baseColor: theme.ink,
        boldColor: theme.accent,
        baseWeight: fontCfg.bodyWeight,
        boldWeight: 700,
      });
    }
  } else {
    const items = (card?.items || []).slice(0, 3);
    const callout = cleanText(card?.callout || "").replace(/\*\*/g, "");
    const calloutLines = callout ? measureRichLines(ctx, callout, fullW - 44, 25, fontCfg.sansFont) : [];
    const calloutH = calloutLines.length ? calloutLines.length * 25 * 1.62 + 38 : 0;

    let bodySize = Math.round((items.length <= 1 ? 36 : items.length === 2 ? 34 : 30) * sc);
    const itemGap = items.length <= 2 ? 68 : 44;
    const topStartY = 204;
    const safeBottomY = botLineY - 34 - (calloutH ? calloutH + 34 : 0);

    const measureAll = (sz) => {
      let totalH = 0;
      const blocks = items.map((it) => {
        const text = it.lead_tag ? `**${it.lead_tag}**｜${it.body || ""}` : String(it.body || "");
        const lines = measureRichLines(ctx, text, bodyW, sz, fontCfg.bodyFont, {
          baseWeight: fontCfg.bodyWeight,
          boldWeight: 700,
        });
        const h = Math.max(84, lines.length * sz * 1.72);
        totalH += h;
        return { it, lines, h };
      });
      if (blocks.length > 1) totalH += (blocks.length - 1) * itemGap;
      return { totalH, blocks };
    };

    let layout = measureAll(bodySize);
    while (layout.totalH > safeBottomY - topStartY && bodySize > 26) {
      bodySize -= 2;
      layout = measureAll(bodySize);
    }
    if (layout.totalH > safeBottomY - topStartY) overflow = true;

    let y = topStartY;
    layout.blocks.forEach((blk, bIdx) => {
      drawNumberBadge(ctx, blk.it.num || String(idx * 2 + bIdx).padStart(2, "0"), contentX, y + 4, theme, fontCfg);
      drawRichLines(ctx, blk.lines, bodyX, y, bodySize, 1.72, fontCfg.bodyFont, {
        baseColor: theme.ink,
        boldColor: theme.accent,
        baseWeight: fontCfg.bodyWeight,
        boldWeight: 700,
      });
      y += blk.h;
      if (bIdx < layout.blocks.length - 1) {
        const divY = y + itemGap * 0.48;
        ctx.save();
        ctx.strokeStyle = theme.accentSoft;
        ctx.setLineDash([4, 7]);
        ctx.lineWidth = 1.4;
        ctx.beginPath();
        ctx.moveTo(bodyX, divY);
        ctx.lineTo(rightMarginX, divY);
        ctx.stroke();
        ctx.restore();
        y += itemGap;
      }
    });

    if (calloutLines.length) {
      const boxY = Math.max(y + 34, botLineY - 34 - calloutH);
      ctx.save();
      ctx.fillStyle = theme.calloutBg;
      ctx.fillRect(contentX, boxY, fullW, calloutH);
      ctx.fillStyle = theme.accent;
      ctx.fillRect(contentX, boxY, 5, calloutH);
      ctx.restore();
      drawRichLines(ctx, calloutLines, contentX + 24, boxY + 19, 25, 1.62, fontCfg.sansFont, {
        baseColor: theme.ink,
        boldColor: theme.accent,
      });
    }
  }

  ctx.save();
  setFont(ctx, 21, 400, fontCfg.sansFont);
  ctx.fillStyle = theme.inkMuted;
  ctx.fillText(cleanText(card?.footer || "卓蔚宝贝支持中心 · dravet.cn"), contentX, botLineY + 26);
  ctx.restore();

  return { overflow };
}

/* ---------------- 统一 Canvas 渲染主入口 ---------------- */

export function renderCardToCanvas(
  card,
  idx,
  total,
  { themeId = "rose_journal", templateId = "editorial_list", cardStyle = {}, projectId = "", onAssetLoaded = null, renderScale = 1 } = {}
) {
  const theme = getCardTheme(themeId);
  const styleCfg = {
    fontPreset: cardStyle.fontPreset || (templateId === "paper_bold" ? "poster_heavy" : "editorial_serif"),
    fontScale: Number(cardStyle.fontScale) > 0.7 ? Number(cardStyle.fontScale) : 1.0,
    stickerPos: cardStyle.stickerPos || "top-right",
    stickerImageId: cardStyle.stickerImageId || "",
  };
  const fontCfg = getFontPreset(styleCfg.fontPreset, templateId);
  const scale = Math.max(0.25, Math.min(1, Number(renderScale) || 1));

  const canvas = document.createElement("canvas");
  canvas.width = Math.round(CARD_W * scale);
  canvas.height = Math.round(CARD_H * scale);
  const ctx = canvas.getContext("2d");
  ctx.save();
  if (scale !== 1) ctx.scale(scale, scale);

  let result;
  if (card?.type === "photo") {
    result = renderPhotoSlide(ctx, card, idx, total, theme, fontCfg, projectId, onAssetLoaded);
  } else if (templateId === "paper_bold") {
    result = renderPaperBoldCard(ctx, card, idx, total, theme, fontCfg, styleCfg, projectId, onAssetLoaded);
  } else {
    result = renderEditorialListCard(ctx, card, idx, total, theme, fontCfg, styleCfg);
  }
  ctx.restore();

  let dataUrl = "";
  if (scale < 1) {
    const webp = canvas.toDataURL("image/webp", 0.88);
    dataUrl = webp.startsWith("data:image/webp") ? webp : canvas.toDataURL("image/png");
  } else {
    dataUrl = canvas.toDataURL("image/png");
  }

  return {
    canvas,
    dataUrl,
    overflow: !!result?.overflow,
  };
}

/* ---------------- 单页 PNG 与纯前端 ZIP 导出 ---------------- */

export function downloadSingleCardPng(dataUrl, filename) {
  const a = document.createElement("a");
  a.href = dataUrl;
  a.download = filename;
  a.click();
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
  const b64 = dataUrl.split(",", 2)[1] || "";
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

function buildStoreZip(entries) {
  const enc = new TextEncoder();
  const localParts = [];
  const centralParts = [];
  let offset = 0;

  for (const { name, bytes } of entries) {
    const nameBytes = enc.encode(name);
    const crc = crc32(bytes);
    const size = bytes.length;

    const lfh = new ArrayBuffer(30 + nameBytes.length);
    const lv = new DataView(lfh);
    lv.setUint32(0, 0x04034b50, true);
    lv.setUint16(4, 20, true);
    lv.setUint16(6, 0x0800, true);
    lv.setUint16(8, 0, true);
    lv.setUint16(10, 0, true);
    lv.setUint16(12, 0, true);
    lv.setUint32(14, crc, true);
    lv.setUint32(18, size, true);
    lv.setUint32(22, size, true);
    lv.setUint16(26, nameBytes.length, true);
    lv.setUint16(28, 0, true);
    new Uint8Array(lfh, 30).set(nameBytes);
    const lfhU8 = new Uint8Array(lfh);
    localParts.push(lfhU8, bytes);

    const cdh = new ArrayBuffer(46 + nameBytes.length);
    const cv = new DataView(cdh);
    cv.setUint32(0, 0x02014b50, true);
    cv.setUint16(4, 20, true);
    cv.setUint16(6, 20, true);
    cv.setUint16(8, 0x0800, true);
    cv.setUint16(10, 0, true);
    cv.setUint16(12, 0, true);
    cv.setUint16(14, 0, true);
    cv.setUint32(16, crc, true);
    cv.setUint32(20, size, true);
    cv.setUint32(24, size, true);
    cv.setUint16(28, nameBytes.length, true);
    cv.setUint16(30, 0, true);
    cv.setUint16(32, 0, true);
    cv.setUint16(34, 0, true);
    cv.setUint16(36, 0, true);
    cv.setUint32(38, 0, true);
    cv.setUint32(42, offset, true);
    new Uint8Array(cdh, 46).set(nameBytes);
    centralParts.push(new Uint8Array(cdh));

    offset += lfhU8.length + size;
  }

  const cdSize = centralParts.reduce((s, p) => s + p.length, 0);
  const eocd = new ArrayBuffer(22);
  const ev = new DataView(eocd);
  ev.setUint32(0, 0x06054b50, true);
  ev.setUint16(4, 0, true);
  ev.setUint16(6, 0, true);
  ev.setUint16(8, entries.length, true);
  ev.setUint16(10, entries.length, true);
  ev.setUint32(12, cdSize, true);
  ev.setUint32(16, offset, true);
  ev.setUint16(20, 0, true);

  return new Blob([...localParts, ...centralParts, new Uint8Array(eocd)], { type: "application/zip" });
}

export function downloadAllCardsZip(rendered, post, prefix = "卓蔚小红书") {
  const entries = rendered.map((r, i) => ({
    name: `${String(i + 1).padStart(2, "0")}_${i === 0 ? "封面" : "卡片"}.png`,
    bytes: dataUrlToBytes(r.dataUrl),
  }));
  const captionText = [
    `【标题】\n${post?.title || ""}`,
    `\n【正文】\n${post?.body || ""}`,
    post?.hashtags?.length ? `\n【标签】\n${post.hashtags.map((t) => `#${t}`).join(" ")}` : "",
  ]
    .filter(Boolean)
    .join("\n");
  entries.push({
    name: "小红书配文.txt",
    bytes: new TextEncoder().encode(captionText),
  });

  const blob = buildStoreZip(entries);
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${(prefix || "卓蔚小红书").replace(/[\\/:*?"<>|]/g, "_")}_图文包.zip`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
