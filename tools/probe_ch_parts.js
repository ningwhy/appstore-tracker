// 上榜列各子元素**实际宽度**测量（11-22 排版整改第三轮）
//
// 背景：CDP 验收「所有列零溢出」FAIL。
//   ① 第一轮修法：文本紧凑化（≥90 天 → 90+天）+ 徽章间距 5→3px
//      → 溢出格从 342 降到「内容宽度仍超」，但 scrollWidth 只减 2px
//   ② 加 overflow:hidden 后 scrollWidth 反而变大（628）
//      —— 因为 scrollWidth 报告的是**内容宽度**，与是否裁切无关。
//      裁切能挡住「视觉污染到相邻列」，但会把徽章切掉 → 信息丢失。
//
// 本探针精确测出每个子元素（.ch-d / .ch-streak / 每个 .up-tag）的
// 实际宽度与 margin，找出那 5px 到底该从哪里省。
//
// 用法：node tools/probe_ch_parts.js <url>

const WebSocket = require('ws');
const { spawn } = require('child_process');
const http = require('http');

const PORT = 9355;
const CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const LOCAL_PORT = process.env.LOCAL_PORT || '80';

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
  const ch = spawn(CHROME, [
    '--headless=new', '--disable-gpu', '--no-sandbox', '--disable-setuid-sandbox',
    '--disable-features=RendererCodeIntegrity', '--disable-dev-shm-usage', '--no-proxy-server',
    '--host-resolver-rules=MAP opening.yan.pub:' + LOCAL_PORT + ' 127.0.0.1:' + LOCAL_PORT,
    '--remote-debugging-port=' + PORT, '--user-data-dir=' + (process.env.CHROME_PROFILE || '/tmp/ch_parts_profile'),
    'about:blank',
  ], { stdio: 'ignore' });

  let ver = null;
  for (let i = 0; i < 40; i++) {
    try { ver = await getJSON('/json/version'); break; } catch (e) { await new Promise(r => setTimeout(r, 500)); }
  }
  const t = (await getJSON('/json/list')).find(x => x.type === 'page');
  const ws = new WebSocket(t.webSocketDebuggerUrl, { maxPayload: 200 * 1024 * 1024 });
  await new Promise(r => ws.on('open', r));

  let id = 0; const pend = new Map();
  ws.on('message', (m) => {
    const d = JSON.parse(m);
    if (d.id && pend.has(d.id)) { pend.get(d.id)(d); pend.delete(d.id); }
  });
  function send(method, params) {
    return new Promise((res) => {
      const mid = ++id;
      pend.set(mid, res);
      ws.send(JSON.stringify({ id: mid, method, params: params || {} }));
    });
  }
  async function evalJS(expr) {
    const r = await send('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true });
    return r.result && r.result.result ? r.result.result.value : null;
  }

  await send('Page.enable');
  await send('Runtime.enable');
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900 });
  await send('Page.navigate', { url });

  let ready = false;
  for (let i = 0; i < 60; i++) {
    await new Promise(r => setTimeout(r, 2000));
    const n = await evalJS("document.querySelectorAll('#tbody tr:not(.detail)').length");
    if (n && n > 100) { ready = true; break; }
  }
  if (!ready) { console.log('❌ 表格未渲染'); ch.kill(); process.exit(1); }
  await new Promise(r => setTimeout(r, 3000));

  const out = await evalJS(`(function(){
    function rect(el){ var r=el.getBoundingClientRect(); return {w: Math.round(r.width*10)/10, h: Math.round(r.height*10)/10}; }
    function parts(td){
      var cs = getComputedStyle(td);
      var padL = parseFloat(cs.paddingLeft)||0, padR = parseFloat(cs.paddingRight)||0;
      var inner = td.clientWidth - padL - padR;
      var items = [];
      // 直接子节点逐个测
      Array.from(td.children).forEach(function(el){
        var r = rect(el);
        var ecs = getComputedStyle(el);
        items.push({
          tag: el.tagName, cls: el.className, text: (el.textContent||'').trim().slice(0,20),
          w: r.w, ml: ecs.marginLeft, mr: ecs.marginRight,
        });
      });
      return {
        clientW: td.clientWidth, padL: padL, padR: padR, innerW: inner,
        scrollW: td.scrollWidth,
        items: items,
      };
    }
    var tds = Array.from(document.querySelectorAll('#tbody tr:not(.detail) td.ch'));
    // 找最宽的 3 个
    var sorted = tds.slice().sort(function(a,b){ return b.scrollWidth-a.scrollWidth; });
    var worst = sorted.slice(0,3).map(parts);
    // 统计：按 (徽章数, 是否有streak) 分组，看每组的最大 scrollWidth
    var groups = {};
    tds.forEach(function(td){
      var tags = td.querySelectorAll('.up-tag').length;
      var hasStreak = !!td.querySelector('.ch-streak');
      var key = tags + 'tag' + (hasStreak ? '+streak' : '');
      var sw = td.scrollWidth;
      if (!groups[key] || sw > groups[key].max) groups[key] = {max: sw, n:0, over:0, sample:(td.textContent||'').trim()};
      groups[key].n++;
      if (sw > td.clientWidth+1) groups[key].over++;
    });
    // 最常见的文本形态
    var textForms = {};
    tds.forEach(function(td){
      var tags = td.querySelectorAll('.up-tag').length;
      var hasStreak = !!td.querySelector('.ch-streak');
      var key = tags + 'tag' + (hasStreak ? '+streak' : '');
      var d = td.querySelector('.ch-d');
      var dtxt = d ? d.textContent.trim() : '';
      // 归一化：数字→N
      var norm = dtxt.replace(/\\d+/g,'N');
      var k2 = key + '|' + norm;
      textForms[k2] = (textForms[k2]||0)+1;
    });
    return {worst: worst, groups: groups, textForms: textForms};
  })()`);

  console.log(JSON.stringify(out, null, 2));
  ws.close();
  ch.kill();
  process.exit(0);
})().catch(e => { console.error('ERR', e.message); process.exit(1); });
