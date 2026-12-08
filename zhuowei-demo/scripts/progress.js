/* ============================================================
   实时处理进度条控制器：消除等待焦虑，明确展示当前处理阶段、已用时与子动作
   ============================================================ */

function formatElapsed(ms) {
  const sec = Math.max(0, Math.floor(ms / 1000));
  const m = String(Math.floor(sec / 60)).padStart(2, "0");
  const s = String(sec % 60).padStart(2, "0");
  return `${m}:${s}`;
}

function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
}

class LiveProgressController {
  constructor() {
    this.panel = null;
    this.mountEl = null;
    this.isFloat = false;
    this.steps = [];
    this.activeIdx = 0;
    this.pct = 0;
    this.startedAt = 0;
    this.subHintIdx = 0;
    this.clockTimer = null;
    this.tickTimer = null;
    this.hintTimer = null;
    this.hideTimer = null;
    this.customDetail = "";
    this._onCancel = null;
    this.dom = {};
  }

  _ensurePanel() {
    if (this.panel) return this.panel;
    const box = el("div", "proc-panel");
    box.setAttribute("role", "status");
    box.setAttribute("aria-live", "polite");
    box.hidden = true;

    const head = el("div", "proc-head");
    const left = el("div", "proc-head-left");
    const dot = el("span", "proc-dot");
    dot.setAttribute("aria-hidden", "true");
    const title = el("span", "proc-title", "正在处理内容…");
    left.append(dot, title);

    const meta = el("div", "proc-meta");
    const clock = el("span", "proc-clock num", "00:00");
    const pct = el("span", "proc-pct num", "0%");
    const cancelBtn = el("button", "btn btn-sm btn-quiet proc-cancel", "取消");
    cancelBtn.type = "button";
    cancelBtn.hidden = true;
    cancelBtn.addEventListener("click", () => {
      if (typeof this._onCancel === "function") this._onCancel();
    });
    const closeBtn = el("button", "icon-btn proc-close", "✕");
    closeBtn.type = "button";
    closeBtn.title = "收起提示";
    closeBtn.hidden = true;
    closeBtn.addEventListener("click", () => this.hide());
    meta.append(clock, pct, cancelBtn, closeBtn);
    head.append(left, meta);

    const track = el("div", "proc-track");
    const fill = el("div", "proc-fill");
    track.appendChild(fill);

    const stepRow = el("div", "proc-steps");
    const stats = el("p", "proc-stats", "");
    stats.hidden = true;
    const detail = el("p", "proc-detail", "");

    box.append(head, track, stepRow, stats, detail);
    this.panel = box;
    this.dom = { dot, title, clock, pct, cancelBtn, closeBtn, fill, stepRow, stats, detail };
    return box;
  }

  _clearTimers() {
    clearInterval(this.clockTimer);
    clearInterval(this.tickTimer);
    clearInterval(this.hintTimer);
    clearTimeout(this.hideTimer);
    this.clockTimer = null;
    this.tickTimer = null;
    this.hintTimer = null;
    this.hideTimer = null;
  }

  _renderSteps() {
    const { stepRow } = this.dom;
    stepRow.textContent = "";
    this.steps.forEach((st, i) => {
      const chip = el("span", "proc-step");
      const status =
        st._failed ? "error" : i < this.activeIdx ? "done" : i === this.activeIdx ? "active" : "pending";
      chip.dataset.state = status;
      const ico = status === "done" ? "✓" : status === "error" ? "!" : String(i + 1);
      chip.append(el("span", "proc-step-idx num", ico), el("span", "proc-step-lbl", st.label));
      stepRow.appendChild(chip);
    });
  }

  _updateDetail() {
    const cur = this.steps[this.activeIdx] || {};
    if (this.customDetail) {
      this.dom.detail.textContent = this.customDetail;
      return;
    }
    const hints = Array.isArray(cur.hints) ? cur.hints : [];
    if (hints.length) {
      this.dom.detail.textContent = hints[this.subHintIdx % hints.length];
    } else {
      this.dom.detail.textContent = cur.label || "正在处理…";
    }
  }

  _setPct(val) {
    const clamped = Math.max(0, Math.min(100, Math.round(val)));
    this.pct = clamped;
    this.dom.fill.style.width = `${clamped}%`;
    this.dom.pct.textContent = `${clamped}%`;
  }

