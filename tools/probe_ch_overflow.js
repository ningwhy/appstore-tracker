// 上榜列溢出专项探针（11-22 CDP 验收发现 342 格溢出后新增）
//
// 问题：CDP 排版验收「所有列零溢出」FAIL —— 上榜列 6542 格中有 342 格
//       scrollWidth > clientWidth + 1。
//
// 本探针要回答：
//   ① 溢出的是哪几类格子？（有几种 DOM 形态）
//   ② 溢出内容是什么？（title 里写了什么）
//   ③ 是**视觉溢出**（文字被裁掉/挤出格子）还是**测量假象**？
//      —— scrollWidth 会被 overflow:hidden 的元素影响；
//         如果文字是省略号截断（text-overflow:ellipsis），scrollWidth 必然 > clientWidth，
//         但视觉上没问题 → 属于「测量方式与断言不匹配」。
//   ④ 该列实际宽度多少？行高是否被撑开（这才是真问题）？
//
// 用法：node tools/probe_ch_overflow.js <url>

const WebSocket = require('ws');
const { spawn } = require('child_process');
const http = require('http');

const PORT = 9353;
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
    '--remote-debugging-port=' + PORT, '--user-data-dir=' + (process.env.CHROME_PROFILE || '/tmp/ch_probe_profile'),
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
    const r = await send('Runtime.evaluate', {
      expression: expr, returnByValue: true, awaitPromise: true,
    });
    if (r.result && r.result.exceptionDetails) {
      return { error: r.result.exceptionDetails.text };
    }
    return r.result && r.result.result ? r.result.result.value : null;
  }

  await send('Page.enable');
  await send('Runtime.enable');
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900 });

  await send('Page.navigate', { url });
  // 等待表格渲染完（app_hover.js 要下载 app_media.json，8MB，首次可能很久）
  let ready = false;
  for (let i = 0; i < 60; i++) {
    await new Promise(r => setTimeout(r, 2000));
    const n = await evalJS("document.querySelectorAll('#tbody tr:not(.detail)').length");
    if (n && n > 100) { ready = true; break; }
  }
  if (!ready) { console.log('❌ 表格未渲染'); ch.kill(); process.exit(1); }
  await new Promise(r => setTimeout(r, 3000));

  const out = await evalJS(`(function(){
    var tds = Array.from(document.querySelectorAll('#tbody tr:not(.detail) td.ch'));
    var over = tds.filter(function(td){ return td.scrollWidth > td.clientWidth + 1; });
    var kinds = {};
    over.slice(0, 400).forEach(function(td){
      var key = (td.querySelector('.up-tag') ? '有up-tag' : '无up-tag') +
                '|' + (td.querySelector('.ch-sum') ? '有摘要' : '无摘要');
      kinds[key] = (kinds[key]||0)+1;
    });
    // 取 3 个样本看内容
    var samples = over.slice(0,3).map(function(td){
      var cs = getComputedStyle(td);
      var inner = td.querySelector('.up-tag');
      var sumEl = td.querySelector('.ch-sum');
      return {
        text: (td.textContent||'').trim().replace(/\\s+/g,' ').slice(0,120),
        title: td.getAttribute('title')||null,
        clientW: td.clientWidth, scrollW: td.scrollWidth,
        overflow: cs.overflow, textOverflow: cs.textOverflow, whiteSpace: cs.whiteSpace,
        wordBreak: cs.wordBreak, overflowWrap: cs.overflowWrap,
        rectH: Math.round(td.getBoundingClientRect().height),
        tagTitle: inner ? inner.getAttribute('title') : null,
        tagText: inner ? inner.textContent.trim() : null,
        sumText: sumEl ? sumEl.textContent.trim().slice(0,60) : null,
        sumTitle: sumEl ? sumEl.getAttribute('title') : null,
        sumOverflow: sumEl ? getComputedStyle(sumEl).textOverflow : null,
        sumScrollW: sumEl ? sumEl.scrollWidth : null,
        sumClientW: sumEl ? sumEl.clientWidth : null,
      };
    });
    // 对比：不溢出的格子长什么样
    var noOver = tds.filter(function(td){ return td.scrollWidth <= td.clientWidth + 1; }).slice(0,3).map(function(td){
      var inner = td.querySelector('.up-tag');
      return {
        text: (td.textContent||'').trim().replace(/\\s+/g,' ').slice(0,100),
        tagTitle: inner ? inner.getAttribute('title') : null,
        clientW: td.clientWidth, scrollW: td.scrollWidth,
      };
    });
    // 行高分布
    var hs = {};
    tds.forEach(function(td){ var h=Math.round(td.getBoundingClientRect().height); hs[h]=(hs[h]||0)+1; });
    // 所有行（含非ch列）的行高
    var rowHs = {};
    Array.from(document.querySelectorAll('#tbody tr:not(.detail)')).forEach(function(tr){
      var h=Math.round(tr.getBoundingClientRect().height); rowHs[h]=(rowHs[h]||0)+1;
    });
    return {
      totalCells: tds.length, overCount: over.length, kinds: kinds,
      samples: samples, noOverSamples: noOver,
      chCellHeights: hs, rowHeights: rowHs,
      colWidth: tds.length ? Math.round(tds[0].getBoundingClientRect().width) : null,
    };
  })()`);

  console.log(JSON.stringify(out, null, 2));
  ws.close();
  ch.kill();
  process.exit(0);
})().catch(e => { console.error('ERR', e.message); process.exit(1); });
