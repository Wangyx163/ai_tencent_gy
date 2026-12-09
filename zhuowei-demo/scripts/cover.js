/* ============================================================
   封面工坊
   ------------------------------------------------------------
   封面按平台性质分两类，不是按比例分：
     · 公众号封面 = 标识。标题就在封面旁边，封面只负责认出来，不压字。
       微信要两张：首图 2.35:1（消息流大图）+ 次图 1:1（消息流小图 / 朋友圈卡片）。
     · 图文封面 = 钩子。抖音 / 小红书的信息流里封面是唯一的信息载体，必须压字。
       3:4 竖图；抖音右侧互动栏与底部作者信息会盖住画面，要留出安全区。
   两个槽各自独立填图，也可以共用同一张；取景框用归一化坐标，换图后仍可复用。
   ============================================================ */

import { state } from "./state.js";
import { api, imageUrl, fileToBase64 } from "./api.js";
import { iconEl, setBtnIconLabel } from "./icons.js";

export const DEFAULT_SEEDREAM_PROMPT =
  "极简手绘扁平公益科普角标贴纸，透明背景。清雅暖米与青蓝色调，细腻纸感笔触，包含柔和圆角徽章、星光、绿叶、温润心形与记录本等守护与希望意象，边缘干净利落、无杂乱英文水印，适合儿童健康科普图文卡片装饰。";

export const COVER_KINDS = {
  wechat: {
    name: "公众号封面",
    role: "标识",
    hint: "标题就在封面旁边，封面只负责认出来。不压字。",
    frames: [
      { id: "wide", label: "首图", ratio: 2.35, px: "900 × 383", safe: 0.111 },
      { id: "square", label: "次图", ratio: 1, px: "1080 × 1080" },
    ],
  },
  visual: {
    name: "图文封面",
    role: "钩子",
    hint: "信息流里封面是唯一的信息载体，必须压字说清楚这是什么。",
    frames: [{ id: "tall", label: "首图", ratio: 0.75, px: "1242 × 1656" }],
    occl: {
      douyin: {
        label: "抖音沉浸页",
        right: 0.17,
        bottom: 0.225,
        note: "右侧互动栏与底部作者信息会盖住画面",
      },
      xiaohongshu: {
        label: "小红书发现页",
        note: "双列瀑布流里只有约 180px 宽，字号必须够大",
      },
    },
  },
};

export const TEXT_POS = [
  { id: "top", label: "居上" },
  { id: "middle", label: "居中" },
  { id: "bottom", label: "居下" },
];

/* ---------------- 取景框几何 ---------------- */

/** 母版里能放下、且居中的最大目标比例矩形（归一化坐标） */
export function defaultFrame(masterRatio, targetRatio) {
  let w = 1;
  let h = masterRatio / targetRatio;
  if (h > 1) {
    h = 1;
    w = targetRatio / masterRatio;
  }
  return { x: (1 - w) / 2, y: (1 - h) / 2, w, h };
}

/** 移动后夹回母版内 */
export function clampPan(f, x, y) {
  return {
    x: Math.min(Math.max(0, x), 1 - f.w),
    y: Math.min(Math.max(0, y), 1 - f.h),
    w: f.w,
    h: f.h,
  };
}

/** 缩放后夹回母版内，比例锁定 */
export function clampZoom(f, w, targetRatio, masterRatio) {
  // 归一化坐标下：实际宽高比 = (w / h) * masterRatio，所以 h = w * masterRatio / targetRatio
  const maxW = Math.min(1, targetRatio / masterRatio);
  const minW = Math.min(maxW, 0.2);
  const nw = Math.min(Math.max(minW, w), maxW);
  const nh = (nw * masterRatio) / targetRatio;
  const cx = f.x + f.w / 2;
  const cy = f.y + f.h / 2;
  return clampPan({ w: nw, h: nh }, cx - nw / 2, cy - nh / 2);
}

/* ---------------- 状态 ---------------- */

function blankSlot(kind) {
  const slot = { imageId: null, frames: {} };
  if (kind === "visual") {
    slot.text = "";
    slot.textPos = "bottom";
    slot.seeded = false;
  }
  return slot;
}

/** 压字只从草稿预填一次，之后以用户改过的为准 */
function seedText(kind) {
  const slot = slotOf(kind);
  if (kind !== "visual" || slot.seeded) return;
  slot.seeded = true;
  if (slot.text) return;
  const d = state.bundle?.drafts?.xiaohongshu?.payload || {};
  slot.text = d.cover_text_suggestion || "";
}

export function slotOf(kind) {
  if (!state.cover) state.cover = {};
  if (!state.cover[kind]) state.cover[kind] = blankSlot(kind);
  return state.cover[kind];
}

export function imageOf(imageId) {
  const list = state.bundle?.images || [];
  return list.find((im) => im.image_id === imageId) || null;
}

export function masterRatio(imageId) {
  const im = imageOf(imageId);
  if (!im || !im.width || !im.height) return 0.75;
  return im.width / im.height;
}

/** 取某个取景框；第一次访问时按母版比例给一个居中的初值 */
export function frameOf(kind, frameId, imageId) {
  const slot = slotOf(kind);
  const spec = COVER_KINDS[kind].frames.find((f) => f.id === frameId);
  if (!slot.frames[frameId]) {
    slot.frames[frameId] = defaultFrame(masterRatio(imageId || slot.imageId), spec.ratio);
  }
  return slot.frames[frameId];
}

/** 换图后：旧的取景框可能不合法，按新母版比例重算一遍 */
export function reframe(kind, imageId) {
  const slot = slotOf(kind);
  slot.imageId = imageId;
  const mr = masterRatio(imageId);
  COVER_KINDS[kind].frames.forEach((spec) => {
    const old = slot.frames[spec.id];
    const maxW = Math.min(1, spec.ratio / mr);
    if (!old || old.w > maxW + 0.001 || old.h > 1.001) {
      slot.frames[spec.id] = defaultFrame(mr, spec.ratio);
    } else {
      slot.frames[spec.id] = clampPan(old, old.x, old.y);
    }
  });
}

/** 两个槽是否用了同一张图 */
export function sharedImage() {
  const a = slotOf("wechat").imageId;
  const b = slotOf("visual").imageId;
  return a && b && a === b ? a : null;
}

