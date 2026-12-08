/* ============================================================
   主入口：入口页 / 审稿工作区 / 直转网页 / 发布层
   ------------------------------------------------------------
   导航模型：只有三个「屏」（home / work / conv），顶栏不放任何路径切换。
   A 与 B 的区别只体现在入口页的两个不同入口上，用户不需要理解「路径」这个概念。
   ============================================================ */

import { api, fileToText } from "./api.js";
import { state, decisionKey, WEB_STYLES } from "./state.js";
import { initEditor, setDraft, flush, isDirty, save, locateBlockByText } from "./editor.js";
import { initWebPreview, initXiumiPreview, loadWeb, loadXiumi, fillThemeSeg, initFullscreenWeb, openFullscreenWeb, resetPreviewCache } from "./preview.js";
import { initPostPreview, renderPost } from "./postview.js";
import { initConvert } from "./pathb.js";
import { initCover, resetCover, renderCoverBar, ensureAutoAiCoverForPreview } from "./cover.js";
import { liveProgress } from "./progress.js";

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];

/* ---------------- 提示 ---------------- */
let toastTimer = null;
function toast(text, action) {
  const el = $("#toast");
  $("#toastText").textContent = text;
  const act = $("#toastAction");
  if (action) {
    act.hidden = false;
    act.textContent = action.label;
    act.onclick = () => {
      action.run();
      hideToast();
    };
  } else {
    act.hidden = true;
  }
  el.dataset.show = "true";
  clearTimeout(toastTimer);
  toastTimer = setTimeout(hideToast, action ? 8000 : 3200);
}
function hideToast() {
  $("#toast").dataset.show = "false";
}

/* ---------------- 保存状态 ---------------- */
function setSaveState(kind, msg) {
  const chip = $("#saveChip");
  chip.dataset.state = kind;
  const label = {
    clean: "未改动",
    dirty: "有改动",
    saving: "保存中…",
    saved: "已保存",
    error: "保存失败",
  }[kind] || kind;
  $("#saveText").textContent = kind === "error" && msg ? `${label}：${msg}` : label;
  const saveNowBtn = $("#saveNowBtn");
  if (saveNowBtn) {
    saveNowBtn.disabled = kind === "saving";
    saveNowBtn.dataset.dirty = String(kind === "dirty" || kind === "error");
  }
}

/* ---------------- 启动 ---------------- */
async function boot() {
  initEditor({
    sheetEl: $("#sheet"),
    selBar: $("#selBar"),
    blockPop: $("#blockPop"),
    insertPop: $("#insertPop"),
    actPop: $("#actPop"),
    srcPop: $("#srcPop"),
    linkPop: $("#linkPop"),
    libImgPop: $("#libImgPop"),
    imgFile: $("#imgFile"),
    undoBtn: $("#undoBtn"),
    redoBtn: $("#redoBtn"),
    toast,
    setSaveState,
    onSaved: (artifact) => {
      if (!state.bundle) return;
      state.bundle.drafts[state.channel] = artifact;
      renderReviewMeta();
      renderPublish();
    },
  });

  initWebPreview({
    stage: $("#webStage"),
    frame: $("#webFrame"),
    vpSeg: $("#vpSeg"),
    reload: $("#webReload"),
    note: $("#webNote"),
    toast,
  });
  initFullscreenWeb();
  const openWorkbenchFull = async () => {
    if (!state.projectId) return;
    await flush();
    try {
      const res = await api.webpage(state.projectId, state.template);
      const html = res.html || "";
      openFullscreenWeb({
        title: res.title || state.bundle?.project?.name || "官网网页预览",
        html,
        showImport: false,
        downloadLabel: "下载网页 HTML",
        onDownload: () => {
          const blob = new Blob([html], { type: "text/html;charset=utf-8" });
          const a = document.createElement("a");
          a.href = URL.createObjectURL(blob);
          a.download = `${(res.title || "官网网页").slice(0, 36)}.html`;
          a.click();
          URL.revokeObjectURL(a.href);
          toast("已下载官网 HTML");
        },
      });
    } catch (err) {
      toast(`打开全屏预览失败：${err.message}`);
    }
  };
  if ($("#workFullBtn")) $("#workFullBtn").addEventListener("click", openWorkbenchFull);
  if ($("#workQuickFull")) $("#workQuickFull").addEventListener("click", openWorkbenchFull);
  initXiumiPreview({
    view: $("#xmView"),
    themeSeg: $("#themeSeg"),
    vpSeg: $("#xmVpSeg"),
    stage: $("#xmStage"),
    copyRich: $("#copyRich"),
    copyMd: $("#copyMd"),
    note: $("#xmNote"),
    toast,
  });
  initPostPreview({
    stage: $("#postStage"),
    seg: $("#postSeg"),
    topActions: $("#postTopActions"),
    filmstrip: $("#xhsFilmstrip"),
    checks: $("#postChecks"),
    note: $("#postNote"),
    warn: $("#postWarn"),
    orderBar: $("#postOrder"),
    ttsBar: $("#postTts"),
    xhsStudioBar: $("#xhsStudioBar"),
    xhsZoomModal: $("#xhsZoomModal"),
    xhsPhotoModal: $("#xhsPhotoModal"),
    postWrap: $("#postWrap"),
    toast,
  });
  initCover({
    bar: $("#coverBar"),
    mask: $("#cvMask"),
    panel: $("#cvPanel"),
    body: $("#cvBody"),
    back: $("#cvBack"),
    reset: $("#cvReset"),
    close: $("#cvClose"),
    title: $("#cvTitle"),
    onChange: () => {
      if (state.view === "post") renderPost();
    },
  });
  initConvert({
    toast,
    onImported: async (bundle) => {
      await openBundle(bundle, "website");
      setScreen("work");
    },
  });

  bindEntry();
  bindViewTabs();
  bindPublish();
  bindHomeNav();
  bindSaveShortcuts();
  bindRailControls();
  renderStyleSeg();

  try {
    const [health, specs] = await Promise.all([api.health(), api.specs()]);
    state.health = health;
    state.specs = specs;
    fillThemeSeg($("#themeSeg"), health.themes || [], state.theme);
  } catch (err) {
    toast(`后端未连接：${err.message}`);
  }

  await loadProjects();
  document.body.classList.add("is-ready");
}

