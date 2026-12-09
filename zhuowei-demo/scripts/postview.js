/* ============================================================
   图文预览与排版工作台：小红书 / 微博 / 抖音
   ------------------------------------------------------------
   小红书核心信息层级：
     1) 默认直达「笔记详情页」（正文 + 3:4 卡片轮播优先展示）；
     2) 点手机左上角 ‹ 退回「浏览页」（双列瀑布流检查首图抓力，无任何编辑框遮挡）；
        点「浏览页」里的笔记卡片回到「笔记详情页」；
     3) 图集轨道支持拖拽重排卡片与原稿实拍图；点「＋ 插入原稿配图」弹出选图子界面（支持全选）；
     4) 配置区收敛为「版式与字体」「本页文字」「Seedream 贴纸与生图」三标签，按容器宽度自适应不压手机边框。
   ============================================================ */

import { state } from "./state.js";
import { api, imageUrl, fileToBase64, resolveApiUrl } from "./api.js";
import { BLOCKS } from "./blocks.js";
import { liveProgress } from "./progress.js";
import { iconEl, iconSvg, setBtnIconLabel } from "./icons.js";
import {
  DEFAULT_SEEDREAM_PROMPT,
  XHS_CARD_TEMPLATES,
  XHS_CARD_THEMES,
  XHS_FONT_PRESETS,
  XHS_FONT_SCALES,
  getCardStyleConfig,
  ensureDraftCards,
  switchCardTemplate,
  renderCardToCanvas,
  downloadSingleCardPng,
  downloadAllCardsZip,
} from "./xhs_cards.js";

import {
  IG_THEMES,
  ensureSocialCards,
  renderInstagramCard,
  renderVerticalReelCard,
  downloadSrtSubtitles,
  downloadSocialCardsZip,
} from "./social_cards.js";

/** 各平台发布规格。小红书 views 把「笔记详情」放在第一位作为默认首屏。 */
export const PLATFORMS = {
  xiaohongshu: {
    name: "小红书",
    ratio: "3 / 4",
    views: [
      { id: "detail", label: "笔记详情" },
      { id: "feed", label: "浏览页" },
    ],
    limits: { title: 20, body: 1000, images: 18 },
    notes: "封面 3:4 竖图 (1080×1440) · 标题 20 字内 · 正文 1000 字内 · 最多 18 张图",
  },
  weibo: {
    name: "微博",
    ratio: "1 / 1",
    views: [{ id: "feed", label: "信息流" }],
    limits: { body: 140, images: 9 },
    notes: "九宫格（1 / 4 / 9 图自动换布局）· 通稿 140 字内（平台硬上限 2000）· 最多 9 张图",
  },
  douyin: {
    name: "抖音",
    ratio: "9 / 16",
    views: [{ id: "immersive", label: "沉浸播放" }],
    limits: { title: 55, body: 300, images: 9 },
    notes: "9:16 氛围卡 + 豆包 Seed Audio 1.5 导演情感配音（自动同步字幕与 .srt 导出）",
  },
  instagram: {
    name: "Instagram",
    ratio: "4 / 5",
    views: [{ id: "carousel", label: "轮播帖子" }],
    limits: { title: 100, body: 2000, images: 10 },
    notes: "4:5 English Educational Carousel (1080×1350) · Caption <=2000 chars · No outbound links",
  },
  tiktok: {
    name: "TikTok",
    ratio: "9 / 16",
    views: [{ id: "immersive", label: "沉浸播放" }],
    limits: { title: 100, body: 400, images: 9 },
    notes: "9:16 English Beat Cards + Doubao Seed Audio 1.5 Emotional Narration & Synced .srt",
  },
  x_twitter: {
    name: "X",
    ratio: "16 / 9",
    views: [{ id: "feed", label: "推文流" }],
    limits: { body: 280, images: 4 },
    notes: "280 字符内 · 最多 4 张配图（可拖动下方图轨调整顺序）",
  },
};

const h = (tag, cls, text) => {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  if (text !== undefined && text !== null) el.textContent = text;
  return el;
};

/* ---------------- 小红书状态 ---------------- */

const xhsUi = {
  projectId: null,
  activeIdx: 0,
  panelTab: "style", // "style" | "text" | "seedream"
  generatingText: false,
  generatingSeedream: false,
  rendered: [],
  fontsHooked: false,
};

let renderTimer = null;
let saveTimer = null;
let assetRedrawQueued = false;

function syncXhsProjectReset(draft) {
  if (xhsUi.projectId !== state.projectId) {
    xhsUi.projectId = state.projectId;
    xhsUi.activeIdx = 0;
    xhsUi.panelTab = "style";
    xhsUi.generatingText = false;
    xhsUi.generatingSeedream = false;
  }
  if (draft && !draft.card_theme) draft.card_theme = "rose_journal";
  if (draft && !draft.card_template) draft.card_template = "editorial_list";
  if (draft && (!draft.card_style || typeof draft.card_style !== "object")) {
    draft.card_style = getCardStyleConfig(draft);
  }
}

function scheduleAssetRedraw() {
  if (assetRedrawQueued) return;
  assetRedrawQueued = true;
  requestAnimationFrame(() => {
    assetRedrawQueued = false;
    const draft = state.bundle?.drafts?.xiaohongshu?.payload;
    if (state.channel === "xiaohongshu" && state.view === "post" && draft) {
      renderPhoneAndFilmstripOnly(draft);
    }
  });
}

function buildRenderedDeck(draft, { renderScale = 0.5 } = {}) {
  const cards = ensureDraftCards(draft);
  if (!Array.isArray(draft.cards) || !draft.cards.length) {
    draft.cards = cards;
  }
  if (xhsUi.activeIdx >= cards.length) xhsUi.activeIdx = Math.max(0, cards.length - 1);
  const themeId = draft.card_theme || "rose_journal";
  const templateId = draft.card_template || "editorial_list";
  const cardStyle = getCardStyleConfig(draft);
  xhsUi.rendered = cards.map((card, i) =>
    renderCardToCanvas(card, i, cards.length, {
      themeId,
      templateId,
      cardStyle,
      projectId: state.projectId,
      onAssetLoaded: scheduleAssetRedraw,
      renderScale,
    })
  );
  return cards;
}

function renderCardAtFullRes(draft, idx) {
  const cards = ensureDraftCards(draft);
  const card = cards[idx];
  if (!card) return null;
  return renderCardToCanvas(card, idx, cards.length, {
    themeId: draft.card_theme || "rose_journal",
    templateId: draft.card_template || "editorial_list",
    cardStyle: getCardStyleConfig(draft),
    projectId: state.projectId,
    renderScale: 1,
  });
}

function renderDeckAtFullRes(draft) {
  const cards = ensureDraftCards(draft);
  const themeId = draft.card_theme || "rose_journal";
  const templateId = draft.card_template || "editorial_list";
  const cardStyle = getCardStyleConfig(draft);
  return cards.map((card, i) =>
    renderCardToCanvas(card, i, cards.length, {
      themeId,
      templateId,
      cardStyle,
      projectId: state.projectId,
      renderScale: 1,
    })
  );
}

function redrawActiveCardOnly(draft) {
  const cards = ensureDraftCards(draft);
  const idx = Math.max(0, Math.min(xhsUi.activeIdx, cards.length - 1));
  const card = cards[idx];
  if (!card) return;
  const rendered = renderCardToCanvas(card, idx, cards.length, {
    themeId: draft.card_theme || "rose_journal",
    templateId: draft.card_template || "editorial_list",
    cardStyle: getCardStyleConfig(draft),
    projectId: state.projectId,
    onAssetLoaded: scheduleAssetRedraw,
    renderScale: 0.5,
  });
  xhsUi.rendered[idx] = rendered;

  const slideImg = els.stage?.querySelector(".xhs-slide--card img");
  if (slideImg && state.postView === "detail") {
    slideImg.src = rendered.dataUrl;
  } else if (state.postView === "feed") {
    const feedCover = els.stage?.querySelector(".xhs-cover img");
    if (feedCover && idx === 0) feedCover.src = rendered.dataUrl;
  }
  const filmImgs = els.filmstrip?.querySelectorAll(".xhs-film-item img");
  if (filmImgs && filmImgs[idx]) {
    filmImgs[idx].src = rendered.dataUrl;
  }
}

function scheduleQuietSave(draft) {
  clearTimeout(saveTimer);
  const pid = state.projectId;
  const ch = draft?.channel || state.channel || "xiaohongshu";
  saveTimer = setTimeout(async () => {
    if (!pid || !draft) return;
    try {
      await api.saveDraft(pid, ch, draft, false);
    } catch (_) {
      /* 静默保存不打断输入 */
    }
  }, 600);
}

/* ---------------- 抖音 / IG / TikTok 卡片与音频导演状态 ---------------- */

const socialUi = {
  activeKey: "",
  igActiveIdx: 0,
  igRendered: [],
  reelActiveIdx: 0,
  reelRendered: [],
  audioByKey: {}, // `${projectId}:${channel}` -> { url, engine, model, durationMs, directorPrompt, segments, presetId, loading, showPrompt, fallbackReason }
  inspirationsCache: null,
};

function syncSocialChannelReset(channel) {
  const key = `${state.projectId || ""}:${channel || ""}`;
  if (socialUi.activeKey !== key) {
    socialUi.activeKey = key;
    socialUi.igActiveIdx = 0;
    socialUi.reelActiveIdx = 0;
  }
}

function socialAudioKey(channel) {
  return `${state.projectId || ""}:${channel || ""}`;
}

function getSocialAudioState(channel) {
  const k = socialAudioKey(channel);
  if (!socialUi.audioByKey[k]) {
    socialUi.audioByKey[k] = {
      url: "",
      engine: "",
      model: "",
      durationMs: 0,
      directorPrompt: "",
      segments: [],
      presetId: channel === "tiktok" ? "tiktok_en_empathy" : "parent_story",
      loading: false,
      showPrompt: false,
      fallbackReason: "",
    };
  }
  return socialUi.audioByKey[k];
}

function renderSocialOnly(draft) {
  if (!draft || !els.stage) return;
  const ch = draft.channel;
  const p = PLATFORMS[ch];
  if (!p) return;
  const post = extractPost(draft, state.projectId);
  const fn = (RENDERERS[ch] || {})[state.postView];
  els.stage.textContent = "";
  if (fn) els.stage.appendChild(fn(post, draft));
  els.note.textContent = `${p.name} · ${p.views.find((v) => v.id === state.postView)?.label || ""} · 图集 ${post.images.length} 页`;
}

function redrawActiveSocialCardOnly(draft) {
  const ch = draft?.channel;
  if (!ch || !els.stage) return renderSocialOnly(draft);
  const cards = draft.cards || [];
  if (ch === "instagram") {
    const idx = Math.max(0, Math.min(socialUi.igActiveIdx, Math.max(0, cards.length - 1)));
    const themeId = IG_THEMES[draft.card_theme] ? draft.card_theme : "ig_editorial";
    const r = renderInstagramCard(cards[idx], idx, cards.length, themeId);
    socialUi.igRendered[idx] = r;
    const imgEl = els.stage.querySelector(".ig-slide img");
    if (imgEl && r?.dataUrl) {
      imgEl.src = r.dataUrl;
      return;
    }
  } else if (ch === "douyin" || ch === "tiktok") {
    const idx = Math.max(0, Math.min(socialUi.reelActiveIdx, Math.max(0, cards.length - 1)));
    const r = renderVerticalReelCard(cards[idx], idx, cards.length, ch);
    socialUi.reelRendered[idx] = r;
    const imgEl = els.stage.querySelector(".dy-slide--card img");
    if (imgEl && r?.dataUrl) {
      imgEl.src = r.dataUrl;
      return;
    }
  }
  renderSocialOnly(draft);
}

/* ---------------- 草稿 → 图文所需的结构 ---------------- */

