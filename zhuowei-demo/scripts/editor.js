/* ============================================================
   审稿编辑器
   ------------------------------------------------------------
   · 有限制的自由编辑：界面不露 Markdown 语法，也无常驻工具栏
     - 选中文字 → 浮出格式条（加粗 / 斜体 / 链接 / 清除格式）
     - 块左侧手柄 → 块类型菜单
     - 行首快捷输入：# 标题、- 列表、> 引用、1. 有序列表
   · 底层统一同步为 blocks[]（text 存 Markdown 行内，html 存内联标签）
   · 机器生成的段落保留「出处」；人工新建或转换过类型的段落不显示
   · 保存四态：未改动 / 有改动 / 保存中 / 保存失败（可重试）
   ============================================================ */

import { BLOCKS, blockLabel, splitListItems, newBlock } from "./blocks.js";
import { domToInline, markdownToFragment, plainToFragment } from "./inline.js";
import { state } from "./state.js";
import { api, imageUrl, fileToBase64, resolveApiUrl } from "./api.js";

let draft = null; // 当前渠道草稿的工作副本（payload）
let projectId = null;
let activeBi = -1;
let history = [];
let histIdx = -1;
let histTimer = null;
let saveTimer = null;
let dirty = false;
let chain = Promise.resolve();
let pendingInsertBi = -1;
let pendingReplaceBi = -1;
let pendingLinkRange = null;
let pendingBlockBi = -1;
let pendingSrcBi = -1;
let pendingActBi = -1;
let dragBi = -1;

const els = {};
const hooks = {
  toast: () => {},
  setSaveState: () => {},
  onSaved: () => {},
};

const $ = (sel, root = document) => root.querySelector(sel);

/* ---------------- 初始化 ---------------- */

let titlePool = [];
let titleRollIdx = 0;
let gapBtn = null;
let gapAfterBi = -1;
let lastGapBlk = null;
let moveRafId = 0;
let pendingMoveEvent = null;
let flashTimer = null;

function cloneDeep(obj) {
  return typeof structuredClone === "function" ? structuredClone(obj) : JSON.parse(JSON.stringify(obj));
}

export function initEditor({ sheetEl, selBar, blockPop, insertPop, actPop, srcPop, linkPop, libImgPop, imgFile, undoBtn, redoBtn, toast, setSaveState, onSaved }) {
  els.sheet = sheetEl;
  els.selBar = selBar;
  els.blockPop = blockPop;
  els.insertPop = insertPop;
  els.actPop = actPop;
  els.srcPop = srcPop;
  els.linkPop = linkPop;
  els.libImgPop = libImgPop;
  els.imgFile = imgFile;
  els.undoBtn = undoBtn;
  els.redoBtn = redoBtn;
  hooks.toast = toast;
  hooks.setSaveState = setSaveState;
  hooks.onSaved = onSaved;

  els.sheet.addEventListener("input", onInput);
  els.sheet.addEventListener("keydown", onKeydown);
  els.sheet.addEventListener("focusin", onFocusIn);
  els.sheet.addEventListener("paste", onPaste);
  els.sheet.addEventListener("click", onSheetClick);
  els.sheet.addEventListener("mousedown", (e) => {
    if (!e.target.closest(".blk")) setActive(-1);
  });

  els.sheet.addEventListener("mousemove", onSheetMouseMove);
  els.sheet.addEventListener("mouseleave", hideGapPlus);

  // 拖动排序：只有手柄可拖，避免选中文字时误触发
  els.sheet.addEventListener("dragstart", onDragStart);
  els.sheet.addEventListener("dragover", onDragOver);
  els.sheet.addEventListener("drop", onDrop);
  els.sheet.addEventListener("dragend", onDragEnd);

  // 格式条与块菜单都不抢焦点，否则选区会丢
  els.selBar.addEventListener("mousedown", (e) => {
    if (e.target.closest(".selbar-btn")) e.preventDefault();
  });
  els.selBar.addEventListener("click", onSelBarClick);

  els.blockPop.addEventListener("click", onBlockPick);
  els.insertPop.addEventListener("click", onInsertPick);
  els.actPop.addEventListener("click", onActPick);
  els.linkPop.querySelector("#linkOk").addEventListener("click", onLinkOk);
  els.linkPop.querySelector("#linkCancel").addEventListener("click", () => {
    els.linkPop.hidden = true;
    pendingLinkRange = null;
  });
  els.imgFile.addEventListener("change", onImagePicked);

  els.undoBtn.addEventListener("click", () => undo());
  els.redoBtn.addEventListener("click", () => redo());

  document.addEventListener("selectionchange", onSelectionChange);

  document.addEventListener("click", (e) => {
    const pops = [
      [els.insertPop, "#insertPop"],
      [els.blockPop, "#blockPop"],
      [els.actPop, "#actPop"],
      [els.srcPop, "#srcPop"],
      [els.linkPop, "#linkPop"],
      [els.libImgPop, "#libImgPop"],
    ];
    const inside = e.target.closest(".blk-handle, .blk-gap-plus, .blk-srcmark, [data-cmd=link]");
    pops.forEach(([pop, sel]) => {
      if (pop && !pop.hidden && !inside && !e.target.closest(sel)) pop.hidden = true;
    });
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      els.insertPop.hidden = true;
      els.blockPop.hidden = true;
      els.actPop.hidden = true;
      els.srcPop.hidden = true;
      els.linkPop.hidden = true;
      if (els.libImgPop) els.libImgPop.hidden = true;
      hideSelBar();
    }
  });
}

export function setDraft(pid, payload) {
  projectId = pid;
  draft = cloneDeep(payload);
  draft.blocks = draft.blocks || [];
  const rawAlts = [draft.title || "", ...(draft.alternative_titles || [])].map((x) => String(x || "").trim()).filter(Boolean);
  titlePool = [...new Set(rawAlts)].slice(0, 3);
  titleRollIdx = 0;
  activeBi = -1;
  history = [];
  histIdx = -1;
  clearTimeout(histTimer);
  clearTimeout(saveTimer);
  dirty = false;
  pushHistory();
  render();
  hooks.setSaveState("clean");
}

export function getDraft() {
  return draft;
}

export function isDirty() {
  return dirty;
}

/* ---------------- 渲染 ---------------- */

function render() {
  lastGapBlk = null;
  if (moveRafId) {
    cancelAnimationFrame(moveRafId);
    moveRafId = 0;
  }
  const s = els.sheet;
  s.textContent = "";
  s.appendChild(buildHead());
  const body = document.createElement("div");
  body.className = "sheet-body";
  if (!draft.blocks.length) {
    const empty = document.createElement("p");
    empty.className = "skeleton";
    empty.textContent = "这份草稿还没有内容块。悬停左侧间隙点击「＋」或行首按 / 插入。";
    body.appendChild(empty);
  }
  draft.blocks.forEach((b, i) => body.appendChild(buildBlock(b, i)));

  gapBtn = document.createElement("button");
  gapBtn.type = "button";
  gapBtn.className = "blk-gap-plus";
  gapBtn.textContent = "+";
  gapBtn.title = "在此处插入内容块或图片";
  gapBtn.setAttribute("aria-label", "在此处插入内容块或图片");
  gapBtn.hidden = true;
  gapBtn.addEventListener("click", (ev) => {
    ev.stopPropagation();
    openInsertPop(gapBtn, gapAfterBi);
  });
  body.appendChild(gapBtn);

  s.appendChild(body);
  updateEyebrow();
  updateHistoryButtons();
}

function hideGapPlus() {
  if (gapBtn) gapBtn.hidden = true;
  if (lastGapBlk) {
    delete lastGapBlk.dataset.gapHover;
    lastGapBlk = null;
  }
}