  start({ mount = "float", title = "正在处理内容…", steps = [], onCancel = null } = {}) {
    this._clearTimers();
    const panel = this._ensurePanel();
    this.steps = (steps || []).map((s) => ({
      label: s.label || "处理中",
      minPct: typeof s.minPct === "number" ? s.minPct : 5,
      maxPct: typeof s.maxPct === "number" ? s.maxPct : 95,
      hints: s.hints || [],
      _failed: false,
    }));
    if (!this.steps.length) {
      this.steps = [{ label: title, minPct: 8, maxPct: 94, hints: [], _failed: false }];
    }

    this.activeIdx = 0;
    this.subHintIdx = 0;
    this.customDetail = "";
    this._onCancel = typeof onCancel === "function" ? onCancel : null;
    this.startedAt = Date.now();
    this.isFloat = mount === "float" || !mount;
    this.mountEl = typeof mount === "string" && mount !== "float" ? document.querySelector(mount) : mount;

    panel.classList.toggle("proc-panel--float", this.isFloat);
    delete panel.dataset.state;
    this.dom.cancelBtn.hidden = !this._onCancel;
    this.dom.closeBtn.hidden = true;
    this.dom.stats.hidden = true;
    this.dom.stats.textContent = "";
    this.dom.title.textContent = title;
    this.dom.clock.textContent = "00:00";

    if (this.isFloat || !(this.mountEl instanceof Element)) {
      document.body.appendChild(panel);
      panel.classList.add("proc-panel--float");
    } else {
      this.mountEl.appendChild(panel);
      panel.classList.remove("proc-panel--float");
    }
    panel.hidden = false;

    this._renderSteps();
    this._setPct(this.steps[0].minPct);
    this._updateDetail();

    this.clockTimer = setInterval(() => {
      this.dom.clock.textContent = formatElapsed(Date.now() - this.startedAt);
    }, 1000);

    this.tickTimer = setInterval(() => {
      const cur = this.steps[this.activeIdx];
      if (!cur) return;
      const cap = Math.max(cur.minPct, cur.maxPct - 2);
      if (this.pct < cap) {
        const remain = cap - this.pct;
        const delta = Math.max(0.4, remain * 0.08);
        this._setPct(Math.min(cap, this.pct + delta));
      }
    }, 650);

    this.hintTimer = setInterval(() => {
      const cur = this.steps[this.activeIdx];
      if (!cur || !cur.hints?.length || this.customDetail) return;
      this.subHintIdx = (this.subHintIdx + 1) % cur.hints.length;
      this._updateDetail();
    }, 2400);
  }

  step(idx, detailText = "") {
    if (!this.panel || this.panel.hidden) return;
    const nextIdx = Math.max(0, Math.min(this.steps.length - 1, idx));
    this.activeIdx = nextIdx;
    this.subHintIdx = 0;
    this.customDetail = detailText || "";
    const cur = this.steps[nextIdx];
    this._renderSteps();
    if (cur && this.pct < cur.minPct) {
      this._setPct(cur.minPct);
    }
    this._updateDetail();
  }

  setStats(text) {
    if (!this.panel || !this.dom.stats) return;
    if (text) {
      this.dom.stats.textContent = text;
      this.dom.stats.hidden = false;
    } else {
      this.dom.stats.textContent = "";
      this.dom.stats.hidden = true;
    }
  }

  finish(doneText = "处理完成") {
    if (!this.panel) return;
    this._clearTimers();
    this._onCancel = null;
    this.activeIdx = this.steps.length;
    this.panel.dataset.state = "done";
    this.dom.cancelBtn.hidden = true;
    this._renderSteps();
    this._setPct(100);
    this.dom.title.textContent = doneText;
    this.dom.detail.textContent = `全部步骤已完成（耗时 ${formatElapsed(Date.now() - this.startedAt)}）`;
    this.hideTimer = setTimeout(() => {
      this.hide();
    }, 900);
  }

  cancel(msg = "已取消本次处理") {
    if (!this.panel) return;
    this._clearTimers();
    this._onCancel = null;
    this.dom.cancelBtn.hidden = true;
    this.dom.title.textContent = msg;
    this.hide();
  }

  fail(errText = "处理失败") {
    if (!this.panel) return;
    this._clearTimers();
    this._onCancel = null;
    if (this.steps[this.activeIdx]) this.steps[this.activeIdx]._failed = true;
    this.panel.dataset.state = "error";
    this.dom.title.textContent = "处理中断";
    this.dom.detail.textContent = String(errText || "请检查输入或稍后重试");
    this.dom.cancelBtn.hidden = true;
    this.dom.closeBtn.hidden = false;
    this._renderSteps();
  }

  hide() {
    this._clearTimers();
    this._onCancel = null;
    if (this.dom.cancelBtn) this.dom.cancelBtn.hidden = true;
    if (this.panel) this.panel.hidden = true;
  }
}

export const liveProgress = new LiveProgressController();