export function extractPost(draft, projectId) {
  const seq = (draft.image_sequence || []).slice().sort((a, b) => (a.order || 0) - (b.order || 0));
  const rawImages = seq.map((it) => ({
    id: it.image_id,
    caption: it.caption || "",
    role: it.role || "",
    approved: it.approval_status === "APPROVED",
    url: imageUrl(projectId, it.image_id),
  }));

  const body =
    draft.body_markdown ||
    (draft.blocks || [])
      .filter((b) => (BLOCKS[b.block_type] || {}).editable)
      .map((b) => b.text || "")
      .filter(Boolean)
      .join("\n\n");

  if (draft.channel === "xiaohongshu") {
    buildRenderedDeck(draft);
    const cardImages = xhsUi.rendered.map((r, i) => ({
      id: `card_${i + 1}`,
      caption: `图文第 ${i + 1}/${xhsUi.rendered.length} 页`,
      role: i === 0 ? "card_cover" : "card_slide",
      approved: true,
      url: r.dataUrl,
      isCard: true,
      overflow: r.overflow,
    }));
    return {
      title: draft.title || "",
      summary: draft.summary || "",
      body: mdToPlain(body),
      hashtags: (draft.hashtags || []).map((t) => String(t).replace(/^#/, "")).filter(Boolean),
      coverText: "",
      images: cardImages,
      cover: cardImages[0] || null,
      disclaimer: !!draft.disclaimer_present,
      isCardDeck: true,
    };
  }

  if (draft.channel === "instagram") {
    const igCards = ensureSocialCards(draft, "instagram");
    if (!Array.isArray(draft.cards) || !draft.cards.length) draft.cards = igCards;
    const themeId = IG_THEMES[draft.card_theme] ? draft.card_theme : "ig_editorial";
    draft.card_theme = themeId;
    socialUi.igRendered = igCards.map((c, i) => renderInstagramCard(c, i, igCards.length, themeId));
    const igImages = socialUi.igRendered.map((r, i) => ({
      id: `ig_${i + 1}`,
      caption: `Slide ${i + 1}/${socialUi.igRendered.length}`,
      role: i === 0 ? "card_cover" : "card_slide",
      approved: true,
      url: r.dataUrl,
      isCard: true,
    }));
    return {
      title: draft.title || "",
      summary: draft.summary || "",
      body: mdToPlain(body),
      hashtags: (draft.hashtags || []).map((t) => String(t).replace(/^#/, "")).filter(Boolean),
      coverText: "",
      images: igImages,
      cover: igImages[0] || null,
      disclaimer: !!draft.disclaimer_present,
      isCardDeck: true,
    };
  }

  if (draft.channel === "douyin" || draft.channel === "tiktok") {
    const rCards = ensureSocialCards(draft, draft.channel);
    if (!Array.isArray(draft.cards) || !draft.cards.length) draft.cards = rCards;
    socialUi.reelRendered = rCards.map((c, i) => renderVerticalReelCard(c, i, rCards.length, draft.channel));
    const rImages = socialUi.reelRendered.map((r, i) => ({
      id: `reel_${i + 1}`,
      caption: `${draft.channel.toUpperCase()} Slide ${i + 1}/${socialUi.reelRendered.length}`,
      role: i === 0 ? "card_cover" : "card_slide",
      approved: true,
      url: r.dataUrl,
      isCard: true,
    }));
    return {
      title: draft.title || "",
      summary: draft.summary || "",
      body: mdToPlain(body),
      hashtags: (draft.hashtags || []).map((t) => String(t).replace(/^#/, "")).filter(Boolean),
      coverText: "",
      images: rImages,
      cover: rImages[0] || null,
      disclaimer: !!draft.disclaimer_present,
      isCardDeck: true,
    };
  }

  const cover = rawImages.find((i) => i.role === "recommended_cover") || rawImages[0] || null;

  return {
    title: draft.title || "",
    summary: draft.summary || "",
    body: mdToPlain(body),
    hashtags: (draft.hashtags || []).map((t) => String(t).replace(/^#/, "")).filter(Boolean),
    coverText: draft.cover_text_suggestion || "",
    images: rawImages,
    cover,
    disclaimer: !!draft.disclaimer_present,
    isCardDeck: false,
  };
}

export function mdToPlain(md) {
  return String(md || "")
    .replace(/^#{1,6}\s*(.+)$/gm, "$1")
    .replace(/\*\*([^*]+)\*\*/g, "$1")
    .replace(/\*([^*]+)\*/g, "$1")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/^\s*[-*]\s+/gm, "• ")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

export function visibleLen(md) {
  return String(md || "")
    .replace(/^#{1,6}\s*/gm, "")
    .replace(/^\s*[-*•]\s*/gm, "")
    .replace(/\*\*([^*]+)\*\*/g, "$1")
    .replace(/\*([^*]+)\*/g, "$1")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/\s+/g, "")
    .length;
}

/* ---------------- 合规校验 ---------------- */

export function checkPost(channel, post) {
  const p = PLATFORMS[channel];
  if (!p) return [];
  const out = [];
  const add = (label, value, limit, unit) => {
    if (limit === undefined) return;
    const over = value > limit;
    out.push({ label, value, limit, unit, ok: !over, over });
  };
  add("标题", visibleLen(post.title), p.limits.title, "字");
  add("正文", visibleLen(post.body), p.limits.body, "字");
  add("图片", post.images.length, p.limits.images, "张");
  const bad = post.images.filter((i) => !i.approved).length;
  if (bad) out.push({ label: "未过审图片", value: bad, limit: 0, unit: "张", ok: false, over: true });
  return out;
}

function appendChecksBlock(container, channel, post) {
  const bar = h("div", "chk-inline-bar");
  checkPost(channel, post).forEach((c) => {
    const pill = h("span", "chk-pill");
    pill.dataset.ok = String(c.ok);
    pill.append(
      h("span", "chk-pill-name", c.label),
      h("span", "chk-pill-num num", `${c.value}/${c.limit}${c.unit}`)
    );
    bar.appendChild(pill);
  });
  if (bar.childElementCount) {
    container.appendChild(bar);
  }
}

/* ---------------- 放大检视弹层 (1080×1440) ---------------- */

function closeZoomModal() {
  if (!els.xhsZoomModal) return;
  els.xhsZoomModal.hidden = true;
  els.xhsZoomModal.textContent = "";
}

function openZoomModal(idx, draft, post) {
  const modal = els.xhsZoomModal;
  if (!modal || !xhsUi.rendered.length) return;
  const total = xhsUi.rendered.length;
  const curIdx = Math.max(0, Math.min(idx, total - 1));
  xhsUi.activeIdx = curIdx;

  modal.hidden = false;
  modal.textContent = "";

  const backdrop = h("div", "xhs-zoom-backdrop");
  backdrop.addEventListener("click", closeZoomModal);

  const shell = h("div", "xhs-zoom-shell");
  const head = h("div", "xhs-zoom-head");
  const title = h("span", "xhs-zoom-title", `1080 × 1440 高清卡片检视 · 第 ${curIdx + 1} / ${total} 页`);
  const closeBtn = h("button", "icon-btn xhs-zoom-close");
  closeBtn.type = "button";
  closeBtn.innerHTML = iconSvg("close", 15);
  closeBtn.setAttribute("aria-label", "关闭放大检视");
  closeBtn.addEventListener("click", closeZoomModal);
  head.append(title, closeBtn);

  const stage = h("div", "xhs-zoom-stage");
  const prev = h("button", "xhs-zoom-nav");
  prev.type = "button";
  prev.innerHTML = iconSvg("chevron-left", 18);
  prev.setAttribute("aria-label", "上一页");
  prev.disabled = curIdx <= 0;
  prev.addEventListener("click", () => openZoomModal(curIdx - 1, draft, post));

  const img = document.createElement("img");
  img.className = "xhs-zoom-img";
  const fullCard = renderCardAtFullRes(draft, curIdx);
  img.src = (fullCard || xhsUi.rendered[curIdx]).dataUrl;
  img.alt = `第 ${curIdx + 1} 页高清卡片`;

  const next = h("button", "xhs-zoom-nav");
  next.type = "button";
  next.innerHTML = iconSvg("chevron-right", 18);
  next.setAttribute("aria-label", "下一页");
  next.disabled = curIdx >= total - 1;
  next.addEventListener("click", () => openZoomModal(curIdx + 1, draft, post));

  stage.append(prev, img, next);
  shell.append(head, stage);
  modal.append(backdrop, shell);
}

/* ---------------- 「插入原稿配图」子界面（支持全选 + 拖拽调序） ---------------- */

function closePhotoPickerModal() {
  if (!els.xhsPhotoModal) return;
  els.xhsPhotoModal.hidden = true;
  els.xhsPhotoModal.textContent = "";
}

function openPhotoPickerModal(draft) {
  const modal = els.xhsPhotoModal;
  if (!modal) return;

  modal.hidden = false;
  modal.textContent = "";

  const backdrop = h("div", "xhs-zoom-backdrop");
  backdrop.addEventListener("click", closePhotoPickerModal);

  const shell = h("div", "xhs-photo-shell");
  const head = h("div", "xhs-photo-head");
  const titleWrap = h("div", "xhs-photo-titlewrap");
  titleWrap.appendChild(h("h3", "xhs-photo-title", "插入原稿与本地配图"));
  titleWrap.appendChild(
    h("p", "xhs-photo-sub", "勾选原稿配图或点击「＋ 上传本地图片」，加入后支持在图集轨道拖拽调序")
  );

  const headActs = h("div", "xhs-photo-head-acts");
  const upInput = document.createElement("input");
  upInput.type = "file";
  upInput.accept = "image/*";
  upInput.multiple = true;
  upInput.hidden = true;

  const upBtn = h("button", "btn btn-sm btn-quiet");
  upBtn.type = "button";
  setBtnIconLabel(upBtn, "upload", "上传本地图片", { size: 13 });
  upBtn.addEventListener("click", () => {
    upInput.value = "";
    upInput.click();
  });

  const closeBtn = h("button", "icon-btn");
  closeBtn.type = "button";
  closeBtn.innerHTML = iconSvg("close", 15);
  closeBtn.setAttribute("aria-label", "关闭");
  closeBtn.addEventListener("click", closePhotoPickerModal);
  headActs.append(upBtn, closeBtn);
  head.append(titleWrap, headActs, upInput);
  shell.appendChild(head);

  const selectedIds = new Set();
  let chosenFit = "contain";

  const body = h("div", "xhs-photo-body");
  shell.appendChild(body);

  const foot = h("div", "xhs-photo-foot");
  const fitSeg = h("div", "seg xhs-mode-seg");
  [
    { id: "contain", label: "完整留白展示" },
    { id: "cover", label: "3:4 满幅裁切" },
  ].forEach((m) => {
    const b = h("button", "seg-btn", m.label);
    b.type = "button";
    b.setAttribute("aria-pressed", String(chosenFit === m.id));
    b.addEventListener("click", () => {
      chosenFit = m.id;
      [...fitSeg.children].forEach((c) => c.setAttribute("aria-pressed", String(c === b)));
    });
    fitSeg.appendChild(b);
  });

  const rightBtns = h("div", "xhs-photo-actions");
  const selectAllBtn = h("button", "btn btn-sm btn-quiet", "全选");
  selectAllBtn.type = "button";

  const cancelBtn = h("button", "btn btn-sm btn-quiet", "取消");
  cancelBtn.type = "button";
  cancelBtn.addEventListener("click", closePhotoPickerModal);

  const confirmBtn = h("button", "btn btn-sm btn-primary", "确认添加 (0)");
  confirmBtn.type = "button";
  confirmBtn.disabled = true;

  const getImgs = () =>
    (state.bundle?.images || []).filter(
      (im) => im.scene_type !== "ai_cover" && im.scene_type !== "xhs_sticker"
    );

  function syncFooterButtons() {
    const allImgs = getImgs();
    selectAllBtn.disabled = !allImgs.length;
    const allChosen = allImgs.length > 0 && selectedIds.size === allImgs.length;
    selectAllBtn.textContent = allChosen ? "取消全选" : "全选";
    confirmBtn.disabled = selectedIds.size === 0;
    confirmBtn.textContent = `确认添加 (${selectedIds.size})`;
  }

  function paintPhotoGrid() {
    const allImgs = getImgs();
    body.textContent = "";
    const grid = h("div", "xhs-photo-grid");

    const uploadTile = h("button", "xhs-photo-upload-tile");
    uploadTile.type = "button";
    const upPlus = h("span", "xhs-photo-upload-plus");
    upPlus.appendChild(iconEl("upload", 20));
    uploadTile.append(
      upPlus,
      h("span", "xhs-photo-upload-lbl", "上传本地图片"),
      h("span", "xhs-photo-upload-hint", "支持多选 PNG / JPG")
    );
    uploadTile.addEventListener("click", () => {
      upInput.value = "";
      upInput.click();
    });
    grid.appendChild(uploadTile);

    allImgs.forEach((im) => {
      const cardBtn = h("button", "xhs-photo-item");
      cardBtn.type = "button";
      cardBtn.dataset.selected = String(selectedIds.has(im.image_id));
      cardBtn.dataset.imgId = im.image_id;

      const thumb = h("div", "xhs-photo-thumb");
      const imgEl = document.createElement("img");
      imgEl.src = imageUrl(state.projectId, im.image_id);
      imgEl.alt = im.micro_label || im.filename || "原稿配图";
      thumb.appendChild(imgEl);
      const checkMark = h("span", "xhs-photo-check");
      checkMark.innerHTML = iconSvg("check", 12);
      thumb.appendChild(checkMark);

      const meta = h("div", "xhs-photo-meta");
      const capText = im.micro_label || im.filename || im.visual_summary || "原稿图片";
      meta.appendChild(h("p", "xhs-photo-cap", capText));
      const tags = h("div", "xhs-photo-badges");
      if (im.has_clear_face) tags.appendChild(h("span", "xhs-photo-warn", "含清晰人脸·请确认授权"));
      else if (im.approval_status !== "APPROVED") tags.appendChild(h("span", "xhs-photo-warn", "待核对"));
      else tags.appendChild(h("span", "xhs-photo-ok", "已过审"));
      meta.appendChild(tags);

      cardBtn.append(thumb, meta);
      cardBtn.addEventListener("click", () => {
        if (selectedIds.has(im.image_id)) selectedIds.delete(im.image_id);
        else selectedIds.add(im.image_id);
        cardBtn.dataset.selected = String(selectedIds.has(im.image_id));
        syncFooterButtons();
      });
      grid.appendChild(cardBtn);
    });
    body.appendChild(grid);
    if (!allImgs.length) {
      body.appendChild(h("p", "xhs-photo-empty", "当前素材暂无原始配图，可点击左上角方框直接上传本地照片。"));
    }
    syncFooterButtons();
  }

  upInput.addEventListener("change", async () => {
    const files = [...(upInput.files || [])];
    if (!files.length || !state.projectId) return;
    upBtn.disabled = true;
    upBtn.textContent = "上传中…";
    try {
      state.bundle.images = state.bundle.images || [];
      let uploaded = 0;
      for (const f of files) {
        const base64 = await fileToBase64(f);
        const res = await api.uploadImage(state.projectId, {
          filename: f.name,
          base64,
          caption: f.name.replace(/\.[^.]+$/, ""),
        });
        if (res?.image) {
          state.bundle.images.push(res.image);
          selectedIds.add(res.image.image_id);
          uploaded += 1;
        }
      }
      if (uploaded) {
        els.toast(`已上传并选中 ${uploaded} 张本地图片`);
        paintPhotoGrid();
      }
    } catch (err) {
      els.toast(`上传失败：${err.message}`);
    } finally {
      upBtn.disabled = false;
      setBtnIconLabel(upBtn, "upload", "上传本地图片", { size: 13 });
    }
  });

  selectAllBtn.addEventListener("click", () => {
    const allImgs = getImgs();
    const allChosen = allImgs.length > 0 && selectedIds.size === allImgs.length;
    selectedIds.clear();
    if (!allChosen) {
      allImgs.forEach((im) => selectedIds.add(im.image_id));
    }
    body.querySelectorAll(".xhs-photo-item").forEach((el) => {
      el.dataset.selected = String(selectedIds.has(el.dataset.imgId));
    });
    syncFooterButtons();
  });

  confirmBtn.addEventListener("click", () => {
    if (!selectedIds.size) return;
    const allImgs = getImgs();
    draft.cards = ensureDraftCards(draft);
    const chosenList = allImgs.filter((im) => selectedIds.has(im.image_id));
    const startIdx = draft.cards.length;
    chosenList.forEach((im, idx) => {
      draft.cards.push({
        id: `photo_${Date.now()}_${idx}`,
        type: "photo",
        image_id: im.image_id,
        caption: im.micro_label || im.visual_summary || "",
        fit_mode: chosenFit,
      });
    });
    xhsUi.activeIdx = startIdx;
    closePhotoPickerModal();
    renderPost();
    scheduleQuietSave(draft);
    els.toast(`已插入 ${chosenList.length} 张配图，可直接在下方轨道拖拽调整位置`);
  });

  rightBtns.append(selectAllBtn, cancelBtn, confirmBtn);
  foot.append(fitSeg, rightBtns);
  shell.appendChild(foot);

  modal.append(backdrop, shell);
  paintPhotoGrid();
}

/* ---------------- 手机下方可拖拽图集轨道（P1..PN + 插入原稿配图） ---------------- */

let dragFilmIdx = -1;

function renderFilmstrip(draft) {
  const stripWrap = els.filmstrip;
  if (!stripWrap) return;

  // 微博 & X：配图顺序收口到左侧手机底座下方（与小红书一致，彻底保持多平台手机顶边基准线齐平）
  if (state.channel === "weibo" || state.channel === "x_twitter") {
    const seq = (draft.image_sequence || []).slice().sort((a, b) => (a.order || 0) - (b.order || 0));
    draft.image_sequence = seq;
    if (!seq.length) {
      stripWrap.hidden = true;
      stripWrap.textContent = "";
      return;
    }
    stripWrap.hidden = false;
    stripWrap.textContent = "";
    const head = h("div", "xhs-film-head");
    head.appendChild(h("span", "xhs-film-lbl", "配图顺序（拖动或点箭头调整）"));
    stripWrap.appendChild(head);

    const track = h("div", "xhs-film-track");
    seq.forEach((it, idx) => {
      const thumb = h("div", "xhs-film-item");
      thumb.draggable = true;
      thumb.title = it.caption || `图 ${idx + 1}`;
      const img = document.createElement("img");
      img.src = imageUrl(state.projectId, it.image_id);
      img.alt = it.caption || `图 ${idx + 1}`;
      const badge = h("span", "xhs-film-num num", String(idx + 1));

      const ctrl = h("div", "post-order-ctrl");
      const leftBtn = h("button", "post-order-mv");
      leftBtn.type = "button";
      leftBtn.innerHTML = iconSvg("chevron-left", 11);
      leftBtn.disabled = idx === 0;
      leftBtn.title = "前移";
      leftBtn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        reorderImageSeq(draft, idx, idx - 1);
      });
      const rightBtn = h("button", "post-order-mv");
      rightBtn.type = "button";
      rightBtn.innerHTML = iconSvg("chevron-right", 11);
      rightBtn.disabled = idx === seq.length - 1;
      rightBtn.title = "后移";
      rightBtn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        reorderImageSeq(draft, idx, idx + 1);
      });
      ctrl.append(leftBtn, rightBtn);

      thumb.addEventListener("dragstart", (e) => {
        dragFilmIdx = idx;
        e.dataTransfer.effectAllowed = "move";
        thumb.dataset.dragging = "true";
      });
      thumb.addEventListener("dragover", (e) => {
        if (dragFilmIdx < 0) return;
        e.preventDefault();
        thumb.dataset.over = "true";
      });
      thumb.addEventListener("dragleave", () => {
        delete thumb.dataset.over;
      });
      thumb.addEventListener("drop", (e) => {
        e.preventDefault();
        delete thumb.dataset.over;
        const from = dragFilmIdx;
        dragFilmIdx = -1;
        reorderImageSeq(draft, from, idx);
      });
      thumb.addEventListener("dragend", () => {
        dragFilmIdx = -1;
        delete thumb.dataset.dragging;
      });

      thumb.append(img, badge, ctrl);
      track.appendChild(thumb);
    });
    stripWrap.appendChild(track);
    return;
  }

  const show = state.channel === "xiaohongshu" && state.postView === "detail";
  if (!show) {
    stripWrap.hidden = true;
    stripWrap.textContent = "";
    return;
  }

  const cards = ensureDraftCards(draft);
  stripWrap.hidden = false;
  stripWrap.textContent = "";

  const head = h("div", "xhs-film-head");
  head.appendChild(h("span", "xhs-film-lbl", "图集顺序（拖动缩略图调整）"));
  const addPhotoBtn = h("button", "btn btn-sm xhs-insert-photo-btn");
  addPhotoBtn.type = "button";
  setBtnIconLabel(addPhotoBtn, "plus", "插入原稿配图", { size: 12 });
  addPhotoBtn.addEventListener("click", () => openPhotoPickerModal(draft));
  head.appendChild(addPhotoBtn);
  stripWrap.appendChild(head);

  const track = h("div", "xhs-film-track");
  cards.forEach((c, idx) => {
    const thumb = h("div", "xhs-film-item");
    thumb.draggable = true;
    thumb.dataset.active = String(idx === xhsUi.activeIdx);
    thumb.title = c.type === "photo" ? "拖动调序 · 原稿实拍图" : "拖动调序 · 点击切换编辑";

    const r = xhsUi.rendered[idx];
    const img = document.createElement("img");
    img.src = r ? r.dataUrl : "";
    img.alt = `第 ${idx + 1} 页`;

    const badge = h("span", "xhs-film-num num", idx === 0 ? "P1 封面" : `P${idx + 1}`);
    thumb.append(img, badge);

    if (c.type === "photo") {
      thumb.appendChild(h("span", "xhs-film-kind", "实拍"));
    }

    if (cards.length > 1) {
      const rm = h("button", "xhs-film-rm");
      rm.type = "button";
      rm.innerHTML = iconSvg("close", 10);
      rm.title = "移除此页";
      rm.setAttribute("aria-label", "移除此页");
      rm.addEventListener("click", (ev) => {
        ev.stopPropagation();
        cards.splice(idx, 1);
        if (xhsUi.activeIdx >= cards.length) xhsUi.activeIdx = Math.max(0, cards.length - 1);
        renderPost();
        scheduleQuietSave(draft);
      });
      thumb.appendChild(rm);
    }

    thumb.addEventListener("click", () => {
      xhsUi.activeIdx = idx;
      renderPost();
    });

    thumb.addEventListener("dragstart", (e) => {
      dragFilmIdx = idx;
      e.dataTransfer.effectAllowed = "move";
      thumb.dataset.dragging = "true";
    });
    thumb.addEventListener("dragover", (e) => {
      if (dragFilmIdx < 0) return;
      e.preventDefault();
      thumb.dataset.over = "true";
    });
    thumb.addEventListener("dragleave", () => {
      delete thumb.dataset.over;
    });
    thumb.addEventListener("drop", (e) => {
      e.preventDefault();
      delete thumb.dataset.over;
      const from = dragFilmIdx;
      dragFilmIdx = -1;
      if (from < 0 || from === idx || from >= cards.length) return;
      const [moved] = cards.splice(from, 1);
      cards.splice(idx, 0, moved);
      xhsUi.activeIdx = idx;
      renderPost();
      scheduleQuietSave(draft);
      els.toast(`已将页面调整至第 ${idx + 1} 位`);
    });
    thumb.addEventListener("dragend", () => {
      dragFilmIdx = -1;
      delete thumb.dataset.dragging;
    });

    track.appendChild(thumb);
  });

  stripWrap.appendChild(track);
}

/* ---------------- 右侧三标签配置面板（版式与字体 / 本页文字 / Seedream 贴纸） ---------------- */

function renderXhsConfigPanel(box, draft, post) {
  box.textContent = "";
  const cards = ensureDraftCards(draft);
  const idx = Math.max(0, Math.min(xhsUi.activeIdx, cards.length - 1));
  const card = cards[idx];
  const tplId = draft.card_template || "editorial_list";
  const themeId = draft.card_theme || "rose_journal";
  const styleCfg = getCardStyleConfig(draft);

  const cfgCard = h("div", "xhs-cfg-card");

  // 顶部三标签切换
  const nav = h("div", "xhs-cfg-tabs");
  [
    { id: "style", label: "版式与字体" },
    { id: "text", label: `本页文字 (P${idx + 1})` },
    { id: "seedream", label: "Seedream 贴纸" },
  ].forEach((tb) => {
    const b = h("button", "xhs-cfg-tab", tb.label);
    b.type = "button";
    b.dataset.active = String(xhsUi.panelTab === tb.id);
    b.addEventListener("click", () => {
      xhsUi.panelTab = tb.id;
      renderXhsConfigPanel(box, draft, post);
    });
    nav.appendChild(b);
  });
  cfgCard.appendChild(nav);

  const panelBody = h("div", "xhs-cfg-body");

  if (xhsUi.panelTab === "style") {
    // 1. 版式切换：Demo 1 vs Demo 4
    panelBody.appendChild(h("p", "xhs-sec-lbl", "视觉版式（针对不同小红书封面形态）"));
    const tplGrid = h("div", "xhs-tpl-cards");
    XHS_CARD_TEMPLATES.forEach((tpl) => {
      const btn = h("button", "xhs-tpl-btn");
      btn.type = "button";
      btn.dataset.active = String(tplId === tpl.id);
      btn.append(h("span", "xhs-tpl-name", tpl.name), h("span", "xhs-tpl-desc", tpl.desc));
      btn.addEventListener("click", () => {
        if (draft.card_template === tpl.id) return;
        switchCardTemplate(draft, tpl.id);
        xhsUi.activeIdx = 0;
        renderPost();
        scheduleQuietSave(draft);
      });
      tplGrid.appendChild(btn);
    });
    panelBody.appendChild(tplGrid);

    // 2. 配色方案
    panelBody.appendChild(h("p", "xhs-sec-lbl", "纸底与强调色"));
    const palRow = h("div", "xhs-palettes");
    Object.values(XHS_CARD_THEMES).forEach((thm) => {
      const btn = h("button", "xhs-swatch-btn");
      btn.type = "button";
      btn.dataset.active = String(themeId === thm.id);
      btn.title = `${thm.name} · ${thm.note}`;
      const dot = h("span", "xhs-swatch-dot");
      dot.style.background = thm.swatch;
      btn.append(dot, h("span", "", thm.name));
      btn.addEventListener("click", () => {
        draft.card_theme = thm.id;
        renderPhoneAndFilmstripOnly(draft);
        renderXhsConfigPanel(box, draft, extractPost(draft, state.projectId));
        scheduleQuietSave(draft);
      });
      palRow.appendChild(btn);
    });
    panelBody.appendChild(palRow);

    // 3. 个性化中文字体 + 字号
    panelBody.appendChild(h("p", "xhs-sec-lbl", "个性化字体与字阶"));
    const fontGrid = h("div", "xhs-font-grid");
    Object.values(XHS_FONT_PRESETS).forEach((fp) => {
      const btn = h("button", "xhs-font-btn");
      btn.type = "button";
      btn.dataset.active = String(styleCfg.fontPreset === fp.id);
      const sample = h("span", "xhs-font-sample", fp.name);
      sample.style.fontFamily = fp.titleFont;
      if (fp.titleWeight) sample.style.fontWeight = String(fp.titleWeight);
      btn.append(sample, h("span", "xhs-font-desc", fp.desc));
      btn.addEventListener("click", () => {
        draft.card_style = { ...styleCfg, fontPreset: fp.id };
        renderPhoneAndFilmstripOnly(draft);
        renderXhsConfigPanel(box, draft, extractPost(draft, state.projectId));
        scheduleQuietSave(draft);
        if (fp.id === "smiley_sans" && document.fonts?.load) {
          document.fonts
            .load('400 72px "Smiley Sans"')
            .then(() => {
              if (state.channel === "xiaohongshu" && state.view === "post") {
                renderPhoneAndFilmstripOnly(draft);
              }
            })
            .catch(() => {});
        }
      });
      fontGrid.appendChild(btn);
    });
    panelBody.appendChild(fontGrid);

    const scaleRow = h("div", "xhs-scale-row");
    scaleRow.appendChild(h("span", "xhs-scale-lbl", "字号比例"));
    const scaleSeg = h("div", "seg xhs-mode-seg");
    XHS_FONT_SCALES.forEach((sc) => {
      const b = h("button", "seg-btn", sc.label);
      b.type = "button";
      b.setAttribute("aria-pressed", String(Math.abs(styleCfg.fontScale - sc.id) < 0.03));
      b.addEventListener("click", () => {
        draft.card_style = { ...styleCfg, fontScale: sc.id };
        renderPhoneAndFilmstripOnly(draft);
        renderXhsConfigPanel(box, draft, extractPost(draft, state.projectId));
        scheduleQuietSave(draft);
      });
      scaleSeg.appendChild(b);
    });
    scaleRow.appendChild(scaleSeg);
    panelBody.appendChild(scaleRow);
  } else if (xhsUi.panelTab === "text") {
    const isPhoto = card.type === "photo";
    const isCover = idx === 0 || card.type === "cover";

    const pageCtrl = h("div", "xhs-editor-head");
    pageCtrl.appendChild(h("span", "xhs-sec-lbl", isPhoto ? `第 ${idx + 1} 页 · 原稿实拍图` : `第 ${idx + 1} 页 · 改字即时重绘`));
    const pActs = h("div", "xhs-editor-pacts");
    const addTextPage = h("button", "linkish");
    addTextPage.type = "button";
    setBtnIconLabel(addTextPage, "plus", "新增文字页", { size: 12 });
    addTextPage.disabled = cards.length >= 14;
    addTextPage.addEventListener("click", () => {
      const nextNum = cards.filter((c) => c.type !== "photo").reduce((m, c) => m + (c.items || []).length, 0) + 1;
      cards.push({
        id: `card_${Date.now()}`,
        type: "list",
        eyebrow: cards[0]?.eyebrow || "卓蔚宝贝 · 科普档案",
        title: cards[0]?.title || draft.title,
        header_title: (cards[0]?.title || draft.title || "").replace(/\n+/g, " · ").slice(0, 22),
        items: [
          {
            num: String(nextNum).padStart(2, "0"),
            lead_tag: "补充重点",
            pill_text: "补充这一页的核心判断",
            body: "在此输入具体内容，支持用 **重点词** 标注主题强调色。",
          },
        ],
        callout: "",
        footer: "卓蔚宝贝支持中心 · dravet.cn",
      });
      xhsUi.activeIdx = cards.length - 1;
      renderPost();
      scheduleQuietSave(draft);
    });
    pActs.appendChild(addTextPage);
    pageCtrl.appendChild(pActs);
    panelBody.appendChild(pageCtrl);

    const onMutate = () => {
      clearTimeout(renderTimer);
      renderTimer = setTimeout(() => {
        redrawActiveCardOnly(draft);
        const ov = xhsUi.rendered[idx]?.overflow;
        const warnEl = panelBody.querySelector(".xhs-overflow-hint");
        if (warnEl) warnEl.hidden = !ov;
      }, 45);
      scheduleQuietSave(draft);
    };

    const addField = (label, value, onInput, { rows = 2, placeholder = "" } = {}) => {
      const f = h("label", "xhs-field");
      f.appendChild(h("span", "xhs-field-lbl", label));
      const ctrl = rows > 1 ? document.createElement("textarea") : document.createElement("input");
      if (rows > 1) ctrl.rows = rows;
      else ctrl.type = "text";
      ctrl.className = "xhs-field-ctrl";
      ctrl.value = value || "";
      ctrl.placeholder = placeholder;
      ctrl.addEventListener("input", () => {
        onInput(ctrl.value);
        onMutate();
      });
      f.appendChild(ctrl);
      panelBody.appendChild(f);
    };

    if (isPhoto) {
      panelBody.appendChild(h("p", "xhs-sec-lbl", "照片装裱方式"));
      const fitSeg = h("div", "seg xhs-mode-seg");
      [
        { id: "contain", label: "完整留白展示" },
        { id: "cover", label: "3:4 满幅裁切" },
      ].forEach((m) => {
        const b = h("button", "seg-btn", m.label);
        b.type = "button";
        b.setAttribute("aria-pressed", String((card.fit_mode || "contain") === m.id));
        b.addEventListener("click", () => {
          card.fit_mode = m.id;
          [...fitSeg.children].forEach((c) => c.setAttribute("aria-pressed", String(c === b)));
          onMutate();
        });
        fitSeg.appendChild(b);
      });
      panelBody.appendChild(fitSeg);
      addField("图注说明（可选）", card.caption, (v) => (card.caption = v), { rows: 2 });
    } else {
      if (tplId === "paper_bold") {
        addField("顶部机构眉题", card.eyebrow, (v) => (card.eyebrow = v), { rows: 1 });
        addField("双色居中主标题（第1行彩色 / 第2行墨黑）", card.title, (v) => (card.title = v), { rows: 2 });
      } else if (isCover) {
        addField("顶栏角标", card.eyebrow, (v) => (card.eyebrow = v), { rows: 1 });
        addField("封面双行主标题（回车断两行）", card.title, (v) => (card.title = v), { rows: 2 });
        addField("同色导语", card.lead, (v) => (card.lead = v), { rows: 2 });
        addField("过渡引导句", card.intro_line, (v) => (card.intro_line = v), { rows: 1 });
      } else {
        addField("顶部眉题", card.header_title, (v) => (card.header_title = v), { rows: 1 });
      }

      const itemsWrap = h("div", "xhs-items-edit");
      (card.items || []).forEach((it, itemIdx) => {
        const boxIt = h("div", "xhs-item-box");
        const topRow = h("div", "xhs-item-top");
        const numIn = document.createElement("input");
        numIn.type = "text";
        numIn.className = "xhs-num-in";
        numIn.value = it.num || "";
        numIn.addEventListener("input", () => {
          it.num = numIn.value;
          onMutate();
        });
        const tagIn = document.createElement("input");
        tagIn.type = "text";
        tagIn.className = "xhs-tag-in";
        tagIn.value = tplId === "paper_bold" ? it.pill_text || it.lead_tag || "" : it.lead_tag || "";
        tagIn.placeholder = tplId === "paper_bold" ? "浅底胶囊副标题" : "短关键词";
        tagIn.addEventListener("input", () => {
          if (tplId === "paper_bold") it.pill_text = tagIn.value;
          else it.lead_tag = tagIn.value;
          onMutate();
        });
        topRow.append(numIn, tagIn);
        if ((card.items || []).length > 1) {
          const rmBtn = h("button", "linkish xhs-danger-link", "删");
          rmBtn.type = "button";
          rmBtn.addEventListener("click", () => {
            card.items.splice(itemIdx, 1);
            renderPost();
            scheduleQuietSave(draft);
          });
          topRow.appendChild(rmBtn);
        }
        const bodyIn = document.createElement("textarea");
        bodyIn.rows = 3;
        bodyIn.className = "xhs-field-ctrl";
        bodyIn.value = it.body || "";
        bodyIn.placeholder = "支持用 **重点词** 触发双色强调";
        bodyIn.addEventListener("input", () => {
          it.body = bodyIn.value;
          onMutate();
        });
        boxIt.append(topRow, bodyIn);
        itemsWrap.appendChild(boxIt);
      });
      panelBody.appendChild(itemsWrap);

      if (!isCover || cards.length === 1) {
        addField("底部合规提醒框（放末页即可）", card.callout, (v) => (card.callout = v), { rows: 2 });
      }

      const ovHint = h("p", "xhs-overflow-hint", "⚠ 当前页文字偏满，建议在「版式与字体」调紧凑或拆到下一页。");
      ovHint.hidden = !xhsUi.rendered[idx]?.overflow;
      panelBody.appendChild(ovHint);
    }

    const regenBtn = h("button", "btn btn-sm btn-quiet xhs-regen-btn", xhsUi.generatingText ? "重排生成中…" : "重新生成全套图文");
    regenBtn.type = "button";
    regenBtn.disabled = xhsUi.generatingText || !state.projectId;
    regenBtn.addEventListener("click", async () => {
      if (!state.projectId || xhsUi.generatingText) return;
      xhsUi.generatingText = true;
      renderXhsConfigPanel(box, draft, post);
      liveProgress.start({
        mount: "float",
        title: "正在结合母稿重排小红书图文卡片",
        steps: [
          { label: "重读母稿核心锚点", minPct: 18, maxPct: 48, hints: ["正在核对事实清单与场景宣发角色…"] },
          { label: "重排图文卡片", minPct: 52, maxPct: 96, hints: ["正在按当前版式重新分拆卡片要点与胶囊…"] },
        ],
      });
      try {
        liveProgress.step(1);
        const res = await api.generateXhsCards(state.projectId, { template: tplId, theme: themeId });
        if (res.artifact && state.bundle?.drafts) {
          state.bundle.drafts.xiaohongshu = res.artifact;
        }
        xhsUi.activeIdx = 0;
        liveProgress.finish("全套卡片重排完成");
        els.toast("已结合当前母稿重排小红书图文卡片");
      } catch (err) {
        liveProgress.fail(err.message);
        els.toast("重新生成失败：" + err.message);
      } finally {
        xhsUi.generatingText = false;
        renderPost();
      }
    });
    panelBody.appendChild(regenBtn);
  } else {
    // Tab 3: Seedream 贴纸与生图（默认绝不自动触发）
    panelBody.appendChild(h("p", "xhs-sec-lbl", "大字报角标贴纸位置（Demo 4 专用）"));
    const posSeg = h("div", "seg xhs-mode-seg");
    [
      { id: "top-right", label: "标题右上角" },
      { id: "bottom-right", label: "右下留白" },
      { id: "none", label: "关闭角标" },
    ].forEach((p) => {
      const b = h("button", "seg-btn", p.label);
      b.type = "button";
      b.setAttribute("aria-pressed", String(styleCfg.stickerPos === p.id));
      b.addEventListener("click", () => {
        draft.card_style = { ...styleCfg, stickerPos: p.id };
        renderPhoneAndFilmstripOnly(draft);
        renderXhsConfigPanel(box, draft, extractPost(draft, state.projectId));
        scheduleQuietSave(draft);
      });
      posSeg.appendChild(b);
    });
    panelBody.appendChild(posSeg);

    const sdPromptWrap = h("label", "xhs-field");
    sdPromptWrap.appendChild(h("span", "xhs-field-lbl", "Seedream 提示词（doubao-seedream-5-5-261028 · 2K · PNG · 透明背景）"));
    const ta = document.createElement("textarea");
    ta.rows = 5;
    ta.className = "xhs-field-ctrl";
    ta.value = styleCfg.seedreamPrompt || DEFAULT_SEEDREAM_PROMPT;
    ta.addEventListener("input", () => {
      draft.card_style = { ...getCardStyleConfig(draft), seedreamPrompt: ta.value };
      scheduleQuietSave(draft);
    });
    sdPromptWrap.appendChild(ta);
    panelBody.appendChild(sdPromptWrap);

    const sdActions = h("div", "xhs-sd-actions");
    const resetPromptBtn = h("button", "btn btn-sm btn-quiet", "恢复默认公益贴纸提示词");
    resetPromptBtn.type = "button";
    resetPromptBtn.addEventListener("click", () => {
      ta.value = DEFAULT_SEEDREAM_PROMPT;
      draft.card_style = { ...getCardStyleConfig(draft), seedreamPrompt: DEFAULT_SEEDREAM_PROMPT };
      scheduleQuietSave(draft);
    });

    const runSdBtn = h(
      "button",
      "btn btn-sm btn-deep",
      xhsUi.generatingSeedream ? "Seedream 生成中…" : "生成 Seedream 贴纸"
    );
    runSdBtn.type = "button";
    runSdBtn.disabled = xhsUi.generatingSeedream || !state.projectId;
    runSdBtn.addEventListener("click", async () => {
      if (!state.projectId || xhsUi.generatingSeedream) return;
      xhsUi.generatingSeedream = true;
      renderXhsConfigPanel(box, draft, post);
      try {
        const res = await api.generateXhsSeedream(state.projectId, {
          prompt: ta.value.trim() || DEFAULT_SEEDREAM_PROMPT,
          size: "2K",
          output_format: "png",
          background: "transparent",
          watermark: true,
          allow_live: true,
        });
        draft.card_style = {
          ...getCardStyleConfig(draft),
          seedreamPrompt: ta.value.trim() || DEFAULT_SEEDREAM_PROMPT,
          stickerImageId: res.image_id,
          stickerPos: styleCfg.stickerPos === "none" ? "top-right" : styleCfg.stickerPos,
        };
        if (state.bundle && Array.isArray(state.bundle.images)) {
          state.bundle.images.push({
            image_id: res.image_id,
            project_id: state.projectId,
            filename: `${res.image_id}.png`,
            width: res.width || 512,
            height: res.height || 512,
            scene_type: "xhs_sticker",
            approval_status: "APPROVED",
          });
        }
        renderPost();
        scheduleQuietSave(draft);
        els.toast(`Seedream 贴纸已就绪（${res.engine}）`);
      } catch (err) {
        els.toast("Seedream 生成失败：" + err.message);
      } finally {
        xhsUi.generatingSeedream = false;
        renderXhsConfigPanel(box, draft, extractPost(draft, state.projectId));
      }
    });
    sdActions.append(resetPromptBtn, runSdBtn);
    panelBody.appendChild(sdActions);
    panelBody.appendChild(
      h("p", "chk-note", "已全局配置 Seedream 接口参数且默认关闭自动调用；仅在你点击「生成 Seedream 贴纸」时发起真实请求。")
    );
  }

  cfgCard.appendChild(panelBody);
  box.appendChild(cfgCard);

  appendChecksBlock(box, "xiaohongshu", post);
  appendStrategyBriefCard(box, draft);
  appendInspirationsPanel(box, "xiaohongshu", draft, post);
}

/* ---------------- 顶部导出动作条（图文生成与打包全部统一至顶栏「发布」抽屉） ---------------- */

function renderTopActions() {
  const box = els.topActions;
  if (!box) return;
  box.textContent = "";
}

/* ---------------- 通用部件 ---------------- */

function phone(cls) {
  const frame = h("div", `pv-phone ${cls || ""}`.trim());
  const screen = h("div", "pv-screen");
  frame.appendChild(screen);
  return { frame, screen };
}

function imgBox(url, cls, alt) {
  const box = h("div", cls);
  if (url) {
    const img = h("img");
    img.src = url;
    img.alt = alt || "";
    img.loading = "lazy";
    box.appendChild(img);
  } else {
    box.appendChild(h("span", "pv-img-empty", "无图"));
  }
  return box;
}

function dots(n, active) {
  const wrap = h("div", "pv-dots");
  for (let i = 0; i < n; i++) {
    const d = h("span", "pv-dot");
    if (i === active) d.dataset.on = "true";
    wrap.appendChild(d);
  }
  return wrap;
}

function tagRow(tags, cls) {
  const row = h("div", cls || "pv-tags");
  tags.forEach((t) => row.appendChild(h("span", "pv-tag", `#${t}`)));
  return row;
}

/* ---------------- 小红书：详情页（默认）与浏览页 ---------------- */

function buildXhsFloatToggle() {
  const wrap = h("div", "xhs-view-float");
  wrap.setAttribute("role", "group");
  wrap.setAttribute("aria-label", "切换小红书预览视角");
  [
    { id: "detail", label: "详情" },
    { id: "feed", label: "浏览" },
  ].forEach((v) => {
    const b = h("button", "xhs-view-float-btn", v.label);
    b.type = "button";
    b.dataset.view = v.id;
    b.setAttribute("aria-pressed", String(state.postView === v.id));
    b.addEventListener("click", (e) => {
      e.stopPropagation();
      if (state.postView === v.id) return;
      state.postView = v.id;
      renderPost();
    });
    wrap.appendChild(b);
  });
  return wrap;
}

function xhsFeed(post) {
  const { frame, screen } = phone("pv-phone--xhs");
  const grid = h("div", "xhs-feed");

  const card = h("button", "xhs-card xhs-card--btn");
  card.type = "button";
  card.title = "点击进入笔记详情页";
  const cover = imgBox(post.cover && post.cover.url, "xhs-cover", post.cover && post.cover.caption);
  const meta = h("div", "xhs-meta");
  meta.appendChild(h("p", "xhs-title", post.title));
  const foot = h("div", "xhs-foot");
  foot.appendChild(h("span", "xhs-author", "卓蔚宝贝"));
  const likeEl = h("span", "xhs-like");
  likeEl.append(iconEl("heart", 12), document.createTextNode(" 128"));
  foot.appendChild(likeEl);
  meta.appendChild(foot);
  card.append(cover, meta);
  card.addEventListener("click", () => {
    state.postView = "detail";
    renderPost();
  });
  grid.appendChild(card);

  for (let i = 0; i < 3; i++) {
    const ghost = h("div", "xhs-card xhs-card--ghost");
    ghost.appendChild(h("div", "xhs-cover"));
    const m = h("div", "xhs-meta");
    m.appendChild(h("p", "xhs-title", "　"));
    m.appendChild(h("div", "xhs-foot"));
    ghost.appendChild(m);
    grid.appendChild(ghost);
  }
  screen.appendChild(grid);
  frame.appendChild(buildXhsFloatToggle());
  return frame;
}

function xhsDetail(post, draft) {
  const { frame, screen } = phone("pv-phone--xhs");

  const top = h("div", "xhs-top");
  const backBtn = h("button", "xhs-back");
  backBtn.type = "button";
  backBtn.innerHTML = iconSvg("chevron-left", 18);
  backBtn.title = "返回浏览页";
  backBtn.setAttribute("aria-label", "返回浏览页");
  backBtn.addEventListener("click", () => {
    state.postView = "feed";
    renderPost();
  });
  const who = h("div", "xhs-who");
  who.appendChild(h("span", "xhs-avatar", "卓"));
  who.appendChild(h("span", "xhs-name", "卓蔚宝贝"));
  top.append(backBtn, who, h("span", "xhs-more", "···"));
  screen.appendChild(top);

  const gallery = h("div", "xhs-gallery");
  const total = post.images.length || 1;
  const active = Math.max(0, Math.min(xhsUi.activeIdx, total - 1));

  if (post.images.length) {
    const slide = imgBox(post.images[active].url, "xhs-slide xhs-slide--card", post.images[active].caption);
    slide.style.cursor = "zoom-in";
    slide.title = "点击放大检视 1080×1440 高清卡片";
    slide.addEventListener("click", () => openZoomModal(active, draft, post));
    gallery.appendChild(slide);

    if (post.images.length > 1) {
      const prevBtn = h("button", "xhs-nav xhs-nav--prev");
      prevBtn.type = "button";
      prevBtn.innerHTML = iconSvg("chevron-left", 15);
      prevBtn.disabled = active <= 0;
      prevBtn.setAttribute("aria-label", "上一页");
      prevBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        xhsUi.activeIdx = Math.max(0, active - 1);
        renderPost();
      });

      const nextBtn = h("button", "xhs-nav xhs-nav--next");
      nextBtn.type = "button";
      nextBtn.innerHTML = iconSvg("chevron-right", 15);
      nextBtn.disabled = active >= post.images.length - 1;
      nextBtn.setAttribute("aria-label", "下一页");
      nextBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        xhsUi.activeIdx = Math.min(post.images.length - 1, active + 1);
        renderPost();
      });
      gallery.append(prevBtn, nextBtn, dots(post.images.length, active));
    }
    const zoomPill = h("button", "xhs-zoom-pill", "放大大图");
    zoomPill.type = "button";
    zoomPill.addEventListener("click", (e) => {
      e.stopPropagation();
      openZoomModal(active, draft, post);
    });
    gallery.appendChild(zoomPill);
    gallery.appendChild(h("span", "xhs-count num", `${active + 1}/${post.images.length}`));
  } else {
    gallery.appendChild(imgBox("", "xhs-slide"));
  }
  screen.appendChild(gallery);

  const body = h("div", "xhs-body");
  body.appendChild(h("p", "xhs-title xhs-title--detail", post.title));
  body.appendChild(h("p", "xhs-text xhs-text--full", post.body));
  if (post.hashtags.length) body.appendChild(tagRow(post.hashtags, "pv-tags pv-tags--xhs"));
  body.appendChild(h("p", "xhs-time", "编辑于 12-08"));
  screen.appendChild(body);

  const bar = h("div", "xhs-bar");
  bar.appendChild(h("span", "xhs-say", "说点什么…"));
  ["heart", "star", "comment"].forEach((ic) => {
    const sp = h("span", "xhs-ico");
    sp.appendChild(iconEl(ic, 16));
    bar.appendChild(sp);
  });
  screen.appendChild(bar);
  frame.appendChild(buildXhsFloatToggle());
  return frame;
}

function textWithHashtags(el, text) {
  const esc = String(text || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
  el.innerHTML = esc.replace(/#([^\s#]+)/g, (m) => "<span class=\"wb-tag\">" + m + "</span>");
  return el;
}

/* ---------------- 微博 ---------------- */

function weiboFeed(post) {
  const { frame, screen } = phone("pv-phone--wb");
  const card = h("div", "wb-card");

  const head = h("div", "wb-head");
  head.appendChild(h("span", "wb-avatar", "卓"));
  const who = h("div", "wb-who");
  who.appendChild(h("p", "wb-name", "卓蔚宝贝"));
  who.appendChild(h("p", "wb-time", "12-08 21:30 · 来自 公益内容工作台"));
  head.appendChild(who);
  card.appendChild(head);

  card.appendChild(textWithHashtags(h("p", "wb-text"), post.body));

  const n = Math.min(post.images.length, 9);
  if (n) {
    const grid = h("div", "wb-grid");
    grid.dataset.n = String(n <= 1 ? 1 : n <= 4 ? 2 : 3);
    post.images.slice(0, 9).forEach((im) => grid.appendChild(imgBox(im.url, "wb-cell", im.caption)));
    card.appendChild(grid);
    if (post.images.length > 9) {
      card.appendChild(h("p", "wb-over", `还有 ${post.images.length - 9} 张超出九宫格上限`));
    }
  }

  const foot = h("div", "wb-foot");
  [
    ["repost", "转发"],
    ["comment", "评论"],
    ["thumb-up", "赞"],
  ].forEach(([ic, lbl]) => {
    const sp = h("span", "wb-act");
    sp.append(iconEl(ic, 13), document.createTextNode(lbl));
    foot.appendChild(sp);
  });
  card.appendChild(foot);

  screen.appendChild(card);
  return frame;
}

/* ---------------- 抖音 / TikTok 9:16 沉浸播放 & Instagram 4:5 轮播 ---------------- */

function reelImmersive(post, draft) {
  const ch = draft.channel || "douyin";
  const isTk = ch === "tiktok";
  const { frame, screen } = phone(`pv-phone--dy${isTk ? " pv-phone--tk" : ""}`);

  const tabs = h("div", "dy-tabs");
  tabs.appendChild(h("span", "dy-tab", isTk ? "Following" : "关注"));
  tabs.appendChild(h("span", "dy-tab", isTk ? "For You" : "推荐"));
  screen.appendChild(tabs);

  const stage = h("div", "dy-stage");
  const total = post.images.length || 1;
  const active = Math.max(0, Math.min(socialUi.reelActiveIdx, total - 1));
  socialUi.reelActiveIdx = active;

  const activeSlide = post.images[active] || { url: "", caption: "" };
  const slideEl = imgBox(activeSlide.url, "dy-slide dy-slide--card", activeSlide.caption);
  stage.appendChild(slideEl);

  if (post.images.length > 1) {
    const prevBtn = h("button", "xhs-nav xhs-nav--prev");
    prevBtn.type = "button";
    prevBtn.innerHTML = iconSvg("chevron-left", 15);
    prevBtn.setAttribute("aria-label", "上一页");
    prevBtn.disabled = active <= 0;
    prevBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      socialUi.reelActiveIdx = Math.max(0, active - 1);
      renderSocialOnly(draft);
      if (els.checks && !els.checks.hidden) {
        const nextPost = extractPost(draft, state.projectId);
        if (!renderReelRightEditorOnly(draft, nextPost)) {
          renderReelRightPanel(els.checks, ch, draft, nextPost);
        }
      }
    });
    const nextBtn = h("button", "xhs-nav xhs-nav--next");
    nextBtn.type = "button";
    nextBtn.innerHTML = iconSvg("chevron-right", 15);
    nextBtn.setAttribute("aria-label", "下一页");
    nextBtn.disabled = active >= post.images.length - 1;
    nextBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      socialUi.reelActiveIdx = Math.min(post.images.length - 1, active + 1);
      renderSocialOnly(draft);
      if (els.checks && !els.checks.hidden) {
        const nextPost = extractPost(draft, state.projectId);
        if (!renderReelRightEditorOnly(draft, nextPost)) {
          renderReelRightPanel(els.checks, ch, draft, nextPost);
        }
      }
    });
    stage.append(prevBtn, nextBtn, dots(post.images.length, active));
  }

  // 实时同步字幕叠层
  const audioSt = getSocialAudioState(ch);
  const seg = (audioSt.segments || [])[active];
  const subBar = h("div", "reel-subtitle", seg ? seg.text : "");
  subBar.id = "reelSubtitleOverlay";
  subBar.hidden = !seg;
  stage.appendChild(subBar);

  screen.appendChild(stage);

  const side = h("div", "dy-side");
  ["heart", "comment", "star", "share"].forEach((ic) => {
    const sp = h("span", "dy-ico");
    sp.appendChild(iconEl(ic, 20));
    side.appendChild(sp);
  });
  screen.appendChild(side);

  const cap = h("div", "dy-cap");
  cap.appendChild(h("p", "dy-author", isTk ? "@zhuoweibaby" : "@卓蔚宝贝"));
  cap.appendChild(h("p", "dy-title", post.title));
  if (post.hashtags.length) cap.appendChild(tagRow(post.hashtags, "pv-tags pv-tags--dy"));
  screen.appendChild(cap);
  return frame;
}

