// 筛选器视觉验收：截图（11-22）
// 用法：node tools/shoot_gff.js <url> <outfile> [waitMs]
const WebSocket = require('ws');
const { spawn } = require('child_process');
const http = require('http');
const fs = require('fs');

const PORT = Number(process.env.CDP_PORT || 9801);
const CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const LOCAL_PORT = process.env.LOCAL_PORT || '18911';
const PROFILE = '/tmp/shoot_gff_profile';

function getJSON(p) {
  return new Promise((res, rej) => {
    http.get({ host: '127.0.0.1', port: PORT, path: p }, r => {
      let d = '';
      r.on('data', c => d += c);
      r.on('end', () => { try { res(JSON.parse(d)); } catch (e) { rej(e); } });
    }).on('error', rej);
  });
}

(async () => {
  const url = process.argv[2];
  const out = process.argv[3];
  const waitMs = Number(process.argv[4] || 9000);
  try { fs.rmSync(PROFILE, { recursive: true, force: true }); } catch (e) {}
  const ch = spawn(CHROME, [
    '--headless=new', '--disable-gpu', '--no-sandbox', '--disable-setuid-sandbox',
    '--disable-features=RendererCodeIntegrity', '--disable-dev-shm-usage', '--no-proxy-server',
    '--hide-scrollbars', '--window-size=1440,1100',
    '--remote-debugging-port=' + PORT, '--user-data-dir=' + PROFILE, 'about:blank'
  ].concat(LOCAL_PORT && LOCAL_PORT !== '0'
    ? ['--host-resolver-rules=MAP opening.yan.pub:' + LOCAL_PORT + ' 127.0.0.1:' + LOCAL_PORT]
    : []), { stdio: 'ignore' });

  for (let i = 0; i < 60; i++) {
    try { await getJSON('/json/version'); break; } catch (e) {}
    await new Promise(r => setTimeout(r, 500));
  }
  const list = await getJSON('/json/list');
  const t = (list || []).find(x => x.type === 'page');
  const ws = new WebSocket(t.webSocketDebuggerUrl, { maxPayload: 300 * 1024 * 1024 });
  await new Promise(r => ws.on('open', r));
  let id = 0; const pend = new Map();
  ws.on('message', m => {
    let d; try { d = JSON.parse(m); } catch (e) { return; }
    if (d.id && pend.has(d.id)) { const p = pend.get(d.id); pend.delete(d.id); p(d); }
  });
  const cmd = (m, p) => new Promise(res => {
    const i = ++id;
    const to = setTimeout(() => { pend.delete(i); res({ __timeout: true }); }, 25000);
    pend.set(i, (d) => { clearTimeout(to); res(d); });
    ws.send(JSON.stringify({ id: i, method: m, params: p }));
  });

  await cmd('Page.enable'); await cmd('Runtime.enable');
  await cmd('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1100, deviceScaleFactor: 1, mobile: false });
  await cmd('Page.navigate', { url });
  await new Promise(r => setTimeout(r, waitMs));
  await cmd('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1100, deviceScaleFactor: 1, mobile: false });
  await new Promise(r => setTimeout(r, 1200));

  // 可选：先选一个分类（验证筛选效果）
  const pick = process.env.PICK;
  if (pick) {
    const r = await cmd('Runtime.evaluate', {
      expression: `(function(){
        var sel = document.getElementById('gff-sel');
        if(!sel) return 'no-sel';
        var opts = Array.from(sel.options).filter(function(o){return o.value!=='all';});
        var want = opts.filter(function(o){return o.value==='${pick}'})[0] || opts[0];
        window.__gff.set(want.value);
        return want.value + ' | visible=' + window.__gff.stats().visible;
      })()`, returnByValue: true
    });
    console.log('PICK → ' + (r.result && r.result.result && r.result.result.value));
    await new Promise(r => setTimeout(r, 1200));
  }
  // 可选：滚到指定元素
  const scrollTo = process.env.SCROLL_TO;
  if (scrollTo) {
    await cmd('Runtime.evaluate', { expression: `document.querySelector('${scrollTo}').scrollIntoView({block:'start'})` });
    await new Promise(r => setTimeout(r, 900));
  }
  const shot = await cmd('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false });
  if (shot.result && shot.result.data) {
    fs.writeFileSync(out, Buffer.from(shot.result.data, 'base64'));
    console.log('saved ' + out + ' (' + fs.statSync(out).size + ' B)');
  } else {
    console.error('截图失败: ' + JSON.stringify(shot).slice(0, 200));
  }
  try { ws.close(); } catch (e) {}
  try { ch.kill(); } catch (e) {}
  try { fs.rmSync(PROFILE, { recursive: true, force: true }); } catch (e) {}
  process.exit(0);
})().catch(e => { console.error('ERR', e.message); process.exit(1); });
