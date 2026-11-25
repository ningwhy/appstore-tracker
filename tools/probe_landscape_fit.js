// 横版截图「看不全」CDP 专项探针（11-25 晚）
//
// 修复前线上基线（视口 900px）：
//   3 张横图 Fresh Today：内容 1171px / 浮层上限 880px → 裁掉 291px，top=8 贴顶
//   3 张竖图 Tidy Room! ：内容 513px，但 bottom=1004 > 900 → 底部切掉 104px
//
// 断言：
//   ① 横图卡片内容不再被裁（scrollHeight <= clientHeight，或明确放开滚动）
//   ② 所有卡片 bottom <= 视口（图片加载后位置已重算）
//   ③ 每张截图都有真实尺寸且完整（object-fit:contain）
//   ④ 未溢出时不放开 pointer-events，不影响页面 hover 其它 App
//
// 用法：node tools/probe_landscape_fit.js [url]
const WebSocket = require('ws');
const { spawn } = require('child_process');
const http = require('http');
const PORT = 9365;
const CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const url = process.argv[2] || 'https://opening.yan.pub/emergence.html';

function getJSON(p) {
  return new Promise((res, rej) => {
    http.get({ host: '127.0.0.1', port: PORT, path: p }, (r) => {
      let d = ''; r.on('data', c => (d += c));
      r.on('end', () => { try { res(JSON.parse(d)); } catch (e) { rej(e); } });
    }).on('error', rej);
  });
}
const sleep = ms => new Promise(r => setTimeout(r, ms));