/* ---------------- 渲染工具 ---------------- */

const el = (tag, cls, text) => {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined && text !== null) n.textContent = text;
  return n;
};

/**
 * 把取景框区域铺满一个容器：用 background 定位比 canvas 裁像素便宜得多，
 * 预览可以实时跟手；导出时再按同一份归一化坐标用 canvas 真正裁。
 */
export function cropStyle(imageId, f) {
  const url = imageUrl(state.projectId, imageId);
  const sw = 100 / f.w;
  const sh = 100 / f.h;
  const px = f.w >= 0.999 ? 0 : (f.x / (1 - f.w)) * 100;
  const py = f.h >= 0.999 ? 0 : (f.y / (1 - f.h)) * 100;
  return (
    "background-image:url(" + url + ");" +
    "background-size:" + sw + "% " + sh + "%;" +
    "background-position:" + px + "% " + py + "%;"
  );
}


/* ---------------- 一级：两个槽的概览 ---------------- */

/** 单个取景框的裁切预览；图文槽额外叠压字与遮挡区 */
function buildCrop(kind, spec, slot, occlKey) {
  const box = el("div", "cv-crop");
  box.style.aspectRatio = String(spec.ratio);
  if (!slot.imageId) {
    box.classList.add("cv-crop--empty");
    box.appendChild(el("span", "cv-crop-empty", "未填图"));
    return box;
  }
  const f = frameOf(kind, spec.id, slot.imageId);
  box.style.cssText += cropStyle(slot.imageId, f);

  if (kind === "visual" && occlKey) {
    const oc = COVER_KINDS.visual.occl[occlKey];
    if (oc.right) {
      const side = el("span", "cv-occ cv-occ--right");
      side.style.width = oc.right * 100 + "%";
      box.appendChild(side);
    }
    if (oc.bottom) {
      const foot = el("span", "cv-occ cv-occ--bottom");
      foot.style.height = oc.bottom * 100 + "%";
      box.appendChild(foot);
    }
  }
  if (kind === "visual") {
    const t = el("span", "cv-text");
    t.dataset.pos = slot.textPos || "bottom";
    t.textContent = slot.text || "";
    t.hidden = !slot.text;
    const oc = occlKey ? COVER_KINDS.visual.occl[occlKey] : null;
    if (oc && oc.right) t.style.right = oc.right * 100 + 3 + "%";
    box.appendChild(t);
  }
  if (spec.safe) {
    const safe = el("span", "cv-safe");
    safe.style.inset = spec.safe * 100 + "%";
    box.appendChild(safe);
  }
  return box;
}

function buildSlotCard(kind, ui) {
  const meta = COVER_KINDS[kind];
  const slot = slotOf(kind);
  const card = el("section", "cv-card");
  card.dataset.kind = kind;

  const head = el("header", "cv-card-head");
  head.appendChild(el("h3", "cv-card-name", meta.name));
  head.appendChild(el("span", "cv-role", meta.role));
  card.appendChild(head);
  card.appendChild(el("p", "cv-card-hint", meta.hint));

  const row = el("div", "cv-crops");
  meta.frames.forEach((spec) => {
    const cell = el("div", "cv-cropcell");
    cell.appendChild(buildCrop(kind, spec, slot, kind === "visual" ? ui.occl : null));
    const cap = el("p", "cv-cropcap");
    cap.appendChild(el("span", "cv-cropcap-name", spec.label));
    cap.appendChild(el("span", "cv-cropcap-px", spec.px));
    cell.appendChild(cap);
    row.appendChild(cell);
  });
  card.appendChild(row);

  const foot = el("footer", "cv-card-foot");
  const st = el("span", "cv-status");
  st.dataset.ok = String(!!slot.imageId);
  st.textContent = slot.imageId ? "已填图" : "还没填图";
  foot.appendChild(st);
  const go = el("button", "btn btn-sm btn-primary", slot.imageId ? "调整" : "填图");
  go.type = "button";
  go.addEventListener("click", () => {
    if (slot.imageId) openEditor(kind);
    else openPicker(kind);
  });
  foot.appendChild(go);
  card.appendChild(foot);
  return card;
}

/* ---------------- 面板状态与两级切换 ---------------- */

const ui = {
  level: "overview",
  kind: "wechat",
  occl: "douyin",
  els: {},
  onChange: null,
};

let coverBarExpanded = false;

function renderOverview() {
  const body = ui.els.body;
  body.textContent = "";
  body.dataset.level = "overview";

  const shared = sharedImage();
  const note = el("p", "cv-lead");
  note.textContent = shared
    ? "两个槽用的是同一张图。封面是稿件级的：只准备一张，渠道只是取景不同。"
    : "两类封面承担的功能不同，可以各用各的图。";
  body.appendChild(note);

  const grid = el("div", "cv-cards");
  grid.appendChild(buildSlotCard("wechat", ui));
  grid.appendChild(buildSlotCard("visual", ui));
  body.appendChild(grid);

  ui.els.back.hidden = true;
  ui.els.title.textContent = "封面";
  ui.els.reset.hidden = true;
}

export function openEditor(kind) {
  ui.level = "editor";
  ui.kind = kind;
  seedText(kind);
  renderEditor();
}

function backToOverview() {
  ui.level = "overview";
  renderOverview();
}

/* ---------------- 二级：单槽编辑 ---------------- */

const cropRefs = new Map();

function placeFrame(node, f) {
  node.style.left = f.x * 100 + "%";
  node.style.top = f.y * 100 + "%";
  node.style.width = f.w * 100 + "%";
  node.style.height = f.h * 100 + "%";
}