/* ---------------- 三屏切换 ---------------- */
function setScreen(screen) {
  state.screen = screen;
  $("#home").hidden = screen !== "home";
  $("#work").hidden = screen !== "work";
  $("#conv").hidden = screen !== "conv";
  $("#topState").hidden = screen !== "work" || !state.projectId;
  const fab = $("#railFab");
  if (fab) fab.hidden = screen !== "work";
  if (screen !== "work") {
    closePublish();
    setRailDrawerOpen(false);
  }
  window.scrollTo(0, 0);
}

function bindSaveShortcuts() {
  const saveBtn = $("#saveNowBtn");
  if (saveBtn) {
    saveBtn.addEventListener("click", async () => {
      if (!state.projectId) return;
      try {
        await save(false);
        toast("草稿已保存");
      } catch (err) {
        toast(`保存失败：${err.message}`);
      }
    });
  }
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s" && state.screen === "work" && state.projectId) {
      e.preventDefault();
      save(false)
        .then(() => toast("草稿已保存"))
        .catch((err) => toast(`保存失败：${err.message}`));
    }
  });
  window.addEventListener("beforeunload", (e) => {
    if (state.screen === "work" && isDirty()) {
      e.preventDefault();
      e.returnValue = "";
    }
  });
}

function setRailDrawerOpen(open) {
  const rail = $("#rail");
  const mask = $("#railMask");
  if (rail) rail.dataset.open = String(!!open);
  if (mask) mask.hidden = !open;
}

function bindRailControls() {
  const fab = $("#railFab");
  const mask = $("#railMask");
  const closeBtn = $("#railCloseBtn");
  const checkAllBtn = $("#railCheckAll");
  if (fab) fab.addEventListener("click", () => setRailDrawerOpen($("#rail")?.dataset.open !== "true"));
  if (mask) mask.addEventListener("click", () => setRailDrawerOpen(false));
  if (closeBtn) closeBtn.addEventListener("click", () => setRailDrawerOpen(false));
  if (checkAllBtn) {
    checkAllBtn.addEventListener("click", () => {
      const flags = state.bundle?.drafts?.[state.channel]?.payload?.review_flags || [];
      if (!flags.length || !state.projectId) return;
      const open = flags.filter((t) => !state.decisions[decisionKey(state.projectId, state.channel, t)]).length;
      const nextVal = open > 0;
      flags.forEach((t) => {
        state.decisions[decisionKey(state.projectId, state.channel, t)] = nextVal;
      });
      renderRail();
      toast(nextVal ? "已勾选本渠道全部待拍板项" : "已取消全部勾选");
    });
  }
}

function bindHomeNav() {
  $("#toConvert").addEventListener("click", () => setScreen("conv"));
  $("#convBack").addEventListener("click", () => setScreen("home"));
}

/* ---------------- 入口：风格选择（前置到入口） ---------------- */
function renderStyleSeg() {
  const seg = $("#styleSeg");
  seg.textContent = "";
  WEB_STYLES.forEach((s) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "style-chip";
    btn.dataset.tpl = s.id;
    btn.setAttribute("role", "radio");
    btn.setAttribute("aria-checked", String(s.id === state.template));
    btn.title = `${s.name} · ${s.desc}`;

    const sw = document.createElement("span");
    sw.className = "style-swatch";
    sw.style.background = s.paper;
    const bar = document.createElement("span");
    bar.className = "style-swatch-bar";
    bar.style.background = s.brand;
    sw.appendChild(bar);

    const txt = document.createElement("span");
    txt.className = "style-text";
    const n = document.createElement("span");
    n.className = "style-name";
    n.textContent = s.name;
    const d = document.createElement("span");
    d.className = "style-desc";
    d.textContent = s.desc;
    txt.append(n, d);

    btn.append(sw, txt);
    btn.addEventListener("click", () => {
      state.template = s.id;
      renderStyleSeg();
      updatePdfStyleTip();
    });
    seg.appendChild(btn);
  });
}

/* ---------------- 入口：投放 ---------------- */
let pickedGlobalKind = "";

function updatePdfStyleTip() {
  const tip = $("#pdfStyleTip");
  if (!tip) return;
  tip.hidden = !(pickedGlobalKind === "pdf" && state.template !== "medical_briefing");
}

