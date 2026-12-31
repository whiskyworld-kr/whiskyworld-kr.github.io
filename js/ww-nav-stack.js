/*!
 * WW-GLOBAL-BACK-AND-SCROLL-STACK-20261231
 * 위스키월드 전역 뒤로가기·스크롤 복원 스택 — 모든 페이지가 함께 쓰는 단일 공용 모듈.
 *
 *  1) history.scrollRestoration = 'manual' (지원 브라우저에서만)
 *  2) sessionStorage 'ww_nav_stack_v1' 에 방문 스택 [{ route, scrollY, filterState, ts }] 저장
 *     · 앞으로 이동(링크 클릭·상세 열기·라우트 전환) 직전에 현재 화면의 scrollY·filterState 저장
 *     · 뒤로가기(popstate / 문서 back_forward / bfcache pageshow)에서 스택을 pop 하고
 *       경로 → 필터 상태 → scrollY 순으로 복원 (rAF + 재시도로 비동기 목록 렌더 클램프 방지)
 *  3) #detail=<pid> 등 해시 라우트는 단일 해시만 유지(누적 금지)
 *  4) 상단/하단 뒤로 버튼(a.back, .head-mobile > a.hm-btn:first-child)은 스택이 있으면
 *     history.back(), 스택이 비어 있을 때만 원래 href(홈/목록)로 폴백
 *  5) 전역 API: window.WWNav { route, stack, depth, save, push, replace, back, afterRouteSync, registerAdapter }
 *     window.wwNavBack(fallback)
 */