(async () => {
  const ch = spawn(CHROME, [
    '--headless=new', '--disable-gpu', '--no-sandbox', '--disable-setuid-sandbox',
    '--disable-features=RendererCodeIntegrity', '--disable-dev-shm-usage',
    '--window-size=1440,900', '--window-position=0,0',
    '--remote-debugging-port=' + PORT,
    '--user-data-dir=/tmp/probe_landscape_fit_profile', 'about:blank',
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
    const t0 = (list || []).find(x => x.type === 'page');
    const ws = new WebSocket(t0.webSocketDebuggerUrl, { maxPayload: 50 * 1024 * 1024 });
    await new Promise((r, j) => { ws.on('open', r); ws.on('error', j); });
    let id = 0; const pend = new Map();
    ws.on('message', m => {
      const d = JSON.parse(m);
      if (d.id && pend.has(d.id)) { const p = pend.get(d.id); pend.delete(d.id); clearTimeout(p.timer); d.error ? p.rej(new Error(JSON.stringify(d.error))) : p.res(d.result); }
    });
    ws.on('close', () => { pend.forEach(p => p.rej(new Error('WS closed'))); pend.clear(); });
    const cmd = (method, params = {}) => new Promise((res, rej) => {
      const i = ++id;
      const timer = setTimeout(() => { pend.delete(i); rej(new Error('CDP timeout: ' + method)); }, 60000);
      pend.set(i, { res, rej, timer });
      ws.send(JSON.stringify({ id: i, method, params }));
    });
    const evalJS = async expr => {
      const r = await cmd('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true });
      if (r.exceptionDetails) throw new Error('页面内异常: ' + (r.exceptionDetails.exception ? r.exceptionDetails.exception.description : r.exceptionDetails.text));
      return r.result && r.result.value !== undefined ? r.result.value : null;
    };

    await cmd('Page.enable'); await cmd('Runtime.enable');
    const metrics = { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false };
    await cmd('Emulation.setDeviceMetricsOverride', metrics);
    await cmd('Page.navigate', { url });
    await sleep(9000);
    await cmd('Emulation.setDeviceMetricsOverride', metrics);
    for (let i = 0; i < 30; i++) {
      const n = await evalJS('document.querySelectorAll("a[data-appid]").length');
      if (n > 50) break;
      await sleep(1000);
    }

    const out = await evalJS(`(async function(){
      var o = {viewportH: window.innerHeight, viewportW: window.innerWidth,
               scriptSrc: (document.querySelector('script[src*="app_hover.js"]')||{}).src||'',
               scanned: 0, land: [], port: []};
      var links = Array.prototype.slice.call(document.querySelectorAll('a[data-appid]'));
      o.links = links.length;
      for (var i = 0; i < links.length; i++) {
        if (o.land.length >= 2 && o.port.length >= 2) break;
        var a = links[i];
        var r = a.getBoundingClientRect();
        a.dispatchEvent(new MouseEvent('mouseenter', {clientX: Math.round(r.left)+20, clientY: Math.round(r.top)+10, bubbles:false}));
        var tip = document.getElementById('__appShotTip');
        if (!tip) continue;
        o.scanned++;
        await new Promise(function(res){ setTimeout(res, 900); });
        var t2 = document.getElementById('__appShotTip');
        var imgs = Array.prototype.slice.call(t2.querySelectorAll('img.shot'));
        if (imgs.length < 2) continue;
        var landN = t2.querySelectorAll('img.shot.land').length;
        var box = t2.getBoundingClientRect();
        var rec = {
          appid: a.getAttribute('data-appid'), name: a.getAttribute('data-appname'),
          shotCount: imgs.length, landCount: landN,
          tipH: t2.offsetHeight, scrollH: t2.scrollHeight, clientH: t2.clientHeight,
          top: Math.round(box.top), bottom: Math.round(box.bottom),
          overflowY: getComputedStyle(t2).overflowY,
          pointerEvents: getComputedStyle(t2).pointerEvents,
          shots: imgs.map(function(im){
            var b = im.getBoundingClientRect(), cs = getComputedStyle(im);
            return {w: Math.round(b.width), h: Math.round(b.height),
                    nw: im.naturalWidth, nh: im.naturalHeight,
                    land: im.classList.contains('land'),
                    inlineMaxH: im.style.maxHeight, cssMaxH: cs.maxHeight,
                    fit: cs.objectFit, complete: im.complete};
          })
        };
        if (landN >= 2 && o.land.length < 2) o.land.push(rec);
        else if (landN === 0 && o.port.length < 2) o.port.push(rec);
      }
      return o;
    })()`);

    const checks = [];
    const ok = (name, cond, detail) => checks.push([name, !!cond, detail]);
    const all = (out.land || []).concat(out.port || []);
    const vm = /app_hover\.js\?v=(\d{8}[a-z])/.exec(out.scriptSrc);
    ok('资源版本号 >= 20261125d', !!vm && vm[1] >= '20261125d', out.scriptSrc);
    ok('找到横图样本', (out.land || []).length > 0, 'n=' + (out.land || []).length);
    ok('找到竖图样本', (out.port || []).length > 0, 'n=' + (out.port || []).length);

    for (const s of (out.land || [])) {
      const acceptable = s.scrollH <= s.clientH + 2 || s.overflowY === 'auto';
      ok('横图卡片内容完整（' + s.name + '，' + s.shotCount + ' 张）',
         acceptable,
         'scrollH=' + s.scrollH + ' clientH=' + s.clientH + ' overflowY=' + s.overflowY +
         (s.scrollH > s.clientH + 2 ? ' [可滚动兜底]' : ''));
      ok('横图卡片 bottom 未超视口（' + s.name + '）',
         s.bottom <= out.viewportH + 2, 'bottom=' + s.bottom + ' / vh=' + out.viewportH);
      ok('每张横图都有真实尺寸且完整 contain（' + s.name + '）',
         s.shots.every(x => x.complete && x.nw > 0 && x.nh > 0 && x.h > 0 && x.fit === 'contain'),
         JSON.stringify(s.shots.map(x => x.w + 'x' + x.h)));
      ok('横图已按视口分配 inline max-height（' + s.name + '）',
         s.shots.every(x => !!x.inlineMaxH),
         JSON.stringify(s.shots.map(x => x.inlineMaxH)));
    }
    for (const s of (out.port || [])) {
      ok('竖图卡片 bottom 未超视口（' + s.name + '）',
         s.bottom <= out.viewportH + 2, 'bottom=' + s.bottom + ' / vh=' + out.viewportH);
      ok('竖图未被误缩放（' + s.name + '）',
         s.shots.every(x => x.h > 200 && !x.inlineMaxH),
         JSON.stringify(s.shots.map(x => x.h)));
    }
    ok('无溢出的卡片指针仍穿透，不挡页面链接',
       all.filter(s => s.scrollH <= s.clientH + 2)
          .every(s => s.pointerEvents === 'none'),
       JSON.stringify(all.map(s => s.name + ':' + s.pointerEvents)));

    console.log('\n--- 实测数据 ---');
    console.log(JSON.stringify(out, null, 2));
    console.log('\n--- 断言 ---');
    let bad = 0;
    checks.forEach(([n, c, d]) => { console.log((c ? '✅ ' : '❌ ') + n + '  ' + (d === undefined ? '' : d)); if (!c) bad++; });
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
