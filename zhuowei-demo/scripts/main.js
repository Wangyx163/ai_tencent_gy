/* ============================================================
   主入口：入口页 / 审稿工作区 / 直转网页 / 发布层
   ------------------------------------------------------------
   导航模型：只有三个「屏」（home / work / conv），顶栏不放任何路径切换。
   A 与 B 的区别只体现在入口页的两个不同入口上，用户不需要理解「路径」这个概念。
   ============================================================ */

import {
  api,
  fileToText,
  getApiBase,
  setApiBase,
  getAccessToken,
  setAccessToken,
  resolveApiUrl,
} from "./api.js";
import { state, decisionKey, WEB_STYLES } from "./state.js";
import { initEditor, setDraft, flush, isDirty, save, locateBlockByText } from "./editor.js";
import { initWebPreview, initXiumiPreview, loadWeb, loadXiumi, fillThemeSeg, initFullscreenWeb, openFullscreenWeb, resetPreviewCache } from "./preview.js";
import { initPostPreview, renderPost, exportChannelAssets } from "./postview.js";
import { initConvert } from "./pathb.js";
import { initCover, resetCover, renderCoverBar, ensureAutoAiCoverForPreview } from "./cover.js";
import { liveProgress } from "./progress.js";
import { iconSvg, setBtnIconLabel } from "./icons.js";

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
  if (chip) chip.dataset.state = kind;
  const label = {
    clean: "未改动",
    dirty: "有改动",
    saving: "保存中…",
    saved: "已保存",
    error: "保存失败",
  }[kind] || kind;
  const saveText = $("#saveText");
  if (saveText) saveText.textContent = kind === "error" && msg ? `${label}：${msg}` : label;
  const saveNowBtn = $("#saveNowBtn");
  if (saveNowBtn) {
    saveNowBtn.disabled = kind === "saving";
    saveNowBtn.dataset.dirty = String(kind === "dirty" || kind === "error");
    saveNowBtn.textContent =
      kind === "saving"
        ? "保存中…"
        : kind === "dirty"
        ? "有改动 · 保存"
        : kind === "error"
        ? "保存失败 · 重试"
        : kind === "saved"
        ? "已保存"
        : "立即保存";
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
          const filename = `${(res.title || "官网网页").slice(0, 36)}.html`;
          const blob = new Blob([html], { type: "text/html;charset=utf-8" });
          const a = document.createElement("a");
          a.href = URL.createObjectURL(blob);
          a.download = filename;
          a.click();
          URL.revokeObjectURL(a.href);
          toast("已下载官网 HTML");
          logExportRecord({
            channel: "website",
            export_type: "website_html",
            title: "官网文章网页 (.html)",
            filename,
            size_bytes: html.length,
            summary: `内容风格 ${state.template}`,
          });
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
    onExport: logExportRecord,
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
    onExport: logExportRecord,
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

  bindApiConnector();

  await connectBackend({ quietOnFail: false });
  document.body.classList.add("is-ready");
}

function updateApiConnectUi({ connected, errorMsg = "" } = {}) {
  const topBtn = $("#apiConnectTopBtn");
  const card = $("#apiConnectCard");
  const sub = $("#apiConnectSub");
  const baseIn = $("#apiBaseInput");
  const tokIn = $("#apiTokenInput");
  const base = getApiBase();

  if (baseIn) baseIn.value = base;
  if (tokIn) tokIn.value = getAccessToken();

  if (topBtn) {
    // 本地/魔搭同源且已连通时不打扰界面；跨域直连或断连时显示轻量入口
    topBtn.hidden = Boolean(connected && !base);
    topBtn.dataset.connected = String(Boolean(connected));
    topBtn.textContent = connected
      ? base
        ? "已连魔搭后端"
        : "后端已连接"
      : "连接后端";
  }
  if (card) {
    card.dataset.connected = String(Boolean(connected));
    if (!connected && state.screen === "home") {
      card.hidden = false;
    }
  }
  if (sub) {
    if (connected) {
      sub.textContent = base
        ? `已连接魔搭后端：${base}（支持大文件上传、实时预览与打包导出）`
        : "已连接同源后端服务。";
    } else if (errorMsg) {
      sub.textContent = `暂未连上后端（${errorMsg}）。请填写魔搭创空间直链（如 https://owner-space.ms.show）并点「连接并测试」。`;
    }
  }
}

