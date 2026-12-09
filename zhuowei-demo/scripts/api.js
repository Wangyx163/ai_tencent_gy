/* ============================================================
   API 层：所有请求只在这里发起
   后端是唯一渲染方 —— 预览、秀米、导出都走后端产物，
   前端不再自己编译 HTML 或打包 ZIP。
   ============================================================ */

const BASE = ""; // 与后端同源

async function request(path, { method = "GET", body, signal } = {}) {
  const opts = { method, signal, headers: {} };
  if (body instanceof FormData) {
    opts.body = body;
  } else if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(BASE + path, opts);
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

/** 图片地址：项目图片走 API，其余原样 */
export function imageUrl(projectId, imageId) {
  if (!imageId) return "";
  return `/api/projects/${projectId}/images/${imageId}/file`;
}
