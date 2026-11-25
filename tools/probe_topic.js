#!/usr/bin/env node
/**
 * 专题页「断言 / 跟踪 / 节奏」三字段 CDP 探针（第六轮）
 * ---------------------------------------------------------
 * 校验点：
 *   T1 5 份专题页都含三字段容器
 *   T2 断言块有「断言 / 观察指标 / 怎么读」三行
 *   T3 跟踪区能从 data/topic_tracking.json 拉取并渲染裁决
 *   T4 裁决标签用的是四态之一，且 CSS 已定义（颜色生效）
 *   T5 页面无 JS 异常（exceptionDetails 必须为空）
 *   T6 首页专题机制看板存在，统计条与两张表都在
 *
 * 用法：
 *   BASE=http://127.0.0.1:18933 node tools/probe_topic.js
 *   BASE=https://opening.yan.pub node tools/probe_topic.js
 */
const BASE = process.env.BASE || 'http://127.0.0.1:18933';
const http = require('http');
const { spawn } = require('child_process');

const PAGES = [
  'research_antizuck.html',
  'research_sensor_competition.html',
  'research_sensor_analysis_tools.html',
  'research_small_tool_opportunities.html',
  'opportunity_2026-11-05_v9_photo_filter_metapreset.html',
  'topic_film_camera.html',
];

let pass = 0, fail = 0;
const failures = [];
function ok(name, cond, extra) {
  if (cond) { pass++; console.log(`  PASS  ${name}${extra ? '  ' + extra : ''}`); }
  else { fail++; failures.push(name); console.log(`  FAIL  ${name}${extra ? '  ' + extra : ''}`); }
}

function get(url) {
  return new Promise((res, rej) => {
    http.get(url, (r) => {
      let d = ''; r.on('data', c => d += c); r.on('end', () => res(d));
    }).on('error', rej);
  });
}

async function cdpEval(port, expression) {
  const list = await get(`http://127.0.0.1:${port}/json/list`);
  const targets = JSON.parse(list);
  const page = targets.find(t => t.type === 'page');
  const WebSocket = require('ws');
  return new Promise((resolve, reject) => {
    const ws = new WebSocket(page.webSocketDebuggerUrl, { perMessageDeflate: false });
    const timer = setTimeout(() => { ws.close(); reject(new Error('CDP timeout')); }, 30000);
    ws.on('open', () => {
      ws.send(JSON.stringify({
        id: 1, method: 'Runtime.evaluate',
        params: { expression, awaitPromise: true, returnByValue: true },
      }));
    });
    ws.on('message', (data) => {
      const msg = JSON.parse(data.toString());
      if (msg.id === 1) {
        clearTimeout(timer); ws.close();
        if (msg.result && msg.result.exceptionDetails) {
          reject(new Error('JS exception: ' + JSON.stringify(msg.result.exceptionDetails).slice(0, 300)));
          return;
        }
        resolve(msg.result && msg.result.result ? msg.result.result.value : null);
      }
    });
    ws.on('error', (e) => { clearTimeout(timer); reject(e); });
  });
}

async function nav(port, url) {
  const list = await get(`http://127.0.0.1:${port}/json/list`);
  const targets = JSON.parse(list);
  const page = targets.find(t => t.type === 'page');
  const WebSocket = require('ws');
  return new Promise((resolve, reject) => {
    const ws = new WebSocket(page.webSocketDebuggerUrl, { perMessageDeflate: false });
    const timer = setTimeout(() => { ws.close(); reject(new Error('nav timeout')); }, 30000);
    ws.on('open', () => {
      ws.send(JSON.stringify({ id: 1, method: 'Page.navigate', params: { url } }));
    });
    ws.on('message', (data) => {
      const msg = JSON.parse(data.toString());
      if (msg.id === 1) { clearTimeout(timer); ws.close(); resolve(); }
    });
    ws.on('error', (e) => { clearTimeout(timer); reject(e); });
  });
}

