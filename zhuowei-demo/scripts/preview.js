/* ============================================================
   预览：官网（后端渲染）+ 秀米（后端内联 HTML）
   前端不自己拼 HTML —— 预览与导出用同一份后端产物。
   风格（模板）在入口页就选定，这里不再提供切换：进了预览页才换风格等于让用户返工。
   ============================================================ */

import { api, getApiBase, resolveApiUrl } from "./api.js";
import { state } from "./state.js";
import { flush } from "./editor.js";

/**
 * 后端产物里的图片地址有三种形态，直接塞进 srcdoc 会裂：
 *   1. 相对路径 assets/logo.png —— 相对的是 iframe 自身 URL，不是站点根
 *   2. Windows 绝对路径 C:\...\var\storage\... —— 浏览器无法加载
 *   3. /api/... 或 https://... —— 原本就能用
 * 这里统一成站点根下的地址：注入 <base href="/">，并把本地绝对路径改写成 /var/storage/...
 */
export function prepareHtml(html) {
  let out = String(html || "");
  out = out.replace(/(src|href)="([A-Za-z]:[\\/][^"]+)"/g, (m, attr, p) => {
    const norm = p.replace(/\\/g, "/");
    const i = norm.indexOf("/var/storage/");
    return i >= 0 ? `${attr}="${norm.slice(i)}"` : m;
  });
  const base = getApiBase();
  if (base) {
    out = out.replace(/(src|href)="(\/(?:api|var)\/[^"]+)"/g, `$1="${base}$2"`);
  }
  if (/<base\s/i.test(out)) return out;
  if (/<head[^>]*>/i.test(out)) return out.replace(/<head[^>]*>/i, (m) => `${m}<base href="/">`);
  return `<base href="/">${out}`;
}

/* ---------------- 通用全屏网页预览弹窗 ---------------- */

let fullInitDone = false;
let fullViewport = "760";
let fullCallbacks = { onDownload: null, onImport: null };

export function initFullscreenWeb() {
  if (fullInitDone) return;
  const modal = document.getElementById("webFullModal");
  const closeBtn = document.getElementById("webFullClose");
  const vpSeg = document.getElementById("bVpSeg");
  const stage = document.getElementById("bStage");
  const dlBtn = document.getElementById("webFullDownload");
  const impBtn = document.getElementById("webFullImport");
  if (!modal || !stage) return;

  fullInitDone = true;
  if (closeBtn) closeBtn.addEventListener("click", closeFullscreenWeb);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !modal.hidden) closeFullscreenWeb();
  });
  if (vpSeg) {
    vpSeg.addEventListener("click", (e) => {
      const btn = e.target.closest(".seg-btn");
      if (!btn) return;
      fullViewport = btn.dataset.vp || "760";
      vpSeg.querySelectorAll(".seg-btn").forEach((x) => {
        x.setAttribute("aria-pressed", String(x.dataset.vp === fullViewport));
      });
      stage.dataset.vp = fullViewport;
    });
  }
  if (dlBtn) dlBtn.addEventListener("click", () => fullCallbacks.onDownload && fullCallbacks.onDownload());
  if (impBtn) impBtn.addEventListener("click", () => fullCallbacks.onImport && fullCallbacks.onImport());
}

export function openFullscreenWeb({
  title = "官网网页预览",
  html = "",
  showImport = false,
  downloadLabel = "下载",
  onDownload = null,
  onImport = null,
} = {}) {
  initFullscreenWeb();
  const modal = document.getElementById("webFullModal");
  const titleEl = document.getElementById("webFullTitle");
  const frameEl = document.getElementById("webFullFrame");
  const stageEl = document.getElementById("bStage");
  const dlBtn = document.getElementById("webFullDownload");
  const impBtn = document.getElementById("webFullImport");
  if (!modal || !frameEl) return;

  fullCallbacks = { onDownload, onImport };
  if (titleEl) titleEl.textContent = title;
  if (stageEl) stageEl.dataset.vp = fullViewport;
  frameEl.srcdoc = prepareHtml(html);
  if (dlBtn) {
    dlBtn.hidden = !onDownload;
    dlBtn.textContent = downloadLabel;
  }
  if (impBtn) impBtn.hidden = !showImport || !onImport;
  modal.hidden = false;
  document.body.classList.add("modal-open");
}