function bindEntry() {
  const drop = $("#drop");
  const fileInput = $("#fileInput");
  const pasteArea = $("#pasteArea");
  const ingestBtn = $("#ingestBtn");
  const hint = $("#ingestHint");
  const dropEmpty = $("#dropEmpty");
  const dropFilled = $("#dropFilled");
  const dropFile = $("#dropFile");
  let picked = null; // { name, file, kind } | { name, text, kind }

  const refresh = () => {
    const hasFile = !!picked;
    const hasText = pasteArea.value.trim().length > 0;
    pickedGlobalKind = picked?.kind || "";
    ingestBtn.disabled = !(hasFile || hasText);
    hint.textContent = hasFile
      ? `已选：${picked.name}`
      : hasText
      ? `已粘贴 ${pasteArea.value.trim().length} 字`
      : "先选文件或粘贴文字";
    dropEmpty.hidden = hasFile;
    dropFilled.hidden = !hasFile;
    if (hasFile) dropFile.textContent = picked.name;
    updatePdfStyleTip();
  };

  const pdfSwitchBtn = $("#pdfSwitchStyleBtn");
  if (pdfSwitchBtn) {
    pdfSwitchBtn.addEventListener("click", () => {
      state.template = "medical_briefing";
      renderStyleSeg();
      updatePdfStyleTip();
      toast("已切换为「医疗进展」风格");
    });
  }

  const takeFile = async (f) => {
    if (!f) return;
    if (/\.docx$/i.test(f.name)) {
      picked = { name: f.name, file: f, kind: "docx" };
    } else if (/\.pdf$/i.test(f.name)) {
      picked = { name: f.name, file: f, kind: "pdf" };
    } else if (/\.(md|markdown|txt)$/i.test(f.name)) {
      picked = { name: f.name, text: await fileToText(f), kind: "text" };
    } else {
      toast("仅支持 .docx、.pdf、.md、.txt 文件");
      return;
    }
    refresh();
  };

  $("#pickBtn").addEventListener("click", () => fileInput.click());
  fileInput.addEventListener("change", (e) => takeFile(e.target.files?.[0]));
  $("#dropClear").addEventListener("click", () => {
    picked = null;
    fileInput.value = "";
    refresh();
  });

  pasteArea.addEventListener("input", refresh);

  drop.addEventListener("dragover", (e) => {
    e.preventDefault();
    drop.dataset.over = "true";
  });
  drop.addEventListener("dragleave", () => (drop.dataset.over = "false"));
  drop.addEventListener("drop", (e) => {
    e.preventDefault();
    drop.dataset.over = "false";
    takeFile(e.dataTransfer?.files?.[0]);
  });

  ingestBtn.addEventListener("click", async () => {
    ingestBtn.disabled = true;
    const isPdf = picked?.kind === "pdf";
    const abortCtrl = new AbortController();
    hint.textContent = isPdf
      ? "正在解析 PDF 论文并提取正文与图表…"
      : "正在处理内容，请稍候…";
    liveProgress.start({
      mount: "#ingestProgressSlot",
      title: "正在为你生成官网稿与多平台素材",
      onCancel: () => abortCtrl.abort(),
      steps: [
        {
          label: isPdf ? "解析 PDF 与脱敏" : "解析素材与脱敏",
          minPct: 8,
          maxPct: 30,
          hints: ["正在直接上传并提取段落、表格与原稿配图…", "正在校准同音错词与扫描隐私边界…"],
        },
        {
          label: "提炼标准母稿",
          minPct: 32,
          maxPct: 68,
          hints: [
            "正在抽取核心事实原子与时间节点…",
            "正在按所选「内容风格」组织叙事结构…",
            "正在匹配正文段落与实拍配图…",
          ],
        },
        {
          label: "生成官网稿",
          minPct: 70,
          maxPct: 92,
          hints: ["正在生成官网标准稿件（公众号与小红书随后在后台同步拆解）…"],
        },
        {
          label: "进入工作台",
          minPct: 94,
          maxPct: 99,
          hints: ["正在装入审稿工作台…"],
        },
      ],
    });
    let failed = false;
    try {
      const raw = pasteArea.value || picked?.text || "";
      const isTranscript = /(\d{2}:\d{2}:\d{2})/.test(raw);
      const modeVal = isTranscript ? "transcript" : "confirmed";
      const proj = await api.createProject(
        {
          name: picked?.name?.replace(/\.[^.]+$/, "") || "粘贴素材",
          input_mode: modeVal,
          contains_patient_story: isTranscript,
          content_style: state.template,
        },
        { signal: abortCtrl.signal }
      );
      const pid = proj.project.project_id;
      let ingestRes;
      if (picked?.kind === "docx" || picked?.kind === "pdf") {
        const fd = new FormData();
        fd.append("file", picked.file, picked.name);
        fd.append("input_mode", modeVal);
        ingestRes = await api.ingestFormData(pid, fd, { signal: abortCtrl.signal });
      } else {
        const body = { input_mode: modeVal };
        if (picked?.kind === "text") {
          body.raw_text = picked.text;
          body.raw_title = picked.name;
        } else {
          body.raw_text = pasteArea.value;
        }
        ingestRes = await api.ingest(pid, body, { signal: abortCtrl.signal });
      }

      const pCount = (ingestRes?.project?.raw_paragraphs || []).length;
      const imgCount = (ingestRes?.images || []).length;
      const tblCount = (ingestRes?.tables || []).length;
      liveProgress.setStats(
        `已解析 ${pCount} 段正文 · ${imgCount} 张插图${tblCount ? ` · ${tblCount} 张表格` : ""}`
      );

      hint.textContent = "正在提炼结构化母稿…";
      liveProgress.step(1);
      await api.canonical(pid, { signal: abortCtrl.signal });
      hint.textContent = "正在生成官网标准稿…";
      liveProgress.step(2);
      await api.drafts(pid, ["website"], { signal: abortCtrl.signal });
      liveProgress.step(3);
      const bundle = await api.bundle(pid, { signal: abortCtrl.signal });
      await openBundle(bundle, "website");
      startBackgroundDrafts(pid, ["wechat", "xiaohongshu"]);
      liveProgress.finish("官网稿已就绪，公众号与小红书同步生成中");
      toast("官网稿已就绪，可先开始审稿（公众号/小红书后台同步生成中）");
    } catch (err) {
      failed = true;
      if (err.name === "AbortError") {
        liveProgress.cancel();
        hint.textContent = "已取消本次成稿";
        toast("已取消本次成稿");
      } else {
        liveProgress.fail(err.message);
        hint.textContent = `成稿失败：${err.message}`;
        toast(`成稿失败：${err.message}`);
      }
    } finally {
      if (!failed) {
        refresh();
      } else {
        ingestBtn.disabled = false;
      }
    }
  });

  const addSampleBtn = $("#addSampleBtn");
  const sampleCards = $("#sampleCards");
  if (addSampleBtn && sampleCards) {
    addSampleBtn.addEventListener("click", () => {
      const opening = sampleCards.hidden;
      sampleCards.hidden = !opening;
      addSampleBtn.setAttribute("aria-expanded", String(opening));
      addSampleBtn.textContent = opening ? "收起真实样本" : "添加真实样本";
    });
  }

  $$(".sample-card").forEach((card) => {
    card.addEventListener("click", async () => {
      card.disabled = true;
      const sampleName = card.querySelector(".sample-name")?.textContent || "真实样本";
      liveProgress.start({
        mount: "#sampleProgressSlot",
        title: `正在处理样本：${sampleName}`,
        steps: [
          {
            label: "读取样本与配图",
            minPct: 14,
            maxPct: 45,
            hints: ["正在读取原文档段落、表格与图片资产…"],
          },
          {
            label: "构建母稿与渠道草稿",
            minPct: 48,
            maxPct: 88,
            hints: ["正在提炼标准母稿与事实锚点…", "正在生成首批平台草稿与预览卡片…"],
          },
          {
            label: "进入工作台",
            minPct: 90,
            maxPct: 99,
            hints: ["正在载入审稿界面…"],
          },
        ],
      });
      try {
        liveProgress.step(1);
        const bundle = await api.fromFixture(card.dataset.sample);
        if (sampleCards && addSampleBtn) {
          sampleCards.hidden = true;
          addSampleBtn.setAttribute("aria-expanded", "false");
          addSampleBtn.textContent = "添加真实样本";
        }
        liveProgress.step(2);
        await openBundle(bundle, "website");
        liveProgress.finish("样本载入完成");
        toast("样本已载入");
      } catch (err) {
        liveProgress.fail(err.message);
        toast(`样本载入失败：${err.message}`);
      } finally {
        card.disabled = false;
      }
    });
  });

  $("#swapBtn").addEventListener("click", async () => {
    if (isDirty()) {
      const ok = await flush();
      if (!ok) return toast("当前草稿保存失败，换素材会丢改动");
    }
    state.projectId = null;
    state.bundle = null;
    await loadProjects();
    setScreen("home");
  });
}