async function connectBackend({ quietOnFail = false } = {}) {
  try {
    const [health, specs] = await Promise.all([api.health(), api.specs()]);
    state.health = health;
    state.specs = specs;
    fillThemeSeg($("#themeSeg"), health.themes || [], state.theme);
    await loadProjects();
    updateApiConnectUi({ connected: true });
    return true;
  } catch (err) {
    updateApiConnectUi({ connected: false, errorMsg: err.message });
    if (!quietOnFail) {
      toast(`后端未连接：${err.message}`);
    }
    return false;
  }
}

function bindApiConnector() {
  const topBtn = $("#apiConnectTopBtn");
  const card = $("#apiConnectCard");
  const closeBtn = $("#apiConnectCloseBtn");
  const saveBtn = $("#apiConnectSaveBtn");
  const resetBtn = $("#apiConnectResetBtn");
  const baseIn = $("#apiBaseInput");
  const tokIn = $("#apiTokenInput");

  topBtn?.addEventListener("click", () => {
    if (!card) return;
    if (state.screen !== "home") {
      setScreen("home");
    }
    card.hidden = !card.hidden;
    if (!card.hidden) baseIn?.focus();
  });
  closeBtn?.addEventListener("click", () => {
    if (card) card.hidden = true;
  });
  saveBtn?.addEventListener("click", async () => {
    const rawUrl = (baseIn?.value || "").trim();
    const norm = setApiBase(rawUrl);
    setAccessToken(tokIn?.value || "");
    if (baseIn) baseIn.value = norm;
    saveBtn.disabled = true;
    saveBtn.textContent = "连接中…";
    try {
      const ok = await connectBackend({ quietOnFail: true });
      if (ok) {
        if (card) card.hidden = true;
        toast(norm ? `已连接魔搭后端：${norm}` : "已连接同源后端");
      } else {
        toast("连接失败：请确认魔搭创空间已启动为 Running 状态且地址可公网访问");
      }
    } finally {
      saveBtn.disabled = false;
      saveBtn.textContent = "连接并测试";
    }
  });
  resetBtn?.addEventListener("click", async () => {
    setApiBase("");
    setAccessToken("");
    if (baseIn) baseIn.value = "";
    if (tokIn) tokIn.value = "";
    const ok = await connectBackend({ quietOnFail: true });
    if (ok && card) card.hidden = true;
    toast(ok ? "已切回同源后端" : "已重置地址，请填写可用的魔搭后端地址");
  });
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
    closeExportHistory();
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
      renderPublish();
      toast(nextVal ? "已一键拍板本渠道全部核对项" : "已撤销本渠道全部拍板");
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
  const visibleThemeIds = new Set((state.health?.themes || []).map((t) => t.id));
  let initialTheme = bundle.project?.preferred_xiumi_theme || styleMap.default || "cyber_zen_clean";
  if (visibleThemeIds.size && !visibleThemeIds.has(initialTheme)) {
    initialTheme = visibleThemeIds.has(styleMap.default) ? styleMap.default : "cyber_zen_clean";
  }
  state.theme = initialTheme;
  fillThemeSeg($("#themeSeg"), state.health?.themes || [], state.theme, styleMap.paired || "");

  state.bundle.exports = Array.isArray(bundle.exports) ? bundle.exports : [];
  resetCover();
  renderChannels();
  loadChannel(state.channel);
  renderPublish();
  syncExportHistoryBadge();
  setScreen("work");
}