function renderReelRightEditorOnly(draft) {
  const edHost = els.checks?.querySelector(".reel-editor-host");
  if (!edHost) return false;
  renderReelEditorCard(edHost, draft.channel, draft);
  return true;
}

export function exportChannelAssets(channel) {
  const draft = state.bundle?.drafts?.[channel]?.payload;
  if (!draft) return null;
  const post = extractPost(draft, state.projectId);
  if (channel === "xiaohongshu") {
    const fullDeck = renderDeckAtFullRes(draft);
    if (!fullDeck.length) return null;
    const baseName = (draft.title || "卓蔚小红书").slice(0, 20);
    downloadAllCardsZip(fullDeck, post, baseName);
    return {
      channel,
      export_type: "xhs_cards_zip",
      title: "小红书图文成套包 (.zip)",
      filename: `${baseName}_xhs.zip`,
      summary: `包含 ${fullDeck.length} 张 1080×1440 PNG 与配套文案`,
    };
  }
  if (channel === "instagram") {
    if (!socialUi.igRendered.length) return null;
    const cap = [post.body, "", post.hashtags.map((t) => `#${t}`).join(" ")].join("\n");
    const zipPrefix = `ig_carousel_${state.projectId || "zhuowei"}`;
    downloadSocialCardsZip(socialUi.igRendered, cap, [], zipPrefix);
    return {
      channel,
      export_type: "ig_carousel_zip",
      title: "Instagram 4:5 轮播包 (.zip)",
      filename: `${zipPrefix}.zip`,
      summary: `包含 ${socialUi.igRendered.length} 张 4:5 Carousel PNG 与英文配文`,
    };
  }
  if (channel === "douyin" || channel === "tiktok") {
    if (!socialUi.reelRendered.length) return null;
    const st = getSocialAudioState(channel);
    const cap = [post.title, "", post.body, "", post.hashtags.map((t) => `#${t}`).join(" ")].join("\n");
    const zipPrefix = `${channel}_${(draft.title || "zhuowei").slice(0, 16)}`;
    downloadSocialCardsZip(socialUi.reelRendered, cap, st.segments, zipPrefix);
    return {
      channel,
      export_type: "reel_bundle_zip",
      title: `${channel === "tiktok" ? "TikTok" : "抖音"} 9:16 视觉包 (.zip)`,
      filename: `${zipPrefix}.zip`,
      summary: `含 ${socialUi.reelRendered.length} 张 9:16 卡片、文案与字幕`,
    };
  }
  return null;
}

