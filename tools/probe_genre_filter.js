// 二级分类筛选器专项验收（11-22）
//
// 要回答：
//   ① fGenre 下拉是否生成、选项是否按 游戏/非游戏 分组
//   ② 选一个具体二级分类后，表格行数是否正确收窄
//   ③ 与 fGame 的联动是否生效（选「仅游戏」后非游戏分类消失）
//   ④ reset 是否能清空
//   ⑤ 分类列是否显示「主类 · 二级类」
//
// 用法：node tools/probe_genre_filter.js <url>

const WebSocket = require('ws');
const { spawn } = require('child_process');
const http = require('http');

const PORT = 9363;
const CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const LOCAL_PORT = process.env.LOCAL_PORT || '18911';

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
    '--window-size=1440,900', '--window-position=0,0',
    '--host-resolver-rules=MAP opening.yan.pub:' + LOCAL_PORT + ' 127.0.0.1:' + LOCAL_PORT,
    '--remote-debugging-port=' + PORT, '--user-data-dir=' + (process.env.CHROME_PROFILE || '/tmp/probe_genre_profile'),
    'about:blank',
  ], { stdio: 'ignore' });

  let ver = null;
  for (let i = 0; i < 60; i++) {
    try { ver = await getJSON('/json/version'); if (ver) break; } catch (e) {}
    await new Promise(r => setTimeout(r, 500));
  }
  if (!ver) { console.error('❌ Chrome 未就绪'); ch.kill(); process.exit(2); }
  const list = await getJSON('/json/list');
  const t = (list || []).find(x => x.type === 'page');
  if (!t) { console.error('❌ 无 page target'); ch.kill(); process.exit(2); }

  const ws = new WebSocket(t.webSocketDebuggerUrl, { maxPayload: 200 * 1024 * 1024 });
  await new Promise(r => ws.on('open', r));

  let id = 0; const pend = new Map(); const exceptions = [];
  ws.on('message', (m) => {
    const d = JSON.parse(m);
    if (d.method === 'Runtime.exceptionThrown') {
      exceptions.push(d.params.exceptionDetails.exception?.description || d.params.exceptionDetails.text);
    }
    if (d.id && pend.has(d.id)) {
      const p = pend.get(d.id); pend.delete(d.id);
      d.error ? p.rej(new Error(JSON.stringify(d.error))) : p.res(d.result);
    }
  });
  const cmd = (method, params = {}) => new Promise((res, rej) => {
    const i = ++id; pend.set(i, { res, rej }); ws.send(JSON.stringify({ id: i, method, params }));
  });
  const ev = (m, p) => cmd(m, p);
  async function evalJS(expr) {
    const r = await ev('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true });
    if (r.exceptionDetails) {
      throw new Error('页面内异常: ' + (r.exceptionDetails.exception?.description || r.exceptionDetails.text));
    }
    return (r.result && r.result.value !== undefined) ? r.result.value : null;
  }

  await ev('Page.enable'); await ev('Runtime.enable');
  await ev('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });
  await ev('Page.navigate', { url });
  await new Promise(r => setTimeout(r, 5000));
  await ev('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });

  let ready = false;
  for (let i = 0; i < 40; i++) {
    await new Promise(r => setTimeout(r, 1500));
    const n = await evalJS("document.querySelectorAll('#tbody tr:not(.detail)').length");
    if (n && n > 50) { ready = true; break; }
  }
  if (!ready) { console.error('❌ 表格未渲染'); ch.kill(); process.exit(1); }
  await new Promise(r => setTimeout(r, 1500));

  let fails = 0;
  const check = (name, ok, got) => {
    console.log((ok ? '  ok   ' : '  FAIL ') + name + (ok ? '' : '  got=' + JSON.stringify(got)));
    if (!ok) fails++;
  };

  // ① 下拉结构
  const s1 = JSON.parse(await evalJS(`(function(){
    const sel = document.getElementById('fGenre');
    if (!sel) return JSON.stringify({err:'no fGenre'});
    const groups = Array.from(sel.querySelectorAll('optgroup')).map(g=>({
      label: g.label, n: g.querySelectorAll('option').length,
      first: (g.querySelector('option')||{}).textContent
    }));
    return JSON.stringify({
      exists: true,
      total: sel.options.length,
      firstValue: sel.options[0] ? sel.options[0].value : null,
      groups: groups,
      hasAll: !!Array.from(sel.options).find(o=>o.value==='all'),
      sampleOpts: Array.from(sel.options).slice(1,6).map(o=>o.value),
      rowCount: document.querySelectorAll('#tbody tr:not(.detail)').length,
      countLine: document.getElementById('countLine').textContent,
    });
  })()`));
  console.log('=== ① 下拉结构 ===');
  console.log(JSON.stringify(s1, null, 2));
  check('fGenre 下拉存在', s1.exists, s1);
  check('有「全部」选项', s1.hasAll, s1.sampleOpts);
  check('按 游戏/非游戏 分组（2 个 optgroup）', s1.groups.length === 2, s1.groups);
  check('选项数合理（>10）', s1.total > 10, s1.total);
  check('选项值为中文（如「模拟」「效率」）', /[一-龥]/.test(s1.sampleOpts[0]||''), s1.sampleOpts);

  // ② 选一个游戏二级分类 → 行数收窄
  const s2 = JSON.parse(await evalJS(`(function(){
    const sel = document.getElementById('fGenre');
    const gameGrp = Array.from(sel.querySelectorAll('optgroup')).find(g=>g.label==='游戏');
    if (!gameGrp) return JSON.stringify({err:'no game group'});
    const opt = gameGrp.querySelector('option');
    const before = document.querySelectorAll('#tbody tr:not(.detail)').length;
    sel.value = opt.value;
    apply();
    const after = document.querySelectorAll('#tbody tr:not(.detail)').length;
    // 抽查：所有行的分类列都应包含该二级分类
    const rows = Array.from(document.querySelectorAll('#tbody tr:not(.detail)'));
    const cats = rows.map(r=>{ const td=r.querySelector('td.cats'); return td?td.textContent.trim():''; });
    const hit = cats.filter(c=>c.indexOf(opt.textContent.replace(/ · \\d+$/,''))>=0).length;
    return JSON.stringify({
      picked: opt.value, optText: opt.textContent,
      before: before, after: after,
      allMatch: hit, rows: rows.length,
      countLine: document.getElementById('countLine').textContent
    });
  })()`));
  console.log('\n=== ② 选中游戏二级分类 ===');
  console.log(JSON.stringify(s2, null, 2));
  check('选中后行数收窄', s2.after < s2.before, s2);
  check('所有行分类列都匹配该二级分类', s2.allMatch === s2.rows, s2);
  check('计数行同步更新', /显示/.test(s2.countLine||''), s2.countLine);

  // ③ 与 fGame 联动
  const s3 = JSON.parse(await evalJS(`(function(){
    const sel = document.getElementById('fGenre');
    const g = document.getElementById('fGame');
    const before = Array.from(sel.querySelectorAll('optgroup')).map(x=>x.label);
    g.value = 'game'; syncGenreOptions();
    const after = Array.from(sel.querySelectorAll('optgroup')).map(x=>x.label);
    const nOpts = sel.options.length;
    // 切到非游戏
    g.value = 'nongame'; syncGenreOptions();
    const after2 = Array.from(sel.querySelectorAll('optgroup')).map(x=>x.label);
    const nOpts2 = sel.options.length;
    g.value = 'all'; syncGenreOptions();
    const after3 = Array.from(sel.querySelectorAll('optgroup')).map(x=>x.label);
    const nOpts3 = sel.options.length;
    return JSON.stringify({before, after, nOpts, after2, nOpts2, after3, nOpts3});
  })()`));
  console.log('\n=== ③ 与游戏筛选联动 ===');
  console.log(JSON.stringify(s3, null, 2));
  check('选「仅游戏」后只剩游戏组', s3.after.length === 1 && s3.after[0] === '游戏', s3.after);
  check('选「仅非游戏」后只剩非游戏组', s3.after2.length === 1 && s3.after2[0] === '非游戏', s3.after2);
  check('恢复「全部」后两组都回来', s3.after3.length === 2, s3.after3);

  // ④ reset
  const s4 = JSON.parse(await evalJS(`(function(){
    const sel = document.getElementById('fGenre');
    sel.value = sel.options[1] ? sel.options[1].value : 'all';
    apply();
    const mid = document.querySelectorAll('#tbody tr:not(.detail)').length;
    resetFilters();
    const sel2 = document.getElementById('fGenre');
    return JSON.stringify({
      midRows: mid,
      afterResetValue: sel2.value,
      afterResetRows: document.querySelectorAll('#tbody tr:not(.detail)').length,
      fGame: document.getElementById('fGame').value,
      groups: Array.from(sel2.querySelectorAll('optgroup')).map(x=>x.label),
    });
  })()`));
  console.log('\n=== ④ 重置 ===');
  console.log(JSON.stringify(s4, null, 2));
  check('重置后 fGenre 回到「全部」', s4.afterResetValue === 'all', s4.afterResetValue);
  check('重置后两组都恢复', s4.groups.length === 2, s4.groups);
  check('重置后 fGame 回到「全部」', s4.fGame === 'all', s4.fGame);

  // ⑤ 筛选面板是否仍单行 + 无溢出
  const s5 = JSON.parse(await evalJS(`(function(){
    const fg = Array.from(document.querySelectorAll('.panel .row .fgroup'));
    const tops = fg.map(g=>Math.round(g.getBoundingClientRect().top)).sort((a,b)=>a-b);
    let rows = 0;
    for (let i=0;i<tops.length;i++){ if(i===0||tops[i]-tops[i-1]>6) rows++; }
    return JSON.stringify({
      filterRows: rows, tops: tops, fgroups: fg.length,
      innerWidth: window.innerWidth,
      noHScroll: document.documentElement.scrollWidth <= window.innerWidth + 1,
      docScrollW: document.documentElement.scrollWidth,
    });
  })()`));
  console.log('\n=== ⑤ 面板排版 ===');
  console.log(JSON.stringify(s5, null, 2));
  check('筛选面板占 1 行', s5.filterRows === 1, s5.tops);
  check('页面无横向溢出', s5.noHScroll, s5);

  console.log('\n=== exceptions ===');
  exceptions.slice(-8).forEach(m => console.log('  ' + m));
  check('无 JS 异常', exceptions.length === 0, exceptions.length);

  console.log('\n' + (fails === 0 ? 'ALL PASS' : 'FAILED: ' + fails + ' 项'));
  ch.kill();
  process.exit(fails === 0 ? 0 : 1);
})().catch(e => { console.error('ERR', e.message); process.exit(1); });
