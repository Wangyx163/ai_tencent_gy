/* ============================================================
   共享状态 + 极简事件总线
   ============================================================ */

/**
 * 内容风格清单：与后端 skills/styles/*.md 及 web_renderer.PRESET_TEMPLATES 对应。
 * 入口阶段就要让用户选风格，那时还没有项目可渲染，所以用本地常量；
 * 进工作区后以后端 /webpage 返回的 templates 为准（见 main.js syncTemplates）。
 */
export const WEB_STYLES = [
  { id: "interview_journal", name: "访谈纪实", desc: "温暖手记风", paper: "#f7f5f0", brand: "#1d5b8c" },
  { id: "medical_briefing", name: "医疗进展", desc: "严谨简报风", paper: "#f4f7fb", brand: "#144a75" },
  { id: "event_report", name: "活动回顾", desc: "公益报道风", paper: "#f8f9fa", brand: "#1f4e78" },
  { id: "care_handbook", name: "照护科普", desc: "实用手册风", paper: "#f4f7f5", brand: "#1a6b63" },
];

export const state = {
  specs: null,
  health: null,

  // 当前所在：home（入口）| work（审稿）| conv（直转网页）
  screen: "home",

  // 审稿
  projectId: null,
  bundle: null,
  channel: "website",
  view: "edit",
  postView: "", // 图文预览的视角（发现页 / 详情 / 沉浸页）
  template: "interview_journal",
  viewport: "760",
  xiumiViewport: "677",
  theme: "cyber_zen_clean",
  decisions: {}, // `${projectId}:${channel}:${hash}` -> true
  aiCovers: {}, // projectId -> { prompt, customPrompt, loading, variantCount, cards }

  // 直转网页
  b: {
    fmt: "", // 由机器识别，可手动改
    fmtAuto: true,
    html: "",
    md: "",
    url: "",
    docx: null, // { name, base64 }
    fileName: "",
    result: null,
    template: "",
    viewport: "760",
  },
};

const listeners = new Map();

export function on(evt, fn) {
  if (!listeners.has(evt)) listeners.set(evt, new Set());
  listeners.get(evt).add(fn);
  return () => listeners.get(evt).delete(fn);
}

export function emit(evt, payload) {
  const set = listeners.get(evt);
  if (set) set.forEach((fn) => fn(payload));
}

/** 稳定的短哈希，用于决策项的本地勾选状态 */
export function hashText(s) {
  let h = 2166136261;
  const str = String(s || "");
  for (let i = 0; i < str.length; i++) {
    h ^= str.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return (h >>> 0).toString(36);
}

export function decisionKey(projectId, channel, text) {
  return `${projectId}:${channel}:${hashText(text)}`;
}