async function loadProjects() {
  const recent = $("#recent");
  const allBtn = $("#allProjectsBtn");
  const popList = $("#projList");
  try {
    const res = await api.projects();
    const items = res.projects || [];

    // 首屏只给最近 3 个：10 条同质卡片会把投放区的重点冲掉
    recent.textContent = "";
    items.slice(0, 3).forEach((p) => recent.appendChild(buildProjItem(p)));
    allBtn.hidden = items.length <= 3;
    allBtn.textContent = `查看全部 ${items.length} 个`;

    popList.textContent = "";
    items.forEach((p) => popList.appendChild(buildProjItem(p)));
  } catch (err) {
    recent.textContent = "";
    const span = document.createElement("span");
    span.className = "muted";
    span.textContent = `读取项目失败：${err.message}`;
    recent.appendChild(span);
  }
}

function buildProjItem(p) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "projitem";
  const name = document.createElement("span");
  name.className = "projitem-name";
  name.textContent = p.name;
  const meta = document.createElement("span");
  meta.className = "projitem-meta";
  meta.textContent = `${p.input_mode === "transcript" ? "逐字稿" : "成稿"} · ${String(
    p.updated_at || ""
  ).slice(5, 16).replace("T", " ")}`;
  btn.append(name, meta);
  btn.addEventListener("click", async () => {
    btn.disabled = true;
    $("#projPop").hidden = true;
    try {
      const bundle = await api.bundle(p.project_id);
      await openBundle(bundle, "website");
    } catch (err) {
      toast(`打开失败：${err.message}`);
    } finally {
      btn.disabled = false;
    }
  });
  return btn;
}

const bgDraftPromises = new Map(); // `${pid}:${channel}` -> Promise
const bgGenerating = new Set(); // `${pid}:${channel}`
const lastRailOpenCount = new Map(); // `${pid}:${channel}` -> number

function startBackgroundDrafts(pid, channels) {
  (channels || []).forEach((ch) => {
    const key = `${pid}:${ch}`;
    if (state.bundle?.drafts?.[ch] || bgDraftPromises.has(key)) return;
    bgGenerating.add(key);
    const p = api
      .drafts(pid, [ch])
      .then((genRes) => {
        const created = genRes?.drafts?.[ch];
        if (created && state.projectId === pid && state.bundle?.drafts) {
          state.bundle.drafts[ch] = created;
          renderChannels();
          renderPublish();
        }
        return created || null;
      })
      .catch(() => null)
      .finally(() => {
        bgGenerating.delete(key);
        bgDraftPromises.delete(key);
        if (state.projectId === pid) renderChannels();
      });
    bgDraftPromises.set(key, p);
  });
  renderChannels();
}

/* ---------------- 打开项目 ---------------- */
async function openBundle(bundle, channel) {
  state.bundle = bundle;
  state.projectId = bundle.project.project_id;
  state.channel = bundle.drafts[channel] ? channel : Object.keys(bundle.drafts)[0] || "website";
  if (bundle.project?.content_style) {
    state.template = bundle.project.content_style;
  }

  resetPreviewCache();
  syncStyleSeg();

  const styleMap = state.health?.style_theme_map?.[state.template] || {};
  state.theme = bundle.project?.preferred_xiumi_theme || styleMap.default || "cyber_zen_clean";
  fillThemeSeg($("#themeSeg"), state.health?.themes || [], state.theme, styleMap.paired || "");

  resetCover();
  renderChannels();
  loadChannel(state.channel);
  renderPublish();
  setScreen("work");
}

function syncStyleSeg() {
  $$("#styleSeg .style-chip").forEach((b) => {
    b.setAttribute("aria-checked", String(b.dataset.tpl === state.template));
  });
  const cur = WEB_STYLES.find((s) => s.id === state.template);
  const pv = $("#pvStyle");
  if (pv && cur) pv.textContent = `内容风格：${cur.name}（在入口页切换）`;
}

/* ---------------- 左：平台列表 ---------------- */

/** 平台显示名：去掉括号里的域名等补充信息，左栏不该出现两行标题 */
function shortName(c) {
  return String(c.name || c.id).replace(/\s*[（(][^）)]*[）)]\s*$/, "").trim();
}

const OVERSEAS_CHANNELS = new Set(["x_twitter", "instagram", "tiktok"]);
let railResolvedOpen = false;
let railInspirationsCache = null;

function isOverseasChannel(spec) {
  return spec?.language === "en" || OVERSEAS_CHANNELS.has(spec?.id);
}

function channelOpenDecisionCount(channelId, draftObj) {
  const flags = draftObj?.payload?.review_flags || [];
  return flags.filter((t) => !state.decisions[decisionKey(state.projectId, channelId, t)]).length;
}

function buildChannelStatusEl(channelId, draftObj) {
  const el = document.createElement("span");
  el.className = "chan-status";
  if (!draftObj) {
    const isBgGen = bgGenerating.has(`${state.projectId}:${channelId}`);
    el.dataset.kind = "empty";
    el.textContent = isBgGen ? "生成中…" : "点击生成";
    el.title = isBgGen ? "正在后台自动生成该平台草稿" : "点击按需生成该平台草稿";
    el.setAttribute("aria-label", isBgGen ? "正在后台生成草稿" : "点击按需生成草稿");
    return el;
  }
  const openCount = channelOpenDecisionCount(channelId, draftObj);
  const dot = document.createElement("span");
  dot.className = "chan-dot";
  dot.setAttribute("aria-hidden", "true");
  el.appendChild(dot);

  if (openCount === 0) {
    el.dataset.kind = "ok";
    el.title = "校对已就绪";
    el.setAttribute("aria-label", "校对已就绪");
  } else {
    el.dataset.kind = "pending";
    const num = document.createElement("span");
    num.className = "num";
    num.textContent = String(openCount);
    el.appendChild(num);
    el.title = `尚余 ${openCount} 项待核`;
    el.setAttribute("aria-label", `尚余 ${openCount} 项待核`);
  }
  return el;
}