function instagramCarousel(post, draft) {
  const { frame, screen } = phone("pv-phone--ig");
  const postCard = h("div", "ig-post");

  const head = h("div", "ig-head");
  head.appendChild(h("span", "ig-avatar", "Z"));
  const who = h("div", "ig-who");
  who.appendChild(h("p", "ig-name", "zhuoweibaby"));
  who.appendChild(h("p", "ig-loc", "Dravet Syndrome Advocacy · Educational"));
  head.append(who, h("span", "xhs-more", "···"));
  postCard.appendChild(head);

  const gallery = h("div", "ig-gallery");
  const total = post.images.length || 1;
  const active = Math.max(0, Math.min(socialUi.igActiveIdx, total - 1));
  socialUi.igActiveIdx = active;
  const activeSlide = post.images[active] || { url: "", caption: "" };
  gallery.appendChild(imgBox(activeSlide.url, "ig-slide", activeSlide.caption));

  if (post.images.length > 1) {
    const prevBtn = h("button", "xhs-nav xhs-nav--prev");
    prevBtn.type = "button";
    prevBtn.innerHTML = iconSvg("chevron-left", 15);
    prevBtn.setAttribute("aria-label", "上一页");
    prevBtn.disabled = active <= 0;
    prevBtn.addEventListener("click", () => {
      socialUi.igActiveIdx = Math.max(0, active - 1);
      renderPost();
    });
    const nextBtn = h("button", "xhs-nav xhs-nav--next");
    nextBtn.type = "button";
    nextBtn.innerHTML = iconSvg("chevron-right", 15);
    nextBtn.setAttribute("aria-label", "下一页");
    nextBtn.disabled = active >= post.images.length - 1;
    nextBtn.addEventListener("click", () => {
      socialUi.igActiveIdx = Math.min(post.images.length - 1, active + 1);
      renderPost();
    });
    gallery.append(prevBtn, nextBtn, dots(post.images.length, active));
  }
  gallery.appendChild(h("span", "xhs-count num", `${active + 1}/${total}`));
  postCard.appendChild(gallery);

  const acts = h("div", "ig-acts");
  acts.append(iconEl("heart", 18), iconEl("comment", 18), iconEl("share", 18), iconEl("bookmark", 18, "ig-save"));
  postCard.appendChild(acts);

  const capBox = h("div", "ig-cap");
  const pCap = h("p", "ig-cap-text");
  pCap.appendChild(h("strong", "", "zhuoweibaby "));
  pCap.appendChild(document.createTextNode(post.body));
  capBox.appendChild(pCap);
  if (post.hashtags.length) capBox.appendChild(tagRow(post.hashtags, "pv-tags pv-tags--ig"));
  postCard.appendChild(capBox);

  screen.appendChild(postCard);
  return frame;
}

