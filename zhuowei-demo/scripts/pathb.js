/* ============================================================
   成熟文章直转官网网页（无损保真）
   ------------------------------------------------------------
   输入是一个统一投放区：拖文件 / 选文件 / 粘贴，格式由机器识别。
   用户不该先判断「我这份是哪种格式」—— 那是机器的事。
   ============================================================ */

import { api, fileToBase64, fileToText, resolveApiUrl } from "./api.js";
import { state } from "./state.js";
import { openFullscreenWeb, closeFullscreenWeb } from "./preview.js";
import { liveProgress } from "./progress.js";

const $ = (s, r = document) => r.querySelector(s);

const DEMO_HTML = `<section style="font-family:-apple-system,'PingFang SC',sans-serif;font-size:15px;line-height:1.8;color:#2b303a;">
<h2 style="font-size:18px;color:#1d5b8c;border-left:4px solid #1d5b8c;padding-left:8px;">夜间陪护的三个观察</h2>
<p>家长普遍反映，<strong>睡眠期发作</strong>最难察觉。摄像头常开，但动作幅度小时并不报警。</p>
<p>一位家长说：<span style="color:#8a560c;">“只要他睡觉，我们就会派一个人陪着。”</span></p>
<ul><li>记录体温、心率与血氧</li><li>异常时手机与设备同时提醒</li><li>复诊时把记录给医生看</li></ul>
<table style="width:100%;border-collapse:collapse;"><tr><th style="border:1px solid #ccc;padding:6px;">项目</th><th style="border:1px solid #ccc;padding:6px;">现状</th></tr><tr><td style="border:1px solid #ccc;padding:6px;">体温</td><td style="border:1px solid #ccc;padding:6px;">手动测量</td></tr></table>
</section>`;

const FMT_LABEL = {
  wechat_url: "微信公众号链接",
  xiumi_html: "秀米 / 公众号富文本",
  markdown: "Markdown",
  docx: "Word 文档",
};

const FMT_ORDER = ["xiumi_html", "markdown", "wechat_url", "docx"];

