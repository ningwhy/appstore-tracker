// CDP 页面探针（通用）：打印页面结构、异常、console 输出
// 用法：node probe_page.js <url> [waitMs]
const WebSocket = require('ws');
const { spawn } = require('child_process');
const http = require('http');

const PORT = 9335;
const CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';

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
  const waitMs = Number(process.argv[3] || 12000);
  const ch = spawn(CHROME, [
    '--headless=new', '--disable-gpu', '--no-sandbox', '--disable-setuid-sandbox',
    '--disable-features=RendererCodeIntegrity', '--disable-dev-shm-usage',
    '--host-resolver-rules=MAP opening.yan.pub 127.0.0.1', '--remote-debugging-port=' + PORT, '--user-data-dir=/tmp/probe_page_profile',
    'about:blank',
  ], { stdio: 'ignore' });

  let ver = null;
  for (let i = 0; i < 40; i++) {
    try { ver = await getJSON('/json/version'); break; } catch { await new Promise(r => setTimeout(r, 500)); }
  }
  if (!ver) { console.error('Chrome 未启动'); try { ch.kill('SIGKILL'); } catch {} process.exit(3); }

  const ws = new WebSocket(ver.webSocketDebuggerUrl, { perMessageDeflate: false, maxPayload: 256 * 1024 * 1024 });
  await new Promise((res, rej) => { ws.on('open', res); ws.on('error', rej); });

  let id = 0;
  const pend = new Map();
  const evs = [];
  ws.on('message', (raw) => {
    let m;
    try { m = JSON.parse(raw.toString()); } catch { return; }
    if (m.id && pend.has(m.id)) {
      const { resolve, reject } = pend.get(m.id);
      pend.delete(m.id);
      if (m.error) reject(new Error(JSON.stringify(m.error)));
      else resolve(m.result);
    } else if (m.method) evs.push(m);
  });
  ws.on('close', () => { for (const [, p] of pend) p.reject(new Error('closed')); pend.clear(); });

  const send = (method, params = {}, sessionId) => {
    const i = ++id;
    const payload = { id: i, method, params };
    if (sessionId) payload.sessionId = sessionId;
    return new Promise((resolve, reject) => {
      pend.set(i, { resolve, reject });
      ws.send(JSON.stringify(payload));
      setTimeout(() => { if (pend.has(i)) { pend.delete(i); reject(new Error('timeout ' + method)); } }, 60000);
    });
  };

  const tg = await send('Target.getTargets');
  const page = tg.targetInfos.find((t) => t.type === 'page');
  const att = await send('Target.attachToTarget', { targetId: page.targetId, flatten: true });
  const sid = att.sessionId;
  await send('Page.enable', {}, sid);
  // 🔴 显式设置视口：headless 默认 800px，宽表格会被误判横向溢出
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false }, sid);
  await send('Runtime.enable', {}, sid);
  await send('Network.enable', {}, sid);
  // 服务器 nginx 对直接 IP 访问做了拦截（"Direct IP access is restricted"），
  // 必须带 Host: opening.yan.pub 才能拿到真页面。
  const host = process.env.CDP_HOST || 'opening.yan.pub';
  await send('Page.navigate', { url }, sid);
  await new Promise((r) => setTimeout(r, waitMs));

  const ev = async (e) => {
    const r = await send('Runtime.evaluate', { expression: e, returnByValue: true, awaitPromise: true }, sid);
    if (r.exceptionDetails) {
      const d = r.exceptionDetails;
      const desc = (d.exception && (d.exception.description || d.exception.value)) || d.text;
      return 'EXC: ' + desc;
    }
    return r.result.value;
  };

  console.log('=== 结构 ===');
  for (const [label, expr] of [
    ['tables', "document.querySelectorAll('table').length"],
    ['th', "document.querySelectorAll('th').length"],
    ['thTexts', "Array.prototype.map.call(document.querySelectorAll('th'),function(t){return t.textContent.trim()})"],
    ['tbody tr', "document.querySelectorAll('#tbody tr').length"],
    ['tag-c', "document.querySelectorAll('.tag-c').length"],
    ['tag-c-more', "document.querySelectorAll('.tag-c-more').length"],
    ['loading display', "(document.getElementById('loading')||{}).style ? document.getElementById('loading').style.display : 'N/A'"],
    ['countLine', "(document.getElementById('countLine')||{}).textContent || 'N/A'"],
    ['APPS len', "typeof APPS !== 'undefined' ? APPS.length : 'undefined'"],
  ]) {
    console.log('  ' + label + ':', await ev(expr));
  }

  console.log('=== 可见文本（前 500） ===');
  console.log(await ev("(function(){var c=document.body.cloneNode(true);var sc=c.querySelectorAll('script,style');for(var i=0;i<sc.length;i++)sc[i].remove();return c.textContent.replace(/\\s+/g,' ').slice(0,500)})()"));

  console.log('=== 异常 ===');
  evs.filter((e) => e.method === 'Runtime.exceptionThrown').forEach((e) => {
    const d = e.params.exceptionDetails;
    console.log('  ', (d.exception && d.exception.description) || d.text);
  });

  console.log('=== console ===');
  evs.filter((e) => e.method === 'Runtime.consoleAPICalled').forEach((e) => {
    const args = e.params.args.map((a) => a.value !== undefined ? a.value : a.description);
    console.log('  ', e.params.type, JSON.stringify(args).slice(0, 400));
  });

  ws.close();
  try { ch.kill('SIGKILL'); } catch {}
})().catch((e) => { console.error('FATAL', e.message); process.exit(1); });