function xTwitterFeed(post) {
  const { frame, screen } = phone("pv-phone--x");
  const card = h("div", "x-card");

  const head = h("div", "x-head");
  head.appendChild(h("span", "x-avatar", "Z"));
  const who = h("div", "x-who");
  who.appendChild(h("p", "x-name", "Zhuowei Baby"));
  who.appendChild(h("p", "x-handle", "@zhuoweibaby · Just now"));
  head.appendChild(who);
  card.appendChild(head);

  card.appendChild(textWithHashtags(h("p", "x-text"), post.body));

  const n = Math.min(post.images.length, 4);
  if (n) {
    const grid = h("div", "wb-grid");
    grid.dataset.n = String(n <= 1 ? 1 : 2);
    post.images.slice(0, 4).forEach((im) => grid.appendChild(imgBox(im.url, "wb-cell", im.caption)));
    card.appendChild(grid);
  }

  const acts = h("div", "x-acts");
  [
    ["comment", "12"],
    ["repost", "19"],
    ["heart", "84"],
    ["share", ""],
  ].forEach(([ic, cnt]) => {
    const sp = h("span", "x-act");
    sp.appendChild(iconEl(ic, 14));
    if (cnt) sp.appendChild(document.createTextNode(cnt));
    acts.appendChild(sp);
  });
  card.appendChild(acts);
  screen.appendChild(card);
  return frame;
}

