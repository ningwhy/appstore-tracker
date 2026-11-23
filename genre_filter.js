/* genre_filter.js — 全站二级分类筛选器（11-22）
 * ============================================================================
 * 用途：在**任何**列出 App 的页面上，加一个「细分类」下拉筛选器。
 *
 * 🔴 设计要点：为什么做成一个通用模块，而不是每个生成器各写一份筛选器？
 *   ① 口径统一：一处改，全站生效。复制必分叉（MEMORY 已记的教训）。
 *   ② 零生成器改动：按 **App 名链接里的 appid** 匹配 → 各页面生成器
 *      不需要加 data-genre 属性，也不需要在 payload 里塞字段。
 *   ③ appid 是全站唯一键（raw/analysis/report/true_opportunity/social_breakout
 *      的 App 链接都是 https://www.qimai.cn/app/baseinfo/appid/<id>/country/<cc>）。
 *
 * 细分类口径（与 genre_taxonomy.py 同源，见该文件完整裁定）：
 *   · 游戏 → genres[1]（App Store 真二级分类：解谜/模拟/策略/冒险/角色扮演…）
 *   · 非游戏 → genres[0]（一级分类：财务/效率/社交…；App Store 非游戏无第二层）
 *
 * 用法：<script src="genre_filter.js?v=YYYYMMDDxx"></script>
 *   页面需满足：① App 链接形如 a[href*="appid/"]；② 有 #gff-host 容器放筛选器
 *   （没有则自动插到 .wrap 顶部）。
 * ==========================================================================*/