function onSheetMouseMove(e) {
  pendingMoveEvent = { target: e.target, clientY: e.clientY };
  if (moveRafId) return;
  moveRafId = requestAnimationFrame(() => {
    moveRafId = 0;
    const ev = pendingMoveEvent;
    if (!ev) return;
    const body = $(".sheet-body", els.sheet);
    if (!body || !gapBtn || dragBi >= 0) return;
    if (ev.target?.closest?.(".blk-gap-plus")) return;
    const blk = ev.target?.closest?.(".blk");
    if (!blk) {
      hideGapPlus();
      return;
    }
    const rect = blk.getBoundingClientRect();
    if (!rect.height) return;
    const ratio = (ev.clientY - rect.top) / rect.height;
    const bi = Number(blk.dataset.bi);
    if (lastGapBlk && lastGapBlk !== blk) {
      delete lastGapBlk.dataset.gapHover;
      lastGapBlk = null;
    }

    // 鼠标移到当前块下方 1/4（>= 3/4 处）或上方 1/4（<= 1/4 处），左缘变成 ＋ 插入入口
    if (ratio >= 0.75 || ratio <= 0.25) {
      const bodyRect = body.getBoundingClientRect();
      gapAfterBi = ratio >= 0.75 ? bi : bi - 1;
      const edgeY = ratio >= 0.75 ? rect.bottom - bodyRect.top + 8 : rect.top - bodyRect.top - 10;
      gapBtn.style.top = `${Math.round(edgeY - 12)}px`;
      gapBtn.hidden = false;
      blk.dataset.gapHover = "true";
      lastGapBlk = blk;
    } else {
      gapBtn.hidden = true;
      if (lastGapBlk) {
        delete lastGapBlk.dataset.gapHover;
        lastGapBlk = null;
      }
    }
  });
}

function buildHead() {
  const head = document.createElement("div");
  head.className = "sheet-head";

  const eyebrow = document.createElement("p");
  eyebrow.className = "sheet-eyebrow";
  eyebrow.id = "eyebrow";
  head.appendChild(eyebrow);

  const titleRow = document.createElement("div");
  titleRow.className = "sheet-title-row";

  const h1 = document.createElement("h1");
  h1.className = "sheet-title";
  h1.contentEditable = "true";
  h1.dataset.field = "title";
  h1.setAttribute("role", "textbox");
  h1.setAttribute("aria-label", "标题");
  h1.textContent = draft.title || "";
  titleRow.appendChild(h1);

  if (titlePool.length > 1) {
    const rollBtn = document.createElement("button");
    rollBtn.type = "button";
    rollBtn.className = "title-roll-btn";
    rollBtn.title = "换一个标题建议（最多 3 个）";
    rollBtn.setAttribute("aria-label", "换一个标题建议");
    const idxNow = titlePool.indexOf((draft.title || "").trim());
    const showNum = idxNow >= 0 ? idxNow + 1 : 1;
    rollBtn.innerHTML = `<span aria-hidden="true">↻</span><span class="num">${showNum}/${titlePool.length}</span>`;
    rollBtn.addEventListener("click", () => {
      if (!titlePool.length) return;
      titleRollIdx = (Math.max(0, titlePool.indexOf((draft.title || "").trim())) + 1) % titlePool.length;
      draft.title = titlePool[titleRollIdx];
      h1.textContent = draft.title;
      rollBtn.innerHTML = `<span aria-hidden="true">↻</span><span class="num">${titleRollIdx + 1}/${titlePool.length}</span>`;
      afterEdit();
      hooks.toast(`已切换标题建议 ${titleRollIdx + 1}/${titlePool.length}`);
    });
    titleRow.appendChild(rollBtn);
  }
  head.appendChild(titleRow);

  const sum = document.createElement("p");
  sum.className = "sheet-summary";
  sum.contentEditable = "true";
  sum.dataset.field = "summary";
  sum.setAttribute("role", "textbox");
  sum.setAttribute("aria-label", "导读摘要");
  sum.textContent = draft.summary || "";
  head.appendChild(sum);

  if ((draft.hashtags || []).length) {
    const tags = document.createElement("div");
    tags.className = "sheet-tags";
    tags.textContent = draft.hashtags.map((t) => `#${String(t).replace(/^#/, "")}`).join("  ");
    head.appendChild(tags);
  }
  return head;
}

function buildBlock(b, i) {
  const def = BLOCKS[b.block_type] || BLOCKS.paragraph;
  const wrap = document.createElement("div");
  wrap.className = "blk";
  wrap.dataset.bi = String(i);
  wrap.dataset.type = b.block_type;

  const isText = !!def.editable;
  const srcIds = b.source_paragraph_ids || [];
  const hasSrc = srcIds.length > 0;
  wrap.dataset.human = String(isText && !hasSrc);

  // 块级只有一个入口：手柄。
  //   文本块点开 → 改类型；图片/表格等点开 → 操作菜单；按住 → 拖动排序。
  // 增删改全部走键盘（回车新建、退格删除、/ 插入），不再给每一块挂一排按钮。
  const handle = document.createElement("button");
  handle.type = "button";
  handle.className = "blk-handle";
  handle.dataset.act = isText ? "kind" : "act";
  handle.draggable = true;
  handle.title = isText ? "改类型 · 按住拖动排序" : "操作 · 按住拖动排序";
  handle.setAttribute(
    "aria-label",
    "这一块是" + blockLabel(b.block_type) + "，" + (isText ? "点开可改成别的，" : "点开可操作，") + "按住可拖动排序"
  );
  const grip = document.createElement("span");
  grip.setAttribute("aria-hidden", "true");
  grip.textContent = "⋮⋮";
  handle.appendChild(grip);
  wrap.appendChild(handle);

  const body = document.createElement("div");
  body.className = "blk-body";

  if (isText) {
    body.appendChild(buildEditable(b, def));
  } else if (b.block_type === "divider") {
    const hr = document.createElement("hr");
    hr.className = "blk-divider";
    body.appendChild(hr);
  } else if (b.block_type === "image") {
    body.appendChild(buildImage(b));
  } else if (b.block_type === "table") {
    body.appendChild(buildTable(b));
  } else if (b.block_type === "video") {
    body.appendChild(buildVideo(b));
  }
  wrap.appendChild(body);

  // 出处做成脚注式小徽章：挂在右缘，不进正文、不占行高、不撑开版面
  if (hasSrc) {
    const mark = document.createElement("button");
    mark.type = "button";
    mark.className = "blk-srcmark";
    mark.dataset.act = "src";
    mark.textContent = String(srcIds.length);
    mark.title = "母稿出处（" + srcIds.length + " 段）";
    mark.setAttribute("aria-label", "查看这段的母稿出处，共 " + srcIds.length + " 段");
    wrap.appendChild(mark);
  }

  return wrap;
}

function buildEditable(b, def) {
  let el;
  if (def.isList) {
    el = document.createElement(b.block_type === "ordered_list" ? "ol" : "ul");
    const items = splitListItems(b.text);
    if (!items.length) items.push("");
    items.forEach((t) => {
      const li = document.createElement("li");
      li.textContent = t;
      el.appendChild(li);
    });
  } else {
    el = document.createElement("div");
    el.appendChild(markdownToFragment(b.text));
  }
  el.className = "blk-edit";
  el.contentEditable = "true";
  el.dataset.placeholder = def.placeholder || "";
  el.setAttribute("role", "textbox");
  el.setAttribute("aria-multiline", def.multiline ? "true" : "false");
  el.setAttribute("aria-label", blockLabel(b.block_type));
  return el;
}

function buildImage(b) {
  const fig = document.createElement("figure");
  fig.className = "blk-figure";
  const img = document.createElement("img");
  img.src = imageUrl(projectId, b.image_id);
  img.alt = b.caption || "配图";
  img.loading = "lazy";
  fig.appendChild(img);

  // 图注是完整长句，<input> 单行会把后半句裁掉（scrollWidth > clientWidth），
  // 所以用可换行的 contenteditable，和正文块保持同一套编辑手感。
  const cap = document.createElement("div");
  cap.className = "blk-caption";
  cap.contentEditable = "true";
  cap.textContent = b.caption || "";
  cap.dataset.placeholder = "图注";
  cap.setAttribute("role", "textbox");
  cap.setAttribute("aria-label", "图注");
  cap.dataset.field = "caption";
  fig.appendChild(cap);
  return fig;
}