function syncChannelStatusBadges() {
  const drafts = state.bundle?.drafts || {};
  $$("#chan .chan-item").forEach((btn) => {
    const ch = btn.dataset.ch;
    const old = btn.querySelector(".chan-status");
    const next = buildChannelStatusEl(ch, drafts[ch]);
    if (old) old.replaceWith(next);
    else btn.appendChild(next);
  });
}

function renderChannels() {
  const nav = $("#chan");
  nav.textContent = "";
  const specs = state.specs?.channels || [];
  const drafts = state.bundle?.drafts || {};

  const head = document.createElement("p");
  head.className = "chan-head";
  head.textContent = "平台";
  nav.appendChild(head);

  const zhSpecs = specs.filter((c) => !isOverseasChannel(c));
  const enSpecs = specs.filter((c) => isOverseasChannel(c));
  const groups = [];
  if (zhSpecs.length) groups.push({ label: "中文渠道", items: zhSpecs });
  if (enSpecs.length) groups.push({ label: "海外传播", items: enSpecs });

  groups.forEach((grp, gIdx) => {
    if (gIdx > 0) {
      const sep = document.createElement("div");
      sep.className = "chan-sep";
      sep.setAttribute("aria-hidden", "true");
      nav.appendChild(sep);
    }
    const gHead = document.createElement("p");
    gHead.className = "chan-group-head";
    gHead.textContent = grp.label;
    nav.appendChild(gHead);

    grp.items.forEach((c) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "chan-item";
      btn.dataset.ch = c.id;
      btn.setAttribute("aria-current", String(c.id === state.channel));

      const name = document.createElement("span");
      name.className = "chan-name";
      name.textContent = shortName(c);
      name.title = `${c.name}${c.target_length ? " · " + c.target_length : ""}`;
      btn.appendChild(name);

      btn.appendChild(buildChannelStatusEl(c.id, drafts[c.id]));

      btn.addEventListener("click", async () => {
        if (c.id === state.channel) return;
        if (isDirty()) {
          const ok = await flush();
          if (!ok) return toast("当前草稿保存失败，先重试保存");
        }
        if (!state.bundle.drafts[c.id]) {
          btn.disabled = true;
          const bgKey = `${state.projectId}:${c.id}`;
          const existingPromise = bgDraftPromises.get(bgKey);
          liveProgress.start({
            mount: "float",
            title: `正在按「${c.name}」规范处理内容`,
            steps: [
              {
                label: "读取母稿锚点",
                minPct: 16,
                maxPct: 45,
                hints: ["正在对齐事实清单、配图序号与内容风格…"],
              },
              {
                label: `生成 ${shortName(c)} 草稿`,
                minPct: 48,
                maxPct: 95,
                hints: [`正在套用 ${c.name} 专属 Skill 规范…`, "正在校验字数上限、外链与合规边界…"],
              },
            ],
          });
          try {
            liveProgress.step(1);
            const created = existingPromise
              ? await existingPromise
              : (await api.drafts(state.projectId, [c.id]))?.drafts?.[c.id];
            if (created) {
              state.bundle.drafts[c.id] = created;
              liveProgress.finish(`${shortName(c)} 草稿已就绪`);
            } else {
              liveProgress.fail(`${c.name} 生成失败，请稍后重试`);
              toast(`${c.name} 生成失败，请稍后重试`);
              return;
            }
          } catch (err) {
            liveProgress.fail(err.message);
            toast(`生成失败：${err.message}`);
            return;
          } finally {
            btn.disabled = false;
          }
        }
        state.channel = c.id;
        renderChannels();
        loadChannel(c.id);
      });
      nav.appendChild(btn);
    });
  });
}

function loadChannel(channel) {
  const ver = state.bundle.drafts[channel];
  if (!ver) return;
  setDraft(state.projectId, ver.payload);
  renderRail();
  renderReviewMeta();
  setView(state.view);
}

function renderReviewMeta() {
  const meta = $("#reviewMeta");
  if (!meta) return;
  const ver = state.bundle?.drafts?.[state.channel];
  meta.textContent = "";
  if (!ver) return;
  const v = document.createElement("span");
  v.className = "meta-item";
  v.textContent = `v${ver.version_no}`;
  const s = document.createElement("span");
  s.className = "meta-item";
  s.dataset.kind = ver.status === "CONFIRMED" ? "ok" : "draft";
  s.textContent = ver.status === "CONFIRMED" ? "已确认" : "草稿";
  meta.append(v, s);
}

/* ---------------- 三态切换 ---------------- */
function bindViewTabs() {
  $$(".viewtab").forEach((tab) => {
    tab.addEventListener("click", () => setView(tab.dataset.view));
  });
}

/**
 * 每个渠道只给「属于它自己」的预览：
 *   官网   → 官网预览（后端按官网草稿 + 模板渲染）
 *   公众号 → 秀米预览（后端编译成内联 HTML）
 *   图文平台 → 目前只有审稿编辑，图文预览另做
 * 拿官网文章当别的平台的预览，等于让用户以为「这就是发出去的样子」，必须去掉。
 */
const PREVIEW_BY_CHANNEL = {
  website: "web",
  wechat: "xiumi",
  xiaohongshu: "post",
  weibo: "post",
  douyin: "post",
  instagram: "post",
  tiktok: "post",
};

function setView(view) {
  const own = PREVIEW_BY_CHANNEL[state.channel] || null;
  $("#webTab").hidden = own !== "web";
  $("#xmTab").hidden = own !== "xiumi";
  $("#postTab").hidden = own !== "post";
  if (view !== "edit" && view !== own) view = "edit";

  state.view = view;
  $$(".viewtab").forEach((t) => t.setAttribute("aria-selected", String(t.dataset.view === view)));
  $("#paneEdit").hidden = view !== "edit";
  $("#paneWeb").hidden = view !== "web";
  $("#paneXiumi").hidden = view !== "xiumi";
  $("#panePost").hidden = view !== "post";

  // 仅官网频道展示全屏官网预览；小红书/抖音/Instagram/TikTok 由各自的视觉工作台原生控制首图与排版
  const qFull = $("#workQuickFull");
  if (qFull) qFull.hidden = !state.projectId || state.channel !== "website";
  const coverBar = $("#coverBar");
  if (coverBar) {
    const noGenericCover = ["xiaohongshu", "douyin", "instagram", "tiktok"].includes(state.channel);
    const showCover =
      view !== "edit" &&
      !noGenericCover &&
      (view === "web" || view === "xiumi" || view === "post");
    coverBar.hidden = !showCover;
    if (showCover) {
      renderCoverBar();
      ensureAutoAiCoverForPreview();
    }
  }

  if (view === "web") {
    loadWeb({ frame: $("#webFrame"), note: $("#webNote"), toast });
  } else if (view === "xiumi") {
    loadXiumi({ view: $("#xmView"), note: $("#xmNote"), toast });
  } else if (view === "post") {
    renderPost();
  }
}

