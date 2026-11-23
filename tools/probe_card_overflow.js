#!/usr/bin/env node
/* probe_card_overflow.js — 卡片内国家列表的溢出/截断检查
 * ============================================================================
 * 截图上看到 VibeShort 卡片的「上榜国家」行末尾出现「#91 沙特 / 当日 52 / 累计 56 国」，
 * 需要确认是**真实 DOM 换行**还是**CSS 溢出裁剪**（后者会静默吞掉国家名）。
 * 同时检查每个 .cc 标签的文字是否被截断（scrollWidth > clientWidth）。
 * ==========================================================================*/
'use strict';
const http = require('http');
const { spawn } = require('child_process');
const fs = require('fs');
const path = require('path');
const os = require('os');

const URL_ = process.argv[2] || 'https://opening.yan.pub/true_opportunity.html';

function getJSON(url) {
  return new Promise((res, rej) => {
    http.get(url, r => { let b = ''; r.on('data', d => b += d); r.on('end', () => { try { res(JSON.parse(b)); } catch (e) { rej(e); } }); })
      .on('error', rej);
  });
}
async function waitPort(port, ms) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) {
    const ok = await new Promise(res => {
      const req = http.get({ host: '127.0.0.1', port, path: '/', timeout: 800 }, r => { r.resume(); res(r.statusCode > 0); });
      req.on('error', () => res(false)); req.on('timeout', () => { req.destroy(); res(false); });
    });
    if (ok) return true;
    await new Promise(r => setTimeout(r, 250));
  }
  return false;
}

(async () => {
  let chromeBin = process.env.CHROME_BIN;
  if (!chromeBin) {
    for (const c of ['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
      '/Applications/Chromium.app/Contents/MacOS/Chromium']) { if (fs.existsSync(c)) { chromeBin = c; break; } }
  }
  const port = 9222 + Math.floor(Math.random() * 400);
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'ovf-'));
  const chrome = spawn(chromeBin, [
    `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`,
    '--headless=new', '--no-sandbox', '--disable-setuid-sandbox',
    '--disable-features=RendererCodeIntegrity', '--window-size=1440,1100',
    '--no-first-run', '--no-default-browser-check',
  ], { stdio: 'ignore' });
  await waitPort(port, 15000);

  const WS = require('ws');
  const list = await getJSON(`http://127.0.0.1:${port}/json/list`);
  const t = list.find(x => x.type === 'page');
  const ws = new WS(t.webSocketDebuggerUrl, { perMessageDeflate: false, maxPayload: 256 * 1024 * 1024 });
  await new Promise((res, rej) => { ws.on('open', res); ws.on('error', rej); });
  let id = 0; const pend = new Map();
  ws.on('message', raw => { let d; try { d = JSON.parse(raw.toString()); } catch (e) { return; } if (d.id && pend.has(d.id)) { const cb = pend.get(d.id); pend.delete(d.id); cb(d); } });
  const cmd = (m, p) => new Promise(res => {
    const i = ++id; const to = setTimeout(() => { pend.delete(i); res({ __timeout: 1 }); }, 25000);
    pend.set(i, d => { clearTimeout(to); res(d); }); ws.send(JSON.stringify({ id: i, method: m, params: p }));
  });
  const evalJS = async (expr) => {
    const r = await cmd('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true });
    if (r.exceptionDetails) return { __err: r.exceptionDetails.exception?.description || r.exceptionDetails.text };
    return { value: r.result?.result?.value };
  };

  await cmd('Page.enable'); await cmd('Runtime.enable');
  await cmd('Page.navigate', { url: URL_ });
  await new Promise(r => setTimeout(r, 6000));

  const out = await evalJS(`(function(){
    var res={};
    // 1) 卡片 .ccrow 是否被 CSS 裁剪
    var ccrows=document.querySelectorAll('#grid .ccrow');
    var clipped=[], overflowRows=[];
    for(var i=0;i<ccrows.length;i++){
      var e=ccrows[i];
      var cs=getComputedStyle(e);
      if(cs.overflow==='hidden'||cs.overflowY==='hidden'||cs.textOverflow==='ellipsis'){
        clipped.push({i:i, overflow:cs.overflow, textOverflow:cs.textOverflow});
      }
      // 内容高度 vs 盒子高度
      if(e.scrollHeight > e.clientHeight+2) overflowRows.push({i:i, sh:e.scrollHeight, ch:e.clientHeight});
    }
    res.ccrowCount=ccrows.length;
    res.clipped=clipped;
    res.overflowRows=overflowRows;
    // 2) 每个 .cc 标签文字是否被截断
    var ccs=document.querySelectorAll('#grid .ccrow .cc');
    var trunc=[];
    for(var j=0;j<ccs.length;j++){
      var e=ccs[j];
      if(e.scrollWidth > e.clientWidth+1) trunc.push({txt:e.textContent, sw:e.scrollWidth, cw:e.clientWidth});
    }
    res.ccCount=ccs.length; res.truncated=trunc;
    // 3) 「当日 N / 累计 M 国」是否完整渲染（没有被裁掉）
    var stats=document.querySelectorAll('#grid .ccrow .lb');
    var statTexts=[];
    for(var k=0;k<stats.length;k++){
      if(/当日/.test(stats[k].textContent||'')) statTexts.push(stats[k].textContent.trim());
    }
    res.statCount=statTexts.length; res.statSample=statTexts.slice(0,4);
    // 4) VibeShort 卡片的完整文本
    var cards=document.querySelectorAll('#grid .app');
    for(var m=0;m<cards.length;m++){
      if(/VibeShort/.test(cards[m].textContent||'')){
        res.vibe=(cards[m].querySelector('.ccrow')||{}).textContent||'';
        res.vibeTail=res.vibe.slice(-120);
        break;
      }
    }
    return JSON.stringify(res);
  })()`);

  if (out.__err) { console.log('❌ ' + out.__err); process.exit(1); }
  const d = JSON.parse(out.value);
  console.log('ccrow 数量:', d.ccrowCount);
  console.log('被 CSS 裁剪的 ccrow:', JSON.stringify(d.clipped));
  console.log('内容高度 > 盒子高度的 ccrow:', JSON.stringify(d.overflowRows));
  console.log('cc 标签总数:', d.ccCount, '| 文字被截断的:', JSON.stringify(d.truncated));
  console.log('「当日/累计」统计块数量:', d.statCount, '样例:', JSON.stringify(d.statSample));
  console.log('VibeShort 卡片末尾:', JSON.stringify(d.vibeTail));

  let fails = 0;
  const ck = (n, ok, det) => { if (!ok) fails++; console.log((ok ? '  ✅ ' : '  ❌ ') + n + (det !== undefined ? ' — ' + JSON.stringify(det) : '')); };
  ck('无 ccrow 被 CSS 裁剪', d.clipped.length === 0, d.clipped);
  ck('无 ccrow 内容溢出盒子', d.overflowRows.length === 0, d.overflowRows);
  ck('无 .cc 标签文字截断', d.truncated.length === 0, d.truncated);
  ck('每张卡片都有「当日/累计」统计', d.statCount === d.ccrowCount, { statCount: d.statCount, ccrowCount: d.ccrowCount });
  console.log(fails ? `\n❌ ${fails} 项失败` : '\n✅ 全部通过');
  try { chrome.kill('SIGKILL'); } catch (e) { }
  process.exit(fails ? 1 : 0);
})().catch(e => { console.error('ERR', e.message); process.exit(1); });