(function () {
  'use strict';

  var GENRE_ZH = {
    Puzzle: '解谜', Simulation: '模拟', Action: '动作', Adventure: '冒险',
    'Role-Playing': '角色扮演', Roleplaying: '角色扮演', RPG: '角色扮演',
    'Role Playing': '角色扮演', Strategy: '策略', Casual: '休闲',
    Family: '家庭', Sports: '体育', Racing: '竞速', Arcade: '街机',
    Board: '棋牌', Card: '卡牌', Trivia: '问答', Word: '文字', Music: '音乐',
    Entertainment: '娱乐', Utilities: '工具', Productivity: '效率',
    Lifestyle: '生活', Education: '教育', Business: '商务', Finance: '财务',
    Health: '健康', 'Health & Fitness': '健康健身', Photo: '摄影',
    Photography: '摄影', Travel: '旅行', Navigation: '导航',
    Social: '社交', 'Social Networking': '社交', News: '新闻', Weather: '天气',
    Reference: '参考', Shopping: '购物', Food: '美食', 'Food & Drink': '美食',
    Books: '图书', Games: '游戏', Medical: '医疗', Science: '科学',
    Video: '视频', 'Developer Tools': '开发工具', 'Photo & Video': '摄影与录像',
    'Graphics & Design': '图形设计', Casino: '赌场',
    'Magazines & Newspapers': '报刊杂志'
  };
  function zh(g) { return GENRE_ZH[g] || g || ''; }

  // 游戏侧的分类集合（用于把下拉分成 游戏 / 非游戏 两组）
  // 🔴 这里存的是**英文原名**，判定时必须传英文原名 —— 不能传中文名。
  //   11-22 实测踩中：buildSelect 里对中文名调 isGameCat → 全部返回 false
  //   → 所有游戏二级分类（解谜/模拟/策略…）被丢进「非游戏」组，
  //   下拉里只剩「游戏 · 20」（Games 主类）→ **低估游戏规模近 70 倍**。
  var GAME_CATS = {
    Puzzle: 1, Simulation: 1, Action: 1, Adventure: 1, 'Role-Playing': 1,
    Roleplaying: 1, 'Role Playing': 1, RPG: 1, Strategy: 1, Casual: 1,
    Family: 1, Sports: 1, Racing: 1, Arcade: 1, Board: 1, Card: 1, Trivia: 1,
    Word: 1, Games: 1, Casino: 1
  };
  function isGameCat(g) { return !!(g && GAME_CATS[g]); }

  var MAP = null;          // {appid: genre}
  var MAP_READY = false;
  var APPLIED = '';        // 当前选中的值（中文）
  var ITEMS = [];          // [{el, g}] 容器列表
  var LABELS = [];         // 容器上的中文标签文本（用于校验与 tooltip）

  /* 🔴 11-23 新增：页面可内联提供 genre 映射（window.__GFF_GENRE_MAP）。
   *
   * 为什么需要（实测踩中的真问题）：
   *   原实现只认 genre_map.json —— 那是**某一天**从 lookup 缓存补齐的快照，
   *   追不上每日新增数据。实测 2026-11-23：
   *     真机会页 nongame 候选 245 个 → genre_map 只命中 25 个（10.2%）
   *     下拉框各选项计数合计 25，页面却写着「175 款 App」→ **数字对不上**
   *
   *   根治办法：让**生成器把 genre 直接内联进候选数据**
   *   （true_opportunity.py 已做：候选自带 `genre` 字段，覆盖率 100%，
   *    因为服务器每日 lookup 已覆盖 6513/6514 在榜 App）。
   *   页面把内联映射交给筛选器 → 不再依赖任何静态快照文件。
   *
   * 优先级：页面内联映射 > genre_map.json（内联是数据日当天的，必然最新）。
   */
  function inlineMap() {
    try {
      var m = window.__GFF_GENRE_MAP;
      if (m && typeof m === 'object') return m;
    } catch (e) {}
    return null;
  }

  function appidOf(a) {
    var m = /appid\/(\d+)/.exec(a.getAttribute('href') || '');
    return m ? m[1] : null;
  }

  /* 🔴 11-22 作用域机制（实测踩中）：
   * 页面里**不止一处**出现 App 链接。真机会页就有三处：
   *   #grid（候选卡片区，本页主体）· #mvGrid（本周榜单变化表）· #rankDrift
   * 旧实现 collect() 扫全文档 → 把「过滤漏斗」里的表格行也当成候选单元
   * → 筛选后**计数与实际渲染出来��卡片数对不上**（27 里数成 3、实际只出 2 张），
   *   而且漏斗表的行被整行隐藏 → 页面信息被误删。
   *
   * 解法：页面用 `data-gff-scope` 标出**要筛选的那一个容器**，
   * 筛选器只在作用域内收集与隐藏。没有作用域标记时退化为全文档（老行为）。
   */
  function scopeRoot() {
    var s = document.querySelector('[data-gff-scope]');
    return s || document;
  }

  /* 找到 App 链接所属的「可筛选单元」：
   *   表格页 → <tr>；卡片页 → .card / .app；列表页 → li。
   *   优先用行/卡片本身（因为要整体隐藏），退回父容器。 */
  function unitOf(a) {
    return a.closest ? (a.closest('tr, .card, .app, li, .opp-card, .cand') || null) : null;
  }

  function collect() {
    ITEMS = [];
    LABELS = [];
    var root = scopeRoot();
    var links = root.querySelectorAll('a[href*="appid/"]');
    var inl = inlineMap();
    var seen = {};
    for (var i = 0; i < links.length; i++) {
      var a = links[i];
      var u = unitOf(a);
      if (!u) continue;
      // 🔴 单元必须**在作用域内** —— 防止 closest() 越界抓到外面的容器
      if (root !== document && !root.contains(u)) continue;
      if (seen[u.__gffId]) continue;
      var aid = appidOf(a);
      // 🔴 11-23：优先用**容器自身内联**的 genre（生成器直接渲染到 DOM 的
      //    data-gff-genre 属性），其次用页面内联映射，最后才回落到静态
      //    genre_map.json。优先级顺序 = 数据新鲜度顺序。
      var g = '';
      var attr = u.getAttribute ? u.getAttribute('data-gff-genre') : null;
      if (attr) {
        g = attr;
      } else if (aid && inl && inl[aid]) {
        g = inl[aid];
      } else if (aid && MAP) {
        g = MAP[aid] || '';
      }
      // 没查到映射时，仍把该单元纳入 → 归到「未分类」组，可被单独筛出
      u.__gffId = (u.__gffId || 0) + 1;
      seen[u.__gffId] = 1;
      u.__gffGenre = g;
      u.__gffLabel = g ? zh(g) : '';
      ITEMS.push({ el: u, g: g });
      LABELS.push(u.__gffLabel);
    }
    return ITEMS.length;
  }

  /* 🔴 11-23：「未分类」作为一个**真实可选项**。
   * 旧实现把没查到映射的 App 直接排除在下拉之外 →
   * 用户看到「计数合计 15」却页面写着「175 款 App」，完全对不上。
   * 现在未分类有自己的计数、可以单独筛出、可以和其它分类相加校验。
   */
  var UNCATEGORIZED = '未分类';

  function applyFilter() {
    var v = APPLIED;
    for (var i = 0; i < ITEMS.length; i++) {
      var it = ITEMS[i];
      if (!v || v === 'all') { it.el.style.display = ''; continue; }
      var label = it.g ? zh(it.g) : UNCATEGORIZED;
      it.el.style.display = (label === v) ? '' : 'none';
    }
    updateCount();
  }

  function updateCount() {
    var n = 0;
    var nMapped = 0;
    for (var i = 0; i < ITEMS.length; i++) {
      if (ITEMS[i].el.style.display !== 'none') n++;
      if (ITEMS[i].g) nMapped++;
    }
    // 🔴 11-23：文案要能自证「数字对得上」。
    //   旧文案「筛选后 15 / 175 款 App」里，15 是**已分类**数量、
    //   175 是总数，两者语义不同却不说明 → 用户看不懂。
    //   新文案：显示当前可见数 / 总数，并明确标注已分类覆盖率。
    var tail = '';
    if (nMapped < ITEMS.length) {
      tail = '（已分类 ' + nMapped + '，未分类 ' + (ITEMS.length - nMapped) + '）';
    }
    var c = document.getElementById('gff-count');
    if (c) c.textContent = '显示 ' + n + ' / ' + ITEMS.length + ' 款 App' + tail;
    var cc = document.getElementById('gff-countline');
    if (cc) cc.textContent = '显示 ' + n + ' / ' + ITEMS.length + ' 款 App' + tail;
    // 隐藏整段空容器（如「游戏类（0 款）」的小标题）
    var heads = document.querySelectorAll('[data-gff-head]');
    for (var j = 0; j < heads.length; j++) {
      var h = heads[j];
      var sec = h.getAttribute('data-gff-head');
      var any = 0;
      for (var k = 0; k < ITEMS.length; k++) {
        if (ITEMS[k].el.getAttribute('data-gff-sec') === sec &&
            ITEMS[k].el.style.display !== 'none') { any++; break; }
      }
      h.style.display = any ? '' : 'none';
    }
  }

  function buildSelect() {
    var cnt = {};      // 中文名 → 计数
    var cntEn = {};    // 英文原名 → 计数（分组判定用）
    var keyOf = {};    // 中文名 → 英文原名（同一中文可能来自多个英文名）
    var nUncat = 0;
    for (var i = 0; i < ITEMS.length; i++) {
      var g = ITEMS[i].g;
      if (!g) { nUncat++; continue; }
      var k = zh(g);
      cnt[k] = (cnt[k] || 0) + 1;
      cntEn[g] = (cntEn[g] || 0) + 1;
      keyOf[k] = keyOf[k] || g;
    }
    var gk = [], nk = [];
    for (var key in cnt) {
      if (!Object.prototype.hasOwnProperty.call(cnt, key)) continue;
      // 🔴 分组判定必须用**英文原名**。中文名在 GAME_CATS 里不存在 → 恒 false。
      //   Game/游戏 主类也是游戏侧（genres 无二级时的回退值）。
      var en = keyOf[key] || key;
      (isGameCat(en) || en === 'Games' ? gk : nk).push(key);
    }
    function sortByCount(a, b) { return cnt[b] - cnt[a]; }
    gk.sort(sortByCount); nk.sort(sortByCount);

    var html = '<option value="all">全部 · ' + ITEMS.length + '</option>';
    if (gk.length) {
      html += '<optgroup label="游戏">';
      for (var i = 0; i < gk.length; i++) html += '<option value="' + esc(gk[i]) + '">' + esc(gk[i]) + ' · ' + cnt[gk[i]] + '</option>';
      html += '</optgroup>';
    }
    if (nk.length) {
      html += '<optgroup label="非游戏">';
      for (var j = 0; j < nk.length; j++) html += '<option value="' + esc(nk[j]) + '">' + esc(nk[j]) + ' · ' + cnt[nk[j]] + '</option>';
      html += '</optgroup>';
    }
    // 🔴 11-23：未分类单独成组 —— 有了它，各选项计数之和 === 总数，
    //    用户看到的数字才对得上。
    if (nUncat > 0) {
      html += '<optgroup label="未分类">';
      html += '<option value="' + esc(UNCATEGORIZED) + '">' + esc(UNCATEGORIZED) + ' · ' + nUncat + '</option>';
      html += '</optgroup>';
    }
    return html;
  }

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function makeUI() {
    if (document.getElementById('gff-bar')) return;
    var host = document.getElementById('gff-host');
    if (!host) {
      host = document.createElement('div');
      host.id = 'gff-host';
      var wrap = document.querySelector('.wrap') || document.body;
      wrap.insertBefore(host, wrap.firstChild);
    }
    var bar = document.createElement('div');
    bar.id = 'gff-bar';
    bar.innerHTML =
      '<label class="gff-lb" for="gff-sel">细分类</label>' +
      '<select id="gff-sel" title="按 App Store 细分类筛选（游戏：冒险/模拟/策略…；非游戏：财务/效率/社交…）"></select>' +
      '<span id="gff-count" class="gff-cnt"></span>';
    host.appendChild(bar);
    var sel = document.getElementById('gff-sel');
    sel.addEventListener('change', function () {
      APPLIED = sel.value;
      applyFilter();
    });
  }

  /* 🔴 11-22 活锁修复（实测踩中）：
   * refresh() 会执行 sel.innerHTML = buildSelect()，这是 childList 变更，
   * 而 boot() 里的 MutationObserver 监听 document.body 的 subtree childList
   * → 观察者回调又调 refresh() → **无限递归 → 主线程 100% 占用**。
   * 现象不是抛异常，而是：页面看着正常，但 CDP 的 Runtime.evaluate 永远
   * 排队不返回 → 探针超时（exit=124），且 exceptions 为空（活锁不是异常）。
   *
   * 修法：自变更标记 SELF_MUTATING。
   *   ① refresh() 期间置位，结束时不立刻清 —— 观察者回调是**微任务**，
   *      会在当前任务结束后、setTimeout 之前执行，所以必须留到下一个宏任务
   *      才清零，否则回调看到标记已失效 → 照样活锁。
   *   ② 观察者回调里若 SELF_MUTATING > 0，直接跳过。
   *   ③ 观察者回调里再加一层「确实有变化才刷新」判断，避免无谓全量重扫。
   */
  var SELF_MUTATING = 0;

  function refresh() {
    if (!MAP_READY) return;
    if (SELF_MUTATING > 0) return;
    SELF_MUTATING++;
    try {
      collect();
      var sel = document.getElementById('gff-sel');
      if (!sel) { makeUI(); sel = document.getElementById('gff-sel'); if (!sel) return; }
      var keep = sel.value || 'all';
      sel.innerHTML = buildSelect();
      var vals = [];
      for (var i = 0; i < sel.options.length; i++) vals.push(sel.options[i].value);
      sel.value = (keep !== 'all' && vals.indexOf(keep) >= 0) ? keep : 'all';
      APPLIED = sel.value;
      applyFilter();
    } finally {
      // 🔴 关键：不能在这里直接 SELF_MUTATING--，必须在下一个宏任务之后。
      setTimeout(function () { if (SELF_MUTATING > 0) SELF_MUTATING--; }, 0);
    }
  }

  function load() {
    if (MAP) { refresh(); return; }
    // 🔴 11-23：页面内联映射优先（数据日当天生成，必然最新）。
    //    若页面已内联，仍然**并行**拉 genre_map.json 作为补充
    //    （内联只覆盖本页出现的 appid，静态表能补上其它页面的）。
    var inl = inlineMap();
    if (inl) {
      MAP = {};   // 内联为主；静态表里的补充条目在下面合并
      MAP_READY = true;
      refresh();
    }
    fetch('genre_map.json', { cache: 'default' })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        var g = (d && d.g) || {};
        // 内联优先：已内联的 appid 不被静态表覆盖
        var merged = {};
        var k;
        for (k in g) { if (Object.prototype.hasOwnProperty.call(g, k)) merged[k] = g[k]; }
        if (inl) {
          for (k in inl) { if (Object.prototype.hasOwnProperty.call(inl, k)) merged[k] = inl[k]; }
        }
        MAP = merged;
        MAP_READY = true;
        refresh();
      })
      .catch(function () {
        if (!MAP) MAP = {};
        MAP_READY = true;
        refresh();
      });
  }

  function boot() {
    makeUI();
    load();
    // 页面 JS 注入 fragments 后重新收集（analysis/report 是壳页 + fetch）
    // 🔴 11-22：回调必须先看 SELF_MUTATING —— 否则 refresh() 自己写 innerHTML
    //    触发的变更会再进这里 → 无限递归 → 主线程活锁。
    var mo = new MutationObserver(function (muts) {
      if (SELF_MUTATING > 0) return;          // ← 自身变更，跳过
      for (var i = 0; i < muts.length; i++) {
        if (muts[i].addedNodes && muts[i].addedNodes.length) {
          // 去抖：连续多次注入只刷新一次（fragment 注入常是多次 append）
          if (mo.__t) clearTimeout(mo.__t);
          mo.__t = setTimeout(function () { refresh(); }, 120);
          return;
        }
      }
    });
    try { mo.observe(document.body, { childList: true, subtree: true }); } catch (e) {}
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }

  // 暴露给验收脚本
  window.__gff = {
    refresh: refresh,
    apply: applyFilter,
    set: function (v) {
      var sel = document.getElementById('gff-sel');
      if (!sel) return 'no-select';
      sel.value = v; APPLIED = v; applyFilter(); return sel.value;
    },
    stats: function () {
      var g = {}, ng = {};
      ITEMS.forEach(function (it) {
        if (!it.g) return;
        // 🔴 同样用英文原名判定分组（中文名恒 false → 游戏侧被算成非游戏）
        (isGameCat(it.g) || it.g === 'Games' ? g : ng)[zh(it.g)] = 1;
      });
      var opts = document.getElementById('gff-sel')
        ? Array.from(document.getElementById('gff-sel').options).map(function (o) { return o.value; })
        : [];
      var groups = document.getElementById('gff-sel')
        ? Array.from(document.getElementById('gff-sel').querySelectorAll('optgroup')).map(function (x) { return x.label; })
        : [];
      var visible = ITEMS.filter(function (it) { return it.el.style.display !== 'none'; }).length;
      var mapped = ITEMS.filter(function (x) { return !!x.g; }).length;
      return {
        items: ITEMS.length, visible: visible,
        gameCats: Object.keys(g).length, nonGameCats: Object.keys(ng).length,
        opts: opts.length, groups: groups, mapped: mapped,
        unmapped: ITEMS.length - mapped,
        // 🔴 11-23：下拉各选项计数之和必须等于总数（数字对得上的硬指标）
        optSum: Array.from(document.getElementById('gff-sel').options)
          .filter(function (o) { return o.value !== 'all'; })
          .reduce(function (s, o) { return s + parseInt(String(o.textContent).split('·').pop().trim(), 10); }, 0),
        inline: !!inlineMap(),
        countText: (document.getElementById('gff-count') || {}).textContent || ''
      };
    },
    items: function () { return ITEMS; }
  };
})();