/** 拖动平移 / 拖四角缩放 / 双击归位。比例始终锁定，改的是取景不是形状。 */
function bindFrameDrag(node, kind, spec, canvas) {
  node.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    ui.frame = spec.id;
    const slot = slotOf(kind);
    const grip = e.target.closest(".cv-grip");
    const corner = grip ? grip.dataset.c : "";
    const f0 = Object.assign({}, frameOf(kind, spec.id, slot.imageId));
    const box = canvas.getBoundingClientRect();
    const size = { w: box.width || 1, h: box.height || 1 };
    const x0 = e.clientX;
    const y0 = e.clientY;
    // 指针捕获失败不该中断拖拽：合成事件与已释放的指针都会抛 NotFoundError
    try {
      node.setPointerCapture(e.pointerId);
    } catch {
      /* 继续走 window 级监听也一样能拖 */
    }

    const mr = masterRatio(slot.imageId);
    const move = (ev) => {
      const dx = (ev.clientX - x0) / size.w;
      const dy = (ev.clientY - y0) / size.h;
      let next;
      if (!corner) {
        next = clampPan(f0, f0.x + dx, f0.y + dy);
      } else {
        const grow = corner === "se" || corner === "ne" ? dx : -dx;
        next = clampZoom(f0, f0.w + grow * 2, spec.ratio, mr);
      }
      slot.frames[spec.id] = next;
      placeFrame(node, next);
      syncCrops(kind);
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", up);
      selectFrame(kind, spec.id);
      markChanged();
    };
    // 挂在 window 上：指针划出画布也不会丢事件，不依赖 capture 成功
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", up);
  });

  node.addEventListener("dblclick", (e) => {
    e.stopPropagation();
    const slot = slotOf(kind);
    slot.frames[spec.id] = defaultFrame(masterRatio(slot.imageId), spec.ratio);
    placeFrame(node, slot.frames[spec.id]);
    syncCrops(kind);
    markChanged();
  });
}

function selectFrame(kind, frameId) {
  ui.frame = frameId;
  ui.els.body.querySelectorAll(".cv-frame").forEach((n) => {
    n.dataset.on = String(n.dataset.f === frameId);
  });
  ui.els.body.querySelectorAll(".cv-framerow").forEach((n) => {
    n.dataset.on = String(n.dataset.f === frameId);
  });
}

/** 拖动时只改背景定位，不重建 DOM —— 重建会打断指针捕获 */
function syncCrops(kind) {
  const slot = slotOf(kind);
  COVER_KINDS[kind].frames.forEach((spec) => {
    const ref = cropRefs.get(kind + ":" + spec.id);
    if (!ref || !slot.imageId) return;
    ref.style.cssText += cropStyle(slot.imageId, frameOf(kind, spec.id, slot.imageId));
  });
  if (kind === "visual") refreshContrast();
}

function buildCanvas(kind) {
  const meta = COVER_KINDS[kind];
  const slot = slotOf(kind);
  const mr = masterRatio(slot.imageId);
  const wrap = el("div", "cv-canvas-wrap");
  const canvas = el("div", "cv-canvas");
  // 宽度与高度交给 CSS：窄屏下自动收窄，取景框用百分比跟着走
  canvas.style.setProperty("--mr", String(mr));
  canvas.style.backgroundImage = "url(" + imageUrl(state.projectId, slot.imageId) + ")";

  meta.frames.forEach((spec) => {
    const node = el("div", "cv-frame");
    node.dataset.f = spec.id;
    node.dataset.on = String(spec.id === ui.frame);
    placeFrame(node, frameOf(kind, spec.id, slot.imageId));
    ["nw", "ne", "sw", "se"].forEach((c) => {
      const g = el("span", "cv-grip");
      g.dataset.c = c;
      node.appendChild(g);
    });
    node.appendChild(el("span", "cv-frame-tag", spec.label));
    if (spec.safe) {
      const safe = el("span", "cv-safe");
      safe.style.inset = spec.safe * 100 + "%";
      safe.title = "微信会再裁一次：关键内容留在这个框里";
      node.appendChild(safe);
    }
    bindFrameDrag(node, kind, spec, canvas);
    canvas.appendChild(node);
  });

  wrap.appendChild(canvas);
  wrap.appendChild(el("p", "cv-canvas-tip", "拖动取景框平移 · 拖四角缩放 · 双击恢复居中"));
  return wrap;
}

function buildFrameList(kind) {
  const meta = COVER_KINDS[kind];
  const slot = slotOf(kind);
  const box = el("div", "cv-framelist");
  meta.frames.forEach((spec) => {
    const row = el("button", "cv-framerow");
    row.type = "button";
    row.dataset.f = spec.id;
    row.dataset.on = String(spec.id === ui.frame);
    if (meta.frames.length === 1) row.classList.add("cv-framerow--solo");
    const crop = buildCrop(kind, spec, slot, kind === "visual" ? ui.occl : null);
    crop.classList.add("cv-crop--sm");
    cropRefs.set(kind + ":" + spec.id, crop);
    row.appendChild(crop);
    const txt = el("span", "cv-framerow-txt");
    txt.appendChild(el("span", "cv-framerow-name", spec.label));
    txt.appendChild(el("span", "cv-framerow-px", spec.px));
    row.appendChild(txt);
    row.addEventListener("click", () => selectFrame(kind, spec.id));
    box.appendChild(row);
  });
  return box;
}

function syncText() {
  const slot = slotOf("visual");
  ui.els.body.querySelectorAll(".cv-crop .cv-text").forEach((n) => {
    n.textContent = slot.text || "";
    n.dataset.pos = slot.textPos || "bottom";
    n.hidden = !slot.text;
  });
}

function buildTextBox() {
  const slot = slotOf("visual");
  const box = el("div", "cv-field");
  box.appendChild(el("span", "cv-label", "压字"));
  const input = el("input", "cv-input");
  input.type = "text";
  input.maxLength = 24;
  input.value = slot.text || "";
  input.placeholder = "一行说清楚这是什么";
  input.setAttribute("aria-label", "封面压字");
  input.addEventListener("input", () => {
    slot.text = input.value;
    syncText();
    refreshContrast();
    markChanged();
  });
  box.appendChild(input);

  const seg = el("div", "seg");
  TEXT_POS.forEach((p) => {
    const b = el("button", "seg-btn", p.label);
    b.type = "button";
    b.setAttribute("aria-pressed", String(p.id === (slot.textPos || "bottom")));
    b.addEventListener("click", () => {
      slot.textPos = p.id;
      [...seg.children].forEach((c) => c.setAttribute("aria-pressed", String(c === b)));
      syncText();
      refreshContrast();
      markChanged();
    });
    seg.appendChild(b);
  });
  box.appendChild(seg);
  contrastEl = el("p", "cv-contrast");
  contrastEl.hidden = true;
  box.appendChild(contrastEl);
  box.appendChild(el("p", "cv-help", "压字是图文封面的钩子；公众号封面不压字，标题就在旁边。"));
  refreshContrast();
  return box;
}