function buildTable(b) {
  const tables = collectTables();
  const t = tables.find((x) => x.table_id === b.table_id);
  const wrap = document.createElement("div");
  wrap.className = "blk-tablewrap";
  if (!t) {
    const p = document.createElement("p");
    p.className = "skeleton";
    p.textContent = `表格数据未随草稿保存（table_id=${b.table_id || "空"}）`;
    wrap.appendChild(p);
    return wrap;
  }
  const table = document.createElement("table");
  table.className = "blk-table";
  if ((t.headers || []).length) {
    const thead = document.createElement("thead");
    const tr = document.createElement("tr");
    t.headers.forEach((h) => {
      const th = document.createElement("th");
      th.textContent = h;
      tr.appendChild(th);
    });
    thead.appendChild(tr);
    table.appendChild(thead);
  }
  const tbody = document.createElement("tbody");
  (t.rows || []).forEach((row) => {
    const tr = document.createElement("tr");
    row.forEach((cell) => {
      const td = document.createElement("td");
      td.textContent = cell;
      tr.appendChild(td);
    });
    tbody.appendChild(tr);
  });
  table.appendChild(tbody);
  wrap.appendChild(table);
  return wrap;
}

function buildVideo(b) {
  const meta = b.meta || {};
  const localUrl = resolveApiUrl(String(meta.local_url || "").trim());
  const srcUrl = String(meta.source_url || "").trim();
  const poster = resolveApiUrl(String(meta.poster_local_url || meta.poster_src || "").trim());
  const playUrl = localUrl || (/\.mp4(\?|$)/i.test(srcUrl) ? srcUrl : "");

  const box = document.createElement("div");
  box.className = "blk-video";

  const head = document.createElement("div");
  head.className = "blk-video-head";
  const tag = document.createElement("span");
  tag.className = "blk-video-tag";
  tag.textContent = localUrl ? "本地视频" : "内嵌视频";
  const title = document.createElement("span");
  title.className = "blk-video-title";
  title.textContent = b.caption || b.text || "视频";
  head.append(tag, title);
  box.appendChild(head);

  if (playUrl) {
    const vid = document.createElement("video");
    vid.className = "blk-video-player";
    vid.controls = true;
    vid.preload = "metadata";
    vid.playsInline = true;
    if (poster) vid.poster = poster;
    const srcEl = document.createElement("source");
    srcEl.src = playUrl;
    srcEl.type = "video/mp4";
    vid.appendChild(srcEl);
    box.appendChild(vid);
  } else {
    const url = document.createElement("span");
    url.className = "blk-video-url";
    url.textContent = srcUrl || "原链接未记录";
    box.appendChild(url);
  }
  return box;
}

function collectTables() {
  const out = [];
  const b = state.bundle;
  if (!b) return out;
  (b.project?.tables || []).forEach((t) => out.push(t));
  (b.canonical?.payload?.tables || []).forEach((t) => out.push(t));
  return out;
}

function fillSource(panel, b) {
  panel.textContent = "";
  const title = document.createElement("p");
  title.className = "blk-src-title";
  title.textContent = "母稿出处";
  panel.appendChild(title);

  const ids = b.source_paragraph_ids || [];
  const paras = state.bundle?.canonical?.payload?.paragraphs || [];
  const facts = state.bundle?.canonical?.payload?.fact_atoms || [];

  const list = document.createElement("div");
  list.className = "blk-src-list";
  let hit = 0;
  ids.forEach((pid) => {
    const p = paras.find((x) => x.paragraph_id === pid);
    if (!p) return;
    hit++;
    const item = document.createElement("p");
    item.className = "blk-src-item";
    item.textContent = p.text;
    list.appendChild(item);
  });
  if (!hit) {
    const item = document.createElement("p");
    item.className = "blk-src-item";
    item.textContent = "母稿中未找到对应段落（可能是导入或人工改写过的内容）。";
    list.appendChild(item);
  }
  panel.appendChild(list);

  const rel = facts.filter((f) => ids.includes(f.source_paragraph_id));
  if (rel.length) {
    const factsBox = document.createElement("div");
    factsBox.className = "blk-src-facts";
    rel.forEach((f) => {
      const chip = document.createElement("span");
      chip.className = "tag";
      chip.textContent = f.statement;
      chip.title = `类别：${f.category}`;
      factsBox.appendChild(chip);
    });
    panel.appendChild(factsBox);
  }
}

/* ---------------- 同步：DOM → 模型 ---------------- */

function onInput(e) {
  const t = e.target;
  if (t.dataset.field === "title") {
    draft.title = t.textContent || "";
    afterEdit();
    return;
  }
  if (t.dataset.field === "summary") {
    draft.summary = t.textContent || "";
    afterEdit();
    return;
  }
  if (t.dataset.field === "caption") {
    const bi = Number(t.closest(".blk").dataset.bi);
    draft.blocks[bi].caption = t.textContent || "";
    afterEdit();
    return;
  }
  const blk = t.closest(".blk");
  if (!blk || !t.classList.contains("blk-edit")) return;
  syncBlock(blk);
  afterEdit();
}

function syncBlock(blk) {
  const bi = Number(blk.dataset.bi);
  const b = draft.blocks[bi];
  if (!b) return;
  const def = BLOCKS[b.block_type] || {};
  const el = $(".blk-edit", blk);
  if (!el) return;

  if (def.isList) {
    const items = [...el.querySelectorAll("li")].map((li) => (li.textContent || "").trim());
    b.text = items.join("\n");
    b.html = null;
    return;
  }
  const { text, html } = domToInline(el);
  b.text = def.multiline ? text : text.replace(/\n+/g, " ").trim();
  b.html = html || null;
}

function afterEdit() {
  dirty = true;
  hooks.setSaveState("dirty");
  updateEyebrow();
  scheduleHistory();
  scheduleSave();
}

/* ---------------- 块结构操作（增量 DOM 更新，避免整页重绘与图片闪烁） ---------------- */

function getSheetBlocks(body) {
  return [...body.children].filter((el) => el.classList?.contains("blk"));
}

function reindexSheetBlocks(body) {
  let idx = 0;
  for (const child of body.children) {
    if (child.classList?.contains("blk")) {
      child.dataset.bi = String(idx++);
    }
  }
}

function syncEmptyHint(body) {
  const existing = body.querySelector(".skeleton");
  if (!draft.blocks.length) {
    if (!existing) {
      const empty = document.createElement("p");
      empty.className = "skeleton";
      empty.textContent = "这份草稿还没有内容块。悬停左侧间隙点击「＋」或行首按 / 插入。";
      body.insertBefore(empty, gapBtn || null);
    }
  } else if (existing) {
    existing.remove();
  }
}

function finishStructuralEdit(focusBi) {
  pushHistory();
  updateEyebrow();
  if (focusBi >= 0 && draft.blocks[focusBi]) {
    setActive(focusBi);
    focusBlockEnd(focusBi);
  } else {
    setActive(-1);
  }
  dirty = true;
  hooks.setSaveState("dirty");
  scheduleSave();
}

function convertBlock(bi, kind) {
  const b = draft?.blocks[bi];
  if (!b || b.block_type === kind) return;
  b.block_type = kind;
  // 人工转换过类型 → 不再显示出处
  b.source_paragraph_ids = [];
  const body = $(".sheet-body", els.sheet);
  const blkEls = body ? getSheetBlocks(body) : [];
  if (body && blkEls[bi]) {
    blkEls[bi].replaceWith(buildBlock(b, bi));
    finishStructuralEdit(bi);
  } else {
    commit("转换为" + blockLabel(kind), bi);
  }
}

function moveBlock(bi, delta) {
  const j = bi + delta;
  if (j < 0 || j >= draft.blocks.length) return;
  const [b] = draft.blocks.splice(bi, 1);
  draft.blocks.splice(j, 0, b);
  const body = $(".sheet-body", els.sheet);
  const blkEls = body ? getSheetBlocks(body) : [];
  if (body && blkEls[bi]) {
    const movedEl = blkEls[bi];
    const remaining = blkEls.filter((_, idx) => idx !== bi);
    const refNode = remaining[j] || gapBtn || null;
    body.insertBefore(movedEl, refNode);
    reindexSheetBlocks(body);
    finishStructuralEdit(j);
  } else {
    commit(delta < 0 ? "上移" : "下移", j);
  }
}