export function initConvert({ toast, onImported }) {
  const drop = $("#convDrop");
  const fileInput = $("#convFileInput");
  const paste = $("#convPaste");
  const status = $("#bStatus");
  const out = $("#bOut");
  const fid = $("#fid");
  const sumTitle = $("#bSumTitle");
  const sumLead = $("#bSumLead");
  const footNote = $("#bFootNote");
  const convertBtn = $("#convertBtn");
  const detect = $("#convDetect");
  const detectValue = $("#detectValue");
  const empty = $("#convEmpty");
  const filled = $("#convFilled");
  const fileLabel = $("#convFile");
  const b = state.b;

  const refresh = () => {
    const hasPaste = (paste.textContent || "").trim().length > 0 || (paste.innerHTML || "").includes("<");
    const hasFile = !!b.docx || !!b.fileName;
    convertBtn.disabled = !(hasPaste || hasFile);
    empty.hidden = hasFile;
    filled.hidden = !hasFile;
    if (hasFile) fileLabel.textContent = b.docx ? b.docx.name : b.fileName;
    detect.hidden = !b.fmt;
    if (b.fmt) {
      detectValue.textContent = FMT_LABEL[b.fmt] || b.fmt;
      detect.dataset.auto = String(b.fmtAuto);
    }
  };

  /* ---- 格式识别 ---- */
  const setFmt = (fmt, auto) => {
    b.fmt = fmt;
    b.fmtAuto = auto;
    refresh();
  };

  const detectFromText = (html, text) => {
    const trimmed = String(text || "").trim();
    if (/^https?:\/\/mp\.weixin\.qq\.com\/s\S*$/i.test(trimmed)) return "wechat_url";
    // 粘贴内容里带标签 → 富文本；否则按 Markdown
    if (/<(section|div|p|h[1-6]|ul|ol|table|span|strong|img|blockquote)\b/i.test(html)) return "xiumi_html";
    return "markdown";
  };

  /* ---- 粘贴 ---- */
  paste.addEventListener("input", () => {
    const html = paste.innerHTML || "";
    const text = paste.textContent || "";
    const fmt = detectFromText(html, text);
    if (fmt === "wechat_url") {
      b.url = text.trim();
      b.html = "";
      b.md = "";
    } else if (fmt === "xiumi_html") {
      b.html = html;
      b.md = "";
      b.url = "";
    } else {
      b.md = text;
      b.html = "";
      b.url = "";
    }
    b.docx = null;
    b.fileName = "";
    setFmt(fmt, true);
  });

  /* ---- 文件 ---- */
  const takeFile = async (f) => {
    if (!f) return;
    const name = f.name;
    if (/\.docx$/i.test(name)) {
      b.docx = { name, base64: await fileToBase64(f) };
      b.html = "";
      b.md = "";
      b.fileName = name;
      paste.textContent = "";
      setFmt("docx", true);
    } else if (/\.(md|markdown|txt)$/i.test(name)) {
      const text = await fileToText(f);
      b.md = text;
      b.html = "";
      b.docx = null;
      b.fileName = name;
      paste.textContent = text;
      setFmt("markdown", true);
    } else if (/\.(html?|htm)$/i.test(name)) {
      const text = await fileToText(f);
      b.html = text;
      b.md = "";
      b.docx = null;
      b.fileName = name;
      paste.innerHTML = text;
      setFmt("xiumi_html", true);
    } else {
      setStatus(status, `不认得 ${name}。可以给 .docx / .md / .html，或者直接粘贴内容。`, "error");
    }
  };

  $("#convPick").addEventListener("click", () => fileInput.click());
  fileInput.addEventListener("change", (e) => takeFile(e.target.files?.[0]));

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

  $("#convClear").addEventListener("click", () => {
    b.docx = null;
    b.html = "";
    b.md = "";
    b.url = "";
    b.fileName = "";
    b.fmt = "";
    fileInput.value = "";
    paste.textContent = "";
    setStatus(status, "");
    refresh();
  });

  /* ---- 手动改格式：识别错了才需要 ---- */
  $("#detectChange").addEventListener("click", () => {
    const i = FMT_ORDER.indexOf(b.fmt);
    const next = FMT_ORDER[(i + 1) % FMT_ORDER.length];
    if (next === "docx" && !b.docx) {
      setStatus(status, "手头没有 Word 文件，先选一个 .docx", "error");
      return;
    }
    if (next === "xiumi_html") {
      b.html = paste.innerHTML || b.md || b.html;
    } else if (next === "markdown") {
      b.md = paste.textContent || b.md || b.html;
    }
    setStatus(status, "");
    setFmt(next, false);
  });

  $("#convDemo").addEventListener("click", () => {
    paste.innerHTML = DEMO_HTML;
    b.html = DEMO_HTML;
    b.md = "";
    b.docx = null;
    b.fileName = "";
    setFmt("xiumi_html", true);
    setStatus(status, "已填入示例，可以直接转");
  });

  /* ---- 转换完成后收起输入区，把版面让给结果 ---- */
  const convDrop = $("#convDrop");
  const convDone = $("#convDone");
  const convDoneText = $("#convDoneText");
  const convActions = $("#convActions");

  const collapseInput = (done) => {
    convDrop.hidden = done;
    convActions.hidden = done;
    convDone.hidden = !done;
    if (done) {
      const label = b.docx ? b.docx.name : b.fileName || FMT_LABEL[b.fmt] || "粘贴的内容";
      convDoneText.textContent = `已转换：${label}`;
    }
  };

  /* ---- 下载 / 导入 / 全屏覆盖预览 ---- */
  const handleDownload = async () => {
    const html = b.result?.html;
    if (!html) return toast("还没有可下载的结果");
    const btn = $("#bDownload");
    const fbtn = $("#webFullDownload");
    btn.disabled = true;
    if (fbtn) fbtn.disabled = true;
    try {
      if (b.result?.has_local_videos && b.result?.zip_download_url) {
        toast("正在打包官网网页与本地视频 (.zip)…");
        const a = document.createElement("a");
        a.href = resolveApiUrl(b.result.zip_download_url);
        a.download = `${(b.result?.article?.title || "官网专题").slice(0, 36)}.zip`;
        a.click();
        toast("已开始下载完整离线网页包 (.zip)");
      } else {
        toast("正在把图片内联成单文件…");
        const standalone = await toStandaloneHtml(html);
        const blob = new Blob([standalone], { type: "text/html;charset=utf-8" });
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = `${(b.result?.article?.title || "网页").slice(0, 40)}.html`;
        a.click();
        URL.revokeObjectURL(a.href);
        toast(`已下载单文件 HTML（${Math.round(standalone.length / 1024)} KB，图片已内联）`);
      }
    } catch (err) {
      toast(`下载失败：${err.message}`);
    } finally {
      btn.disabled = false;
      if (fbtn) fbtn.disabled = false;
    }
  };
  $("#bDownload").addEventListener("click", handleDownload);

  const handleImport = async () => {
    if (!b.result) return toast("先转换一次");
    const btn = $("#bImport");
    const fbtn = $("#webFullImport");
    btn.disabled = true;
    if (fbtn) fbtn.disabled = true;
    setStatus(status, "正在导入工作台并拆分社媒草稿…");
    liveProgress.start({
      mount: "#convProgressSlot",
      title: "正在导入工作台并拆分多平台草稿",
      steps: [
        { label: "写入结构化母稿", minPct: 12, maxPct: 45, hints: ["正在保留原文段落、图片与视频路径…"] },
        { label: "拆分社媒草稿", minPct: 48, maxPct: 90, hints: ["正在生成官网 / 公众号 / 小红书草稿…"] },
        { label: "进入工作台", minPct: 92, maxPct: 99, hints: ["正在切换审稿工作区…"] },
      ],
    });
    try {
      const body = buildBody({ target: "project" });
      body.project_name = b.result.article?.title || "导入内容";
      body.channels = ["website", "wechat", "xiaohongshu"];
      liveProgress.step(1);
      const res = await api.convert(body);
      liveProgress.step(2);
      closeFullscreenWeb();
      setStatus(status, "");
      liveProgress.finish("导入完成");
      toast(`已导入，生成 ${res.draft_channels.length} 个渠道草稿`);
      onImported(res.bundle);
    } catch (err) {
      liveProgress.fail(err.message);
      setStatus(status, `导入失败：${err.message}`, "error");
    } finally {
      btn.disabled = false;
      if (fbtn) fbtn.disabled = false;
    }
  };
  $("#bImport").addEventListener("click", handleImport);

  $("#bOpenFull").addEventListener("click", () => {
    if (!b.result?.html) return;
    openFullscreenWeb({
      title: b.result.article?.title || "官网网页预览",
      html: b.result.html,
      showImport: true,
      downloadLabel: b.result.has_local_videos ? "下载离线包 (.zip)" : "下载 HTML",
      onDownload: handleDownload,
      onImport: handleImport,
    });
  });

  $("#convAgain").addEventListener("click", () => {
    closeFullscreenWeb();
    collapseInput(false);
    out.hidden = true;
    b.result = null;
    setStatus(status, "");
    window.scrollTo({ top: 0, behavior: "smooth" });
  });

  /* ---- 转换 ---- */
  convertBtn.addEventListener("click", () =>
    runConvert({ status, out, fid, sumTitle, sumLead, footNote, toast, collapseInput })
  );

  refresh();
}