export function closeFullscreenWeb() {
  const modal = document.getElementById("webFullModal");
  if (!modal || modal.hidden) return;
  modal.hidden = true;
  document.body.classList.remove("modal-open");
}

const XIUMI_EDITOR_URL = "https://xiumi.us/studio/v5#/paper/for/new/cube/0";

let webCache = { key: "", res: null };
let xiumiCache = { key: "", res: null, dataUriKey: "", dataUriHtml: "", dataUriImgCount: 0, prefetchPromise: null };

export function resetPreviewCache() {
  webCache = { key: "", res: null };
  xiumiCache = { key: "", res: null, dataUriKey: "", dataUriHtml: "", dataUriImgCount: 0, prefetchPromise: null };
  const handoff = document.getElementById("xiumiVideoHandoff");
  if (handoff) {
    handoff.hidden = true;
    handoff.textContent = "";
  }
}

/* ---------------- 官网预览 ---------------- */

export function initWebPreview({ stage, frame, vpSeg, reload, note, toast }) {
  vpSeg.addEventListener("click", (e) => {
    const btn = e.target.closest(".seg-btn");
    if (!btn) return;
    state.viewport = btn.dataset.vp;
    syncSeg(vpSeg, "vp", state.viewport);
    stage.dataset.vp = state.viewport;
  });
  reload.addEventListener("click", () => loadWeb({ frame, note, toast, force: true }));
  stage.dataset.vp = state.viewport;
}

function syncSeg(seg, key, val) {
  if (!seg) return;
  seg.querySelectorAll(".seg-btn").forEach((b) => {
    b.setAttribute("aria-pressed", String(b.dataset[key] === val));
  });
}

export async function loadWeb({ frame, note, toast, force = false }) {
  if (!state.projectId) return;
  const verNo = state.bundle?.drafts?.website?.version_no || 0;
  const cacheKey = `${state.projectId}|${state.template}|v${verNo}`;
  if (!force && webCache.key === cacheKey && webCache.res && frame.srcdoc) {
    note.textContent = `内容来自已保存的官网草稿 · 视口 ${state.viewport}px`;
    return;
  }
  note.textContent = "正在生成官网预览…";
  const ok = await flush();
  if (!ok) {
    note.textContent = "草稿保存失败，预览仍是上一次保存的版本。";
    return;
  }
  try {
    let prevScrollY = 0;
    try {
      if (webCache.key.startsWith(`${state.projectId}|`)) {
        prevScrollY = frame.contentWindow?.scrollY || 0;
      }
    } catch {
      prevScrollY = 0;
    }
    const afterVerNo = state.bundle?.drafts?.website?.version_no || verNo;
    const afterKey = `${state.projectId}|${state.template}|v${afterVerNo}`;
    if (!force && webCache.key === afterKey && webCache.res && frame.srcdoc) {
      note.textContent = `内容来自已保存的官网草稿 · 视口 ${state.viewport}px`;
      return;
    }
    // 取 JSON 版 HTML 而不是 raw 直链：raw 直链的 base URL 是 /api/projects/{id}/webpage，
    // 里面相对路径的 assets/logo.png 会被解析成 /api/projects/{id}/assets/logo.png → 404。
    const res = await api.webpage(state.projectId, state.template);
    webCache = { key: afterKey, res };
    if (prevScrollY > 0) {
      frame.addEventListener(
        "load",
        () => {
          try {
            frame.contentWindow?.scrollTo(0, prevScrollY);
          } catch {
            /* ignore */
          }
        },
        { once: true }
      );
    }
    frame.removeAttribute("src");
    frame.srcdoc = prepareHtml(res.html);
    note.textContent = `内容来自已保存的官网草稿 · 视口 ${state.viewport}px`;
  } catch (err) {
    note.textContent = `预览失败：${err.message}`;
    toast(`预览失败：${err.message}`);
  }
}