function deleteBlock(bi) {
  if (!draft.blocks.length) return;
  draft.blocks.splice(bi, 1);
  const nextFocus = Math.min(bi, draft.blocks.length - 1);
  const body = $(".sheet-body", els.sheet);
  const blkEls = body ? getSheetBlocks(body) : [];
  if (body && blkEls[bi]) {
    if (lastGapBlk === blkEls[bi]) lastGapBlk = null;
    blkEls[bi].remove();
    reindexSheetBlocks(body);
    syncEmptyHint(body);
    finishStructuralEdit(nextFocus);
  } else {
    commit("删除块", nextFocus);
  }
}

function insertBlock(bi, kind) {
  const b = newBlock(kind);
  const insertAt = Math.max(0, Math.min(bi + 1, draft.blocks.length));
  draft.blocks.splice(insertAt, 0, b);
  const body = $(".sheet-body", els.sheet);
  if (body) {
    const blkEls = getSheetBlocks(body);
    const refNode = blkEls[insertAt] || gapBtn || null;
    body.insertBefore(buildBlock(b, insertAt), refNode);
    reindexSheetBlocks(body);
    syncEmptyHint(body);
    finishStructuralEdit(insertAt);
  } else {
    commit("插入" + blockLabel(kind), insertAt);
  }
}

function commit(label, focusBi) {
  pushHistory();
  render();
  if (focusBi >= 0 && draft.blocks[focusBi]) {
    setActive(focusBi);
    focusBlockEnd(focusBi);
  } else {
    setActive(-1);
  }
  dirty = true;
  hooks.setSaveState("dirty");
  scheduleSave();
}

function focusBlockEnd(bi) {
  const blk = [...els.sheet.querySelectorAll(".blk")].find((el) => Number(el.dataset.bi) === bi);
  if (!blk) return;
  const target = $(".blk-edit", blk) || $(".blk-caption", blk);
  if (!target) return;
  target.focus();
  const r = document.createRange();
  r.selectNodeContents(target);
  r.collapse(false);
  const sel = getSelection();
  sel.removeAllRanges();
  sel.addRange(r);
}

/* ---------------- 拖动排序 ---------------- */

function onDragStart(e) {
  const h = e.target.closest(".blk-handle");
  if (!h) return;
  const blk = h.closest(".blk");
  dragBi = Number(blk.dataset.bi);
  e.dataTransfer.effectAllowed = "move";
  e.dataTransfer.setData("text/plain", String(dragBi));
  blk.dataset.dragging = "true";
}

function onDragOver(e) {
  if (dragBi < 0) return;
  const blk = e.target.closest(".blk");
  if (!blk) return;
  e.preventDefault();
  e.dataTransfer.dropEffect = "move";
  const over = Number(blk.dataset.bi);
  els.sheet.querySelectorAll(".blk").forEach((el) => delete el.dataset.drop);
  if (over !== dragBi) blk.dataset.drop = "true";
}

function onDrop(e) {
  if (dragBi < 0) return;
  const blk = e.target.closest(".blk");
  if (!blk) return;
  e.preventDefault();
  const to = Number(blk.dataset.bi);
  const from = dragBi;
  dragBi = -1;
  if (to === from) return;
  const [moved] = draft.blocks.splice(from, 1);
  draft.blocks.splice(to, 0, moved);
  const body = $(".sheet-body", els.sheet);
  const blkEls = body ? getSheetBlocks(body) : [];
  if (body && blkEls[from]) {
    const movedEl = blkEls[from];
    delete movedEl.dataset.dragging;
    blkEls.forEach((el) => delete el.dataset.drop);
    const remaining = blkEls.filter((_, idx) => idx !== from);
    body.insertBefore(movedEl, remaining[to] || gapBtn || null);
    reindexSheetBlocks(body);
    finishStructuralEdit(to);
  } else {
    commit("移动块", to);
  }
}

function onDragEnd() {
  dragBi = -1;
  els.sheet.querySelectorAll(".blk").forEach((el) => {
    delete el.dataset.dragging;
    delete el.dataset.drop;
  });
}

/* ---------------- 焦点 ---------------- */

function onFocusIn(e) {
  const blk = e.target.closest?.(".blk");
  if (!blk) return;
  setActive(Number(blk.dataset.bi));
}

function setActive(bi) {
  activeBi = bi;
  els.sheet.querySelectorAll(".blk").forEach((el) => {
    el.dataset.active = String(Number(el.dataset.bi) === bi);
  });
}

/* ---------------- 选中文字 → 浮出格式条 ---------------- */

function onSelectionChange() {
  const sel = getSelection();
  if (!sel || !sel.rangeCount || sel.isCollapsed) return hideSelBar();
  const range = sel.getRangeAt(0);
  const blk = els.sheet.contains(range.commonAncestorContainer)
    ? (range.commonAncestorContainer.nodeType === Node.TEXT_NODE
        ? range.commonAncestorContainer.parentElement
        : range.commonAncestorContainer
      ).closest?.(".blk")
    : null;
  const el = blk ? $(".blk-edit", blk) : null;
  if (!el || !el.contains(range.commonAncestorContainer)) return hideSelBar();

  const rect = range.getBoundingClientRect();
  if (!rect.width && !rect.height) return hideSelBar();
  showSelBar(rect);
}

function showSelBar(rect) {
  const bar = els.selBar;
  bar.hidden = false;
  const w = bar.offsetWidth || 220;
  const h = bar.offsetHeight || 48;
  const left = Math.min(window.innerWidth - w - 12, Math.max(12, rect.left + rect.width / 2 - w / 2));
  const top = rect.top - h - 10;
  bar.style.left = `${left}px`;
  bar.style.top = `${top < 8 ? rect.bottom + 10 : top}px`;
}

function hideSelBar() {
  if (els.selBar) els.selBar.hidden = true;
}

function onSelBarClick(e) {
  const btn = e.target.closest(".selbar-btn");
  if (!btn) return;
  const cmd = btn.dataset.cmd;
  if (cmd === "bold") return wrapSelection("b");
  if (cmd === "italic") return wrapSelection("i");
  if (cmd === "clear") return clearFormatting();
  if (cmd === "link") return openLinkPop(btn);
}

function onSheetClick(e) {
  const alt = e.target.closest(".alt-chip");
  if (alt) {
    draft.title = alt.dataset.alt;
    const h1 = $("[data-field=title]", els.sheet);
    if (h1) h1.textContent = draft.title;
    afterEdit();
    hooks.toast("已替换标题");
    return;
  }

  const btn = e.target.closest(".blk-handle, .blk-srcmark");
  if (!btn) return;
  const blk = btn.closest(".blk");
  const bi = Number(blk.dataset.bi);
  const act = btn.dataset.act;

  if (act === "src") return openSrcPop(btn, bi);
  if (act === "kind") return openBlockPop(btn, bi);
  if (act === "act") return openActPop(btn, bi);
}

/** 出处浮层：挂在徽章旁边，不推开正文 */
function openSrcPop(anchor, bi) {
  pendingSrcBi = bi;
  fillSource(els.srcPop, draft.blocks[bi]);
  placePop(els.srcPop, anchor, "right");
}

/** 非文本块（图片/表格/视频/分割线）没有键盘路径，操作收进手柄菜单 */
function openActPop(anchor, bi) {
  pendingActBi = bi;
  const b = draft.blocks[bi];
  els.actPop.querySelectorAll("[data-only]").forEach((el) => {
    el.hidden = el.dataset.only !== b.block_type;
  });
  placePop(els.actPop, anchor, "left");
}

function onActPick(e) {
  const item = e.target.closest(".pop-item");
  if (!item) return;
  els.actPop.hidden = true;
  const act = item.dataset.act;
  const bi = pendingActBi;
  if (act === "replace") {
    e.stopPropagation();
    const blk = els.sheet.querySelector(`.blk[data-bi="${bi}"]`);
    openLibImagePicker({ replaceBi: bi, anchor: blk || els.sheet });
    return;
  }
  if (act === "up") return moveBlock(bi, -1);
  if (act === "down") return moveBlock(bi, 1);
  if (act === "del") return deleteBlock(bi);
}

