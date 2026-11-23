#!/usr/bin/env node
/* probe_to_1123c.js — 11-23 第三轮「回测定稿算法」验收探针
 * ============================================================================
 * 验证六件事：
 *   A. 门槛生效：候选数 = 120（游戏 91 / 非游戏 29），漏斗含「未达市场广度门槛」桶
 *   B. 口径统一：前端 nCc（当日在榜）== payload liveNcc，且 liveNcc == len(cc_rank 有排名)
 *   C. 指标不退化：「广覆盖信号」KPI < 总数（旧版 nCc>=3 恒 100% 命中）
 *   D. 国家中文名：payload.country_names 63 国，前端 CC_ZH 已生效（不再显示国家代码）
 *   E. 文案同步：无旧算法残留（五维/市场验证/大市场命中/首现新鲜/加权覆盖度/五重过滤）
 *   F. 筛选器不受影响：optSum === items（11-23 上午的修复不能被回退）
 *
 * 用法：
 *   node tools/probe_to_1123c.js                # 公网
 *   LOCAL_PORT=18911 node tools/probe_to_1123c.js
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
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'gff1123c-'));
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
      var funnel=D.meta.funnel||[];
      var gate=D.meta.gate||{};
      var names=D.meta.country_names||{};
      var mismatch=0, ccRaw=0;
      items.forEach(function(c){
        var cc=Object.keys(c.cc_rank||{}).filter(function(k){return c.cc_rank[k]!=null;}).length;
        if(cc!==(c.liveNcc||0)) mismatch++;
        if(cc!==(c.liveCountries||[]).length) ccRaw++;
      });
      return JSON.stringify({
        nGame:(D.game||[]).length, nNon:(D.nongame||[]).length, total:items.length,
        funnelLabels:funnel.map(function(s){return s.label;}),
        funnelGate:funnel.filter(function(s){return /广度/.test(s.key||'');}).map(function(s){return {k:s.key,d:s.dropped,l:s.left};}),
        gate:gate, namesCount:Object.keys(names).length,
        liveNccVsCcRankMismatch:mismatch, liveNccVsLiveCountriesMismatch:ccRaw,
        liveNccValues:items.map(function(c){return c.liveNcc||0;}).sort(function(a,b){return a-b;}),
        seenDaysMin:Math.min.apply(null,items.map(function(c){return c.seenDays||0;})),
        first10:items.slice(0,10).map(function(c){return {nm:(c.name||'').slice(0,24),sc:(c.score&&c.score.total)||0,ln:c.liveNcc||0};}),
        nongameFirst:items.filter(function(c){return !c.isGame;}).slice(0,8).map(function(c){return {nm:(c.name||'').slice(0,24),sc:(c.score&&c.score.total)||0,ln:c.liveNcc||0,t0:c.t0Hits||0};}),
      });
    })()`);
    if (!D.value) { log('  ❌ 页面 DATA 未就绪'); fails++; checks++; continue; }
    const d = JSON.parse(D.value);

    // ── A. 门槛生效 ──
    log(`  候选：总 ${d.total}（游戏 ${d.nGame} / 非游戏 ${d.nNon}）`);
    check('A1 候选总数 = 120（488 → 120 收紧生效）', d.total === 120, { total: d.total });
    check('A2 非游戏 = 29（240 → 29）', d.nNon === 29, { nongame: d.nNon });
    check('A3 漏斗含「未达市场广度门槛」桶', d.funnelLabels.some(l => /广度/.test(l)), d.funnelLabels);
    check('A4 门槛桶淘汰数 = 368', (d.funnelGate[0] || {}).d === 368, d.funnelGate);
    check('A5 meta.gate 参数正确（live>=3 且 seen>=3）',
      d.gate.live_ncc_required === 3 && d.gate.seen_days_required === 3, d.gate);

    // ── B. 口径统一 ──
    check('B1 liveNcc == cc_rank 有排名国数（零差异）', d.liveNccVsCcRankMismatch === 0,
      { mismatch: d.liveNccVsCcRankMismatch });
    check('B2 liveNcc == liveCountries 长度（零差异）', d.liveNccVsLiveCountriesMismatch === 0,
      { mismatch: d.liveNccVsLiveCountriesMismatch });
    check('B3 全部候选 liveNcc >= 3（门槛生效于数据侧）',
      d.liveNccValues.every(v => v >= 3), { min: d.liveNccValues[0] });
    check('B4 全部候选 seenDays >= 3', d.seenDaysMin >= 3, { min: d.seenDaysMin });

    // ── C. 指标不退化 ──
    const kpi = await evalJS(`(function(){
      var k=document.querySelectorAll('#kpis .kpi');
      var out=[];
      for(var i=0;i<k.length;i++){
        out.push({l:(k[i].querySelector('.l')||{}).textContent||'',
                  v:(k[i].querySelector('.v')||{}).textContent||'',
                  d:(k[i].querySelector('.d')||{}).textContent||''});
      }
      return JSON.stringify(out);
    })()`);
    let kpis = [];
    try { kpis = JSON.parse(kpi.value || '[]'); } catch (e) { }
    const wideKpi = kpis.find(k => /广覆盖/.test(k.l));
    const wideVal = wideKpi ? parseInt(String(wideKpi.v).replace(/[^\d]/g, ''), 10) : null;
    log('  KPI: ' + kpis.map(k => `${k.l}=${k.v}`).join(' | '));
    check('C1 「广覆盖信号」KPI 存在', !!wideKpi, { labels: kpis.map(k => k.l) });
    check('C2 广覆盖信号 < 总数（未退化成恒等于）',
      wideVal !== null && wideVal > 0 && wideVal < d.total, { wide: wideVal, total: d.total });
    check('C3 广覆盖阈值文案为 10 国', wideKpi && /10\s*国/.test(wideKpi.d), { d: wideKpi && wideKpi.d });

    // ── D. 国家中文名 ──
    check('D1 payload.country_names = 63 国', d.namesCount === 63, { names: d.namesCount });
    const zh = await evalJS(`(function(){
      var cc=[];
      var spans=document.querySelectorAll('#grid .ccrow .cc');
      for(var i=0;i<spans.length && i<40;i++){
        cc.push({txt:(spans[i].textContent||'').trim(), title:spans[i].getAttribute('title')||''});
      }
      var raw=cc.filter(function(x){ return /[A-Z]{2}/.test(x.txt.replace(/^#[0-9]+\\s*/,'')); });
      return JSON.stringify({total:cc.length, raw:raw.length, sample:cc.slice(0,8)});
    })()`);
    let zhInfo = { total: 0, raw: 0, sample: [] };
    try { zhInfo = JSON.parse(zh.value || '{}'); } catch (e) { }
    log('  上榜国家标签样例: ' + (zhInfo.sample || []).map(s => s.txt).join(' / '));
    check('D2 上榜国家全部显示中文名（无国家代码）', zhInfo.raw === 0,
      { raw: zhInfo.raw, sample: (zhInfo.sample || []).map(s => s.txt) });

    // ── E. 文案同步 ──
    const txt = await evalJS(`(function(){
      var el=document.getElementById('caveat');
      // 🔴 漏斗卡的 hint 是「过滤漏斗」那张卡里的第 2 个 .hint（时间轴卡也有 .hint）
      var cards=document.querySelectorAll('.card');
      var funnelHint='';
      for(var i=0;i<cards.length;i++){
        var h2=cards[i].querySelector('h2');
        if(h2 && /过滤漏斗/.test(h2.textContent||'')){
          var hs=cards[i].querySelectorAll('.hint');
          if(hs.length) funnelHint=hs[0].textContent||'';
          break;
        }
      }
      var v=document.getElementById('verdict');
      return JSON.stringify({
        caveat:(el&&el.textContent)||'',
        funnelHint:funnelHint,
        verdict:(v&&v.textContent)||''
      });
    })()`);
    let t = {};
    try { t = JSON.parse(txt.value || '{}'); } catch (e) { }
    const legacy = ['市场验证', '大市场命中', '首现新鲜', '加权覆盖度', '五维', '五重过滤', '五类过滤'];
    const found = legacy.filter(w => (t.caveat || '').includes(w));
    check('E1 口径说明无旧算法残留', found.length === 0, { found });
    check('E2 含六维新公式关键词',
      ['市场广度', '大市场档位', '可攻击位', '持续性', '上架年龄', '已验证时长'].every(w => (t.caveat || '').includes(w)),
      { caveat: (t.caveat || '').slice(0, 120) });
    check('E3 含「反向新鲜度」说明', (t.caveat || '').includes('反向新鲜度'));
    check('E4 漏斗说明为 6 类过滤规则', /6\s*类过滤规则/.test(t.funnelHint || ''),
      { hint: (t.funnelHint || '').slice(0, 100) });
    check('E5 结论段称「六重过滤」', (t.verdict || '').includes('六重过滤'),
      { verdict: (t.verdict || '').slice(0, 160) });

    // ── F. 筛选器未被回退 ──
    let st = null;
    for (let i = 0; i < 40; i++) {
      await new Promise(r => setTimeout(r, 800));
      const r = await evalJS(`(function(){
        if(!window.__gff) return null;
        try { return JSON.stringify(window.__gff.stats()); } catch(e){ return JSON.stringify({err:String(e)}); }
      })()`);
      if (r.__timeout) { log('  ❌ CDP 超时（页面可能活锁）'); break; }
      if (r.__err) { log('  ❌ 页面异常: ' + r.__err); break; }
      if (r.value) { st = JSON.parse(r.value); if (st.items > 0) break; }
    }
    if (st) {
      log('  筛选器 stats: ' + JSON.stringify(st));
      check('F1 下拉选项已生成', st.opts >= 2, { opts: st.opts });
      check('F2 各选项计数之和 === 总数', st.optSum === st.items,
        { optSum: st.optSum, items: st.items, diff: st.optSum - st.items });
      check('F3 未分类已计入（mapped + unmapped === items）',
        st.mapped + st.unmapped === st.items,
        { mapped: st.mapped, unmapped: st.unmapped, items: st.items });
    } else {
      check('F1 筛选器状态可用', false, { note: '未取到 __gff.stats()' });
    }

    // ── 页面异常 ──
    const realEx = exceptions.filter(e => !/favicon/i.test(e));
    check('G1 页面无 JS 异常', realEx.length === 0, { exceptions: realEx.slice(0, 3) });
  }

  log(`\n${'='.repeat(68)}`);
  log(`结果：${checks - fails}/${checks} 通过${fails ? `，${fails} 项失败` : '，全部通过'}`);
  try { chrome.kill('SIGKILL'); } catch (e) { }
  process.exit(fails ? 1 : 0);
})();
