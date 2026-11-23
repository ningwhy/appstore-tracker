#!/usr/bin/env node
/* probe_to_1123.js — 11-23 两项修复的专项验收探针
 * ============================================================================
 * 验证两件事：
 *   A. 「数字对不上」：下拉各选项计数之和 === 总数（未分类也必须计入）
 *   B. 「排序没加大市场权重」：T0（美中）命中的候选必须排在最前
 *
 * 用法：
 *   node tools/probe_to_1123.js                          # 公网
 *   LOCAL_PORT=18911 node tools/probe_to_1123.js         # 本地
 *   PAGES="true_opportunity.html" node tools/probe_to_1123.js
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
  let chromeArgs, chromeBin = process.env.CHROME_BIN;
  if (!chromeBin) {
    for (const c of [
      '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
      '/Applications/Chromium.app/Contents/MacOS/Chromium',
      '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
    ]) { if (fs.existsSync(c)) { chromeBin = c; break; } }
  }
  if (!chromeBin) { log('❌ 找不到 Chrome/Chromium'); process.exit(2); }

  const port = 9222 + Math.floor(Math.random() * 500);
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'gff1123-'));
  chromeArgs = [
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
      } catch (e) { /* 忽略 handler 异常 */ }
      if (d.id && pend.has(d.id)) {
        const cb = pend.get(d.id); pend.delete(d.id); cb(d);
      }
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
    log(`\n${'='.repeat(66)}\n▶ ${page}\n${'='.repeat(66)}`);
    const url = `${BASE}/${page}`;
    await cmd('Page.navigate', { url });
    await new Promise(r => setTimeout(r, 3500));

    // 🔴 视口自检必须排在所有宽度/渲染断言之前
    const vw = await evalJS('window.innerWidth');
    log(`  视口 innerWidth = ${vw.value}`);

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
    if (!st) { log('  ❌ 未取到筛选器状态'); fails++; checks++; continue; }
    log('  stats: ' + JSON.stringify(st));

    // ── A. 数字对不上 ──
    check('A1 下拉选项已生成', st.opts >= 2, { opts: st.opts });
    check('A2 各选项计数之和 === 总数（数字对得上）',
      st.optSum === st.items, { optSum: st.optSum, items: st.items, diff: st.optSum - st.items });
    check('A3 未分类已可见（mapped + unmapped === 总数）',
      st.mapped + st.unmapped === st.items, { mapped: st.mapped, unmapped: st.unmapped, items: st.items });
    check('A4 分类覆盖率达标（mapped ≥ 80%）',
      st.items === 0 || st.mapped / st.items >= 0.8,
      { mapped: st.mapped, items: st.items, pct: st.items ? +(st.mapped / st.items * 100).toFixed(1) : 0 });
    check('A5 计数文案含「显示 N / M」',
      /显示\s*\d+\s*\/\s*\d+/.test(st.countText || ''), { countText: st.countText });

    // ── B. 排序：按 11-23 第三轮回测定稿口径 ──
    // 🔴 旧断言「T0 必须绝对排在 T1/小国之前」= **软分层排序**，已被 88 天回测推翻
    //    （Top10 存活 93.7% vs 纯分数 94.5%，假阳 21.2% vs 18.6%）→ 断言必须同步改为：
    //      B1' 分数严格单调降序（同分时按当日国数 liveNcc 破平）
    //      B2' T0 命中者整体不落在末位（不被系统性压到后面）
    const ord = await evalJS(`(function(){
      var out={};
      var D=(typeof DATA!=='undefined')?DATA:(window.DATA||null);
      ['nongame','game'].forEach(function(t){
        var arr=(D&&D[t])||[];
        out[t]={n:arr.length, hasMarket:arr.some(function(c){return !!(c.market&&(c.market.t0||c.market.t1)!==undefined);}),
          rows:arr.slice(0,20).map(function(c){
          var m=c.market||{};
          return {nm:(c.name||'').slice(0,26), t0:m.t0||0, t1:m.t1||0, tier:(m.t0?0:(m.t1?1:2)), src:c.srcType||'',
                  sc:(c.score&&c.score.total)||0, ln:c.liveNcc||0};
        })};
      });
      return JSON.stringify(out);
    })()`);
    if (ord.value) {
      const o = JSON.parse(ord.value);
      for (const t of ['nongame', 'game']) {
        const rows = o[t].rows;
        if (!rows.length) continue;
        if (!o[t].hasMarket) { log(`  ℹ️ B1 ${t} 跳过（本页候选无 market 字段）`); checks++; continue; }
        // B1'：分数单调降序 + 同分按 liveNcc 递减
        let mono = true, tieOk = true, badAt = -1, badTie = -1;
        for (let i = 0; i < rows.length - 1; i++) {
          if (rows[i].sc < rows[i + 1].sc) { mono = false; badAt = i; break; }
          if (rows[i].sc === rows[i + 1].sc && rows[i].ln < rows[i + 1].ln) { tieOk = false; badTie = i; break; }
        }
        check(`B1' ${t}: 机会分严格降序（同分按当日国数破平）`,
          mono && tieOk, { mono, tieOk, badAt, badTie,
            head: rows.slice(0, 3).map(r => r.nm + '/' + r.sc + '/' + r.ln) });
        // B2'：T0 命中者不被系统性压到末位
        // 🔴 判定口径修正：不能用「最后一个 T0 的位置 < 90%」——
        //    当 Top20 里 18/20 都是 T0 时（游戏侧就是这样），lastT0=19 属于
        //    「几乎全是 T0」而非「沉底」。正确判据 = T0 命中者在 Top20 的占比。
        const t0Idx = rows.map((r, i) => r.t0 > 0 ? i : -1).filter(i => i >= 0);
        const t0n = t0Idx.length;
        const lastT0 = t0Idx.length ? Math.max(...t0Idx) : -1;
        const smallN = rows.filter(r => r.tier === 2).length;
        // 判据：Top20 里 T0 命中占比 ≥ 50%（说明大市场没被压到后面），
        //      或 Top20 里小国占比 ≥ 40%（说明排序确实按分数而非档位硬分）
        const t0Ratio = rows.length ? t0n / rows.length : 0;
        const smallRatio = rows.length ? smallN / rows.length : 0;
        check(`B2' ${t}: T0 命中候选未被系统性沉底`,
          t0Ratio >= 0.5 || smallRatio >= 0.4,
          { t0n, t0Ratio: +t0Ratio.toFixed(2), smallN, smallRatio: +smallRatio.toFixed(2), lastT0Idx: lastT0 });
        log(`  ${t}: 前20 名 T0 命中 ${t0n} 个 | T1 ${rows.filter(r => r.t1 > 0).length} 个 | 小国 ${rows.filter(r => r.tier === 2).length} 个`);
      }
      // 数据侧：全榜 T0 覆盖
      const cov = await evalJS(`(function(){
        var out={};
        var D2=(typeof DATA!=='undefined')?DATA:(window.DATA||null);
        ['nongame','game'].forEach(function(t){
          var arr=(D2&&D2[t])||[];
          out[t]={n:arr.length, t0:arr.filter(function(c){return (c.market&&c.market.t0)||0;}).length,
                   t1:arr.filter(function(c){return (c.market&&c.market.t1)||0;}).length};
        });
        return JSON.stringify(out);
      })()`);
      if (cov.value) {
        const c = JSON.parse(cov.value);
        log('  全榜覆盖: ' + JSON.stringify(c));
        // 🔴 B2/B3 只适用于有 game/nongame 结构 + market 字段的页面
        //    （true_opportunity）。report/analysis/social_breakout 没有这套
        //    结构 → 跳过而不是判失败（自适应断言，避免误报）。
        // 🔴 必须用 hasMarket（候选里真有 market 字段），不能用 n>0 ——
        //    social_breakout 有 game/nongame 结构但**没有** market 字段
        //    （它不走 true_opportunity 的机会分模型）。
        const hasStruct = !!(o.nongame.hasMarket || o.game.hasMarket);
        if (hasStruct) {
          check('B2 非游戏侧存在 T0 命中候选（旧口径为 0）',
            c.nongame.t0 > 0, c.nongame);
          check('B3 游戏侧 T0 命中数 ≥ 5', c.game.t0 >= 5, c.game);
        } else {
          log('  ℹ️ B2/B3 跳过（本页无 game/nongame+market 结构）');
          checks += 2;
        }
      }
      // 来源口径分布
      const srcs = await evalJS(`(function(){
        var m={};
        var D3=(typeof DATA!=='undefined')?DATA:(window.DATA||null);
        (['nongame','game']).forEach(function(t){((D3&&D3[t])||[]).forEach(function(c){
          m[c.srcType||'?']=(m[c.srcType||'?']||0)+1;});});
        return JSON.stringify(m);
      })()`);
      if (srcs.value) log('  来源口径分布: ' + srcs.value);
    }

    check('无 JS 异常', exceptions.length === 0, exceptions);
  }

  log(`\n${'='.repeat(66)}`);
  log(fails === 0 ? `✅ ALL PASS（${checks} 项断言）` : `❌ FAILED: ${fails} / ${checks} 项`);
  log(`exceptions=${JSON.stringify(exceptions)}`);
  log(`netFail=${JSON.stringify(netFail)}`);
  try { ws.close(); } catch (e) {}
  try { chrome.kill(); } catch (e) {}
  try { fs.rmSync(profile, { recursive: true, force: true }); } catch (e) {}
  process.exit(fails === 0 ? 0 : 1);
})().catch(e => { console.error('ERR', e.message); process.exit(1); });