/* ---------------- 右：待你拍板 ---------------- */
function parseDecisionFlag(rawText) {
  const s = String(rawText || "").trim();
  const m = s.match(/^【([^】]+)】\s*(.*)$/s);
  if (!m) return { tag: "", body: s };
  const rawTag = m[1].replace(/^待人工核对[·:：\s-]*/, "").trim();
  const body = (m[2] || "").trim() || s;
  return { tag: rawTag || "校对提醒", body };
}

function buildDecisionCard(text, flags) {
  const key = decisionKey(state.projectId, state.channel, text);
  const done = !!state.decisions[key];
  const { tag, body } = parseDecisionFlag(text);

  const row = document.createElement("div");
  row.className = "decision";
  row.dataset.done = String(done);

  const cb = document.createElement("input");
  cb.type = "checkbox";
  cb.checked = done;
  cb.setAttribute("aria-label", `标记已核对：${body}`);
  cb.addEventListener("change", () => {
    const rail = $("#rail");
    const prevTop = rail ? rail.scrollTop : 0;
    state.decisions[key] = cb.checked;
    renderDecisionLists(flags);
    updateRailState(flags);
    if (rail) rail.scrollTop = prevTop;
  });

  const col = document.createElement("div");
  col.className = "decision-body";
  if (tag) {
    const tagEl = document.createElement("span");
    tagEl.className = "decision-tag";
    tagEl.textContent = tag;
    col.appendChild(tagEl);
  }
  const textBtn = document.createElement("button");
  textBtn.type = "button";
  textBtn.className = "decision-text";
  textBtn.textContent = body;
  textBtn.title = "点击在正文中定位对应段落";
  textBtn.addEventListener("click", () => {
    if (state.view !== "edit") setView("edit");
    setRailDrawerOpen(false);
    locateBlockByText(text);
  });
  col.appendChild(textBtn);

  row.append(cb, col);
  return row;
}

function renderDecisionLists(flags) {
  const box = $("#decisions");
  box.textContent = "";

  const openFlags = [];
  const doneFlags = [];
  flags.forEach((text) => {
    const key = decisionKey(state.projectId, state.channel, text);
    if (state.decisions[key]) doneFlags.push(text);
    else openFlags.push(text);
  });

  const openWrap = document.createElement("div");
  openWrap.className = "decisions-open";
  if (openFlags.length) {
    openFlags.forEach((text) => openWrap.appendChild(buildDecisionCard(text, flags)));
  } else if (flags.length > 0) {
    const clear = document.createElement("p");
    clear.className = "decisions-allclear";
    clear.textContent = "✓ 当前渠道校对项已全部确认";
    openWrap.appendChild(clear);
  }
  box.appendChild(openWrap);

  if (doneFlags.length) {
    const resWrap = document.createElement("div");
    resWrap.className = "decisions-resolved";

    const toggleBtn = document.createElement("button");
    toggleBtn.type = "button";
    toggleBtn.className = "resolved-toggle";
    toggleBtn.setAttribute("aria-expanded", String(railResolvedOpen));
    const lbl = document.createElement("span");
    lbl.textContent = `已核准（${doneFlags.length} 项）`;
    const chev = document.createElement("span");
    chev.setAttribute("aria-hidden", "true");
    chev.textContent = railResolvedOpen ? "－" : "＋";
    toggleBtn.append(lbl, chev);

    const listEl = document.createElement("div");
    listEl.className = "resolved-list";
    listEl.hidden = !railResolvedOpen;
    doneFlags.forEach((text) => listEl.appendChild(buildDecisionCard(text, flags)));

    toggleBtn.addEventListener("click", () => {
      railResolvedOpen = !railResolvedOpen;
      listEl.hidden = !railResolvedOpen;
      toggleBtn.setAttribute("aria-expanded", String(railResolvedOpen));
      chev.textContent = railResolvedOpen ? "－" : "＋";
    });

    resWrap.append(toggleBtn, listEl);
    box.appendChild(resWrap);
  }
}

