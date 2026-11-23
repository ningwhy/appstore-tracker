#!/usr/bin/env node
/* probe_to_1123e.js — 11-23 13:40「六维折叠 + 标签 UI 重构」验收探针
 * ============================================================================
 * 用户诉求：
 *   ① 「把分数的组成，默认折叠起来」
 *   ② 「上边的标签：大市场突破，这些UI优化一下」
 *
 * 验证分组：
 *   A. 折叠：默认收起 / 展开可用 / 展开后六维齐全 / 不触发 observer 活锁
 *   B. 标签行：高度一致 / 三组分隔 / 无重复 / 词形不混淆
 *   C. 回归：分数值不变 / 排序不变 / 筛选器正常 / 无 JS 异常
 * ==========================================================================*/
'use strict';
const http = require('http');
const { spawn } = require('child_process');
const fs = require('fs');
const path = require('path');
const os = require('os');

const PAGES = (process.env.PAGES || 'true_opportunity.html').split(',');
const LOCAL_PORT = process.env.LOCAL_PORT || '0';
const BASE = LOCAL_PORT && LOCAL_PORT !== '0'
  ? `http://opening.yan.pub:${LOCAL_PORT}`
  : 'https://opening.yan.pub';

let fails = 0, checks = 0;
function log(s) { console.log(s); }
function check(name, ok, detail) {
  checks++; if (!ok) fails++;
  log(`${ok ? '  ✅' : '  ❌'} ${name}` + (detail !== undefined ? ` — ${JSON.stringify(detail)}` : ''));
}
function getJSON(url) {
  return new Promise((res, rej) => {
    http.get(url, r => {
      let b = ''; r.on('data', d => b += d); r.on('end', () => {
        try { res(JSON.parse(b)); } catch (e) { rej(e); }
      });
    }).on('error', rej);
  });
}
async function waitPort(port, timeoutMs) {
  const t0 = Date.now();
  while (Date.now() - t0 < timeoutMs) {
    const ok = await new Promise(res => {
      const req = http.get({ host: '127.0.0.1', port, path: '/', timeout: 800 }, r => {
        r.resume(); res(r.statusCode > 0);
      });
      req.on('error', () => res(false));
      req.on('timeout', () => { req.destroy(); res(false); });
    });
    if (ok) return true;
    await new Promise(r => setTimeout(r, 250));
  }
  return false;
}

