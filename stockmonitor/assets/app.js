/* 我的美股监控台 · 前端交互（原生 JS，无依赖）
   约定：所有来自数据的文字都用 textContent 写入；SVG 里只拼接数字和本脚本自己的常量。 */
(function () {
  'use strict';
  var doc = document, root = doc.documentElement;
  var $ = function (s, c) { return (c || doc).querySelector(s); };
  var $$ = function (s, c) { return Array.prototype.slice.call((c || doc).querySelectorAll(s)); };
  var DATA = {};
  try { DATA = JSON.parse($('#app-data').textContent); } catch (e) { DATA = {}; }
  root.classList.add('js');

  /* ---------- 本地存储（隐私模式下可能抛错，全部兜底） ---------- */
  var store = {
    get: function (k, d) { try { var v = localStorage.getItem(k); return v === null ? d : v; } catch (e) { return d; } },
    set: function (k, v) { try { localStorage.setItem(k, v); } catch (e) { /* 忽略 */ } }
  };

  function fmt(x, d) {
    if (x === null || x === undefined || isNaN(x)) return '—';
    return Number(x).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
  }
  function compact(x) {
    if (x === null || x === undefined) return '—';
    var n = Math.abs(x), u = [[1e9, 'B'], [1e6, 'M'], [1e3, 'K']];
    for (var i = 0; i < u.length; i++) if (n >= u[i][0]) return (x / u[i][0]).toFixed(1) + u[i][1];
    return String(Math.round(x));
  }
  function el(tag, cls, text) {
    var e = doc.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }

  /* ---------- 主题 / 涨跌配色 ---------- */
  var THEMES = ['auto', 'light', 'dark'], THEME_LABEL = { auto: '◐ 自动', light: '☀ 浅色', dark: '☾ 深色' };
  function applyTheme(t) {
    if (t === 'auto') root.removeAttribute('data-theme'); else root.setAttribute('data-theme', t);
    var b = $('#btn-theme'); if (b) b.textContent = THEME_LABEL[t];
  }
  var theme = store.get('sm.theme', 'auto'); if (THEMES.indexOf(theme) < 0) theme = 'auto';
  applyTheme(theme);
  var bt = $('#btn-theme');
  if (bt) bt.addEventListener('click', function () {
    theme = THEMES[(THEMES.indexOf(theme) + 1) % THEMES.length]; store.set('sm.theme', theme); applyTheme(theme);
    redrawAllCharts();
  });
  function applyPc(pc) {
    root.setAttribute('data-pc', pc);
    $$('.seg[data-role="pc"] button').forEach(function (b) { b.setAttribute('aria-pressed', String(b.dataset.pc === pc)); });
  }
  applyPc(root.getAttribute('data-pc') || 'us');
  $$('.seg[data-role="pc"] button').forEach(function (b) {
    b.addEventListener('click', function () { store.set('sm.pc', b.dataset.pc); applyPc(b.dataset.pc); });
  });

  /* ---------- 标签页 ---------- */
  var TABS = ['overview', 'watchlist', 'signals', 'learn', 'about'];
  function showTab(name, push) {
    if (TABS.indexOf(name) < 0) name = 'overview';
    TABS.forEach(function (t) { var s = $('#' + t); if (s) s.hidden = t !== name; });
    $$('.tabs a').forEach(function (a) { a.setAttribute('aria-selected', String(a.getAttribute('href') === '#' + name)); });
    if (push && location.hash !== '#' + name) history.replaceState(null, '', '#' + name);
    window.scrollTo(0, 0);
    redrawAllCharts();
  }
  $$('.tabs a').forEach(function (a) {
    a.addEventListener('click', function (e) { e.preventDefault(); showTab(a.getAttribute('href').slice(1), true); });
  });
  function goHash(h, push) {
    if (TABS.indexOf(h) >= 0) { showTab(h, push); return; }
    var target = h ? doc.getElementById(h) : null;
    if (target) {
      var sec = target.closest('section.tab'); if (sec) showTab(sec.id, false);
      target.scrollIntoView({ block: 'start' });
    } else showTab('overview', false);
  }
  window.addEventListener('hashchange', function () { goHash(location.hash.slice(1), false); });
  doc.addEventListener('click', function (e) {
    var g = e.target.closest('[data-go]'); if (!g) return;
    e.preventDefault(); showTab(g.dataset.go, true);
  });

  /* ---------- 美东开休市状态 ---------- */
  var HOL = new Set(DATA.holidays || []), EARLY = new Set(DATA.early || []);
  var ETF = new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York', year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', hourCycle: 'h23', weekday: 'short' });
  function marketState(now) {
    var o = {}; ETF.formatToParts(now).forEach(function (p) { o[p.type] = p.value; });
    var date = o.year + '-' + o.month + '-' + o.day, mins = (+o.hour) * 60 + (+o.minute);
    if (o.weekday === 'Sat' || o.weekday === 'Sun') return { cls: '', text: '休市（周末）' };
    if (HOL.has(date)) return { cls: '', text: '休市（节假日）' };
    var close = EARLY.has(date) ? 13 * 60 : 16 * 60;
    if (mins >= 9 * 60 + 30 && mins < close) {
      var left = close - mins;
      return { cls: 'open', text: '美股盘中 · 距收盘 ' + Math.floor(left / 60) + ' 小时 ' + (left % 60) + ' 分' };
    }
    if (mins >= 4 * 60 && mins < 9 * 60 + 30) return { cls: 'ext', text: '盘前交易时段' };
    if (mins >= close && mins < close + 4 * 60) return { cls: 'ext', text: '盘后交易时段' };
    return { cls: '', text: '美股已收盘' };
  }
  function tickStatus() {
    var p = $('#mkt-status'); if (!p) return;
    var s = marketState(new Date());
    p.className = 'pill ' + s.cls; $('span', p).textContent = s.text;
  }
  tickStatus(); setInterval(tickStatus, 30000);

  /* ---------- 时间本地化 ---------- */
  $$('[data-time]').forEach(function (e) {
    var d = new Date(e.dataset.time); if (isNaN(d)) return;
    e.textContent = d.toLocaleString(undefined, { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });
    e.title = d.toISOString();
  });

  /* ---------- 概念弹窗 ---------- */
  var dlgC = $('#dlg-concept');
  function openConcept(id) {
    var src = $('#concept-' + id); if (!src || !dlgC) return;
    var body = $('.dlg-body', dlgC); body.textContent = '';
    var copy = src.cloneNode(true); copy.removeAttribute('id'); copy.hidden = false;
    body.appendChild(copy);
    showDialog(dlgC);
  }
  doc.addEventListener('click', function (e) {
    var t = e.target.closest('[data-concept]'); if (t) { e.preventDefault(); openConcept(t.dataset.concept); }
  });
  function showDialog(d) { if (d.showModal) { if (!d.open) d.showModal(); } else d.setAttribute('open', ''); }
  $$('dialog').forEach(function (d) {
    d.addEventListener('click', function (e) { if (e.target === d) d.close(); });
    var x = $('.dlg-x', d); if (x) x.addEventListener('click', function () { d.close(); });
  });

  /* ---------- 板块周期切换 ---------- */
  $$('.periods').forEach(function (bar) {
    var target = $('.secbars', bar.parentNode);
    $$('button', bar).forEach(function (b) {
      b.addEventListener('click', function () {
        target.dataset.period = b.dataset.p;
        $$('button', bar).forEach(function (x) { x.setAttribute('aria-pressed', String(x === b)); });
      });
    });
  });

  /* ---------- 折线图悬停（恐惧贪婪历史等） ---------- */
  function initLineCharts() {
    $$('.lc').forEach(function (wrap) {
      if (wrap.dataset.ready) return; wrap.dataset.ready = '1';
      var svg = $('svg', wrap), tip = $('.tip', wrap), hit = $('.hit', wrap), xh = $('.xh', wrap), xd = $('.xd', wrap);
      var data; try { data = JSON.parse($('.lc-data', wrap).textContent); } catch (e) { return; }
      if (!svg || !hit) return;
      var n = data.x.length, idx = n - 1;
      function X(i) { return data.left + i * (data.right - data.left) / Math.max(n - 1, 1); }
      function Y(v) { return data.top + (data.bottom - data.top) - (v - data.ymin) / (data.ymax - data.ymin) * (data.bottom - data.top); }
      function show(i) {
        idx = Math.max(0, Math.min(n - 1, i));
        var v = data.y[idx]; if (v === null) return;
        var x = X(idx), y = Y(Math.max(data.ymin, Math.min(data.ymax, v)));
        xh.setAttribute('x1', x); xh.setAttribute('x2', x); xd.setAttribute('cx', x); xd.setAttribute('cy', y);
        xh.setAttribute('visibility', 'visible'); xd.setAttribute('visibility', 'visible');
        tip.hidden = false; tip.textContent = '';
        tip.appendChild(el('b', '', fmt(v, data.decimals) + (data.unit || '')));
        tip.appendChild(el('div', 't2', data.x[idx]));
        var vb = svg.viewBox.baseVal, r = svg.getBoundingClientRect();
        var half = tip.offsetWidth / 2;          // 提示框以数据点为中心，贴边时往里收，别伸出图外
        tip.style.left = Math.max(half + 2, Math.min(r.width - half - 2, x / vb.width * r.width)) + 'px';
        tip.style.top = (y / vb.height * r.height) + 'px';
      }
      function hide() { xh.setAttribute('visibility', 'hidden'); xd.setAttribute('visibility', 'hidden'); tip.hidden = true; }
      function at(e) {
        var vb = svg.viewBox.baseVal, r = svg.getBoundingClientRect();
        var vx = (e.clientX - r.left) * vb.width / r.width;
        show(Math.round((vx - data.left) / ((data.right - data.left) / Math.max(n - 1, 1))));
      }
      hit.addEventListener('pointermove', at); hit.addEventListener('pointerdown', at);
      hit.addEventListener('pointerleave', hide);
      svg.addEventListener('keydown', function (e) {
        if (e.key === 'ArrowLeft') { show(idx - 1); e.preventDefault(); }
        else if (e.key === 'ArrowRight') { show(idx + 1); e.preventDefault(); }
        else if (e.key === 'Escape') hide();
      });
      svg.addEventListener('blur', hide);
    });
  }
  initLineCharts();

  /* ---------- 自选股：筛选 / 排序 ---------- */
  var table = $('#wl-table');
  function applyWatchlist() {
    if (!table) return;
    var g = ($('#wl-groups .on') || {}).dataset ? $('#wl-groups .on').dataset.v : '';
    var q = (($('#wl-q') || {}).value || '').trim().toLowerCase();
    var key = ($('#wl-sort') || {}).value || 'default';
    var h = ($('#wl-h') || {}).value || 'swing';
    table.dataset.h = h;
    var rows = $$('tbody tr', table);
    rows.forEach(function (r) {
      var ok = (!g || r.dataset.group === g) && (!q || r.dataset.name.toLowerCase().indexOf(q) >= 0);
      r.hidden = !ok;
    });
    var tb = $('tbody', table);
    var sorted = rows.slice().sort(function (a, b) {
      if (key === 'default') return (+a.dataset.i) - (+b.dataset.i);
      var k = key === 'horizon' ? h : key;
      var av = parseFloat(a.dataset[k]), bv = parseFloat(b.dataset[k]);
      if (isNaN(av)) av = -1e9; if (isNaN(bv)) bv = -1e9;
      return key === 'rsi_low' ? av - bv : bv - av;
    });
    sorted.forEach(function (r) { tb.appendChild(r); });
    var cnt = $('#wl-count'); if (cnt) cnt.textContent = rows.filter(function (r) { return !r.hidden; }).length + ' / ' + rows.length;
  }
  $$('#wl-groups button').forEach(function (b) {
    b.addEventListener('click', function () {
      $$('#wl-groups button').forEach(function (x) { x.classList.toggle('on', x === b); x.setAttribute('aria-pressed', String(x === b)); });
      applyWatchlist();
    });
  });
  ['#wl-q', '#wl-sort', '#wl-h'].forEach(function (s) { var e = $(s); if (e) e.addEventListener('input', applyWatchlist); });
  applyWatchlist();

  /* ---------- 个股详情 ---------- */
  var dlgD = $('#dlg-detail'), charts = [];
  function openDetail(sid) {
    var tpl = $('#tpl-' + sid); if (!tpl || !dlgD) return;
    var body = $('.dlg-body', dlgD); body.textContent = '';
    charts = [];
    body.appendChild(tpl.content.cloneNode(true));
    $('.dlg-title', dlgD).textContent = tpl.dataset.title || sid;
    showDialog(dlgD);
    $$('.dtabs button', body).forEach(function (b) {
      b.addEventListener('click', function () {
        $$('.dtabs button', body).forEach(function (x) { x.setAttribute('aria-selected', String(x === b)); });
        $$('.pane', body).forEach(function (p) { p.hidden = p.dataset.pane !== b.dataset.pane; });
        if (b.dataset.pane === 'chart') redrawAllCharts();
      });
    });
    var host = $('.chart', body);
    if (host) {
      var json = $('#chart-' + sid);
      if (json) {
        try { charts.push(new PriceChart(host, JSON.parse(json.textContent), body)); } catch (e) { host.textContent = '图表数据有误。'; }
      }
    }
  }
  if (table) {
    table.addEventListener('click', function (e) {
      if (e.target.closest('a,button')) return;
      var tr = e.target.closest('tr[data-sym]'); if (tr && !tr.classList.contains('off')) openDetail(tr.dataset.sid);
    });
    table.addEventListener('keydown', function (e) {
      if (e.key !== 'Enter') return;
      var tr = e.target.closest('tr[data-sym]'); if (tr && !tr.classList.contains('off')) openDetail(tr.dataset.sid);
    });
  }
  doc.addEventListener('click', function (e) {
    var t = e.target.closest('[data-open]'); if (!t) return;
    e.preventDefault();
    var sid = t.dataset.open; if (dlgC && dlgC.open) dlgC.close();
    showTab('watchlist', true); openDetail(sid);
  });
  if (dlgD) dlgD.addEventListener('close', function () { charts.forEach(function (c) { c.destroy(); }); charts = []; });
  function redrawAllCharts() { charts.forEach(function (c) { c.draw(); }); }

  /* ---------- K 线图（价格 + 量 + RSI + MACD） ---------- */
  function PriceChart(host, d, scope) {
    var self = this;
    this.host = host; this.d = d; this.idx = null;
    this.st = { n: Math.min(126, d.c.length), ma20: true, ma50: true, ma200: true, bb: false };
    $$('.rg button', scope).forEach(function (b) {
      b.addEventListener('click', function () {
        self.st.n = Math.min(+b.dataset.n, d.c.length);
        $$('.rg button', scope).forEach(function (x) { x.setAttribute('aria-pressed', String(x === b)); });
        self.draw();
      });
    });
    $$('.lg', scope).forEach(function (b) {
      b.addEventListener('click', function () {
        var k = b.dataset.k; self.st[k] = !self.st[k]; b.setAttribute('aria-pressed', String(self.st[k])); self.draw();
      });
    });
    this.ro = null;
    if (window.ResizeObserver) {
      this.lastW = 0;
      this.ro = new ResizeObserver(function () { if (host.clientWidth !== self.lastW) self.draw(); });
      this.ro.observe(host);
    }
    this.draw();
  }
  PriceChart.prototype.destroy = function () { if (this.ro) this.ro.disconnect(); };
  PriceChart.prototype.draw = function () {
    var host = this.host, d = this.d, st = this.st, self = this;
    var W = Math.max(300, host.clientWidth || 700);
    if (!host.clientWidth) return;                      // 面板被隐藏时不画，切回来再画
    this.lastW = W;
    var compactMode = W < 520, L = 4, R = compactMode ? 48 : 58, T = 6, G = 10;
    var hP = compactMode ? 220 : 270, hV = 54, hR = 76, hM = 86, hX = 20;
    var H = T + hP + G + hV + G + hR + G + hM + hX;
    var n = st.n, s0 = d.c.length - n, pw = W - L - R, step = pw / n;
    var sl = function (k) { return d[k].slice(s0); };
    var O = sl('o'), Hh = sl('h'), Lo = sl('l'), C = sl('c'), V = sl('v'), dates = sl('dates');
    var M20 = sl('sma20'), M50 = sl('sma50'), M200 = sl('sma200'), BU = sl('bb_u'), BL = sl('bb_l');
    var RSI = sl('rsi'), MA = sl('macd'), SG = sl('sig'), HI = sl('hist');
    var X = function (i) { return L + (i + 0.5) * step; };
    var r1 = function (x) { return Math.round(x * 10) / 10; };
    var out = [];

    // ----- 价格面板
    var pMin = Infinity, pMax = -Infinity;
    for (var i = 0; i < n; i++) { pMin = Math.min(pMin, Lo[i]); pMax = Math.max(pMax, Hh[i]); }
    var ext = function (arr, on) { if (!on) return; arr.forEach(function (v) { if (v !== null) { pMin = Math.min(pMin, v); pMax = Math.max(pMax, v); } }); };
    ext(M20, st.ma20); ext(M50, st.ma50); ext(M200, st.ma200); if (st.bb) { ext(BU, true); ext(BL, true); }
    var pad = (pMax - pMin) * 0.04 || 1; pMin -= pad; pMax += pad;
    var yP = function (v) { return T + hP - (v - pMin) / (pMax - pMin) * hP; };
    var dec = pMax < 10 ? 3 : 2;
    for (var g = 0; g <= 4; g++) {
      var gv = pMin + (pMax - pMin) * g / 4, gy = yP(gv);
      out.push('<line class="grid" x1="' + L + '" x2="' + (L + pw) + '" y1="' + r1(gy) + '" y2="' + r1(gy) + '"/>');
      out.push('<text class="tick" x="' + (W - R + 6) + '" y="' + r1(gy + 4) + '">' + fmt(gv, dec) + '</text>');
    }
    if (st.bb) {
      var up = [], lo = [];
      for (var b = 0; b < n; b++) if (BU[b] !== null && BL[b] !== null) { up.push(r1(X(b)) + ',' + r1(yP(BU[b]))); lo.unshift(r1(X(b)) + ',' + r1(yP(BL[b]))); }
      if (up.length > 1) {
        out.push('<polygon class="bb" points="' + up.concat(lo).join(' ') + '"/>');
        out.push('<polyline class="bbl" fill="none" points="' + up.join(' ') + '"/><polyline class="bbl" fill="none" points="' + lo.slice().reverse().join(' ') + '"/>');
      }
    }
    var cw = Math.max(1, Math.min(9, step * 0.68));
    var wu = '', wd = '', bu = '', bd = '';
    for (var k = 0; k < n; k++) {
      var x = r1(X(k)), up_ = C[k] >= O[k];
      var seg = 'M' + x + ',' + r1(yP(Hh[k])) + 'V' + r1(yP(Lo[k]));
      var top = Math.min(yP(O[k]), yP(C[k])), bh = Math.max(1, Math.abs(yP(O[k]) - yP(C[k])));
      var body = 'M' + r1(X(k) - cw / 2) + ',' + r1(top) + 'h' + r1(cw) + 'v' + r1(bh) + 'h' + r1(-cw) + 'Z';
      if (up_) { wu += seg; bu += body; } else { wd += seg; bd += body; }
    }
    out.push('<path class="wu" d="' + wu + '" fill="none"/><path class="wd" d="' + wd + '" fill="none"/>');
    out.push('<path class="bu" d="' + bu + '"/><path class="bd" d="' + bd + '"/>');
    var line = function (arr, cls, y) {
      var parts = [], cur = [];
      arr.forEach(function (v, i) { if (v === null) { if (cur.length > 1) parts.push(cur); cur = []; } else cur.push(r1(X(i)) + ',' + r1(y(v))); });
      if (cur.length > 1) parts.push(cur);
      parts.forEach(function (p) { out.push('<polyline class="ln ' + cls + '" points="' + p.join(' ') + '"/>'); });
    };
    if (st.ma200) line(M200, 'ma200', yP); if (st.ma50) line(M50, 'ma50', yP); if (st.ma20) line(M20, 'ma20', yP);
    var ly = yP(C[n - 1]);
    out.push('<rect class="last" x="' + (W - R + 2) + '" y="' + r1(ly - 9) + '" width="' + (R - 2) + '" height="18" rx="3"/>');
    out.push('<text class="lastt" x="' + (W - R + 6) + '" y="' + r1(ly + 4) + '">' + fmt(C[n - 1], dec) + '</text>');

    // ----- 成交量
    var y0 = T + hP + G, vMax = Math.max.apply(null, V) || 1, vb_ = '';
    out.push('<text class="ptag" x="' + L + '" y="' + (y0 + 10) + '">成交量</text>');
    var vu = '', vd = '';
    for (var v = 0; v < n; v++) {
      var vh = Math.max(1, V[v] / vMax * (hV - 4)), vx = r1(X(v) - cw / 2), vy = r1(y0 + hV - vh);
      var rect = 'M' + vx + ',' + vy + 'h' + r1(cw) + 'v' + r1(vh) + 'h' + r1(-cw) + 'Z';
      if (C[v] >= O[v]) vu += rect; else vd += rect;
    }
    out.push('<path class="vu" d="' + vu + '"/><path class="vd" d="' + vd + '"/>');
    out.push('<line class="axis" x1="' + L + '" x2="' + (L + pw) + '" y1="' + (y0 + hV) + '" y2="' + (y0 + hV) + '"/>');
    out.push('<text class="tick" x="' + (W - R + 6) + '" y="' + (y0 + 12) + '">' + compact(vMax) + '</text>');

    // ----- RSI
    var y1 = y0 + hV + G, yR = function (v) { return y1 + hR - v / 100 * hR; };
    out.push('<text class="ptag" x="' + L + '" y="' + (y1 + 10) + '">RSI(14)</text>');
    out.push('<rect class="zone" x="' + L + '" y="' + r1(yR(100)) + '" width="' + pw + '" height="' + r1(yR(70) - yR(100)) + '"/>');
    out.push('<rect class="zone" x="' + L + '" y="' + r1(yR(30)) + '" width="' + pw + '" height="' + r1(yR(0) - yR(30)) + '"/>');
    [30, 50, 70].forEach(function (t) {
      out.push('<line class="grid" x1="' + L + '" x2="' + (L + pw) + '" y1="' + r1(yR(t)) + '" y2="' + r1(yR(t)) + '"/>');
      out.push('<text class="tick" x="' + (W - R + 6) + '" y="' + r1(yR(t) + 4) + '">' + t + '</text>');
    });
    line(RSI, 'rsi', yR);

    // ----- MACD
    var y2 = y1 + hR + G, mMin = Infinity, mMax = -Infinity;
    [MA, SG, HI].forEach(function (a) { a.forEach(function (v) { if (v !== null) { mMin = Math.min(mMin, v); mMax = Math.max(mMax, v); } }); });
    if (!isFinite(mMin)) { mMin = -1; mMax = 1; }
    var mp = (mMax - mMin) * 0.08 || 0.1; mMin -= mp; mMax += mp;
    var yM = function (v) { return y2 + hM - (v - mMin) / (mMax - mMin) * hM; };
    out.push('<text class="ptag" x="' + L + '" y="' + (y2 + 10) + '">MACD</text>');
    out.push('<line class="axis" x1="' + L + '" x2="' + (L + pw) + '" y1="' + r1(yM(0)) + '" y2="' + r1(yM(0)) + '"/>');
    var hu = '', hd = '';
    for (var h = 0; h < n; h++) {
      if (HI[h] === null) continue;
      var a = yM(0), bpos = yM(HI[h]), ht = Math.max(1, Math.abs(a - bpos));
      var rr = 'M' + r1(X(h) - cw / 2) + ',' + r1(Math.min(a, bpos)) + 'h' + r1(cw) + 'v' + r1(ht) + 'h' + r1(-cw) + 'Z';
      if (HI[h] >= 0) hu += rr; else hd += rr;
    }
    out.push('<path class="hu" d="' + hu + '"/><path class="hd" d="' + hd + '"/>');
    line(MA, 'dif', yM); line(SG, 'dea', yM);
    out.push('<text class="tick" x="' + (W - R + 6) + '" y="' + r1(yM(0) + 4) + '">0</text>');

    // ----- x 轴（月份刻度）
    var yx = y2 + hM + 14, lastX = -100, lastMonth = '';
    for (var t = 0; t < n; t++) {
      var m = dates[t].slice(0, 7);
      if (m !== lastMonth) {
        lastMonth = m;
        if (X(t) - lastX >= 48 && X(t) < L + pw - 20) {
          out.push('<text class="tick" x="' + r1(X(t)) + '" y="' + yx + '" text-anchor="middle">' + (m.slice(5, 7) === '01' ? m.slice(0, 4) : (+m.slice(5, 7)) + '月') + '</text>');
          lastX = X(t);
        }
      }
    }
    out.push('<g class="xg" visibility="hidden"><line class="xh" x1="0" x2="0" y1="' + T + '" y2="' + (y2 + hM) + '"/></g>');
    out.push('<rect class="hit" x="' + L + '" y="' + T + '" width="' + pw + '" height="' + (y2 + hM - T) + '" fill="transparent"/>');

    var label = '价格、成交量、RSI 与 MACD 图，最近 ' + n + ' 个交易日，最新收盘 ' + fmt(C[n - 1], dec);
    host.innerHTML = '<svg viewBox="0 0 ' + W + ' ' + H + '" width="' + W + '" height="' + H + '" role="img" tabindex="0" aria-label="' + label + '">' + out.join('') + '</svg><div class="tip" hidden></div>';
    var svg = $('svg', host), tip = $('.tip', host), xg = $('.xg', svg), xh = $('.xh', svg), hit = $('.hit', svg);

    function showAt(i) {
      i = Math.max(0, Math.min(n - 1, i)); self.idx = i;
      var x = X(i); xh.setAttribute('x1', x); xh.setAttribute('x2', x); xg.setAttribute('visibility', 'visible');
      var prev = i > 0 ? C[i - 1] : (s0 > 0 ? d.c[s0 - 1] : null);
      var chg = prev ? (C[i] / prev - 1) : null;
      tip.hidden = false; tip.textContent = '';
      tip.appendChild(el('b', '', dates[i]));
      function row(k, v, color) {
        var r = el('div', 'row'), kk = el('span', 'k');
        if (color) { var key = el('i', 'key'); key.style.background = color; kk.appendChild(key); }
        kk.appendChild(doc.createTextNode(k)); r.appendChild(kk); r.appendChild(el('span', '', v)); tip.appendChild(r);
      }
      row('收', fmt(C[i], dec) + (chg === null ? '' : '  ' + (chg >= 0 ? '+' : '') + (chg * 100).toFixed(2) + '%'));
      row('开 / 高 / 低', fmt(O[i], dec) + ' / ' + fmt(Hh[i], dec) + ' / ' + fmt(Lo[i], dec));
      row('成交量', compact(V[i]));
      if (st.ma20) row('MA20', fmt(M20[i], dec), 'var(--s1)');
      if (st.ma50) row('MA50', fmt(M50[i], dec), 'var(--s2)');
      if (st.ma200) row('MA200', fmt(M200[i], dec), 'var(--s3)');
      row('RSI', RSI[i] === null ? '—' : RSI[i].toFixed(1));
      row('MACD / 信号 / 柱', fmt(MA[i], 2) + ' / ' + fmt(SG[i], 2) + ' / ' + fmt(HI[i], 2));
      var tw = tip.offsetWidth, left = x + 12;
      if (left + tw > W - 4) left = x - tw - 12;           // 右边放不下就翻到光标左侧
      tip.style.left = Math.max(4, Math.min(left, W - tw - 4)) + 'px'; tip.style.top = '8px';
    }
    function hide() { xg.setAttribute('visibility', 'hidden'); tip.hidden = true; }
    function pos(e) { var r = svg.getBoundingClientRect(); return Math.floor(((e.clientX - r.left) * (W / r.width) - L) / step); }
    hit.addEventListener('pointermove', function (e) { showAt(pos(e)); });
    hit.addEventListener('pointerdown', function (e) { showAt(pos(e)); });
    hit.addEventListener('pointerleave', hide);
    svg.addEventListener('keydown', function (e) {
      var i = self.idx === null ? n - 1 : self.idx;
      if (e.key === 'ArrowLeft') { showAt(i - 1); e.preventDefault(); }
      else if (e.key === 'ArrowRight') { showAt(i + 1); e.preventDefault(); }
      else if (e.key === 'Home') { showAt(0); e.preventDefault(); }
      else if (e.key === 'End') { showAt(n - 1); e.preventDefault(); }
      else if (e.key === 'Escape') hide();
    });
    svg.addEventListener('blur', hide);
  };

  /* ---------- 学习中心：进度 / 筛选 / 导入导出 ---------- */
  var PKEY = 'sm.progress.v1';
  function loadProg() { try { var o = JSON.parse(store.get(PKEY, '{}')); return o && typeof o === 'object' ? o : {}; } catch (e) { return {}; } }
  var prog = loadProg();
  function saveProg() { store.set(PKEY, JSON.stringify(prog)); }
  function refreshProgress() {
    var total = 0, done = 0;
    $$('.res[data-rid]').forEach(function (r) {
      var on = !!prog[r.dataset.rid];
      r.classList.toggle('done', on);
      var cb = $('input[type="checkbox"]', r); if (cb) cb.checked = on;
    });
    $$('.track[data-track]').forEach(function (t) {
      var items = $$('.path[data-track="' + t.dataset.track + '"] .res[data-rid]'), d = items.filter(function (r) { return prog[r.dataset.rid]; }).length;
      var bar = $('.meterbar > i', t); if (bar) bar.style.width = (items.length ? d / items.length * 100 : 0) + '%';
      var txt = $('.pcount', t); if (txt) txt.textContent = d + ' / ' + items.length;
    });
    var seen = {};
    $$('.path .res[data-rid]').forEach(function (r) { if (!seen[r.dataset.rid]) { seen[r.dataset.rid] = 1; total++; if (prog[r.dataset.rid]) done++; } });
    var pt = $('#prog-total'); if (pt) pt.textContent = done + ' / ' + total;
    var pb = $('#prog-bar'); if (pb) pb.style.width = (total ? done / total * 100 : 0) + '%';
    // 今日推荐：已完成的不再占位，最多显示 3 条
    var shown = 0;
    $$('.rec .res[data-rid]').forEach(function (r) {
      var hideIt = !!prog[r.dataset.rid] || shown >= 3; r.hidden = hideIt; if (!hideIt) shown++;
    });
    var re = $('#rec-empty'); if (re) re.hidden = shown > 0;
  }
  doc.addEventListener('change', function (e) {
    var cb = e.target.closest('.res input[type="checkbox"]'); if (!cb) return;
    var rid = cb.closest('.res').dataset.rid;
    if (cb.checked) prog[rid] = new Date().toISOString().slice(0, 10); else delete prog[rid];
    saveProg(); refreshProgress();
  });
  function showTrack(id) {
    $$('.track[data-track]').forEach(function (t) { t.setAttribute('aria-pressed', String(t.dataset.track === id)); });
    $$('.path[data-track]').forEach(function (p) { p.hidden = p.dataset.track !== id; });
    applyLearnFilter();
  }
  $$('.track[data-track]').forEach(function (t) {
    t.addEventListener('click', function () {
      showTrack(t.dataset.track); store.set('sm.track', t.dataset.track);
      // 窄屏上板块卡片在资源列表上方，点完把筛选栏和学习路径滚到眼前
      var f = $('#learn-filters');
      if (f && window.matchMedia && window.matchMedia('(max-width:760px)').matches) {
        var calm = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
        f.scrollIntoView({ behavior: calm ? 'auto' : 'smooth', block: 'start' });
      }
    });
  });
  /* ---------- 站内课程阅读器：测验 / 视频 / 完成标记 ---------- */
  var dlgL = $('#dlg-lesson');
  function openLesson(id) {
    var tpl = $('#les-' + id); if (!tpl || !dlgL) return;
    var body = $('.dlg-body', dlgL); body.textContent = '';
    body.appendChild(tpl.content.cloneNode(true));
    var key = 'lesson:' + id, root = $('.reader', body);
    var done = $('.lesson-done', root);
    function paintDone() { var on = !!prog[key]; done.setAttribute('aria-pressed', String(on)); done.textContent = on ? '✓ 已学完（再点一次取消）' : '标记为已学完'; }
    done.addEventListener('click', function () {
      if (prog[key]) delete prog[key]; else prog[key] = new Date().toISOString().slice(0, 10);
      saveProg(); refreshProgress(); paintDone();
    });
    paintDone();
    // 测验：点选项即时判分；全部答完给出得分，全对时提示可以标记完成
    var qs = $$('.q', root), answered = 0, right = 0;
    qs.forEach(function (q) {
      var ans = +q.dataset.answer;
      $$('.opt', q).forEach(function (b) {
        b.addEventListener('click', function () {
          if (q.dataset.done) return; q.dataset.done = '1'; answered++;
          var ok = +b.dataset.i === ans; if (ok) right++;
          $$('.opt', q).forEach(function (o) {
            o.disabled = true;
            if (+o.dataset.i === ans) { o.classList.add('ok'); o.insertBefore(doc.createTextNode('✓ '), o.firstChild); }
            else if (o === b) { o.classList.add('no'); o.insertBefore(doc.createTextNode('✗ '), o.firstChild); }
          });
          $('.expl', q).hidden = false;
          var sc = $('.score', root);
          if (answered === qs.length) sc.textContent = '得分 ' + right + ' / ' + qs.length + (right === qs.length ? '，全对！可以标记为已学完。' : '，看看上面的解析，再回头读一遍相关段落。');
        });
      });
    });
    // 视频：点击才加载（不点就不向 YouTube 发任何请求）；保留“在 YouTube 打开”作为兜底
    $$('.vid', root).forEach(function (v) {
      $('.vid-play', v).addEventListener('click', function () {
        var f = doc.createElement('iframe');
        f.src = 'https://www.youtube-nocookie.com/embed/' + encodeURIComponent(v.dataset.yt) + '?rel=0';
        f.title = '视频'; f.allow = 'accelerometer; encrypted-media; picture-in-picture; fullscreen';
        f.referrerPolicy = 'strict-origin-when-cross-origin'; f.loading = 'lazy';
        var box = doc.createElement('div'); box.className = 'vid-frame'; box.appendChild(f);
        $('.vid-play', v).replaceWith(box);
      });
    });
    body.scrollTop = 0;
    showDialog(dlgL);
  }
  doc.addEventListener('click', function (e) {
    var t = e.target.closest('[data-lesson]'); if (t) { e.preventDefault(); openLesson(t.dataset.lesson); }
  });
  // 关掉课程弹窗时停掉视频
  if (dlgL) dlgL.addEventListener('close', function () { $('.dlg-body', dlgL).textContent = ''; });

  var kindSel = '';
  function applyLearnFilter() {
    var q = (($('#learn-q') || {}).value || '').trim().toLowerCase(), free = $('#learn-free') && $('#learn-free').checked;
    $$('.path:not([hidden]) .res').forEach(function (r) {
      var ok = (!kindSel || r.dataset.kind === kindSel) && (!free || r.dataset.free === '1') && (!q || r.dataset.text.indexOf(q) >= 0);
      r.hidden = !ok;
    });
    $$('.path:not([hidden]) .stage').forEach(function (s) { s.hidden = !$$('.res', s).some(function (r) { return !r.hidden; }); });
  }
  $$('#learn-kinds button').forEach(function (b) {
    b.addEventListener('click', function () {
      kindSel = b.dataset.v;
      $$('#learn-kinds button').forEach(function (x) { x.classList.toggle('on', x === b); x.setAttribute('aria-pressed', String(x === b)); });
      applyLearnFilter();
    });
  });
  ['#learn-q', '#learn-free'].forEach(function (s) { var e = $(s); if (e) e.addEventListener('input', applyLearnFilter); });
  var gq = $('#gloss-q');
  if (gq) gq.addEventListener('input', function () {
    var q = gq.value.trim().toLowerCase();
    $$('.glossary .concept').forEach(function (c) { c.hidden = !!q && c.dataset.text.indexOf(q) < 0; });
  });
  var ex = $('#lp-export');
  if (ex) ex.addEventListener('click', function () {
    var blob = new Blob([JSON.stringify({ version: 1, exported: new Date().toISOString(), done: prog }, null, 2)], { type: 'application/json' });
    var a = doc.createElement('a'); a.href = URL.createObjectURL(blob); a.download = 'stock-monitor-learning-progress.json';
    doc.body.appendChild(a); a.click(); a.remove(); setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
  });
  var im = $('#lp-import-file');
  if (im) im.addEventListener('change', function () {
    var f = im.files && im.files[0]; if (!f) return;
    var rd = new FileReader();
    rd.onload = function () {
      try {
        var o = JSON.parse(rd.result), n = 0;
        Object.keys(o.done || {}).forEach(function (k) { if (typeof k === 'string' && !prog[k]) { prog[k] = String(o.done[k]).slice(0, 10); n++; } });
        saveProg(); refreshProgress(); alert('已导入，新增 ' + n + ' 条完成记录。');
      } catch (err) { alert('文件格式不对，导入失败。'); }
      im.value = '';
    };
    rd.readAsText(f);
  });
  var defaultTrack = store.get('sm.track', DATA.defaultTrack || 'foundations');
  if (!$('.track[data-track="' + defaultTrack + '"]')) defaultTrack = DATA.defaultTrack || 'foundations';
  showTrack(defaultTrack);
  refreshProgress();

  /* ---------- 准实时行情：每隔十几秒向本站的 /api/quote 取一次价，刷新价格与涨跌幅 ---------- */
  var live = { fails: 0, timer: null, running: false, lastOk: 0 };
  function liveRoots() {
    var roots = [];
    $$('#wl-table tbody tr[data-sym]:not(.off)').forEach(function (r) { roots.push({ sym: r.dataset.sym, kind: 'row', el: r }); });
    $$('.tile[data-sym]').forEach(function (t) { roots.push({ sym: t.dataset.sym, kind: 'tile', el: t }); });
    $$('[data-live="points"][data-sym]').forEach(function (a) { roots.push({ sym: a.dataset.sym, kind: 'points', el: a }); });
    return roots;
  }
  function setDelta(node, v, text) {
    if (!node) return;
    var cls = v > 0 ? 'up' : (v < 0 ? 'down' : 'flat'), arrow = v > 0 ? '▲' : (v < 0 ? '▼' : '•');
    var keep = node.classList.contains('neutral');
    node.className = 'd ' + (keep ? 'neutral' : cls);
    node.textContent = '';
    var i = el('i', '', arrow); i.setAttribute('aria-hidden', 'true');
    node.appendChild(i); node.appendChild(doc.createTextNode(text));
  }
  function flash(node, up) {
    if (!node) return;
    node.classList.remove('tick-up', 'tick-down'); void node.offsetWidth;
    node.classList.add(up ? 'tick-up' : 'tick-down');
  }
  function signed(v, nd, suffix) { return (v > 0 ? '+' : (v < 0 ? '−' : '')) + fmt(Math.abs(v), nd) + (suffix || ''); }
  function applyQuote(r, q) {
    if (!q || !q.ok || q.price === null) return;
    var pct = q.pct, nd = 2;
    if (r.kind === 'row') {
      var px = $('.lv-px', r.el); nd = +(px && px.dataset.nd) || 2;
      var before = px ? px.textContent : '', after = fmt(q.price, nd);
      if (px && before !== after) { px.textContent = after; flash(px, pct >= 0); }
      if (pct !== null) { setDelta($('.lv-chg .d', r.el), pct, signed(pct, 2, '%')); r.el.dataset.chg = String(pct / 100); }
      var ext = $('.lv-ext', r.el);
      if (ext) {
        if (q.ext !== undefined && q.ext !== null) { ext.hidden = false; ext.textContent = (q.state === 'pre' ? '盘前 ' : '盘后 ') + fmt(q.ext, nd) + ' (' + signed(q.extPct, 2, '%') + ')'; }
        else ext.hidden = true;
      }
    } else if (r.kind === 'tile') {
      var val = $('.val', r.el), a = fmt(q.price, 2);
      if (val && val.textContent !== a) { val.textContent = a; flash(val, pct >= 0); }
      if (pct !== null) setDelta($('.d', r.el), pct, signed(pct, 2, '%'));
    } else if (r.kind === 'points') {
      var big = $('.bigscore', r.el); a = fmt(q.price, 2);
      if (big && big.textContent !== a) { big.textContent = a; flash(big, q.price >= (q.prev || 0)); }
      if (q.chg !== null) setDelta($('.d', r.el), q.chg, signed(q.chg, 2));
    }
  }
  function liveStatus(kind, text, tip) {
    var p = $('#live-status'); if (!p) return;
    p.className = 'pill live ' + kind; $('span', p).textContent = text; if (tip) p.title = tip;
  }
  function clock(d) { return d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit', second: '2-digit' }); }
  function liveTick() {
    if (live.running) return; live.running = true;
    var roots = liveRoots(), syms = [], seen = {};
    roots.forEach(function (r) { if (!seen[r.sym]) { seen[r.sym] = 1; syms.push(r.sym); } });
    var chunks = []; for (var i = 0; i < syms.length; i += 40) chunks.push(syms.slice(i, i + 40));
    Promise.all(chunks.map(function (c) {
      return fetch('/api/quote?s=' + encodeURIComponent(c.join(',')), { cache: 'no-store' }).then(function (r) {
        if (!r.ok) throw new Error('HTTP ' + r.status); return r.json();
      });
    })).then(function (parts) {
      var quotes = {}, active = false, okN = 0;
      parts.forEach(function (p) { Object.keys(p.quotes || {}).forEach(function (k) { quotes[k] = p.quotes[k]; }); });
      roots.forEach(function (r) { var q = quotes[r.sym]; if (q && q.ok) { okN++; applyQuote(r, q); if (q.state !== 'closed') active = true; } });
      if (!okN) throw new Error('没有任何代码返回数据');
      live.fails = 0; live.lastOk = Date.now();
      var spy = quotes.SPY, st = spy && spy.state;
      var label = active ? (st === 'pre' ? '盘前 · 实时' : (st === 'post' ? '盘后 · 实时' : '实时')) : '休市 · 最新价';
      liveStatus(active ? 'on' : 'idle', label + ' ' + clock(new Date()), '价格与涨跌幅来自 Yahoo 免费接口，通常接近实时但没有任何保证；评分、指标和图表基于上一次生成的页面。');
      live.running = false; liveSchedule(active ? 15000 : 300000);
    }).catch(function (err) {
      live.running = false; live.fails++;
      // 连续失败（例如离线、直接打开了下载的文件、没部署 /api）就停下，页面保持快照数据
      if (live.fails >= 3) { liveStatus('off', '快照数据', '实时行情暂不可用（' + err.message + '），显示的是页面生成时的数据。'); return; }
      liveStatus('err', '实时重试中…', String(err.message)); liveSchedule(10000 * live.fails);
    });
  }
  function liveSchedule(ms) { clearTimeout(live.timer); live.timer = setTimeout(function () { if (!doc.hidden) liveTick(); else liveSchedule(5000); }, ms); }
  if (location.protocol.indexOf('http') === 0 && liveRoots().length) {
    liveTick();
    doc.addEventListener('visibilitychange', function () { if (!doc.hidden && Date.now() - live.lastOk > 20000 && !live.running && live.fails < 3) { clearTimeout(live.timer); liveTick(); } });
  }

  /* ---------- 实时版：整页每分钟自动刷新（评分、指标、新闻、情绪都由服务端用最新数据重新计算） ---------- */
  var AUTO_KEY = 'sm.autoreload';
  if (doc.documentElement.dataset.live === '1') {
    var pill = $('#live-status');
    if (pill) pill.addEventListener('click', function () {
      store.set(AUTO_KEY, store.get(AUTO_KEY, '1') === '1' ? '0' : '1');
      pill.title = store.get(AUTO_KEY, '1') === '1' ? '整页每分钟自动刷新（点击暂停）' : '自动刷新已暂停（点击恢复）';
      if (store.get(AUTO_KEY, '1') === '1') liveTick();
    });
    setInterval(function () {
      var busy = $$('dialog[open]').length > 0 || (doc.activeElement && /^(INPUT|SELECT|TEXTAREA)$/.test(doc.activeElement.tagName));
      if (store.get(AUTO_KEY, '1') === '1' && !doc.hidden && !busy) location.reload();
    }, 60000);
  }

  /* ---------- 启动 ---------- */
  goHash(location.hash.slice(1), false);
  window.addEventListener('resize', function () { clearTimeout(window.__rt); window.__rt = setTimeout(redrawAllCharts, 120); });
})();