(function () {
  'use strict';
  if (window.top !== window.self) return; /* 상세 iframe(srcdoc) 등 하위 프레임에서는 동작하지 않는다 */
  if (window.WWNav && window.WWNav.VERSION) return;

  var VERSION = '20261231.1';
  var KEY = 'ww_nav_stack_v1';
  var PKEY = 'ww_nav_pending_v1';
  var MAX = 40;
  var adapter = null;
  var inited = false;
  var lastRoute = null;
  var pendingRestoreY = null;
  var userTouched = false;

  try { if ('scrollRestoration' in history) history.scrollRestoration = 'manual'; } catch (e) {}

  function now() { return (new Date()).getTime(); }
  function scrollNow() {
    try {
      return window.pageYOffset || document.documentElement.scrollTop || (document.body && document.body.scrollTop) || 0;
    } catch (e) { return 0; }
  }
  function route() {
    try { return location.pathname + location.search + location.hash; } catch (e) { return '/'; }
  }
  function readStack() {
    try {
      var a = JSON.parse(sessionStorage.getItem(KEY) || '[]');
      if (!Array.isArray(a)) return [];
      return a.filter(function (x) { return x && typeof x.route === 'string'; });
    } catch (e) { return []; }
  }
  function writeStack(st) { try { sessionStorage.setItem(KEY, JSON.stringify(st.slice(-MAX))); } catch (e) {} }
  function readPending() { try { return JSON.parse(sessionStorage.getItem(PKEY) || 'null'); } catch (e) { return null; } }
  function writePending(p) {
    try { if (p) sessionStorage.setItem(PKEY, JSON.stringify(p)); else sessionStorage.removeItem(PKEY); } catch (e) {}
  }

  /* ── 필터 상태 캡처/복원 ─────────────────────────── */
  function captureFilter() {
    if (adapter && typeof adapter.capture === 'function') {
      try { var f = adapter.capture(); if (f) return f; } catch (e) {}
    }
    /* 정적 목록 페이지(가이드 목록·인기 위스키 목록)의 필터 버튼 상태 */
    try {
      var b = document.querySelector('.filter-btn[aria-pressed="true"]');
      if (b) return { filter: b.getAttribute('data-filter') || '' };
    } catch (e) {}
    return null;
  }
  function applyFilter(entry) {
    if (!entry) return;
    if (adapter && typeof adapter.restore === 'function') {
      try { adapter.restore(entry); } catch (e) {}
    }
    try {
      var f = entry.filterState;
      if (f && typeof f.filter === 'string' && f.filter) {
        var sel = '.filter-btn[data-filter="' + f.filter.replace(/(["\\])/g, '\\$1') + '"]';
        var b = document.querySelector(sel);
        if (b && b.getAttribute('aria-pressed') !== 'true') b.click();
      }
    } catch (e) {}
  }

  /* ── 스크롤 복원(rAF + 재시도: 비동기 목록 렌더가 scrollY 를 0으로 클램프하지 않게) ── */
  var _rstTimers = [];
  function clearRestoreTimers() { for (var i = 0; i < _rstTimers.length; i++) clearTimeout(_rstTimers[i]); _rstTimers = []; }
  function doScroll(y) { try { window.scrollTo(0, y); } catch (e) {} }
  function restoreScroll(y) {
    clearRestoreTimers();
    if (typeof y !== 'number' || isNaN(y) || y < 0) y = 0;
    pendingRestoreY = y;
    userTouched = false;
    function attempt() { if (!userTouched) doScroll(y); }
    attempt();
    if (window.requestAnimationFrame) {
      requestAnimationFrame(attempt);
      requestAnimationFrame(function () { requestAnimationFrame(attempt); });
    }
    var delays = [30, 80, 160, 300, 500, 800, 1200];
    for (var i = 0; i < delays.length; i++) {
      (function (d) { _rstTimers.push(setTimeout(attempt, d)); })(delays[i]);
    }
  }
  function applyEntry(entry, skipFilter) {
    if (!entry) return;
    if (entry.route !== route()) return; /* 복원 시점에 다른 화면이면 건너뛴다 */
    var isDetail = /#detail=/.test(entry.route || '');
    if (!skipFilter && !isDetail) applyFilter(entry);
    restoreScroll(typeof entry.scrollY === 'number' ? entry.scrollY : 0);
  }

  /* ── 스택 조작 ─────────────────────────────────── */
  function saveCurrent() {
    var st = readStack(); if (!st.length) return null;
    var top = st[st.length - 1]; var cur = route();
    if (top.route !== cur) return top;
    top.scrollY = scrollNow();
    var f = captureFilter(); if (f) top.filterState = f;
    top.ts = now();
    writeStack(st);
    return top;
  }
  function push(newRoute) {
    if (!newRoute) return;
    var st = readStack(); var cur = route();
    if (!st.length) st = [{ route: cur, scrollY: scrollNow(), filterState: captureFilter(), ts: now() }];
    var top = st[st.length - 1];
    if (top.route === newRoute) { writeStack(st); return; }
    if (top.route === cur) {
      top.scrollY = scrollNow();
      var f = captureFilter(); if (f) top.filterState = f;
    }
    st.push({ route: newRoute, scrollY: 0, filterState: null, ts: now() });
    writeStack(st);
  }
  function replace(newRoute) {
    if (!newRoute) return;
    var st = readStack();
    if (!st.length) st = [{ route: newRoute, scrollY: 0, filterState: null, ts: now() }];
    else { var top = st[st.length - 1]; top.route = newRoute; top.ts = now(); }
    writeStack(st);
  }
  /* 라우트 동기화 후: 현재 경로가 스택 아래쪽에 있으면 pop + 복원, 없으면 새 엔트리 push */
  function afterSync() {
    var cur = route(); var st = readStack();
    if (!st.length) { writeStack([{ route: cur, scrollY: 0, filterState: null, ts: now() }]); lastRoute = cur; return; }
    var top = st[st.length - 1];
    if (top.route === cur) { lastRoute = cur; return; }
    var idx = -1;
    for (var i = st.length - 2; i >= 0; i--) { if (st[i].route === cur) { idx = i; break; } }
    if (idx >= 0) {
      st = st.slice(0, idx + 1); writeStack(st); lastRoute = cur;
      applyEntry(st[idx]);
      return;
    }
    st.push({ route: cur, scrollY: 0, filterState: null, ts: now() });
    writeStack(st); lastRoute = cur;
  }
  /* history.pushState / replaceState 로만 바뀐 라우트(해시 변경 이벤트 없음) 추적 */
  function onRouteChange(before, after, kind) {
    if (!after || before === after) { lastRoute = after; return; }
    var st = readStack();
    if (!st.length) { writeStack([{ route: after, scrollY: 0, filterState: null, ts: now() }]); lastRoute = after; return; }
    var top = st[st.length - 1];
    if (top.route === after) { lastRoute = after; return; } /* WWNav.push/replace 로 이미 등록됨 */
    if (kind === 'replace') {
      if (top.route === before) {
        /* 상세/서브뷰를 replaceState 로 닫아 이전에 있던 경로(예: 홈 '/')로 돌아가는 경우 → 중복 엔트리 대신 그 위치로 pop */
        var pidx = -1;
        for (var j = st.length - 2; j >= 0; j--) { if (st[j].route === after) { pidx = j; break; } }
        if (pidx >= 0) st = st.slice(0, pidx + 1);
        else { top.route = after; top.ts = now(); }
      } else {
        st.push({ route: after, scrollY: 0, filterState: null, ts: now() });
      }
      writeStack(st);
      lastRoute = after; return;
    }
    if (kind === 'push') {
      st.push({ route: after, scrollY: 0, filterState: null, ts: now() });
      writeStack(st); lastRoute = after; return;
    }
    lastRoute = after;
  }

  var _ps = history.pushState, _rs = history.replaceState;
  try {
    history.pushState = function () {
      var before = route();
      var r = _ps.apply(history, arguments);
      var after = route();
      if (after !== before) onRouteChange(before, after, 'push');
      return r;
    };
    history.replaceState = function () {
      var before = route();
      var r = _rs.apply(history, arguments);
      var after = route();
      if (after !== before) onRouteChange(before, after, 'replace');
      return r;
    };
  } catch (e) {}

  window.addEventListener('popstate', function () {
    setTimeout(function () { try { afterSync(); } catch (e) {} }, 0);
  });
  window.addEventListener('hashchange', function () {
    setTimeout(function () { try { afterSync(); } catch (e) {} }, 0);
  });

  /* ── 스크롤·필터 상태 추적 ───────────────────────── */
  var _scrollT = null;
  window.addEventListener('scroll', function () {
    if (_scrollT) return;
    _scrollT = setTimeout(function () {
      _scrollT = null;
      var st = readStack(); if (!st.length) return;
      var top = st[st.length - 1];
      if (top.route !== route()) return;
      var y = scrollNow();
      if (top.scrollY !== y) { top.scrollY = y; writeStack(st); }
    }, 160);
  }, { passive: true });
  window.addEventListener('wheel', function () { userTouched = true; }, { passive: true });
  window.addEventListener('touchstart', function () { userTouched = true; }, { passive: true });
  window.addEventListener('keydown', function () { userTouched = true; }, true);

  function syncTopFilter() {
    var st = readStack(); if (!st.length) return;
    var top = st[st.length - 1];
    if (top.route !== route()) return;
    var f = captureFilter();
    if (f) { top.filterState = f; writeStack(st); }
  }
  document.addEventListener('click', function () { setTimeout(syncTopFilter, 0); }, false);
  document.addEventListener('change', function () { setTimeout(syncTopFilter, 0); }, true);

  /* ── 뒤로 버튼·링크 이동 가로채기 ─────────────────── */
  function findBackControl(t) {
    if (!t || !t.closest) return null;
    var b = t.closest('a.back');
    if (b) return b;
    var hm = t.closest('.head-mobile > a.hm-btn:first-child');
    if (hm) return hm;
    return null;
  }

  document.addEventListener('click', function (e) {
    var t = e.target;
    if (!t || !t.closest) return;
    /* 1) 상단/하단 뒤로 버튼 → 스택이 있으면 pop, 비어 있을 때만 원래 href(홈/목록) 폴백 */
    var bk = findBackControl(t);
    if (bk) {
      var st = readStack();
      if (st.length > 1) {
        e.preventDefault();
        saveCurrent();
        try { history.back(); } catch (err) {}
        return;
      }
      /* 빈 스택(새 진입·새로고침 직후): 원래 href 로 폴백 — 도착지가 새 루트가 되도록 pending 제거 */
      writePending(null);
      return;
    }
    /* 2) 같은 출처의 다른 문서로 가는 링크 클릭 → 현재 상태 저장 + 도착 예정 경로 기록 */
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    var a = t.closest('a[href]');
    if (!a) return;
    if (a.target && a.target !== '_self') return;
    if (a.hasAttribute('download')) return;
    var href = a.getAttribute('href') || '';
    if (!href || href.charAt(0) === '#' || /^(javascript:|mailto:|tel:)/i.test(href)) return;
    var url;
    try { url = new URL(a.href, location.href); } catch (err) { return; }
    if (url.origin !== location.origin) return;
    if (url.pathname === location.pathname && url.search === location.search) return; /* 같은 문서 해시 라우트는 SPA가 처리 */
    saveCurrent();
    writePending({ route: url.pathname + url.search + url.hash, ts: now() });
  }, true);

  /* ── 문서 로드·bfcache 복귀 ──────────────────────── */
  window.addEventListener('pageshow', function (ev) {
    if (!ev.persisted) return;
    var cur = route(); var st = readStack();
    var idx = -1;
    for (var i = st.length - 1; i >= 0; i--) { if (st[i].route === cur) { idx = i; break; } }
    if (idx >= 0) st = st.slice(0, idx + 1);
    else st = [{ route: cur, scrollY: 0, filterState: null, ts: now() }];
    writeStack(st); lastRoute = cur;
    var entry = st[st.length - 1];
    setTimeout(function () { applyEntry(entry); }, 30);
  });
  window.addEventListener('load', function () {
    if (pendingRestoreY != null && !userTouched) doScroll(pendingRestoreY);
  });

  function init() {
    if (inited) return; inited = true;
    var cur = route(); var navType = 'navigate';
    try {
      var ne = (performance.getEntriesByType && performance.getEntriesByType('navigation') || [])[0];
      if (ne && ne.type) navType = ne.type;
      else if (performance.navigation) navType = performance.navigation.type === 1 ? 'reload' : (performance.navigation.type === 2 ? 'back_forward' : 'navigate');
    } catch (e) {}
    var st = readStack(); var pend = readPending(); var t = now(); var restoreEntry = null;
    if (navType === 'reload') {
      /* 새로고침: 스택을 비우고 현재 화면만 루트로 — 뒤로 버튼은 홈 폴백 */
      st = [{ route: cur, scrollY: 0, filterState: null, ts: t }];
    } else if (navType === 'back_forward') {
      var idx = -1;
      for (var i = st.length - 1; i >= 0; i--) { if (st[i].route === cur) { idx = i; break; } }
      if (idx >= 0) { st = st.slice(0, idx + 1); restoreEntry = st[idx]; }
      else st = [{ route: cur, scrollY: 0, filterState: null, ts: t }];
    } else {
      var isPending = !!(pend && pend.route === cur && (t - (pend.ts || 0) < 20000));
      if (isPending && st.length && st[st.length - 1].route !== cur) {
        st.push({ route: cur, scrollY: 0, filterState: null, ts: t });
      } else if (isPending && st.length && st[st.length - 1].route === cur) {
        /* 같은 경로 재이동: 스택 유지 */
      } else {
        st = [{ route: cur, scrollY: 0, filterState: null, ts: t }];
      }
    }
    writeStack(st); writePending(null); lastRoute = cur;
    if (restoreEntry) {
      setTimeout(function () {
        applyEntry(restoreEntry);
        setTimeout(function () { applyEntry(restoreEntry); }, 140);
      }, 60);
    }
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();

  var API = {
    VERSION: VERSION,
    route: route,
    stack: function () { return readStack(); },
    depth: function () { var st = readStack(); return st.length > 1 ? st.length - 1 : 0; },
    save: saveCurrent,
    push: push,
    replace: replace,
    back: function (fallback) {
      var st = readStack();
      if (st.length > 1) { saveCurrent(); try { history.back(); return true; } catch (e) {} }
      writePending(null);
      if (typeof fallback === 'function') { try { fallback(); return false; } catch (e) {} }
      try { location.href = fallback || '/'; } catch (e) {}
      return false;
    },
    afterRouteSync: function () { setTimeout(function () { try { afterSync(); } catch (e) {} }, 0); },
    registerAdapter: function (a) { adapter = a || null; }
  };
  window.WWNav = API;
  window.wwNavBack = function (fallback) { return API.back(fallback); };
})();