function placePop(pop, anchor, align = "right") {
  pop.hidden = false;
  const r = anchor.getBoundingClientRect();
  const w = pop.offsetWidth || 180;
  const h = pop.offsetHeight || 240;
  let left = align === "right" ? r.left - w + r.width : r.left;
  left = Math.min(window.innerWidth - w - 12, Math.max(12, left));
  const top = Math.min(window.innerHeight - h - 12, Math.max(12, r.bottom + 6));
  pop.style.left = `${left}px`;
  pop.style.top = `${top}px`;
}

function openBlockPop(anchor, bi) {
  pendingBlockBi = bi;
  const b = draft.blocks[bi];
  els.blockPop.querySelectorAll(".pop-item").forEach((it) => {
    it.setAttribute("aria-current", String(it.dataset.kind === b.block_type));
  });
  placePop(els.blockPop, anchor, "left");
}

function onBlockPick(e) {
  const item = e.target.closest(".pop-item");
  if (!item) return;
  els.blockPop.hidden = true;
  convertBlock(pendingBlockBi, item.dataset.kind);
}

function openInsertPop(anchor, bi) {
  pendingInsertBi = bi;
  placePop(els.insertPop, anchor, "right");
}

function onInsertPick(e) {
  const item = e.target.closest(".pop-item");
  if (!item) return;
  els.insertPop.hidden = true;
  const kind = item.dataset.insert;
  if (kind === "image") {
    pendingReplaceBi = -1;
    els.imgFile.value = "";
    els.imgFile.click();
    return;
  }
  if (kind === "pick-image") {
    e.stopPropagation();
    const blk = els.sheet.querySelector(`.blk[data-bi="${Math.max(0, pendingInsertBi)}"]`);
    openLibImagePicker({
      replaceBi: -1,
      anchor: (gapBtn && !gapBtn.hidden ? gapBtn : null) || blk || els.sheet,
    });
    return;
  }
  insertBlock(pendingInsertBi, kind);
}

function openInlineCropModal({ src, filename = "image.png", caption = "", existingImage = null, replaceBi = -1 }) {
  const mask = document.createElement("div");
  mask.className = "cv-pickmask crop-mask";

  const modal = document.createElement("div");
  modal.className = "cv-pick crop-modal";
  modal.setAttribute("role", "dialog");
  modal.setAttribute("aria-modal", "true");
  modal.setAttribute("aria-label", "框选并裁切文章插图");

  const head = document.createElement("div");
  head.className = "cv-pick-head";
  const titleEl = document.createElement("span");
  titleEl.className = "crop-title";
  titleEl.textContent = "框选并裁切插图（拖动框内移动，拖四角缩放）";
  const closeBtn = document.createElement("button");
  closeBtn.type = "button";
  closeBtn.className = "icon-btn";
  closeBtn.textContent = "✕";
  closeBtn.setAttribute("aria-label", "关闭");
  head.append(titleEl, closeBtn);

  const ratiosBar = document.createElement("div");
  ratiosBar.className = "crop-ratios";
  const ratios = [
    { id: "free", label: "自由裁切", val: null },
    { id: "16:9", label: "16:9 横图", val: 16 / 9 },
    { id: "4:3", label: "4:3 横图", val: 4 / 3 },
    { id: "1:1", label: "1:1 方图", val: 1 },
  ];

  const body = document.createElement("div");
  body.className = "crop-body";

  const stageWrap = document.createElement("div");
  stageWrap.className = "crop-stage-wrap";
  const stage = document.createElement("div");
  stage.className = "crop-stage";

  const imgEl = document.createElement("img");
  imgEl.className = "crop-img";
  if (!String(src).startsWith("data:")) imgEl.crossOrigin = "anonymous";
  imgEl.src = src;
  imgEl.alt = filename;
  imgEl.draggable = false;

  const boxEl = document.createElement("div");
  boxEl.className = "crop-box";
  ["nw", "ne", "sw", "se"].forEach((corner) => {
    const h = document.createElement("span");
    h.className = `crop-handle crop-handle--${corner}`;
    h.dataset.corner = corner;
    boxEl.appendChild(h);
  });

  stage.append(imgEl, boxEl);
  stageWrap.appendChild(stage);
  body.append(ratiosBar, stageWrap);

  const foot = document.createElement("div");
  foot.className = "crop-foot";
  const resetBtn = document.createElement("button");
  resetBtn.type = "button";
  resetBtn.className = "btn btn-sm btn-quiet";
  resetBtn.textContent = "重置全图";
  const rightActs = document.createElement("div");
  rightActs.className = "crop-actions";
  const cancelBtn = document.createElement("button");
  cancelBtn.type = "button";
  cancelBtn.className = "btn btn-sm btn-quiet";
  cancelBtn.textContent = "取消";
  const okBtn = document.createElement("button");
  okBtn.type = "button";
  okBtn.className = "btn btn-sm btn-primary";
  okBtn.textContent = "确认裁切并插入";
  rightActs.append(cancelBtn, okBtn);
  foot.append(resetBtn, rightActs);

  modal.append(head, body, foot);
  document.body.append(mask, modal);

  let lockRatio = null;
  let rect = { x: 0, y: 0, w: 1, h: 1 }; // normalized 0..1 relative to stage
  let dragMode = null; // null | "move" | "nw" | "ne" | "sw" | "se"
  let dragStart = null;

  const paintBox = () => {
    boxEl.style.left = `${rect.x * 100}%`;
    boxEl.style.top = `${rect.y * 100}%`;
    boxEl.style.width = `${rect.w * 100}%`;
    boxEl.style.height = `${rect.h * 100}%`;
  };

  const applyAspectRect = (aspect) => {
    lockRatio = aspect;
    if (!aspect) {
      rect = { x: 0, y: 0, w: 1, h: 1 };
    } else {
      const natW = imgEl.naturalWidth || 1200;
      const natH = imgEl.naturalHeight || 900;
      const imgAspect = natW / natH;
      let w = 1;
      let h = imgAspect / aspect;
      if (h > 1) {
        h = 1;
        w = aspect / imgAspect;
      }
      rect = { x: (1 - w) / 2, y: (1 - h) / 2, w, h };
    }
    paintBox();
  };

  ratios.forEach((r) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "btn btn-sm btn-quiet";
    b.textContent = r.label;
    b.setAttribute("aria-pressed", String(r.id === "free"));
    b.addEventListener("click", () => {
      ratiosBar.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      applyAspectRect(r.val);
    });
    ratiosBar.appendChild(b);
  });

  resetBtn.addEventListener("click", () => {
    ratiosBar.querySelectorAll("button").forEach((x, idx) => x.setAttribute("aria-pressed", String(idx === 0)));
    applyAspectRect(null);
  });

  const onPointerMove = (ev) => {
    if (!dragMode || !dragStart) return;
    const sr = stage.getBoundingClientRect();
    if (!sr.width || !sr.height) return;
    const dx = (ev.clientX - dragStart.cx) / sr.width;
    const dy = (ev.clientY - dragStart.cy) / sr.height;
    const minSize = 0.12;
    const o = dragStart.rect;
    let { x, y, w, h } = o;

    if (dragMode === "move") {
      x = Math.min(Math.max(0, o.x + dx), 1 - o.w);
      y = Math.min(Math.max(0, o.y + dy), 1 - o.h);
    } else {
      let left = o.x;
      let right = o.x + o.w;
      let top = o.y;
      let bottom = o.y + o.h;
      if (dragMode.includes("w")) left = Math.min(right - minSize, Math.max(0, o.x + dx));
      if (dragMode.includes("e")) right = Math.max(left + minSize, Math.min(1, o.x + o.w + dx));
      if (dragMode.includes("n")) top = Math.min(bottom - minSize, Math.max(0, o.y + dy));
      if (dragMode.includes("s")) bottom = Math.max(top + minSize, Math.min(1, o.y + o.h + dy));
      w = right - left;
      h = bottom - top;
      if (lockRatio) {
        const natAspect = (imgEl.naturalWidth || 1200) / (imgEl.naturalHeight || 900);
        const nh = (w * natAspect) / lockRatio;
        if (top + nh <= 1) {
          h = Math.max(minSize, nh);
        } else {
          h = 1 - top;
          w = Math.max(minSize, (h * lockRatio) / natAspect);
        }
      }
      x = left;
      y = top;
    }
    rect = { x, y, w, h };
    paintBox();
  };

  const onPointerUp = () => {
    dragMode = null;
    dragStart = null;
    window.removeEventListener("pointermove", onPointerMove);
    window.removeEventListener("pointerup", onPointerUp);
  };

  boxEl.addEventListener("pointerdown", (ev) => {
    ev.preventDefault();
    const corner = ev.target?.dataset?.corner;
    dragMode = corner || "move";
    dragStart = { cx: ev.clientX, cy: ev.clientY, rect: { ...rect } };
    window.addEventListener("pointermove", onPointerMove);
    window.addEventListener("pointerup", onPointerUp);
  });

  const shut = () => {
    onPointerUp();
    document.removeEventListener("keydown", onEsc);
    mask.remove();
    modal.remove();
  };
  const onEsc = (ev) => {
    if (ev.key === "Escape") shut();
  };
  document.addEventListener("keydown", onEsc);
  closeBtn.addEventListener("click", shut);
  cancelBtn.addEventListener("click", shut);
  mask.addEventListener("click", shut);

  okBtn.addEventListener("click", async () => {
    const isFullUnchanged =
      existingImage &&
      rect.x <= 0.008 &&
      rect.y <= 0.008 &&
      rect.w >= 0.985 &&
      rect.h >= 0.985;
    okBtn.disabled = true;
    okBtn.textContent = "处理中…";
    try {
      let chosenImg = existingImage;
      if (!isFullUnchanged) {
        const nw = imgEl.naturalWidth || 1200;
        const nh = imgEl.naturalHeight || 900;
        const sx = Math.max(0, Math.round(rect.x * nw));
        const sy = Math.max(0, Math.round(rect.y * nh));
        const sw = Math.max(24, Math.min(nw - sx, Math.round(rect.w * nw)));
        const sh = Math.max(24, Math.min(nh - sy, Math.round(rect.h * nh)));
        const canvas = document.createElement("canvas");
        canvas.width = sw;
        canvas.height = sh;
        const ctx = canvas.getContext("2d");
        ctx.drawImage(imgEl, sx, sy, sw, sh, 0, 0, sw, sh);
        const base64 = canvas.toDataURL("image/png").split(",", 2)[1];
        const stem = (filename || "crop").replace(/\.[^.]+$/, "");
        const res = await api.uploadImage(projectId, {
          filename: `${stem}_crop.png`,
          base64,
          caption: caption || stem,
        });
        chosenImg = res.image;
        if (state.bundle && Array.isArray(state.bundle.images) && chosenImg) {
          state.bundle.images.push(chosenImg);
        }
      }
      if (!chosenImg) throw new Error("未获得图片资源");
      if (replaceBi >= 0 && draft.blocks[replaceBi]) {
        draft.blocks[replaceBi].image_id = chosenImg.image_id;
        draft.blocks[replaceBi].caption = chosenImg.micro_label || caption || "";
        commit("替换并裁切图片", replaceBi);
        hooks.toast("图片已裁切替换");
      } else {
        const nb = newBlock("image");
        nb.image_id = chosenImg.image_id;
        nb.caption = chosenImg.micro_label || caption || "";
        draft.blocks.splice(pendingInsertBi + 1, 0, nb);
        commit("插入裁切图片", pendingInsertBi + 1);
        hooks.toast("图片已裁切并插入正文");
      }
      shut();
    } catch (err) {
      hooks.toast(`处理图片失败：${err.message}`);
      okBtn.disabled = false;
      okBtn.textContent = "确认裁切并插入";
    }
  });

  paintBox();
  closeBtn.focus();
}

