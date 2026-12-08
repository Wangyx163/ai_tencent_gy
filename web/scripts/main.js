/* ============================================================
   卓蔚宝贝 · 公益内容工作台
   产品逻辑：一条主线（投入 → 成稿 → 放行）+ 一条决策轨（待你拍板）
   机器干重活（提纯/配图/拆稿/扫描），人只做不可委托的决定。
   成稿区是可编辑的：所见即所得 + Markdown 输入习惯。
   ============================================================ */
(function () {
  'use strict';

  var SNAP = window.__SNAPSHOT__;
  var API = null;          // 实时后端地址，探测成功才赋值
  var S = {
    sample: 'A',
    liveProjectId: null,  // 实时后端项目 ID（离线快照时为 null）
    syncTimers: {},       // 草稿防抖同步定时器
    stage: 'drop',        // drop | result
    channel: 'wechat',
    showOverseasTabs: false,
    wxTheme: 'zhuowei_warm',
    wxPreview: false,
    wxDraftConfigured: false,
    liveThemes: null,
    loadingChannel: null,
    dyAudioUrl: '',
    dyVoice: 'zh-CN-XiaoxiaoNeural',
    ctx: null,            // 当前样本的上下文
    resolved: {},         // 决策完成状态
    overseas: false,      // 海外授权开关
    drafts: {},           // 可编辑草稿副本
    edited: {},           // 渠道是否被人工改过
    exported: false,
    ledger: {},
    trace: null,          // 当前展开溯源的段落 id
    insertIdx: null,      // 当前展开的段间插图选择器位置
    pendingInsertPos: 0   // 上传本地图片待插入的块下标
  };

  /* ---------- 工具 ---------- */
  function h(str) {
    return String(str == null ? '' : str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }
  function $(id) { return document.getElementById(id); }
  function clone(o) { return JSON.parse(JSON.stringify(o)); }

  var CH_LABEL = {
    website: '官网', wechat: '公众号', xiaohongshu: '小红书',
    weibo: '微博', douyin: '抖音',
    x_twitter: 'X', instagram: 'Ins', tiktok: 'TikTok'
  };
  var ALL = ['website', 'wechat', 'xiaohongshu', 'weibo', 'douyin',
    'x_twitter', 'instagram', 'tiktok'];
  var DOMESTIC = ['website', 'wechat', 'xiaohongshu', 'weibo', 'douyin'];
  var OVERSEAS = ['x_twitter', 'instagram', 'tiktok'];

  var WX_THEMES_ORDER = [
    { id: 'zhuowei_warm', label: '温情公益' },
    { id: 'cyber_zen_clean', label: '赛博禅心' },
    { id: 'zhuowei_frontier', label: '前沿进展·模板1' },
    { id: 'zhuowei_story', label: '宝贝故事·模板2' }
  ];

  var REDLINE_RULES = [
    { kind: 'red', cat: '医疗红线', word: '彻底治愈', replace: '改善症状与减少发作' },
    { kind: 'red', cat: '医疗红线', word: '根治', replace: '长期管理' },
    { kind: 'red', cat: '医疗红线', word: '特效药', replace: '在研靶向疗法' },
    { kind: 'red', cat: '医疗红线', word: '神药', replace: '受试药物' },
    { kind: 'red', cat: '医疗红线', word: '百分百有效', replace: '在研究中观察到积极信号' },
    { kind: 'red', cat: '医疗红线', word: '安全无副作用', replace: '需由专业医生评估安全性与风险' },
    { kind: 'ai', cat: '去AI腔', word: '值得一提的是', replace: '' },
    { kind: 'ai', cat: '去AI腔', word: '总而言之', replace: '' },
    { kind: 'ai', cat: '去AI腔', word: '不仅如此', replace: '同时' },
    { kind: 'ai', cat: '去AI腔', word: '圆满落幕', replace: '顺利结束' },
    { kind: 'ai', cat: '去AI腔', word: '家人们谁懂啊', replace: '' },
    { kind: 'ai', cat: '去AI腔', word: '绝绝子', replace: '' },
    { kind: 'ai', cat: '去AI腔', word: '闭眼冲', replace: '' },
    { kind: 'ai', cat: '去AI腔', word: '抓手', replace: '核心措施' },
    { kind: 'ai', cat: '去AI腔', word: '赋能', replace: '支持' }
  ];

  var STATUS_LABEL = {
    DRAFT: '草稿', PENDING_REVIEW: '待审', EXPORTED: '已导出待发',
    PUBLISHED: '已发布', FAILED: '发布失败'
  };

  /* ============================================================
     数据装配：把快照 / 实时后端统一成同一份上下文
     ============================================================ */
  function buildCtx(sampleKey) {
    var src = sampleKey === 'B' ? SNAP.scenarioB : SNAP;
    return {
      key: sampleKey,
      project: clone(src.project),
      images: clone(src.images),
      canonical: clone(src.artifacts.canonical),
      drafts: clone(src.artifacts),
      ledger: clone(src.ledger),
      privacy: clone(src.privacy_entities || []),
      asr: src.asr_corrections || [],
      specs: SNAP.channels
    };
  }

  /* ---------- 实时后端 API 助手与数据适配 ---------- */
  function apiJson(method, path, body) {
    var opts = { method: method, headers: {} };
    if (body !== undefined) {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(body);
    }
    return fetch((API || '') + path, opts).then(function (r) {
      return r.text().then(function (txt) {
        var parsed = {};
        try { parsed = txt ? JSON.parse(txt) : {}; } catch (e) { parsed = { error: txt }; }
        if (!r.ok) {
          throw new Error((parsed && parsed.error) || ('HTTP ' + r.status));
        }
        return parsed;
      });
    });
  }

  function buildCtxFromBackend(data, keyHint) {
    var drafts = {};
    var rawDrafts = data.drafts || {};
    Object.keys(rawDrafts).forEach(function (ch) {
      var item = rawDrafts[ch];
      drafts[ch] = clone(item && item.payload ? item.payload : item);
    });
    var canonical = data.canonical && data.canonical.payload ? clone(data.canonical.payload) : null;
    if (canonical) drafts.canonical = canonical;

    var images = (data.images || []).map(function (im) {
      var copy = clone(im);
      var rel = copy.local_src || ('/api/projects/' + data.project.project_id + '/images/' + copy.image_id + '/file');
      copy.local_src = (API || '') + rel;
      return copy;
    });

    var ledgerMap = {};
    (data.ledger || []).forEach(function (t) {
      ledgerMap[t.channel] = t.status;
    });

    return {
      key: keyHint || 'LIVE',
      project: clone(data.project),
      images: images,
      canonical: canonical,
      drafts: drafts,
      ledger: ledgerMap,
      privacy: clone(data.privacy_entities || []),
      asr: clone(data.asr_corrections || []),
      specs: (data.channels && data.channels.length) ? data.channels : SNAP.channels
    };
  }

  function scheduleDraftSync(ch) {
    if (!API || !S.liveProjectId || !S.drafts[ch]) return;
    if (S.syncTimers[ch]) clearTimeout(S.syncTimers[ch]);
    S.syncTimers[ch] = setTimeout(function () {
      delete S.syncTimers[ch];
      apiJson('PUT', '/api/projects/' + S.liveProjectId + '/drafts/' + ch, {
        payload: S.drafts[ch],
        confirm: true
      }).catch(function () {});
    }, 550);
  }

  function flushPendingDraftSyncs() {
    if (!API || !S.liveProjectId) return Promise.resolve();
    var jobs = [];
    Object.keys(S.syncTimers).forEach(function (ch) {
      clearTimeout(S.syncTimers[ch]);
      delete S.syncTimers[ch];
      if (S.drafts[ch]) {
        jobs.push(apiJson('PUT', '/api/projects/' + S.liveProjectId + '/drafts/' + ch, {
          payload: S.drafts[ch],
          confirm: true
        }));
      }
    });
    Object.keys(S.edited).forEach(function (ch) {
      if (S.edited[ch] && S.drafts[ch]) {
        jobs.push(apiJson('PUT', '/api/projects/' + S.liveProjectId + '/drafts/' + ch, {
          payload: S.drafts[ch],
          confirm: true
        }));
      }
    });
    return Promise.all(jobs);
  }

  function specOf(ch) {
    var list = S.ctx.specs || [];
    for (var i = 0; i < list.length; i++) if (list[i].id === ch) return list[i];
    return { id: ch, name: CH_LABEL[ch] || ch, priority: 'P1', language: 'zh' };
  }

  function isLocked(ch) {
    var sp = specOf(ch);
    return !!(sp.requires_overseas_auth && !S.overseas);
  }

  function imgById(id) {
    var list = S.ctx.images || [];
    for (var i = 0; i < list.length; i++) if (list[i].image_id === id) return list[i];
    return null;
  }

  /* ============================================================
     富文本：清洗 / 序列化
     只允许排版标签，不允许链接与任何属性——外链由机器统一剥离
     ============================================================ */
  var ALLOW = { B: 1, STRONG: 1, I: 1, EM: 1, U: 1, S: 1, STRIKE: 1, DEL: 1, BR: 1, SPAN: 1 };

  function sanitize(html) {
    var box = document.createElement('div');
    box.innerHTML = String(html == null ? '' : html);
    (function walk(node) {
      var kids = Array.prototype.slice.call(node.childNodes);
      kids.forEach(function (n) {
        if (n.nodeType === 3) return;
        if (n.nodeType !== 1) { n.remove(); return; }
        if (!ALLOW[n.tagName]) {
          var frag = document.createDocumentFragment();
          while (n.firstChild) frag.appendChild(n.firstChild);
          n.replaceWith(frag);
          return;
        }
        Array.prototype.slice.call(n.attributes).forEach(function (a) {
          n.removeAttribute(a.name);
        });
        walk(n);
      });
    })(box);
    return box.innerHTML;
  }

  function toText(html) {
    var box = document.createElement('div');
    box.innerHTML = sanitize(html);
    return box.innerHTML.replace(/<br\s*\/?>/gi, '\n')
      .replace(/<[^>]+>/g, '')
      .replace(/&nbsp;/g, ' ')
      .replace(/&lt;/g, '<').replace(/&gt;/g, '>')
      .replace(/&quot;/g, '"').replace(/&#39;/g, "'")
      .replace(/&amp;/g, '&');
  }

  function toMarkdown(html) {
    var box = document.createElement('div');
    box.innerHTML = sanitize(html);
    return (function ser(n) {
      var out = '';
      Array.prototype.forEach.call(n.childNodes, function (c) {
        if (c.nodeType === 3) { out += c.data; return; }
        if (c.nodeType !== 1) return;
        var t = c.tagName, inner = ser(c);
        if (t === 'BR') out += '\n';
        else if (t === 'B' || t === 'STRONG') out += '**' + inner + '**';
        else if (t === 'I' || t === 'EM') out += '*' + inner + '*';
        else if (t === 'S' || t === 'STRIKE' || t === 'DEL') out += '~~' + inner + '~~';
        else if (t === 'U') out += '<u>' + inner + '</u>';
        else out += inner;
      });
      return out;
    })(box).replace(/\u00a0/g, ' ').trim();
  }

  /* 秀米只能吃内联样式：把排版标签翻译成带 style 的 span */
  function toInline(html) {
    var box = document.createElement('div');
    box.innerHTML = sanitize(html);
    return (function ser(n) {
      var out = '';
      Array.prototype.forEach.call(n.childNodes, function (c) {
        if (c.nodeType === 3) { out += h(c.data); return; }
        if (c.nodeType !== 1) return;
        var t = c.tagName, inner = ser(c);
        if (t === 'BR') out += '<br />';
        else if (t === 'B' || t === 'STRONG') out += '<strong style="font-weight:700;">' + inner + '</strong>';
        else if (t === 'I' || t === 'EM') out += '<em style="font-style:italic;">' + inner + '</em>';
        else if (t === 'U') out += '<span style="text-decoration:underline;">' + inner + '</span>';
        else if (t === 'S' || t === 'STRIKE' || t === 'DEL') {
          out += '<span style="text-decoration:line-through;">' + inner + '</span>';
        } else out += inner;
      });
      return out;
    })(box);
  }

  function stripRawSectionHtml(raw) {
    var txt = String(raw == null ? '' : raw);
    if (txt.indexOf('<') === -1) return txt;
    return txt
      .replace(/<br\s*\/?>/gi, '\n')
      .replace(/<\/(?:section|div|p|blockquote|h[1-6]|li)>\s*(?=\S)/gi, '\n')
      .replace(/<\/?(?:section|div|p|blockquote|h[1-6]|ul|ol|li|strong|em|b|i|u|span)[^>]*>/gi, '')
      .replace(/\n{3,}/g, '\n\n')
      .trim();
  }

  function blockRich(b) {
    if (b.html != null && !/<(?:section|div|p|blockquote|h[1-6]|table)\b/i.test(String(b.html))) {
      return b.html;
    }
    return h(stripRawSectionHtml(b.text)).replace(/\n/g, '<br>');
  }

  /* ============================================================
     字数：目标区间 + 实时计数
     ============================================================ */
  function targetRange(sp) {
    var s = String(sp.target_length || '');
    var m = s.match(/(\d+)\s*[-–~至]\s*(\d+)\s*字/);
    if (m) return { min: +m[1], max: +m[2] };
    m = s.match(/(\d+)\s*字以内/);
    if (m) return { min: 0, max: +m[1] };
    m = s.match(/约?\s*(\d+)\s*字/);
    if (m) return { min: Math.round(+m[1] * 0.85), max: Math.round(+m[1] * 1.15), label: '约 ' + m[1] };
    return null;
  }

  function countChars(ch) {
    var d = S.drafts[ch];
    if (!d) return 0;
    var n = 0;
    (d.blocks || []).forEach(function (b) {
      if (b.block_type === 'image' || b.block_type === 'table') return;
      n += toText(blockRich(b)).replace(/\s/g, '').length;
    });
    return n;
  }

  /* ============================================================
     决策模型：只有必须由人决定的事才进右轨
     ============================================================ */
  function buildDecisions() {
    var out = [];

    if ((S.ctx.privacy || []).length) {
      out.push({
        id: 'privacy',
        name: '隐私脱敏',
        why: '原稿含 ' + S.ctx.privacy.length + ' 类可识别信息',
        resolved: !!S.resolved.privacy,
        kind: 'privacy'
      });
    }

    var hints = (S.ctx.canonical && S.ctx.canonical.review_hints) || [];
    if (hints.length) {
      out.push({
        id: 'compliance',
        name: '医疗表述核对',
        why: hints.length + ' 条需人工确认的合规提示',
        resolved: !!S.resolved.compliance,
        kind: 'compliance',
        hints: hints
      });
    }

    out.push({
      id: 'overseas',
      name: '海外英文渠道',
      why: S.overseas ? '已授权，X / Ins / TikTok 可导出' : '未获授权，X / Ins / TikTok 已锁定',
      resolved: !!S.resolved.overseas,
      kind: 'overseas'
    });

    var missing = missingDisclaimer();
    if (missing.length) {
      out.push({
        id: 'disclaimer',
        name: '免责声明缺失',
        why: missing.length + ' 个平台正文里没有免责声明',
        resolved: false,
        kind: 'disclaimer',
        missing: missing
      });
    }

    return out;
  }

  function missingDisclaimer() {
    return exportChannels().filter(function (ch) {
      var d = S.drafts[ch];
      if (!d) return false;
      return !(d.blocks || []).some(function (b) { return b.block_type === 'disclaimer'; });
    });
  }

  function patchDisclaimers() {
    var g = SNAP.guardrails || {};
    missingDisclaimer().forEach(function (ch) {
      var sp = specOf(ch);
      var text = sp.language === 'en'
        ? (g.mandatory_disclaimer_en || 'This content is for rare disease awareness only and is not medical advice.')
        : (g.mandatory_disclaimer_zh || '【温馨提示】本文仅作疾病科普与公益信息交流，不构成任何诊疗建议。');
      S.drafts[ch].blocks.push({
        block_type: 'disclaimer',
        text: text,
        image_id: '', caption: '', table_id: '',
        source_paragraph_ids: []
      });
      S.drafts[ch].disclaimer_present = true;
      S.edited[ch] = true;
      scheduleDraftSync(ch);
    });
  }

  function openCount() {
    return buildDecisions().filter(function (d) { return !d.resolved; }).length;
  }

  /* ============================================================
     渲染：右轨
     ============================================================ */
  function renderRail() {
    if (S.stage === 'drop') {
      $('railCount').textContent = '0';
      $('railCount').setAttribute('data-zero', 'true');
      $('railLede').textContent = '投入素材后，这里会列出必须由人决定的事。';
      $('decisions').innerHTML = '';
      $('doneBox').hidden = true;
      $('exportBtn').disabled = true;
      $('exportBtn').textContent = '导出发布包';
      $('releaseNote').textContent = '先投入素材';
      return;
    }

    var list = buildDecisions();
    var open = list.filter(function (d) { return !d.resolved; }).length;

    $('railCount').textContent = String(open);
    $('railCount').setAttribute('data-zero', open === 0 ? 'true' : 'false');
    $('railLede').textContent = open === 0
      ? '全部拍板完成，可以导出。'
      : '机器不会替你做这些决定。清空这一栏，就能导出。';

    var html = '';
    list.forEach(function (d) {
      var isOpen = S.resolved['open_' + d.id] && !d.resolved;
      html += '<div class="decision" data-id="' + h(d.id) + '" data-resolved="' +
        (d.resolved ? 'true' : 'false') + '" data-open="' + (isOpen ? 'true' : 'false') + '">';
      html += '<button type="button" class="decision-btn" data-toggle="' + h(d.id) + '"' +
        (d.resolved ? ' disabled' : '') + ' aria-expanded="' + (isOpen ? 'true' : 'false') + '">';
      html += '<span class="decision-icon" aria-hidden="true">' + (d.resolved ? '✓' : '!') + '</span>';
      html += '<span class="decision-main"><span class="decision-name">' + h(d.name) + '</span>';
      html += '<span class="decision-why">' + h(d.why) + '</span></span>';
      html += '<span class="decision-chev" aria-hidden="true">›</span>';
      html += '</button>';
      html += '<div class="decision-body"' + (isOpen ? '' : ' hidden') + '>' + bodyOf(d) + '</div>';
      html += '</div>';
    });
    $('decisions').innerHTML = html;

    renderDone();
    renderRelease(open);
  }

  function bodyOf(d) {
    var s = '<div class="decision-detail">';
    if (d.kind === 'privacy') {
      s += '机器已标出这些位置，需要你确认正文里已经处理干净。';
      s += '<div class="mini-list">';
      S.ctx.privacy.forEach(function (p) {
        s += '<div class="mini-item"><span class="mini-item-key">' + h(p.type) + '</span>';
        s += '<span class="mini-item-val">' + h(p.value) + '（' + h(p.count) + ' 处）</span>';
        s += '<span class="mini-item-act">' + h(p.action) + '</span></div>';
      });
      s += '</div>';
      s += '<div class="decision-actions"><button type="button" class="btn btn-sm btn-ok" ' +
        'data-resolve="privacy">已确认脱敏干净</button></div>';
    } else if (d.kind === 'compliance') {
      s += '涉及疾病与临床内容，机器不能替你拍板。';
      s += '<div class="mini-list">';
      d.hints.forEach(function (t) {
        s += '<div class="mini-item"><span class="mini-item-val">' + h(t) + '</span></div>';
      });
      s += '</div>';
      s += '<div class="decision-actions"><button type="button" class="btn btn-sm btn-ok" ' +
        'data-resolve="compliance">已核对，无夸大表述</button></div>';
    } else if (d.kind === 'overseas') {
      s += '患儿故事出海需要单独授权。默认关闭，防止未经同意流出海外。';
      s += '<div class="switch-row"><span>已获得海外传播授权</span>' +
        '<button type="button" class="switch" role="switch" id="ovsSwitch" aria-checked="' +
        (S.overseas ? 'true' : 'false') + '" aria-label="海外传播授权"></button></div>';
      s += '<div class="decision-actions"><button type="button" class="btn btn-sm btn-ok" ' +
        'data-resolve="overseas">' + (S.overseas ? '确认，导出含英文渠道' : '确认，不发海外') +
        '</button></div>';
    } else if (d.kind === 'disclaimer') {
      s += '医疗与公益内容必须带免责声明。机器已备好标准文本，一键补进正文。';
      s += '<div class="mini-list">';
      d.missing.forEach(function (ch) {
        s += '<div class="mini-item"><span class="mini-item-key">' + h(CH_LABEL[ch]) +
          '</span><span class="mini-item-val">' + h(specOf(ch).name || '') + '</span></div>';
      });
      s += '</div>';
      s += '<div class="decision-actions"><button type="button" class="btn btn-sm btn-ok" ' +
        'data-patch-disclaimer>一键补上标准免责声明</button></div>';
    }
    s += '</div>';
    return s;
  }

  function renderDone() {
    var items = [];
    var asr = S.ctx.asr || [];
    if (asr.length) {
      items.push('语音错词自动纠偏 ' + asr.length + ' 处');
      asr.forEach(function (c) { items.push('　' + c.wrong + ' → ' + c.correct); });
    }
    var imgs = S.ctx.images || [];
    if (imgs.length) items.push('已自动配图 ' + imgs.length + ' 张并写入图注');
    var tbl = (S.ctx.canonical && S.ctx.canonical.tables) || [];
    if (tbl.length) items.push('已原样保留临床数据表 ' + tbl.length + ' 张');
    items.push('已按平台规则剥离外链，公众号保留「阅读原文」');
    items.push('已生成 8 个平台草稿并标注溯源段落');

    $('doneBox').hidden = false;
    $('doneList').innerHTML = items.map(function (t) {
      return '<div class="done-item">' + h(t) + '</div>';
    }).join('');
  }

  function renderRelease(open) {
    var btn = $('exportBtn');
    var note = $('releaseNote');
    if (S.exported) {
      btn.disabled = true;
      btn.textContent = '已导出';
      note.textContent = '发布包已生成，状态登记在下方';
      return;
    }
    if (open > 0) {
      btn.disabled = true;
      btn.textContent = '导出发布包';
      note.textContent = '还有 ' + open + ' 件事等你拍板';
    } else {
      btn.disabled = false;
      btn.textContent = '导出发布包';
      note.textContent = '将导出 ' + exportChannels().length + ' 个平台';
    }
  }

  function exportChannels() {
    return ALL.filter(function (ch) { return !isLocked(ch); });
  }

  /* ============================================================
     渲染：渠道切换 —— 聚焦国内 5 端，海外平台可折叠展开
     ============================================================ */
  function renderChannels() {
    var s = '';
    DOMESTIC.forEach(function (ch) { s += chip(ch); });
    if (S.showOverseasTabs) {
      OVERSEAS.forEach(function (ch) { s += chip(ch); });
    }
    s += '<button type="button" class="chip chip--toggle" id="toggleOverseasTabs">' +
      (S.showOverseasTabs ? '收起海外' : '海外渠道(暂缓) ▸') + '</button>';
    $('channels').innerHTML = s;
  }

  function chip(ch) {
    var locked = isLocked(ch);
    var sel = S.channel === ch;
    return '<button type="button" role="tab" class="chip" data-ch="' + h(ch) + '"' +
      ' aria-selected="' + (sel ? 'true' : 'false') + '"' +
      (locked ? ' data-locked="true"' : '') + '>' +
      '<span>' + h(CH_LABEL[ch]) + '</span>' +
      (locked ? '<span class="chip-lock" aria-hidden="true">🔒</span>' : '') +
      '</button>';
  }

  /* ============================================================
     Aha 小巧思：红线与反 AI 腔实时体检
     ============================================================ */
  function scanDraftHealth(ch) {
    var d = S.drafts[ch];
    if (!d) return [];
    var hits = [];
    var blocks = d.blocks || [];
    function checkText(txt, targetType, bi) {
      if (!txt) return;
      REDLINE_RULES.forEach(function (r) {
        if (txt.indexOf(r.word) !== -1) {
          hits.push({
            kind: r.kind,
            cat: r.cat,
            word: r.word,
            replace: r.replace,
            targetType: targetType,
            bi: bi
          });
        }
      });
      if (/1[3-9]\d{9}/.test(txt)) {
        hits.push({ kind: 'privacy', cat: '隐私提醒', word: '疑似手机号', replace: '', targetType: targetType, bi: bi, readonly: true });
      }
    }
    checkText(d.title || '', 'title', -1);
    blocks.forEach(function (b, idx) {
      if (b.block_type === 'image' || b.block_type === 'table') return;
      checkText(stripRawSectionHtml(b.text || ''), 'block', idx);
    });
    return hits;
  }

  function renderHealthBarHtml(ch) {
    var hits = scanDraftHealth(ch);
    if (!hits.length) {
      return '<div class="health-bar" id="healthBar" data-clean="true">' +
        '<span>✓ 红线与去 AI 腔体检通过（未发现夸大疗效、套话或未脱敏号码）</span></div>';
    }
    var pills = hits.map(function (it, idx) {
      var cls = it.kind === 'red' ? 'health-pill health-pill--red'
        : it.kind === 'privacy' ? 'health-pill health-pill--privacy'
        : 'health-pill';
      var act = it.readonly
        ? '<span class="health-pill-act">请人工复核</span>'
        : '<span class="health-pill-act">' + (it.replace ? ('替换为「' + h(it.replace) + '」') : '一键删除') + '</span>';
      return '<button type="button" class="' + cls + '" data-health-fix="' + idx + '">' +
        '<span>' + h(it.cat) + '：' + h(it.word) + '</span>' + act + '</button>';
    }).join('');
    return '<div class="health-bar" id="healthBar" data-clean="false">' +
      '<span>体检发现 ' + hits.length + ' 处可优化项（点击直接修正）：</span>' + pills + '</div>';
  }

  function updateHealthBarOnly() {
    var old = $('healthBar');
    if (!old) return;
    var wrap = document.createElement('div');
    wrap.innerHTML = renderHealthBarHtml(S.channel);
    if (wrap.firstChild) old.replaceWith(wrap.firstChild);
  }

  function renderWechatToolbarHtml() {
    var btns = WX_THEMES_ORDER.map(function (t) {
      return '<button type="button" class="wx-theme-btn" data-wx-theme="' + t.id + '"' +
        ' aria-pressed="' + (S.wxTheme === t.id ? 'true' : 'false') + '">' + h(t.label) + '</button>';
    }).join('');
    return '<div class="wx-toolbar">' +
      '<div class="wx-themes" role="group" aria-label="公众号排版模板">' + btns + '</div>' +
      '<div class="wx-mode-group">' +
      '<button type="button" class="wx-theme-btn" data-wx-mode="edit" aria-pressed="' + (!S.wxPreview ? 'true' : 'false') + '">编辑正文</button>' +
      '<button type="button" class="wx-theme-btn" data-wx-mode="preview" aria-pressed="' + (S.wxPreview ? 'true' : 'false') + '">375px 手机预览</button>' +
      '</div></div>';
  }

  function renderDouyinTtsHtml() {
    if (!API || !S.liveProjectId) return '';
    var audio = S.dyAudioUrl
      ? '<audio controls class="dy-tts-audio" src="' + h(S.dyAudioUrl) + '"></audio>' +
        '<a class="btn btn-quiet btn-xs" href="' + h(S.dyAudioUrl) + '" download="douyin_voiceover.mp3">下载 MP3</a>'
      : '';
    return '<div class="dy-tts-bar">' +
      '<span>🎙️ 免费中文口播配音 (Edge-TTS)：</span>' +
      '<select class="dy-tts-select" id="dyVoiceSel" aria-label="选择配音音色">' +
      '<option value="zh-CN-XiaoxiaoNeural"' + (S.dyVoice === 'zh-CN-XiaoxiaoNeural' ? ' selected' : '') + '>晓晓（温和清晰女声）</option>' +
      '<option value="zh-CN-YunxiNeural"' + (S.dyVoice === 'zh-CN-YunxiNeural' ? ' selected' : '') + '>云希（沉稳叙事男声）</option>' +
      '<option value="zh-CN-XiaoyiNeural"' + (S.dyVoice === 'zh-CN-XiaoyiNeural' ? ' selected' : '') + '>晓伊（亲切青年女声）</option>' +
      '</select>' +
      '<button type="button" class="btn btn-primary btn-xs" id="genDouyinVoice">生成配音试听</button>' +
      audio +
      '</div>';
  }

  /* ============================================================
     渲染：草稿纸（可编辑）
     ============================================================ */
  function renderSheet() {
    var ch = S.channel;
    var d = S.drafts[ch];
    var sheet = $('sheet');
    if (S.loadingChannel === ch) {
      sheet.innerHTML = '<div class="sheet-head"><p style="color:var(--ink-2)">正在按「' +
        h(CH_LABEL[ch] || ch) + '」平台规范生成草稿…</p></div>';
      return;
    }
    if (!d) {
      sheet.innerHTML = '<div class="sheet-head"><p style="color:var(--ink-3)">该渠道草稿尚未生成。</p></div>';
      return;
    }

    var sp = specOf(ch);
    var locked = isLocked(ch);

    var s = '<div class="sheet-head">';

    /* 眉标：只留对改稿真正有用的约束 —— 字数 */
    s += '<div class="sheet-eyebrow" id="sheetEyebrow"></div>';

    if (locked) {
      s += '<h2 class="sheet-title" style="color:var(--ink-3)">海外渠道未解锁</h2>';
      s += '<p style="margin-top:8px;font-size:var(--t-sm);color:var(--ink-3)">' +
        '在右侧「海外英文渠道」中确认授权后，才能查看与导出这一平台。</p>';
      s += '</div>';
      sheet.innerHTML = s;
      return;
    }

    /* 标题 + 备选标题 */
    s += '<h2 class="sheet-title" id="draftTitle" contenteditable="true" spellcheck="false" ' +
      'data-edit="title" data-ph="写标题…">' + h(d.title) + '</h2>';
    if (d.alternative_titles && d.alternative_titles.length) {
      s += '<div class="alt-titles" role="group" aria-label="备选标题">';
      d.alternative_titles.forEach(function (t, i) {
        s += '<button type="button" class="alt-title" data-alt="' + i + '" aria-pressed="' +
          (t === d.title ? 'true' : 'false') + '">' +
          '<span class="alt-title-key">' + String.fromCharCode(65 + i) + '</span>' +
          '<span>' + h(t) + '</span></button>';
      });
      s += '</div>';
    }
    s += '</div>';

    /* Aha 实时红线与去 AI 腔体检条 */
    s += renderHealthBarHtml(ch);

    /* 公众号：4 套模板切换与手机预览切换 */
    if (ch === 'wechat') s += renderWechatToolbarHtml();

    /* 抖音：免费 Edge-TTS 配音条 */
    if (ch === 'douyin') s += renderDouyinTtsHtml();

    /* 小红书：首图决策条 */
    if (ch === 'xiaohongshu') {
      if (d.cover_text_suggestion) {
        s += '<div style="padding:var(--s-5) var(--s-6) 0">';
        s += '<div class="cover-text-suggest"><strong>封面压字建议：</strong>' +
          h(d.cover_text_suggestion) + '</div></div>';
      }
      s += '<div style="padding:0 var(--s-6)"><div class="cover-strip">';
      (d.image_sequence || []).forEach(function (it) {
        var im = imgById(it.image_id);
        if (!im) return;
        s += '<div class="cover-item" data-cover="' +
          (it.role === 'recommended_cover' ? 'true' : 'false') + '">';
        s += '<img src="' + h(im.local_src) + '" alt="' + h(it.caption || '') + '" loading="lazy" />';
        s += '<div class="cover-cap">' +
          (it.role === 'recommended_cover' ? '<strong>AI 推荐首图</strong><br>' : '') +
          h(it.caption || '') +
          '</div></div>';
      });
      s += '</div></div>';
    }

    if (ch === 'wechat' && S.wxPreview) {
      s += '<div class="wx-phone-wrap"><div class="wx-phone-frame">' +
        compileXiumi('wechat', true) + '</div></div>';
    } else {
      /* 正文：衬线，可直接改 + 段间可手动插图 */
      s += '<div class="sheet-body" id="sheetBody">';
      var blocksList = d.blocks || [];
      if (ch !== 'weibo' && ch !== 'douyin') s += insertRowHtml(0);
      blocksList.forEach(function (b, i) {
        var rendered = blockHtml(b, i);
        if (!rendered) return;
        s += rendered;
        if (ch !== 'weibo' && ch !== 'douyin' && b.block_type !== 'disclaimer') {
          s += insertRowHtml(i + 1);
        }
      });
      s += '</div>';
    }

    /* 话题 */
    if (d.hashtags && d.hashtags.length) {
      s += '<div style="padding:0 var(--s-6) var(--s-5)"><div class="tags">';
      d.hashtags.forEach(function (t) {
        s += '<span class="tag">#' + h(String(t).replace(/^#/, '')) + '</span>';
      });
      s += '</div></div>';
    }

    /* 动作条 */
    s += '<div class="sheet-foot">';
    s += '<button type="button" class="btn btn-primary btn-sm" id="copyXiumi">' +
      (ch === 'wechat' ? '带图复制到公众号 / 秀米' : '复制排版富文本') + '</button>';
    if (ch === 'wechat') {
      s += '<button type="button" class="btn btn-ghost btn-sm" id="copyXiumiSlots">仅占位符复制</button>';
      if (API && S.liveProjectId && S.wxDraftConfigured) {
        s += '<button type="button" class="btn btn-ok btn-sm" id="pushWechatDraft">推送到公众号草稿箱</button>';
      }
    }
    s += '<button type="button" class="btn btn-ghost btn-sm" id="copyText">复制纯文本</button>';
    if (S.edited[ch]) {
      s += '<button type="button" class="btn btn-quiet" id="revert">还原为机器初稿</button>';
    }
    s += '<span class="sheet-foot-note">选中文字可改样式 · 回车换段</span>';
    s += '</div>';

    sheet.innerHTML = s;
    renderEyebrow();
  }

  /* 眉标：实时字数 vs 目标区间 */
  function renderEyebrow() {
    var box = $('sheetEyebrow');
    if (!box) return;
    var ch = S.channel;
    var sp = specOf(ch);
    var n = countChars(ch);
    var rg = targetRange(sp);

    var state = 'none';
    if (rg) state = n < rg.min ? 'under' : n > rg.max ? 'over' : 'ok';

    var s = '<span class="wc" data-state="' + state + '">' +
      '<span class="wc-n num">' + n + '</span> 字</span>';
    if (rg) {
      s += '<span class="wc-target">目标 ' +
        (rg.label ? rg.label : rg.min + '–' + rg.max) + ' 字</span>';
      if (state === 'over') s += '<span class="wc-warn">超出 ' + (n - rg.max) + ' 字</span>';
      else if (state === 'under') s += '<span class="wc-warn">还差 ' + (rg.min - n) + ' 字</span>';
    }
    box.innerHTML = s;
  }

  function insertRowHtml(idx) {
    var open = S.insertIdx === idx;
    var s = '<div class="blk-insert-row">' +
      '<button type="button" class="blk-insert-btn" data-insert-img="' + idx + '" aria-expanded="' +
      (open ? 'true' : 'false') + '">＋ 插入图片</button>';
    if (open) {
      var imgs = S.ctx.images || [];
      s += '<div class="img-picker-pop" data-picker-for="' + idx + '">';
      s += '<div class="img-picker-head"><span class="img-picker-title">在此处插入图片</span>' +
        '<div class="img-picker-actions">' +
        '<button type="button" class="btn btn-primary btn-xs" data-upload-local="' + idx + '">从电脑上传图片</button>' +
        '<button type="button" class="btn btn-quiet btn-xs" data-close-picker="1">收起</button>' +
        '</div></div>';
      if (imgs.length) {
        s += '<div class="img-picker-pool">';
        imgs.forEach(function (im) {
          var label = im.micro_label || im.visual_summary || im.filename || '图片';
          s += '<button type="button" class="img-pick-thumb" data-pick-img="' + h(im.image_id) + '" data-pos="' + idx + '" title="' + h(label) + '">' +
            '<img src="' + h(im.local_src || '') + '" alt="' + h(label) + '" />' +
            '<span>' + h(label) + '</span></button>';
        });
        s += '</div>';
      }
      s += '</div>';
    }
    s += '</div>';
    return s;
  }

  function imageOrderInDraft(blocks, bi) {
    var n = 0;
    for (var j = 0; j <= bi && j < blocks.length; j++) {
      if (blocks[j].block_type === 'image' && imgById(blocks[j].image_id)) n++;
    }
    return n || 1;
  }

  function blockHtml(b, i) {
    var t = b.block_type;

    if (t === 'image') {
      var im = imgById(b.image_id);
      if (!im) return '';
      var ord = imageOrderInDraft((S.drafts[S.channel] && S.drafts[S.channel].blocks) || [], i);
      var ordStr = (ord < 10 ? '0' : '') + ord;
      var capTxt = b.caption != null && b.caption !== '' ? b.caption : (im.micro_label || im.visual_summary || '');
      return '<figure class="blk-figure">' +
        '<div class="blk-fig-bar">' +
        '<span class="blk-fig-badge">图 ' + ordStr + '</span>' +
        '<div class="blk-fig-actions">' +
        '<button type="button" class="blk-fig-btn" data-img-move="up" data-bi="' + i + '" title="上移一段">↑ 上移</button>' +
        '<button type="button" class="blk-fig-btn" data-img-move="down" data-bi="' + i + '" title="下移一段">↓ 下移</button>' +
        '<button type="button" class="blk-fig-btn blk-fig-btn--danger" data-img-del="' + i + '" title="从正文移除">删除</button>' +
        '</div></div>' +
        '<img src="' + h(im.local_src || '') + '" alt="' + h(capTxt) +
        '" loading="lazy" />' +
        '<figcaption class="blk-figcap" contenteditable="true" spellcheck="false" data-edit="caption" data-bi="' + i + '" data-ph="点击填写图注（选填）…">' +
        h(capTxt) +
        '</figcaption></figure>';
    }

    if (t === 'table') {
      var tabs = (S.ctx.canonical && S.ctx.canonical.tables) || [];
      var tbl = null;
      for (var k = 0; k < tabs.length; k++) if (tabs[k].table_id === b.table_id) tbl = tabs[k];
      if (!tbl && tabs.length) tbl = tabs[0];
      if (!tbl) return wrapText(b, i, 'paragraph');
      var s = '<div class="blk-table-wrap"><table class="blk-table"><thead><tr>';
      (tbl.headers || []).forEach(function (hd) { s += '<th>' + h(hd) + '</th>'; });
      s += '</tr></thead><tbody>';
      (tbl.rows || []).forEach(function (r) {
        s += '<tr>';
        r.forEach(function (c) { s += '<td>' + h(c) + '</td>'; });
        s += '</tr>';
      });
      s += '</tbody></table></div>';
      return s;
    }

    if (t === 'disclaimer') {
      return '<div class="blk blk--disclaimer"><div class="blk-label">专业提示</div>' +
        '<div class="blk-disclaimer" contenteditable="true" spellcheck="false" ' +
        'data-edit="block" data-bi="' + i + '" data-ph="免责声明…">' +
        blockRich(b) + '</div></div>';
    }

    if (t === 'h2') {
      var d = S.drafts[S.channel];
      if (b.text && d && b.text.trim() === (d.title || '').trim()) return '';
      var long = b.text && b.text.length > 26;
      return wrapText(b, i, 'h2', long ? ' blk-h2--long' : '');
    }

    if (t === 'quote') return wrapText(b, i, 'quote');
    return wrapText(b, i, 'paragraph');
  }

  function wrapText(b, i, kind, extra) {
    var tag = kind === 'h2' ? 'h3' : kind === 'quote' ? 'blockquote' : 'p';
    var cls = kind === 'h2' ? 'blk-h2' : kind === 'quote' ? 'blk-quote' : 'blk-p';
    var ids = b.source_paragraph_ids || [];
    var canTrace = ids.length > 0;
    var ph = kind === 'h2' ? '小标题…' : kind === 'quote' ? '引用…' : '正文段落…';
    return '<div class="blk" data-kind="' + kind + '">' +
      '<' + tag + ' class="' + cls + (extra || '') + '" contenteditable="true" spellcheck="false" ' +
      'data-edit="block" data-bi="' + i + '" data-ph="' + ph + '">' + blockRich(b) + '</' + tag + '>' +
      (canTrace
        ? '<button type="button" class="blk-src" data-src="' + h(ids.join(',')) + '" ' +
          'aria-label="查看母稿出处">出处</button>'
        : '') +
      '</div>';
  }

  /* 溯源：按需展开，不常驻半屏 */
  function showTrace(pid, el) {
    var old = document.querySelector('.trace');
    if (old) old.remove();
    document.querySelectorAll('.blk-src[aria-pressed="true"]').forEach(function (b) {
      b.setAttribute('aria-pressed', 'false');
    });
    if (S.trace === pid) { S.trace = null; return; }
    S.trace = pid;

    var can = S.ctx.canonical;
    var para = null;
    (can.paragraphs || []).forEach(function (p) {
      if (p.paragraph_id === pid) para = p;
    });
    var facts = (can.fact_atoms || []).filter(function (f) {
      return f.source_paragraph_id === pid;
    });

    var s = '<div class="trace"><div class="trace-head">';
    s += '<span class="badge badge-brand">母稿出处 ' + h(pid) + '</span>';
    if (para && para.heading) s += '<span>' + h(para.heading) + '</span>';
    s += '</div>';
    s += '<div class="trace-src">' + h(para ? para.text : '（未找到对应段落）') + '</div>';
    if (facts.length) {
      s += '<div class="trace-facts">';
      facts.forEach(function (f) {
        s += '<div class="trace-fact"><span class="trace-fact-cat">' + h(f.category) +
          '</span><span>' + h(f.statement) + '</span></div>';
      });
      s += '</div>';
    }
    s += '</div>';

    var node = document.createElement('div');
    node.innerHTML = s;
    var box = node.firstChild;
    var host = el.closest('.blk') || el;
    if (host.nextSibling) host.parentNode.insertBefore(box, host.nextSibling);
    else host.parentNode.appendChild(box);
    el.setAttribute('aria-pressed', 'true');
    box.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  }

  /* ============================================================
     编辑：写回数据
     ============================================================ */
  function syncBlock(el) {
    var bi = Number(el.getAttribute('data-bi'));
    var blocks = S.drafts[S.channel].blocks;
    var b = blocks[bi];
    if (!b) return;
    b.html = sanitize(el.innerHTML);
    b.text = toText(b.html);
    S.edited[S.channel] = true;
    renderEyebrow();
    updateHealthBarOnly();
    refreshRevert();
    scheduleDraftSync(S.channel);
  }

  function refreshRevert() {
    var foot = document.querySelector('.sheet-foot');
    if (!foot || foot.querySelector('#revert')) return;
    if (!S.edited[S.channel]) return;
    var btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'btn btn-quiet';
    btn.id = 'revert';
    btn.textContent = '还原为机器初稿';
    var note = foot.querySelector('.sheet-foot-note');
    foot.insertBefore(btn, note);
  }

  /* 光标所在块 */
  function currentBlockEl() {
    var sel = window.getSelection();
    if (!sel || !sel.rangeCount) return null;
    var n = sel.anchorNode;
    if (!n) return null;
    if (n.nodeType === 3) n = n.parentNode;
    var el = n.closest ? n.closest('[data-edit]') : null;
    return el && $('sheet').contains(el) ? el : null;
  }

  /* 改块类型：正文 / 标题 / 引用 */
  function setBlockKind(el, kind) {
    var bi = Number(el.getAttribute('data-bi'));
    var b = S.drafts[S.channel].blocks[bi];
    if (!b || b.block_type === kind) return;
    b.block_type = kind;
    S.edited[S.channel] = true;
    var keep = sanitize(el.innerHTML);
    b.html = keep;
    b.text = toText(keep);
    var scroll = $('sheet').getBoundingClientRect().top;
    renderSheet();
    /* 焦点回到同一块 */
    var again = document.querySelector('[data-edit="block"][data-bi="' + bi + '"]');
    if (again) {
      again.focus();
      placeCaret(again, false);
    }
    window.scrollBy(0, $('sheet').getBoundingClientRect().top - scroll);
    hideFmtbar();
    scheduleDraftSync(S.channel);
  }

  function placeCaret(el, atEnd) {
    var r = document.createRange();
    r.selectNodeContents(el);
    r.collapse(!atEnd);
    var sel = window.getSelection();
    sel.removeAllRanges();
    sel.addRange(r);
  }

  /* 回车：拆成两段 */
  function splitBlock(el) {
    var sel = window.getSelection();
    if (!sel.rangeCount) return;
    var range = sel.getRangeAt(0);
    var bi = Number(el.getAttribute('data-bi'));
    var blocks = S.drafts[S.channel].blocks;
    var b = blocks[bi];
    if (!b) return;

    var tail = document.createRange();
    tail.setStart(range.startContainer, range.startOffset);
    tail.setEnd(el, el.childNodes.length);
    var frag = tail.extractContents();
    var box = document.createElement('div');
    box.appendChild(frag);

    syncBlock(el);

    var headHtml = sanitize(el.innerHTML);
    var tailHtml = sanitize(box.innerHTML);
    var kind = b.block_type === 'h2' ? 'paragraph' : b.block_type;

    b.html = headHtml;
    b.text = toText(headHtml);

    blocks.splice(bi + 1, 0, {
      block_type: kind === 'disclaimer' ? 'disclaimer' : kind,
      text: toText(tailHtml),
      html: tailHtml,
      image_id: '', caption: '', table_id: '',
      source_paragraph_ids: kind === 'disclaimer' ? [] : (b.source_paragraph_ids || [])
    });

    S.edited[S.channel] = true;
    var scroll = $('sheet').getBoundingClientRect().top;
    renderSheet();
    var again = document.querySelector('[data-edit="block"][data-bi="' + (bi + 1) + '"]');
    if (again) { again.focus(); placeCaret(again, false); }
    window.scrollBy(0, $('sheet').getBoundingClientRect().top - scroll);
    scheduleDraftSync(S.channel);
  }

  /* 退格：空块删除 / 块首合并到上一块 */
  function mergeBack(el) {
    var bi = Number(el.getAttribute('data-bi'));
    var blocks = S.drafts[S.channel].blocks;
    var b = blocks[bi];
    if (!b) return false;

    var empty = !toText(el.innerHTML).trim();
    if (empty && blocks.length > 1) {
      blocks.splice(bi, 1);
      S.edited[S.channel] = true;
      var scroll = $('sheet').getBoundingClientRect().top;
      renderSheet();
      var prev = document.querySelector('[data-edit="block"][data-bi="' + Math.max(0, bi - 1) + '"]');
      if (prev) { prev.focus(); placeCaret(prev, true); }
      window.scrollBy(0, $('sheet').getBoundingClientRect().top - scroll);
      scheduleDraftSync(S.channel);
      return true;
    }

    if (bi === 0) return false;
    var prevB = blocks[bi - 1];
    if (!prevB || ['image', 'table'].indexOf(prevB.block_type) > -1) return false;

    syncBlock(el);
    var head = prevB.html != null ? prevB.html : h(prevB.text);
    var tail = sanitize(el.innerHTML);
    prevB.html = head + tail;
    prevB.text = toText(prevB.html);
    blocks.splice(bi, 1);

    S.edited[S.channel] = true;
    var scroll2 = $('sheet').getBoundingClientRect().top;
    renderSheet();
    var again = document.querySelector('[data-edit="block"][data-bi="' + (bi - 1) + '"]');
    if (again) { again.focus(); placeCaret(again, true); }
    window.scrollBy(0, $('sheet').getBoundingClientRect().top - scroll2);
    scheduleDraftSync(S.channel);
    return true;
  }

  /* Markdown 行内：输入 **粗** *斜* __下划__ ~~删~~ 自动转格式 */
  var INLINE_MD = [
    { re: /\*\*([^*\n]+)\*\*$/, tag: 'b' },
    { re: /__([^_\n]+)__$/, tag: 'u' },
    { re: /~~([^~\n]+)~~$/, tag: 's' },
    { re: /(^|[^*])\*([^*\n]+)\*$/, tag: 'i', lead: 1 }
  ];

  function autoInline(el) {
    var sel = window.getSelection();
    if (!sel.rangeCount) return false;
    var node = sel.anchorNode;
    if (!node || node.nodeType !== 3) return false;
    if (node.parentNode !== el && !el.contains(node)) return false;

    var txt = node.data;
    for (var i = 0; i < INLINE_MD.length; i++) {
      var p = INLINE_MD[i];
      var m = p.re.exec(txt);
      if (!m) continue;
      var lead = p.lead ? m[1].length : 0;
      var inner = p.lead ? m[2] : m[1];
      var start = txt.length - m[0].length + lead;

      var r = document.createRange();
      r.setStart(node, start);
      r.setEnd(node, txt.length);
      r.deleteContents();
      var wrap = document.createElement(p.tag);
      wrap.textContent = inner;
      r.insertNode(wrap);

      var after = document.createRange();
      after.setStartAfter(wrap);
      after.collapse(true);
      sel.removeAllRanges();
      sel.addRange(after);
      return true;
    }
    return false;
  }

  /* Markdown 块级：行首 ## / > 空格 转块类型 */
  function autoBlock(el) {
    var bi = el.getAttribute('data-bi');
    if (bi == null) return false;
    /* 只看光标所在的这一行，块里可能已有多行 */
    var line = currentLineText(el);
    var m = /^(#{1,3})\s$/.exec(line);
    if (m) {
      stripPrefix(el, m[0].length);
      setBlockKind(el, 'h2');
      return true;
    }
    if (/^>\s$/.test(line)) {
      stripPrefix(el, 2);
      setBlockKind(el, 'quote');
      return true;
    }
    return false;
  }

  /* 光标所在行的文本（从行首到光标） */
  function currentLineText(el) {
    var sel = window.getSelection();
    if (!sel || !sel.rangeCount) return '';
    var node = sel.anchorNode;
    if (!node) return '';
    if (node.nodeType === 1) node = node.firstChild || node;
    if (node.nodeType !== 3) return '';
    var offset = sel.anchorOffset;
    var before = node.data.slice(0, offset);
    var nl = before.lastIndexOf('\n');
    return nl > -1 ? before.slice(nl + 1) : before;
  }

  /* 从光标所在行首删掉 n 个字符 */
  function stripPrefix(el, n) {
    var sel = window.getSelection();
    if (!sel || !sel.rangeCount) return;
    var node = sel.anchorNode;
    if (!node) return;
    if (node.nodeType === 1) node = node.firstChild || node;
    if (node.nodeType !== 3) return;

    var offset = sel.anchorOffset;
    var start = offset - n;
    if (start < 0) return;
    var before = node.data.slice(0, offset);
    if (before.lastIndexOf('\n') > -1) return;   // 不在行首，不动

    node.data = node.data.slice(0, start) + node.data.slice(offset);
    var r = document.createRange();
    r.setStart(node, start);
    r.collapse(true);
    sel.removeAllRanges();
    sel.addRange(r);
  }

  /* ============================================================
     富文本命令
     不依赖 execCommand 的 bold/italic/underline：Chromium 在元素有
     font-weight 继承时会输出 <span style="font-weight:normal">，
     这类内联样式在 sanitize 里被剥掉、格式就丢了。
     这里自己包语义标签，行为可预期。
     ============================================================ */
  var TAG_OF = { bold: 'B', italic: 'I', underline: 'U', strikeThrough: 'S' };

  function exec(cmd) {
    if (cmd === 'removeFormat') {
      var el = currentBlockEl();
      if (!el) return;
      var txt = el.textContent;
      el.textContent = txt;
      if (el.getAttribute('data-edit') === 'block') syncBlock(el);
      placeCaret(el, true);
      return;
    }

    var tag = TAG_OF[cmd];
    if (!tag) return;

    var sel = window.getSelection();
    if (!sel || !sel.rangeCount || sel.isCollapsed) return;
    var range = sel.getRangeAt(0);
    var host = currentBlockEl();
    if (!host || !host.contains(range.commonAncestorContainer)) return;

    /* 已在同种格式里 → 拆掉（切换语义） */
    var anc = range.commonAncestorContainer;
    if (anc.nodeType === 3) anc = anc.parentNode;
    var inside = anc.closest ? anc.closest(tag.toLowerCase()) : null;
    if (inside && host.contains(inside)) {
      unwrap(inside);
      if (host.getAttribute('data-edit') === 'block') syncBlock(host);
      return;
    }

    var frag = range.extractContents();
    /* extractContents 会带上嵌套的旧标签，保留它们，只在外层再包一层 */
    var wrap = document.createElement(tag);
    wrap.appendChild(frag);
    range.insertNode(wrap);

    var after = document.createRange();
    after.selectNodeContents(wrap);
    sel.removeAllRanges();
    sel.addRange(after);

    if (host.getAttribute('data-edit') === 'block') syncBlock(host);
  }

  function unwrap(node) {
    var parent = node.parentNode;
    while (node.firstChild) parent.insertBefore(node.firstChild, node);
    parent.removeChild(node);
    parent.normalize();
  }

  /* ============================================================
     浮动格式工具栏
     ============================================================ */
  function updateFmtbar() {
    var bar = $('fmtbar');
    var sel = window.getSelection();
    if (!sel || !sel.rangeCount || sel.isCollapsed) { hideFmtbar(); return; }
    var el = currentBlockEl();
    if (!el) { hideFmtbar(); return; }

    var rect = sel.getRangeAt(0).getBoundingClientRect();
    if (!rect.width && !rect.height) { hideFmtbar(); return; }

    bar.setAttribute('data-show', 'true');
    var bw = bar.offsetWidth;
    var bh = bar.offsetHeight;
    var left = Math.max(12, Math.min(window.innerWidth - bw - 12,
      rect.left + rect.width / 2 - bw / 2));
    var top = rect.top - bh - 10;
    if (top < 64) top = rect.bottom + 10;
    bar.style.left = Math.round(left) + 'px';
    bar.style.top = Math.round(top) + 'px';

    /* 高亮当前块类型 */
    var bi = el.getAttribute('data-bi');
    var kind = bi != null && S.drafts[S.channel].blocks[+bi]
      ? S.drafts[S.channel].blocks[+bi].block_type : 'paragraph';
    bar.querySelectorAll('[data-block]').forEach(function (b) {
      b.setAttribute('aria-pressed', b.dataset.block === kind ? 'true' : 'false');
    });
  }

  function hideFmtbar() {
    var bar = $('fmtbar');
    if (bar) bar.setAttribute('data-show', 'false');
  }

  /* ============================================================
     秀米富文本编译：镜像后端 xiumi_compiler 的槽位逻辑
     ============================================================ */
  function esc(v) {
    return String(v == null ? '' : v)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  function slot(tpl, vars) {
    return String(tpl).replace(/\{\{(\w+)\}\}/g, function (m, k) {
      return vars[k] == null ? '' : vars[k];
    });
  }

  function compileXiumi(ch, forcePreviewImages) {
    var themes = (S.liveThemes && S.liveThemes.themes) || SNAP.themes.themes;
    var activeThemeId = S.wxTheme || (S.ctx.project && S.ctx.project.preferred_xiumi_theme) || 'zhuowei_warm';
    var theme = themes[activeThemeId] || themes.zhuowei_warm;
    var sl = theme.slots;
    var d = S.drafts[ch];
    var can = S.ctx.canonical;
    var out = [sl.root_open];

    out.push(slot(sl.header_banner, {
      badge: esc('卓蔚宝贝支持中心 · ' + can.collection),
      title: esc(d.title),
      meta: esc('发布日期：' + can.publish_date + ' ｜ Dravet综合征公益信息档案')
    }));
    if (d.summary) out.push(slot(sl.lead_card, { text: esc(d.summary) }));

    var tableMap = {};
    (can.tables || []).forEach(function (t) { tableMap[t.table_id] = t; });
    var imgOrdinal = 0;

    (d.blocks || []).forEach(function (b) {
      var body = toInline(blockRich(b));
      if (b.block_type === 'h2') {
        out.push(slot(sl.h2, { text: body }));
      } else if (b.block_type === 'quote') {
        if (b.text.trim() === (d.summary || '').trim()) return;
        out.push(slot(sl.quote, { text: body }));
      } else if (b.block_type === 'paragraph') {
        out.push(slot(sl.paragraph, { text: body }));
      } else if (b.block_type === 'table') {
        var tb = tableMap[b.table_id] || (can.tables || [])[0];
        if (!tb) { if (b.text) out.push(slot(sl.paragraph, { text: body })); return; }
        var parts = [sl.table_wrapper_open];
        if (tb.headers && tb.headers.length) {
          parts.push('<thead><tr>' + tb.headers.map(function (x) {
            return slot(sl.table_th, { text: esc(x) });
          }).join('') + '</tr></thead>');
        }
        if (tb.rows && tb.rows.length) {
          parts.push('<tbody>' + tb.rows.map(function (r) {
            return '<tr>' + r.map(function (c) { return slot(sl.table_td, { text: esc(c) }); }).join('') + '</tr>';
          }).join('') + '</tbody>');
        }
        parts.push(sl.table_wrapper_close);
        out.push(parts.join(''));
      } else if (b.block_type === 'image') {
        var im = imgById(b.image_id);
        if (!im) return;
        imgOrdinal++;
        var idxStr = (imgOrdinal < 10 ? '0' : '') + imgOrdinal;
        var capVal = b.caption || im.micro_label || im.visual_summary || im.filename;
        var srcUrl = String(im.local_src || ('images/' + im.filename));
        var isPublicHttps = /^https:\/\//i.test(srcUrl);
        if (ch === 'wechat' && !isPublicHttps && !forcePreviewImages) {
          var numberedName = idxStr + '_' + (im.filename || ('image_' + idxStr + '.png'));
          var phTpl = sl.image_placeholder ||
            '<section style="margin:20px 0 24px 0;"><section style="border:2px dashed #90cdf4;background-color:#f7fbff;border-radius:8px;padding:20px 14px;text-align:center;"><p style="margin:0 0 6px 0;font-size:14px;font-weight:700;color:#2b6cb0;">【图 {{index}} 插图位】</p><p style="margin:0;font-size:12px;color:#5a6577;">请从发布包 images/ 拖入 {{filename}} 替换此框</p></section><p style="margin:8px 12px 0 12px;font-size:12px;line-height:1.6;color:#718096;text-align:center;">▲ {{caption}}</p></section>';
          out.push(slot(phTpl, {
            index: esc(idxStr),
            filename: esc(numberedName),
            caption: esc(capVal)
          }));
        } else {
          out.push(slot(sl.image_figure, {
            src: esc(srcUrl),
            caption: esc(capVal)
          }));
        }
      } else if (b.block_type === 'disclaimer') {
        out.push(slot(sl.disclaimer_card, { text: body }));
      }
    });

    if (sl.footer_read_more) out.push(sl.footer_read_more);
    out.push(sl.root_close);
    return out.join('\n');
  }

  function plainText(ch) {
    var d = S.drafts[ch];
    var lines = [d.title, ''];
    (d.blocks || []).forEach(function (b) {
      var t = toMarkdown(blockRich(b));
      if (b.block_type === 'h2') lines.push('## ' + t, '');
      else if (b.block_type === 'image') lines.push('[图] ' + (b.caption || ''), '');
      else if (b.block_type === 'table') lines.push('[表] 临床数据表', '');
      else if (t) lines.push(t, '');
    });
    if (d.hashtags && d.hashtags.length) {
      lines.push(d.hashtags.map(function (t) { return '#' + String(t).replace(/^#/, ''); }).join(' '));
    }
    return lines.join('\n').trim();
  }

  /* ============================================================
     复制：富文本走 text/html，退化到选区复制
     ============================================================ */
  function copyRich(htmlStr, plain, okMsg) {
    function fallback() {
      var ta = document.createElement('textarea');
      ta.value = plain;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      var ok = false;
      try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
      ta.remove();
      toast(ok ? okMsg + '（纯文本）' : '复制失败，请手动选中复制', false);
    }

    if (navigator.clipboard && window.ClipboardItem) {
      try {
        var item = new ClipboardItem({
          'text/html': new Blob([htmlStr], { type: 'text/html' }),
          'text/plain': new Blob([plain], { type: 'text/plain' })
        });
        navigator.clipboard.write([item]).then(function () {
          toast(okMsg, false);
        }).catch(fallback);
        return;
      } catch (e) { fallback(); return; }
    }
    fallback();
  }

  /* ============================================================
     ZIP 打包：store 模式，浏览器内直接生成真实文件
     ============================================================ */
  var CRC = (function () {
    var t = new Uint32Array(256);
    for (var n = 0; n < 256; n++) {
      var c = n;
      for (var k = 0; k < 8; k++) c = (c & 1) ? (0xEDB88320 ^ (c >>> 1)) : (c >>> 1);
      t[n] = c >>> 0;
    }
    return t;
  })();
  function crc32(bytes) {
    var c = 0xFFFFFFFF;
    for (var i = 0; i < bytes.length; i++) c = CRC[(c ^ bytes[i]) & 0xFF] ^ (c >>> 8);
    return (c ^ 0xFFFFFFFF) >>> 0;
  }

  function makeZip(files) {
    var enc = new TextEncoder();
    var entries = files.map(function (f) {
      var name = enc.encode(f.name);
      var data = enc.encode(f.data);
      return { name: name, data: data, crc: crc32(data) };
    });

    var local = [];
    var central = [];
    var offset = 0;

    entries.forEach(function (e) {
      var lh = new Uint8Array(30 + e.name.length);
      var lv = new DataView(lh.buffer);
      lv.setUint32(0, 0x04034b50, true);
      lv.setUint16(4, 20, true);
      lv.setUint16(6, 0x0800, true);
      lv.setUint16(8, 0, true);
      lv.setUint16(10, 0, true);
      lv.setUint16(12, 0x21, true);
      lv.setUint32(14, e.crc, true);
      lv.setUint32(18, e.data.length, true);
      lv.setUint32(22, e.data.length, true);
      lv.setUint16(26, e.name.length, true);
      lv.setUint16(28, 0, true);
      lh.set(e.name, 30);
      local.push(lh, e.data);

      var ch = new Uint8Array(46 + e.name.length);
      var cv = new DataView(ch.buffer);
      cv.setUint32(0, 0x02014b50, true);
      cv.setUint16(4, 20, true);
      cv.setUint16(6, 20, true);
      cv.setUint16(8, 0x0800, true);
      cv.setUint16(10, 0, true);
      cv.setUint16(12, 0, true);
      cv.setUint16(14, 0x21, true);
      cv.setUint32(16, e.crc, true);
      cv.setUint32(20, e.data.length, true);
      cv.setUint32(24, e.data.length, true);
      cv.setUint16(28, e.name.length, true);
      cv.setUint16(30, 0, true);
      cv.setUint16(32, 0, true);
      cv.setUint16(34, 0, true);
      cv.setUint16(36, 0, true);
      cv.setUint32(38, 0, true);
      cv.setUint32(42, offset, true);
      ch.set(e.name, 46);
      central.push(ch);

      offset += lh.length + e.data.length;
    });

    var cdSize = central.reduce(function (a, b) { return a + b.length; }, 0);
    var eocd = new Uint8Array(22);
    var ev = new DataView(eocd.buffer);
    ev.setUint32(0, 0x06054b50, true);
    ev.setUint16(4, 0, true);
    ev.setUint16(6, 0, true);
    ev.setUint16(8, entries.length, true);
    ev.setUint16(10, entries.length, true);
    ev.setUint32(12, cdSize, true);
    ev.setUint32(16, offset, true);
    ev.setUint16(20, 0, true);

    var total = offset + cdSize + eocd.length;
    var out = new Uint8Array(total);
    var p = 0;
    local.forEach(function (b) { out.set(b, p); p += b.length; });
    central.forEach(function (b) { out.set(b, p); p += b.length; });
    out.set(eocd, p);
    return new Blob([out], { type: 'application/zip' });
  }

  function buildBundle() {
    var chans = exportChannels();
    var can = S.ctx.canonical;
    var base = '卓蔚发布包_' + (S.ctx.key === 'B' ? '夜间陪护访谈' : '引进进展') + '_' +
      can.publish_date.replace(/-/g, '');
    var files = [];

    files.push({
      name: base + '/00_官网标准文章样板/article.md',
      data: '# ' + S.drafts.website.title + '\n\n> ' + (S.drafts.website.summary || '') +
        '\n\n' + plainText('website')
    });
    files.push({
      name: base + '/00_官网标准文章样板/article.html',
      data: compileXiumi('website')
    });

    if (chans.indexOf('wechat') > -1) {
      files.push({
        name: base + '/01_微信公众号/wechat_xiumi_ready.html',
        data: compileXiumi('wechat')
      });
      files.push({
        name: base + '/01_微信公众号/meta_封面与摘要.txt',
        data: '标题：' + S.drafts.wechat.title + '\n摘要：' + (S.drafts.wechat.summary || '') +
          '\n发布日期：' + can.publish_date + '\n阅读原文：https://dravet.cn/\n'
      });
    }
    if (chans.indexOf('xiaohongshu') > -1) {
      files.push({
        name: base + '/02_小红书/xhs_note.txt',
        data: '备选标题：\n' + [S.drafts.xiaohongshu.title]
          .concat(S.drafts.xiaohongshu.alternative_titles || [])
          .map(function (t, i) { return '  ' + String.fromCharCode(65 + i) + '. ' + t; }).join('\n') +
          '\n\n封面压字建议：' + (S.drafts.xiaohongshu.cover_text_suggestion || '（无）') +
          '\n\n' + plainText('xiaohongshu')
      });
    }

    var cn = chans.filter(function (c) { return ['weibo', 'douyin'].indexOf(c) > -1; });
    cn.forEach(function (c) {
      files.push({
        name: base + '/03_其他中文渠道/' + c + '.txt',
        data: plainText(c)
      });
    });

    var en = chans.filter(function (c) { return OVERSEAS.indexOf(c) > -1; });
    en.forEach(function (c) {
      files.push({
        name: base + '/04_海外英文渠道/' + c + '.txt',
        data: plainText(c)
      });
    });
    if (!en.length) {
      files.push({
        name: base + '/04_海外英文渠道/未获海外授权说明.txt',
        data: '本次未获得海外传播授权，X / Instagram / TikTok 渠道未生成内容。\n'
      });
    }

    var imgNote = (S.ctx.images || []).map(function (im) {
      return '  - ' + im.filename;
    }).join('\n');

    files.push({
      name: base + '/99_合规审核与操作清单.txt',
      data: [
        '卓蔚宝贝 · 合规审核与操作清单',
        '生成时间：' + new Date().toLocaleString('zh-CN'),
        '素材来源：' + (S.ctx.project.source_filename || S.ctx.project.name),
        '',
        '一、人工拍板记录',
        '  医疗表述核对：已人工确认',
        '  隐私脱敏：' + ((S.ctx.privacy || []).length ? '已人工确认' : '本篇无待脱敏项'),
        '  海外英文授权：' + (S.overseas ? '已授权' : '未授权（英文渠道不导出）'),
        '',
        '二、包含配图清单',
        imgNote || '  （无图片）',
        '',
        '三、各平台发布方式',
        chans.map(function (c) {
          var sp = specOf(c);
          return '  - ' + (sp.name || CH_LABEL[c]) + '：' + (sp.publish_mode || '人工发布');
        }).join('\n'),
        '',
        '四、发布提醒',
        '  工作台只生成发布包，不会自动发帖。请由工作人员在各平台手动发出后，',
        '  回到工作台登记发布状态。',
        ''
      ].join('\n')
    });

    return { base: base, files: files, channels: chans, removed: [] };
  }

  function doExport() {
    if (openCount() > 0) return;

    if (API && S.liveProjectId) {
      var btn = $('exportBtn');
      btn.disabled = true;
      btn.textContent = '打包中…';
      flushPendingDraftSyncs()
        .then(function () {
          return apiJson('POST', '/api/projects/' + S.liveProjectId + '/export', {
            theme_id: (S.ctx.project && S.ctx.project.preferred_xiumi_theme) || 'zhuowei_warm'
          });
        })
        .then(function (res) {
          var a = document.createElement('a');
          a.href = (API || '') + (res.download_url || ('/api/projects/' + S.liveProjectId + '/export/download'));
          a.download = res.zip_filename || (S.liveProjectId + '_bundle.zip');
          document.body.appendChild(a);
          a.click();
          a.remove();

          S.exported = true;
          (res.exported_channels || []).forEach(function (c) { S.ledger[c] = 'EXPORTED'; });
          $('exportTitle').textContent = '发布包已生成 · ' + (res.exported_channels || []).length + ' 个平台';
          $('exportTree').textContent = (res.files || []).join('\n');
          $('exportResult').hidden = false;
          $('ledger').hidden = false;
          renderLedger();
          renderRail();
          toast('后端已打包并下载真实发布包（含合规配图）', false);
        })
        .catch(function (err) {
          btn.disabled = false;
          btn.textContent = '导出发布包';
          toast('导出失败：' + (err.message || '请检查后端服务'), false);
        });
      return;
    }

    var b = buildBundle();
    var blob = makeZip(b.files);
    var url = URL.createObjectURL(blob);
    var a = document.createElement('a');
    a.href = url;
    a.download = b.base + '.zip';
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 4000);

    S.exported = true;
    b.channels.forEach(function (c) { S.ledger[c] = 'EXPORTED'; });

    $('exportTitle').textContent = '发布包已生成 · ' + b.channels.length + ' 个平台';
    $('exportTree').textContent = b.files.map(function (f) {
      return f.name.replace(b.base + '/', '');
    }).join('\n');
    $('exportResult').hidden = false;
    $('ledger').hidden = false;
    renderLedger();
    renderRail();
    toast('发布包已下载，状态登记已展开', false);
  }

  function renderLedger() {
    var s = '';
    exportChannels().forEach(function (c) {
      var sp = specOf(c);
      s += '<div class="ledger-row"><span class="ledger-name">' +
        h(sp.name || CH_LABEL[c]) + '</span>';
      s += '<select class="ledger-select" data-ledger="' + h(c) + '" aria-label="' +
        h(sp.name || CH_LABEL[c]) + ' 发布状态">';
      ['EXPORTED', 'PUBLISHED', 'FAILED', 'PENDING_REVIEW', 'DRAFT'].forEach(function (st) {
        s += '<option value="' + st + '"' + (S.ledger[c] === st ? ' selected' : '') + '>' +
          STATUS_LABEL[st] + '</option>';
      });
      s += '</select></div>';
    });
    $('ledgerRows').innerHTML = s;
  }

  /* ============================================================
     流程控制
     ============================================================ */
  var STAGES = ['解析文档结构', '提纯正文与纠错', '图文语义配位', '生成 8 端草稿', '合规扫描与打标'];

  function applyCtxToState(ctx, liveProjectId) {
    S.liveProjectId = liveProjectId || null;
    S.ctx = ctx;
    S.resolved = {};
    S.overseas = !!(ctx.project && ctx.project.overseas_authorized);
    S.edited = {};
    S.exported = false;
    S.trace = null;
    S.insertIdx = null;
    S.drafts = clone(ctx.drafts || {});
    S.ledger = clone(ctx.ledger || {});
    S.channel = 'wechat';
    S.wxTheme = (ctx.project && ctx.project.preferred_xiumi_theme) || 'zhuowei_warm';
    S.wxPreview = false;
    S.dyAudioUrl = '';

    $('exportResult').hidden = true;
    $('ledger').hidden = true;
  }

  function setProgress(pct, text, done) {
    $('drop').hidden = true;
    $('result').hidden = false;
    $('swapBtn').hidden = false;
    $('runlog').hidden = false;
    $('runlog').setAttribute('data-done', done ? 'true' : 'false');
    $('runlogText').textContent = text;
    $('runlogFill').style.width = pct + '%';
    $('runlogPct').textContent = pct + '%';
  }

  function loadSample(key, animate) {
    S.sample = key;
    if (animate) {
      Promise.resolve(apiProbePromise).then(function () {
        if (API) {
          $('sheet').innerHTML = '';
          $('channels').innerHTML = '';
          setProgress(25, '正在后端运行真实样本管线（解析 → 提纯 → 配图 → 8端草稿）', false);
          apiJson('POST', '/api/projects/from-fixture', { sample: key })
            .then(function (data) {
              var ctx = buildCtxFromBackend(data, key);
              applyCtxToState(ctx, data.project.project_id);
              showResult();
            })
            .catch(function (err) {
              toast('实时样本调用失败，已切换离线快照：' + (err.message || ''), false);
              applyCtxToState(buildCtx(key), null);
              runPipeline();
            });
          return;
        }
        applyCtxToState(buildCtx(key), null);
        runPipeline();
      });
      return;
    }

    applyCtxToState(buildCtx(key), null);
    showResult();
  }

  function runPipeline() {
    $('drop').hidden = true;
    $('result').hidden = false;
    $('swapBtn').hidden = false;
    $('sheet').innerHTML = '';
    $('channels').innerHTML = '';
    $('runlog').hidden = false;
    $('runlog').setAttribute('data-done', 'false');

    var i = 0;
    function tick() {
      if (i >= STAGES.length) {
        $('runlogText').textContent = '完成 · 8 个平台草稿已就绪，右侧是待你拍板的事';
        $('runlog').setAttribute('data-done', 'true');
        showResult();
        return;
      }
      $('runlogText').textContent = STAGES[i] + '…';
      $('runlogFill').style.width = Math.round(((i + 1) / STAGES.length) * 100) + '%';
      $('runlogPct').textContent = Math.round(((i + 1) / STAGES.length) * 100) + '%';
      i++;
      setTimeout(tick, 260);
    }
    tick();
  }

  function showResult() {
    $('drop').hidden = true;
    $('result').hidden = false;
    $('swapBtn').hidden = false;
    $('runlog').hidden = false;
    $('runlog').setAttribute('data-done', 'true');
    $('runlogText').textContent = '完成 · 机器已处理完，右侧是待你拍板的事';
    $('runlogFill').style.width = '100%';
    $('runlogPct').textContent = '100%';
    renderChannels();
    renderSheet();
    renderRail();
  }

  /* 回到投入区：换素材 */
  function backToDrop() {
    S.stage = 'drop';
    S.trace = null;
    S.insertIdx = null;
    hideFmtbar();
    $('result').hidden = true;
    $('swapBtn').hidden = true;
    $('drop').hidden = false;
    renderRail();
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  /* ============================================================
     Toast
     ============================================================ */
  var toastTimer = null;
  function toast(msg, withAction, actionLabel, actionFn) {
    var t = $('toast');
    $('toastText').textContent = msg;
    var act = $('toastAction');
    if (withAction) {
      act.hidden = false;
      act.textContent = actionLabel || '撤销';
      act.onclick = function () { actionFn && actionFn(); t.setAttribute('data-show', 'false'); };
    } else {
      act.hidden = true;
      act.onclick = null;
    }
    t.setAttribute('data-show', 'true');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { t.setAttribute('data-show', 'false'); }, 3600);
  }

  /* ============================================================
     事件绑定
     ============================================================ */
  function bind() {
    /* 样本：属于"投入"动作，放在投入区 */
    document.querySelectorAll('.sample-card').forEach(function (b) {
      b.addEventListener('click', function () {
        S.stage = 'result';
        loadSample(b.dataset.sample, true);
      });
    });

    $('swapBtn').addEventListener('click', backToDrop);
    $('pickBtn').addEventListener('click', function () { $('fileInput').click(); });

    $('fileInput').addEventListener('change', function (e) {
      var f = e.target.files && e.target.files[0];
      if (!f) return;
      handleFile(f);
      e.target.value = '';
    });

    var drop = $('drop');
    ['dragenter', 'dragover'].forEach(function (ev) {
      drop.addEventListener(ev, function (e) {
        e.preventDefault();
        drop.setAttribute('data-over', 'true');
      });
    });
    ['dragleave', 'drop'].forEach(function (ev) {
      drop.addEventListener(ev, function (e) {
        e.preventDefault();
        drop.setAttribute('data-over', 'false');
      });
    });
    drop.addEventListener('drop', function (e) {
      var f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
      if (f) handleFile(f);
    });

    /* 渠道切换（含海外折叠开关 & 微博/抖音按需生成） */
    $('channels').addEventListener('click', function (e) {
      if (e.target.closest('#toggleOverseasTabs')) {
        S.showOverseasTabs = !S.showOverseasTabs;
        renderChannels();
        return;
      }
      var c = e.target.closest('[data-ch]');
      if (!c) return;
      var ch = c.dataset.ch;
      if (isLocked(ch)) {
        toast('海外渠道未解锁：先在右侧确认授权', false);
        S.resolved.open_overseas = true;
        renderRail();
        return;
      }
      S.channel = ch;
      S.trace = null;
      S.insertIdx = null;
      S.wxPreview = false;
      hideFmtbar();
      renderChannels();
      if (!S.drafts[ch] && API && S.liveProjectId) {
        S.loadingChannel = ch;
        renderSheet();
        apiJson('POST', '/api/projects/' + S.liveProjectId + '/drafts', { channels: [ch] })
          .then(function (res) {
            var item = res && res.drafts && res.drafts[ch];
            if (item) S.drafts[ch] = clone(item.payload || item);
            S.loadingChannel = null;
            if (S.channel === ch) renderSheet();
          })
          .catch(function (err) {
            S.loadingChannel = null;
            renderSheet();
            toast('按需生成失败：' + (err.message || ''), false);
          });
        return;
      }
      renderSheet();
    });

    function insertImageBlockAt(pos, imageObj, captionText) {
      var d = S.drafts[S.channel];
      if (!d || !Array.isArray(d.blocks)) return;
      d.blocks.splice(pos, 0, {
        block_type: 'image',
        text: '',
        image_id: imageObj.image_id,
        caption: captionText != null ? captionText : (imageObj.micro_label || imageObj.visual_summary || ''),
        table_id: '',
        source_paragraph_ids: []
      });
      S.insertIdx = null;
      S.edited[S.channel] = true;
      renderSheet();
      renderRail();
      scheduleDraftSync(S.channel);
    }

    $('inlineImgFile').addEventListener('change', function (e) {
      var f = e.target.files && e.target.files[0];
      e.target.value = '';
      if (!f) return;
      var pos = S.pendingInsertPos || 0;
      var rd = new FileReader();
      rd.onload = function () {
        var dataUrl = String(rd.result || '');
        if (!dataUrl) return;
        if (API && S.liveProjectId) {
          toast('正在上传图片…', false);
          apiJson('POST', '/api/projects/' + S.liveProjectId + '/images', {
            filename: f.name,
            base64: dataUrl,
            caption: ''
          }).then(function (res) {
            var im = clone(res.image);
            im.local_src = (API || '') + (res.url || ('/api/projects/' + S.liveProjectId + '/images/' + im.image_id + '/file'));
            S.ctx.images = S.ctx.images || [];
            S.ctx.images.push(im);
            insertImageBlockAt(pos, im, '');
            toast('已上传并插入图片，可直接点击图注编辑', false);
          }).catch(function (err) {
            toast('图片上传失败：' + (err.message || '请重试'), false);
          });
        } else {
          var localId = 'img_local_' + Date.now();
          var localImg = {
            image_id: localId,
            filename: f.name,
            local_src: dataUrl,
            scene_type: 'general',
            visual_summary: f.name.replace(/\.[^.]+$/, ''),
            micro_label: '',
            approval_status: 'APPROVED',
            has_clear_face: false
          };
          S.ctx.images = S.ctx.images || [];
          S.ctx.images.push(localImg);
          insertImageBlockAt(pos, localImg, '');
          toast('已插入本地图片（离线演示）', false);
        }
      };
      rd.readAsDataURL(f);
    });

    /* 草稿纸内交互 */
    $('sheet').addEventListener('click', function (e) {
      var insBtn = e.target.closest('[data-insert-img]');
      if (insBtn) {
        var p = Number(insBtn.dataset.insertImg);
        S.insertIdx = (S.insertIdx === p) ? null : p;
        renderSheet();
        return;
      }
      if (e.target.closest('[data-close-picker]')) {
        S.insertIdx = null;
        renderSheet();
        return;
      }
      var upBtn = e.target.closest('[data-upload-local]');
      if (upBtn) {
        S.pendingInsertPos = Number(upBtn.dataset.uploadLocal);
        $('inlineImgFile').click();
        return;
      }
      var pickBtn = e.target.closest('[data-pick-img]');
      if (pickBtn) {
        var imObj = imgById(pickBtn.dataset.pickImg);
        var posIdx = Number(pickBtn.dataset.pos || 0);
        if (imObj) {
          insertImageBlockAt(posIdx, imObj, imObj.micro_label || imObj.visual_summary || '');
          toast('已在当前位置插入图片', false);
        }
        return;
      }
      var mvBtn = e.target.closest('[data-img-move]');
      if (mvBtn) {
        var bi = Number(mvBtn.dataset.bi);
        var dir = mvBtn.dataset.imgMove;
        var blks = S.drafts[S.channel].blocks || [];
        var targetIdx = dir === 'up' ? bi - 1 : bi + 1;
        if (targetIdx >= 0 && targetIdx < blks.length) {
          var tmp = blks[bi];
          blks[bi] = blks[targetIdx];
          blks[targetIdx] = tmp;
          S.edited[S.channel] = true;
          renderSheet();
          scheduleDraftSync(S.channel);
        }
        return;
      }
      var delBtn = e.target.closest('[data-img-del]');
      if (delBtn) {
        var dbi = Number(delBtn.dataset.imgDel);
        var dblks = S.drafts[S.channel].blocks || [];
        if (dbi >= 0 && dbi < dblks.length) {
          dblks.splice(dbi, 1);
          S.edited[S.channel] = true;
          renderSheet();
          scheduleDraftSync(S.channel);
          toast('已从正文移除该配图', false);
        }
        return;
      }
      var alt = e.target.closest('[data-alt]');
      if (alt) {
        var i = Number(alt.dataset.alt);
        var d = S.drafts[S.channel];
        var t = d.alternative_titles[i];
        if (t) { d.title = t; S.edited[S.channel] = true; scheduleDraftSync(S.channel); renderSheet(); }
        return;
      }
      var fixBtn = e.target.closest('[data-health-fix]');
      if (fixBtn) {
        var hits = scanDraftHealth(S.channel);
        var hit = hits[Number(fixBtn.dataset.healthFix)];
        if (!hit || hit.readonly) {
          toast('请直接在正文中确认并手动脱敏该号码/信息', false);
          return;
        }
        var curDraft = S.drafts[S.channel];
        if (hit.targetType === 'title') {
          curDraft.title = (curDraft.title || '').split(hit.word).join(hit.replace);
        } else if (curDraft.blocks && curDraft.blocks[hit.bi]) {
          var blk = curDraft.blocks[hit.bi];
          blk.text = (blk.text || '').split(hit.word).join(hit.replace);
          if (blk.html) blk.html = blk.html.split(hit.word).join(hit.replace);
        }
        S.edited[S.channel] = true;
        renderSheet();
        scheduleDraftSync(S.channel);
        toast(hit.replace ? ('已将「' + hit.word + '」替换为「' + hit.replace + '」') : ('已移除「' + hit.word + '」'), false);
        return;
      }
      var wxThemeBtn = e.target.closest('[data-wx-theme]');
      if (wxThemeBtn) {
        S.wxTheme = wxThemeBtn.dataset.wxTheme;
        if (S.ctx && S.ctx.project) S.ctx.project.preferred_xiumi_theme = S.wxTheme;
        renderSheet();
        return;
      }
      var wxModeBtn = e.target.closest('[data-wx-mode]');
      if (wxModeBtn) {
        S.wxPreview = wxModeBtn.dataset.wxMode === 'preview';
        renderSheet();
        return;
      }
      if (e.target.closest('#genDouyinVoice')) {
        var sel = $('dyVoiceSel');
        if (sel) S.dyVoice = sel.value;
        var vBtn = $('genDouyinVoice');
        vBtn.disabled = true;
        vBtn.textContent = '配音合成中…';
        flushPendingDraftSyncs()
          .then(function () {
            return apiJson('POST', '/api/projects/' + S.liveProjectId + '/douyin/voiceover', {
              voice: S.dyVoice
            });
          })
          .then(function (res) {
            S.dyAudioUrl = (API || '') + res.audio_url + '&t=' + Date.now();
            renderSheet();
            toast('Edge-TTS 口播生成完成（' + res.text_chars + ' 字）', false);
          })
          .catch(function (err) {
            vBtn.disabled = false;
            vBtn.textContent = '生成配音试听';
            toast('口播合成失败：' + (err.message || ''), false);
          });
        return;
      }
      if (e.target.closest('#pushWechatDraft')) {
        var pBtn = $('pushWechatDraft');
        pBtn.disabled = true;
        pBtn.textContent = '推送中…';
        flushPendingDraftSyncs()
          .then(function () {
            return apiJson('POST', '/api/projects/' + S.liveProjectId + '/wechat/push-draft', {
              theme_id: S.wxTheme
            });
          })
          .then(function (res) {
            pBtn.disabled = false;
            pBtn.textContent = '推送到公众号草稿箱';
            toast('已推送到公众号草稿箱（上传图片 ' + (res.uploaded_images || 0) + ' 张）', false);
          })
          .catch(function (err) {
            pBtn.disabled = false;
            pBtn.textContent = '推送到公众号草稿箱';
            toast('推送失败：' + (err.message || ''), false);
          });
        return;
      }
      if (e.target.closest('#copyXiumiSlots')) {
        copyRich(compileXiumi(S.channel, false), plainText(S.channel), '已复制（含编号插图占位符），可粘贴至秀米拖图替换');
        return;
      }
      if (e.target.closest('#copyXiumi')) {
        if (S.channel === 'wechat' && API && S.liveProjectId) {
          toast('正在打包模板与内嵌图片…', false);
          flushPendingDraftSyncs()
            .then(function () {
              return apiJson(
                'GET',
                '/api/projects/' + S.liveProjectId + '/xiumi?theme=' + encodeURIComponent(S.wxTheme) + '&image_mode=data_uri'
              );
            })
            .then(function (res) {
              var nImg = (res.stats && res.stats.images_embedded) || 0;
              copyRich(
                res.rich_html,
                plainText('wechat'),
                nImg > 0
                  ? ('已带图复制（含 ' + nImg + ' 张图片），可直接 Ctrl+V 粘贴到公众号/秀米')
                  : '已复制当前模板排版，可直接粘贴到公众号/秀米'
              );
            })
            .catch(function () {
              copyRich(compileXiumi('wechat', true), plainText('wechat'), '已复制排版富文本');
            });
          return;
        }
        copyRich(compileXiumi(S.channel, true), plainText(S.channel), '已复制排版富文本');
        return;
      }
      if (e.target.closest('#copyText')) {
        copyRich('<pre>' + h(plainText(S.channel)) + '</pre>', plainText(S.channel), '已复制纯文本');
        return;
      }
      if (e.target.closest('#revert')) {
        S.drafts[S.channel] = clone(S.ctx.drafts[S.channel]);
        S.edited[S.channel] = false;
        S.trace = null;
        S.insertIdx = null;
        scheduleDraftSync(S.channel);
        renderSheet();
        toast('已还原为机器初稿', false);
        return;
      }
      var src = e.target.closest('[data-src]');
      if (src) { showTrace(src.dataset.src, src); return; }
    });

    /* 编辑：输入写回 + Markdown 习惯 */
    $('sheet').addEventListener('input', function (e) {
      var el = e.target;
      if (!el.getAttribute || !el.getAttribute('data-edit')) return;

      if (el.getAttribute('data-edit') === 'title') {
        S.drafts[S.channel].title = el.textContent.trim();
        S.edited[S.channel] = true;
        refreshRevert();
        scheduleDraftSync(S.channel);
        return;
      }

      if (el.getAttribute('data-edit') === 'caption') {
        var cbi = Number(el.getAttribute('data-bi'));
        var cb = (S.drafts[S.channel].blocks || [])[cbi];
        if (cb) {
          cb.caption = el.textContent.trim();
          S.edited[S.channel] = true;
          refreshRevert();
          scheduleDraftSync(S.channel);
        }
        return;
      }

      if (autoBlock(el)) return;
      autoInline(el);
      syncBlock(el);
    });

    $('sheet').addEventListener('keydown', function (e) {
      var el = e.target;
      if (!el.getAttribute || !el.getAttribute('data-edit')) return;

      var mod = e.ctrlKey || e.metaKey;
      var k = (e.key || '').toLowerCase();
      if (mod && (k === 'b' || k === 'i' || k === 'u')) {
        e.preventDefault();
        exec(k === 'b' ? 'bold' : k === 'i' ? 'italic' : 'underline');
        if (el.getAttribute('data-edit') === 'block') syncBlock(el);
        return;
      }

      if (el.getAttribute('data-edit') !== 'block') return;

      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        splitBlock(el);
        return;
      }

      if (e.key === 'Backspace') {
        var sel = window.getSelection();
        if (sel && sel.isCollapsed && sel.anchorNode) {
          var atStart = false;
          try {
            var r = document.createRange();
            r.selectNodeContents(el);
            r.collapse(true);
            var cur = sel.getRangeAt(0);
            atStart = r.compareBoundaryPoints(Range.START_TO_START, cur) >= 0;
          } catch (err) { atStart = false; }
          if (atStart) {
            e.preventDefault();
            mergeBack(el);
          }
        }
      }
    });

    /* 粘贴：只收纯文本，不带外部样式与链接 */
    $('sheet').addEventListener('paste', function (e) {
      var el = e.target;
      if (!el.getAttribute || !el.getAttribute('data-edit')) return;
      e.preventDefault();
      var txt = (e.clipboardData || window.clipboardData).getData('text/plain');
      document.execCommand('insertText', false, txt);
      if (el.getAttribute('data-edit') === 'block') syncBlock(el);
      else {
        S.drafts[S.channel].title = el.textContent.trim();
        S.edited[S.channel] = true;
        scheduleDraftSync(S.channel);
      }
    });

    /* 浮动工具栏：mousedown 保住选区 */
    $('fmtbar').addEventListener('mousedown', function (e) {
      var btn = e.target.closest('button');
      if (!btn) return;
      e.preventDefault();
      var el = currentBlockEl();
      if (!el) return;

      if (btn.dataset.cmd) {
        exec(btn.dataset.cmd);
        if (el.getAttribute('data-edit') === 'block') syncBlock(el);
        else {
          S.drafts[S.channel].title = el.textContent.trim();
          S.edited[S.channel] = true;
          scheduleDraftSync(S.channel);
        }
        updateFmtbar();
        return;
      }
      if (btn.dataset.block) setBlockKind(el, btn.dataset.block);
    });

    document.addEventListener('selectionchange', function () {
      if (S.stage !== 'result') return;
      if (!$('sheet').contains(document.activeElement)) { hideFmtbar(); return; }
      updateFmtbar();
    });
    window.addEventListener('scroll', hideFmtbar, { passive: true });
    window.addEventListener('resize', hideFmtbar);

    /* 右轨交互 */
    $('decisions').addEventListener('click', function (e) {
      var tg = e.target.closest('[data-toggle]');
      if (tg) {
        var id = tg.dataset.toggle;
        S.resolved['open_' + id] = !S.resolved['open_' + id];
        renderRail();
        return;
      }
      if (e.target.closest('[data-patch-disclaimer]')) {
        var n = missingDisclaimer().length;
        patchDisclaimers();
        renderRail();
        renderChannels();
        renderSheet();
        toast('已为 ' + n + ' 个平台补上标准免责声明', false);
        return;
      }
      var rs = e.target.closest('[data-resolve]');
      if (rs) {
        var rid = rs.dataset.resolve;
        S.resolved[rid] = true;
        S.resolved['open_' + rid] = false;
        renderRail();
        renderChannels();
        renderSheet();
        if (openCount() === 0) toast('全部拍板完成，可以导出了', false);
        return;
      }
      var sw = e.target.closest('#ovsSwitch');
      if (sw) {
        S.overseas = !S.overseas;
        if (API && S.liveProjectId) {
          apiJson('PUT', '/api/projects/' + S.liveProjectId + '/settings', {
            overseas_authorized: S.overseas
          }).catch(function () {});
        }
        renderRail();
        renderChannels();
        renderSheet();
        return;
      }
    });

    /* 机器已做：折叠 */
    $('doneToggle').addEventListener('click', function () {
      var open = !$('doneList').hidden;
      $('doneList').hidden = open;
      $('doneToggle').setAttribute('aria-expanded', open ? 'false' : 'true');
      $('doneChev').textContent = open ? '＋' : '－';
    });

    $('exportBtn').addEventListener('click', doExport);

    $('ledgerRows').addEventListener('change', function (e) {
      var sel = e.target.closest('[data-ledger]');
      if (!sel) return;
      var ch = sel.dataset.ledger;
      var st = sel.value;
      S.ledger[ch] = st;
      if (API && S.liveProjectId) {
        apiJson('PUT', '/api/projects/' + S.liveProjectId + '/ledger/' + ch, {
          status: st,
          notes: '工作台手动登记'
        }).catch(function () {});
      }
      toast(CH_LABEL[ch] + ' 已登记为「' + STATUS_LABEL[st] + '」', false);
    });

    /* 在投入页直接粘贴纯文本触发处理 */
    document.addEventListener('paste', function (e) {
      if (S.stage !== 'drop') return;
      if (e.target && (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA' || e.target.isContentEditable)) return;
      var txt = (e.clipboardData || window.clipboardData).getData('text/plain');
      if (!txt || txt.trim().length < 20) return;
      e.preventDefault();
      Promise.resolve(apiProbePromise).then(function () {
        if (API) {
          runLiveIngestionPipeline({ name: '剪贴板粘贴文稿', rawTitle: '', rawText: txt.trim() });
        } else {
          toast('已读取粘贴文本（' + txt.trim().length + ' 字）。离线快照不含大模型，已载入内置样本演示。', false);
          S.stage = 'result';
          loadSample(S.sample, true);
        }
      });
    });
  }

  function runLiveIngestionPipeline(opts) {
    S.stage = 'result';
    $('sheet').innerHTML = '';
    $('channels').innerHTML = '';
    setProgress(15, '正在创建工作台项目', false);

    var projectId = null;
    apiJson('POST', '/api/projects', { name: opts.name || '新投入素材' })
      .then(function (created) {
        projectId = created.project.project_id;
        setProgress(40, '正在解析文档结构与内嵌图片', false);
        var payload = { raw_title: opts.rawTitle || '' };
        if (opts.docxBase64) {
          payload.docx_base64 = opts.docxBase64;
          payload.file_name = opts.fileName || 'uploaded.docx';
        } else {
          payload.raw_text = opts.rawText || '';
        }
        return apiJson('POST', '/api/projects/' + projectId + '/ingest', payload);
      })
      .then(function () {
        setProgress(65, '正在提纯母稿与图文双向配位', false);
        return apiJson('POST', '/api/projects/' + projectId + '/canonical', {});
      })
      .then(function () {
        setProgress(88, '正在优先生成官网、公众号与小红书草稿', false);
        return apiJson('POST', '/api/projects/' + projectId + '/drafts', {});
      })
      .then(function () {
        return apiJson('GET', '/api/projects/' + projectId);
      })
      .then(function (bundle) {
        var ctx = buildCtxFromBackend(bundle, 'LIVE');
        applyCtxToState(ctx, projectId);
        showResult();
        toast('后端解析完成：' + (ctx.images.length ? ('提取配图 ' + ctx.images.length + ' 张，') : '') + 'P0 核心 3 端草稿已就绪', false);
      })
      .catch(function (err) {
        toast('后端处理失败：' + (err.message || '未知错误'), false);
        backToDrop();
      });
  }

  /* 文件投入：实时后端走真实上传解析，离线模式保留诚实快照兜底 */
  function handleFile(f) {
    var ext = (f.name.split('.').pop() || '').toLowerCase();
    Promise.resolve(apiProbePromise).then(function () {
      if (API) {
        var rdLive = new FileReader();
        rdLive.onload = function () {
          if (ext === 'docx') {
            runLiveIngestionPipeline({
              name: f.name.replace(/\.docx$/i, ''),
              fileName: f.name,
              docxBase64: String(rdLive.result || '')
            });
          } else {
            var txt = String(rdLive.result || '');
            if (txt.trim().length < 20) {
              toast('内容太短，至少需要一段完整文字', false);
              return;
            }
            runLiveIngestionPipeline({
              name: f.name.replace(/\.[^.]+$/, ''),
              rawTitle: f.name.replace(/\.[^.]+$/, ''),
              rawText: txt
            });
          }
        };
        rdLive.onerror = function () { toast('读取文件失败，请重试', false); };
        if (ext === 'docx') rdLive.readAsDataURL(f);
        else rdLive.readAsText(f, 'utf-8');
        return;
      }

      if (ext === 'docx') {
        toast('离线快照模式无法解析新的 .docx。已载入内置真实样本；启动后端后可直接上传。', false);
        S.stage = 'result';
        loadSample(S.sample, true);
        return;
      }
      var rd = new FileReader();
      rd.onload = function () {
        var txt = String(rd.result || '');
        if (txt.trim().length < 40) {
          toast('内容太短，至少需要一段完整文字', false);
          return;
        }
        toast('已读取 ' + f.name + '（' + txt.length + ' 字）。离线快照不含大模型，' +
          '已载入内置真实样本演示完整流程。', false);
        S.stage = 'result';
        loadSample(S.sample, true);
      };
      rd.onerror = function () { toast('读取失败，请重试', false); };
      rd.readAsText(f, 'utf-8');
    });
  }

  /* ============================================================
     探测实时后端：成功则标注，未成功则诚实保持离线
     ============================================================ */
  var apiProbePromise = null;
  function probeApi() {
    var base = location.protocol.indexOf('http') === 0
      ? location.origin : 'http://127.0.0.1:8780';
    var ctl = typeof AbortController !== 'undefined' ? new AbortController() : null;
    var timer = setTimeout(function () { if (ctl) ctl.abort(); }, 4000);

    apiProbePromise = fetch(base + '/api/health', ctl ? { signal: ctl.signal } : undefined)
      .then(function (r) { return r.ok ? r.json() : Promise.reject(); })
      .then(function (j) {
        clearTimeout(timer);
        if (j && j.ok) {
          API = base;
          S.wxDraftConfigured = !!j.wechat_draft_configured;
          $('sourceTag').setAttribute('data-live', 'true');
          $('sourceLabel').textContent = '实时后端 · ' + (j.model || j.provider || 'online');
          fetch(base + '/api/themes').then(function (r) { return r.ok ? r.json() : null; }).then(function (td) {
            if (td && td.themes) S.liveThemes = td;
          }).catch(function () {});
        }
      })
      .catch(function () {
        clearTimeout(timer);
        API = null;
        $('sourceTag').setAttribute('data-live', 'false');
        $('sourceLabel').textContent = '离线快照';
      });
    return apiProbePromise;
  }

  /* ---------- 启动 ---------- */
  bind();
  probeApi();
  S.ctx = buildCtx('A');
  renderRail();
})();
