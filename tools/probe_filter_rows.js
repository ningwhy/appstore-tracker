// 筛选面板行数专项探针（11-22 CDP 验收：筛选器占 2 行）
//
// 背景：CDP 验收「筛选器占 1 行」FAIL —— .fgroup 的 top 聚类出 2 行
//       （131,131,131,131,132,132,**164**）。
//
// 要回答：
//   ① 哪个 fgroup 掉到第二行？
//   ② 它的内容是什么（哪个筛选器）？
//   ③ 为什么掉下去（宽度不够被挤换行？还是别的布局原因）？
//   ④ 第一行末尾到第二行开头之间有多少 px 空白？
//
// 用法：node tools/probe_filter_rows.js <url>

const WebSocket = require('ws');
const { spawn } = require('child_process');
const http = require('http');

const PORT = 9357;
const CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const LOCAL_PORT = process.env.LOCAL_PORT || '80';

function getJSON(p) {
  return new Promise((res, rej) => {
    http.get({ host: '127.0.0.1', port: PORT, path: p }, (r) => {
      let d = '';
      r.on('data', (c) => (d += c));
      r.on('end', () => { try { res(JSON.parse(d)); } catch (e) { rej(e); } });
    }).on('error', rej);
  });
}

(async () => {
  const url = process.argv[2];
  const ch = spawn(CHROME, [
    '--headless=new', '--disable-gpu', '--no-sandbox', '--disable-setuid-sandbox',
    '--disable-features=RendererCodeIntegrity', '--disable-dev-shm-usage', '--no-proxy-server',
    // 🔴 headless Chrome 的视口：--window-size 是**启动参数**，比 CDP 的
    //    setDeviceMetricsOverride 更可靠（后者在部分版本导航后会被重置回 800px）。
    //    两个都设，且**导航后补设一次** CDP 覆盖，双保险。
    '--window-size=1440,900', '--window-position=0,0',
    '--host-resolver-rules=MAP opening.yan.pub:' + LOCAL_PORT + ' 127.0.0.1:' + LOCAL_PORT,
    '--remote-debugging-port=' + PORT, '--user-data-dir=' + (process.env.CHROME_PROFILE || '/tmp/ch_filter_profile'),
    'about:blank',
  ], { stdio: 'ignore' });

  let ver = null;
  for (let i = 0; i < 40; i++) {
    try { ver = await getJSON('/json/version'); break; } catch (e) { await new Promise(r => setTimeout(r, 500)); }
  }
  const t = (await getJSON('/json/list')).find(x => x.type === 'page');
  const ws = new WebSocket(t.webSocketDebuggerUrl, { maxPayload: 200 * 1024 * 1024 });
  await new Promise(r => ws.on('open', r));

  let id = 0; const pend = new Map();
  ws.on('message', (m) => {
    const d = JSON.parse(m);
    if (d.id && pend.has(d.id)) { pend.get(d.id)(d); pend.delete(d.id); }
  });
  function send(method, params) {
    return new Promise((res) => {
      const mid = ++id;
      pend.set(mid, res);
      ws.send(JSON.stringify({ id: mid, method, params: params || {} }));
    });
  }
  async function evalJS(expr) {
    const r = await send('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true });
    return r.result && r.result.result ? r.result.result.value : null;
  }

  await send('Page.enable');
  await send('Runtime.enable');
  // 🔴 铁律：视口必须在 Page.navigate **之前**设置 —— 导航会重置视口，
  //    放到导航之后设会得到 headless 默认的 800px（clientWidth 756），
  //    然后「筛选器换行」这类**宽度相关断言全部失真**。
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900 });
  await send('Page.navigate', { url });
  // 导航后补设一次（headless 部分版本导航会重置视口）
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });

  let ready = false;
  for (let i = 0; i < 60; i++) {
    await new Promise(r => setTimeout(r, 2000));
    const n = await evalJS("document.querySelectorAll('#tbody tr:not(.detail)').length");
    if (n && n > 100) { ready = true; break; }
  }
  if (!ready) { console.log('❌ 表格未渲染'); ch.kill(); process.exit(1); }
  await new Promise(r => setTimeout(r, 2500));

  const out = await evalJS(`(function(){
    var panel = document.querySelector('.panel');
    if(!panel) return {error:'no .panel'};
    var pr = panel.getBoundingClientRect();
    var row = panel.querySelector('.row');
    var rr = row ? row.getBoundingClientRect() : null;
    // 🔴 视口自检：宽度相关断言的前提。innerWidth 不是 1440 → 断言全部失真。
    var viewportOk = (window.innerWidth === 1440);
    var fg = Array.from(document.querySelectorAll('.panel .row .fgroup')).map(function(g){
      var r=g.getBoundingClientRect();
      return {
        top: Math.round(r.top), left: Math.round(r.left), w: Math.round(r.width), h: Math.round(r.height),
        text: (g.textContent||'').trim().replace(/\\s+/g,' ').slice(0,60),
        cls: g.className,
      };
    }).sort(function(a,b){ return a.left-b.left; });
    // 面板总宽与各组总宽
    var sumW = fg.reduce(function(s,x){ return s+x.w; },0);
    // 面板内的所有直接子元素（看搜索框在哪）
    var kids = Array.from(row ? row.children : []).map(function(el){
      var r=el.getBoundingClientRect();
      return {tag: el.tagName, cls: el.className, top: Math.round(r.top),
              left: Math.round(r.left), w: Math.round(r.width),
              text: (el.textContent||'').trim().replace(/\\s+/g,' ').slice(0,40)};
    }).sort(function(a,b){ return a.top-b.top || a.left-b.left; });
    // 面板 CSS
    var pcs = getComputedStyle(panel);
    return {
      viewportOk: viewportOk, innerWidth: window.innerWidth,
      panel: {w: Math.round(pr.width), h: Math.round(pr.height), display: pcs.display, flexWrap: pcs.flexWrap, gap: pcs.gap},
      row: rr ? {w: Math.round(rr.width), h: Math.round(rr.height)} : null,
      fgroupCount: fg.length, sumGroupWidth: sumW, rowWidth: rr?Math.round(rr.width):null,
      fgroups: fg, rowChildren: kids,
    };
  })()`);

  console.log(JSON.stringify(out, null, 2));
  ws.close();
  ch.kill();
  process.exit(0);
})().catch(e => { console.error('ERR', e.message); process.exit(1); });