function openLibImagePicker({ replaceBi = -1, anchor = null } = {}) {
  const pop = els.libImgPop;
  if (!pop) return;
  const imgs = state.bundle?.images || [];
  pop.textContent = "";

  const head = document.createElement("div");
  head.className = "pop-head";
  const title = document.createElement("p");
  title.className = "pop-title";
  title.textContent = replaceBi >= 0
    ? "选择或上传图片替换（选中后可框选裁切）"
    : (imgs.length ? "从本项目素材库插图（选中后可框选裁切）" : "选择或上传图片（选中后可框选裁切）");
  const closeBtn = document.createElement("button");
  closeBtn.type = "button";
  closeBtn.className = "icon-btn pop-close";
  closeBtn.setAttribute("aria-label", "关闭");
  closeBtn.textContent = "✕";
  closeBtn.addEventListener("click", (ev) => {
    ev.stopPropagation();
    pop.hidden = true;
  });
  head.append(title, closeBtn);
  pop.appendChild(head);

  const grid = document.createElement("div");
  grid.className = "libimg-grid";

  const upBtn = document.createElement("button");
  upBtn.type = "button";
  upBtn.className = "libimg-item libimg-item--upload";
  const upPlus = document.createElement("strong");
  upPlus.textContent = "＋ 上传本地图片";
  const upCap = document.createElement("span");
  upCap.textContent = "上传后框选裁切";
  upBtn.append(upPlus, upCap);
  upBtn.addEventListener("click", (ev) => {
    ev.stopPropagation();
    pop.hidden = true;
    pendingReplaceBi = replaceBi;
    els.imgFile.value = "";
    els.imgFile.click();
  });
  grid.appendChild(upBtn);

  imgs.forEach((im) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "libimg-item";
    const img = document.createElement("img");
    img.src = imageUrl(projectId, im.image_id);
    img.alt = im.micro_label || im.filename || "";
    const cap = document.createElement("span");
    cap.textContent = im.micro_label || im.visual_summary || im.filename || "图片";
    b.append(img, cap);
    b.addEventListener("click", (ev) => {
      ev.stopPropagation();
      pop.hidden = true;
      openInlineCropModal({
        src: imageUrl(projectId, im.image_id),
        filename: im.filename || "image.png",
        caption: im.micro_label || im.visual_summary || "",
        existingImage: im,
        replaceBi,
      });
    });
    grid.appendChild(b);
  });
  pop.appendChild(grid);

  const validAnchor = anchor && anchor.getBoundingClientRect().width ? anchor : els.sheet;
  placePop(pop, validAnchor, "right");
}

async function onImagePicked(e) {
  const file = e.target.files?.[0];
  if (!file) return;
  const repBi = pendingReplaceBi;
  pendingReplaceBi = -1;
  try {
    const base64 = await fileToBase64(file);
    const dataUrl = `data:${file.type || "image/png"};base64,${base64}`;
    openInlineCropModal({
      src: dataUrl,
      filename: file.name,
      caption: file.name.replace(/\.[^.]+$/, ""),
      existingImage: null,
      replaceBi: repBi,
    });
  } catch (err) {
    hooks.toast(`读取图片失败：${err.message}`);
  }
}

/* ---------------- 行内格式（不用 execCommand） ---------------- */

function activeEditable() {
  if (activeBi < 0) return null;
  const blk = els.sheet.querySelector(`.blk[data-bi="${activeBi}"]`);
  return blk ? $(".blk-edit", blk) : null;
}

function wrapSelection(tag, attrs) {
  const el = activeEditable();
  const sel = getSelection();
  if (!el || !sel.rangeCount) return;
  const range = sel.getRangeAt(0);
  if (!el.contains(range.commonAncestorContainer)) return;
  if (range.collapsed) {
    hooks.toast("先选中要设置格式的文字");
    return;
  }

  // 已在同样标签里 → 取消
  let node = range.commonAncestorContainer;
  if (node.nodeType === Node.TEXT_NODE) node = node.parentNode;
  const existing = node.closest ? node.closest(tag) : null;
  if (existing && el.contains(existing)) {
    unwrap(existing);
    afterFormat();
    return;
  }

  const frag = range.extractContents();
  const wrapper = document.createElement(tag);
  if (attrs) Object.entries(attrs).forEach(([k, v]) => wrapper.setAttribute(k, v));
  wrapper.appendChild(frag);
  range.insertNode(wrapper);

  const r = document.createRange();
  r.selectNodeContents(wrapper);
  sel.removeAllRanges();
  sel.addRange(r);
  afterFormat();
}

function unwrap(el) {
  const parent = el.parentNode;
  while (el.firstChild) parent.insertBefore(el.firstChild, el);
  parent.removeChild(el);
}