function buildOcclSeg() {
  const box = el("div", "cv-field");
  box.appendChild(el("span", "cv-label", "遮挡参考"));
  const seg = el("div", "seg");
  const occl = COVER_KINDS.visual.occl;
  Object.keys(occl).forEach((k) => {
    const b = el("button", "seg-btn", occl[k].label);
    b.type = "button";
    b.setAttribute("aria-pressed", String(k === ui.occl));
    b.addEventListener("click", () => {
      ui.occl = k;
      renderEditor();
    });
    seg.appendChild(b);
  });
  box.appendChild(seg);
  box.appendChild(el("p", "cv-help", occl[ui.occl].note));
  return box;
}

/** 空态：还没填图时，画布位置放一个明确的行动点，而不是空白 */
function buildEmptyStage(kind) {
  const box = el("div", "cv-empty");
  box.appendChild(el("p", "cv-empty-title", COVER_KINDS[kind].name + "还没填图"));
  box.appendChild(el("p", "cv-empty-sub", "从本篇配图里挑一张，或者上传新的。"));
  const btn = el("button", "btn btn-primary", "选图");
  btn.type = "button";
  btn.addEventListener("click", () => openPicker(kind));
  box.appendChild(btn);
  return box;
}

/* ---------------- 填图：三个来源 ---------------- */

const PICK_SOURCES = [
  { id: "asset", label: "本篇配图" },
  { id: "upload", label: "上传" },
  { id: "ai", label: "AI 生成" },
];

let closePicker = null;

function pickImage(kind, imageId) {
  reframe(kind, imageId);
  markChanged();
  if (closePicker) closePicker();
  renderCoverBar();
  if (ui.els.panel && !ui.els.panel.hidden) {
    renderEditor();
  }
}

function buildAssetGrid(kind) {
  const list = state.bundle?.images || [];
  if (!list.length) return el("p", "cv-help", "这个项目还没有配图，可以上传一张。");
  const grid = el("div", "cv-pickgrid");
  list.forEach((im) => {
    const b = el("button", "cv-pickitem");
    b.type = "button";
    b.dataset.on = String(slotOf(kind).imageId === im.image_id);
    const th = el("span", "cv-pickthumb");
    th.style.backgroundImage = "url(" + imageUrl(state.projectId, im.image_id) + ")";
    b.appendChild(th);
    b.appendChild(el("span", "cv-pickcap", im.micro_label || im.filename));
    b.addEventListener("click", () => pickImage(kind, im.image_id));
    grid.appendChild(b);
  });
  return grid;
}

function buildUploadBox(kind) {
  const box = el("div", "cv-upload");
  box.appendChild(el("p", "cv-upload-title", "把图拖到这里"));
  const input = el("input");
  input.type = "file";
  input.accept = "image/*";
  input.hidden = true;
  const btn = el("button", "btn btn-sm", "选择文件");
  btn.type = "button";
  btn.addEventListener("click", () => input.click());
  const status = el("p", "cv-help", "上传后会存进这个项目，发布包里能一起带走。");

  const take = async (file) => {
    if (!file) return;
    status.textContent = "正在上传…";
    try {
      const base64 = await fileToBase64(file);
      const res = await api.uploadImage(state.projectId, {
        filename: file.name,
        base64,
        caption: file.name.replace(/\.[^.]+$/, ""),
      });
      state.bundle.images = state.bundle.images || [];
      state.bundle.images.push(res.image);
      pickImage(kind, res.image.image_id);
    } catch (err) {
      status.textContent = "上传失败：" + err.message;
    }
  };

  input.addEventListener("change", () => take(input.files?.[0]));
  box.addEventListener("dragover", (e) => {
    e.preventDefault();
    box.dataset.over = "true";
  });
  box.addEventListener("dragleave", () => (box.dataset.over = "false"));
  box.addEventListener("drop", (e) => {
    e.preventDefault();
    box.dataset.over = "false";
    take(e.dataTransfer?.files?.[0]);
  });
  box.append(btn, input, status);
  return box;
}

/**
 * AI 生图只做前端入口，后端怎么接不在这里。
 * 约定：state.coverGenerate(prompt, kind) -> Promise<Array<{ image_id, image?, url? }>>
 *   · image_id 必须已经落进项目（这样预览、导出、发布包都能拿到同一张）
 *   · 候选不会自动替换封面，必须人工点选
 * 没接上时这里只说清楚「接上之后会发生什么」，不假装能生图。
 */
function buildAiBox(kind) {
  const box = el("div", "cv-ai");
  const ent = aiEntry();
  const parts = defaultCoverParts();
  const ta = el("textarea", "cv-textarea");
  ta.rows = 4;
  ta.value = ent.customContentPrompt
    ? `【主风格】${ent.customStylePrompt || parts.stylePrompt}\n【本文画面】${ent.customContentPrompt}`
    : parts.combined;
  ta.placeholder = "描述你想要的纯视觉封面画面（自动按风格与文章主题预填，可直接微调）";
  ta.setAttribute("aria-label", "封面画面描述");
  box.appendChild(el("span", "cv-label", "AI 封面提示词（已按文章风格自动生成，可微调）"));
  box.appendChild(ta);
  const btn = el("button", "btn btn-sm btn-primary", "生成 AI 推荐封面");
  btn.type = "button";
  box.appendChild(btn);
  const grid = el("div", "cv-cands");
  const note = el("p", "cv-help", "生成后点击任意候选直接设为封面；不点不会替换当前封面。");
  box.append(grid, note);
  btn.addEventListener("click", () => runGenerate(kind, ta, btn, grid, note));
  return box;
}