/* ---------------- 秀米预览与直跳粘贴 ---------------- */

let xiumiOnExport = null;

function openXiumiTab(toast) {
  const win = window.open(XIUMI_EDITOR_URL, "_blank", "noopener,noreferrer");
  if (!win && toast) {
    toast("浏览器拦截了新窗口，请点右侧「打开秀米」", {
      label: "打开秀米 ↗",
      run: () => window.open(XIUMI_EDITOR_URL, "_blank", "noopener,noreferrer"),
    });
  }
  return !!win;
}

function renderVideoHandoffBar(videos, toast) {
  const box = document.getElementById("xiumiVideoHandoff");
  if (!box) return;
  if (!Array.isArray(videos) || !videos.length) {
    box.hidden = true;
    box.textContent = "";
    return;
  }
  box.hidden = false;
  box.textContent = "";

  const head = document.createElement("div");
  head.className = "xiumi-vh-head";
  const title = document.createElement("span");
  title.className = "xiumi-vh-title";
  title.textContent = `正文含 ${videos.length} 段原文视频：已随正文复制【视频上传位】虚线框，粘贴进秀米后请把下面视频上传替换：`;
  const closeBtn = document.createElement("button");
  closeBtn.type = "button";
  closeBtn.className = "icon-btn xiumi-vh-close";
  closeBtn.textContent = "✕";
  closeBtn.title = "收起";
  closeBtn.addEventListener("click", () => {
    box.hidden = true;
  });
  head.append(title, closeBtn);
  box.appendChild(head);

  const list = document.createElement("div");
  list.className = "xiumi-vh-list";
  videos.forEach((v) => {
    const row = document.createElement("div");
    row.className = "xiumi-vh-row";
    const lbl = document.createElement("span");
    lbl.className = "xiumi-vh-item-name";
    lbl.textContent = `视频 ${v.index} · ${v.title || v.numbered_filename}`;
    row.appendChild(lbl);

    if (v.has_local_file && v.download_url) {
      const dlUrl = resolveApiUrl(v.download_url);
      const a = document.createElement("a");
      a.className = "btn btn-sm btn-quiet";
      a.href = dlUrl;
      a.download = v.numbered_filename || `${v.index}_video.mp4`;
      a.textContent = `下载 ${v.numbered_filename || "视频 .mp4"}`;
      a.addEventListener("click", () => {
        xiumiOnExport?.({
          channel: "wechat",
          export_type: "wechat_video",
          title: `公众号原文视频 ${v.index}`,
          filename: a.download,
          download_url: dlUrl,
          summary: v.title || "",
        });
      });
      row.appendChild(a);
    } else if (v.source_url) {
      const srcSpan = document.createElement("span");
      srcSpan.className = "muted";
      srcSpan.textContent = `来源：${v.source_url}`;
      row.appendChild(srcSpan);
    } else {
      const tipSpan = document.createElement("span");
      tipSpan.className = "muted";
      tipSpan.textContent = "请在公众号/秀米后台选择本地视频上传";
      row.appendChild(tipSpan);
    }
    list.appendChild(row);
  });
  box.appendChild(list);

  const foot = document.createElement("div");
  foot.className = "xiumi-vh-foot";
  const goBtn = document.createElement("button");
  goBtn.type = "button";
  goBtn.className = "btn btn-sm btn-primary";
  goBtn.textContent = "已准备视频，前往秀米粘贴 ↗";
  goBtn.addEventListener("click", () => openXiumiTab(toast));
  foot.appendChild(goBtn);
  box.appendChild(foot);
}