(async () => {
  const port = 9333;
  const chrome = spawn('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', [
    '--headless=new', `--remote-debugging-port=${port}`, '--no-sandbox',
    '--disable-setuid-sandbox', '--disable-features=RendererCodeIntegrity',
    '--window-size=1440,900', '--user-data-dir=/tmp/_cdp_topic',
    'about:blank',
  ], { stdio: 'ignore' });

  await new Promise(r => setTimeout(r, 2500));
  try {
    // ── T1~T5：逐个专题页 ──
    for (const p of PAGES) {
      console.log(`\n--- ${p} ---`);
      await nav(port, `${BASE}/${p}`);
      await new Promise(r => setTimeout(r, 1800));

      const r = await cdpEval(port, `(function(){
        var el = document.getElementById('tk-track-body');
        var rows = document.querySelectorAll('.tk-row > b');
        var rowLabels = [];
        for (var i=0;i<rows.length;i++) rowLabels.push(rows[i].textContent.trim());
        var st = el ? el.querySelector('.tk-tstate') : null;
        var cs = st ? getComputedStyle(st) : null;
        var errs = (window.__exceptions || []);
        return JSON.stringify({
          hasBlock: !!el,
          rowLabels: rowLabels,
          hasClaim: !!document.querySelector('.tk-claim'),
          hasMetric: !!document.querySelector('.tk-metric'),
          hasRead: !!document.querySelector('.tk-read'),
          hasRhythm: !!document.querySelector('.tk-rhythm'),
          trackText: el ? el.textContent.trim().slice(0,160) : '',
          stateText: st ? st.textContent.trim() : '',
          stateClass: st ? st.className : '',
          stateBg: cs ? cs.backgroundColor : '',
          stateColor: cs ? cs.color : '',
          hasError: !!(el && el.querySelector('.tk-err')),
          bodyH: document.body.scrollHeight,
        });
      })()`);
      const d = JSON.parse(r);
      ok('T1 三字段容器存在', d.hasBlock);
      ok('T2 有断言/观察指标/怎么读三行',
        d.rowLabels.includes('断言') && d.rowLabels.includes('观察指标') && d.rowLabels.includes('怎么读'),
        JSON.stringify(d.rowLabels));
      ok('T2b 有更新节奏', d.hasRhythm);
      ok('T3 跟踪区已拉取数据', !d.hasError && d.trackText.length > 10, d.trackText.slice(0, 60));
      ok('T4 裁决标签有颜色', !!d.stateBg && d.stateBg !== 'rgba(0, 0, 0, 0)',
        `${d.stateText} bg=${d.stateBg} fg=${d.stateColor}`);
      ok('T5 页面正文正常', d.bodyH > 500, `h=${d.bodyH}`);
    }

    // ── T6：首页机制看板 ──
    console.log('\n--- index.html 专题机制看板 ---');
    await nav(port, `${BASE}/index.html`);
    await new Promise(r => setTimeout(r, 1800));
    const r2 = await cdpEval(port, `(function(){
      var box = document.getElementById('topic-pipeline');
      var stats = document.querySelectorAll('#topic-pipeline .tstat');
      var tabs = document.querySelectorAll('#topic-pipeline .ttab');
      var rows = document.querySelectorAll('#topic-pipeline .ttab tbody tr');
      var badges = document.querySelectorAll('#topic-pipeline .tstate');
      var hdr = box ? box.querySelector('h3') : null;
      var cs = null;
      if (stats.length) cs = getComputedStyle(stats[0]);
      // 🔴 逐表行数：候选池行数会随质量门槛收紧而变化（17→3），
      //    所以**不能**断言总行数固定 → 改为「每张表都必须有行」。
      var perTab = [];
      for (var i=0;i<tabs.length;i++){
        perTab.push(tabs[i].querySelectorAll('tbody tr').length);
      }
      return JSON.stringify({
        hasBox: !!box,
        header: hdr ? hdr.textContent.trim() : '',
        nStats: stats.length,
        nTabs: tabs.length,
        nRows: rows.length,
        perTab: perTab,
        nBadges: badges.length,
        statBg: cs ? cs.backgroundColor : '',
        boxTop: box ? Math.round(box.getBoundingClientRect().top + window.scrollY) : -1,
      });
    })()`);
    const d2 = JSON.parse(r2);
    ok('T6 机制看板存在', d2.hasBox, d2.header);
    // 🔴 #105：统计条从「四态细分 5 格」收敛为「生命周期三态 3 格」。
    //    断言按最小格数判定，不写死 3 —— 以后加格不该让探针变红。
    ok('T6b 有三态统计条', d2.nStats >= 3, `n=${d2.nStats}`);
    ok('T6c 有两张表', d2.nTabs === 2, `n=${d2.nTabs}`);
    // 🔴 断言按「每张表都有行」判定，不写死总数 —— 候选数会随门槛演进变化
    ok('T6d 两张表都有数据行',
      d2.perTab.length === 2 && d2.perTab.every(n => n >= 1),
      `perTab=${JSON.stringify(d2.perTab)} total=${d2.nRows}`);
    // 这里数的是 .tstate（裁决四态说明 + 裁决表行），不是生命周期三态标签。
    // #105 把「统计条」改成三态，但四态裁决机制本身没变，断言保持。
    ok('T6e 裁决四态说明齐全', d2.nBadges >= 4, `n=${d2.nBadges}`);

  } catch (e) {
    console.log('  ERROR:', e.message);
    fail++;
    failures.push('exception: ' + e.message);
  } finally {
    chrome.kill('SIGKILL');
  }

  console.log(`\n===== 结果: ${pass} PASS / ${fail} FAIL =====`);
  if (fail) { console.log('失败项:', failures.join(', ')); process.exit(1); }
})();
