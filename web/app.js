/* 科技圈大事记 · 前端逻辑
   纯原生 JavaScript：没有框架、没有构建步骤、不加载任何外部资源。 */
(function () {
  'use strict';

  const sidebarEl = document.getElementById('sidebar');
  const mainEl = document.getElementById('main');
  const modalRoot = document.getElementById('modal-root');
  const toastsEl = document.getElementById('toasts');
  const RAW_STEP = 150;          // 「全部快讯」每次显示多少条
  const POLL_MS = 60000;         // 多久看一眼服务端有没有新内容

  /* ---------- 小工具 ---------- */

  const ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ESC[c]);
  function safeUrl(u) {
    try {
      const url = new URL(String(u == null ? '' : u), location.href);
      return /^https?:$/.test(url.protocol) ? url.href : '#';
    } catch (e) { return '#'; }
  }
  const pad = (n) => String(n).padStart(2, '0');
  const WD = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];
  const toDate = (s) => { const p = s.split('-').map(Number); return new Date(p[0], p[1] - 1, p[2]); };
  const isoOf = (d) => d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate());
  const shiftDate = (s, n) => { const d = toDate(s); d.setDate(d.getDate() + n); return isoOf(d); };
  const dayLabel = (s) => { const d = toDate(s); return (d.getMonth() + 1) + '月' + d.getDate() + '日'; };
  function relDay(s, today) {
    if (s === today) return '今天';
    if (s === shiftDate(today, -1)) return '昨天';
    if (s === shiftDate(today, -2)) return '前天';
    return WD[toDate(s).getDay()];
  }
  function clock(iso) {
    if (!iso) return '';
    const d = new Date(iso);
    return isNaN(d.getTime()) ? '' : pad(d.getHours()) + ':' + pad(d.getMinutes());
  }
  function stamp(iso, today) {
    if (!iso) return '';
    const d = new Date(iso);
    if (isNaN(d.getTime())) return '';
    const date = isoOf(d), time = clock(iso);
    if (date === today) return time;
    return date === shiftDate(today, -1) ? '昨天 ' + time : dayLabel(date) + ' ' + time;
  }
  const shortError = (s) => { s = String(s || ''); return s.length > 16 ? s.slice(0, 16) + '…' : s; };

  const ICONS = {
    refresh: '<polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/>',
    search: '<circle cx="11" cy="11" r="7"/><line x1="21" y1="21" x2="16.65" y2="16.65"/>',
    lock: '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
    unlock: '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 7.9-.9"/>',
    external: '<path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/><polyline points="15 3 21 3 21 9"/><line x1="10" y1="14" x2="21" y2="3"/>',
    chevronLeft: '<polyline points="15 18 9 12 15 6"/>',
    chevronRight: '<polyline points="9 18 15 12 9 6"/>',
    x: '<line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>',
    sliders: '<line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/>',
    help: '<circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"/><line x1="12" y1="17" x2="12.01" y2="17"/>',
    check: '<polyline points="20 6 9 17 4 12"/>',
    alert: '<circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/>',
    menu: '<line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="18" x2="21" y2="18"/>',
    activity: '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>',
    list: '<line x1="8" y1="6" x2="21" y2="6"/><line x1="8" y1="12" x2="21" y2="12"/><line x1="8" y1="18" x2="21" y2="18"/><line x1="3" y1="6" x2="3.01" y2="6"/><line x1="3" y1="12" x2="3.01" y2="12"/><line x1="3" y1="18" x2="3.01" y2="18"/>',
    sparkles: '<path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3z"/><path d="M19 15l.9 2.1L22 18l-2.1.9L19 21l-.9-2.1L16 18l2.1-.9L19 15z"/>',
    clock: '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
    calendar: '<rect x="3" y="4" width="18" height="18" rx="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/>',
    trash: '<polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6M14 11v6"/><path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/>',
    info: '<circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/>',
    plus: '<line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/>',
  };
  function icon(name) {
    return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + (ICONS[name] || '') + '</svg>';
  }

  const EMPTY_ART = '<svg class="empty-art" viewBox="0 0 136 136" fill="none" aria-hidden="true">'
    + '<circle cx="68" cy="68" r="58" fill="#f3f5fd"/>'
    + '<rect x="38" y="42" width="60" height="56" rx="10" fill="#fff" stroke="#d9dffa" stroke-width="2"/>'
    + '<path d="M38 58h60" stroke="#d9dffa" stroke-width="2"/>'
    + '<rect x="50" y="34" width="8" height="14" rx="4" fill="#5669df"/><rect x="78" y="34" width="8" height="14" rx="4" fill="#5669df"/>'
    + '<rect x="48" y="68" width="28" height="5" rx="2.5" fill="#c9d2f8"/><rect x="48" y="80" width="40" height="5" rx="2.5" fill="#e3e8fb"/>'
    + '<circle cx="94" cy="90" r="9" fill="#5669df"/>'
    + '<path d="M90.5 90l2.5 2.5 4.5-4.5" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>';

  /* ---------- 状态与接口 ---------- */

  // 「全部快讯」的排序方式。排序是个人的查看习惯，记在浏览器里；关注关键词存在设置里。
  const SORTS = [
    { id: 'new', name: '最新在前', desc: '所有来源的最新标题，按发布时间排列' },
    { id: 'old', name: '最早在前', desc: '按发布时间排列，最早的在最前面' },
    { id: 'hot', name: '按热度', desc: '先看同一件事被多少家媒体报道，再看社区分数' },
  ];
  function loadSort() {
    try {
      const saved = localStorage.getItem('tc.sort');
      return SORTS.some((s) => s.id === saved) ? saved : 'new';
    } catch (e) {
      return 'new';              // 浏览器不允许本地存储时用默认值
    }
  }

  const state = {
    boot: null,            // /api/state
    date: null,            // 正在查看的日期
    day: null,             // /api/day/<日期>
    error: null,
    filter: { q: '', source: '' },
    sort: loadSort(),
    kwDraft: '',           // 关键词输入框里还没提交的内容（重新渲染时保留）
    rawLimit: RAW_STEP,
    expanded: new Set(),   // 展开了成员列表的热点
    fetching: false,
    cal: null,             // 日历显示的月份
    menu: false,
    modal: null,
    sources: [],
    search: { q: '', open: false, results: null, loading: false, timer: null },
  };

  async function api(method, path, body) {
    const init = { method: method, headers: {} };
    if (body !== undefined) {
      init.headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(body);
    }
    const res = await fetch(path, init);
    let data = null;
    try { data = await res.json(); } catch (e) { /* 服务没开机时拿不到 JSON */ }
    if (!res.ok || !data || data.ok === false) {
      throw new Error((data && data.error) || ('连不上本地服务（HTTP ' + res.status + '）'));
    }
    return data;
  }

  function toast(message, type, ms) {
    const el = document.createElement('div');
    el.className = 'toast ' + (type || '');
    el.innerHTML = icon(type === 'ok' ? 'check' : type === 'error' || type === 'warn' ? 'alert' : 'info') + '<span>' + esc(message) + '</span>';
    toastsEl.appendChild(el);
    setTimeout(() => { el.classList.add('is-out'); setTimeout(() => el.remove(), 300); }, ms || 3600);
  }

  /* ---------- 侧栏 ---------- */

  const badgeLive = () => '<span class="badge is-live"><i class="live-dot"></i>动态</span>';
  const badgePending = () => '<span class="badge is-pending">待封存</span>';
  const badgeSealed = () => '<span class="badge is-sealed">' + icon('lock') + '已封存</span>';

  function viewSidebar() {
    const b = state.boot, today = b.today;
    const now = new Date();
    const cur = state.cal || new Date(now.getFullYear(), now.getMonth(), 1);
    const y = cur.getFullYear(), m = cur.getMonth();
    const info = new Map(b.days.map((d) => [d.date, d]));
    const lead = (new Date(y, m, 1).getDay() + 6) % 7;          // 周一开头
    const days = new Date(y, m + 1, 0).getDate();
    const canNext = y * 12 + m < now.getFullYear() * 12 + now.getMonth();
    let cells = '';
    for (let i = 0; i < lead; i++) cells += '<span class="cal-day"></span>';
    for (let d = 1; d <= days; d++) {
      const iso = y + '-' + pad(m + 1) + '-' + pad(d);
      if (iso > today) { cells += '<span class="cal-day is-future">' + d + '</span>'; continue; }
      const rec = info.get(iso);
      const cls = 'cal-day' + (iso === state.date ? ' is-selected' : '') + (iso === today ? ' is-today' : '');
      cells += '<a class="' + cls + '" href="#/' + iso + '" data-nav aria-label="' + iso + '">' + d
        + (rec ? '<i class="cal-dot' + (rec.status === 'sealed' ? ' is-sealed' : '') + '"></i>' : '') + '</a>';
    }
    const wd = ['一', '二', '三', '四', '五', '六', '日'].map((w) => '<span class="cal-wd">' + w + '</span>').join('');
    const rows = b.days.map((d) => {
      const badge = d.status === 'sealed' ? badgeSealed() : d.date === today ? badgeLive() : badgePending();
      const meta = [];
      if (d.hot) meta.push('热点 ' + d.hot);
      if (d.events) meta.push('精选 ' + d.events);
      meta.push('快讯 ' + d.items);
      return '<a class="day-row' + (d.date === state.date ? ' is-active' : '') + '" href="#/' + d.date + '" data-nav>'
        + '<div><span class="day-row-date">' + dayLabel(d.date) + '</span><span class="day-row-wd">' + relDay(d.date, today) + '</span></div>'
        + badge + '<div class="day-row-meta">' + meta.join(' · ') + '</div></a>';
    }).join('');
    return ''
      + '<div class="brand"><span class="brand-mark">' + icon('calendar') + '</span>'
      + '<div><div class="brand-name">科技圈大事记</div><div class="brand-sub">每天，科技圈发生了什么</div></div></div>'
      + '<div><div class="cal-head"><div class="cal-title">' + y + '年' + (m + 1) + '月</div><div class="cal-nav">'
      + '<button class="icon-btn" data-act="cal-prev" aria-label="上个月">' + icon('chevronLeft') + '</button>'
      + '<button class="icon-btn" data-act="cal-next" aria-label="下个月"' + (canNext ? '' : ' disabled') + '>' + icon('chevronRight') + '</button>'
      + '</div></div><div class="cal-grid">' + wd + cells + '</div></div>'
      + '<div class="daylist"><div class="daylist-title">记录</div><div class="daylist-body">'
      + (rows || '<div class="daylist-empty">还没有任何记录。<br>点右上角的「获取最新消息」开始。</div>')
      + '</div></div>'
      + '<div class="sidebar-foot">'
      + '<button class="foot-btn" data-act="sources-open">' + icon('sliders') + '来源与设置</button>'
      + '<button class="foot-btn" data-act="help-open">' + icon('help') + '使用说明</button></div>';
  }

  /* ---------- 主区域 ---------- */

  function busy() { return state.fetching || (state.boot && state.boot.fetching); }

  function viewTopbar() {
    const b = state.boot;
    const status = busy()
      ? (state.fetching ? '正在获取最新快讯…' : '正在后台获取…')
      : b.last_fetch_at ? '上次获取 <b>' + esc(stamp(b.last_fetch_at, b.today)) + '</b>' : '还没有获取过';
    return '<header class="topbar" id="topbar">'
      + '<button class="icon-btn only-mobile" data-act="menu" aria-label="打开时间线">' + icon('menu') + '</button>'
      + '<div class="gsearch"><span class="gsearch-icon">' + icon('search') + '</span>'
      + '<input id="gsearch-input" type="search" placeholder="搜索所有日期的快讯…" autocomplete="off" value="' + esc(state.search.q) + '" aria-label="搜索"></div>'
      + '<div class="topbar-right"><span class="fetch-status">' + status + '</span>'
      + '<button class="btn btn-primary" data-act="fetch"' + (busy() ? ' disabled' : '') + '>'
      + (busy() ? '<span class="spinner"></span>获取中…' : icon('refresh') + '获取最新消息') + '</button></div>'
      + '<div class="progress' + (busy() ? ' is-on' : '') + '"></div></header>';
  }

  function viewSkeleton() {
    return '<div class="page"><div class="skeleton"><div class="sk" style="width:190px;height:36px"></div>'
      + '<div class="sk" style="height:64px"></div>'.repeat(5) + '</div></div>';
  }

  function viewError() {
    const offline = /连不上|Failed to fetch|NetworkError|HTTP 5\d\d/.test(state.error || '');
    const text = offline
      ? '<p>网页需要「科技圈大事记」的那个黑色启动窗口保持打开。请确认它还开着；如果关掉了，双击项目目录里的 <b>start.bat</b> 重新启动。</p>'
      : '<p>' + esc(state.error || '未知错误') + '<br><span style="font-size:13px;color:var(--ink-3)">可以先重试；如果一直不行，把启动窗口里的报错内容发给 AI 看看。</span></p>';
    return '<div class="page"><div class="empty">' + EMPTY_ART + '<h3>' + (offline ? '连不上本地服务' : '页面出了点问题') + '</h3>' + text
      + '<div class="actions"><button class="btn btn-primary" data-act="retry">' + icon('refresh') + '重试</button></div></div></div>';
  }

  function isEmpty(day) {
    return !((day.inbox && day.inbox.items.length) || ((day.record || {}).events || []).length);
  }

  function viewEmpty(day) {
    const b = state.boot;
    const auto = b.auto_fetch_minutes
      ? '之后只要启动窗口开着，每 ' + b.auto_fetch_minutes + ' 分钟会自动更新一次。' : '自动刷新目前是关闭的。';
    if (day.is_today) {
      return '<div class="empty">' + EMPTY_ART + '<h3>今天还没有记录</h3>'
        + '<p>点一下「获取最新消息」，会从 ' + b.source_count + ' 个科技媒体把今天的快讯拉回来，并自动找出被多家同时报道的大事。<br>' + auto + '</p>'
        + '<div class="actions"><button class="btn btn-primary" data-act="fetch"' + (state.fetching ? ' disabled' : '') + '>' + icon('refresh') + '获取最新消息</button></div></div>';
    }
    return '<div class="empty">' + EMPTY_ART + '<h3>这一天没有记录</h3>'
      + '<p>可以先试着获取一次。不过各家订阅一般只保留最近一两天的内容，如果这一天已经过去比较久，多半抓不到东西了。可以直接封存留空，或者让 AI 帮你补录（见「使用说明」）。</p>'
      + '<div class="actions"><button class="btn btn-primary" data-act="fetch"' + (state.fetching ? ' disabled' : '') + '>' + icon('refresh') + '试着获取一次</button>'
      + (day.can_seal ? '<button class="btn btn-ghost" data-act="seal">' + icon('lock') + '直接封存</button>' : '') + '</div></div>';
  }

  function viewNotice(day) {
    const rec = day.record || {};
    if (day.sealed) {
      return '<div class="notice is-sealed">' + icon('lock')
        + '<span>' + esc(dayLabel(day.date)) + '已于 ' + esc(stamp(rec.sealed_at, day.today)) + ' 封存，这一天的内容不再变化。</span>'
        + '<button class="btn btn-text" data-act="unseal">' + icon('unlock') + '解封</button></div>';
    }
    if (day.is_today || isEmpty(day)) return '';
    return '<div class="notice is-pending">' + icon('clock')
      + '<span>这一天已经过去。确认内容完整后可以封存，封存前会自动再获取一次最新消息。</span></div>';
  }

  function viewEvents(rec) {
    const events = rec.events || [];
    if (!events.length && !rec.headline && !rec.summary) return '';
    return '<section class="sec" id="sec-ai"><div class="sec-head"><h2>' + icon('sparkles') + '精选<span class="count">' + events.length + '</span></h2>'
      + '<p class="sec-desc">整理过的当日要点</p></div>'
      + (rec.headline ? '<div class="headline"><div class="headline-label">当日要点</div><div class="headline-text">' + esc(rec.headline) + '</div></div>' : '')
      + (rec.summary ? '<p class="day-summary">' + esc(rec.summary) + '</p>' : '')
      + (events.length ? '<div class="event-list">' + events.map(viewEvent).join('') + '</div>' : '') + '</section>';
  }

  function viewEvent(e) {
    const tags = (e.tags || []).map((t) => '<span class="label">' + esc(t) + '</span>').join('');
    const meta = [];
    if (e.time) meta.push('<span>' + esc(e.time) + '</span>');
    if (e.source) meta.push('<span>' + esc(e.source) + '</span>');
    if (tags) meta.push(tags);
    if (e.url) meta.push('<span>查看原文 ↗</span>');
    return '<article class="event impact-' + (e.impact || 1) + '"><span class="event-bar"></span><div>'
      + (e.url
        ? '<a class="event-title" href="' + safeUrl(e.url) + '" target="_blank" rel="noopener noreferrer">' + esc(e.title) + '</a>'
        : '<div class="event-title">' + esc(e.title) + '</div>')
      + (e.summary ? '<p class="event-summary">' + esc(e.summary) + '</p>' : '')
      + (meta.length ? '<div class="event-meta">' + meta.join('') + '</div>' : '') + '</div></article>';
  }

  function memberRow(m) {
    const pts = m.meta && m.meta.points ? '<span class="pts">' + m.meta.points + ' 分</span>' : '';
    return '<div class="hot-member"><span class="src">' + esc(m.source_name) + '</span><span class="time">' + esc(clock(m.published)) + '</span>'
      + '<div class="hm-cell"><a class="hm-title" href="' + safeUrl(m.url) + '" target="_blank" rel="noopener noreferrer" title="' + esc(m.title) + '">' + esc(m.title) + '</a>' + pts + '</div></div>';
  }

  function viewCluster(c, byId) {
    const members = c.item_ids.map((id) => byId.get(id)).filter(Boolean)
      .sort((a, b) => (a.published || '').localeCompare(b.published || ''));
    const lead = byId.get(c.lead) || members[0];
    const others = members.filter((m) => m !== lead);
    const open = state.expanded.has(c.id);
    const shown = open || others.length <= 4 ? others : others.slice(0, 3);
    const tier = c.n_sources >= 5 ? 3 : c.n_sources >= 3 ? 2 : 1;
    const times = members.map((m) => m.published).filter(Boolean).sort();
    let span = times.length ? clock(times[0]) : '';
    if (times.length > 1 && clock(times[0]) !== clock(times[times.length - 1])) span += ' – ' + clock(times[times.length - 1]);
    return '<article class="hot tier-' + tier + '">'
      + '<div class="hot-top"><span class="hot-n"><b>' + c.n_sources + '</b> 个来源报道</span><span>共 ' + c.n_items + ' 篇</span>'
      + (span ? '<span class="time">' + esc(span) + '</span>' : '')
      + '<span class="hot-labels">' + (c.labels || []).map((l) => '<span class="label">' + esc(l) + '</span>').join('') + '</span></div>'
      + (lead ? '<a class="hot-title" href="' + safeUrl(lead.url) + '" target="_blank" rel="noopener noreferrer">' + esc(lead.title) + '</a>' : '')
      + (shown.length ? '<div class="hot-members">' + shown.map(memberRow).join('') + '</div>' : '')
      + (!open && others.length > shown.length ? '<button class="hot-more" data-act="expand" data-id="' + c.id + '">展开另外 ' + (others.length - shown.length) + ' 篇</button>' : '')
      + (open && others.length > 4 ? '<button class="hot-more" data-act="collapse" data-id="' + c.id + '">收起</button>' : '')
      + '</article>';
  }

  function hotClusters() {
    const inbox = (state.day && state.day.inbox) || null;
    return ((inbox && inbox.clusters) || []).filter((c) => c.n_sources >= 2);
  }

  function viewHot() {
    const hot = hotClusters();
    const items = (state.day.inbox && state.day.inbox.items) || [];
    const byId = new Map(items.map((i) => [i.id, i]));
    return '<section class="sec" id="sec-hot"><div class="sec-head"><h2>' + icon('activity') + '多源热点<span class="count">' + hot.length + '</span></h2>'
      + '<p class="sec-desc">同一件事被 2 个以上来源报道，按来源数排序</p></div>'
      + (hot.length ? '<div class="hot-list">' + hot.map((c) => viewCluster(c, byId)).join('') + '</div>'
        : '<div class="soft-note">目前没有被多家同时报道的事件。</div>') + '</section>';
  }

  function allItems() {
    return (state.day && state.day.inbox && state.day.inbox.items) || [];
  }

  function rawItems() {
    const items = allItems();
    const q = state.filter.q.trim().toLowerCase(), sid = state.filter.source;
    if (!q && !sid) return items;
    return items.filter((i) => (!sid || i.source === sid)
      && (!q || i.title.toLowerCase().includes(q) || (i.source_name || '').toLowerCase().includes(q)));
  }

  function hotMap() {
    const map = new Map();
    hotClusters().forEach((c) => { c.item_ids.forEach((id) => map.set(id, c.n_sources)); });
    return map;
  }

  /* ---- 全部快讯：排序与关注关键词 ---- */

  function keywords() { return (state.boot && state.boot.keywords) || []; }

  function escapeRe(s) { return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); }

  // 每个关键词一个正则，只在关键词变化时重建一次
  let kwCache = { key: null, list: [] };
  function keywordMatchers() {
    const words = keywords(), key = words.join('\n');
    if (kwCache.key !== key) kwCache = { key: key, list: words.map((w) => new RegExp(escapeRe(w), 'gi')) };
    return kwCache.list;
  }

  // 英文关键词要是一个完整的词：「AI」能命中「OpenAI」里的 AI，但不会命中「said」「China」。
  // 小写字母后面接大写，算另一个词的开头（OpenAI、iPhone）。中文关键词的前后不受限制。
  const isLetter = (ch) => !!ch && /[A-Za-z]/.test(ch);
  function wordStart(title, at, word) {
    if (!isLetter(word[0]) || !isLetter(title[at - 1])) return true;
    return /[a-z]/.test(title[at - 1]) && /[A-Z]/.test(word[0]);
  }
  function wordEnd(title, at, word) { return !isLetter(word[word.length - 1]) || !isLetter(title[at]); }

  // 标题里所有命中的关键词的位置（k 是第几个关键词），按先后排好、互不重叠
  function findHits(title) {
    const hits = [];
    keywordMatchers().forEach((re, k) => {
      re.lastIndex = 0;
      let m;
      while ((m = re.exec(title))) {
        const end = m.index + m[0].length;
        if (wordStart(title, m.index, m[0]) && wordEnd(title, end, m[0])) hits.push({ at: m.index, end: end, k: k });
        re.lastIndex = m.index + 1;
      }
    });
    if (hits.length < 2) return hits;
    // 同一个位置上长的优先，所以「OpenAI」不会被「AI」截断
    hits.sort((a, b) => a.at - b.at || b.end - a.end);
    let last = 0;
    return hits.filter((h) => { const ok = h.at >= last; if (ok) last = h.end; return ok; });
  }

  function markTitle(title) {
    const hits = findHits(title);
    if (!hits.length) return esc(title);
    let html = '', at = 0;
    hits.forEach((h) => {
      html += esc(title.slice(at, h.at)) + '<mark class="kw">' + esc(title.slice(h.at, h.end)) + '</mark>';
      at = h.end;
    });
    return html + esc(title.slice(at));
  }

  function heatPoints(item) { return (item.meta && Number(item.meta.points)) || 0; }

  function sortRaw(list) {
    const hot = hotMap();
    const rows = list.map((i) => ({ i: i, t: Date.parse(i.published || '') }));
    // 没有发布时间的条目排在最后
    const untimed = (a, b) => (isNaN(a.t) ? 1 : 0) - (isNaN(b.t) ? 1 : 0);
    let cmp;
    if (state.sort === 'hot') {
      // 热度：先看同一件事被多少家媒体报道，再看社区分数，最后看时间
      cmp = (a, b) => ((hot.get(b.i.id) || 1) - (hot.get(a.i.id) || 1)) || (heatPoints(b.i) - heatPoints(a.i))
        || untimed(a, b) || ((b.t || 0) - (a.t || 0));
    } else if (state.sort === 'old') {
      cmp = (a, b) => untimed(a, b) || (a.t - b.t);
    } else {
      cmp = (a, b) => untimed(a, b) || ((b.t || 0) - (a.t || 0));
    }
    return rows.sort(cmp).map((r) => r.i);
  }

  // 排好序后，再把含关键词的挑到最前面。同时命中几个不同关键词的更靠前，
  // 一样的就保持原来的顺序（同一个词出现几次不影响）
  function arrangeRaw(list) {
    const sorted = sortRaw(list);
    if (!keywords().length) return { matched: [], rest: sorted };
    // 每条先算好命中了几个关键词，下面排序时就不用反复算
    const count = new Map(), matched = [], rest = [];
    sorted.forEach((i) => {
      const n = new Set(findHits(i.title).map((h) => h.k)).size;
      count.set(i.id, n);
      (n ? matched : rest).push(i);
    });
    matched.sort((a, b) => count.get(b.id) - count.get(a.id));
    return { matched: matched, rest: rest };
  }

  function rawRow(i, hot) {
    const n = hot.get(i.id), pts = heatPoints(i);
    const heat = state.sort === 'hot' && (n || pts)
      ? '<span class="heat" title="' + (n ? n + ' 个来源报道了同一件事' : '') + (n && pts ? '，' : '')
        + (pts ? esc(i.source_name) + ' ' + pts + ' 分' : '') + '">'
        + esc([n ? n + ' 家' : '', pts ? pts + ' 分' : ''].filter(Boolean).join(' · ')) + '</span>' : '';
    return '<a class="raw-row" href="' + safeUrl(i.url) + '" target="_blank" rel="noopener noreferrer" title="' + esc(i.snippet || i.title) + '">'
      + (n ? '<i class="hot-mark" title="被 ' + n + ' 个来源同时报道"></i>' : '<i></i>')
      + '<time class="time">' + esc(clock(i.published) || '--:--') + '</time><span class="src">' + esc(i.source_name) + '</span>'
      + '<span class="raw-main">' + heat + '<span class="raw-title">' + markTitle(i.title) + '</span></span>'
      + '<span class="raw-ext">' + icon('external') + '</span></a>';
  }

  function viewRawList() {
    const list = rawItems(), hot = hotMap();
    if (!list.length) return '<div class="raw-empty">' + (allItems().length ? '没有符合条件的快讯，换个关键词试试。' : '') + '</div>';
    const groups = arrangeRaw(list);
    const parts = [];
    if (groups.matched.length) parts.push({ name: '含关键词的快讯', items: groups.matched });
    parts.push({ name: groups.matched.length ? '其余快讯' : '', items: groups.rest });
    let html = '', drawn = 0;
    parts.every((part) => {
      const take = part.items.slice(0, state.rawLimit - drawn);
      if (!take.length) return drawn < state.rawLimit;
      if (part.name) html += '<div class="raw-group">' + part.name + '<span class="n">' + part.items.length + '</span></div>';
      html += take.map((i) => rawRow(i, hot)).join('');
      drawn += take.length;
      return drawn < state.rawLimit;
    });
    if (list.length > drawn) {
      html += '<div class="load-more"><button class="btn btn-ghost btn-sm" data-act="load-more">再显示 '
        + Math.min(RAW_STEP, list.length - drawn) + ' 条（还有 ' + (list.length - drawn) + ' 条）</button></div>';
    }
    return html;
  }

  // 「全部快讯」上方和「来源与设置」里用的是同一个关键词栏，输入框用 class 找，不用 id。
  // label：要不要带「关注关键词」这个小标题（设置里已经有标题了，就不带）
  function viewKeywordBar(label) {
    const words = keywords();
    return '<div class="kw-bar">' + (label ? '<span class="kw-label">' + icon('sparkles') + '关注关键词</span>' : '')
      + words.map((w) => '<span class="kw-chip">' + esc(w)
        + '<button class="kw-x" data-act="kw-del" data-id="' + esc(w) + '" title="删除「' + esc(w) + '」" aria-label="删除关键词 ' + esc(w) + '">' + icon('x') + '</button></span>').join('')
      + '<form class="kw-add"><input class="kw-input" type="text" maxlength="30" autocomplete="off" aria-label="添加关注关键词" '
        + 'placeholder="' + (words.length ? '添加关键词' : '添加关键词，命中的快讯排在最前面') + '" value="' + esc(state.kwDraft) + '">'
      + '<button class="btn btn-ghost btn-sm" type="submit">' + icon('plus') + '添加</button></form></div>';
  }

  function viewKeywordSettings() {
    return '<div class="h5">关注关键词</div>'
      + '<div class="kw-setting"><p>标题里含这些词的快讯会排在「全部快讯」的最上面，命中的词标黄。最多 50 个，每个最多 30 个字。</p>'
      + viewKeywordBar(false) + '</div>';
  }

  // 关键词有增减时，把「来源与设置」里的那一份也更新一下（弹窗开着的时候才需要）
  function refreshKeywordSettings() {
    const box = document.getElementById('kw-settings');
    if (!box) return;
    const focused = box.contains(document.activeElement);
    box.innerHTML = viewKeywordSettings();
    const input = box.querySelector('.kw-input');
    if (input && focused) input.focus();
  }

  function viewRaw() {
    const items = allItems();
    const counts = new Map();
    items.forEach((i) => counts.set(i.source, (counts.get(i.source) || 0) + 1));
    const names = new Map(items.map((i) => [i.source, i.source_name]));
    const chips = [{ id: '', name: '全部', n: items.length }].concat(
      Array.from(counts.entries()).sort((a, b) => b[1] - a[1]).map((pair) => ({ id: pair[0], name: names.get(pair[0]), n: pair[1] })));
    return '<section class="sec" id="sec-raw"><div class="sec-head"><h2>' + icon('list') + '全部快讯<span class="count" id="raw-count">' + rawItems().length + '</span></h2>'
      + '<p class="sec-desc">' + SORTS.filter((s) => s.id === state.sort).map((s) => s.desc).join('') + '</p></div>'
      + '<div class="raw-tools"><div class="raw-bar"><div class="raw-search"><span class="raw-search-icon">' + icon('search') + '</span>'
      + '<input id="raw-q" type="search" placeholder="在当天的快讯里筛选，比如「苹果」" value="' + esc(state.filter.q) + '" autocomplete="off" aria-label="筛选当天快讯"></div>'
      + '<div class="seg" role="group" aria-label="快讯的排序方式">'
      + SORTS.map((s) => '<button class="seg-btn' + (state.sort === s.id ? ' is-on' : '') + '" data-act="sort" data-id="' + s.id
        + '" aria-pressed="' + (state.sort === s.id) + '">' + s.name + '</button>').join('') + '</div></div>'
      + '<div class="chips">' + chips.map((c) => '<button class="chip' + (state.filter.source === c.id ? ' is-on' : '') + '" data-act="filter" data-id="' + c.id + '">'
        + esc(c.name) + '<span class="n">' + c.n + '</span></button>').join('') + '</div>'
      + viewKeywordBar(true)
      + '<div class="raw-list" id="raw-list">' + viewRawList() + '</div></section>';
  }

  function viewDay() {
    const day = state.day, today = state.boot.today;
    const rec = day.record || {};
    const empty = isEmpty(day);
    // 什么都没有的过去日期不标「待封存」，免得让人以为有东西没处理
    const badge = day.sealed ? badgeSealed() : day.is_today ? badgeLive() : empty ? '' : badgePending();
    const meta = toDate(day.date).getFullYear() + '年<span class="sep"></span>' + WD[toDate(day.date).getDay()] + '<span class="sep"></span>' + relDay(day.date, today);
    return '<div class="page">'
      + '<section class="day-head"><div>'
      + '<h1 class="day-title"><span class="day-nav"><button class="icon-btn" data-act="prev-day" title="前一天" aria-label="前一天">' + icon('chevronLeft') + '</button>'
      + (day.is_today ? '' : '<button class="icon-btn" data-act="next-day" title="后一天" aria-label="后一天">' + icon('chevronRight') + '</button>') + '</span>'
      + esc(dayLabel(day.date)) + '</h1>'
      + '<div class="day-meta">' + meta + badge + '</div></div>'
      + '<div class="day-head-actions">'
      + (day.can_seal && !empty ? '<button class="btn btn-ghost" data-act="seal">' + icon('lock') + '封存这一天</button>' : '')
      + (!day.is_today ? '<button class="btn btn-text" data-act="go-today">回到今天</button>' : '')
      + '</div></section>'
      + viewNotice(day)
      + (empty ? viewEmpty(day) : viewEvents(rec) + viewHot() + viewRaw())
      + '</div>';
  }

  // 「记录」列表换了日期时要不要把选中的那天滚到可见范围内
  let renderedDate = null;

  // 只滚动列表自己，不用 scrollIntoView（窄屏下侧栏是收在屏幕外的抽屉，那样会把整个页面带着滚）
  function revealActiveDay(list) {
    const row = list.querySelector('.day-row.is-active');
    if (!row) return;
    const r = row.getBoundingClientRect(), box = list.getBoundingClientRect();
    if (r.top < box.top) list.scrollTop -= box.top - r.top + 4;
    else if (r.bottom > box.bottom) list.scrollTop += r.bottom - box.bottom + 4;
  }

  function render() {
    if (!state.boot) return;
    // 重新渲染时不要打断正在输入的搜索框和关键词输入框（只管主区域里的，弹窗里的不会被重绘）
    const active = document.activeElement;
    const keep = active && mainEl.contains(active)
      && (active.id === 'raw-q' || active.id === 'gsearch-input' || active.classList.contains('kw-input'))
      ? { id: active.id, start: active.selectionStart, end: active.selectionEnd } : null;
    // 「记录」列表自己会滚动：重绘前记下滚到了哪里，重绘后还原
    const oldList = sidebarEl.querySelector('.daylist-body');
    const listTop = oldList ? oldList.scrollTop : 0;
    sidebarEl.innerHTML = viewSidebar();
    sidebarEl.classList.toggle('is-open', state.menu);
    const newList = sidebarEl.querySelector('.daylist-body');
    if (newList) {
      newList.scrollTop = listTop;
      if (state.date !== renderedDate) revealActiveDay(newList);
    }
    renderedDate = state.date;
    mainEl.innerHTML = viewTopbar() + (state.day ? viewDay() : state.error ? viewError() : viewSkeleton());
    if (state.search.open || state.search.loading) renderSearchPop();
    onScroll();
    if (keep) {
      const el = keep.id ? document.getElementById(keep.id) : mainEl.querySelector('.kw-input');
      if (el) { el.focus(); try { el.setSelectionRange(keep.start, keep.end); } catch (e) { /* ignore */ } }
    }
  }

  function rerenderRaw() {
    const list = document.getElementById('raw-list');
    if (list) list.innerHTML = viewRawList();
    const count = document.getElementById('raw-count');
    if (count) count.textContent = String(rawItems().length);
  }

  /* ---------- 数据加载 ---------- */

  // 状态请求带上序号：如果期间又发起了新的请求，旧响应到了也直接丢弃，避免旧状态覆盖新状态
  let stateSeq = 0;
  async function refreshState() {
    const seq = ++stateSeq;
    const data = await api('GET', '/api/state');
    if (seq === stateSeq) state.boot = data;
    return data;
  }

  // 先刷新整体状态，再重新加载当天页面，保证渲染时用的是最新的状态
  async function reloadAll(silent) {
    await refreshState();
    if (state.date) await loadDay(state.date, { silent: silent });
  }

  async function loadDay(date, opts) {
    const o = opts || {};
    if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) date = state.boot.today;
    if (!o.silent) {
      state.filter = { q: '', source: '' };
      state.rawLimit = RAW_STEP;
      state.expanded.clear();
      state.date = date;
      state.day = null;
      state.error = null;
      render();
    }
    try {
      const data = await api('GET', '/api/day/' + date);
      if (state.date !== date) return;              // 等待期间用户又切换了日期
      state.day = data;
      state.error = null;
    } catch (e) {
      if (state.date !== date) return;
      state.day = null;
      state.error = e.message;
    }
    state.cal = toDate(date);
    state.menu = false;
    render();
    if (!o.silent) window.scrollTo(0, 0);
  }

  function go(date) {
    if (date === state.date && state.day) return;
    if (('#/' + date) === location.hash) loadDay(date); else location.hash = '#/' + date;
  }

  function summarySignature(boot) {
    return [boot.last_fetch_at, boot.fetching].concat(boot.days.map((d) => d.date + d.items + d.status + d.events)).join('|');
  }

  async function doFetch() {
    if (busy()) return;
    state.fetching = true;
    closeSearch();
    render();
    try {
      const report = await api('POST', '/api/fetch', { date: state.date });
      const before = allItems().length;
      await reloadAll(true);
      const failed = (report.sources || []).filter((s) => !s.ok);
      let msg = report.added_total ? '获取完成，新增 ' + report.added_total + ' 条快讯' : '获取完成，暂时没有新内容';
      if (failed.length) msg += '；' + failed.length + ' 个来源这次没响应（' + failed.map((s) => s.name).slice(0, 3).join('、') + (failed.length > 3 ? '等' : '') + '）';
      toast(msg, failed.length ? 'warn' : 'ok', failed.length ? 6000 : 3600);
      if (report.added_total && allItems().length === before && state.date !== state.boot.today) {
        toast('新内容属于其他日期，可以到时间线里查看。', '', 5000);
      }
    } catch (e) {
      toast(e.message, 'error', 6000);
    } finally {
      state.fetching = false;
      render();
    }
  }

  async function tick() {
    // 服务端在后台自动抓取，这里定时看一眼有没有新内容
    if (document.hidden || state.fetching || !state.boot) return;
    try {
      const seq = ++stateSeq;
      const next = await api('GET', '/api/state');
      if (seq !== stateSeq) return;                   // 期间已经用别的请求拿到更新的状态
      if (summarySignature(next) !== summarySignature(state.boot)) {
        const before = allItems().length;
        const beforeStatus = (state.day && state.day.record && state.day.record.status) || 'dynamic';
        let summary = null;
        next.days.forEach((d) => { if (d.date === state.date) summary = d; });
        state.boot = next;
        if (summary && (summary.items !== before || summary.status !== beforeStatus)) {
          await loadDay(state.date, { silent: true });
          const added = allItems().length - before;
          if (added > 0) toast('已自动更新，新增 ' + added + ' 条快讯', 'ok');
        } else {
          render();
        }
      }
    } catch (e) { /* 服务暂时不可用就等下一轮 */ }
    // 后台正在抓取时看得勤一些，好让「获取中」的状态及时结束
    scheduleTick(state.boot && state.boot.fetching ? 4000 : POLL_MS);
  }

  // 只保留一条轮询链，避免从后台切回来时越开越多
  let tickTimer = null;
  function scheduleTick(ms) {
    clearTimeout(tickTimer);
    tickTimer = setTimeout(tick, ms);
  }

  /* ---------- 全局搜索 ---------- */

  function closeSearch() {
    state.search.open = false;
    state.search.loading = false;
    removeSearchPop();
  }

  function removeSearchPop() {
    const pop = document.getElementById('gsearch-pop');
    if (pop) pop.remove();
  }

  function renderSearchPop() {
    removeSearchPop();
    const host = document.querySelector('.gsearch');
    if (!host) return;
    const today = state.boot.today;
    let inner;
    if (state.search.loading) {
      inner = '<div class="gs-empty">搜索中…</div>';
    } else {
      const results = state.search.results || [];
      if (!results.length) {
        inner = '<div class="gs-empty">没有找到相关的快讯。</div>';
      } else {
        const groups = new Map();
        results.forEach((r) => { if (!groups.has(r.date)) groups.set(r.date, []); groups.get(r.date).push(r); });
        inner = Array.from(groups.entries()).map((pair) => '<div class="gs-group">' + dayLabel(pair[0]) + ' · ' + relDay(pair[0], today) + '</div>'
          + pair[1].map((r) => '<a class="gs-item" href="' + safeUrl(r.url) + '" target="_blank" rel="noopener noreferrer" data-goto="' + r.date + '">'
            + '<span class="gs-src">' + esc(r.source) + '</span>' + esc(r.title) + '</a>').join('')).join('')
          + (results.length >= 80 ? '<div class="gs-hint">结果太多，只显示前 80 条。可以多加几个关键词缩小范围。</div>' : '');
      }
    }
    const pop = document.createElement('div');
    pop.id = 'gsearch-pop';
    pop.className = 'gsearch-pop';
    pop.innerHTML = inner;
    host.appendChild(pop);
  }

  function onSearchInput() {
    const input = document.getElementById('gsearch-input');
    if (!input) return;
    state.search.q = input.value;
    clearTimeout(state.search.timer);
    if (!state.search.q.trim()) { closeSearch(); return; }
    state.search.timer = setTimeout(runSearch, 260);
  }

  async function runSearch() {
    const q = state.search.q.trim();
    if (!q) { closeSearch(); return; }
    state.search.loading = true;
    state.search.open = false;
    renderSearchPop();
    try {
      const data = await api('GET', '/api/search?q=' + encodeURIComponent(q));
      if (state.search.q.trim() !== q) return;      // 用户又改了关键词
      state.search.results = data.results || [];
    } catch (e) {
      state.search.results = [];
    }
    state.search.loading = false;
    state.search.open = true;
    renderSearchPop();
  }

  /* ---------- 弹窗 ---------- */

  function openModal(opts) {
    closeModal();
    const overlay = document.createElement('div');
    overlay.className = 'overlay';
    overlay.innerHTML = '<div class="modal' + (opts.wide ? ' is-wide' : '') + '" role="dialog" aria-modal="true" aria-label="' + esc(opts.title) + '">'
      + '<div class="modal-head"><h3>' + esc(opts.title) + '</h3><button class="icon-btn" data-act="modal-close" aria-label="关闭">' + icon('x') + '</button></div>'
      + '<div class="modal-body">' + opts.body + '</div>'
      + (opts.footer ? '<div class="modal-foot">' + opts.footer + '</div>' : '') + '</div>';
    overlay.addEventListener('mousedown', (ev) => { if (ev.target === overlay) closeModal(); });
    modalRoot.appendChild(overlay);
    state.modal = overlay;
  }

  function closeModal() {
    modalRoot.innerHTML = '';
    state.modal = null;
  }

  function openSeal() {
    const day = state.day;
    if (!day || !day.can_seal) return;
    const n = (day.inbox && day.inbox.items.length) || 0;
    const hot = hotClusters().length;
    openModal({
      title: '封存 ' + dayLabel(day.date) + '？',
      body: '<p>封存之前会再获取一次最新消息，尽量把漏掉的报道补齐。</p>'
        + '<p>封存后这一天的内容不再变化：不再写入新的快讯，也不能再修改。需要调整时可以再解封。</p>'
        + '<p>这一天目前有 <b>' + n + '</b> 条快讯' + (hot ? '、<b>' + hot + '</b> 个多源热点' : '') + '。'
        + (n === 0 ? '<br>注意：目前没有任何记录。各家订阅通常只保留最近一两天的内容，太久远的日期多半补不回来。' : '') + '</p>',
      footer: '<button class="btn btn-ghost" data-act="modal-close">再想想</button>'
        + '<button class="btn btn-primary" data-act="seal-confirm">' + icon('lock') + '获取并封存</button>',
    });
  }

  async function sealNow() {
    const date = state.date;
    const btn = state.modal && state.modal.querySelector('[data-act="seal-confirm"]');
    if (!btn || btn.disabled) return;
    btn.disabled = true;
    btn.innerHTML = '<span class="spinner"></span>正在做最后一次获取…';
    let note = null;
    try {
      const r = await api('POST', '/api/day/' + date + '/seal', { fetch_first: true });
      note = r.note;
    } catch (e) {
      toast(e.message, 'error', 6000);
      closeModal();
      return;
    }
    closeModal();
    await reloadAll(true);
    toast('已封存 ' + dayLabel(date), 'ok');
    if (note && note.indexOf('fetch_failed') === 0) {
      toast('封存前的最后一次获取没有成功（' + note.slice(13) + '），内容以已有的为准。', 'warn', 8000);
    }
  }

  function openUnseal() {
    const day = state.day;
    if (!day || !day.sealed) return;
    openModal({
      title: '解封 ' + dayLabel(day.date) + '？',
      body: '<p>解封后，这一天会重新接收新的快讯，下一次获取到的相关报道都会补进来。</p>',
      footer: '<button class="btn btn-ghost" data-act="modal-close">取消</button>'
        + '<button class="btn btn-danger" data-act="unseal-confirm">' + icon('unlock') + '解封</button>',
    });
  }

  async function unsealNow() {
    const date = state.date;
    try {
      await api('POST', '/api/day/' + date + '/unseal', {});
      closeModal();
      await reloadAll(true);
      toast('已解封 ' + dayLabel(date), 'ok');
    } catch (e) {
      toast(e.message, 'error', 6000);
    }
  }

  function openHelp() {
    openModal({
      title: '使用说明',
      wide: true,
      body: '<div class="help">'
        + '<h4>每天怎么用</h4><ol>'
        + '<li>双击项目目录里的 <kbd>start.bat</kbd>，浏览器会自动打开这个页面。</li>'
        + '<li>想看最新的就点右上角的「获取最新消息」。只要启动窗口开着，平时也会每 30 分钟自动更新。</li>'
        + '<li>「多源热点」是同一件事被两家以上媒体报道的集合，可以当作「今天比较重要的事」。</li>'
        + '<li>一天过去后，确认内容完整就点「封存」。封存前会自动再获取一次，之后这一天不再变化。</li></ol>'
        + '<h4>想先看什么</h4><p>「全部快讯」上方可以切换排序：最新在前、最早在前，或者按热度（先看同一件事被多少家媒体报道，再看社区分数）。'
        + '关注关键词可以在「全部快讯」上方直接加减，也可以在左下角「来源与设置」里统一管理：标题里含关键词的快讯会排在最前面，命中的词会标黄。'
        + '英文关键词按整个词算：关注「AI」能命中「OpenAI」，但不会命中「China」。</p>'
        + '<h4>没有 AI 也能用</h4><p>整个网站不依赖 AI：抓取、整理、封存都由本机的程序完成。AI 只是可选的帮手。</p>'
        + '<h4>有 AI 的时候</h4><p>在这个项目目录里打开 ZCode，对它说「<code>更新今天的事件</code>」或「<code>补录 12 月 18 日的事件</code>」，它会把当天真正重要的事件整理成「精选」，补上摘要和影响力评级。</p>'
        + '<h4>来源不想要了 / 想加新的</h4><p>都在左下角「来源与设置」里：内置来源可以开关，自己添加的可以删除。某个来源总是失败，关掉它就好，不影响别的。</p>'
        + '<h4>数据在哪</h4><p>全部在项目目录的 <code>data</code> 文件夹里，都是普通的文本文件。想备份，直接复制这个文件夹就行。</p>'
        + '</div>',
      footer: '<button class="btn btn-primary" data-act="modal-close">知道了</button>',
    });
  }

  function viewSources() {
    const b = state.boot;
    const list = state.sources.slice().sort((a, x) => (x.enabled ? 1 : 0) - (a.enabled ? 1 : 0) || a.name.localeCompare(x.name, 'zh'));
    const rows = list.map((s) => {
      const last = s.last || {};
      let status = '<span class="src-status">还没抓取过</span>';
      if (last.at) {
        status = last.ok
          ? '<span class="src-status is-ok">' + icon('check') + (last.count || 0) + ' 条</span>'
          : '<span class="src-status is-err" title="' + esc(last.error || '') + '">' + icon('alert') + esc(shortError(last.error)) + '</span>';
      }
      const history = last.history && last.history.length
        ? '<span class="hist" title="最近 ' + last.history.length + ' 次抓取，绿色成功、红色失败">' + last.history.map((h) => '<i class="' + h + '"></i>').join('') + '</span>' : '';
      return '<div class="src-row" data-src="' + s.id + '">'
        + '<label class="switch" title="' + (s.enabled ? '点击关闭' : '点击打开') + '"><input type="checkbox" data-src-toggle="' + s.id + '"' + (s.enabled ? ' checked' : '') + ' aria-label="开关 ' + esc(s.name) + '"><span></span></label>'
        + '<div><div class="src-name">' + esc(s.name) + '<span class="tag">' + (s.lang === 'zh' ? '中文' : '英文') + '</span>'
        + (s.custom ? '<span class="tag">自己添加</span><button class="del" data-act="source-del" data-id="' + s.id + '" title="删除这个来源">' + icon('trash') + '</button>' : '')
        + '</div><div class="src-url">' + esc(s.url) + '</div>' + (s.note ? '<div class="src-note">' + esc(s.note) + '</div>' : '') + '</div>'
        + '<div style="display:flex;align-items:center;gap:8px">' + history + status + '</div></div>';
    }).join('');
    const mins = b.auto_fetch_minutes || 0;
    const opt = (v, t) => '<option value="' + v + '"' + (mins === v ? ' selected' : '') + '>' + t + '</option>';
    return ''
      + '<div class="h5">自动刷新</div>'
      + '<div class="setting-row"><div>服务运行期间自动获取新快讯<span class="sub">关掉的话，只有你点「获取最新消息」时才会联网。想让当天的记录更完整，建议保持开启。</span></div>'
      + '<select class="select" id="auto-minutes">' + opt(0, '关闭') + opt(15, '每 15 分钟') + opt(30, '每 30 分钟') + opt(60, '每 60 分钟') + '</select></div>'
      + '<div id="kw-settings">' + viewKeywordSettings() + '</div>'
      + '<div class="h5">来源（已开启 ' + list.filter((s) => s.enabled).length + ' / ' + list.length + '）</div>'
      + '<p style="font-size:13px;color:var(--ink-3);margin-top:4px">右侧的小竖条是最近几次抓取的结果。某个来源总是失败的话，关掉它就好。</p>'
      + rows
      + '<div class="h5">添加来源</div>'
      + '<form class="add-form" id="add-source"><input class="input" id="add-name" placeholder="名称，如「我的博客」" maxlength="40">'
      + '<input class="input" id="add-url" type="url" placeholder="RSS / Atom 订阅地址（https://…）" required>'
      + '<button class="btn btn-primary btn-sm" type="submit">' + icon('plus') + '测试并添加</button></form>'
      + '<p class="form-msg" id="add-msg"></p>';
  }

  async function openSources() {
    openModal({
      title: '来源与设置', wide: true,
      body: '<div id="sources-body"><div class="skeleton">' + '<div class="sk" style="height:48px"></div>'.repeat(6) + '</div></div>',
      footer: '<button class="btn btn-ghost" data-act="modal-close">完成</button>',
    });
    try {
      state.sources = (await api('GET', '/api/sources')).sources;
    } catch (e) {
      const body = document.getElementById('sources-body');
      if (body) body.innerHTML = '<p class="form-msg is-err">' + esc(e.message) + '</p>';
      return;
    }
    const body = document.getElementById('sources-body');
    if (body) body.innerHTML = viewSources();
  }

  function sourcesBody() { return document.getElementById('sources-body'); }

  async function toggleSource(id, enabled) {
    try {
      await api('POST', '/api/sources/toggle', { id: id, enabled: enabled });
      const source = state.sources.find((s) => s.id === id);
      if (source) source.enabled = enabled;
      await refreshState();
      if (sourcesBody()) sourcesBody().innerHTML = viewSources();
    } catch (e) {
      toast(e.message, 'error', 6000);
    }
  }

  function setFormMessage(text, cls) {
    const el = document.getElementById('add-msg');
    if (el) { el.textContent = text || ''; el.className = 'form-msg' + (cls ? ' ' + cls : ''); }
  }

  async function addSource(form) {
    const name = document.getElementById('add-name').value.trim();
    const url = document.getElementById('add-url').value.trim();
    setFormMessage('正在测试这个地址…');
    try {
      const source = await api('POST', '/api/sources/add', { name: name, url: url });
      state.sources.push(source);
      await refreshState();
      if (sourcesBody()) sourcesBody().innerHTML = viewSources();
      toast('已添加来源「' + source.name + '」', 'ok');
    } catch (e) {
      setFormMessage(e.message, 'is-err');
    }
  }

  async function deleteSource(id) {
    const source = state.sources.find((s) => s.id === id);
    try {
      await api('POST', '/api/sources/delete', { id: id });
      state.sources = state.sources.filter((s) => s.id !== id);
      await refreshState();
      if (sourcesBody()) sourcesBody().innerHTML = viewSources();
      toast('已删除来源「' + (source ? source.name : '') + '」', 'ok');
    } catch (e) {
      toast(e.message, 'error', 6000);
    }
  }

  async function saveAutoRefresh(minutes) {
    try {
      const r = await api('POST', '/api/settings', { auto_fetch_minutes: minutes });
      await refreshState();
      toast(minutes ? '已设为每 ' + r.auto_fetch_minutes + ' 分钟自动获取' : '已关闭自动刷新', 'ok');
      render();
    } catch (e) {
      toast(e.message, 'error', 6000);
    }
  }

  async function saveKeywords(words) {
    const r = await api('POST', '/api/settings', { keywords: words });
    if (state.boot) state.boot.keywords = r.keywords || [];
    state.kwDraft = '';
    state.rawLimit = RAW_STEP;
    render();
    refreshKeywordSettings();
  }

  async function addKeyword(value) {
    const word = (value || '').trim();
    if (!word) return;
    const words = keywords();
    if (words.some((w) => w.toLowerCase() === word.toLowerCase())) { toast('「' + word + '」已经在关注关键词里了'); return; }
    try {
      await saveKeywords(words.concat(word));
      toast('已添加关键词「' + word + '」，命中的快讯排在最前面', 'ok');
    } catch (e) {
      toast(e.message, 'error', 6000);
    }
    // 方便连着添加下一个：弹窗开着时是弹窗里的输入框，平时是「全部快讯」上方的
    const input = (state.modal || document).querySelector('.kw-input');
    if (input) input.focus();
  }

  async function removeKeyword(word) {
    try {
      await saveKeywords(keywords().filter((w) => w !== word));
      toast('已删除关键词「' + word + '」');
    } catch (e) {
      toast(e.message, 'error', 6000);
    }
  }

  /* ---------- 事件 ---------- */

  function onScroll() {
    const bar = document.getElementById('topbar');
    if (bar) bar.classList.toggle('is-stuck', window.scrollY > 6);
  }

  document.addEventListener('click', (e) => {
    const el = e.target.closest('[data-act]');
    if (el) {
      const act = el.dataset.act;
      const d = state.day;
      if (act === 'fetch') doFetch();
      else if (act === 'retry') boot();
      else if (act === 'prev-day' && d) go(shiftDate(d.date, -1));
      else if (act === 'next-day' && d) go(shiftDate(d.date, 1));
      else if (act === 'go-today') go(state.boot.today);
      else if (act === 'cal-prev' || act === 'cal-next') {
        const cur = state.cal || new Date();
        state.cal = new Date(cur.getFullYear(), cur.getMonth() + (act === 'cal-prev' ? -1 : 1), 1);
        render();
      } else if (act === 'seal') openSeal();
      else if (act === 'seal-confirm') sealNow();
      else if (act === 'unseal') openUnseal();
      else if (act === 'unseal-confirm') unsealNow();
      else if (act === 'expand' || act === 'collapse') {
        if (act === 'expand') state.expanded.add(el.dataset.id); else state.expanded.delete(el.dataset.id);
        const sec = document.getElementById('sec-hot');
        if (sec) sec.outerHTML = viewHot();
      } else if (act === 'filter') {
        state.filter.source = el.dataset.id || '';
        state.rawLimit = RAW_STEP;
        render();
      } else if (act === 'load-more') {
        state.rawLimit += RAW_STEP;
        rerenderRaw();
      } else if (act === 'sort' && state.sort !== el.dataset.id) {
        state.sort = el.dataset.id;
        try { localStorage.setItem('tc.sort', state.sort); } catch (err) { /* 存不了也照常排序 */ }
        state.rawLimit = RAW_STEP;
        render();
      } else if (act === 'kw-del') removeKeyword(el.dataset.id); else if (act === 'menu') { state.menu = !state.menu; sidebarEl.classList.toggle('is-open', state.menu); }
      else if (act === 'modal-close') closeModal();
      else if (act === 'sources-open') openSources();
      else if (act === 'help-open') openHelp();
      else if (act === 'source-del') deleteSource(el.dataset.id);
      if (state.modal && act !== 'fetch') return;      // 弹窗里的按钮不继续往下处理
    }
    // 点在搜索框外面：收起搜索结果；点在侧栏外面：收起侧栏（窄屏）
    if (!e.target.closest('.gsearch')) closeSearch();
    if (state.menu && !e.target.closest('#sidebar') && !e.target.closest('[data-act="menu"]')) {
      state.menu = false;
      sidebarEl.classList.toggle('is-open', false);
    }
    const goto = e.target.closest('[data-goto]');
    if (goto) { closeSearch(); go(goto.dataset.goto); }
  });

  document.addEventListener('input', (e) => {
    if (e.target.id === 'raw-q') { state.filter.q = e.target.value; state.rawLimit = RAW_STEP; rerenderRaw(); }
    else if (e.target.id === 'gsearch-input') onSearchInput();
    else if (e.target.classList.contains('kw-input')) state.kwDraft = e.target.value;
  });

  document.addEventListener('change', (e) => {
    const toggle = e.target.closest('[data-src-toggle]');
    if (toggle) toggleSource(toggle.dataset.srcToggle, toggle.checked);
    else if (e.target.id === 'auto-minutes') saveAutoRefresh(parseInt(e.target.value, 10) || 0);
  });

  document.addEventListener('submit', (e) => {
    if (e.target.id === 'add-source') { e.preventDefault(); addSource(e.target); }
    else if (e.target.classList.contains('kw-add')) { e.preventDefault(); addKeyword(e.target.querySelector('.kw-input').value); }
  });

  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape') return;
    if (state.modal) closeModal(); else closeSearch();
  });

  window.addEventListener('scroll', onScroll, { passive: true });
  window.addEventListener('hashchange', route);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) scheduleTick(0); });

  /* ---------- 启动 ---------- */

  function route() {
    const date = String(location.hash || '').replace(/^#\/?/, '');
    loadDay(/^\d{4}-\d{2}-\d{2}$/.test(date) ? date : state.boot.today);
  }

  async function boot() {
    mainEl.innerHTML = viewSkeleton();
    sidebarEl.innerHTML = '';
    try {
      await refreshState();
    } catch (e) {
      state.boot = { today: isoOf(new Date()), days: [], last_fetch_at: null, auto_fetch_minutes: 0, source_count: 0, fetching: false };
      state.error = e.message;
      state.day = null;
      state.date = isoOf(new Date());
      render();
      return;
    }
    state.boot.fetching = false;
    await route();
    scheduleTick(POLL_MS);
  }

  boot();
})();