function buildBody({ target = "webpage" } = {}) {
  const b = state.b;
  const body = {
    source_format: b.fmt,
    target,
    download_remote_images: $("#dlRemote").checked,
  };
  if (b.fmt === "wechat_url") body.url = b.url;
  else if (b.fmt === "xiumi_html") body.html = b.html;
  else if (b.fmt === "markdown") body.markdown = b.md;
  else if (b.fmt === "docx" && b.docx) {
    body.docx_base64 = b.docx.base64;
    body.file_name = b.docx.name;
  }
  return body;
}

async function runConvert({ status, out, fid, sumTitle, sumLead, footNote, toast, keepOut, collapseInput }) {
  const b = state.b;
  const btn = $("#convertBtn");

  if (!b.fmt) return setStatus(status, "先拖一个文件进来，或者粘贴公众号链接/内容", "error");
  if (b.fmt === "wechat_url" && !/^https?:\/\/mp\.weixin\.qq\.com\/s/i.test((b.url || "").trim())) {
    return setStatus(status, "请粘贴完整的 mp.weixin.qq.com/s/... 公众号文章链接", "error");
  }
  if (b.fmt === "xiumi_html" && !b.html.trim()) {
    return setStatus(status, "还没有内容可转", "error");
  }
  if (b.fmt === "markdown" && !b.md.trim()) {
    return setStatus(status, "还没有内容可转", "error");
  }
  if (b.fmt === "docx" && !b.docx) {
    return setStatus(status, "先选一个 .docx 文件", "error");
  }

  btn.disabled = true;
  setStatus(status, "正在保留原文、过滤装饰图并生成导读…");
  liveProgress.start({
    mount: "#convProgressSlot",
    title: "正在处理原文并生成官网专题网页",
    steps: [
      { label: "解析结构与去壳", minPct: 12, maxPct: 45, hints: ["正在无损解析标题、表格、图注与外框壳子…"] },
      { label: "图片/视频与导读", minPct: 48, maxPct: 86, hints: ["正在过滤装饰图并本地化正文图片/视频…", "正在撰写 5 秒官网导读…"] },
      { label: "渲染官网网页", minPct: 88, maxPct: 99, hints: ["正在按官网标准版式组装最终网页…"] },
    ],
  });
  try {
    liveProgress.step(1);
    const res = await api.convert(buildBody());
    liveProgress.step(2);
    b.result = res;
    out.hidden = false;
    renderFidelity(fid, res);
    if (sumTitle) sumTitle.textContent = res.article?.title || "转换完成";
    const leadTxt = res.article?.lead_summary || "";
    if (sumLead) {
      sumLead.hidden = !leadTxt;
      sumLead.textContent = leadTxt ? `导读：${leadTxt}` : "";
    }

    const dlBtn = $("#bDownload");
    if (dlBtn) dlBtn.textContent = res.has_local_videos ? "下载离线网页包 (.zip)" : "下载 HTML";

    const localImgs = (res.verified_tree?.images || []).filter((i) => i.local_path).length;
    const localVids = (res.verified_tree?.sections || []).reduce(
      (n, s) => n + (s.videos || []).filter((v) => v.local_path).length,
      0
    );
    const notes = [];
    if (localImgs) notes.push(`已保存 ${localImgs} 张正文配图`);
    if (localVids) notes.push(`已本地落盘 ${localVids} 个原生可播视频`);
    footNote.textContent = notes.join(" · ");

    collapseInput(true);
    liveProgress.finish("官网网页已就绪");
    out.scrollIntoView({ block: "start", behavior: "smooth" });

    if (res.detected_input_mode === "transcript") {
      setStatus(
        status,
        "检测到这份内容可能是访谈逐字稿。逐字稿建议走「帮我成稿」；也可以直接查看转换网页。",
        "warn"
      );
    } else {
      setStatus(status, "");
    }
  } catch (err) {
    liveProgress.fail(err.message);
    setStatus(status, `转换失败：${err.message}`, "error");
    if (!keepOut) out.hidden = true;
  } finally {
    btn.disabled = false;
  }
}

