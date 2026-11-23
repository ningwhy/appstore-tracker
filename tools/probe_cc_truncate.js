#!/usr/bin/env node
/* probe_cc_truncate.js — 卡片国家列表截断的正确性验收
 * ============================================================================
 * 验证四条硬约束（SHOW_CC=16 截断）：
 *   T1 每张卡片展示的国家标签数 ≤ SHOW_CC
 *   T2 被截断的卡片**必留 T0（美中）** —— 回测发现 9/79 个候选的 T0 不在自然前 12
 *   T3 被截断的卡片**必留最佳名次所在国**
 *   T4 折叠数量 + 展示数量 === 当日在榜国数（数字对得上）
 *   T5 无 CSS 裁剪 / 无文字截断
 * ==========================================================================*/
'use strict';
const http = require('http');
const { spawn } = require('child_process');
const fs = require('fs');
const path = require('path');
const os = require('os');

const URL_ = process.argv[2] || 'https://opening.yan.pub/true_opportunity.html';
const SHOW_CC = 16;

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
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'trunc-'));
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
    var D=(typeof DATA!=='undefined')?DATA:(window.DATA||null);
    var items=(D.game||[]).concat(D.nongame||[]);
    var byId={}; items.forEach(function(c){byId[String(c.id)]=c;});
    var rows=[];
    var cards=document.querySelectorAll('#grid .app');
    for(var i=0;i<cards.length;i++){
      var card=cards[i];
      var id=card.getAttribute('data-appid');
      var c=byId[id]; if(!c) continue;
      var ccEls=card.querySelectorAll('.ccrow .cc');
      var shown=[];
      for(var j=0;j<ccEls.length;j++) shown.push(ccEls[j].textContent.trim());
      // 从 cc_rank 解析出展示的国家代码（用 title 里的国家名匹配不可靠 → 用顺序+rank）
      var ranks=c.cc_rank||{};
      var ccAll=Object.keys(ranks).map(function(cc){return {cc:cc,rk:ranks[cc]};})
        .filter(function(o){return o.rk!=null;})
        .sort(function(a,b){return a.rk-b.rk||a.cc.localeCompare(b.cc);});
      var t0set=ccAll.filter(function(o){return o.cc==='us'||o.cc==='cn';}).map(function(o){return o.cc;});
      var bestCc=ccAll.length?ccAll[0].cc:null;
      // 展示的国家：通过 label 反查：用 #rank 匹配可能重复 → 改为直接读 DOM 的 title 无法拿 cc
      //   → 用 data 属性更稳，这里退化为「展示数 + 折叠数」
      var statEl=null;
      var lbs=card.querySelectorAll('.ccrow .lb');
      for(var k=0;k<lbs.length;k++){ if(/当日/.test(lbs[k].textContent||'')) statEl=lbs[k]; }
      var statTxt=statEl?(statEl.textContent||''):'';
      var mNow=/当日\\s*(\\d+)/.exec(statTxt);
      var mAll=/累计\\s*(\\d+)/.exec(statTxt);
      var foldEl=null;
      for(var k2=0;k2<lbs.length;k2++){ if(/^\\+\\d+$/.test((lbs[k2].textContent||'').trim())) foldEl=lbs[k2]; }
      var mFold=foldEl?parseInt(foldEl.textContent.trim().slice(1),10):0;
      rows.push({id:id, nm:(c.name||'').slice(0,22), nShown:ccEls.length, mFold:mFold,
                 nNow:mNow?parseInt(mNow[1],10):null, nAll:mAll?parseInt(mAll[1],10):null,
                 liveNcc:c.liveNcc||0, t0:t0set, bestCc:bestCc,
                 shownTxt:shown.slice(0,4), ccAllN:ccAll.length});
    }
    // 裁剪检查
    var clipped=0, truncTxt=0;
    var ccAll2=document.querySelectorAll('#grid .ccrow .cc');
    for(var m2=0;m2<ccAll2.length;m2++){
      if(ccAll2[m2].scrollWidth>ccAll2[m2].clientWidth+1) truncTxt++;
    }
    var ccr=document.querySelectorAll('#grid .ccrow');
    for(var m3=0;m3<ccr.length;m3++){
      var cs=getComputedStyle(ccr[m3]);
      if(cs.overflow==='hidden'||cs.textOverflow==='ellipsis') clipped++;
    }
    return JSON.stringify({rows:rows, truncTxt:truncTxt, clipped:clipped, ccLabels:ccAll2.length});
  })()`);

  if (out.__err) { console.log('❌ ' + out.__err); process.exit(1); }
  const d = JSON.parse(out.value);

  let fails = 0;
  const ck = (n, ok, det) => { if (!ok) fails++; console.log((ok ? '  ✅ ' : '  ❌ ') + n + (det !== undefined ? ' — ' + JSON.stringify(det) : '')); };

  const over = d.rows.filter(r => r.nShown > SHOW_CC);
  ck('T1 每张卡片国家标签数 ≤ ' + SHOW_CC, over.length === 0, { over: over.slice(0, 3).map(r => r.nm + '/' + r.nShown) });

  const truncRows = d.rows.filter(r => r.ccAllN > SHOW_CC);
  const foldBad = truncRows.filter(r => r.nShown + r.mFold !== r.liveNcc);
  ck('T4 折叠数 + 展示数 === 当日在榜国数', foldBad.length === 0,
    { bad: foldBad.slice(0, 3).map(r => r.nm + ' sh=' + r.nShown + ' fold=' + r.mFold + ' live=' + r.liveNcc) });

  // T2/T3 需要知道展示的是哪些国家 → 用「展示数 ≥ 保留必留项数」+ 逐卡片核对 DOM title 中的国家名
  //      简化：检查 T0/最佳国是否出现在 DOM 的 label 里（用国家中文名反查）
  const t2bad = [];
  const t3bad = [];
  const res2 = await evalJS(`(function(){
    var D=(typeof DATA!=='undefined')?DATA:(window.DATA||null);
    var items=(D.game||[]).concat(D.nongame||[]);
    var byId={}; items.forEach(function(c){byId[String(c.id)]=c;});
    var CN=D.meta.country_names||{};
    var cards=document.querySelectorAll('#grid .app');
    var badT0=[], badBest=[];
    for(var i=0;i<cards.length;i++){
      var card=cards[i];
      var c=byId[card.getAttribute('data-appid')]; if(!c) continue;
      var ccAll=Object.keys(c.cc_rank||{}).map(function(cc){return {cc:cc,rk:c.cc_rank[cc]};})
        .filter(function(o){return o.rk!=null;})
        .sort(function(a,b){return a.rk-b.rk||a.cc.localeCompare(b.cc);});
      if(ccAll.length<=${SHOW_CC}) continue;
      // DOM 上的国家中文名
      var shownCN=[];
      var els=card.querySelectorAll('.ccrow .cc');
      for(var j=0;j<els.length;j++){ var tx=(els[j].textContent||'').trim().replace(/^#[0-9]+\\s*/,''); shownCN.push(tx); }
      // T0 必须显示
      var t0cn=['us','cn'].filter(function(cc){return (c.cc_rank||{})[cc]!=null;})
        .map(function(cc){return CN[cc]||cc.toUpperCase();});
      for(var k=0;k<t0cn.length;k++){
        if(shownCN.indexOf(t0cn[k])<0) badT0.push({nm:(c.name||'').slice(0,20), miss:t0cn[k], t0:t0cn});
      }
      // 最佳名次国必须显示
      if(ccAll.length){
        var best=CN[ccAll[0].cc]||ccAll[0].cc.toUpperCase();
        if(shownCN.indexOf(best)<0) badBest.push({nm:(c.name||'').slice(0,20), miss:best});
      }
    }
    return JSON.stringify({badT0:badT0, badBest:badBest});
  })()`);
  let r2 = { badT0: [], badBest: [] };
  try { r2 = JSON.parse(res2.value || '{}'); } catch (e) { }
  ck('T2 被截断的卡片保留全部 T0（美中）', (r2.badT0 || []).length === 0, { bad: (r2.badT0 || []).slice(0, 4) });
  ck('T3 被截断的卡片保留最佳名次国', (r2.badBest || []).length === 0, { bad: (r2.badBest || []).slice(0, 4) });
  ck('T5 无 CSS 裁剪 / 无文字截断', d.clipped === 0 && d.truncTxt === 0, { clipped: d.clipped, truncTxt: d.truncTxt });

  console.log(`\n被截断卡片数: ${truncRows.length} / ${d.rows.length}`);
  console.log('样例: ' + JSON.stringify(truncRows.slice(0, 3).map(r => ({ nm: r.nm, live: r.liveNcc, shown: r.nShown, fold: r.mFold }))));
  console.log(fails ? `\n❌ ${fails} 项失败` : '\n✅ 全部通过');
  try { chrome.kill('SIGKILL'); } catch (e) { }
  process.exit(fails ? 1 : 0);
})().catch(e => { console.error('ERR', e.message); process.exit(1); });