function clearFormatting() {
  const el = activeEditable();
  const sel = getSelection();
  if (!el) return;
  const range = sel.rangeCount ? sel.getRangeAt(0) : null;
  const scope = range && !range.collapsed && el.contains(range.commonAncestorContainer) ? range : null;

  if (!scope) {
    // 无选区：清掉整块
    const frag = plainToFragment(el.textContent || "");
    el.textContent = "";
    el.appendChild(frag);
    afterFormat();
    return;
  }
  const frag = scope.extractContents();
  const text = frag.textContent || "";
  scope.insertNode(document.createTextNode(text));
  sel.removeAllRanges();
  afterFormat();
}

function afterFormat() {
  const blk = els.sheet.querySelector(`.blk[data-bi="${activeBi}"]`);
  if (blk) syncBlock(blk);
  afterEdit();
}

function openLinkPop(anchor) {
  const el = activeEditable();
  const sel = getSelection();
  if (!el || !sel.rangeCount) {
    hooks.toast("先选中要加链接的文字");
    return;
  }
  const range = sel.getRangeAt(0);
  if (range.collapsed || !el.contains(range.commonAncestorContainer)) {
    hooks.toast("先选中要加链接的文字");
    return;
  }
  pendingLinkRange = range.cloneRange();
  hideSelBar();
  const pop = els.linkPop;
  pop.hidden = false;
  const r = anchor.getBoundingClientRect();
  pop.style.left = `${Math.min(window.innerWidth - 300, Math.max(12, r.left))}px`;
  pop.style.top = `${r.bottom + 6}px`;
  const input = pop.querySelector("#linkUrl");
  input.value = "";
  input.focus();
}

function onLinkOk() {
  const url = els.linkPop.querySelector("#linkUrl").value.trim();
  els.linkPop.hidden = true;
  if (!url || !pendingLinkRange) return;
  if (!/^(https?:\/\/|mailto:)/i.test(url)) {
    hooks.toast("只支持 http / https / mailto 链接");
    return;
  }
  const sel = getSelection();
  sel.removeAllRanges();
  sel.addRange(pendingLinkRange);
  pendingLinkRange = null;
  wrapSelection("a", { href: url });
}

/* ---------------- 键盘 ---------------- */