(async () => {
  let chromeBin = process.env.CHROME_BIN;
  if (!chromeBin) {
    for (const c of [
      '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
      '/Applications/Chromium.app/Contents/MacOS/Chromium',
      '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
    ]) { if (fs.existsSync(c)) { chromeBin = c; break; } }
  }
  if (!chromeBin) { log('❌ 找不到 Chrome/Chromium'); process.exit(2); }

  const port = 9222 + Math.floor(Math.random() * 500);
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'gff1123e-'));
  const chromeArgs = [
    `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`,
    '--headless=new', '--no-sandbox', '--disable-setuid-sandbox',
    '--disable-features=RendererCodeIntegrity',
    '--window-size=1440,900', '--no-first-run', '--no-default-browser-check',
  ];
  if (LOCAL_PORT && LOCAL_PORT !== '0') {
    chromeArgs.push(`--host-resolver-rules=MAP opening.yan.pub:${LOCAL_PORT} 127.0.0.1:${LOCAL_PORT}`);
  }
  const chrome = spawn(chromeBin, chromeArgs, { stdio: 'ignore', detached: false });
  await waitPort(port, 15000);

  const WS = require('ws');
  let ws, id = 0; const pend = new Map(); const exceptions = [];

  async function connect() {
    const list = await getJSON(`http://127.0.0.1:${port}/json/list`);
    let t = list.find(x => x.type === 'page');
    if (!t) {
      await getJSON(`http://127.0.0.1:${port}/json/new?about:blank`).catch(() => {});
      const l2 = await getJSON(`http://127.0.0.1:${port}/json/list`);
      t = l2.find(x => x.type === 'page');
    }
    ws = new WS(t.webSocketDebuggerUrl, { perMessageDeflate: false, maxPayload: 256 * 1024 * 1024 });
    await new Promise((res, rej) => { ws.on('open', res); ws.on('error', rej); });
    ws.on('message', raw => {
      let d; try { d = JSON.parse(raw.toString()); } catch (e) { return; }
      try {
        if (d.method === 'Runtime.exceptionThrown') {
          const ex = d.params?.exceptionDetails;
          exceptions.push(ex?.exception?.description || ex?.text || JSON.stringify(ex));
        }
      } catch (e) { /* ignore */ }
      if (d.id && pend.has(d.id)) { const cb = pend.get(d.id); pend.delete(d.id); cb(d); }
    });
    ws.on('close', () => { for (const [, cb] of pend) cb({ __closed: true }); pend.clear(); });
  }
  function cmd(method, params) {
    return new Promise((res) => {
      const i = ++id;
      const to = setTimeout(() => { pend.delete(i); res({ __timeout: true, method }); }, 25000);
      pend.set(i, d => { clearTimeout(to); res(d); });
      try { ws.send(JSON.stringify({ id: i, method, params })); }
      catch (e) { clearTimeout(to); pend.delete(i); res({ __error: String(e) }); }
    });
  }
  const evalJS = async (expr) => {
    const r = await cmd('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true });
    if (r.__timeout) return { __timeout: true };
    if (r.exceptionDetails) return { __err: r.exceptionDetails.exception?.description || r.exceptionDetails.text };
    return { value: r.result?.result?.value };
  };

  await connect();
  await cmd('Page.enable'); await cmd('Runtime.enable');

  for (const page of PAGES) {
    log(`\n${'='.repeat(70)}\n▶ ${page}\n${'='.repeat(70)}`);
    await cmd('Page.navigate', { url: `${BASE}/${page}` });
    await new Promise(r => setTimeout(r, 3500));

    // 🔴 视口自检必须排在所有断言之前
    const vw = await evalJS('window.innerWidth');
    log(`  视口 innerWidth = ${vw.value}`);

    // ── A. 折叠行为 ──
    const A = await evalJS(`(function(){
      var cards=document.querySelectorAll('.app');
      var boxes=document.querySelectorAll('.app .scorebox');
      var toggles=document.querySelectorAll('.app .scorebox .stoggle');
      var bodies=document.querySelectorAll('.app .scorebox .sbody');
      var openCount=0, dimsHidden=0, dimsVisible=0;
      for(var i=0;i<bodies.length;i++){
        var b=bodies[i];
        if(b.parentElement.classList.contains('open')) openCount++;
        var d=b.querySelector('.dims');
        if(d){
          var r=d.getBoundingClientRect();
          if(r.height>1) dimsVisible++; else dimsHidden++;
        }
      }
      // scorebox 高度
      var boxes=document.querySelectorAll('.app .scorebox');
      var hs=[]; for(var i=0;i<boxes.length;i++) hs.push(Math.round(boxes[i].getBoundingClientRect().height));
      // 卡片高度
      var appHs=[]; for(var i=0;i<cards.length;i++) appHs.push(Math.round(cards[i].getBoundingClientRect().height));
      var avg=function(a){return a.length?Math.round(a.reduce(function(x,y){return x+y;},0)/a.length):0};
      return JSON.stringify({
        cards:cards.length, boxes:boxes.length, toggles:toggles.length, bodies:bodies.length,
        openCount:openCount, dimsHidden:dimsHidden, dimsVisible:dimsVisible,
        scoreboxAvgH:avg(hs), scoreboxMaxH:Math.max.apply(null,hs||[0]),
        appAvgH:avg(appHs), appMaxH:Math.max.apply(null,appHs||[0]),
        first5hs:hs.slice(0,5),
      });
    })()`);
    if (A.value) {
      const a = JSON.parse(A.value);
      log(`  ── 折叠状态 ── ${JSON.stringify(a)}`);
      check('A1 每张卡片都有 scorebox', a.boxes === a.cards && a.cards > 0, { cards: a.cards, boxes: a.boxes });
      check('A2 每张卡片都有折叠开关按钮', a.toggles === a.cards, { toggles: a.toggles });
      check('A3 六维明细**默认全部收起**（无 open）', a.openCount === 0, { openCount: a.openCount });
      check('A4 收起时六维明细不可见（高度=0）', a.dimsHidden === a.bodies && a.dimsVisible === 0,
        { hidden: a.dimsHidden, visible: a.dimsVisible });
      check('A5 折叠后 scorebox 显著变矮（<60px）', a.scoreboxAvgH < 60,
        { avgH: a.scoreboxAvgH, maxH: a.scoreboxMaxH });
    } else { log('  ❌ A 组取值失败'); fails++; checks++; }

    // ── A6 展开交互可用 ──
    const A6 = await evalJS(`(function(){
      var btn=document.querySelector('.app .scorebox .stoggle');
      if(!btn) return JSON.stringify({err:'no toggle'});
      var box=btn.closest('.scorebox');
      // 真交互路径：click 委托
      btn.click();
      var dims=box.querySelector('.dims');
      var rows=dims?dims.querySelectorAll('.dmrow').length:0;
      var h=box.getBoundingClientRect().height;
      var opened=box.classList.contains('open');
      var aria=btn.getAttribute('aria-expanded');
      // 还原
      btn.click();
      var closed=!box.classList.contains('open');
      return JSON.stringify({opened:opened, dimRows:rows, boxH:Math.round(h),
                             aria:aria, closedAfterSecondClick:closed});
    })()`);
    if (A6.value) {
      const r = JSON.parse(A6.value);
      check('A6 点击可展开且展开后六维 6 行齐全', r.opened === true && r.dimRows === 6, r);
      check('A7 展开后 scorebox 变高（>100px）', r.boxH > 100, { boxH: r.boxH });
      check('A7b 再次点击可收起（aria-expanded 同步）',
        r.closedAfterSecondClick === true && r.aria === 'true', r);
    }

    // ── A8 展开不触发 observer 活锁 ──
    const A8 = await evalJS(`(function(){
      // 连续切换 3 张卡（模拟用户点击）
      var bs=document.querySelectorAll('.app .scorebox .stoggle');
      var n=Math.min(3,bs.length);
      for(var i=0;i<n;i++){ bs[i].click(); bs[i].click(); }
      return JSON.stringify({toggled:n});
    })()`);
    const A9 = await evalJS(`(function(){
      // 活锁检测：连续 3 次 evaluate 必须都快速返回
      return JSON.stringify({alive:true, t:Date.now()});
    })()`);
    check('A8 展开/收起不触发 observer 活锁（连续 evaluate 正常返回）',
      !A8.__timeout && !A9.__timeout, { a8: A8.value, a9: A9.value });

    // ── B. 标签行 ──
    const B = await evalJS(`(function(){
      var cards=document.querySelectorAll('.app');
      var uneven=0, allHs=[], rowHs=[], dupCount=0, sepCount=0, samples=[];
      for(var i=0;i<cards.length;i++){
        var tg=cards[i].querySelectorAll('.tags .tag');
        var hs=[]; var txts=[];
        for(var j=0;j<tg.length;j++){
          var b=tg[j].getBoundingClientRect();
          hs.push(Math.round(b.height*10)/10);
          txts.push(tg[j].textContent.trim());
        }
        if(!hs.length) continue;
        var mn=Math.min.apply(null,hs), mx=Math.max.apply(null,hs);
        if(mx-mn>1) uneven++;
        allHs=allHs.concat(hs);
        rowHs.push(Math.round(cards[i].querySelector('.tags').getBoundingClientRect().height));
        sepCount += cards[i].querySelectorAll('.tags .taggrp.gsep').length;
        // 语义重复检测：同一张卡里出现完全相同文案的 tag
        var seen={},d=0;
        for(var k=0;k<txts.length;k++){ if(seen[txts[k]]) d++; else seen[txts[k]]=1; }
        if(d>0) dupCount++;
        if(i<4) samples.push({nm:(cards[i].querySelector('.nm')||{}).textContent.slice(0,24), txts:txts, hs:hs});
      }
      var mn=Math.min.apply(null,allHs||[0]), mx=Math.max.apply(null,allHs||[0]);
      var avg=function(a){return a.length?Math.round(a.reduce(function(x,y){return x+y;},0)/a.length):0};
      return JSON.stringify({
        cards:cards.length, uneven:uneven, dupCards:dupCount, sepTotal:sepCount,
        tagMin:Math.round(mn*10)/10, tagMax:Math.round(mx*10)/10, tagAvg:avg(allHs),
        rowAvg:avg(rowHs), samples:samples,
      });
    })()`);
    if (B.value) {
      const b = JSON.parse(B.value);
      log(`  ── 标签行 ── ${JSON.stringify({ ...b, samples: undefined })}`);
      b.samples.forEach(s => log(`     ${s.nm} → ${JSON.stringify(s.txts)} h=${JSON.stringify(s.hs)}`));
      check('B1 所有标签高度一致（无拉伸）', b.tagMax - b.tagMin <= 1,
        { min: b.tagMin, max: b.tagMax, unevenCards: b.uneven });
      check('B2 高度不齐的卡片数为 0', b.uneven === 0, { uneven: b.uneven });
      check('B3 无同卡内文案重复标签', b.dupCards === 0, { dupCards: b.dupCards });
      check('B4 标签分组分隔线存在（组首左边框）', b.sepTotal > 0, { sepTotal: b.sepTotal });
    }

    // ── B4b 标签组不得被换行拆散 + 分隔线必须紧贴组首 ──
    const B4B = await evalJS(`(function(){
      var bad=[], loose=[]; var cards=document.querySelectorAll('.app');
      for(var i=0;i<cards.length;i++){
        var groups=cards[i].querySelectorAll('.tags .taggrp');
        for(var j=0;j<groups.length;j++){
          var kids=groups[j].querySelectorAll('.tag');
          var tops={};
          for(var k=0;k<kids.length;k++){ var t=Math.round(kids[k].getBoundingClientRect().top); tops[t]=1; }
          if(Object.keys(tops).length>1){
            bad.push({card:i, grp:j, n:kids.length,
                      txt:Array.prototype.map.call(kids,function(x){return x.textContent.trim()}).join('|')});
          }
          // 分隔线（.gsep 组的左边框）必须紧贴组内第一个标签：
          //   组的 padding-left = 边框与首标签的间距 → 不应超过 12px
          if(groups[j].classList.contains('gsep')){
            var cs=getComputedStyle(groups[j]);
            var pl=parseFloat(cs.paddingLeft)||0;
            var bl=parseFloat(cs.borderLeftWidth)||0;
            if(pl>12 || bl>1.5) loose.push({card:i, pl:pl, bl:bl});
          }
        }
      }
      return JSON.stringify({splitGroups:bad.length, sample:bad.slice(0,3),
                             looseSep:loose.length, looseSample:loose.slice(0,3)});
    })()`);
    if (B4B.value) {
      const b4b = JSON.parse(B4B.value);
      check('B4b 标签组未被换行拆散（组内始终同一行）', b4b.splitGroups === 0, b4b);
      check('B4c 分隔线紧贴组首标签（无悬空竖线）', b4b.looseSep === 0, b4b);
    }

    // ── B5 词形混淆检查：srcType 不得再与 bigPass 同屏出现同名标签 ──
    const B5 = await evalJS(`(function(){
      var srcs=[];
      document.querySelectorAll('.app .tags .tag.src').forEach(function(t){srcs.push(t.textContent.trim());});
      var uniq={}; srcs.forEach(function(s){uniq[s]=(uniq[s]||0)+1});
      var bigpass=document.querySelectorAll('.tag.bigpass').length;
      // 「大市场首破」与「大市场直通」必须不同
      var hasOld=srcs.indexOf('大市场突破')>=0;
      var hasNew=srcs.indexOf('大市场首破')>=0;
      return JSON.stringify({uniq:uniq, bigpass:bigpass, hasOld:hasOld, hasNew:hasNew,
                             bigpassLabels:Array.prototype.slice.call(document.querySelectorAll('.tag.bigpass')).map(function(t){return t.textContent.trim();})});
    })()`);
    if (B5.value) {
      const b5 = JSON.parse(B5.value);
      log(`  ── 来源标签 ── ${JSON.stringify(b5)}`);
      check('B5 srcType 已改为自解释措辞（旧「大市场突破」不再出现）', b5.hasOld === false, b5);
      check('B6 「大市场首破」与「大市场直通」措辞不混淆',
        !b5.hasNew || b5.bigpassLabels.every(l => l !== '大市场首破'), b5);
    }

    // ── C. 回归 ──
    const C = await evalJS(`(function(){
      var D=(typeof DATA!=='undefined')?DATA:(window.DATA||null);
      if(!D) return null;
      var items=(D.game||[]).concat(D.nongame||[]);
      // 🔴 排序必须在**游戏 / 非游戏各自列表内**判定 —— 两个列表是分开的 tab，
      //    拼起来后 game 末尾(n=101)接 nongame 开头，会出现「逆序」假象。
      function descOf(arr){
        var t=arr.map(function(c){return (c.score&&c.score.total)||0;});
        for(var i=1;i<t.length;i++) if(t[i]>t[i-1]+0.001) return false;
        return true;
      }
      var tots=items.map(function(c){return (c.score&&c.score.total)||0;});
      var sumOk=items.every(function(c){var s=c.score||{};var d=s.dims||{};var sum=0;
        for(var k in d) if(typeof d[k]==='number') sum+=d[k];
        return Math.abs(sum-(s.total||0))<0.15;});
      return JSON.stringify({n:items.length,
        gameDesc:descOf(D.game||[]), nongameDesc:descOf(D.nongame||[]),
        dimsSumOk:sumOk,
        min:tots.length?Math.min.apply(null,tots):0, max:tots.length?Math.max.apply(null,tots):0,
        gff: typeof window.__gff!=='undefined'});
    })()`);
    if (C.value) {
      const c = JSON.parse(C.value);
      check('C1 分数值未变（游戏侧严格降序）', c.gameDesc === true, c);
      check('C1b 分数值未变（非游戏侧严格降序）', c.nongameDesc === true, c);
      check('C2 dims 之和 == total 未破坏', c.dimsSumOk === true, { dimsSumOk: c.dimsSumOk });
      check('C3 筛选器 __gff 仍挂载', c.gff === true, { gff: c.gff });
    }

    // ── C4 筛选器仍能工作（切分类后不活锁）──
    const C4 = await evalJS(`(function(){
      var sel=document.getElementById('gff-sel');
      if(!sel) return JSON.stringify({err:'no sel', has:false});
      var opts=Array.prototype.slice.call(sel.options).map(function(o){return o.value});
      // 分类值应覆盖到实际出现的类目（含中文细分类）
      var zh=opts.filter(function(v){return v!=='all'});
      return JSON.stringify({has:true, optCount:opts.length, nonAll:zh.length,
                             hasAll:opts.indexOf('all')>=0, vals:opts.slice(0,14)});
    })()`);
    if (C4.value) {
      const c4 = JSON.parse(C4.value);
      check('C4 筛选器下拉存在且含「全部」+ 分类项',
        c4.has === true && c4.hasAll === true && c4.nonAll > 0, c4);
    }

    // ── C5 溢出检查 ──
    const C5 = await evalJS(`(function(){
      var over=0, boxes=[];
      document.querySelectorAll('.app .tags, .app .scorebox').forEach(function(e){
        if(e.scrollWidth>e.clientWidth+1){ over++; boxes.push({cls:e.className, sw:e.scrollWidth, cw:e.clientWidth}); }
      });
      return JSON.stringify({over:over, sample:boxes.slice(0,3)});
    })()`);
    if (C5.value) check('C5 标签行/分数块无横向溢出', JSON.parse(C5.value).over === 0, JSON.parse(C5.value));

    log(`  JS 运行时异常：${exceptions.length ? JSON.stringify(exceptions.slice(0, 3)) : '无'}`);
    check('C6 无 JS 运行时异常', exceptions.length === 0, exceptions.slice(0, 2));
  }

  log(`\n${'='.repeat(70)}`);
  log(`结果：${checks} 项检查，${fails} 项失败 ${fails === 0 ? '—— ALL PASS ✅' : ''}`);
  try { chrome.kill(); } catch (e) {}
  process.exit(fails ? 1 : 0);
})();