/* ---------------- 入口 ---------------- */

const RENDERERS = {
  xiaohongshu: { detail: xhsDetail, feed: xhsFeed },
  weibo: { feed: weiboFeed },
  douyin: { immersive: reelImmersive },
  x_twitter: { feed: xTwitterFeed },
  instagram: { carousel: instagramCarousel },
  tiktok: { immersive: reelImmersive },
};

let els = {};

export function initPostPreview({
  stage,
  seg,
  topActions,
  filmstrip,
  checks,
  note,
  warn,
  orderBar,
  ttsBar,
  xhsStudioBar,
  xhsZoomModal,
  xhsPhotoModal,
  postWrap,
  toast,
  onExport,
}) {
  els = {
    stage,
    seg,
    topActions,
    filmstrip,
    checks,
    note,
    warn,
    orderBar,
    ttsBar,
    xhsStudioBar,
    xhsZoomModal,
    xhsPhotoModal,
    postWrap,
    toast: toast || (() => {}),
    onExport: onExport || null,
  };
  seg.addEventListener("click", (e) => {
    const btn = e.target.closest(".seg-btn");
    if (!btn) return;
    state.postView = btn.dataset.view;
    renderPost();
  });
  if (!xhsUi.fontsHooked && document.fonts && document.fonts.ready) {
    xhsUi.fontsHooked = true;
    document.fonts.ready.then(() => {
      if (state.channel === "xiaohongshu" && state.view === "post") {
        renderPhoneAndFilmstripOnly(state.bundle?.drafts?.xiaohongshu?.payload);
      }
    });
  }
}

let dragSeqIdx = -1;

async function reorderImageSeq(draft, fromIdx, toIdx) {
  const seq = draft.image_sequence || [];
  if (fromIdx < 0 || toIdx < 0 || fromIdx >= seq.length || toIdx >= seq.length || fromIdx === toIdx) return;
  const [moved] = seq.splice(fromIdx, 1);
  seq.splice(toIdx, 0, moved);
  seq.forEach((it, idx) => {
    it.order = idx + 1;
    it.role = idx === 0 ? "recommended_cover" : "gallery_slide";
  });
  renderPost();
  try {
    await api.saveDraft(state.projectId, draft.channel, draft, false);
    els.toast("已调整图片排版顺序");
  } catch (err) {
    els.toast("保存图片顺序失败：" + err.message);
  }
}

function renderOrderBar() {
  const box = els.orderBar;
  if (!box) return;
  box.hidden = true;
  box.textContent = "";
}

const AUDIO_PRESET_OPTIONS = {
  douyin: [
    ["parent_story", "家长亲身经历 · 温暖克制女声（推荐）"],
    ["doctor_science", "临床科普解读 · 沉稳可信男声"],
    ["family_companionship", "家属日常陪伴 · 亲切松弛女声"],
  ],
  tiktok: [
    ["tiktok_en_empathy", "TikTok Empathy · Warm Female (EN)"],
    ["tiktok_en_science", "TikTok Science · Clear Educator (EN)"],
  ],
};

