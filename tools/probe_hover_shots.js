// hover 卡片放大 + 横图自适应 专项 CDP 探针（11-25）
//
// 回答：
//   ① App 链接是否都注入了图标（含此前缺图的「饥困荒野」）
//   ② hover 后卡片 max-width / 实际宽高是否已经放大
//   ③ 竖图是否 200px、横图 .land 规则是否生效并占满整行
//   ④ 图片方向判定所需的样式规则是否已注入
//
// 用法：node tools/probe_hover_shots.js [url]
// 依赖：本机 Google Chrome + ws（与 tools/probe_hover_icon.js 同款），无需隧道。

const WebSocket = require('ws');
const { spawn } = require('child_process');
const http = require('http');

const PORT = 9363;
const CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const url = process.argv[2] || 'https://opening.yan.pub/raw.html';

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
    '--user-data-dir=/tmp/probe_hover_shots_profile',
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
      const timer = setTimeout(() => { pend.delete(i); rej(new Error('CDP timeout: ' + method)); }, 30000);
      pend.set(i, { res, rej, timer });
      ws.send(JSON.stringify({ id: i, method, params }));
    });
    const evalJS = async (expr) => {
      const r = await cmd('Runtime.evaluate',
        { expression: expr, returnByValue: true, awaitPromise: true });
      if (r.exceptionDetails) {
        throw new Error('页面内异常: ' +
          (r.exceptionDetails.exception ? r.exceptionDetails.exception.description
                                        : r.exceptionDetails.text));
      }
      return (r.result && r.result.value !== undefined) ? r.result.value : null;
    };

    await cmd('Page.enable'); await cmd('Runtime.enable');
    const metrics = { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false };
    // 🔴 setDeviceMetricsOverride 导航后会被重置 → 导航前设 + 导航后补设
    await cmd('Emulation.setDeviceMetricsOverride', metrics);
    await cmd('Page.navigate', { url });
    await sleep(9000);
    await cmd('Emulation.setDeviceMetricsOverride', metrics);

    let ready = false;
    for (let i = 0; i < 40; i++) {
      const n = await evalJS("document.querySelectorAll('a[href*=\"appid/\"]').length");
      const ic = await evalJS("document.querySelectorAll('.app-mini-icon').length");
      if (n > 100 && ic > 50) { ready = true; break; }
      await sleep(1500);
    }
    if (!ready) { console.error('❌ 表格 / 媒体库未就绪'); cleanup(); process.exit(1); }

    const out = await evalJS(`(function(){
      var o = {};
      o.viewport = window.innerWidth;
      var links = Array.prototype.slice.call(document.querySelectorAll('a[href*="appid/"]'));
      o.totalLinks = links.length;
      // 🔴 国家标签列的 qimai 链接也含 appid/，但带 data-nodecor 被跳过装饰；
      //    分母必须是「真正被 decorate 的链接」= a[data-appid]。
      o.decoratedLinks = document.querySelectorAll('a[data-appid]').length;
      o.icons = document.querySelectorAll('.app-mini-icon').length;
      o.placeholders = document.querySelectorAll('.app-icon-ph').length;
      o.scriptSrc = (document.querySelector('script[src*="app_hover.js"]') || {}).src || '';
      var target = links.filter(function(a){ return a.textContent.indexOf('饥困荒野') >= 0; })[0];
      o.foundTarget = !!target;
      o.targetHasIcon = !!(target && target.querySelector('.app-mini-icon'));
      if (target) {
        var r = target.getBoundingClientRect();
        target.dispatchEvent(new MouseEvent('mouseenter', {
          clientX: r.left + 20, clientY: r.top + 10, bubbles: false
        }));
      }
      var tip = document.getElementById('__appShotTip');
      o.tipExists = !!tip;
      if (tip) {
        o.tipDisplay = tip.style.display;
        o.tipMaxWidth = getComputedStyle(tip).maxWidth;
        o.tipWidth = tip.offsetWidth;
        o.tipHeight = tip.offsetHeight;
        var shots = tip.querySelectorAll('img.shot');
        o.shotCount = shots.length;
        o.shotWidths = Array.prototype.map.call(shots, function(im){
          return Math.round(im.getBoundingClientRect().width);
        });
        o.landCount = tip.querySelectorAll('img.shot.land').length;
        var st = document.getElementById('__appShotStyle');
        o.styleRules = st && st.sheet ? st.sheet.cssRules.length : 0;
        o.hasLandRule = !!(st && st.sheet && Array.prototype.some.call(st.sheet.cssRules, function(rr){
          return rr.selectorText && rr.selectorText.indexOf('img.shot.land') >= 0;
        }));
        var row = tip.querySelector('.shotrow');
        if (row) {
          var probe = document.createElement('img');
          probe.className = 'shot land';
          probe.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(
            '<svg xmlns="http://www.w3.org/2000/svg" width="800" height="400"><rect width="800" height="400" fill="#dde"/></svg>');
          row.appendChild(probe);
          o.landProbeWidth = Math.round(probe.getBoundingClientRect().width);
          o.landProbeFlex = getComputedStyle(probe).flex;
          probe.parentNode.removeChild(probe);
        }
      }
      return o;
    })()`);

    const checks = [];
    const ok = (name, cond, detail) => { checks.push([name, !!cond, detail]); };
    // 🔴 别把版本号写死：每次 bump 都会让旧探针误红。只断言「格式合法且未落后」。
    const vm = /app_hover\.js\?v=(\d{8}[a-z])/.exec(out.scriptSrc);
    ok('资源版本号已 bump', !!vm && vm[1] >= '20261125b', out.scriptSrc);
    ok('被装饰的 App 链接普遍有图标或占位',
       out.icons + out.placeholders >= out.decoratedLinks * 0.95,
       'icons=' + out.icons + ' placeholders=' + out.placeholders +
       ' / decorated=' + out.decoratedLinks + ' (all appid links=' + out.totalLinks + ')');
    ok('找到「饥困荒野」', out.foundTarget, String(out.foundTarget));
    ok('饥困荒野已显示 logo', out.targetHasIcon, String(out.targetHasIcon));
    ok('hover 卡片已出现', out.tipExists && out.tipDisplay === 'block',
       out.tipDisplay);
    ok('卡片 max-width 已放大（>420px）',
       parseFloat(out.tipMaxWidth) > 420, out.tipMaxWidth);
    ok('卡片实际宽度 >420px', out.tipWidth > 420, out.tipWidth);
    ok('目标 App 有 3 张截图', out.shotCount === 3, String(out.shotCount));
    ok('竖图宽度 200px（不再是 126px）',
       (out.shotWidths || []).every((w) => w === 200), JSON.stringify(out.shotWidths));
    ok('横图 CSS 规则已注入', out.hasLandRule && out.styleRules >= 4,
       'rules=' + out.styleRules);
    ok('横图占满整行（>400px）', out.landProbeWidth > 400,
       'w=' + out.landProbeWidth + ' flex=' + out.landProbeFlex);

    console.log('\n--- 实测数据 ---');
    console.log(JSON.stringify(out, null, 2));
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
