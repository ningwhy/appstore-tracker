/* App 图标 + 截图 hover 组件 · 全站共用
 * ==========================================================================
 * 扫描页面所有指向 qimai appid 的链接，解析 app_id，从 app_media.json 取
 * 苹果官方图标/截图：名字前插图标；hover 名字或图标弹出截图浮层。
 * 图片直连苹果 CDN，本站不存图。
 *
 * 兼容静态页 + JS 注入页：初次 scan + MutationObserver 监听动态内容。
 * 用 WeakSet 防重复注入；浮层单例跟随鼠标。
 */
(function () {
  'use strict';
  var MEDIA = null;
  // 🔴 12-02：媒体库是否已就绪。未就绪时先插首字母占位块，就绪后升级为真图。
  var MEDIA_READY = false;
  // 🔴 12-02：阶段 1（MEDIA 未就绪）插了占位块的链接，等 MEDIA 到位后重跑完整装饰。
  var pending = [];
  var done = new WeakSet();
  var APPID_RE = /appid\/(\d+)/i;
  var CC_RE = /country\/([a-z]{2})/i;

  // 🔴 11-25：文本进 innerHTML 前必须转义。fallback 明细来自页面内联 JSON，
  //    App 名/开发者是第三方采集文本，不能像自有 MEDIA 字段那样直接拼接。
  function esc(s) {
    return String(s === undefined || s === null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  // 页面级兜底明细：新涌现页 10 天窗口里有约 1/3 App 不在 app_media.json
  // （媒体库只按当日在榜构建），这些 App 过去连一张卡片都弹不出来。
  // 支持两种注入：window.__APP_HOVER_FALLBACK__ 或 <script id="__emergenceFallback">。
  var FB = null;
  function fallbackData() {
    if (FB && Object.keys(FB).length) return FB;
    FB = window.__APP_HOVER_FALLBACK__ || {};
    if (!Object.keys(FB).length) {
      var el = document.getElementById('__emergenceFallback');
      if (el) {
        try { FB = JSON.parse(el.textContent || '{}') || {}; } catch (e) { FB = {}; }
      }
    }
    return FB;
  }

  // 国家 → 苹果商店货币
  var CC_CUR = {in:'INR',cn:'CNY',us:'USD',id:'IDR',pk:'PKR',ng:'NGN',br:'BRL',ru:'RUB',
    mx:'MXN',jp:'JPY',ph:'PHP',eg:'EGP',cd:'USD',vn:'VND',tr:'TRY',de:'EUR',
    th:'THB',tz:'TZS',gb:'GBP',fr:'EUR',za:'ZAR',it:'EUR',ke:'KES',mm:'MMK',
    co:'COP',kr:'KRW',es:'EUR',dz:'DZD',ar:'ARS',af:'AFN',ye:'YER',ca:'CAD',
    ma:'MAD',pe:'PEN',ua:'UAH',uz:'UZS',iq:'IQD',my:'MYR',gh:'GHS',sa:'SAR',
    np:'NPR',ve:'VES',kz:'KZT',lk:'LKR',td:'XAF',zm:'ZMW',mg:'MGA',ci:'XOF',
    cm:'XAF',bw:'BWP',sn:'XOF',ug:'UGX',mz:'MZN',ne:'XOF',ml:'XOF',bf:'XOF',
    mw:'MWK',zw:'ZWL',rw:'RWF',tw:'TWD',mn:'MNT',pl:'PLN',au:'AUD',};
  // 参考汇率：1 单位本币 = ? USD（固定值，仅用于量级换算，非实时牌价）
  var FX = {USD:1,EUR:1.08,CNY:0.14,JPY:0.0067,GBP:1.27,BRL:0.17,EGP:0.021,IDR:6.3e-05,
    INR:0.012,MXN:0.05,NGN:0.00065,PHP:0.017,PKR:0.0036,RUB:0.011,THB:0.029,TRY:0.029,
    VND:3.8e-05,TZS:0.00038,ZAR:0.055,KES:0.0078,MMK:0.00044,COP:0.00025,KRW:0.00073,DZD:0.0074,
    ARS:0.001,AFN:0.014,YER:0.004,CAD:0.73,MAD:0.1,PEN:0.27,UAH:0.024,UZS:8e-05,
    IQD:0.00076,MYR:0.21,GHS:0.077,SAR:0.266,NPR:0.0075,VES:4e-07,KZT:0.002,LKR:0.0033,
    XAF:0.0017,ZMW:0.037,MGA:0.00021,XOF:0.0017,BWP:0.07,UGX:0.00027,MZN:0.016,MWK:0.00056,
    ZWL:3.8e-06,RWF:0.0086,TWD:0.031,MNT:0.00028,PLN:0.25,AUD:0.66};
  // 国家中文名（价格标签 tooltip / 国家列表用）
  var CC_ZH = {in:'印度',cn:'中国',us:'美国',id:'印度尼西亚',pk:'巴基斯坦',ng:'尼日利亚',br:'巴西',ru:'俄罗斯',
    mx:'墨西哥',jp:'日本',ph:'菲律宾',eg:'埃及',cd:'刚果金',vn:'越南',tr:'土耳其',de:'德国',
    th:'泰国',tz:'坦桑尼亚',gb:'英国',fr:'法国',za:'南非',it:'意大利',ke:'肯尼亚',mm:'缅甸',
    co:'哥伦比亚',kr:'韩国',es:'西班牙',dz:'阿尔及利亚',ar:'阿根廷',af:'阿富汗',ye:'也门',ca:'加拿大',
    ma:'摩洛哥',pe:'秘鲁',ua:'乌克兰',uz:'乌兹别克斯坦',iq:'伊拉克',my:'马来西亚',gh:'加纳',sa:'沙特阿拉伯',
    np:'尼泊尔',ve:'委内瑞拉',kz:'哈萨克斯坦',lk:'斯里兰卡',td:'乍得',zm:'赞比亚',mg:'马达加斯加',ci:'科特迪瓦',
    cm:'喀麦隆',bw:'博茨瓦纳',sn:'塞内加尔',ug:'乌干达',mz:'莫桑比克',ne:'尼日尔',ml:'马里',bf:'布基纳法索',
    mw:'马拉维',zw:'津巴布韦',rw:'卢旺达',tw:'中国台湾',mn:'蒙古',pl:'波兰',au:'澳大利亚',};
  // 国家旗标（与 appstore_feed.COUNTRY_FLAG 保持一致；站内市场标签用的就是这套）
  var CC_FLAG = {in:'🇮🇳',cn:'🇨🇳',us:'🇺🇸',id:'🇮🇩',pk:'🇵🇰',ng:'🇳🇬',br:'🇧🇷',ru:'🇷🇺',
    mx:'🇲🇽',jp:'🇯🇵',ph:'🇵🇭',eg:'🇪🇬',cd:'🇨🇩',vn:'🇻🇳',tr:'🇹🇷',de:'🇩🇪',
    th:'🇹🇭',tz:'🇹🇿',gb:'🇬🇧',fr:'🇫🇷',za:'🇿🇦',it:'🇮🇹',ke:'🇰🇪',mm:'🇲🇲',
    co:'🇨🇴',kr:'🇰🇷',es:'🇪🇸',dz:'🇩🇿',ar:'🇦🇷',af:'🇦🇫',ye:'🇾🇪',ca:'🇨🇦',
    ma:'🇲🇦',pe:'🇵🇪',ua:'🇺🇦',uz:'🇺🇿',iq:'🇮🇶',my:'🇲🇾',gh:'🇬🇭',sa:'🇸🇦',
    np:'🇳🇵',ve:'🇻🇪',kz:'🇰🇿',lk:'🇱🇰',td:'🇹🇩',zm:'🇿🇲',mg:'🇲🇬',ci:'🇨🇮',
    cm:'🇨🇲',bw:'🇧🇼',sn:'🇸🇳',ug:'🇺🇬',mz:'🇲🇿',ne:'🇳🇪',ml:'🇲🇱',bf:'🇧🇫',
    mw:'🇲🇼',zw:'🇿🇼',rw:'🇷🇼',tw:'🇨🇳',mn:'🇲🇳',pl:'🇵🇱',au:'🇦🇺',};
  // 榜型中文名（与站内 CHART_ZH 一致）
  var CHART_ZH = {free:'免费榜', paid:'付费榜', grossing:'畅销榜'};
  // App Store 二级分类英文 → 中文（未收录的原样显示英文）
  var GENRE_ZH = {Puzzle:'解谜',Simulation:'模拟',Action:'动作',Adventure:'冒险',
    'Role-Playing':'角色扮演',Roleplaying:'角色扮演',RPG:'角色扮演',
    'Role Playing':'角色扮演',Strategy:'策略',Casual:'休闲',
    Family:'家庭',Sports:'体育',Racing:'竞速',Arcade:'街机',Board:'棋牌',
    Card:'卡牌',Trivia:'问答',Word:'文字',Music:'音乐',Entertainment:'娱乐',
    Utilities:'工具',Productivity:'效率',Lifestyle:'生活',Education:'教育',
    Business:'商务',Finance:'财务',Health:'健康','Health & Fitness':'健康健身',
    Photo:'摄影',Photography:'摄影',Travel:'旅行',Navigation:'导航',
    Social:'社交','Social Networking':'社交',News:'新闻',Weather:'天气',Reference:'参考',Shopping:'购物',
    Food:'美食','Food & Drink':'美食',Books:'图书',Games:'游戏',
    'Medical':'医疗','Science':'科学','Video':'视频','Developer Tools':'开发工具',
    'Photo & Video':'摄影与录像','Graphics & Design':'图形设计',Casino:'赌场',
    'Magazines & Newspapers':'报刊杂志','Health & Fitness':'健康健身'};
  function genreZh(g) { return GENRE_ZH[g] || g || ''; }
  // 游戏类二级分类（用于选 🎮 / 📱 图标）
  var GAME_GENRES = {Puzzle:1,Simulation:1,Action:1,Adventure:1,'Role-Playing':1,
    Roleplaying:1,'Role Playing':1,RPG:1,Strategy:1,Casual:1,Family:1,Sports:1,Racing:1,Arcade:1,Board:1,
    Card:1,Trivia:1,Word:1,Games:1,Casino:1};
  function isGameGenre(g) { return !!(g && GAME_GENRES[g]); }

  // ---- 榜单名次（app_media.json 的 r / h 字段）----
  // r = {国家码: {榜型: 名次}}，口径 = 每个(国家,榜型)最新一份快照的榜位（非实时）。
  // h = {国家码: 历史最好名次}，口径 = 该国全部历史里的最小 rank（含已掉榜国家）。
  // 同一国家可能同时上多个榜（免费/付费/畅销）→ 主显示取最佳名次，各榜明细另附。
  var CHART_ORDER = ['free', 'paid', 'grossing'];
  function rankInfo(ranks, cc) {
    if (!ranks || !ranks[cc]) return null;
    var types = ranks[cc] || {};
    var best = null, bestType = '';
    for (var i = 0; i < CHART_ORDER.length; i++) {
      var t = CHART_ORDER[i], r = types[t];
      if (typeof r === 'number' && r > 0 && (best === null || r < best)) { best = r; bestType = t; }
    }
    if (best === null) return null;
    var detail = [];
    for (var j = 0; j < CHART_ORDER.length; j++) {
      var t2 = CHART_ORDER[j], r2 = types[t2];
      if (typeof r2 === 'number' && r2 > 0) detail.push((CHART_ZH[t2] || t2) + ' #' + r2);
    }
    return { best: best, bestType: bestType, detail: detail };
  }
  // 已掉榜国家：取该国历史最好名次（h），没有就返回 null
  function histRank(hist, cc) {
    if (!hist || !hist[cc]) return null;
    var v = hist[cc];
    return (typeof v === 'number' && v > 0) ? v : null;
  }
  // 统一排序：**当前在榜的排前面**（按名次升序，最好的在前），
  // 已掉榜的排后面（按历史最好名次升序）。分层是因为「现在还在榜」比「曾经多强」更可操作。
  function ccItems(ranks, ccs, hist) {
    var out = [];
    if (!ccs || !ccs.length) return out;
    for (var i = 0; i < ccs.length; i++) {
      var c = ccs[i];
      var inf = rankInfo(ranks, c);
      out.push({ cc: c, info: inf, hist: histRank(hist, c) });
    }
    out.sort(function (a, b) {
      var la = a.info ? 0 : 1, lb = b.info ? 0 : 1;
      if (la !== lb) return la - lb;                 // 先分层：在榜 > 已掉榜
      var ra = a.info ? a.info.best : a.hist;
      var rb = b.info ? b.info.best : b.hist;
      if (ra === null && rb === null) return a.cc < b.cc ? -1 : (a.cc > b.cc ? 1 : 0);
      if (ra === null) return 1;
      if (rb === null) return -1;
      return ra - rb;
    });
    return out;
  }
  // tooltip 纯文本：🇺🇸 #3 美国（免费榜 #3 / 畅销榜 #18）
  // sep：默认换行（弹窗用）；title 属性里换行不生效 → 传 ' · ' 分隔
  function ccListText(ranks, ccs, sep, hist) {
    var items = ccItems(ranks, ccs, hist);
    if (!items.length) return '';
    var s = sep === undefined ? '\n' : sep;
    return items.map(function (it) {
      var flag = CC_FLAG[it.cc] || '';
      var name = CC_ZH[it.cc] || it.cc.toUpperCase();
      var head = flag ? flag + ' ' : '';
      if (!it.info) {
        // 已掉榜：给出该国历史最好名次，说明「曾经有多强」
        return head + name + (it.hist ? '（已不在榜 · 历史最好 #' + it.hist + '）' : '（已不在榜）');
      }
      var extra = it.info.detail.length > 1 ? '（' + it.info.detail.join(' / ') + '）' : '';
      return head + '#' + it.info.best + ' ' + name + extra;
    }).join(s);
  }
  // 当前有榜位的国家数
  function ccLiveCount(ranks, ccs, hist) {
    var n = 0, items = ccItems(ranks, ccs, hist);
    for (var i = 0; i < items.length; i++) if (items[i].info) n++;
    return n;
  }

  // ---- 把二级分类写进页面的「分类标签/分类列」----
  // 各页面结构不一：榜单表格 td / .tag.cat / .dev / span.tag.t 等。
  // 用属性标记防止重复写（同一元素可能被同卡片多个链接扫到）。
  var CAT_DONE = 'data-gcat-done';
  // 主分类英文/中文别名（这些是「主类」，二级分类要追加在其后）
  var MAIN_CATS = {Games:1,'游戏':1,Utilities:1,Productivity:1,Lifestyle:1,
    Education:1,Business:1,Finance:1,Health:1,Entertainment:1,Travel:1,
    Photography:1,'Photo':1,Social:1,News:1,Weather:1,Shopping:1,
    'Sports':1,Music:1,Reference:1,'Food & Drink':1,Medical:1};
  function writeCat(a, media) {
    if (!media || !media.g) return;
    var gText = genreZh(media.g);                 // 中文细分类，如「解谜」「效率」
    if (!gText) return;
    // 只在这个链接所在的最小「行/卡片」容器内找分类元素——避免写到别的 App 行
    // 匹配各页面结构：表格行 tr / 卡片 .app / report 卡片 .card / 列表 li
    var scope = a.closest('tr, .app, .card, li');
    if (!scope) return;
    var cands = scope.querySelectorAll('td, .tag.cat, .dev, span.tag.t, .cats');
    for (var i = 0; i < cands.length; i++) {
      var el = cands[i];
      if (el.querySelector('a')) continue;               // 跳过含链接的元素（名字列等）
      // 🔴 11-22：页面已自带细分类标记（raw 页由 payload 的 a.genre 直接渲染成
      //    <span class="cg">· 解谜</span>）→ 不再重复追加，否则会出现
      //    「游戏 · 解谜 · 解谜」。
      //    判定用 .cg 子节点存在性，不看文本内容 → 口径不同也不怕重复。
      if (el.querySelector('.cg')) return;
      var raw = (el.textContent || '').trim();
      if (!raw || raw.length > 60) continue;
      // 情况A：元素文本就是主类名（表格分类列 td / .tag.cat / span.tag.t）
      var head = raw.split('·')[0].trim();
      var tail = raw.split('·').slice(-1)[0].trim();
      var isMain = MAIN_CATS[raw] || MAIN_CATS[head];
      // 情况B：.dev 形如「开发者 · Games」，主类在末尾
      var devTail = (el.className === 'dev') && MAIN_CATS[tail];
      if (!isMain && !devTail) continue;
      // 已有「 · 」且不是 dev 行，则不重复追加
      if (!devTail && raw.indexOf('·') >= 0) continue;
      if (devTail && /·\s*[^·]+\s*·\s*/.test(raw)) continue; // dev 已有细分类
      // 🔴 11-22：不要直接 el.textContent = ... ——
      //   这会把内层的 .ct / .dv 截断 span 的子节点整体替换成纯文本，
      //   截断结构当场失效 → 分类列「游戏 · 角色扮演」在 96px 里换行
      //   → 同行所有 td 等高 → 行高 35px 撑到 53px（实测 135/6513 行）。
      //   有内层 span 时写进 span，保持 overflow/ellipsis 生效。
      var target = el.querySelector('.ct, .dv') || el;
      target.textContent = raw + ' · ' + gText;
      el.setAttribute(CAT_DONE, '1');
      return;
    }
  }

  // 按链接国家挑价格：优先该国货币 → USD → 任一非零价
  function pickPrice(prices, cc) {
    if (!prices) return null;
    var want = CC_CUR[(cc || '').toLowerCase()];
    var keys = Object.keys(prices).filter(function (k) {
      return prices[k] && prices[k][0] > 0;
    });
    if (!keys.length) return null;                     // 全 0 = 免费
    var cur = (want && prices[want] && prices[want][0] > 0) ? want
            : (prices.USD && prices.USD[0] > 0 ? 'USD' : keys[0]);
    var rate = FX[cur] || 1;
    return { cur: cur, val: prices[cur][0], fmt: prices[cur][1],
             usd: prices[cur][0] * rate };
  }
  function usdStr(v) {
    return '$' + (v < 1 ? v.toFixed(2) : v < 10 ? v.toFixed(2) : v.toFixed(0));
  }
  // 展示文案：货币代码 + 商店原文（¥/$/Rs 符号多国歧义，必须带代码）+ 参考美元
  // 原文已含货币代码（如 "USD 4.99" / "EGP 109.00"）时不重复叠加
  function priceText(pr) {
    var fmt = pr.fmt || '';
    var txt = (fmt.toUpperCase().indexOf(pr.cur) >= 0)
      ? fmt : (pr.cur + (fmt ? ' ' : '') + fmt);
    if (pr.cur !== 'USD') txt += ' ≈ ' + usdStr(pr.usd);   // 美元价不重复换算
    return txt;
  }

  // ---- 加载媒体库 ----
  // 🔴🔴 12-02：改为「**不阻塞整页装饰**」。
  //   旧实现：loadMedia(boot) → 必须等 app_media.json 下载+解析完，才开始 scan
  //   → 在这之前页面**一个图标都不插**（连占位块都没有）。
  //   实测 app_media.json 13.7MB（gzip 3.78MB），服务器上行 ~350KB/s
  //   → 浏览器实测耗时 **10.97 秒**（t=12s 才 45 个图标全部渲染出来）。
  //   → 用户看到的正是这 11 秒：「logo 和截图都加载不出来」。
  //   新实现：boot() 立即跑（先插首字母占位块，卡片结构立刻完整），
  //   MEDIA 到位后 upgradeIcons() 把占位块原地换成真图。
  function loadMedia(cb) {
    // 媒体库 7MB：用协商缓存（服务器 ETag/Last-Modified 未变回 304，秒开；
    // 每日重建后 ETag 变化自动拿新版）。其它 JSON 仍 no-store。
    fetch('app_media.json', { cache: 'default' })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        MEDIA = (d && d.apps) || {};
        MEDIA_READY = true;
        try { flushPending(); } catch (e) { /* 阶段 2 逐个已自带兜底 */ }
        if (cb) cb();
      })
      .catch(function () {
        MEDIA = {};
        MEDIA_READY = true;
        try { flushPending(); } catch (e) { /* ignore */ }
        if (cb) cb();
      });
  }

  // ---- 截图浮层（单例）----
  var tip = null, lastTipEv = null, hideTimer = null;
  function ensureTip() {
    if (tip) return tip;
    // 🔴 11-25：截图尺寸放进一张 style 表（inline style 表达不了 class 组合）。
    //    同元素类必须连写，否则特异性不够会被 UA / 旧 inline 覆盖。
    if (!document.getElementById('__appShotStyle')) {
      var st = document.createElement('style');
      st.id = '__appShotStyle';
      st.textContent =
        '#__appShotTip .shotrow{display:flex;flex-wrap:wrap;gap:10px;align-items:flex-start;}' +
        '#__appShotTip img.shot{display:block;width:200px;height:auto;max-height:360px;' +
          'object-fit:contain;border:1px solid #eef0f3;border-radius:8px;background:#fafbfc;}' +
        '#__appShotTip img.shot.land{flex:0 0 100%;width:100%;max-width:820px;max-height:340px;' +
          'object-fit:contain;background:transparent;}' +
        '#__appShotTip .shotempty{font-size:11px;color:#868e96;padding:6px 0 2px;}';
      document.head.appendChild(st);
    }
    tip = document.createElement('div');
    tip.id = '__appShotTip';
    // 🔴 11-25：原来 420px 宽 + 截图固定 126px，三张竖图挤成小条，横版截图
    //    更是被压成 126×70 完全看不清。放大卡片并按图片方向分配宽度。
    tip.style.cssText = 'position:fixed;z-index:99999;display:none;pointer-events:none;' +
      'background:#fff;border:1px solid #e2e6ec;border-radius:12px;padding:12px 14px 10px;' +
      'box-shadow:0 8px 32px rgba(20,28,45,.20);' +
      'max-width:min(860px,92vw);max-height:calc(100vh - 20px);overflow:hidden;';
    // 🔴 极端多图（自适应后仍超出视口）时浮层会临时放开指针事件让人滚动，
    //    此时链接的 mouseleave 必须延迟隐藏，否则鼠标一进浮层卡片就消失。
    tip.addEventListener('mouseenter', function () {
      if (hideTimer) { clearTimeout(hideTimer); hideTimer = null; }
    });
    tip.addEventListener('mouseleave', hideTip);
    document.body.appendChild(tip);
    return tip;
  }
  // 🔴🔴 11-25 晚：横版截图「看不全」的真因不是单张被压，而是**多张横图竖排
  //    把浮层撑过视口**。实测 3 张横图：内容 1171px / 浮层上限 880px，
  //    overflow:hidden 直接裁掉底部 291px；且图片异步加载后浮层变高，
  //    moveTip 没有重算位置（3 张竖图 bottom=1004 > 视口 900，同样被切）。
  //    解法：按「实际堆叠行数」给每张图动态分配 max-height，让所有图完整可见；
  //    不溢出时完全不改尺寸（竖图仍 360px）；极端多图才退化为可滚动。
  function fitShots(t) {
    if (!t || t.style.display === 'none') return;
    var row = t.querySelector('.shotrow');
    if (!row) return;
    var imgs = t.querySelectorAll('img.shot');
    if (!imgs.length) return;
    // 先清掉上一轮分配，量出自然高度。🔴 必须用 scrollHeight —— offsetHeight
    // 会被 max-height clamp 成 880，导致「非截图部分高度」算出负数。
    for (var i = 0; i < imgs.length; i++) imgs[i].style.maxHeight = '';
    var avail = window.innerHeight - 20;
    var natural = t.scrollHeight;
    var chrome = natural - row.scrollHeight;
    var landN = t.querySelectorAll('img.shot.land').length;
    var rows = landN + (imgs.length > landN ? 1 : 0);  // 横图各占一行，竖图合占一行
    if (rows < 1) rows = 1;
    if (natural > avail) {
      var per = Math.floor((avail - chrome - (rows - 1) * 10 - 4) / rows);
      per = Math.max(110, Math.min(per, 360));
      for (var j = 0; j < imgs.length; j++) imgs[j].style.maxHeight = per + 'px';
    }
    // 自适应后仍溢出才放开滚动；平时保持 pointer-events:none，绝不挡页面链接。
    if (t.scrollHeight > avail + 2) {
      t.style.overflowY = 'auto';
      t.style.pointerEvents = 'auto';
    } else {
      t.style.overflowY = 'hidden';
      t.style.pointerEvents = 'none';
    }
    if (lastTipEv) moveTip(lastTipEv);   // 图片加载后高度变了，位置必须重算
  }

  function bindShotEvents(t, key) {
    var imgs = t.querySelectorAll('img.shot');
    Array.prototype.forEach.call(imgs, function (im) {
      function orient() {
        if (t.dataset.id !== key) return;   // 已切到别的 App，别改新卡片
        if (im.naturalWidth && im.naturalHeight &&
            im.naturalWidth > im.naturalHeight * 1.15) {
          im.classList.add('land');
        }
        fitShots(t);
      }
      if (im.complete && im.naturalWidth) orient();
      else im.addEventListener('load', orient, { once: true });
    });
    fitShots(t);
  }

  // 🔴 11-25：媒体库查不到时不再「什么都不弹」。新涌现页把本页已有的机会明细
  //    内联成 JSON，这里渲染成一张最小详情卡；其它页没有内联数据时，至少给出
  //    App 名 + 从所在行/卡片抓到的一段可读文本 + 七麦跳转提示。
  //    绝不显示空白浮层，也绝不把「无图」误报成「组件坏了」。
  function showFallbackTip(appId, ev, cc) {
    var t = ensureTip();
    if (hideTimer) { clearTimeout(hideTimer); hideTimer = null; }
    // 上一张卡可能是「可滚动」状态，兜底卡没有截图，必须复位
    t.style.overflowY = 'hidden';
    t.style.pointerEvents = 'none';
    lastTipEv = ev || lastTipEv;
    var a = ev && ev.currentTarget;
    var f = fallbackData()[appId] || {};
    var label = (a && a.getAttribute('data-appname')) ||
                (a && (a.textContent || '')) || f.name || ('App ' + appId);
    label = String(label).replace(/\s+/g, ' ').trim();
    var h = [];
    h.push('<div style="font-size:14px;font-weight:650;color:#1f2733;margin-bottom:6px">' +
      esc(label) + '</div>');
    var meta = [];
    if (f.line) meta.push(esc(f.line));
    if (f.signal && f.signal !== '—') meta.push(esc(f.signal));
    if (f.category && f.category !== '—') meta.push(esc(f.category));
    if (meta.length) {
      h.push('<div style="font-size:11px;color:#495057;line-height:1.6">' +
        meta.join(' · ') + '</div>');
    }
    if (f.developer && f.developer !== '—') {
      h.push('<div style="font-size:11px;color:#667085;margin:3px 0 6px">开发者 ' +
        esc(f.developer) + '</div>');
    }
    var nums = [];
    if (f.liveNcc) nums.push('当日在榜 <b>' + esc(f.liveNcc) + '</b> 国');
    if (f.postAdded) nums.push('扩容后新增 <b>' + esc(f.postAdded) + '</b> 国');
    if (f.wLive) nums.push('等效名次 <b>#' + esc(f.wLive) + '</b>');
    if (nums.length) {
      h.push('<div style="font-size:11px;color:#3654c8;line-height:1.7;margin-bottom:5px">' +
        nums.join(' · ') + '</div>');
    }
    if (f.charts && f.charts !== '—') {
      h.push('<div style="font-size:11px;color:#495057">榜型 ' + esc(f.charts) + '</div>');
    }
    if (f.bigHits && f.bigHits !== '—') {
      h.push('<div style="font-size:11px;color:#495057">大市场 ' + esc(f.bigHits) + '</div>');
    }
    h.push('<div class="shotempty">媒体库暂无该 App 的苹果官方图标与截图，' +
      '以上为本页收录的机会明细。</div>');
    h.push('<div style="font-size:10px;color:#a3a9b1;margin-top:4px">点击名称打开七麦数据详情（' +
      esc(String(cc || 'us').toUpperCase()) + ' 店面）</div>');
    t.dataset.id = 'fb|' + appId + '|' + (cc || '');
    t.innerHTML = h.join('');
    t.style.display = 'block';
    moveTip(ev);
  }

  function showTip(appId, ev, cc) {
    var m = MEDIA && MEDIA[appId];
    // 🔴 11-22：早退条件放宽 —— 原来要求必须有截图(m.s)才出卡片，
    //    导致「无截图的 App 完全没有任何信息可看」。
    //    现在改成：**只要有 media 就出卡片**，截图区按有无动态决定。
    //    （实测 app_media.json 里 99.3% 有截图，但仍有 ~95 个 App 无图。）
    // 🔴 11-25：!m 不能直接 return —— 新涌现页 244 个 App 有 81 个不在媒体库。
    if (!m) { showFallbackTip(appId, ev, cc); return; }
    if (hideTimer) { clearTimeout(hideTimer); hideTimer = null; }
    lastTipEv = ev || lastTipEv;
    var hasShots = !!(m.s && m.s.length);
    var t = ensureTip();
    var key = appId + '|' + (cc || '');
    if (t.dataset.id !== key) {
      t.dataset.id = key;
      var priceLine = '';
      var pr = pickPrice(m.p, cc);
      if (pr) {
        priceLine = '<div style="font-size:12px;color:#b45309;font-weight:600;margin-bottom:5px">💰 ' + priceText(pr) + '</div>';
      }
      // 二级分类 + 上榜国家（带该国名次）
      var infoLine = '';
      var bits = [];
      if (m.g) bits.push((isGameGenre(m.g) ? '🎮 ' : '📱 ') + genreZh(m.g));
      if (m.c && m.c.length) {
        // 🔴 11-21 排版整改：国家曾「每国一行」竖排，弹窗被拉到十几行高。
        // 改为**横排 chip 流**（flex-wrap），一个国家一格，自动换行 —— 同样的信息，高度减半。
        // 榜型明细（免费/付费/畅销）只在「同国多榜」时保留，且收进 title，不再占正文。
        var MAX_CC = 18;
        var chips = [];
        var items = ccItems(m.r, m.c, m.h);
        var liveN = 0;
        for (var q = 0; q < items.length; q++) if (items[q].info) liveN++;
        var shown = Math.min(items.length, MAX_CC);
        for (var ci = 0; ci < shown; ci++) {
          var it = items[ci];
          var flag = CC_FLAG[it.cc] || '';
          var nm = CC_ZH[it.cc] || it.cc.toUpperCase();
          if (!it.info) {
            // 已掉榜：给历史最好名次，说明「曾经有多强」
            chips.push('<span title="' + (flag ? flag + ' ' : '') + nm + ' 已不在榜' +
              (it.hist ? ' · 历史最好 #' + it.hist : '') +
              '" style="display:inline-block;background:#f1f3f5;color:#8b929b;font-size:10px;' +
              'border-radius:4px;padding:1px 5px;white-space:nowrap">' +
              (flag ? flag + ' ' : '') + nm + (it.hist ? ' <b>#' + it.hist + '</b>' : '') + '</span>');
            continue;
          }
          var detail = it.info.detail.length > 1
            ? ' · ' + it.info.detail.join(' / ')
            : '';
          chips.push('<span title="' + (flag ? flag + ' ' : '') + nm + detail +
              '（名次为最近一次采集快照，非实时）" style="display:inline-block;background:#e6f4ea;' +
              'color:#1f7a43;font-size:10px;border-radius:4px;padding:1px 5px;white-space:nowrap;' +
              'margin:0 3px 3px 0">#' + it.info.best + ' ' +
            (flag ? flag + ' ' : '') + nm + '</span>');
        }
        if (items.length > shown) {
          chips.push('<span style="display:inline-block;background:#fff;color:#8b929b;font-size:10px;' +
            'border:1px dashed #dde2ea;border-radius:4px;padding:1px 5px;white-space:nowrap">' +
            '… 另有 ' + (items.length - shown) + ' 国</span>');
        }
        var ccHead = liveN > 0
          ? '🌍 上榜国家与名次（当前在榜 ' + liveN + ' 国）'
          : '🌍 上榜国家（历史，当前已全部不在榜）';
        infoLine = '<div style="font-size:11px;color:#495057;line-height:1.6;margin-bottom:4px">' +
          (bits.length ? bits.join('<br>') + '<br>' : '') +
          '<span style="color:#6b7280">' + ccHead + '</span><br>' +
          '<span style="display:block;margin-top:2px">' + chips.join('') + '</span></div>';
        infoLine += '<div style="font-size:10px;color:#a3a9b1;margin-bottom:6px">' +
          '名次为最近一次采集快照（非实时），同国多榜取最佳名次</div>';
      } else if (bits.length) {
        infoLine = '<div style="font-size:11px;color:#495057;line-height:1.5;margin-bottom:6px">' +
          bits.join('<br>') + '</div>';
      }
      var html = priceLine + infoLine;
      // 🔴 11-22：截图区按有无动态渲染 —— 无截图时不显示「📱 产品截图」标题，
      //    否则会留下一个空标题（用户会以为加载失败）。
      if (hasShots) {
        html += '<div style="font-size:11px;color:#868e96;margin-bottom:7px">📱 产品截图 · 苹果官方（共 ' +
          m.s.length + ' 张）</div><div class="shotrow">';
        m.s.forEach(function (u) {
          // 🔴 浮层里最多几张图，lazy 会让视口外的图不加载/尺寸晚到，
          //    直接 eager 才能让 fitShots 拿到真实高度。
          html += '<img class="shot" src="' + u + '" alt="产品截图" loading="eager" referrerpolicy="no-referrer">';
        });
        html += '</div>';
      } else {
        html += '<div class="shotempty">该 App 暂无苹果官方截图</div>';
      }
      t.innerHTML = html;
      // 🔴 11-25：横版截图必须占满整行（原来固定 126px 被压成细条）；
      //    晚间追加：判完方向后还要按视口高度分配每张图的高度并重算位置，
      //    否则 2~3 张横图堆叠会把下半段整块裁掉。
      bindShotEvents(t, key);
    }
    t.style.display = 'block';
    moveTip(ev);
  }
  function moveTip(ev) {
    if (ev) lastTipEv = ev;
    if (!tip || tip.style.display === 'none') return;
    var pad = 16, w = tip.offsetWidth, h = tip.offsetHeight;
    var x = ev.clientX + pad, y = ev.clientY + pad;
    if (x + w > window.innerWidth - 8) x = ev.clientX - w - pad;
    if (y + h > window.innerHeight - 8) y = ev.clientY - h - pad;
    // 🔴 11-25：卡片放大后必须双向夹逼，否则横图撑高时底部会被视口裁掉。
    tip.style.left = Math.max(8, Math.min(x, window.innerWidth - w - 8)) + 'px';
    tip.style.top = Math.max(8, Math.min(y, window.innerHeight - h - 8)) + 'px';
  }
  function hideTip() {
    if (!tip) return;
    clearTimeout(hideTimer);
    // 浮层处于「可滚动」状态时，鼠标从链接移到浮层会立刻触发 mouseleave，
    // 若马上隐藏就没法滚着看完剩下的图 → 给 220ms 让 tip.mouseenter 取消。
    if (tip.style.pointerEvents === 'auto') {
      hideTimer = setTimeout(function () {
        if (tip) tip.style.display = 'none';
      }, 220);
      return;
    }
    tip.style.display = 'none';
  }

  // ---- 给单个链接注入图标 + hover ----
  // 🔴 11-25：无官方图标时给首字母占位块，App 列不再出现「整行没有图标」的空白。
  //    补图管线跑起来后这类会趋近于 0，但 Apple 侧确实无图的仍要有可读兜底。
  function insertIcon(a, media, dense) {
    // 🔴 12-02：先清掉可能存在的旧占位块（阶段 1 插的），避免真图与占位块并存。
    //   用 children 遍历而不是 querySelector —— 后者在极简 DOM stub 里返回 null，
    //   会导致清理失效 → 真图与占位块并存（测试里真实发生过）。
    var kids = a.children || [];
    for (var ki = kids.length - 1; ki >= 0; ki--) {
      var kc = kids[ki];
      if (kc && kc.className && String(kc.className).indexOf('app-icon-ph') >= 0) {
        try { a.removeChild(kc); } catch (e) { /* ignore */ }
      }
    }
    // 🔴 12-02：MEDIA 未就绪时也走「占位块」分支（带 data-ph 标记），
    //   MEDIA 到位后由 decorate 阶段 2 原地替换成真图。
    if (MEDIA_READY && media && media.i) {
      var img = document.createElement('img');
      img.src = media.i;
      img.alt = '';
      img.loading = 'lazy';
      img.referrerPolicy = 'no-referrer';
      img.className = 'app-mini-icon';
      img.style.cssText = 'width:20px;height:20px;border-radius:5px;' +
        (dense ? 'flex:none;' : 'vertical-align:-4px;') +
        'margin-right:6px;object-fit:cover;background:#f0f2f5;box-shadow:0 0 0 1px rgba(0,0,0,.05);';
      a.insertBefore(img, a.firstChild);
      return;
    }
    var ph = document.createElement('span');
    ph.className = 'app-icon-ph';
    ph.setAttribute('data-ph', '1');   // 🔴 12-02：标记待升级（MEDIA 到位后换真图）
    ph.textContent = (a.textContent || '').trim().charAt(0) || '·';
    ph.title = '暂无苹果官方图标';
    ph.style.cssText = 'display:inline-flex;align-items:center;justify-content:center;' +
      'width:20px;height:20px;border-radius:5px;flex:none;margin-right:6px;' +
      'background:#eef1f5;color:#8b929b;font-size:11px;font-weight:600;' +
      'box-shadow:0 0 0 1px rgba(0,0,0,.05);' +
      (dense ? '' : 'vertical-align:-4px;');
    a.insertBefore(ph, a.firstChild);
  }

  // 🔴🔴 12-02：MEDIA 到位后，把阶段 1 的占位块升级为完整装饰（真图 + 全部徽章）。
  //   解决的问题：app_media.json 13.7MB（gzip 3.78MB）→ 服务器上行 ~350KB/s
  //   → 浏览器实测要 **10.97 秒**才拿到。旧实现整页装饰都等它
  //   → 这 11 秒里页面一个图标都没有（用户报「logo 和截图加载不出来」）。
  //   现在：boot() 立即插占位块（首屏结构完整）→ MEDIA 到位后原地升级。
  function flushPending() {
    if (!MEDIA_READY || !pending.length) return;
    var list = pending.slice();
    pending.length = 0;
    for (var i = 0; i < list.length; i++) {
      var a = list[i];
      // 🔴 12-02：用 `=== false` 而非 `!a.isConnected`。
      //   真实 DOM 的 isConnected 是 boolean，但极简 DOM stub 里可能是 undefined
      //   → 用真值判断会把**全部**待补链接误判为「已移除」→ 阶段 2 从不执行
      //   → 事件绑不上（这个坑在测试里真实发生过）。
      if (!a || a.isConnected === false) continue;
      try {
        decorate(a);                         // 此时 MEDIA_READY=true → 走完整路径
      } catch (e) {
        // 🔴 12-02：单个 App 装饰异常**不能影响其他**，也不能让
        //   loadMedia 的 then 链挂掉（会连 catch 都进不去 → 全页无 hover）。
        //   兜底：至少把 hover 事件绑上（无图也能出兜底详情卡）。
        try { bindTip(a, a.getAttribute('data-appid'), ''); } catch (e2) { /* ignore */ }
      }
    }
  }

  // 🔴 12-02：抽出 hover 绑定，供阶段 2 补装饰与异常兜底共用。
  function bindTip(a, appId, cc) {
    a.addEventListener('mouseenter', function (ev) { showTip(appId, ev, cc); });
    a.addEventListener('mousemove', moveTip);
    a.addEventListener('mouseleave', hideTip);
  }

  function decorate(a) {
    if (done.has(a)) return;
    var href = a.getAttribute('href') || '';
    // 🔴 11-21：国家标签列的链接本身就是 qimai(appid, cc)，含 'appid/'，
    // 若不跳过就会每个国家标签都注入一整套 App 徽章（图标+付费+价格+分类+🌍N国），
    // 而徽章内容又重复国家信息 → 列被撑开，整张表没法读。
    // 带 data-nodecor 的链接一律不装饰（raw 页国家标签列用）。
    if (a.getAttribute('data-nodecor') !== null) { done.add(a); return; }
    var m = APPID_RE.exec(href);
    if (!m) return;
    var appId = m[1];
    var ccM = CC_RE.exec(href);
    var cc = ccM ? ccM[1] : '';
    var media = MEDIA && MEDIA[appId];
    // 图标/徽章注入前的纯文本 App 名，供无媒体数据时的兜底详情卡使用
    // 🔴 12-02：阶段 2 重跑时**复用阶段 1 捕获的 label**。
    //   阶段 1 已插入占位块（首字母），此时 a.textContent 变成
    //   「T」+「原名」→ 直接重取会把 data-appname 污染成 "TTidy Room!"。
    var label = a.getAttribute('data-appname') ||
                (a.textContent || '').replace(/\s+/g, ' ').trim();
    a.setAttribute('data-appid', appId);
    a.setAttribute('data-appname', label);

    // 🔴🔴 12-02 阶段 1：MEDIA 未就绪 → 只插占位块，**不进 done**。
    //   理由：完整装饰（分类/付费/价格/国家徽章 + hover 绑定）都依赖 media，
    //   占位阶段做了会在 MEDIA 到位后重复/缺失。
    //   → 这里只保证「卡片结构立刻完整」，MEDIA 到位后由 flushPending()
    //     用完整逻辑重跑一遍（那时才 done.add）。
    if (!MEDIA_READY) {
      insertIcon(a, null, !!(a.closest && a.closest('td.name')));
      pending.push(a);
      return;
    }

    done.add(a);
    var inDenseTable = !!(a.closest && a.closest('td.name'));
    // 🔴 11-21 排版整改：raw 页表格是**密集数据表**，不是卡片列表。
    // 行内徽章（付费/价格/二级分类/🌍N国）与同一行的其它列 100% 重复：
    //   付费      ↔ 榜单类型列已有「付费」tag
    //   二级分类  ↔ 分类列已由 writeCat 追加
    //   🌍N国     ↔ 国家标签列已有「🌍 N 国」摘要
    //   价格      ↔ hover 卡片首行已有完整价格
    // 一行 5 个徽章在 300px 列里必然换行 → 行高 94px、有效信息被挤出首屏。
    // 裁定：**密集表格内只保留图标 + hover**，明细一律下沉到 hover 卡片。
    // 判定依据是「链接是否位于表格行内」（td.name / tr > td），非全站一刀切。
    var inDenseTable = !!(a.closest && a.closest('td.name'));
    if (inDenseTable) {
      // 🔴 11-21：密集表格里 .name a 是 inline-flex，图标必须是 flex 兄弟节点
      //    （vertical-align 在 flex 容器里无效）。helper 里 dense=true 走 flex:none。
      insertIcon(a, media, true);
      // 分类列仍要写二级分类（分类列是这信息的唯一去处，不能因省略徽章而丢）
      writeCat(a, media);
      bindTip(a, appId, cc);
      return;
    }

    insertIcon(a, media, false);
    // 付费标记：以「上过付费榜」为准（独立于价格，补全缺价格的付费 App）
    if (media && media.paid) {
      var paidBadge = document.createElement('span');
      paidBadge.className = 'app-paid-badge';
      paidBadge.textContent = '付费';
      paidBadge.title = '该 App 上过 App Store 付费榜，需付费下载';
      paidBadge.style.cssText = 'display:inline-block;margin-left:5px;padding:0 5px;' +
        'background:#fdeceb;color:#c0392b;border:1px solid #f5c6c0;border-radius:5px;' +
        'font-size:10px;line-height:16px;white-space:nowrap;vertical-align:1px;font-weight:700;';
      a.appendChild(paidBadge);
    }
    // 价格：当地标价 + 参考美元换算（有非零价才显示）
    var pr = media && pickPrice(media.p, cc);
    if (pr) {
      var badge = document.createElement('span');
      badge.className = 'app-price-badge';
      badge.textContent = '💰 ' + priceText(pr);
      var want = CC_CUR[(cc || '').toLowerCase()];
      var zone = (pr.cur === want || pr.cur === 'USD')
        ? ((CC_ZH[(cc || '').toLowerCase()] || pr.cur) + '标价')
        : (pr.cur + '区标价(该区无数据,参考)');
      badge.title = '付费 App · ' + zone + ' · 美元按固定参考汇率换算,非实时牌价';
      badge.style.cssText = 'display:inline-block;margin-left:5px;padding:0 5px;' +
        'background:#fff4e5;color:#b45309;border:1px solid #fcd9a8;border-radius:5px;' +
        'font-size:10px;line-height:16px;white-space:nowrap;vertical-align:1px;font-weight:600;';
      a.appendChild(badge);
    }
    // 二级分类徽章（如 🎮 解谜）—— 仅当媒体库有 g 字段
    if (media && media.g) {
      var gBadge = document.createElement('span');
      gBadge.className = 'app-genre-badge';
      gBadge.textContent = (isGameGenre(media.g) ? '🎮 ' : '📱 ') + genreZh(media.g);
      gBadge.style.cssText = 'display:inline-block;margin-left:5px;padding:0 5px;' +
        'background:#eef4ff;color:#3457a6;border:1px solid #c9d8f5;border-radius:5px;' +
        'font-size:10px;line-height:16px;white-space:nowrap;vertical-align:1px;font-weight:600;';
      a.appendChild(gBadge);
    }
    // 上榜国家徽章：≥2 国才显示（单国不标注，避免噪音）
    if (media && media.c && media.c.length >= 2) {
      var cBadge = document.createElement('span');
      cBadge.className = 'app-country-badge';
      var liveN = ccLiveCount(media.r, media.c, media.h);
      // 有榜位数据时显示「当前在榜 N 国」，否则退回历史上榜国数
      cBadge.textContent = (media.r && liveN > 0)
        ? '🌍 ' + liveN + '国'
        : '🌍 ' + media.c.length + '国';
      cBadge.title = '上榜国家与名次（快照口径，非实时）：\n' +
        ccListText(media.r, media.c, '\n', media.h);
      cBadge.style.cssText = 'display:inline-block;margin-left:5px;padding:0 5px;' +
        'background:#eaf7ef;color:#1f7a43;border:1px solid #bfe3cd;border-radius:5px;' +
        'font-size:10px;line-height:16px;white-space:nowrap;vertical-align:1px;font-weight:600;';
      a.appendChild(cBadge);
    }
    // 把二级分类写进本卡片/表格行的分类标签（各页面结构不一，见 writeCat）
    writeCat(a, media);
    // hover 名字或图标都弹截图（图标在 a 内部，冒泡到 a 即可）
    bindTip(a, appId, cc);
  }

  function scan(root) {
    var scope = root && root.querySelectorAll ? root : document;
    var links = scope.querySelectorAll('a[href*="appid/"]');
    for (var i = 0; i < links.length; i++) decorate(links[i]);
  }

  function boot() {
    scan(document);
    // 监听 JS 注入的片段（analysis 壳页 fetch fragments、后续渲染）
    var mo = new MutationObserver(function (muts) {
      for (var i = 0; i < muts.length; i++) {
        var added = muts[i].addedNodes;
        for (var j = 0; j < added.length; j++) {
          var n = added[j];
          if (n.nodeType === 1) {
            if (n.matches && n.matches('a[href*="appid/"]')) decorate(n);
            scan(n);
          }
        }
      }
    });
    mo.observe(document.body || document.documentElement, { childList: true, subtree: true });
    window.addEventListener('scroll', hideTip, { passive: true });
  }

  // 🔴🔴 12-02：boot() 立即跑（不等 MEDIA），loadMedia 独立跑。
  //   旧：loadMedia(boot) → 整页装饰都等 app_media.json 下载完（实测 11 秒）
  //       → 这期间页面零图标 → 用户报「logo 和截图加载不出来」。
  //   新：boot() 先插占位块（首屏结构立刻完整），MEDIA 到位后 upgradeIcons 换真图。
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () {
      boot();
      loadMedia();
    });
  } else {
    boot();
    loadMedia();
  }
})();