function renderAudioDirectorBar(channel, draft, post, targetBox = null) {
  const box = targetBox || els.ttsBar;
  if (!box) return;
  if ((channel !== "douyin" && channel !== "tiktok") || !state.projectId) {
    box.querySelectorAll("audio").forEach((a) => a.pause());
    box.hidden = true;
    box.textContent = "";
    return;
  }
  box.hidden = false;
  box.textContent = "";

  const st = getSocialAudioState(channel);
  const topRow = h("div", "audio-dir-row");
  const title = h("span", "post-tts-label");
  title.style.display = "inline-flex";
  title.style.alignItems = "center";
  title.style.gap = "5px";
  title.append(
    iconEl("mic", 14),
    document.createTextNode(
      channel === "tiktok" ? "豆包 Seed Audio 1.5（英文配音 + 节奏铺底）" : "豆包 Seed Audio 1.5（情感配音 + 氛围铺底）"
    )
  );
  const sel = document.createElement("select");
  sel.className = "post-tts-sel";
  (AUDIO_PRESET_OPTIONS[channel] || AUDIO_PRESET_OPTIONS.douyin).forEach(([val, lbl]) => {
    const opt = document.createElement("option");
    opt.value = val;
    opt.textContent = lbl;
    sel.appendChild(opt);
  });
  sel.value = st.presetId;
  sel.addEventListener("change", () => {
    st.presetId = sel.value;
    st.directorPrompt = "";
    renderAudioDirectorBar(channel, draft, post, box);
  });

  const genBtn = h("button", "btn btn-sm btn-primary");
  genBtn.type = "button";
  setBtnIconLabel(genBtn, "sparkles", st.loading ? "Seed Audio 合成中…" : "生成情感配音", { size: 13 });
  genBtn.disabled = st.loading;

  const promptToggle = h("button", "btn btn-sm btn-quiet", st.showPrompt ? "收起导演提示词" : "调导演提示词");
  promptToggle.type = "button";
  promptToggle.addEventListener("click", async () => {
    st.showPrompt = !st.showPrompt;
    if (st.showPrompt && !st.directorPrompt && state.projectId) {
      try {
        const res = await api.generateAudio(state.projectId, {
          channel,
          preset_id: st.presetId,
          preview_prompt_only: true,
        });
        st.directorPrompt = res.director_prompt || "";
        if (Array.isArray(res.segments)) st.segments = res.segments;
      } catch (_) {
        /* fallback */
      }
    }
    renderAudioDirectorBar(channel, draft, post, box);
  });

  topRow.append(title, sel, genBtn, promptToggle);
  box.appendChild(topRow);

  if (st.showPrompt) {
    const pBox = h("div", "audio-dir-prompt-box");
    pBox.appendChild(
      h("p", "audio-dir-hint", "提示词含配乐气氛、音色情绪与 [时间段]“台词” 停顿指令，可手调后直接重新生成：")
    );
    const ta = document.createElement("textarea");
    ta.rows = 3;
    ta.className = "xhs-field-ctrl";
    ta.value = st.directorPrompt || "";
    ta.placeholder = "点击「调导演提示词」自动加载或直接输入自定义音频导演提示词…";
    ta.addEventListener("input", () => {
      st.directorPrompt = ta.value;
    });
    pBox.appendChild(ta);
    box.appendChild(pBox);
  }

  if (st.url) {
    const playRow = h("div", "audio-dir-play");
    const badge = h(
      "span",
      "audio-engine-pill",
      st.engine === "doubao_seed_audio_1_5"
        ? `豆包 Seed Audio 1.5 · ${st.durationMs ? (st.durationMs / 1000).toFixed(1) + "s" : "WAV"}`
        : "Edge-TTS 回退模式"
    );
    const a = document.createElement("audio");
    a.controls = true;
    a.src = st.url;
    a.addEventListener("timeupdate", () => {
      if (!Array.isArray(st.segments) || !st.segments.length) return;
      const cur = a.currentTime;
      const hitIdx = st.segments.findIndex((s) => cur >= Number(s.start_s || 0) - 0.2 && cur <= Number(s.end_s || 999) + 0.5);
      const subEl = document.getElementById("reelSubtitleOverlay");
      if (hitIdx >= 0) {
        const seg = st.segments[hitIdx];
        if (subEl) {
          subEl.hidden = false;
          subEl.textContent = seg.text;
        }
        if (hitIdx !== socialUi.reelActiveIdx && hitIdx < (draft.cards || []).length) {
          socialUi.reelActiveIdx = hitIdx;
          renderSocialOnly(draft);
        }
      }
    });

    const dlAudio = document.createElement("a");
    dlAudio.className = "btn btn-sm btn-quiet";
    dlAudio.href = st.url;
    dlAudio.download = `${channel}_voiceover.${st.engine === "doubao_seed_audio_1_5" ? "wav" : "mp3"}`;
    dlAudio.textContent = st.engine === "doubao_seed_audio_1_5" ? "下载 .wav" : "下载 .mp3";
    dlAudio.addEventListener("click", () => {
      els.onExport?.({
        channel,
        export_type: "audio_voiceover",
        title: `${channel === "tiktok" ? "TikTok" : "抖音"} 情感配音音频`,
        filename: dlAudio.download,
        download_url: st.url,
        summary: st.engine === "doubao_seed_audio_1_5" ? "豆包 Seed Audio 1.5 (WAV)" : "Edge-TTS (MP3)",
      });
    });

    const dlSrtBtn = h("button", "btn btn-sm btn-quiet", "导出 .srt 字幕");
    dlSrtBtn.type = "button";
    dlSrtBtn.disabled = !st.segments?.length;
    dlSrtBtn.addEventListener("click", () => {
      const filename = `${channel}_subtitles.srt`;
      downloadSrtSubtitles(st.segments, filename);
      els.toast("已导出标准 .srt 时间轴字幕");
      els.onExport?.({
        channel,
        export_type: "srt_subtitles",
        title: `${channel === "tiktok" ? "TikTok" : "抖音"} 时间轴字幕 (.srt)`,
        filename,
        summary: `共 ${st.segments?.length || 0} 段同步字幕`,
      });
    });

    playRow.append(badge, a, dlAudio, dlSrtBtn);
    box.appendChild(playRow);
    if (st.fallbackReason) {
      box.appendChild(h("p", "audio-fallback-note", `提示：${st.fallbackReason}`));
    }
  }

  genBtn.addEventListener("click", async () => {
    st.loading = true;
    renderAudioDirectorBar(channel, draft, post, box);
    try {
      const res = await api.generateAudio(state.projectId, {
        channel,
        preset_id: st.presetId,
        director_prompt: st.showPrompt && st.directorPrompt.trim() ? st.directorPrompt.trim() : "",
      });
      st.url = `${resolveApiUrl(res.audio_url)}&t=${Date.now()}`;
      st.engine = res.engine || "";
      st.model = res.model || "";
      st.durationMs = Number(res.duration_ms || 0);
      st.directorPrompt = res.director_prompt || st.directorPrompt;
      st.segments = Array.isArray(res.segments) ? res.segments : [];
      st.fallbackReason = res.fallback_reason || "";
      renderAudioDirectorBar(channel, draft, post, box);
      renderSocialOnly(draft);
      els.toast(
        st.engine === "doubao_seed_audio_1_5"
          ? `豆包情感配音完成（${(st.durationMs / 1000).toFixed(1)} 秒）`
          : `配音合成完成（${res.text_chars} 字）`
      );
    } catch (err) {
      els.toast("配音合成失败：" + err.message);
    } finally {
      st.loading = false;
      renderAudioDirectorBar(channel, draft, post, box);
    }
  });
}

function appendStrategyBriefCard(container, draft) {
  const brief = draft?.strategy_brief;
  if (!brief || (!brief.reference_title && !brief.hook_rationale && !brief.visual_direction)) return;

  const fold = document.createElement("details");
  fold.className = "idea-fold";
  const sum = document.createElement("summary");
  sum.className = "idea-fold-sum";
  sum.appendChild(h("span", "idea-fold-title", "创作思路与切入角度"));
  if (brief.format_tag) {
    sum.appendChild(h("span", "brief-tag", brief.format_tag));
  }
  fold.appendChild(sum);

  const card = h("div", "idea-fold-body");
  if (brief.reference_title) {
    const refRow = h("p", "brief-row");
    refRow.appendChild(h("strong", "", "参考定位："));
    refRow.appendChild(document.createTextNode(brief.reference_title));
    if (brief.reference_url) {
      const a = document.createElement("a");
      a.className = "insp-link brief-ext";
      a.href = brief.reference_url;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      a.textContent = "原帖 ↗";
      refRow.append(" ", a);
    }
    card.appendChild(refRow);
  }

  if (brief.hook_rationale) {
    const hookRow = h("p", "brief-row");
    hookRow.appendChild(h("strong", "", "切入思路："));
    hookRow.appendChild(document.createTextNode(brief.hook_rationale));
    card.appendChild(hookRow);
  }

  if (brief.visual_direction) {
    const visRow = h("p", "brief-row");
    visRow.appendChild(h("strong", "", "视觉/拍摄："));
    visRow.appendChild(document.createTextNode(brief.visual_direction));
    card.appendChild(visRow);
  }

  const pitfalls = Array.isArray(brief.pitfalls_avoided) ? brief.pitfalls_avoided : [];
  if (pitfalls.length) {
    const pfRow = h("p", "brief-pitfall");
    pfRow.appendChild(h("strong", "", "已避雷区："));
    pfRow.appendChild(document.createTextNode(pitfalls.slice(0, 2).join("；")));
    card.appendChild(pfRow);
  }

  fold.appendChild(card);
  container.appendChild(fold);
}

function appendInspirationsPanel(container, channel, draft, post, audioHost = null) {
  const fold = document.createElement("details");
  fold.className = "idea-fold";
  const sum = document.createElement("summary");
  sum.className = "idea-fold-sum";
  sum.appendChild(h("span", "idea-fold-title", "标杆参考案例库"));
  sum.appendChild(h("span", "insp-sub", "真实打法借鉴"));
  fold.appendChild(sum);

  const inspBox = h("div", "idea-fold-body insp-panel-inner");
  const listEl = h("div", "insp-list");
  listEl.textContent = "加载参考案例中…";
  inspBox.appendChild(listEl);
  fold.appendChild(inspBox);
  container.appendChild(fold);

  const paintInsp = (items) => {
    listEl.textContent = "";
    const filtered = (items || []).filter((it) => it.channel === channel);
    if (!filtered.length) {
      listEl.textContent = "暂无该渠道额外案例";
      return;
    }
    filtered.forEach((it) => {
      const row = h("div", "insp-card");
      const top = h("div", "insp-head");
      const leftTags = h("div", "insp-badges");
      leftTags.appendChild(h("span", "insp-persona", it.persona));
      if (it.format_tag || it.metrics_badge) {
        leftTags.appendChild(h("span", "insp-badge", it.metrics_badge || it.format_tag));
      }
      top.appendChild(leftTags);
      if (it.url) {
        const link = document.createElement("a");
        link.className = "insp-link";
        link.href = it.url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        link.textContent = "查看原帖 ↗";
        top.appendChild(link);
      }
      row.appendChild(top);
      row.appendChild(h("p", "insp-title", it.title));
      row.appendChild(h("p", "insp-meta", `钩子：${it.hook_formula}`));
      row.appendChild(h("p", "insp-meta", `亮点：${it.why_it_works}`));
      if (it.neg_pitfall) {
        row.appendChild(h("p", "insp-meta insp-meta--warn", `避坑：${it.neg_pitfall}`));
      }

      const acts = h("div", "insp-actions");
      if ((channel === "douyin" || channel === "tiktok") && it.recommended_preset) {
        const applyBtn = h("button", "btn btn-sm btn-quiet insp-apply", "套用此声线模板");
        applyBtn.type = "button";
        applyBtn.addEventListener("click", () => {
          const st = getSocialAudioState(channel);
          st.presetId = it.recommended_preset;
          st.directorPrompt = "";
          if (audioHost) renderAudioDirectorBar(channel, draft, post, audioHost);
          els.toast(`已切换配音声线：${it.persona}`);
        });
        acts.appendChild(applyBtn);
      }

      const rewriteBtn = h("button", "btn btn-sm insp-rewrite");
      rewriteBtn.type = "button";
      rewriteBtn.title = "功能规划中：后续将支持按选定标杆一键重构本渠道方案";
      rewriteBtn.appendChild(document.createTextNode("按此参考一键重写"));
      rewriteBtn.appendChild(h("span", "insp-soon", "规划中"));
      rewriteBtn.addEventListener("click", () => {
        els.toast("「按此参考一键重写」功能规划中——当前初稿已默认融合本渠道实证标杆与合规避坑");
      });
      acts.appendChild(rewriteBtn);

      row.appendChild(acts);
      listEl.appendChild(row);
    });
  };

  if (socialUi.inspirationsCache) {
    paintInsp(socialUi.inspirationsCache);
  } else {
    api.inspirations()
      .then((res) => {
        socialUi.inspirationsCache = res.inspirations || [];
        paintInsp(socialUi.inspirationsCache);
      })
      .catch(() => {
        listEl.textContent = "参考库暂时不可用";
      });
  }
}