/** 保真校验：只报非零项。0 值用同样的大字号显示，等于给用户一堆没有信息量的数字 */
function renderFidelity(fid, res) {
  const tree = res.verified_tree || {};
  const sections = tree.sections || [];
  const count = (fn) => sections.reduce((n, s) => n + (fn(s) || 0), 0);
  const items = [
    ["小节", sections.length],
    ["段落", count((s) => (s.paragraphs || []).length)],
    ["列表项", count((s) => (s.bullets || []).length + (s.ordered_list || []).length)],
    ["引用", count((s) => (s.quotes || []).length)],
    ["表格", (tree.tables || []).length],
    ["图片", (tree.images || []).length],
    ["视频", count((s) => (s.videos || []).length)],
  ];

  fid.textContent = "";
  const kept = items.filter(([, n]) => n > 0);
  if (!kept.length) {
    const p = document.createElement("span");
    p.className = "fid-empty";
    p.textContent = "没有解析出结构化内容";
    fid.appendChild(p);
    return;
  }
  kept.forEach(([label, num]) => {
    const item = document.createElement("span");
    item.className = "fid-item";
    const n = document.createElement("span");
    n.className = "fid-num";
    n.textContent = String(num);
    const l = document.createElement("span");
    l.className = "fid-label";
    l.textContent = label;
    item.append(n, l);
    fid.appendChild(item);
  });

  const failed = (tree.images || []).filter((i) => i.download_failed).length;
  const notes = [];
  if (failed) notes.push(`${failed} 张图片本地化失败`);
  if ((tree.references || []).length) notes.push(`保留 ${tree.references.length} 条参考资料`);
  if (notes.length) {
    const note = document.createElement("span");
    note.className = "fid-note";
    note.textContent = notes.join("；");
    fid.appendChild(note);
  }
}