async function runGenerate(kind, ta, btn, grid, note) {
  const prompt = ta.value.trim();
  if (!prompt) {
    note.textContent = "先写一句画面描述。";
    return;
  }
  if (!state.projectId) {
    note.textContent = "请先打开一个项目再生成封面。";
    return;
  }
  const ent = aiEntry();
  btn.disabled = true;
  note.textContent = "正在调用生图服务绘制封面候选…";
  grid.textContent = "";
  for (let i = 0; i < 2; i++) grid.appendChild(el("span", "cv-cand cv-cand--loading"));
  try {
    const res = await api.generateCovers(state.projectId, {
      prompt,
      channel: state.channel,
      variant_index: ent.variantCount,
      allow_live: true,
    });
    ent.variantCount += 1;
    ent.prompt = res.prompt_used || prompt;
    const list = (state.bundle.images = state.bundle.images || []);
    const cands = [res.landscape, res.portrait].filter((s) => s && s.image_id);
    cands.forEach((side) => {
      if (!imageOf(side.image_id)) {
        list.push({
          image_id: side.image_id,
          project_id: state.projectId,
          filename: side.image_id + ".png",
          width: side.width,
          height: side.height,
          scene_type: "ai_cover",
          approval_status: "APPROVED",
        });
      }
    });
    const card = {
      id: "aic_" + Date.now() + "_" + ent.variantCount,
      landscape: res.landscape,
      portrait: res.portrait,
      activeRatio: state.channel === "wechat" || state.channel === "website" ? "landscape" : "portrait",
    };
    ent.cards.unshift(card);

    grid.textContent = "";
    cands.forEach((c) => {
      const b = el("button", "cv-cand");
      b.type = "button";
      b.style.backgroundImage = "url(" + (c.url || imageUrl(state.projectId, c.image_id)) + ")";
      b.title = `${c.ratio || ""} · 点击设为封面`;
      b.setAttribute("aria-label", `用这张(${c.ratio || ""})做封面`);
      b.addEventListener("click", () => pickImage(kind, c.image_id));
      grid.appendChild(b);
    });
    note.textContent = cands.length
      ? `已生成 ${cands.length} 张候选（点击直接设为封面${res.live_error ? `；实时接口回退：${res.live_error}` : ""}）。`
      : "这次没出图，请再试一次。";
  } catch (err) {
    grid.textContent = "";
    note.textContent = "生成失败：" + err.message + "。现在的封面没动，可以重试。";
  } finally {
    btn.disabled = false;
  }
}

function openPicker(kind) {
  // 选完图会直接渲染编辑态，所以这里必须先把槽定下来，否则会渲染成上一次的槽
  ui.kind = kind;
  ui.level = "editor";
  seedText(kind);
  const mask = el("div", "cv-pickmask");
  const pop = el("div", "cv-pick");
  pop.setAttribute("role", "dialog");
  pop.setAttribute("aria-label", "选一张图做封面");
  const head = el("header", "cv-pick-head");
  const seg = el("div", "seg");
  const body = el("div", "cv-pick-body");
  let src = "asset";

  const paint = () => {
    body.textContent = "";
    if (src === "asset") body.appendChild(buildAssetGrid(kind));
    else if (src === "upload") body.appendChild(buildUploadBox(kind));
    else body.appendChild(buildAiBox(kind));
    [...seg.children].forEach((c) => c.setAttribute("aria-pressed", String(c.dataset.s === src)));
  };
  PICK_SOURCES.forEach((s) => {
    const b = el("button", "seg-btn", s.label);
    b.type = "button";
    b.dataset.s = s.id;
    b.addEventListener("click", () => {
      src = s.id;
      paint();
    });
    seg.appendChild(b);
  });
  head.appendChild(seg);
  const x = el("button", "icon-btn", "✕");
  x.type = "button";
  x.setAttribute("aria-label", "关闭");
  head.appendChild(x);
  pop.append(head, body);

  const shut = () => {
    mask.remove();
    pop.remove();
    closePicker = null;
  };
  x.addEventListener("click", shut);
  mask.addEventListener("click", shut);
  closePicker = shut;
  document.body.append(mask, pop);
  paint();
  x.focus();
}

function renderEditor() {
  const kind = ui.kind;
  const meta = COVER_KINDS[kind];
  const slot = slotOf(kind);
  const body = ui.els.body;
  body.textContent = "";
  body.dataset.level = "editor";
  cropRefs.clear();
  contrastEl = null;
  if (!meta.frames.some((f) => f.id === ui.frame)) ui.frame = meta.frames[0].id;

  const singleSlotOnly = state.channel === "wechat" || state.channel === "website";
  ui.els.back.hidden = singleSlotOnly;
  ui.els.title.textContent = meta.name;
  ui.els.reset.hidden = !slot.imageId;

  const wrap = el("div", "cv-edit");
  const main = el("div", "cv-edit-main");
  const side = el("div", "cv-edit-side");
  wrap.append(main, side);
  body.appendChild(wrap);

  if (!slot.imageId) {
    main.appendChild(buildEmptyStage(kind));
    side.appendChild(el("p", "cv-help", meta.hint));
    return;
  }
  main.appendChild(buildCanvas(kind));
  side.appendChild(el("span", "cv-label", "取景"));
  side.appendChild(buildFrameList(kind));
  if (kind === "visual") {
    side.appendChild(buildTextBox());
    side.appendChild(buildOcclSeg());
  }
  const swap = el("button", "btn btn-sm", "换一张图");
  swap.type = "button";
  swap.addEventListener("click", () => openPicker(kind));
  side.appendChild(swap);
}

/* ---------------- 入口条 ---------------- */

const STYLE_ANCHORS = {
  interview_journal: "暖杏手记纪实插画风（#fffdf7 暖米纸感与 #6fb794 清绿点缀），柔和窗台晨光、植物与家庭陪伴意象，留白克制，严禁医院抢救或夸张哭泣画面",
  medical_briefing: "极简医学科普信息图插画风（#f4f7fb 冷白灰底 + #0e7e67/#144a75 临床蓝青色块与细腻几何线条），科学秩序感、高对比留白，严禁浮夸发光特效与药丸堆砌",
  event_report: "明快公益新闻专题视觉风（#f8f9fa 纯净白 + #1f4e78 品牌海蓝），温和秩序感的交流空间与柔和光影，留足干净留白区，避免廉价大红横幅",
  care_handbook: "清朗实用手册扁平插画风（#f4f7f5 暖白 + #1a6b63 青松绿），极简生活守护符号（床头暖灯、记录本、温湿度意象），温暖减压视觉",
};

