// hover 卡片 + App 图标 专项探针（11-22 第 1 条需求）
//
// 要回答：
//   ① app_hover.js 是否加载成功、decorate() 是否执行过
//   ② 有多少 App 链接带 .app-mini-icon（图标）
//   ③ 鼠标 hover 时 hover 卡片是否生成（.hover-card / .hc 之类）
//   ④ app_media.json 是否加载成功、MEDIA 是否有数据
//   ⑤ 缺图标的 App 是不是因为 media 缺 iconUrl
//
// 用法：node tools/probe_hover_icon.js <url>

const WebSocket = require('ws');
const { spawn } = require('child_process');
const http = require('http');

const PORT = 9361;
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
    '--window-size=1440,900', '--window-position=0,0',
    '--host-resolver-rules=MAP opening.yan.pub:' + LOCAL_PORT + ' 127.0.0.1:' + LOCAL_PORT,
    '--remote-debugging-port=' + PORT, '--user-data-dir=' + (process.env.CHROME_PROFILE || '/tmp/probe_hover_profile'),
    'about:blank',
  ], { stdio: 'ignore' });

  let ver = null;
  for (let i = 0; i < 60; i++) {
    try { ver = await getJSON('/json/version'); if (ver) break; } catch (e) {}
    await new Promise(r => setTimeout(r, 500));
  }
  if (!ver) { console.error('❌ Chrome 未就绪'); ch.kill(); process.exit(2); }

  const list = await getJSON('/json/list');
  const t = (list || []).find(x => x.type === 'page');
  if (!t) { console.error('❌ 无 page target'); ch.kill(); process.exit(2); }

  const ws = new WebSocket(t.webSocketDebuggerUrl, { maxPayload: 200 * 1024 * 1024 });
  await new Promise(r => ws.on('open', r));

  let id = 0; const pend = new Map(); const consoleMsgs = []; const exceptions = [];
  ws.on('message', (m) => {
    const d = JSON.parse(m);
    if (d.method === 'Runtime.consoleAPICalled') {
      consoleMsgs.push((d.params.args || []).map(a => a.value || a.description || '').join(' '));
    }
    if (d.method === 'Runtime.exceptionThrown') {
      exceptions.push(d.params.exceptionDetails.exception?.description || d.params.exceptionDetails.text);
    }
    if (d.id && pend.has(d.id)) {
      const p = pend.get(d.id); pend.delete(d.id);
      d.error ? p.rej(new Error(JSON.stringify(d.error))) : p.res(d.result);
    }
  });
  const cmd = (method, params = {}) => new Promise((res, rej) => {
    const i = ++id; pend.set(i, { res, rej }); ws.send(JSON.stringify({ id: i, method, params }));
  });
  const ev = (m, p) => cmd(m, p);
  async function evalJS(expr) {
    const r = await ev('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true });
    if (r.exceptionDetails) {
      throw new Error('页面内异常: ' + (r.exceptionDetails.exception?.description || r.exceptionDetails.text));
    }
    return (r.result && r.result.value !== undefined) ? r.result.value : null;
  }

  await ev('Page.enable'); await ev('Runtime.enable');
  await ev('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });
  await ev('Page.navigate', { url });
  await new Promise(r => setTimeout(r, 6000));
  await ev('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });

  // 等表格 + app_media.json 就绪
  let ready = false;
  for (let i = 0; i < 40; i++) {
    await new Promise(r => setTimeout(r, 2000));
    const n = await evalJS("document.querySelectorAll('#tbody tr:not(.detail)').length");
    if (n && n > 100) { ready = true; break; }
  }
  if (!ready) { console.error('❌ 表格未渲染'); ch.kill(); process.exit(1); }
  // app_media.json 有 8MB，等下载完
  await new Promise(r => setTimeout(r, 12000));

  const out = await evalJS(`(function(){
    const o = {};
    o.innerWidth = window.innerWidth;
    // ① app_hover.js 脚本是否在页面上
    const scripts = Array.from(document.querySelectorAll('script[src]')).map(s=>s.getAttribute('src'));
    o.hoverScriptSrc = scripts.filter(s=>/hover/i.test(s));
    o.allScriptSrc = scripts;
    // ② App 链接与图标
    const links = Array.from(document.querySelectorAll('a[href*="appid/"]'));
    o.totalAppLinks = links.length;
    o.iconCount = document.querySelectorAll('.app-mini-icon').length;
    o.iconInLink = links.filter(a=>a.querySelector('.app-mini-icon')).length;
    // ③ hover 卡片相关
    o.hoverCardEls = document.querySelectorAll('[class*="hover-card"], [class*="hcard"], #hoverCard, .hc').length;
    o.bodyHoverAttrs = document.body.getAttributeNames().filter(n=>/hover|media|app/i.test(n));
    // ④ app_media.json 是否加载
    o.mediaGlobal = (typeof MEDIA !== 'undefined') ? 'MEDIA global OK' : 'MEDIA undefined';
    o.windowKeys = Object.keys(window).filter(k=>/MEDIA|MEDIA_DATA|APPS/i.test(k));
    o.appsLen = (typeof APPS !== 'undefined' && APPS && APPS.length) ? APPS.length : null;
    // ⑤ 取一个样例链接看它的 HTML 结构
    const a = links[0];
    o.sampleLinkHTML = a ? a.outerHTML.slice(0, 300) : null;
    // ⑥ 分类列内容（看有没有二级分类）
    const catCells = Array.from(document.querySelectorAll('#tbody tr:not(.detail) td.cat, #tbody tr:not(.detail) td:nth-child(4)'));
    o.catCellSample = catCells.slice(0,8).map(c=>c.textContent.trim());
    o.catCellsWithGenre = catCells.filter(c=>/·/.test(c.textContent)).length;
    o.catCellsTotal = catCells.length;
    return JSON.stringify(o);
  })()`);
  console.log('=== 静态检查 ===');
  console.log(JSON.stringify(JSON.parse(out), null, 2));

  // 真实 hover 触发
  const hoverRes = await evalJS(`(async function(){
    const a = document.querySelector('a[href*="appid/"]');
    if (!a) return JSON.stringify({err:'no app link'});
    const r = a.getBoundingClientRect();
    const x = r.left + r.width/2, y = r.top + r.height/2;
    // 用 CDP Input 真实派发 mouseover
    return JSON.stringify({x: Math.round(x), y: Math.round(y), text: a.textContent.trim().slice(0,40)});
  })()`);
  const hp = JSON.parse(hoverRes);
  console.log('\n=== hover 目标 ===');
  console.log(JSON.stringify(hp));

  // 通过 Input.dispatchMouseEvent 真实移动鼠标
  await ev('Input.dispatchMouseEvent', { type: 'mouseMoved', x: hp.x, y: hp.y, buttons: 0 });
  await new Promise(r => setTimeout(r, 300));
  await ev('Input.dispatchMouseEvent', { type: 'mouseMoved', x: hp.x + 2, y: hp.y, buttons: 0 });
  await new Promise(r => setTimeout(r, 2500));

  const after = await evalJS(`(function(){
    const o = {};
    o.hoverCards = document.querySelectorAll('[class*="hover"], [id*="hover"], [class*="hcard"]').length;
    const cand = document.querySelectorAll('body > div');
    o.bodyDivs = Array.from(cand).map(d=>({
      cls: d.className, id: d.id, w: Math.round(d.getBoundingClientRect().width),
      h: Math.round(d.getBoundingClientRect().height),
      disp: getComputedStyle(d).display, txt: (d.textContent||'').trim().slice(0,120)
    })).filter(d=>d.w>50 && d.h>30);
    return JSON.stringify(o);
  })()`);
  console.log('\n=== hover 后 DOM ===');
  console.log(JSON.stringify(JSON.parse(after), null, 2));

  console.log('\n=== console ===');
  consoleMsgs.slice(-15).forEach(m => console.log('  ' + m));
  console.log('\n=== exceptions ===');
  exceptions.slice(-10).forEach(m => console.log('  ' + m));

  ch.kill();
  process.exit(0);
})().catch(e => { console.error('ERR', e.message); process.exit(1); });