function renderInstagramRightPanel(box, draft, post) {
  box.textContent = "";
  const cards = draft.cards || [];
  const idx = Math.max(0, Math.min(socialUi.igActiveIdx, Math.max(0, cards.length - 1)));
  const card = cards[idx];

  const cardWrap = h("div", "xhs-editor-card");
  cardWrap.appendChild(h("p", "chk-title", "Instagram 4:5 轮播设置 (1080×1350)"));

  const palRow = h("div", "xhs-palettes");
  Object.values(IG_THEMES).forEach((thm) => {
    const b = h("button", "xhs-swatch-btn");
    b.type = "button";
    b.dataset.active = String((draft.card_theme || "ig_editorial") === thm.id);
    const dot = h("span", "xhs-swatch-dot");
    dot.style.background = thm.swatch;
    b.append(dot, h("span", "", thm.name));
    b.addEventListener("click", () => {
      draft.card_theme = thm.id;
      renderSocialOnly(draft);
      renderInstagramRightPanel(box, draft, extractPost(draft, state.projectId));
      scheduleQuietSave(draft);
    });
    palRow.appendChild(b);
  });
  cardWrap.appendChild(palRow);

  if (cards.length) {
    const tabs = h("div", "xhs-slide-tabs");
    cards.forEach((_, i) => {
      const tb = h("button", "xhs-slide-tab", i === 0 ? "P1 Cover" : `P${i + 1}`);
      tb.type = "button";
      tb.dataset.active = String(i === idx);
      tb.addEventListener("click", () => {
        socialUi.igActiveIdx = i;
        renderPost();
      });
      tabs.appendChild(tb);
    });
    cardWrap.appendChild(tabs);

    const addIn = (lbl, val, cb, rows = 2) => {
      const f = h("label", "xhs-field");
      f.appendChild(h("span", "xhs-field-lbl", lbl));
      const c = rows > 1 ? document.createElement("textarea") : document.createElement("input");
      if (rows > 1) c.rows = rows;
      else c.type = "text";
      c.className = "xhs-field-ctrl";
      c.value = val || "";
      c.addEventListener("input", () => {
        cb(c.value);
        clearTimeout(renderTimer);
        renderTimer = setTimeout(() => redrawActiveSocialCardOnly(draft), 45);
        scheduleQuietSave(draft);
      });
      f.appendChild(c);
      cardWrap.appendChild(f);
    };

    if (card) {
      addIn("Tag / 角标", card.tag, (v) => (card.tag = v), 1);
      addIn("Headline / 卡片主标", card.headline, (v) => (card.headline = v), 2);
      addIn("Body / 正文说明", card.subtext, (v) => (card.subtext = v), 3);
      if (idx === cards.length - 1 || card.callout) {
        addIn("Disclaimer Callout", card.callout, (v) => (card.callout = v), 2);
      }
    }
  }

  box.appendChild(cardWrap);
  appendChecksBlock(box, "instagram", post);
  appendStrategyBriefCard(box, draft);
  appendInspirationsPanel(box, "instagram", draft, post);
}

function renderReelEditorCard(host, channel, draft) {
  host.textContent = "";
  const cards = draft.cards || [];
  if (!cards.length) return;
  const idx = Math.max(0, Math.min(socialUi.reelActiveIdx, Math.max(0, cards.length - 1)));
  const card = cards[idx];

  const ed = h("div", "xhs-editor-card");
  ed.appendChild(h("p", "chk-title", `${channel === "tiktok" ? "TikTok" : "抖音"} 9:16 视觉节奏卡微调`));
  const tabs = h("div", "xhs-slide-tabs");
  cards.forEach((_, i) => {
    const tb = h("button", "xhs-slide-tab", `P${i + 1}`);
    tb.type = "button";
    tb.dataset.active = String(i === idx);
    tb.addEventListener("click", () => {
      socialUi.reelActiveIdx = i;
      renderSocialOnly(draft);
      renderReelEditorCard(host, channel, draft);
    });
    tabs.appendChild(tb);
  });
  ed.appendChild(tabs);

  if (card) {
    const addIn = (lbl, val, cb, rows = 2) => {
      const f = h("label", "xhs-field");
      f.appendChild(h("span", "xhs-field-lbl", lbl));
      const c = rows > 1 ? document.createElement("textarea") : document.createElement("input");
      if (rows > 1) c.rows = rows;
      else c.type = "text";
      c.className = "xhs-field-ctrl";
      c.value = val || "";
      c.addEventListener("input", () => {
        cb(c.value);
        clearTimeout(renderTimer);
        renderTimer = setTimeout(() => redrawActiveSocialCardOnly(draft), 45);
        scheduleQuietSave(draft);
      });
      f.appendChild(c);
      ed.appendChild(f);
    };
    addIn("时间节奏角标", card.tag, (v) => (card.tag = v), 1);
    addIn("屏幕主标大字", card.headline, (v) => (card.headline = v), 2);
    addIn("辅助短句", card.subtext, (v) => (card.subtext = v), 2);
  }
  host.appendChild(ed);
}

function renderShortPostRightPanel(box, channel, draft, post) {
  box.textContent = "";
  const isX = channel === "x_twitter";
  const ed = h("div", "xhs-editor-card");
  ed.appendChild(h("p", "chk-title", isX ? "X 推文正文与配图微调" : "微博短博文与话题微调"));

  const currentBody =
    draft.body_markdown ||
    (draft.blocks || [])
      .filter((b) => (BLOCKS[b.block_type] || {}).editable)
      .map((b) => b.text || "")
      .filter(Boolean)
      .join("\n\n");

  const bodyField = h("label", "xhs-field");
  bodyField.appendChild(h("span", "xhs-field-lbl", isX ? "推文正文（280 字符内体验最佳）" : "正文内容（建议核心导语 140 字内，改字即时刷新手机预览）"));
  const ta = document.createElement("textarea");
  ta.rows = isX ? 5 : 6;
  ta.className = "xhs-field-ctrl";
  ta.value = currentBody;
  bodyField.appendChild(ta);
  ed.appendChild(bodyField);

  if (!isX) {
    const tagField = h("label", "xhs-field");
    tagField.appendChild(h("span", "xhs-field-lbl", "话题标签（逗号分隔，自动保留规范）"));
    const tagIn = document.createElement("input");
    tagIn.type = "text";
    tagIn.className = "xhs-field-ctrl";
    tagIn.value = (draft.hashtags || []).map((t) => String(t).replace(/^#/, "")).join("，");
    tagIn.addEventListener("input", () => {
      draft.hashtags = tagIn.value
        .split(/[,，\s]+/)
        .map((s) => s.replace(/^#/, "").trim())
        .filter(Boolean);
      renderSocialOnly(draft);
      scheduleQuietSave(draft);
    });
    tagField.appendChild(tagIn);
    ed.appendChild(tagField);
  }

  ta.addEventListener("input", () => {
    draft.body_markdown = ta.value;
    renderSocialOnly(draft);
    const updatedPost = extractPost(draft, state.projectId);
    const oldBar = box.querySelector(".chk-inline-bar");
    const holder = document.createElement("div");
    appendChecksBlock(holder, channel, updatedPost);
    if (oldBar && holder.firstChild) oldBar.replaceWith(holder.firstChild);
    scheduleQuietSave(draft);
  });

  box.appendChild(ed);
  appendChecksBlock(box, channel, post);
  appendStrategyBriefCard(box, draft);
  appendInspirationsPanel(box, channel, draft, post);
}

function renderReelRightPanel(box, channel, draft, post) {
  box.textContent = "";
  const audioHost = h("div", "reel-audio-card");
  renderAudioDirectorBar(channel, draft, post, audioHost);
  box.appendChild(audioHost);

  const edHost = h("div", "reel-editor-host");
  renderReelEditorCard(edHost, channel, draft);
  box.appendChild(edHost);

  appendChecksBlock(box, channel, post);
  appendStrategyBriefCard(box, draft);
  appendInspirationsPanel(box, channel, draft, post, audioHost);
}

function renderPhoneAndFilmstripOnly(draft) {
  if (!draft || !els.stage) return;
  const channel = state.channel;
  const p = PLATFORMS[channel];
  if (!p) return;
  const post = extractPost(draft, state.projectId);
  const fn = (RENDERERS[channel] || {})[state.postView];
  els.stage.textContent = "";
  if (fn) els.stage.appendChild(fn(post, draft));
  if (channel === "xiaohongshu") renderFilmstrip(draft);
  els.note.textContent = `${p.name} · ${p.views.find((v) => v.id === state.postView)?.label || ""} · 图集 ${post.images.length} 页`;
}

export function renderPost() {
  const channel = state.channel;
  const p = PLATFORMS[channel];
  if (!p || !els.stage) return;
  const draft = state.bundle?.drafts?.[channel]?.payload;
  if (!draft) return;

  syncSocialChannelReset(channel);
  if (channel === "xiaohongshu") {
    syncXhsProjectReset(draft);
  } else {
    if (els.xhsZoomModal) {
      els.xhsZoomModal.hidden = true;
      els.xhsZoomModal.textContent = "";
    }
    if (els.xhsPhotoModal) {
      els.xhsPhotoModal.hidden = true;
      els.xhsPhotoModal.textContent = "";
    }
  }

  const blocks = draft.blocks || [];
  const hasScript =
    channel !== "douyin" &&
    channel !== "tiktok" &&
    blocks.some((b) => /口播|分镜|脚本/.test(b.text || ""));
  els.warn.hidden = !hasScript;
  if (hasScript) {
    els.warn.textContent =
      "这份草稿是口播脚本 + 分镜，不是图文。图文预览只能按现有图片与标题排出样子；要发图文，需要先把正文改成图集配文。";
  }

  const views = p.views;
  if (!views.some((v) => v.id === state.postView)) state.postView = views[0].id;

  const post = extractPost(draft, state.projectId);

  // 所有社媒预览视角切换均收敛至手机卡片或单一默认流，隐藏顶部占位切换条
  els.seg.textContent = "";
  els.seg.hidden = true;

  if (els.xhsStudioBar) {
    els.xhsStudioBar.hidden = true;
    els.xhsStudioBar.textContent = "";
  }

  const isXhsFeed = channel === "xiaohongshu" && state.postView === "feed";
  const isXhsDetail = channel === "xiaohongshu" && state.postView === "detail";
  const isRichPanel =
    isXhsDetail ||
    channel === "instagram" ||
    channel === "douyin" ||
    channel === "tiktok" ||
    channel === "weibo" ||
    channel === "x_twitter";

  if (els.postWrap) {
    els.postWrap.dataset.xhsDetail = String(isRichPanel);
    els.postWrap.dataset.xhsFeed = String(isXhsFeed);
  }

  renderTopActions();
  const pvBar = els.seg.closest(".pv-bar");
  if (pvBar) {
    pvBar.hidden = true;
  }
  renderOrderBar(draft);
  if (els.ttsBar) {
    els.ttsBar.querySelectorAll("audio").forEach((a) => a.pause());
    els.ttsBar.hidden = true;
    els.ttsBar.textContent = "";
  }

  const fn = (RENDERERS[channel] || {})[state.postView];
  els.stage.textContent = "";
  if (fn) els.stage.appendChild(fn(post, draft));

  renderFilmstrip(draft);

  // 浏览页严格保持手机干净居中：不渲染右侧编辑/配置框覆盖或挤压边框
  if (isXhsFeed) {
    els.checks.hidden = true;
    els.checks.textContent = "";
  } else {
    els.checks.hidden = false;
    if (isXhsDetail) {
      renderXhsConfigPanel(els.checks, draft, post);
    } else if (channel === "instagram") {
      renderInstagramRightPanel(els.checks, draft, post);
    } else if (channel === "douyin" || channel === "tiktok") {
      renderReelRightPanel(els.checks, channel, draft, post);
    } else if (channel === "weibo" || channel === "x_twitter") {
      renderShortPostRightPanel(els.checks, channel, draft, post);
    } else {
      els.checks.textContent = "";
      appendChecksBlock(els.checks, channel, post);
      appendStrategyBriefCard(els.checks, draft);
      appendInspirationsPanel(els.checks, channel, draft, post);
    }
  }

  els.note.textContent = `${p.name} · ${views.find((v) => v.id === state.postView).label} · 图集 ${post.images.length} 页`;
}
