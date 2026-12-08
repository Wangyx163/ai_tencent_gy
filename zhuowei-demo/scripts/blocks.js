/* ============================================================
   块注册表：11 种块 + 历史 disclaimer
   ------------------------------------------------------------
   每种块只在这里定义一次：显示名、是否可编辑文本、是否多行、
   能否在块类型菜单里切换、能否新建、是否保留出处。
   渲染与序列化都读这张表，避免同一规则写两遍。
   ============================================================ */

export const BLOCKS = {
  paragraph: {
    label: "正文",
    editable: true,
    multiline: true,
    convertible: true,
    insertable: true,
    placeholder: "写正文…",
  },
  h2: {
    label: "二级标题",
    editable: true,
    multiline: false,
    convertible: true,
    insertable: false,
    placeholder: "小节标题",
  },
  h3: {
    label: "三级标题",
    editable: true,
    multiline: false,
    convertible: true,
    insertable: false,
    placeholder: "小节内标题",
  },
  bullets: {
    label: "无序列表",
    editable: true,
    multiline: true,
    convertible: true,
    insertable: false,
    placeholder: "每行一条",
    isList: true,
  },
  ordered_list: {
    label: "有序列表",
    editable: true,
    multiline: true,
    convertible: true,
    insertable: false,
    placeholder: "每行一条",
    isList: true,
  },
  quote: {
    label: "引用",
    editable: true,
    multiline: true,
    convertible: true,
    insertable: false,
    placeholder: "原话引用",
  },
  callout: {
    label: "重点卡",
    editable: true,
    multiline: true,
    convertible: true,
    insertable: true,
    placeholder: "一句话重点提示",
  },
  divider: {
    label: "分割线",
    editable: false,
    multiline: false,
    convertible: false,
    insertable: true,
  },
  table: {
    label: "数据表格",
    editable: false,
    multiline: false,
    convertible: false,
    insertable: false,
  },
  image: {
    label: "图片",
    editable: false,
    multiline: false,
    convertible: false,
    insertable: true,
  },
  video: {
    label: "视频",
    editable: false,
    multiline: false,
    convertible: false,
    insertable: false,
  },
  // 历史数据里存在，仍可显示与编辑；但不提供新建与类型切换入口
  disclaimer: {
    label: "免责说明",
    editable: true,
    multiline: true,
    convertible: false,
    insertable: false,
    placeholder: "免责说明",
    legacy: true,
  },
};

export const CONVERT_KINDS = Object.keys(BLOCKS).filter((k) => BLOCKS[k].convertible);
export const INSERT_KINDS = Object.keys(BLOCKS).filter((k) => BLOCKS[k].insertable);

export function blockLabel(type) {
  return (BLOCKS[type] || {}).label || type;
}

/** 列表块：text 是按行分隔的条目 */
export function splitListItems(text) {
  return String(text || "")
    .split("\n")
    .map((s) => s.replace(/^\s*(?:[-*•▪]|\d+[.)、])\s*/, "").trim())
    .filter((s) => s.length > 0);
}

/** 块的可编辑文本：列表块从 DOM 的 li 收集，其余直接读 DOM */
export function readBlockText(el, type) {
  const def = BLOCKS[type] || {};
  if (def.isList) {
    const items = [...el.querySelectorAll("li")].map((li) => li.textContent || "");
    return items.join("\n");
  }
  return null; // 交给 domToInline
}

/** 新建块的默认内容 */
export function newBlock(type) {
  const base = {
    block_type: type,
    text: "",
    html: null,
    image_id: "",
    caption: "",
    table_id: "",
    meta: {},
    source_paragraph_ids: [],
  };
  if (type === "divider") base.text = "";
  return base;
}