function renderRail() {
  const ver = state.bundle?.drafts?.[state.channel];
  const flags = ver?.payload?.review_flags || [];
  renderDecisionLists(flags);
  updateRailState(flags);

  // 自动预处理记录（语音纠偏 / 脱敏）
  const canon = state.bundle?.canonical?.payload || {};
  const doneItems = [];
  (state.bundle?.asr_corrections || []).forEach((c) => {
    doneItems.push(`语音纠错：${c.wrong} → ${c.correct}`);
  });
  (state.bundle?.privacy_entities || []).forEach((p) => {
    doneItems.push(`脱敏线索：${p.value}（${p.action}）`);
  });
  (canon.asr_corrections_applied || []).forEach((c) => {
    doneItems.push(`已应用纠错：${c.wrong} → ${c.correct}`);
  });
  const doneBox = $("#doneBox");
  doneBox.hidden = !doneItems.length;
  const list = $("#doneList");
  list.textContent = "";
  doneItems.slice(0, 40).forEach((t) => {
    const p = document.createElement("p");
    p.className = "done-item";
    p.textContent = t;
    list.appendChild(p);
  });

  const toggle = $("#doneToggle");
  toggle.onclick = () => {
    const open2 = list.hidden;
    list.hidden = !open2;
    toggle.setAttribute("aria-expanded", String(open2));
    $("#doneChev").textContent = open2 ? "－" : "＋";
  };

  // 右栏：策略拆解与自动护盾（适配 X 等无独立图文面板的渠道，及全局速览）
  const briefBox = $("#railBrief");
  if (briefBox) {
    const brief = ver?.payload?.strategy_brief;
    briefBox.textContent = "";
    if (brief && (brief.reference_title || (brief.auto_shields || []).length)) {
      briefBox.hidden = false;
      const card = document.createElement("div");
      card.className = "brief-card brief-card--rail";
      const head = document.createElement("div");
      head.className = "brief-head";
      const titleEl = document.createElement("span");
      titleEl.className = "brief-title";
      titleEl.textContent = "方案拆解 & 护盾";
      head.appendChild(titleEl);
      if (brief.format_tag) {
        const tag = document.createElement("span");
        tag.className = "brief-tag";
        tag.textContent = brief.format_tag;
        head.appendChild(tag);
      }
      card.appendChild(head);

      if (brief.reference_title) {
        const r = document.createElement("p");
        r.className = "brief-row";
        const st = document.createElement("strong");
        st.textContent = "标杆：";
        r.append(st, document.createTextNode(brief.reference_title));
        if (brief.reference_url) {
          const a = document.createElement("a");
          a.className = "insp-link brief-ext";
          a.href = brief.reference_url;
          a.target = "_blank";
          a.rel = "noopener noreferrer";
          a.textContent = "原帖 ↗";
          r.append(" ", a);
        }
        card.appendChild(r);
      }
      if (brief.hook_rationale) {
        const hk = document.createElement("p");
        hk.className = "brief-row";
        const st = document.createElement("strong");
        st.textContent = "切入：";
        hk.append(st, document.createTextNode(brief.hook_rationale));
        card.appendChild(hk);
      }
      const shields = Array.isArray(brief.auto_shields) ? brief.auto_shields : [];
      if (shields.length) {
        const sw = document.createElement("div");
        sw.className = "brief-shields";
        shields.forEach((s) => {
          const sp = document.createElement("span");
          sp.className = "brief-shield";
          sp.textContent = `✓ ${s}`;
          sw.appendChild(sp);
        });
        card.appendChild(sw);
      }
      briefBox.appendChild(card);
    } else {
      briefBox.hidden = true;
    }
  }

  // 右栏：X (Twitter) 标杆参考案例库（含规划中「按此参考一键重写」设计按钮）
  const inspRail = $("#railInsp");
  if (inspRail) {
    inspRail.textContent = "";
    if (state.channel !== "x_twitter") {
      inspRail.hidden = true;
    } else {
      inspRail.hidden = false;
      const head = document.createElement("p");
      head.className = "chk-title";
      head.textContent = "X 标杆参考库";
      inspRail.appendChild(head);
      const listEl = document.createElement("div");
      listEl.className = "insp-list";
      listEl.textContent = "加载参考案例中…";
      inspRail.appendChild(listEl);

      const paintRailInsp = (items) => {
        if (state.channel !== "x_twitter") return;
        listEl.textContent = "";
        const filtered = (items || []).filter((it) => it.channel === "x_twitter");
        if (!filtered.length) {
          listEl.textContent = "暂无参考案例";
          return;
        }
        filtered.forEach((it) => {
          const row = document.createElement("div");
          row.className = "insp-card";
          const top = document.createElement("div");
          top.className = "insp-head";
          const left = document.createElement("div");
          left.className = "insp-badges";
          const per = document.createElement("span");
          per.className = "insp-persona";
          per.textContent = it.persona;
          left.appendChild(per);
          if (it.format_tag || it.metrics_badge) {
            const bd = document.createElement("span");
            bd.className = "insp-badge";
            bd.textContent = it.metrics_badge || it.format_tag;
            left.appendChild(bd);
          }
          top.appendChild(left);
          if (it.url) {
            const lk = document.createElement("a");
            lk.className = "insp-link";
            lk.href = it.url;
            lk.target = "_blank";
            lk.rel = "noopener noreferrer";
            lk.textContent = "原帖 ↗";
            top.appendChild(lk);
          }
          row.appendChild(top);

          const ttl = document.createElement("p");
          ttl.className = "insp-title";
          ttl.textContent = it.title;
          const hk = document.createElement("p");
          hk.className = "insp-meta";
          hk.textContent = `钩子：${it.hook_formula}`;
          row.append(ttl, hk);

          if (it.neg_pitfall) {
            const pf = document.createElement("p");
            pf.className = "insp-meta insp-meta--warn";
            pf.textContent = `避坑：${it.neg_pitfall}`;
            row.appendChild(pf);
          }

          const acts = document.createElement("div");
          acts.className = "insp-actions";
          const rwBtn = document.createElement("button");
          rwBtn.type = "button";
          rwBtn.className = "btn btn-sm insp-rewrite";
          rwBtn.title = "功能规划中：后续将支持按选定标杆一键重构本渠道方案";
          const soon = document.createElement("span");
          soon.className = "insp-soon";
          soon.textContent = "规划中";
          rwBtn.append(document.createTextNode("按此参考一键重写"), soon);
          rwBtn.addEventListener("click", () => {
            toast("「按此参考一键重写」功能规划中——当前初稿已默认融合本渠道实证标杆与合规避坑");
          });
          acts.appendChild(rwBtn);
          row.appendChild(acts);
          listEl.appendChild(row);
        });
      };

      if (railInspirationsCache) {
        paintRailInsp(railInspirationsCache);
      } else {
        api.inspirations("x_twitter")
          .then((res) => {
            railInspirationsCache = res.inspirations || [];
            paintRailInsp(railInspirationsCache);
          })
          .catch(() => {
            listEl.textContent = "参考库暂时不可用";
          });
      }
    }
  }
}

function updateRailState(flags) {
  const open = flags.filter((t) => !state.decisions[decisionKey(state.projectId, state.channel, t)]).length;
  const chKey = `${state.projectId || ""}:${state.channel || ""}`;
  const prevOpen = lastRailOpenCount.get(chKey);
  lastRailOpenCount.set(chKey, open);

  const count = $("#railCount");
  count.textContent = open > 0 ? `待核 ${open} 项` : "已核准 ✓";
  count.dataset.zero = String(open === 0);

  const checkAllBtn = $("#railCheckAll");
  if (checkAllBtn) {
    checkAllBtn.hidden = flags.length === 0;
    checkAllBtn.textContent = open > 0 ? "全部勾选" : "取消全选";
  }

  const fabCount = $("#railFabCount");
  const fab = $("#railFab");
  if (fabCount) fabCount.textContent = String(open);
  if (fab) fab.dataset.zero = String(open === 0);

  $("#railLede").textContent = open
    ? "点击条目可定位对应段落；核对后勾选即可。"
    : flags.length
    ? "当前渠道校对事项已全部核准，可随时导出。"
    : "当前渠道无额外人工校对项，已就绪。";

  // 导出按钮的禁用原因必须说清楚，否则看起来像坏了
  const btn = $("#exportBtn");
  const hint = $("#exportHint");
  btn.disabled = open > 0;
  btn.title = open > 0 ? `还有 ${open} 条待拍板，清空后才能导出` : "";
  hint.textContent = open > 0 ? `还有 ${open} 条待拍板，清空后才能导出` : "所有待拍板已核对";
  syncChannelStatusBadges();

  if (prevOpen !== undefined && prevOpen > 0 && open === 0) {
    [count, $("#publishBtn"), fab].forEach((node) => {
      if (!node) return;
      node.classList.remove("is-unlocked-pulse");
      void node.offsetWidth;
      node.classList.add("is-unlocked-pulse");
      setTimeout(() => node.classList.remove("is-unlocked-pulse"), 1300);
    });
    toast("本渠道待拍板项已全部核对，可以发布导出");
  }
}