const CHANNEL_HINTS = {
  website: "官网专题视觉封面，主体重心微偏右，四周留白宽裕",
  wechat: "微信公众号纯净视觉封面，无边框、居中柔和构图、四边预留安全裁切区",
  xiaohongshu: "小红书 3:4 竖版纯净编辑插画，顶部 35% 保持浅色干净留白以便后续排版",
  weibo: "微博广场速览首图，单焦点主体明确，小尺寸缩略图下依然清晰可辨",
  douyin: "抖音竖版知识卡视觉底图，上下保留安全区，主体集中在中部视觉中心",
};

export function defaultCoverParts() {
  const ver = state.bundle?.drafts?.[state.channel]?.payload || {};
  const title = ver.title || state.bundle?.canonical?.payload?.title || state.bundle?.project?.name || "卓蔚宝贝专题";
  const summary = ver.summary || "";
  const styleKey = state.bundle?.project?.content_style || state.template || "interview_journal";
  const styleAnchor = STYLE_ANCHORS[styleKey] || STYLE_ANCHORS.interview_journal;
  const chHint = CHANNEL_HINTS[state.channel] || "多平台公益科普编辑封面，安全区留白充足";
  const noTextRule =
    state.channel === "wechat" || state.channel === "website"
      ? "纯画面编辑插画/摄影质感，画面内严禁出现任何文字、字母、数字、表格截图或水印。"
      : "画面干净统一、无杂乱乱码英文水印。";
  const stylePrompt = `${styleAnchor}；构图：${chHint}。${noTextRule}`;
  const contentPrompt = `围绕主题《${title.slice(0, 38)}》提取温和象征意象绘制单幅主视觉画面，光影柔和、细节克制。${summary ? "意象线索：" + summary.slice(0, 64) : ""}`;
  return {
    stylePrompt,
    contentPrompt,
    combined: `【主风格】${stylePrompt}\n【本文画面】${contentPrompt}`,
  };
}

export function defaultCoverPrompt() {
  return defaultCoverParts().combined;
}

function aiEntry() {
  const pid = state.projectId || "_none";
  if (!state.aiCovers) state.aiCovers = {};
  if (!state.aiCovers[pid]) {
    const parts = defaultCoverParts();
    state.aiCovers[pid] = {
      stylePrompt: parts.stylePrompt,
      customStylePrompt: "",
      contentPrompt: parts.contentPrompt,
      customContentPrompt: "",
      prompt: parts.combined,
      loading: false,
      autoAttempted: false,
      variantCount: 0,
      cards: [],
      activeCardId: "",
    };
  }
  return state.aiCovers[pid];
}

export async function runAiCoverGenerate({ customStylePrompt, customContentPrompt } = {}) {
  if (!state.projectId) return;
  const ent = aiEntry();
  if (ent.loading) return;
  const parts = defaultCoverParts();
  if (typeof customStylePrompt === "string") ent.customStylePrompt = customStylePrompt.trim();
  if (typeof customContentPrompt === "string") ent.customContentPrompt = customContentPrompt.trim();
  const stylePrompt = ent.customStylePrompt || parts.stylePrompt;
  const contentPrompt = ent.customContentPrompt || parts.contentPrompt;
  ent.loading = true;
  renderCoverBar();
  try {
    const res = await api.generateCovers(state.projectId, {
      style_prompt: stylePrompt,
      content_prompt: contentPrompt,
      channel: state.channel,
      variant_index: ent.variantCount,
      allow_live: true,
    });
    ent.variantCount += 1;
    ent.stylePrompt = res.style_prompt || stylePrompt;
    ent.contentPrompt = res.content_prompt || contentPrompt;
    ent.prompt = res.prompt_used || `【主风格】${ent.stylePrompt}\n【本文画面】${ent.contentPrompt}`;
    const list = (state.bundle.images = state.bundle.images || []);
    [res.landscape, res.portrait].forEach((side) => {
      if (side && side.image_id && !imageOf(side.image_id)) {
        list.push({
          image_id: side.image_id,
          project_id: state.projectId,
          filename: side.image_id + ".png",
          width: side.width,
          height: side.height,
          scene_type: "ai_cover",
          approval_status: "APPROVED",
        });
      }
    });
    const isWide = state.channel === "wechat" || state.channel === "website";
    const card = {
      id: "aic_" + Date.now() + "_" + ent.variantCount,
      landscape: res.landscape,
      portrait: res.portrait,
      activeRatio: isWide ? "landscape" : "portrait",
    };
    ent.cards.unshift(card);
    if (!ent.activeCardId) {
      applyAiCoverCard(card);
    }
  } catch (err) {
    console.warn("AI cover generate failed:", err);
  } finally {
    ent.loading = false;
    renderCoverBar();
  }
}

function applyAiCoverCard(card) {
  if (!card) return;
  const ent = aiEntry();
  ent.activeCardId = card.id;
  if (card.landscape?.image_id) reframe("wechat", card.landscape.image_id);
  if (card.portrait?.image_id) reframe("visual", card.portrait.image_id);
  renderCoverBar();
  if (ui.onChange) ui.onChange();
}

export function ensureAutoAiCoverForPreview() {
  // 遵循“先不要跑”策略：仅当用户手动点击生成时才触发远端生图 API
  return;
}

function openAiPromptModal() {
  const modal = document.getElementById("aiPromptModal");
  const mask = document.getElementById("aiPromptMask");
  const sTa = document.getElementById("aiStylePromptInput");
  const cTa = document.getElementById("aiContentPromptInput");
  if (!modal || !mask || !sTa || !cTa) return;
  const ent = aiEntry();
  const parts = defaultCoverParts();
  sTa.value = ent.customStylePrompt || ent.stylePrompt || parts.stylePrompt;
  cTa.value = ent.customContentPrompt || ent.contentPrompt || parts.contentPrompt;
  mask.hidden = false;
  modal.hidden = false;
  cTa.focus();
}

function closeAiPromptModal() {
  const modal = document.getElementById("aiPromptModal");
  const mask = document.getElementById("aiPromptMask");
  if (modal) modal.hidden = true;
  if (mask) mask.hidden = true;
}