/** 行首快捷输入：飞书 / Notion 的肌肉记忆，但界面上不出现符号 */
const SHORTCUTS = [
  [/^##\s$/, "h2"],
  [/^#\s$/, "h2"],
  [/^###\s$/, "h3"],
  [/^[-*]\s$/, "bullets"],
  [/^\d+[.)]\s$/, "ordered_list"],
  [/^>\s$/, "quote"],
];

function onKeydown(e) {
  const t = e.target;
  const mod = e.ctrlKey || e.metaKey;

  if (mod && e.key.toLowerCase() === "z") {
    e.preventDefault();
    if (e.shiftKey) redo();
    else undo();
    return;
  }
  if (mod && e.key.toLowerCase() === "y") {
    e.preventDefault();
    redo();
    return;
  }

  // 图注保持单段落：回车视为「写完了」，不插入换行结构
  if (t.dataset?.field === "caption" && e.key === "Enter") {
    e.preventDefault();
    t.blur();
    return;
  }

  if (!t.classList?.contains("blk-edit")) return;
  const blk = t.closest(".blk");
  const bi = Number(blk.dataset.bi);
  const b = draft.blocks[bi];
  const def = BLOCKS[b.block_type] || {};

  if (mod && e.key.toLowerCase() === "b") {
    e.preventDefault();
    setActive(bi);
    return wrapSelection("b");
  }
  if (mod && e.key.toLowerCase() === "i") {
    e.preventDefault();
    setActive(bi);
    return wrapSelection("i");
  }

  // 行首敲「/」→ 插入菜单（飞书式）。斜杠本身不进正文，选中后直接插入。
  if (e.key === "/" && b.block_type === "paragraph" && !(b.text || "").trim() && isCaretAtStart(t)) {
    e.preventDefault();
    openInsertPop(t, bi);
    return;
  }

  // 行首快捷输入：敲「# 」变标题、「- 」变列表、「> 」变引用
  if (e.key === " " && b.block_type === "paragraph") {
    const head = textBeforeCaret(t);
    if (head !== null) {
      for (const [re, kind] of SHORTCUTS) {
        if (re.test(head + " ")) {
          e.preventDefault();
          t.textContent = (t.textContent || "").slice(head.length + 1);
          placeCaretAtStart(t);
          // 必须先把改过的文本同步进模型，否则 render() 会按旧 text 重建、符号又回来了
          syncBlock(blk);
          convertBlock(bi, kind);
          return;
        }
      }
    }
  }

  if (e.key === "Enter" && !e.shiftKey && !def.isList) {
    e.preventDefault();
    if (!def.multiline) {
      insertBlock(bi, "paragraph");
      return;
    }
    splitBlockAtCaret(bi, t);
    return;
  }

  if (e.key === "Backspace" && isCaretAtStart(t)) {
    if (!(b.text || "").trim() && draft.blocks.length > 1) {
      e.preventDefault();
      deleteBlock(bi);
      return;
    }
    if (bi > 0 && (BLOCKS[draft.blocks[bi - 1].block_type] || {}).editable) {
      e.preventDefault();
      mergeIntoPrevious(bi);
    }
  }
}

function textBeforeCaret(el) {
  const sel = getSelection();
  if (!sel.rangeCount) return null;
  const r = sel.getRangeAt(0);
  if (!r.collapsed) return null;
  const pre = document.createRange();
  pre.selectNodeContents(el);
  pre.setEnd(r.startContainer, r.startOffset);
  const s = pre.toString();
  // 只认行首：整块内容必须就是这个符号
  return s;
}

function placeCaretAtStart(el) {
  const r = document.createRange();
  r.selectNodeContents(el);
  r.collapse(true);
  const sel = getSelection();
  sel.removeAllRanges();
  sel.addRange(r);
}

function isCaretAtStart(el) {
  const sel = getSelection();
  if (!sel.rangeCount) return false;
  const r = sel.getRangeAt(0);
  if (!r.collapsed) return false;
  const pre = document.createRange();
  pre.selectNodeContents(el);
  pre.setEnd(r.startContainer, r.startOffset);
  return pre.toString().length === 0;
}

function splitBlockAtCaret(bi, el) {
  const sel = getSelection();
  if (!sel.rangeCount) return;
  const r = sel.getRangeAt(0);

  const tail = document.createRange();
  tail.setStart(r.startContainer, r.startOffset);
  tail.setEnd(el, el.childNodes.length);
  const tailFrag = tail.extractContents();

  const head = domToInline(el);
  const tailPair = domToInline(tailFrag);

  const b = draft.blocks[bi];
  b.text = head.text;
  b.html = head.html || null;

  const nb = newBlock("paragraph");
  nb.text = tailPair.text;
  nb.html = tailPair.html || null;
  draft.blocks.splice(bi + 1, 0, nb);

  commit("拆段", bi + 1);
}

function mergeIntoPrevious(bi) {
  const cur = draft.blocks[bi];
  const prev = draft.blocks[bi - 1];
  const prevDef = BLOCKS[prev.block_type] || {};
  if (prevDef.isList) {
    prev.text = `${prev.text || ""}\n${cur.text || ""}`.trim();
    prev.html = null;
  } else {
    prev.text = `${prev.text || ""}${cur.text || ""}`;
    prev.html = null; // 合并后重新由 DOM 序列化
  }
  draft.blocks.splice(bi, 1);
  commit("合并段", bi - 1);
}

/* ---------------- 粘贴：只收纯文本 ---------------- */

function onPaste(e) {
  const t = e.target;
  if (!t.classList?.contains("blk-edit") && !t.dataset?.field) return;
  e.preventDefault();
  let text = (e.clipboardData || window.clipboardData).getData("text/plain");
  // 图注是单段落：粘贴进来的多行压成空格，避免生成 <br>/<div> 结构
  if (t.dataset?.field === "caption") text = text.replace(/\s*\r?\n\s*/g, " ");
  const sel = getSelection();
  if (!sel.rangeCount) return;
  const r = sel.getRangeAt(0);
  r.deleteContents();
  r.insertNode(document.createTextNode(text.replace(/\r\n/g, "\n")));
  r.collapse(false);
}

/* ---------------- 待你拍板联动定位 ---------------- */

export function locateBlockByText(flagText) {
  if (!draft || !Array.isArray(draft.blocks) || !draft.blocks.length || !els.sheet) return false;
  const raw = String(flagText || "");
  const quoted = [...raw.matchAll(/[「“《"']([^」”》"']{2,24})[」”》"']/g)].map((m) => m[1].trim());
  const clean = raw
    .replace(/【[^】]{1,18}】/g, " ")
    .replace(/(?:请核对|请确认|建议|检查|需要|人工|待拍板|是否|确认|核对|删去|替换|删除|注意)/g, " ");
  const asciiTerms = clean.match(/[A-Za-z0-9][A-Za-z0-9\-_.]{1,}/g) || [];
  const cnTerms = clean.match(/[\u4e00-\u9fff]{2,6}/g) || [];
  const tokens = [...new Set([...quoted, ...asciiTerms, ...cnTerms])].filter((t) => t.length >= 2);

  const isImgHint = /图片|照片|正脸|合影|图注|图例|授权|二维码/.test(raw);
  const isDisclaimerHint = /免责|非诊疗|医生|就诊|医疗建议/.test(raw);
  const isTableHint = /表格|对照表|数据表/.test(raw);

  let bestIdx = -1;
  let bestScore = 0;

  draft.blocks.forEach((b, idx) => {
    const txt = `${b.text || ""} ${b.caption || ""}`.toLowerCase();
    let score = 0;
    for (const q of quoted) {
      if (q && txt.includes(q.toLowerCase())) score += 8;
    }
    for (const tok of tokens) {
      if (tok && txt.includes(tok.toLowerCase())) score += 2;
    }
    if (isImgHint && b.block_type === "image") score += 4;
    if (isDisclaimerHint && b.block_type === "disclaimer") score += 6;
    if (isTableHint && b.block_type === "table") score += 5;
    if (score > bestScore) {
      bestScore = score;
      bestIdx = idx;
    }
  });

  if (bestIdx < 0) {
    if (isImgHint) bestIdx = draft.blocks.findIndex((b) => b.block_type === "image");
    else if (isDisclaimerHint) bestIdx = draft.blocks.findIndex((b) => b.block_type === "disclaimer");
    else bestIdx = 0;
  }

  const blk = [...els.sheet.querySelectorAll(".blk")].find((el) => Number(el.dataset.bi) === bestIdx);
  if (!blk) return false;
  setActive(bestIdx);
  els.sheet.querySelectorAll(".blk--flash").forEach((el) => el.classList.remove("blk--flash"));
  blk.scrollIntoView({ behavior: "smooth", block: "center" });
  void blk.offsetWidth;
  blk.classList.add("blk--flash");
  clearTimeout(flashTimer);
  flashTimer = setTimeout(() => {
    blk.classList.remove("blk--flash");
  }, 1900);
  return true;
}

/* ---------------- 撤销 / 重做 ---------------- */

function snapshot() {
  return cloneDeep({ title: draft.title, summary: draft.summary, blocks: draft.blocks });
}

function snapshotsEqual(a, b) {
  if (!a || !b) return false;
  if (a.title !== b.title || a.summary !== b.summary) return false;
  const ba = a.blocks || [];
  const bb = b.blocks || [];
  if (ba.length !== bb.length) return false;
  for (let i = 0; i < ba.length; i++) {
    if (
      ba[i].block_type !== bb[i].block_type ||
      ba[i].text !== bb[i].text ||
      ba[i].html !== bb[i].html ||
      ba[i].caption !== bb[i].caption ||
      ba[i].image_id !== bb[i].image_id
    ) {
      return false;
    }
  }
  return true;
}

function pushHistory() {
  const snap = snapshot();
  if (snapshotsEqual(history[histIdx], snap)) return;
  history = history.slice(0, histIdx + 1);
  history.push(snap);
  if (history.length > 50) history.shift();
  histIdx = history.length - 1;
  updateHistoryButtons();
}

function scheduleHistory() {
  clearTimeout(histTimer);
  histTimer = setTimeout(pushHistory, 700);
}

function updateHistoryButtons() {
  if (els.undoBtn) els.undoBtn.disabled = histIdx <= 0;
  if (els.redoBtn) els.redoBtn.disabled = histIdx >= history.length - 1;
}

function applySnapshot(snap) {
  const data = cloneDeep(snap);
  draft.title = data.title;
  draft.summary = data.summary;
  draft.blocks = data.blocks;
  clearTimeout(histTimer);
  render();
  const bi = Math.min(activeBi, draft.blocks.length - 1);
  if (bi >= 0) {
    setActive(bi);
    focusBlockEnd(bi);
  } else {
    setActive(-1);
  }
  dirty = true;
  hooks.setSaveState("dirty");
  scheduleSave();
}

function undo() {
  if (histIdx <= 0) return;
  histIdx--;
  applySnapshot(history[histIdx]);
  updateHistoryButtons();
}

function redo() {
  if (histIdx >= history.length - 1) return;
  histIdx++;
  applySnapshot(history[histIdx]);
  updateHistoryButtons();
}

/* ---------------- 保存 ---------------- */

function scheduleSave() {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => {
    save().catch(() => {});
  }, 1200);
}

export function save(confirm = false) {
  clearTimeout(saveTimer);
  chain = chain
    .catch(() => {})
    .then(async () => {
      if (!draft || !projectId) return;
      hooks.setSaveState("saving");
      const payload = cloneDeep(draft);
      try {
        const res = await api.saveDraft(projectId, draft.channel, payload, confirm);
        dirty = false;
        hooks.setSaveState("saved");
        hooks.onSaved(res.artifact, payload);
      } catch (err) {
        hooks.setSaveState("error", err.message);
        throw err;
      }
    });
  return chain;
}

/** 切预览 / 切渠道前调用：把改动落盘 */
export function flush() {
  if (!dirty) return Promise.resolve(true);
  return save().then(
    () => true,
    () => false
  );
}

/* ---------------- 字数眉标 ---------------- */

function updateEyebrow() {
  const el = els.sheet.querySelector("#eyebrow");
  if (!el || !draft) return;
  const count = countChars(draft);
  const target = parseTarget(channelTarget());
  const parts = [`${count} 字`];
  if (target) {
    const span = target.min ? `${target.min}–${target.max}` : `${target.max}`;
    if (target.max && count > target.max) {
      parts.push(`目标 ${span} 字`);
      parts.push(`超出 ${count - target.max} 字`);
    } else if (target.min && count < target.min) {
      parts.push(`目标 ${span} 字`);
      parts.push(`还差 ${target.min - count} 字`);
    } else {
      parts.push(`目标 ${span} 字`);
      parts.push("在区间内");
    }
  }
  el.textContent = parts.join(" · ");
  el.dataset.over = String(!!target && !!target.max && count > target.max);
}

export function countChars(d) {
  let s = `${d.title || ""}${d.summary || ""}`;
  (d.blocks || []).forEach((b) => {
    s += b.text || "";
  });
  return [...s.replace(/\s+/g, "")].length;
}

function channelTarget() {
  const ch = (state.specs?.channels || []).find((c) => c.id === draft?.channel);
  return ch?.target_length || "";
}

/** 从 target_length 文案里解析字数区间，如 "1000-1800字"、"140字以内" */
export function parseTarget(str) {
  const s = String(str || "");
  if (!/字|char/i.test(s)) return null;
  const range = s.match(/(\d+)\s*[-–~至]\s*(\d+)\s*(?:字|chars?)/i);
  if (range) return { min: Number(range[1]), max: Number(range[2]) };
  const within = s.match(/(?:<=|<|不超过|以内)\s*(\d+)\s*(?:字|chars?)/i) || s.match(/(\d+)\s*(?:字|chars?)\s*(?:以内|以下)/i);
  if (within) return { min: 0, max: Number(within[1]) };
  const single = s.match(/(\d+)\s*(?:字|chars?)/i);
  // 单值就是单值：补成 800–800 会让用户以为数据错了
  if (single) return { min: 0, max: Number(single[1]) };
  return null;
}
