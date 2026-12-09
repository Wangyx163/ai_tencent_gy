/* ============================================================
   API 层：所有请求只在这里发起
   后端是唯一渲染方 —— 预览、秀米、导出都走后端产物，
   支持同源（本地 / 魔搭单容器）与跨站分离（Vercel 前端 + 魔搭 Docker 后端）。
   ============================================================ */

import { DEFAULT_API_BASE, DEFAULT_ACCESS_TOKEN } from "./config.js";

const API_BASE_KEY = "zhuowei_api_base";
const ACCESS_TOKEN_KEY = "zhuowei_access_token";

export function normalizeApiBase(raw) {
  let s = String(raw || "").trim();
  if (!s) return "";
  if (!/^https?:\/\//i.test(s) && /^[a-z0-9.-]+(?::\d+)?$/i.test(s)) {
    s = `https://${s}`;
  }
  // 兼容直接粘贴魔搭创空间页面 URL：
  // https://modelscope.cn/studios/<owner>/<space> -> https://<owner>-<space>.ms.show
  const msMatch = s.match(/^https?:\/\/(?:www\.)?modelscope\.cn\/studios\/([^/?#]+)\/([^/?#]+)/i);
  if (msMatch) {
    const owner = msMatch[1].toLowerCase();
    const space = msMatch[2].toLowerCase().replace(/_/g, "-");
    return `https://${owner}-${space}.ms.show`;
  }
  s = s.replace(/\/+$/, "");
  s = s.replace(/\/api(?:\/health)?$/i, "");
  return s;
}

function hydrateBootConnectionFromUrl() {
  try {
    if (typeof window === "undefined" || !window.location?.search) return;
    const url = new URL(window.location.href);
    let touched = false;
    if (url.searchParams.has("api")) {
      const val = (url.searchParams.get("api") || "").trim();
      if (!val || val === "same" || val === "reset") {
        window.localStorage?.removeItem(API_BASE_KEY);
      } else {
        window.localStorage?.setItem(API_BASE_KEY, normalizeApiBase(val));
      }
      url.searchParams.delete("api");
      touched = true;
    }
    if (url.searchParams.has("token")) {
      const tok = (url.searchParams.get("token") || "").trim();
      if (!tok) window.localStorage?.removeItem(ACCESS_TOKEN_KEY);
      else window.localStorage?.setItem(ACCESS_TOKEN_KEY, tok);
      url.searchParams.delete("token");
      touched = true;
    }
    if (touched && window.history?.replaceState) {
      window.history.replaceState(null, "", url.pathname + (url.search || "") + (url.hash || ""));
    }
  } catch (_) {
    /* ignore */
  }
}

hydrateBootConnectionFromUrl();

export function getApiBase() {
  try {
    if (typeof window !== "undefined") {
      const saved = window.localStorage?.getItem(API_BASE_KEY);
      if (saved) return normalizeApiBase(saved);
      const host = String(window.location?.hostname || "").toLowerCase();
      if (
        !host ||
        host === "localhost" ||
        host === "127.0.0.1" ||
        host === "[::1]" ||
        host.endsWith(".ms.show") ||
        host.endsWith(".modelscope.cn")
      ) {
        return "";
      }
    }
  } catch (_) {
    /* ignore */
  }
  return normalizeApiBase(DEFAULT_API_BASE);
}

export function setApiBase(raw) {
  const norm = normalizeApiBase(raw);
  try {
    if (typeof window !== "undefined" && window.localStorage) {
      if (!norm) window.localStorage.removeItem(API_BASE_KEY);
      else window.localStorage.setItem(API_BASE_KEY, norm);
    }
  } catch (_) {
    /* ignore */
  }
  return norm;
}

export function getAccessToken() {
  try {
    if (typeof window !== "undefined") {
      const saved = window.localStorage?.getItem(ACCESS_TOKEN_KEY);
      if (saved) return saved.trim();
    }
  } catch (_) {
    /* ignore */
  }
  return String(DEFAULT_ACCESS_TOKEN || "").trim();
}

export function setAccessToken(token) {
  const clean = String(token || "").trim();
  try {
    if (typeof window !== "undefined" && window.localStorage) {
      if (!clean) window.localStorage.removeItem(ACCESS_TOKEN_KEY);
      else window.localStorage.setItem(ACCESS_TOKEN_KEY, clean);
    }
  } catch (_) {
    /* ignore */
  }
  return clean;
}

export function resolveApiUrl(url) {
  const s = String(url || "").trim();
  if (!s) return "";
  if (/^(?:https?:|data:|blob:)/i.test(s)) return s;
  const base = getApiBase();
  if (!base) return s;
  if (s.startsWith("/api/") || s.startsWith("/var/")) return base + s;
  return s;
}

async function request(path, { method = "GET", body, signal } = {}) {
  const opts = { method, signal, headers: {} };
  const tok = getAccessToken();
  if (tok) opts.headers["X-Access-Token"] = tok;
  if (body instanceof FormData) {
    opts.body = body;
  } else if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(getApiBase() + path, opts);
  const ctype = res.headers.get("Content-Type") || "";
  const data = ctype.includes("application/json") ? await res.json() : await res.text();
  if (!res.ok) {
    const msg = (data && data.error) || `请求失败（${res.status}）`;
    const err = new Error(msg);
    err.status = res.status;
    throw err;
  }
  return data;
}

export const api = {
  health: (opts = {}) => request("/api/health", opts),
  specs: (opts = {}) => request("/api/specs", opts),
  projects: (opts = {}) => request("/api/projects", opts),
  bundle: (id, opts = {}) => request(`/api/projects/${id}`, opts),
  createProject: (payload, opts = {}) => request("/api/projects", { method: "POST", body: payload, ...opts }),
  fromFixture: (sample, opts = {}) => request("/api/projects/from-fixture", { method: "POST", body: { sample }, ...opts }),
  ingest: (id, payload, opts = {}) => request(`/api/projects/${id}/ingest`, { method: "POST", body: payload, ...opts }),
  ingestFormData: (id, formData, opts = {}) => request(`/api/projects/${id}/ingest`, { method: "POST", body: formData, ...opts }),
  canonical: (id, opts = {}) => request(`/api/projects/${id}/canonical`, { method: "POST", body: {}, ...opts }),
  drafts: (id, channels, opts = {}) => request(`/api/projects/${id}/drafts`, { method: "POST", body: { channels }, ...opts }),
  saveDraft: (id, channel, payload, confirm) =>
    request(`/api/projects/${id}/drafts/${channel}`, {
      method: "PUT",
      body: { payload, confirm },
    }),
  exportZip: (id, body = {}) => request(`/api/projects/${id}/export`, { method: "POST", body }),
  exports: (id, opts = {}) => request(`/api/projects/${id}/exports`, opts),
  recordExport: (id, body) => request(`/api/projects/${id}/exports`, { method: "POST", body }),
  ledger: (id, channel, body) =>
    request(`/api/projects/${id}/ledger/${channel}`, { method: "PUT", body }),
  uploadImage: (id, body) => request(`/api/projects/${id}/images`, { method: "POST", body }),
  webpage: (id, template, opts = {}) =>
    request(`/api/projects/${id}/webpage?template=${encodeURIComponent(template || "")}`, opts),
  xiumi: (id, theme, imageMode = "api_url", opts = {}) =>
    request(
      `/api/projects/${id}/xiumi?theme=${encodeURIComponent(theme || "")}&image_mode=${encodeURIComponent(imageMode)}`,
      opts
    ),
  generateCovers: (id, body = {}) =>
    request(`/api/projects/${id}/covers/generate`, { method: "POST", body }),
  generateXhsCards: (id, body = {}) =>
    request(`/api/projects/${id}/xiaohongshu/cards`, { method: "POST", body }),
  generateXhsSeedream: (id, body = {}) =>
    request(`/api/projects/${id}/xiaohongshu/seedream`, { method: "POST", body }),
  generateAudio: (id, body = {}) =>
    request(`/api/projects/${id}/audio/generate`, { method: "POST", body }),
  inspirations: (channel = "") =>
    request(`/api/inspirations${channel ? `?channel=${encodeURIComponent(channel)}` : ""}`),
  douyinVoiceover: (id, body = {}) =>
    request(`/api/projects/${id}/douyin/voiceover`, { method: "POST", body }),
  convert: (body) => request("/api/convert/webpage", { method: "POST", body }),
};

/** 读取文件为 base64（去掉 data URI 前缀） */
export function fileToBase64(file) {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onerror = () => reject(new Error("读取文件失败"));
    r.onload = () => {
      const s = String(r.result || "");
      resolve(s.includes(",") ? s.split(",", 2)[1] : s);
    };
    r.readAsDataURL(file);
  });
}

export function fileToText(file) {
  return file.text();
}

/** 图片地址：项目图片走后端 API，自动适配 Vercel 分离部署域名 */
export function imageUrl(projectId, imageId) {
  if (!imageId) return "";
  return resolveApiUrl(`/api/projects/${projectId}/images/${imageId}/file`);
}