export function initXiumiPreview({ view, themeSeg, vpSeg, stage, copyRich, copyMd, note, toast, onExport }) {
  xiumiOnExport = onExport || null;
  themeSeg.addEventListener("click", (e) => {
    const btn = e.target.closest(".seg-btn");
    if (!btn) return;
    state.theme = btn.dataset.theme;
    syncSeg(themeSeg, "theme", state.theme);
    loadXiumi({ view, note, toast });
  });

  if (vpSeg && stage) {
    vpSeg.addEventListener("click", (e) => {
      const btn = e.target.closest(".seg-btn");
      if (!btn) return;
      state.xiumiViewport = btn.dataset.xmvp || "677";
      syncSeg(vpSeg, "xmvp", state.xiumiViewport);
      stage.dataset.xmvp = state.xiumiViewport;
    });
    stage.dataset.xmvp = state.xiumiViewport || "677";
    syncSeg(vpSeg, "xmvp", state.xiumiViewport || "677");
  }

  copyRich.addEventListener("click", async () => {
    const wechatVer = state.bundle?.drafts?.wechat?.version_no || 0;
    const expectedKey = `${state.projectId}|${state.theme}|v${wechatVer}`;
    let html = view.dataset.rich || "";
    let imgCount = 0;
    let videos = xiumiCache.key === expectedKey ? (xiumiCache.res?.video_manifest || []) : [];

    if (xiumiCache.dataUriKey === expectedKey && xiumiCache.dataUriHtml) {
      html = xiumiCache.dataUriHtml;
      imgCount = xiumiCache.dataUriImgCount || 0;
    } else if (state.projectId) {
      try {
        const resWithImg = await api.xiumi(state.projectId, state.theme, "data_uri");
        if (resWithImg && resWithImg.rich_html) {
          html = resWithImg.rich_html;
          imgCount = (resWithImg.stats && resWithImg.stats.images_embedded) || 0;
          if (!videos.length && Array.isArray(resWithImg.video_manifest)) {
            videos = resWithImg.video_manifest;
          }
          xiumiCache.dataUriKey = expectedKey;
          xiumiCache.dataUriHtml = html;
          xiumiCache.dataUriImgCount = imgCount;
        }
      } catch {
        /* 回退使用当前预览 HTML */
      }
    }
    if (!html) return toast("还没有可复制的内容");

    let copied = false;
    try {
      await navigator.clipboard.write([
        new ClipboardItem({
          "text/html": new Blob([html], { type: "text/html" }),
          "text/plain": new Blob([view.textContent || ""], { type: "text/plain" }),
        }),
      ]);
      copied = true;
    } catch {
      const r = document.createRange();
      r.selectNodeContents(view);
      const sel = getSelection();
      sel.removeAllRanges();
      sel.addRange(r);
      copied = document.execCommand("copy");
      sel.removeAllRanges();
    }

    if (!copied) {
      return toast("复制失败，请手动在预览区全选复制");
    }

    if (videos.length > 0) {
      renderVideoHandoffBar(videos, toast);
      toast(`正文与 ${videos.length} 个【视频上传位】已复制，请先下载视频再点「前往秀米粘贴」`);
    } else {
      openXiumiTab(toast);
      toast(
        imgCount > 0
          ? `已复制 ${imgCount} 张内嵌图片排版并打开秀米，在秀米里按 Ctrl+V 直接粘贴`
          : "已复制排版并打开秀米，在秀米里按 Ctrl+V 直接粘贴"
      );
    }
    xiumiOnExport?.({
      channel: "wechat",
      export_type: "xiumi_rich_copy",
      title: "秀米富文本排版复制",
      size_bytes: html.length,
      summary: `主题 ${state.theme || "cyber_zen_clean"} · 内嵌图片 ${imgCount} 张${videos.length ? ` · 含 ${videos.length} 段视频` : ""}`,
    });
  });

  copyMd.addEventListener("click", async () => {
    const md = view.dataset.md || "";
    if (!md) return toast("还没有可复制的内容");
    try {
      await navigator.clipboard.writeText(md);
      toast("已复制 Markdown");
      xiumiOnExport?.({
        channel: "wechat",
        export_type: "wechat_markdown",
        title: "公众号 Markdown 复制",
        size_bytes: md.length,
        summary: "秀米导入 Markdown 原文",
      });
    } catch {
      toast("浏览器不允许写剪贴板");
    }
  });
}