export function renderCoverBar() {
  const bar = ui.els.bar;
  if (!bar) return;
  bar.textContent = "";
  bar.dataset.expanded = String(coverBarExpanded);

  // 仅在预览界面显示封面区（编辑模式隐藏），默认折叠为紧凑单行胶囊以节省垂直空间
  const activeKind = state.channel === "wechat" || state.channel === "website" ? "wechat" : "visual";
  const slot = slotOf(activeKind);
  const ent = aiEntry();

  const compact = el("div", "aicv-compact");
  const cInfo = el("div", "aicv-compact-info");
  if (slot.imageId) {
    const mini = el("span", "aicv-mini-thumb");
    const spec = COVER_KINDS[activeKind].frames[0];
    mini.style.aspectRatio = String(spec.ratio);
    mini.style.cssText += cropStyle(slot.imageId, frameOf(activeKind, spec.id, slot.imageId));
    cInfo.appendChild(mini);
  }
  cInfo.appendChild(
    el("span", "aicv-compact-status", slot.imageId ? "封面：已设首图" : "封面：尚未设置")
  );
  if (ent.loading) {
    cInfo.appendChild(el("span", "aicv-compact-pill", "AI 推荐生成中…"));
  } else if (ent.cards.length) {
    cInfo.appendChild(el("span", "aicv-compact-pill", `AI 备选 ${ent.cards.length} 组`));
  }

  const cActs = el("div", "aicv-compact-acts");
  const quickPick = el("button", "btn btn-sm btn-quiet");
  quickPick.type = "button";
  quickPick.hidden = coverBarExpanded;
  setBtnIconLabel(quickPick, slot.imageId ? "refresh" : "plus", slot.imageId ? "更换封面" : "添加封面", { size: 13 });
  quickPick.addEventListener("click", () => {
    openPicker(activeKind);
  });
  const toggleBtn = el("button", "btn btn-sm btn-quiet aicv-toggle-btn");
  toggleBtn.type = "button";
  setBtnIconLabel(
    toggleBtn,
    coverBarExpanded ? "chevron-up" : "chevron-down",
    coverBarExpanded ? "收起封面工坊" : "展开封面工坊",
    { size: 13, iconRight: true }
  );
  toggleBtn.setAttribute("aria-expanded", String(coverBarExpanded));
  toggleBtn.addEventListener("click", () => {
    coverBarExpanded = !coverBarExpanded;
    renderCoverBar();
  });
  cActs.append(quickPick, toggleBtn);
  compact.append(cInfo, cActs);
  bar.appendChild(compact);

  const expandWrap = el("div", "aicv-expand");
  expandWrap.hidden = !coverBarExpanded;

  const leftCol = el("div", "aicv-left");
  const addBtn = el("button", "btn btn-sm aicv-add-pic");
  addBtn.type = "button";
  setBtnIconLabel(addBtn, slot.imageId ? "refresh" : "plus", slot.imageId ? "更换封面图" : "添加封面图", { size: 13 });
  addBtn.addEventListener("click", () => {
    openPicker(activeKind);
  });
  leftCol.appendChild(addBtn);
  if (slot.imageId) {
    const thumb = el("span", "aicv-picked-thumb");
    const spec = COVER_KINDS[activeKind].frames[0];
    thumb.style.aspectRatio = String(spec.ratio);
    thumb.style.cssText += cropStyle(slot.imageId, frameOf(activeKind, spec.id, slot.imageId));
    thumb.title = "点击裁切或调整当前封面取景";
    thumb.addEventListener("click", () => {
      openCover();
      openEditor(activeKind);
    });
    leftCol.appendChild(thumb);
  }

  const box = el("div", "aicv-box");
  const head = el("div", "aicv-head");
  head.appendChild(el("span", "aicv-title", "AI 智能推荐封面"));
  const gear = el("button", "btn btn-sm btn-quiet aicv-gear");
  gear.type = "button";
  setBtnIconLabel(gear, "sliders", "编辑提示词", { size: 13 });
  gear.title = "查看与编辑 AI 封面提示词";
  gear.setAttribute("aria-label", "查看与编辑 AI 封面提示词");
  gear.addEventListener("click", openAiPromptModal);
  head.appendChild(gear);
  box.appendChild(head);

  const activeParts = defaultCoverParts();
  const activePromptPreview = ent.customContentPrompt || ent.contentPrompt || activeParts.contentPrompt;
  const promptNote = el("p", "aicv-prompt-preview", `提示词：${activePromptPreview}`);
  promptNote.title = ent.customStylePrompt
    ? `${ent.customStylePrompt}\n${activePromptPreview}`
    : activeParts.combined;
  box.appendChild(promptNote);

  const strip = el("div", "aicv-strip");

  // 第一块永远是「AI 推荐」触发/加载位
  const trigger = el("button", "aicv-trigger");
  trigger.type = "button";
  trigger.disabled = ent.loading;
  if (ent.loading) {
    trigger.classList.add("is-loading");
    const sp = el("span", "aicv-spinner");
    sp.setAttribute("aria-hidden", "true");
    trigger.append(sp, el("span", "aicv-trigger-txt", "生成中…"));
  } else {
    trigger.append(iconEl("sparkles", 18), el("span", "aicv-trigger-txt", "AI 推荐"));
  }
  trigger.addEventListener("click", () => runAiCoverGenerate());
  strip.appendChild(trigger);

  // 生成结果紧接放在第 2 槽及后续位置（含横图 4:3 + 纵图 3:4 切换）
  ent.cards.forEach((card) => {
    const side = card[card.activeRatio] || card.landscape || card.portrait;
    if (!side) return;
    const cEl = el("div", "aicv-card");
    if (ent.activeCardId === card.id) cEl.dataset.active = "true";

    const imgBtn = el("button", "aicv-card-img");
    imgBtn.type = "button";
    imgBtn.style.backgroundImage = `url(${side.url})`;
    imgBtn.title = `应用这张 AI 封面（${side.ratio}）`;
    imgBtn.addEventListener("click", () => applyAiCoverCard(card));
    cEl.appendChild(imgBtn);

    const ratioBar = el("div", "aicv-ratios");
    [
      ["landscape", "横 4:3"],
      ["portrait", "纵 3:4"],
    ].forEach(([rKey, rLbl]) => {
      const rBtn = el("button", "aicv-ratio-btn", rLbl);
      rBtn.type = "button";
      rBtn.setAttribute("aria-pressed", String(card.activeRatio === rKey));
      rBtn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        card.activeRatio = rKey;
        renderCoverBar();
      });
      ratioBar.appendChild(rBtn);
    });
    cEl.appendChild(ratioBar);
    strip.appendChild(cEl);
  });

  box.appendChild(strip);
  expandWrap.append(leftCol, box);
  bar.appendChild(expandWrap);
}