function syncStyleSeg() {
  $$("#styleSeg .style-chip").forEach((b) => {
    b.setAttribute("aria-checked", String(b.dataset.tpl === state.template));
  });
  const cur = WEB_STYLES.find((s) => s.id === state.template);
  const pv = $("#pvStyle");
  if (pv && cur) {
    pv.textContent = `风格 · ${cur.name}`;
    pv.title = "可在入口页切换内容风格";
  }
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
  x_twitter: "post",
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
  if (view !== "post") {
    $("#panePost")?.querySelectorAll("audio").forEach((a) => a.pause());
  }

  // 全屏预览唯一入口收口在官网工具栏右侧 #workFullBtn；顶部保留 hidden 兼容钩子
  const qFull = $("#workQuickFull");
  if (qFull) qFull.hidden = true;
  const coverBar = $("#coverBar");
  if (coverBar) {
    const showCover =
      (state.channel === "website" && view === "web") ||
      (state.channel === "wechat" && view === "xiumi");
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
    chev.className = "ui-ico-wrap";
    chev.setAttribute("aria-hidden", "true");
    chev.innerHTML = iconSvg(railResolvedOpen ? "chevron-up" : "chevron-down", 13);
    toggleBtn.append(lbl, chev);

    const listEl = document.createElement("div");
    listEl.className = "resolved-list";
    listEl.hidden = !railResolvedOpen;
    doneFlags.forEach((text) => listEl.appendChild(buildDecisionCard(text, flags)));

    toggleBtn.addEventListener("click", () => {
      railResolvedOpen = !railResolvedOpen;
      listEl.hidden = !railResolvedOpen;
      toggleBtn.setAttribute("aria-expanded", String(railResolvedOpen));
      chev.innerHTML = iconSvg(railResolvedOpen ? "chevron-up" : "chevron-down", 13);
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
  if ($("#doneChev")) $("#doneChev").innerHTML = iconSvg(list.hidden ? "chevron-down" : "chevron-up", 14);
  toggle.onclick = () => {
    const open2 = list.hidden;
    list.hidden = !open2;
    toggle.setAttribute("aria-expanded", String(open2));
    $("#doneChev").innerHTML = iconSvg(open2 ? "chevron-up" : "chevron-down", 14);
  };

  // X 已有中栏独立工作台（含标杆参考库），右栏保持干净审校核对清单
  const inspRail = $("#railInsp");
  if (inspRail) {
    inspRail.textContent = "";
    inspRail.hidden = true;
  }
}

function updateRailState(flags) {
  const open = flags.filter((t) => !state.decisions[decisionKey(state.projectId, state.channel, t)]).length;
  const chKey = `${state.projectId || ""}:${state.channel || ""}`;
  const prevOpen = lastRailOpenCount.get(chKey);
  lastRailOpenCount.set(chKey, open);

  const count = $("#railCount");
  count.textContent = open > 0 ? `待核 ${open} 项` : "已核准";
  count.dataset.zero = String(open === 0);

  const railBar = $("#railBar");
  const railProgFill = $("#railProgFill");
  const checkAllBtn = $("#railCheckAll");
  if (railBar) railBar.hidden = flags.length === 0;
  if (railProgFill) {
    const pct = flags.length ? Math.round(((flags.length - open) / flags.length) * 100) : 100;
    railProgFill.style.width = `${pct}%`;
  }
  if (checkAllBtn) {
    checkAllBtn.hidden = flags.length === 0;
    setBtnIconLabel(checkAllBtn, open > 0 ? "check" : "undo", open > 0 ? "一键拍板" : "撤销拍板", { size: 13 });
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

/* ---------------- 发布层 & 导出历史 ---------------- */
const EXPORT_TYPE_LABELS = {
  publish_zip: "全渠道发布包 (.zip)",
  channel_zip: "单渠道发布包 (.zip)",
  xiumi_rich_copy: "秀米富文本复制",
  wechat_markdown: "公众号 Markdown",
  wechat_video: "公众号原文视频",
  website_html: "官网网页 HTML",
  xhs_card_png: "小红书单页 PNG",
  xhs_cards_zip: "小红书图文套包 (.zip)",
  ig_card_png: "Instagram 单页 PNG",
  ig_carousel_zip: "Instagram 轮播包 (.zip)",
  reel_bundle_zip: "短视频 9:16 视觉包 (.zip)",
  audio_voiceover: "情感配音音频",
  srt_subtitles: "时间轴字幕 (.srt)",
};

function triggerDownload(url, filename = "") {
  if (!url) return;
  const a = document.createElement("a");
  a.href = resolveApiUrl(url);
  if (filename) a.download = filename;
  a.style.display = "none";
  document.body.appendChild(a);
  a.click();
  a.remove();
}

function formatSize(bytes) {
  const n = Number(bytes || 0);
  if (!n) return "";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(2)} MB`;
}

function channelDisplayName(channelId) {
  if (!channelId || channelId === "all") return "全平台合集";
  const spec = (state.specs?.channels || []).find((c) => c.id === channelId);
  return spec ? shortName(spec) : channelId;
}

function syncExportHistoryBadge() {
  const badge = $("#exportHistoryCount");
  if (!badge) return;
  const count = (state.bundle?.exports || []).length;
  badge.hidden = count === 0;
  badge.textContent = String(count);
}

async function logExportRecord(entry) {
  const pid = state.projectId;
  if (!pid || !entry) return;
  try {
    const res = await api.recordExport(pid, entry);
    if (res?.export && state.projectId === pid && state.bundle) {
      const list = Array.isArray(state.bundle.exports) ? state.bundle.exports : [];
      state.bundle.exports = [res.export, ...list];
      syncExportHistoryBadge();
      if (!$("#expHistDrawer")?.hidden) renderExportHistory();
    }
  } catch (_) {
    /* 记录导出历史不阻塞下载 */
  }
}

function renderExportHistory() {
  const listEl = $("#expHistList");
  const footNote = $("#expHistFootNote");
  if (!listEl) return;
  const items = state.bundle?.exports || [];
  listEl.textContent = "";
  if (footNote) {
    footNote.textContent = items.length ? `累计 ${items.length} 条导出记录` : "暂无导出记录";
  }

  if (!items.length) {
    const empty = document.createElement("div");
    empty.className = "exphist-empty";
    empty.textContent = "目前还没有导出记录。只有当你在工作台、预览页或发布抽屉真正执行「导出 / 下载 / 复制到秀米」之后，记录才会出现在这里。";
    listEl.appendChild(empty);
    return;
  }

  items.forEach((rec) => {
    const card = document.createElement("div");
    card.className = "exphist-item";

    const head = document.createElement("div");
    head.className = "exphist-head";
    const chPill = document.createElement("span");
    chPill.className = "exphist-chan";
    chPill.textContent = channelDisplayName(rec.channel);
    const timeEl = document.createElement("span");
    timeEl.className = "exphist-time num";
    timeEl.textContent = String(rec.created_at || "").slice(0, 19).replace("T", " ");
    head.append(chPill, timeEl);

    const titleEl = document.createElement("p");
    titleEl.className = "exphist-title";
    titleEl.textContent = rec.title || EXPORT_TYPE_LABELS[rec.export_type] || rec.export_type;

    const metaParts = [EXPORT_TYPE_LABELS[rec.export_type] || rec.export_type];
    if (rec.filename) metaParts.push(rec.filename);
    const sz = formatSize(rec.size_bytes);
    if (sz) metaParts.push(sz);
    if (rec.summary) metaParts.push(rec.summary);

    const metaEl = document.createElement("p");
    metaEl.className = "exphist-meta";
    metaEl.textContent = metaParts.join(" · ");

    card.append(head, titleEl, metaEl);

    if (rec.download_url) {
      const foot = document.createElement("div");
      foot.className = "exphist-foot";
      const dl = document.createElement("button");
      dl.type = "button";
      dl.className = "btn btn-sm btn-quiet";
      dl.textContent = "重新下载";
      dl.addEventListener("click", () => {
        triggerDownload(rec.download_url, rec.filename || "");
        toast(`已重新触发下载：${rec.filename || rec.title}`);
      });
      foot.appendChild(dl);
      card.appendChild(foot);
    }

    listEl.appendChild(card);
  });
}

async function openExportHistory() {
  closePublish();
  if (state.projectId) {
    try {
      const res = await api.exports(state.projectId);
      if (state.bundle && Array.isArray(res?.exports)) {
        state.bundle.exports = res.exports;
        syncExportHistoryBadge();
      }
    } catch (_) {
      /* 使用本地缓存 */
    }
  }
  renderExportHistory();
  $("#expHistMask").hidden = false;
  $("#expHistDrawer").hidden = false;
  $("#expHistClose").focus();
}

function closeExportHistory() {
  if ($("#expHistMask")) $("#expHistMask").hidden = true;
  if ($("#expHistDrawer")) $("#expHistDrawer").hidden = true;
}

function bindPublish() {
  $("#publishBtn").addEventListener("click", () => openPublish());
  $("#pubClose").addEventListener("click", closePublish);
  $("#pubMask").addEventListener("click", closePublish);
  $("#exportHistoryBtn")?.addEventListener("click", () => openExportHistory());
  $("#expHistClose")?.addEventListener("click", closeExportHistory);
  $("#expHistMask")?.addEventListener("click", closeExportHistory);
  $("#pubToHistoryBtn")?.addEventListener("click", () => openExportHistory());
  $("#expHistToPubBtn")?.addEventListener("click", () => {
    closeExportHistory();
    openPublish();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    if (!$("#pubDrawer")?.hidden) closePublish();
    if (!$("#expHistDrawer")?.hidden) closeExportHistory();
  });

  $("#exportBtn").addEventListener("click", async () => {
    const btn = $("#exportBtn");
    btn.disabled = true;
    try {
      const ok = await flush();
      if (!ok) throw new Error("草稿保存失败");
      const res = await api.exportZip(state.projectId, {});
      const url = res.download_url;
      triggerDownload(url, res.export_record?.filename || "");
      const bundle = await api.bundle(state.projectId);
      state.bundle.ledger = bundle.ledger;
      state.bundle.exports = Array.isArray(bundle.exports) ? bundle.exports : state.bundle.exports;
      syncExportHistoryBadge();
      renderPublish();
      toast("发布包已生成并开始下载", {
        label: "查看导出历史",
        run: () => openExportHistory(),
      });
    } catch (err) {
      toast(`导出失败：${err.message}`);
    } finally {
      btn.disabled = false;
      updateRailState(state.bundle?.drafts?.[state.channel]?.payload?.review_flags || []);
    }
  });
}

function openPublish() {
  closeExportHistory();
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

    const expOneBtn = document.createElement("button");
    expOneBtn.type = "button";
    expOneBtn.className = "btn btn-sm btn-quiet pub-row-exp";
    expOneBtn.textContent = "导出";
    expOneBtn.disabled = !d;
    expOneBtn.title = d ? `单独导出「${name.textContent}」发布包 (.zip)` : "请先在左侧点击生成该渠道草稿";
    expOneBtn.addEventListener("click", async () => {
      expOneBtn.disabled = true;
      try {
        const ok = await flush();
        if (!ok) throw new Error("草稿保存失败");
        if (["xiaohongshu", "instagram", "douyin", "tiktok"].includes(item.channel)) {
          const expEntry = exportChannelAssets(item.channel);
          if (!expEntry) throw new Error("未找到可导出的卡片资产");
          await api.ledger(state.projectId, item.channel, { status: "EXPORTED" });
          await logExportRecord(expEntry);
          const bundle = await api.bundle(state.projectId);
          state.bundle.ledger = bundle.ledger;
          renderPublish();
          toast(`已打包导出「${name.textContent}」成套素材 (.zip)`, {
            label: "导出历史",
            run: () => openExportHistory(),
          });
        } else {
          const res = await api.exportZip(state.projectId, { channels: [item.channel] });
          triggerDownload(res.download_url, res.export_record?.filename || "");
          const bundle = await api.bundle(state.projectId);
          state.bundle.ledger = bundle.ledger;
          state.bundle.exports = Array.isArray(bundle.exports) ? bundle.exports : state.bundle.exports;
          syncExportHistoryBadge();
          renderPublish();
          toast(`已导出「${name.textContent}」发布包`, {
            label: "导出历史",
            run: () => openExportHistory(),
          });
        }
      } catch (err) {
        toast(`导出失败：${err.message}`);
        expOneBtn.disabled = !d;
      }
    });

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

    row.append(name, info, expOneBtn, sel);
    rows.appendChild(row);
  });

  const curFlags = state.bundle?.drafts?.[state.channel]?.payload?.review_flags || [];
  const open = curFlags.filter((t) => !state.decisions[decisionKey(state.projectId, state.channel, t)]).length;
  $("#pubLede").textContent = `共 ${ledger.length} 个平台。当前渠道还有 ${open} 条待拍板。`;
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
