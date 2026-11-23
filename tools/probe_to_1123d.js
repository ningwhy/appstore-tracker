#!/usr/bin/env node
/* probe_to_1123d.js — 11-23 第四轮「打分展示 + 大市场直通 + 对数刻度」验收探针
 * ============================================================================
 * 用户诉求（三条）：
 *   ① 「给每个选出的产品都打分吧」→ 卡片必须展示机会分 + 六维明细
 *   ② 「App 6587576438（setlog）……日韩这种大市场排名那么高，
 *       被（未打市场广度门槛）排除了」→ 大市场直通路径必须生效
 *   ③ 「排行榜单的排序不是线性的，甚至可能是对数关系」→ 名次刻度改对数
 *
 * 验证分组：
 *   A. 分数展示：每卡有 scorebox / 总分 / 六维条 / dims 字段完整
 *   B. 大市场直通：setlog 在池内 + bigPass=true + 直通候选数 > 0
 *   C. 对数刻度：rawBest 口径生效 + 分数与 rawBest 单调相关
 *   D. 文案同步：新门槛说明 + 对数刻度说明 + 通路B说明
 *   E. 筛选器未回退 + 无 JS 异常
 *
 * 用法：
 *   node tools/probe_to_1123d.js                # 公网
 *   LOCAL_PORT=18911 node tools/probe_to_1123d.js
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
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'gff1123d-'));
  const chromeArgs = [
    `--remote-debugging-port=${port}`,
    `--user-data-dir=${profile}`,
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
  let ws, id = 0; const pend = new Map(); const exceptions = []; const netFail = [];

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
        if (d.method === 'Network.loadingFailed') netFail.push(d.params?.errorText);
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
  await cmd('Page.enable'); await cmd('Runtime.enable'); await cmd('Network.enable');

  for (const page of PAGES) {
    log(`\n${'='.repeat(68)}\n▶ ${page}\n${'='.repeat(68)}`);
    const url = `${BASE}/${page}`;
    await cmd('Page.navigate', { url });
    await new Promise(r => setTimeout(r, 3500));

    // 🔴 视口自检必须排在所有断言之前
    const vw = await evalJS('window.innerWidth');
    log(`  视口 innerWidth = ${vw.value}`);

    // ── 取页面内数据 ──
    const D = await evalJS(`(function(){
      var D=(typeof DATA!=='undefined')?DATA:(window.DATA||null);
      if(!D) return null;
      var items=(D.game||[]).concat(D.nongame||[]);
      var gate=D.meta.gate||{};
      var rs=D.meta.rank_scale||{};
      // setlog 定位
      var setlog=null;
      items.forEach(function(c){ if(String(c.id)==='6587576438') setlog=c; });
      // 直通候选
      var bp=items.filter(function(c){return c.bigPass;});
      // rawBest 与 eff 不一致的（验证口径已分离）
      var rawVsEff=0;
      items.forEach(function(c){
        var m=c.market||{};
        if(m.rawBest!=null && m.bestRank!=null && m.rawBest!==m.bestRank) rawVsEff++;
      });
      return JSON.stringify({
        nGame:(D.game||[]).length, nNon:(D.nongame||[]).length, total:items.length,
        gate:gate, rankScale:rs,
        setlog: setlog?{name:setlog.name, sc:(setlog.score&&setlog.score.total)||0,
                        dims:setlog.score&&setlog.score.dims, bigPass:!!setlog.bigPass,
                        bigEff:setlog.bigEff, liveNcc:setlog.liveNcc, seenDays:setlog.seenDays,
                        ccRank:setlog.cc_rank, rawBest:(setlog.market||{}).rawBest}:null,
        bigPassCount:bp.length,
        bigPassList:bp.slice(0,10).map(function(c){return {nm:(c.name||'').slice(0,22),
                        sc:(c.score&&c.score.total)||0, bigEff:c.bigEff, ln:c.liveNcc, sd:c.seenDays,
                        rawBest:(c.market||{}).rawBest};}),
        allDimsPresent: items.every(function(c){var s=c.score||{};var d=s.dims||{};
          return ['市场广度','大市场档位','可攻击位','持续性','上架年龄','已验证时长']
            .every(function(k){return typeof d[k]==='number';});}),
        dimsSumMatch: items.every(function(c){var s=c.score||{};var d=s.dims||{};
          var sum=0; for(var k in d){ if(typeof d[k]==='number') sum+=d[k]; }
          return Math.abs(sum - (s.total||0)) < 0.15;}),
        attackVsRaw: items.map(function(c){return {a:(c.score&&c.score.dims&&c.score.dims['可攻击位'])||0,
                                                rb:(c.market||{}).rawBest||999};}),
        rawVsEff: rawVsEff,
        scoreRange: items.map(function(c){return (c.score&&c.score.total)||0;}),
      });
    })()`);
    if (!D.value) { log('  ❌ 页面 DATA 未就绪'); fails++; checks++; continue; }
    const d = JSON.parse(D.value);

    log(`  候选：总 ${d.total}（游戏 ${d.nGame} / 非游戏 ${d.nNon}）`);

    // ── A. 分数展示（DOM）──
    const A = await evalJS(`(function(){
      var cards=document.querySelectorAll('.app');
      var boxes=document.querySelectorAll('.app .scorebox');
      var svals=document.querySelectorAll('.app .scorebox .sval');
      var drows=document.querySelectorAll('.app .scorebox .dmrow');
      var s0=document.querySelector('.app .scorebox');
      var first=s0?{html:s0.textContent.replace(/\\s+/g,' ').trim().slice(0,180)}:null;
      var names=Array.prototype.slice.call(svals).slice(0,5).map(function(e){return e.textContent.trim();});
      var kpi=document.querySelectorAll('.kpi');
      var kpiTxt=Array.prototype.slice.call(kpi).map(function(e){return e.textContent.replace(/\\s+/g,' ').trim();});
      return JSON.stringify({
        cards:cards.length, boxes:boxes.length, svals:svals.length, drows:drows.length,
        first:first, firstVals:names, kpiTxt:kpiTxt,
        bigpassTags:document.querySelectorAll('.tag.bigpass').length,
        overflow: Array.prototype.slice.call(document.querySelectorAll('.app .scorebox'))
          .filter(function(e){return e.scrollWidth>e.clientWidth+2;}).length,
      });
    })()`);
    const a = A.value ? JSON.parse(A.value) : {};
    log(`  DOM：卡片 ${a.cards} · scorebox ${a.boxes} · 总分 ${a.svals} · 六维行 ${a.drows}`);
    check('A1 每张卡片都有 scorebox', a.boxes === a.cards && a.cards > 0, { cards: a.cards, boxes: a.boxes });
    check('A2 每张卡片都有机会分数值', a.svals === a.cards, { svals: a.svals, cards: a.cards });
    check('A3 每张卡片六维明细齐全（6 行/卡）', a.drows === a.cards * 6, { drows: a.drows, expect: a.cards * 6 });
    check('A4 分数文本含「机会分」', /机会分/.test(a.first?.html || ''), a.first);
    check('A5 scorebox 无横向溢出', a.overflow === 0, { overflow: a.overflow });
    check('A6 KPI 含「机会分中位」', (a.kpiTxt || []).some(t => /机会分中位/.test(t)), a.kpiTxt);
    check('A7 payload dims 六维字段齐全', d.allDimsPresent === true, { allDimsPresent: d.allDimsPresent });
    check('A8 dims 之和 == total（分项自洽）', d.dimsSumMatch === true, { dimsSumMatch: d.dimsSumMatch });

    // ── B. 大市场直通 ──
    check('B1 setlog(6587576438) 在候选池内', !!d.setlog, d.setlog ? { name: d.setlog.name } : 'NOT FOUND');
    if (d.setlog) {
      check('B2 setlog bigPass = true', d.setlog.bigPass === true, { bigPass: d.setlog.bigPass });
      check('B3 setlog 可攻击位满档 15（JP#2 rawBest）', d.setlog.dims?.['可攻击位'] === 15, { v: d.setlog.dims?.['可攻击位'] });
      check('B4 setlog 持续性满档 12（在榜 88 天）', d.setlog.dims?.['持续性'] === 12, { v: d.setlog.dims?.['持续性'] });
      check('B5 setlog rawBest = 2（JP 榜位）', d.setlog.rawBest === 2, { rawBest: d.setlog.rawBest });
    }
    check('B6 存在大市场直通候选（>0）', d.bigPassCount > 0, { bigPassCount: d.bigPassCount });
    log('     直通样例: ' + JSON.stringify(d.bigPassList));
    check('B7 直通候选均满足 liveNcc<3 或大市场命中', d.bigPassList.every(c => c.ln < 3 || c.bigEff <= 10), d.bigPassList);
    check('B8 直通候选均在榜 ≥7 天', d.bigPassList.every(c => c.sd >= 7), d.bigPassList);

    // ── C. 对数刻度 ──
    const cs = d.attackVsRaw || [];
    // 对数刻度应满足：rawBest<=3 全部满档 15；rawBest 越大分越低
    const top3 = cs.filter(x => x.rb <= 3);
    const rest = cs.filter(x => x.rb > 3);
    check('C1 rawBest<=3 的候选可攻击位全部满档 15', top3.every(x => Math.abs(x.a - 15) < 0.01),
      { n: top3.length, bad: top3.filter(x => Math.abs(x.a - 15) >= 0.01).slice(0, 3) });
    // 单调性：按 rawBest 分桶，平均可攻击位应递减
    const buckets = {};
    cs.forEach(x => {
      const k = x.rb <= 3 ? '1-3' : x.rb <= 10 ? '4-10' : x.rb <= 20 ? '11-20'
        : x.rb <= 50 ? '21-50' : x.rb <= 100 ? '51-100' : '>100';
      (buckets[k] = buckets[k] || []).push(x.a);
    });
    const avg = {};
    for (const k in buckets) avg[k] = buckets[k].reduce((s, v) => s + v, 0) / buckets[k].length;
    log(`     可攻击位均值: ${JSON.stringify(avg)}`);
    const seq = ['1-3', '4-10', '11-20', '21-50', '51-100'].filter(k => avg[k] !== undefined);
    const mono = seq.every((k, i) => i === 0 || avg[k] < avg[seq[i - 1]]);
    check('C2 可攻击位随 rawBest 增大而单调递减', mono, avg);
    check('C3 payload.rank_scale 声明为 log', d.rankScale.kind === 'log', d.rankScale);
    check('C4 market.rawBest 与 market.bestRank 口径分离（非恒等）',
      d.rawVsEff > 0, { rawVsEff: d.rawVsEff });

    // ── D. 文案同步 ──
    const T = await evalJS(`(function(){
      var t=document.body.innerText||'';
      var caveat=document.getElementById('caveat');
      var verdict=document.getElementById('verdict');
      return JSON.stringify({
        body:t, caveat:(caveat&&caveat.innerText)||'', verdict:(verdict&&verdict.innerText)||'',
      });
    })()`);
    const t = T.value ? JSON.parse(T.value) : { body: '', caveat: '', verdict: '' };
    check('D1 文案含「大市场直通」', /大市场直通/.test(t.body), null);
    check('D2 文案含「对数刻度」', /对数刻度/.test(t.body), null);
    check('D3 caveat 含「路径B」', /路径B/.test(t.caveat), null);
    check('D4 caveat 含「92.6%」（直通子集存活率）', /92\.6%/.test(t.caveat), null);
    check('D5 caveat 含 rawBest 口径说明', /raw bestRank/.test(t.caveat), null);
    check('D6 caveat 含「每张卡片都带机会分」', /每张卡片都带机会分/.test(t.caveat), null);
    check('D7 无旧口径残留「等效名次」（可攻击位说明）',
      !/可攻击位 15（按市场档位/.test(t.caveat), null);

    // ── E. 筛选器未回退 + 无异常 ──
    const E = await evalJS(`(function(){
      var g=window.__gff;
      var stats=null;
      try{ if(g&&g.stats) stats=g.stats(); }catch(e){}
      return JSON.stringify({stats:stats, hasFilter:!!g});
    })()`);
    const e = E.value ? JSON.parse(E.value) : {};
    if (e.hasFilter && e.stats) {
      check('E1 筛选器 optSum === items（计数未回退）',
        e.stats.optSum === e.stats.items, { optSum: e.stats.optSum, items: e.stats.items });
    } else {
      log('  ⓘ 未启用二级分类筛选器，跳过 E1');
    }
    check('E2 无 JS 运行时异常', exceptions.length === 0, exceptions.slice(0, 2));
  }

  log(`\n${'='.repeat(68)}`);
  log(`结果：${checks - fails}/${checks} 通过${fails ? `，${fails} 个失败` : ' —— ALL PASS'}`);
  log('='.repeat(68));
  try { chrome.kill('SIGKILL'); } catch (e) { /* ignore */ }
  process.exit(fails ? 1 : 0);
})().catch(e => { console.error('FATAL', e); process.exit(2); });
