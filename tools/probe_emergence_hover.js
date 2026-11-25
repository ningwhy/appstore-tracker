// 新涌现页 hover / qimai 专项 CDP 探针（11-25）
//
// 回答用户反馈「emergence.html 没有详情弹窗，点击跳转的不是 qimai」：
//   ① 所有卡片链接是否都是 www.qimai.cn/app/baseinfo/appid/<id>/country/<cc>
//   ② app_hover.js 是否真的加载并装饰了每一张卡（图标或占位块）
//   ③ 媒体库查不到的 App hover 后是否也能弹出兜底详情卡（本轮核心）
//   ④ 媒体库里有的 App 是否仍走原截图卡（不回归）
//   ⑤ 点击目标 host 确实是七麦
//
// 用法：node tools/probe_emergence_hover.js [url]
// 依赖：本机 Google Chrome + ws（与 tools/probe_hover_shots.js 同款），无需隧道。
const WebSocket = require('ws');
const { spawn } = require('child_process');
const http = require('http');

const PORT = 9364;
const CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const url = process.argv[2] || 'https://opening.yan.pub/emergence.html';

function getJSON(p) {
  return new Promise((res, rej) => {
    http.get({ host: '127.0.0.1', port: PORT, path: p }, (r) => {
      let d = '';
      r.on('data', (c) => (d += c));
      r.on('end', () => { try { res(JSON.parse(d)); } catch (e) { rej(e); } });
    }).on('error', rej);
  });
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const ch = spawn(CHROME, [
    '--headless=new', '--disable-gpu', '--no-sandbox', '--disable-setuid-sandbox',
    '--disable-features=RendererCodeIntegrity', '--disable-dev-shm-usage',
    '--window-size=1440,900', '--window-position=0,0',
    '--remote-debugging-port=' + PORT,
    '--user-data-dir=/tmp/probe_emergence_hover_profile',
    'about:blank',
  ], { stdio: 'ignore' });
  const cleanup = () => { try { ch.kill(); } catch (e) {} };

  try {
    let ver = null;
    for (let i = 0; i < 60; i++) {
      try { ver = await getJSON('/json/version'); if (ver) break; } catch (e) {}
      await sleep(500);
    }
    if (!ver) { console.error('❌ Chrome 未就绪'); cleanup(); process.exit(2); }

    const list = await getJSON('/json/list');
    const t = (list || []).find((x) => x.type === 'page');
    if (!t) { console.error('❌ 无 page target'); cleanup(); process.exit(2); }
    const ws = new WebSocket(t.webSocketDebuggerUrl, { maxPayload: 50 * 1024 * 1024 });
    await new Promise((r, j) => { ws.on('open', r); ws.on('error', j); });
    let id = 0; const pend = new Map();
    ws.on('message', (m) => {
      const d = JSON.parse(m);
      if (d.id && pend.has(d.id)) {
        const p = pend.get(d.id); pend.delete(d.id);
        clearTimeout(p.timer);
        d.error ? p.rej(new Error(JSON.stringify(d.error))) : p.res(d.result);
      }
    });
    ws.on('close', () => { pend.forEach((p) => p.rej(new Error('WS closed'))); pend.clear(); });
    const cmd = (method, params = {}) => new Promise((res, rej) => {
      const i = ++id;
      const timer = setTimeout(() => { pend.delete(i); rej(new Error('CDP timeout: ' + method)); }, 60000);
      pend.set(i, { res, rej, timer });
      ws.send(JSON.stringify({ id: i, method, params }));
    });
    const evalJS = async (expr) => {
      const r = await cmd('Runtime.evaluate',
        { expression: expr, returnByValue: true, awaitPromise: true });
      // 🔴 断言前必须显式查 exceptionDetails，否则页面内异常会被当成 null，
      //    后续断言静默全 0，看起来像「功能没做」而不是「表达式写错了」。
      if (r.exceptionDetails) {
        throw new Error('页面内异常: ' +
          (r.exceptionDetails.exception ? r.exceptionDetails.exception.description
                                        : r.exceptionDetails.text));
      }
      return (r.result && r.result.value !== undefined) ? r.result.value : null;
    };

    await cmd('Page.enable'); await cmd('Runtime.enable');
    const metrics = { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false };
    await cmd('Emulation.setDeviceMetricsOverride', metrics);
    await cmd('Page.navigate', { url });
    await sleep(9000);                       // app_media.json 12MB，新 profile 首次要等
    await cmd('Emulation.setDeviceMetricsOverride', metrics);

    let ready = false;
    for (let i = 0; i < 40; i++) {
      const n = await evalJS('document.querySelectorAll("a.cname").length');
      const d = await evalJS('document.querySelectorAll("a[data-appid]").length');
      if (n > 50 && d >= n) { ready = true; break; }
      await sleep(1500);
    }
    if (!ready) { console.error('❌ 页面 / 媒体库未就绪'); cleanup(); process.exit(1); }

    // 🔴 模板字符串里的正则必须双反斜杠，否则 \d 会被吃掉 → SyntaxError。
    const out = await evalJS(`(async function(){
      var o = {};
      o.title = document.title;
      o.viewport = window.innerWidth;
      var links = Array.prototype.slice.call(document.querySelectorAll('a.cname'));
      o.cardLinks = links.length;
      o.qimaiLinks = links.filter(function(a){ return (a.getAttribute('href')||'').indexOf('https://www.qimai.cn/app/baseinfo/appid/') === 0; }).length;
      o.appleLinks = links.filter(function(a){ return (a.getAttribute('href')||'').indexOf('apps.apple.com') >= 0; }).length;
      o.badPathLinks = links.filter(function(a){ return !/appid\\/\\d+\\/country\\/[a-z]{2}/.test(a.getAttribute('href')||''); }).length;
      o.firstHref = links.length ? links[0].getAttribute('href') : '';
      o.decorated = document.querySelectorAll('a[data-appid]').length;
      o.icons = document.querySelectorAll('.app-mini-icon').length;
      o.placeholders = document.querySelectorAll('.app-icon-ph').length;
      o.scriptSrc = (document.querySelector('script[src*="app_hover.js"]') || {}).src || '';
      var fbEl = document.getElementById('__emergenceFallback');
      o.fallbackTag = !!fbEl;
      var fbData = {};
      try { fbData = JSON.parse(fbEl ? fbEl.textContent : '{}'); }
      catch (e) { o.fallbackError = String(e); }
      o.fallbackCount = Object.keys(fbData).length;

      // 自己再取一次媒体库（app_hover.js 用的是 cache:'default'，这里走 HTTP 缓存）
      var apps = {};
      try { var r = await fetch('app_media.json', { cache: 'default' }); apps = ((await r.json()).apps) || {}; }
      catch (e) { o.mediaFetchError = String(e); }
      o.mediaApps = Object.keys(apps).length;
      var miss = links.filter(function(a){ var m = /appid\\/(\\d+)/.exec(a.getAttribute('href')||''); return m && !apps[m[1]]; });
      var hit  = links.filter(function(a){ var m = /appid\\/(\\d+)/.exec(a.getAttribute('href')||''); return m && !!apps[m[1]]; });
      o.missingMediaLinks = miss.length;
      o.hasMediaLinks = hit.length;

      function hover(a) {
        var r = a.getBoundingClientRect();
        a.dispatchEvent(new MouseEvent('mouseenter', {
          clientX: Math.round(r.left) + 20, clientY: Math.round(r.top) + 10, bubbles: false
        }));
        var tip = document.getElementById('__appShotTip');
        return {
          exists: !!tip,
          display: tip ? tip.style.display : '',
          html: tip ? tip.innerHTML : '',
          text: tip ? tip.textContent : '',   // 已解码文本，避免 esc() 后的字面比较误判
          id: tip ? tip.dataset.id : '',
          maxWidth: tip ? getComputedStyle(tip).maxWidth : ''
        };
      }
      // 🔴 线上媒体库可能已把本页所有 App 补齐（11-25 实测 77/77 有图标）。
      //    「找不到缺失样本」不等于兜底链路坏了 → 主动插一个媒体库查不到的
      //    qimai 链接，让 MutationObserver 装饰后真触发 mouseenter。
      //    优先用 fallback 明细里真实存在、但媒体库没有的 appid，这样连
      //    「机会明细」这段渲染也能一并验到。
      var ghostIds = Object.keys(fbData).filter(function(k){ return !apps[k]; });
      o.ghostFallbackIds = ghostIds.length;
      // 🔴 线上若 244 条明细里的 App 全都在媒体库（实测 0 个缺失），
      //    「带机会明细」那段渲染就没样本可验 → 把第一条真实明细挂到伪造 id 下。
      //    只改浏览器内存里的 DOM，不写服务器，pure 探针行为。
      var realId = Object.keys(fbData)[0];
      if (realId && fbEl && ghostIds.length === 0) {
        var clone = {};
        for (var kk in fbData[realId]) clone[kk] = fbData[realId][kk];
        clone.name = '兜底探针 App';
        fbData['9999999999'] = clone;
        fbEl.textContent = JSON.stringify(fbData);
      }
      var ghostId = ghostIds[0] || '9999999999';
      var ghost = document.createElement('a');
      ghost.setAttribute('href', 'https://www.qimai.cn/app/baseinfo/appid/' + ghostId + '/country/us');
      ghost.textContent = fbData[ghostId] ? fbData[ghostId].name : '兜底探针 App';
      ghost.style.cssText = 'position:fixed;left:12px;top:12px;z-index:1;font-size:14px;';
      document.body.appendChild(ghost);
      await new Promise(function(r){ setTimeout(r, 600); });
      o.ghostId = ghostId;
      o.ghostHasDetail = !!fbData[ghostId];
      o.ghostDecorated = ghost.hasAttribute('data-appid');
      o.fallbackTip = hover(ghost);
      o.fallbackName = ghost.getAttribute('data-appname') || '';
      o.mediaTip = hit.length ? hover(hit[0]) : null;
      o.mediaName = hit.length ? (hit[0].getAttribute('data-appname')||'') : '';
      return o;
    })()`);

    const checks = [];
    const ok = (name, cond, detail) => { checks.push([name, !!cond, detail]); };
    ok('页面是真涌现报告（不是首页占位页）',
       out.title.indexOf('新涌现机会') >= 0 && out.cardLinks > 50, out.title);
    ok('所有卡片链接都是七麦',
       out.qimaiLinks === out.cardLinks && out.appleLinks === 0,
       'qimai=' + out.qimaiLinks + ' / total=' + out.cardLinks + ' / apple=' + out.appleLinks);
    ok('链接含 appid/<id>/country/<cc>（hover 扫描规则可命中）',
       out.badPathLinks === 0, 'bad=' + out.badPathLinks + ' sample=' + out.firstHref);
    const vm = /app_hover\.js\?v=(\d{8}[a-z])/.exec(out.scriptSrc);
    ok('app_hover.js 版本 >= 20261125c', !!vm && vm[1] >= '20261125c', out.scriptSrc);
    ok('每张卡都被装饰', out.decorated >= out.cardLinks,
       'decorated=' + out.decorated + ' / cards=' + out.cardLinks);
    ok('每张卡都有图标或占位块',
       out.icons + out.placeholders >= out.decorated * 0.95,
       'icons=' + out.icons + ' placeholders=' + out.placeholders);
    ok('兜底明细已内联且可解析',
       out.fallbackTag && out.fallbackCount > 200,
       'count=' + out.fallbackCount + (out.fallbackError || ''));
    ok('主动构造的缺失样本已被 hover 组件装饰',
       out.ghostDecorated && !!out.ghostId,
       'ghostId=' + out.ghostId + ' 明细可用=' + out.ghostHasDetail +
       ' 明细里缺媒体=' + out.ghostFallbackIds +
       ' / 本页真实缺失=' + out.missingMediaLinks + ' 有媒体=' + out.hasMediaLinks);
    ok('媒体库缺失的 App hover 真的弹出详情卡',
       !!out.fallbackTip && out.fallbackTip.display === 'block',
       out.fallbackTip ? out.fallbackTip.display : 'no tip');
    ok('兜底卡含 App 名 / 无官方图说明 / 七麦提示' +
       (out.ghostHasDetail ? ' / 机会明细' : ''),
       !!out.fallbackTip && out.fallbackTip.text.indexOf(out.fallbackName) >= 0
       && out.fallbackTip.html.indexOf('媒体库暂无该 App') >= 0
       && out.fallbackTip.html.indexOf('七麦数据详情') >= 0
       && (!out.ghostHasDetail || out.fallbackTip.html.indexOf('当日在榜') >= 0),
       'name=' + out.fallbackName + ' len=' + (out.fallbackTip ? out.fallbackTip.html.length : 0));
    ok('兜底卡 dataset.id 独立于媒体卡',
       !!out.fallbackTip && out.fallbackTip.id.indexOf('fb|') === 0,
       out.fallbackTip ? out.fallbackTip.id : '');
    ok('有媒体的 App 仍走原截图卡（不回归）',
       !!out.mediaTip && out.mediaTip.display === 'block'
       && (out.mediaTip.html.indexOf('产品截图') >= 0 ||
           out.mediaTip.html.indexOf('该 App 暂无苹果官方截图') >= 0)
       && out.mediaTip.html.indexOf('媒体库暂无该 App') < 0,
       'name=' + out.mediaName + ' len=' + (out.mediaTip ? out.mediaTip.html.length : 0));
    ok('浮层仍是放大后的 860px 卡片',
       !!out.mediaTip && parseFloat(out.mediaTip.maxWidth) > 420,
       out.mediaTip ? out.mediaTip.maxWidth : '');

    console.log('\n--- 实测数据（节选）---');
    const brief = Object.assign({}, out);
    if (brief.fallbackTip) brief.fallbackTip = Object.assign({}, brief.fallbackTip,
      { html: brief.fallbackTip.html.slice(0, 260) + '…' });
    if (brief.mediaTip) brief.mediaTip = Object.assign({}, brief.mediaTip,
      { html: brief.mediaTip.html.slice(0, 260) + '…' });
    console.log(JSON.stringify(brief, null, 2));
    console.log('\n--- 断言 ---');
    let bad = 0;
    checks.forEach(([n, c, d]) => {
      console.log((c ? '✅ ' : '❌ ') + n + '  ' + (d === undefined ? '' : d));
      if (!c) bad++;
    });
    console.log('\n通过 ' + (checks.length - bad) + ' / 失败 ' + bad);
    try { ws.close(); } catch (e) {}
    cleanup();
    process.exit(bad ? 1 : 0);
  } catch (e) {
    console.error('❌ 探针异常:', e.message);
    cleanup();
    process.exit(1);
  }
})();