export async function loadXiumi({ view, note, toast, force = false }) {
  if (!state.projectId) return;
  const verNo = state.bundle?.drafts?.wechat?.version_no || 0;
  const cacheKey = `${state.projectId}|${state.theme}|v${verNo}`;
  if (!force && xiumiCache.key === cacheKey && xiumiCache.res && view.innerHTML) {
    const res = xiumiCache.res;
    const stats = res.stats || {};
    const imgs = stats.images_embedded ?? 0;
    note.textContent = `主题：${res.theme_name} · 内联样式安全：${
      stats.inline_style_safe ? "是" : "否"
    } · 内嵌图片 ${imgs} 张${imgs === 0 ? "（图片以图位槽单独提供）" : ""}`;
    return;
  }
  note.textContent = "正在生成秀米预览…";
  const ok = await flush();
  if (!ok) {
    note.textContent = "草稿保存失败，预览仍是上一次保存的版本。";
    return;
  }
  try {
    const afterVerNo = state.bundle?.drafts?.wechat?.version_no || verNo;
    const afterKey = `${state.projectId}|${state.theme}|v${afterVerNo}`;
    if (!force && xiumiCache.key === afterKey && xiumiCache.res && view.innerHTML) {
      return;
    }
    const res = await api.xiumi(state.projectId, state.theme);
    const html = res.rich_html || "";
    view.dataset.rich = html;
    view.dataset.md = res.xiumi_import_markdown || "";
    view.innerHTML = html;
    xiumiCache = {
      key: afterKey,
      res,
      dataUriKey: xiumiCache.dataUriKey === afterKey ? afterKey : "",
      dataUriHtml: xiumiCache.dataUriKey === afterKey ? xiumiCache.dataUriHtml : "",
      dataUriImgCount: xiumiCache.dataUriKey === afterKey ? xiumiCache.dataUriImgCount : 0,
      prefetchPromise: null,
    };

    const videos = res.video_manifest || [];
    if (videos.length > 0) {
      renderVideoHandoffBar(videos, toast);
    } else {
      const box = document.getElementById("xiumiVideoHandoff");
      if (box) box.hidden = true;
    }

    // 静默预热 data_uri 版 HTML，避免用户点「一键复制并前往秀米」时异步等待被弹窗拦截
    const pidSnap = state.projectId;
    const themeSnap = state.theme;
    api
      .xiumi(pidSnap, themeSnap, "data_uri")
      .then((resImg) => {
        if (xiumiCache.key === afterKey && resImg?.rich_html) {
          xiumiCache.dataUriKey = afterKey;
          xiumiCache.dataUriHtml = resImg.rich_html;
          xiumiCache.dataUriImgCount = (resImg.stats && resImg.stats.images_embedded) || 0;
        }
      })
      .catch(() => {});

    const stats = res.stats || {};
    const imgs = stats.images_embedded ?? 0;
    note.textContent = `主题：${res.theme_name} · 内联样式安全：${
      stats.inline_style_safe ? "是" : "否"
    } · 内嵌图片 ${imgs} 张${imgs === 0 ? "（图片以图位槽单独提供）" : ""}`;
  } catch (err) {
    note.textContent = `秀米预览失败：${err.message}`;
    toast(`秀米预览失败：${err.message}`);
  }
}

/* ---------------- 选项填充 ---------------- */

export function fillTemplateSeg(seg, templates, current, key = "tpl") {
  seg.textContent = "";
  Object.entries(templates || {}).forEach(([id, t]) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "seg-btn";
    btn.dataset[key] = id;
    btn.textContent = (t && t.name) || id;
    btn.setAttribute("aria-pressed", String(id === current));
    seg.appendChild(btn);
  });
}

export function fillThemeSeg(seg, themes, current, pairedId = "") {
  seg.textContent = "";
  (themes || []).forEach((t) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "seg-btn";
    btn.dataset.theme = t.id;
    const rec = pairedId && t.id === pairedId ? " · 推荐" : "";
    btn.textContent = (t.name || t.id) + rec;
    btn.title = t.description || "";
    btn.setAttribute("aria-pressed", String(t.id === current));
    seg.appendChild(btn);
  });
}