/* ---------------- 开关与初始化 ---------------- */

export function openCover() {
  ui.els.mask.hidden = false;
  ui.els.panel.hidden = false;
  if (ui.level === "overview") renderOverview();
  else renderEditor();
  ui.els.close.focus();
}

export function closeCover() {
  ui.els.mask.hidden = true;
  ui.els.panel.hidden = true;
  renderCoverBar();
  if (ui.onChange) ui.onChange();
}

function markChanged() {
  if (ui.onChange) ui.onChange();
}

/** 换项目时清空：封面是稿件级的，不能带到下一份素材里 */
export function resetCover() {
  state.cover = {};
  cropRefs.clear();
  ui.level = "overview";
  coverBarExpanded = false;
  renderCoverBar();
}

export function initCover(opts) {
  ui.els = opts;
  ui.onChange = opts.onChange || null;
  ui.els.close.addEventListener("click", closeCover);
  ui.els.mask.addEventListener("click", closeCover);
  ui.els.back.addEventListener("click", backToOverview);
  ui.els.reset.addEventListener("click", () => {
    const kind = ui.kind;
    const slot = slotOf(kind);
    COVER_KINDS[kind].frames.forEach((spec) => {
      slot.frames[spec.id] = defaultFrame(masterRatio(slot.imageId), spec.ratio);
    });
    renderEditor();
    markChanged();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    const aiM = document.getElementById("aiPromptModal");
    if (aiM && !aiM.hidden) {
      closeAiPromptModal();
      return;
    }
    if (!ui.els.panel.hidden) {
      if (closePicker) closePicker();
      else closeCover();
    }
  });

  const aiMask = document.getElementById("aiPromptMask");
  const aiClose = document.getElementById("aiPromptClose");
  const aiCancel = document.getElementById("aiPromptCancel");
  const aiSave = document.getElementById("aiPromptSave");
  const aiGen = document.getElementById("aiPromptGenerate");
  const aiStyleIn = document.getElementById("aiStylePromptInput");
  const aiContentIn = document.getElementById("aiContentPromptInput");
  if (aiMask) aiMask.addEventListener("click", closeAiPromptModal);
  if (aiClose) aiClose.addEventListener("click", closeAiPromptModal);
  if (aiCancel) aiCancel.addEventListener("click", closeAiPromptModal);
  if (aiSave) {
    aiSave.addEventListener("click", () => {
      const ent = aiEntry();
      if (aiStyleIn) ent.customStylePrompt = aiStyleIn.value.trim();
      if (aiContentIn) ent.customContentPrompt = aiContentIn.value.trim();
      closeAiPromptModal();
    });
  }
  if (aiGen) {
    aiGen.addEventListener("click", () => {
      const styleVal = aiStyleIn ? aiStyleIn.value.trim() : "";
      const contentVal = aiContentIn ? aiContentIn.value.trim() : "";
      closeAiPromptModal();
      runAiCoverGenerate({ customStylePrompt: styleVal, customContentPrompt: contentVal });
    });
  }

  renderCoverBar();
}

/** 供外部读取：图文预览要用封面槽里的图，而不是猜第一张 */
export function coverImageFor(kind) {
  const slot = slotOf(kind);
  if (!slot.imageId) return null;
  return { imageId: slot.imageId, url: imageUrl(state.projectId, slot.imageId) };
}

/* ---------------- 压字对比度：亮图上压白字会看不见，必须说出来 ---------------- */

const lumaCache = new Map();
let contrastEl = null;
let contrastToken = 0;

/** 取压字所在横带的平均亮度（0-1）。只采样左侧 80%：右侧留给平台互动栏 */
function sampleBand(im, f, pos) {
  const W = 64;
  const H = 64;
  const c = document.createElement("canvas");
  c.width = W;
  c.height = H;
  const g = c.getContext("2d", { willReadFrequently: true });
  g.drawImage(
    im,
    f.x * im.naturalWidth,
    f.y * im.naturalHeight,
    f.w * im.naturalWidth,
    f.h * im.naturalHeight,
    0, 0, W, H
  );
  const band = pos === "top" ? [0.04, 0.24] : pos === "middle" ? [0.38, 0.62] : [0.56, 0.76];
  const y0 = Math.floor(band[0] * H);
  const y1 = Math.max(y0 + 1, Math.floor(band[1] * H));
  const d = g.getImageData(0, y0, Math.floor(W * 0.8), y1 - y0).data;
  let sum = 0;
  let n = 0;
  for (let i = 0; i < d.length; i += 4) {
    sum += (0.2126 * d[i] + 0.7152 * d[i + 1] + 0.0722 * d[i + 2]) / 255;
    n++;
  }
  return n ? sum / n : 0;
}

function paintContrast(luma) {
  if (!contrastEl) return;
  contrastEl.hidden = luma < 0.62;
  contrastEl.textContent = "这一块偏亮，白字会看不清。把压字挪到暗处，或换一张图。";
}

function refreshContrast() {
  if (!contrastEl) return;
  const slot = slotOf("visual");
  if (!slot.imageId || !slot.text) {
    contrastEl.hidden = true;
    return;
  }
  const f = frameOf("visual", "tall", slot.imageId);
  const pos = slot.textPos || "bottom";
  const key = [slot.imageId, f.x.toFixed(3), f.y.toFixed(3), f.w.toFixed(3), f.h.toFixed(3), pos].join("|");
  if (lumaCache.has(key)) {
    paintContrast(lumaCache.get(key));
    return;
  }
  const token = ++contrastToken;
  const im = new Image();
  im.crossOrigin = "anonymous";
  im.onload = () => {
    if (token !== contrastToken) return;
    const luma = sampleBand(im, f, pos);
    lumaCache.set(key, luma);
    paintContrast(luma);
  };
  im.onerror = () => {
    if (token === contrastToken) contrastEl.hidden = true;
  };
  im.src = imageUrl(state.projectId, slot.imageId);
}