/* ---------------- 发布层（独立于审稿） ---------------- */
function bindPublish() {
  $("#publishBtn").addEventListener("click", () => openPublish());
  $("#pubClose").addEventListener("click", closePublish);
  $("#pubMask").addEventListener("click", closePublish);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !$("#pubDrawer").hidden) closePublish();
  });

  $("#exportBtn").addEventListener("click", async () => {
    const btn = $("#exportBtn");
    btn.disabled = true;
    try {
      const ok = await flush();
      if (!ok) throw new Error("草稿保存失败");
      const res = await api.exportZip(state.projectId, {});
      const url = res.download_url;
      toast("发布包已生成", {
        label: "下载",
        run: () => window.open(url, "_blank"),
      });
      const bundle = await api.bundle(state.projectId);
      state.bundle.ledger = bundle.ledger;
      renderPublish();
    } catch (err) {
      toast(`导出失败：${err.message}`);
    } finally {
      btn.disabled = false;
      updateRailState(state.bundle?.drafts?.[state.channel]?.payload?.review_flags || []);
    }
  });
}

function openPublish() {
  renderPublish();
  $("#pubMask").hidden = false;
  $("#pubDrawer").hidden = false;
  $("#pubClose").focus();
}

function closePublish() {
  $("#pubMask").hidden = true;
  $("#pubDrawer").hidden = true;
}

function renderPublish() {
  const rows = $("#ledgerRows");
  const ledger = state.bundle?.ledger || [];
  const names = Object.fromEntries((state.specs?.channels || []).map((c) => [c.id, shortName(c)]));
  const drafts = state.bundle?.drafts || {};

  rows.textContent = "";
  if (!ledger.length) {
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = "这个项目还没有发布记录。";
    rows.appendChild(p);
    return;
  }

  ledger.forEach((item) => {
    const row = document.createElement("div");
    row.className = "pub-row";

    const name = document.createElement("span");
    name.className = "pub-name";
    name.textContent = names[item.channel] || item.channel;

    const d = drafts[item.channel];
    const blocks = d ? (d.payload.blocks || []).length : 0;
    const info = document.createElement("span");
    info.className = "pub-info num";
    info.textContent = d ? `${blocks} 块` : "无草稿";

    const sel = document.createElement("select");
    sel.className = "ledger-sel";
    sel.setAttribute("aria-label", `${name.textContent} 发布状态`);
    [
      ["DRAFT", "草稿"],
      ["PENDING_REVIEW", "待审"],
      ["EXPORTED", "已导出"],
      ["PUBLISHED", "已发布"],
      ["FAILED", "失败"],
    ].forEach(([val, text]) => {
      const opt = document.createElement("option");
      opt.value = val;
      opt.textContent = text;
      if (val === item.status) opt.selected = true;
      sel.appendChild(opt);
    });
    sel.addEventListener("change", async () => {
      try {
        const res = await api.ledger(state.projectId, item.channel, { status: sel.value });
        const i = state.bundle.ledger.findIndex((x) => x.channel === item.channel);
        if (i >= 0) state.bundle.ledger[i] = res.ledger_item;
        toast("发布状态已更新");
      } catch (err) {
        toast(`更新失败：${err.message}`);
        renderPublish();
      }
    });

    row.append(name, info, sel);
    rows.appendChild(row);
  });

  const open = Object.entries(state.decisions).filter(([k, v]) => v && k.startsWith(`${state.projectId}:`)).length;
  const total = (state.bundle?.drafts?.[state.channel]?.payload?.review_flags || []).length;
  $("#pubLede").textContent = `共 ${ledger.length} 个平台。当前渠道还有 ${total ? Math.max(0, total - open) : 0} 条待拍板。`;
}

/* ---------------- 全部项目弹层 ---------------- */
function positionAllProjectsPop(anchorEl) {
  const pop = $("#projPop");
  const r = anchorEl.getBoundingClientRect();
  const vh = window.innerHeight;
  const vw = window.innerWidth;
  const minTop = 64;
  const margin = 16;
  const maxPopH = Math.min(460, Math.max(220, vh - minTop - margin));

  pop.style.maxHeight = `${maxPopH}px`;
  pop.hidden = false;

  const popW = pop.offsetWidth || 360;
  const popH = Math.min(pop.offsetHeight || 360, maxPopH);
  let top;
  if (vh - r.bottom - margin >= popH) {
    top = r.bottom + 6;
  } else if (r.top - minTop - 8 >= popH) {
    top = r.top - popH - 6;
  } else {
    top = Math.max(minTop, vh - popH - margin);
  }
  const left = Math.min(vw - popW - margin, Math.max(margin, r.left));
  pop.style.left = `${left}px`;
  pop.style.top = `${top}px`;

  const scrollBox = $("#projList");
  if (scrollBox) scrollBox.scrollTop = 0;
}

$("#allProjectsBtn").addEventListener("click", (e) => {
  const pop = $("#projPop");
  if (!pop.hidden) {
    pop.hidden = true;
    return;
  }
  positionAllProjectsPop(e.currentTarget);
});
if ($("#projPopClose")) {
  $("#projPopClose").addEventListener("click", () => {
    $("#projPop").hidden = true;
  });
}
document.addEventListener("click", (e) => {
  const pop = $("#projPop");
  if (!pop.hidden && !e.target.closest("#projPop") && !e.target.closest("#allProjectsBtn")) {
    pop.hidden = true;
  }
});
document.addEventListener("keydown", (e) => {
  const pop = $("#projPop");
  if (e.key === "Escape" && pop && !pop.hidden) {
    pop.hidden = true;
  }
});

boot();
