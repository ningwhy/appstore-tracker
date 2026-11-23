#!/usr/bin/env node
/* shoot_tags.js — 标签行 + 折叠视觉截图（11-23 13:40）
 * 用法：
 *   BASE=http://opening.yan.pub:18933 node tools/shoot_tags.js
 *   截图落在 tools/_shot_tags_*.png
 */
'use strict';
const http = require('http'); const { spawn } = require('child_process');
const fs = require('fs'); const path = require('path'); const os = require('os');
const BASE = process.env.BASE || 'http://opening.yan.pub:18933';
const OUT = path.join(__dirname, '_shot_tags');
function getJSON(u) { return new Promise((res, rej) => { http.get(u, r => { let b = ''; r.on('data', d => b += d); r.on('end', () => { try { res(JSON.parse(b)); } catch (e) { rej(e); } }); }).on('error', rej); }); }
async function waitPort(port, ms) { const t0 = Date.now(); while (Date.now() - t0 < ms) { const ok = await new Promise(res => { const req = http.get({ host: '127.0.0.1', port, path: '/', timeout: 800 }, r => { r.resume(); res(r.statusCode > 0); }); req.on('error', () => res(false)); req.on('timeout', () => { req.destroy(); res(false); }); }); if (ok) return true; await new Promise(r => setTimeout(r, 250)); } return false; }
(async () => {
  let chromeBin = process.env.CHROME_BIN;
  if (!chromeBin) { for (const c of ['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', '/Applications/Chromium.app/Contents/MacOS/Chromium']) if (fs.existsSync(c)) { chromeBin = c; break; } }
  if (!chromeBin) { console.log('❌ 无 Chrome'); process.exit(2); }
  const port = 9222 + Math.floor(Math.random() * 500);
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'gffshoot-'));
  const chrome = spawn(chromeBin, [`--remote-debugging-port=${port}`, `--user-data-dir=${profile}`, '--headless=new', '--no-sandbox', '--disable-setuid-sandbox', '--disable-features=RendererCodeIntegrity', '--window-size=1440,1400', '--no-first-run', '--no-default-browser-check', '--host-resolver-rules=MAP opening.yan.pub:18933 127.0.0.1:18933'], { stdio: 'ignore' });
  await waitPort(port, 15000);
  const WS = require('ws'); let ws, id = 0; const pend = new Map();
  const list = await getJSON(`http://127.0.0.1:${port}/json/list`); let t = list.find(x => x.type === 'page');
  if (!t) { await getJSON(`http://127.0.0.1:${port}/json/new?about:blank`).catch(() => {}); t = (await getJSON(`http://127.0.0.1:${port}/json/list`)).find(x => x.type === 'page'); }
  ws = new WS(t.webSocketDebuggerUrl, { perMessageDeflate: false, maxPayload: 256 * 1024 * 1024 });
  await new Promise((res, rej) => { ws.on('open', res); ws.on('error', rej); });
  ws.on('message', raw => { let d; try { d = JSON.parse(raw.toString()); } catch (e) { return; } if (d.id && pend.has(d.id)) { const cb = pend.get(d.id); pend.delete(d.id); cb(d); } });
  ws.on('close', () => { for (const [, cb] of pend) cb({ __closed: true }); pend.clear(); });
  function cmd(m, p) { return new Promise((res) => { const i = ++id; const to = setTimeout(() => { pend.delete(i); res({ __timeout: true }); }, 30000); pend.set(i, d => { clearTimeout(to); res(d); }); try { ws.send(JSON.stringify({ id: i, method: m, params: p })); } catch (e) { clearTimeout(to); pend.delete(i); res({}); } }); }
  const evalJS = async (e) => { const r = await cmd('Runtime.evaluate', { expression: e, returnByValue: true, awaitPromise: true }); if (r.exceptionDetails) return { __err: r.exceptionDetails.exception?.description || r.exceptionDetails.text }; return { value: r.result?.result?.value }; };
  await cmd('Page.enable'); await cmd('Runtime.enable');
  await cmd('Page.navigate', { url: `${BASE}/true_opportunity.html` });
  await new Promise(r => setTimeout(r, 4000));

  async function shot(name, clip) {
    // 🔴 clip 坐标必须是**文档坐标**（getBoundingClientRect 是视口坐标，
    //    scroll 后两者会错位 → 截出空白）。用 captureBeyondViewport 配合文档坐标。
    const r = await cmd('Page.captureScreenshot', {
      format: 'png', captureBeyondViewport: true,
      ...(clip ? { clip: { ...clip, scale: 2 } } : {})
    });
    if (!r.result?.data) { console.log('  ❌ 截图失败', name); return null; }
    const f = `${OUT}_${name}.png`;
    fs.writeFileSync(f, Buffer.from(r.result.data, 'base64'));
    console.log('  ✅', f);
    return f;
  }
  // 文档坐标 = 视口坐标 + 滚动量
  const docBox = async (sel) => evalJS(`(function(){
    var e=${sel};
    if(!e) return null;
    var r=e.getBoundingClientRect();
    return JSON.stringify({x:Math.max(0,r.x+window.scrollX-10), y:Math.max(0,r.y+window.scrollY-10),
      width:Math.min(r.width+20,1400), height:Math.min(r.height+20,900)});
  })()`);

  // ① 收起态：前 2 张卡（游戏侧）
  await evalJS(`(function(){
    var cards=document.querySelectorAll('.app');
    var c=cards[0];
    if(c) c.scrollIntoView({block:'start'});
    return true;
  })()`);
  await new Promise(r => setTimeout(r, 600));
  const box1 = await docBox("document.querySelectorAll('.app')[0]");
  if (box1.value) await shot('collapsed', JSON.parse(box1.value));

  // ② 展开态：点开第一张的 details
  await evalJS(`(function(){
    var b=document.querySelector('.app .scorebox .stoggle');
    if(b){ b.click(); b.closest('.scorebox').scrollIntoView({block:'center'}); }
    return true;
  })()`);
  await new Promise(r => setTimeout(r, 700));
  const box2 = await docBox("document.querySelectorAll('.app')[0]");
  if (box2.value) await shot('expanded', JSON.parse(box2.value));

  // ③ 非游戏侧整页（标签最多的卡）
  await evalJS(`(function(){
    var bs=document.querySelectorAll('.app .scorebox .stoggle');
    for(var i=0;i<bs.length;i++){ if(bs[i].closest('.scorebox').classList.contains('open')) bs[i].click(); }
    // 切到非游戏 tab
    var tabs=document.querySelectorAll('.tab');
    for(var i=0;i<tabs.length;i++){ if(/非游戏/.test(tabs[i].textContent)) { tabs[i].click(); break; } }
    return true;
  })()`);
  await new Promise(r => setTimeout(r, 900));
  await evalJS(`window.scrollTo(0,0); true`);
  await new Promise(r => setTimeout(r, 500));
  const box3 = await evalJS(`(function(){
    var cards=document.querySelectorAll('.app');
    if(!cards.length) return null;
    var best=cards[0], bn=-1;
    for(var i=0;i<cards.length;i++){ var n=cards[i].querySelectorAll('.tags .tag').length; if(n>bn){bn=n;best=cards[i];} }
    best.setAttribute('data-shot','1');
    var r=best.getBoundingClientRect();
    return JSON.stringify({x:Math.max(0,r.x+window.scrollX-10),y:Math.max(0,r.y+window.scrollY-10),
      width:Math.min(r.width+20,1400),height:Math.min(r.height+20,900),tags:bn});
  })()`);
  if (box3.value) {
    const b3 = JSON.parse(box3.value);
    console.log('  非游戏侧标签最多卡：' + b3.tags + ' 个标签');
    await shot('nongame_max', { x: b3.x, y: b3.y, width: b3.width, height: b3.height });
  }

  try { chrome.kill(); } catch (e) {}
  process.exit(0);
})();