function setStatus(el, text, kind = "") {
  el.textContent = text;
  el.dataset.kind = kind;
}

/**
 * 下载用：后端产物里的图片地址是本机绝对路径（Windows）或相对路径（assets/logo.png），
 * 离开这台机器就裂。这里把它们统一成站点根路径后逐个抓回来，转成 data URI 内联，
 * 产出单个可离线打开的 HTML。远程 https 图片保持原样，不抓。
 */
async function toStandaloneHtml(html) {
  let out = String(html || "");
  out = out.replace(/(src|href)="([A-Za-z]:[\\/][^"]+)"/g, (m, attr, p) => {
    const norm = p.replace(/\\/g, "/");
    const i = norm.indexOf("/var/storage/");
    return i >= 0 ? `${attr}="${norm.slice(i)}"` : m;
  });

  const urls = new Set();
  out.replace(/(?:src|href)="((?:\/var\/storage\/|\/api\/|assets\/)[^"]+)"/g, (m, u) => {
    urls.add(u.startsWith("/") ? u : `/${u}`);
    return m;
  });

  for (const u of urls) {
    try {
      const fetchUrl = u.startsWith("/api/") || u.startsWith("/var/") ? resolveApiUrl(u) : u;
      const res = await fetch(fetchUrl);
      if (!res.ok) continue;
      const buf = new Uint8Array(await res.arrayBuffer());
      let bin = "";
      for (let i = 0; i < buf.length; i += 0x8000) {
        bin += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
      }
      const mime = (res.headers.get("Content-Type") || "application/octet-stream").split(";")[0];
      const dataUri = `data:${mime};base64,${btoa(bin)}`;
      out = out.split(`"${u}"`).join(`"${dataUri}"`);
      out = out.split(`"${u.slice(1)}"`).join(`"${dataUri}"`);
    } catch {
      // 抓不到就保留原地址，至少不崩
    }
  }
  return out;
}
