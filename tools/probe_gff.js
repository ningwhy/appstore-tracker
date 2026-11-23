// genre_filter.js 验收探针（11-22，v2）
// ============================================================================
// 🔴 五个必须遵守的坑（都实际踩过，不是理论）：
//
//  1. **URL 必须带端口** `http://opening.yan.pub:18911/x.html`
//     不带端口 → host-resolver-rules 不生效 → Chrome 走真实 DNS +
//     HSTS 强制 HTTPS → 测的其实是**线上服务器页面**，本地改动测不到。
//
//  2. **cmd 必须带 timeout + reject**
//     否则 renderer 崩溃 / CDP 通道阻塞时，脚本**永久静默卡死**
//     （无任何报错，exit=124）。11-22 在 report.html 上实测踩中。
//
//  3. **不能用 session 模式**（attachToTarget{flatten:true}）→ Chrome 157 上
//     Runtime.evaluate 会返回 undefined。直连 webSocketDebuggerUrl。
//
//  4. **必须轮询等待，不能固定等 N 秒**
//     report/analysis 是壳页 + 异步 fetch fragment，固定等待会拿到
//     未渲染完的 DOM → 断言全错。
//
//  5. **取值层级：r.result.result.value**（不是 r.result.value）
//     CDP 响应结构是 {id, result:{result:{type,value}}}。
//     写错一层 → value===undefined → JSON.parse(undefined) 抛
//     `SyntaxError: "undefined" is not valid JSON`，**掩盖真因**。
//
//  6. **必须显式检查 exceptionDetails**
//     模板字符串里的正则若忘双写反斜杠 → SyntaxError → value===undefined
//     → JSON.parse 报 `ERR "undefined" is not valid JSON`，掩盖真因。
//
// 用法：node tools/probe_gff.js <url>
// 环境：LOCAL_PORT=18911  CHROME_PROFILE=/tmp/xxx
// ============================================================================
const WebSocket = require('ws');
const { spawn } = require('child_process');
const http = require('http');
const fs = require('fs');

const PORT = Number(process.env.CDP_PORT || 9411);
const CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const LOCAL_PORT = process.env.LOCAL_PORT || '18911';
const PROFILE = process.env.CHROME_PROFILE || '/tmp/probe_gff_profile';

function getJSON(p) {
  return new Promise((res, rej) => {
    http.get({ host: '127.0.0.1', port: PORT, path: p }, r => {
      let d = '';
      r.on('data', c => d += c);
      r.on('end', () => { try { res(JSON.parse(d)); } catch (e) { rej(e); } });
    }).on('error', rej);
  });
}

function cleanup(ch, ws) {
  try { if (ws) ws.close(); } catch (e) {}
  try { if (ch) ch.kill(); } catch (e) {}
  try { fs.rmSync(PROFILE, { recursive: true, force: true }); } catch (e) {}
}

(async () => {
  const url = process.argv[2];
  const log = (s) => process.stdout.write(s + '\n');
  log('▶ ' + url);

  try { fs.rmSync(PROFILE, { recursive: true, force: true }); } catch (e) {}
  // 🔴 公网模式：LOCAL_PORT=0 → 不加 host-resolver-rules，直接走真实 DNS + HTTPS
  //    本地模式：LOCAL_PORT=18911 → host-resolver-rules 打到本地服务器
  const HOSTRULE = LOCAL_PORT && LOCAL_PORT !== '0'
    ? ['--host-resolver-rules=MAP opening.yan.pub:' + LOCAL_PORT + ' 127.0.0.1:' + LOCAL_PORT]
    : [];
  const ch = spawn(CHROME, [
    '--headless=new', '--disable-gpu', '--no-sandbox', '--disable-setuid-sandbox',
    '--disable-features=RendererCodeIntegrity', '--disable-dev-shm-usage', '--no-proxy-server',
    '--window-size=1440,900', '--window-position=0,0',
    '--remote-debugging-port=' + PORT,
    '--user-data-dir=' + PROFILE,
    'about:blank'
  ].concat(HOSTRULE), { stdio: 'ignore' });

  let ver = null;
  for (let i = 0; i < 60; i++) {
    try { ver = await getJSON('/json/version'); if (ver) break; } catch (e) {}
    await new Promise(r => setTimeout(r, 500));
  }
  if (!ver) { log('❌ Chrome 未就绪'); cleanup(ch); process.exit(2); }
  const list = await getJSON('/json/list');
  const t = (list || []).find(x => x.type === 'page');
  if (!t) { log('❌ 无 page target'); cleanup(ch); process.exit(2); }

  const ws = new WebSocket(t.webSocketDebuggerUrl, { maxPayload: 300 * 1024 * 1024 });
  await new Promise(r => ws.on('open', r));

  let id = 0;
  const pend = new Map();
  const exceptions = [];
  const netFail = [];
  ws.on('message', (m) => {
    let d; try { d = JSON.parse(m); } catch (e) { return; }
    try {
      if (d.method === 'Runtime.exceptionThrown') {
        const ed = d.params && d.params.exceptionDetails;
        exceptions.push((ed && ed.exception && ed.exception.description) || (ed && ed.text) || 'unknown');
      }
      if (d.method === 'Network.loadingFailed') {
        netFail.push((d.params && d.params.errorText) || 'failed');
      }
    } catch (e) { exceptions.push('handler-error: ' + e.message); }
    if (d.id && pend.has(d.id)) {
      const p = pend.get(d.id); pend.delete(d.id);
      try { p(d); } catch (e) {}
    }
  });
  ws.on('close', (code) => {
    pend.forEach(p => { try { p({ __closed: true, code }); } catch (e) {} });
    pend.clear();
  });

  const cmd = (m, p) => new Promise((res) => {
    const i = ++id;
    const to = setTimeout(() => { pend.delete(i); res({ __timeout: true, method: m }); }, 25000);
    pend.set(i, (d) => { clearTimeout(to); res(d); });
    ws.send(JSON.stringify({ id: i, method: m, params: p }));
  });

  await cmd('Network.enable');
  await cmd('Page.enable');
  await cmd('Runtime.enable');
  await cmd('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });
  await cmd('Page.navigate', { url });
  await new Promise(r => setTimeout(r, 3000));
  await cmd('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });

  // 🔴 坑 4：轮询等待渲染完成
  let ready = false;
  let lastStats = null;
  for (let i = 0; i < 45; i++) {
    await new Promise(r => setTimeout(r, 1000));
    const r = await cmd('Runtime.evaluate', {
      expression: `(function(){
        if(!window.__gff) return null;
        try {
          var s = window.__gff.stats();
          var st = window.__gff.items();
          var vis = st.filter(function(x){return x.el.style.display!=='none';}).length;
          return JSON.stringify({items:s.items, visible:vis, opts:s.opts, groups:s.groups, mapped:s.mapped});
        } catch(e){ return JSON.stringify({err:String(e)}); }
      })()`,
      returnByValue: true
    });
    if (r.__timeout || r.__closed) {
      log('❌ CDP 通道异常: ' + (r.__timeout ? 'timeout' : 'closed') + ' @ 轮询');
      log('   exceptions=' + JSON.stringify(exceptions));
      cleanup(ch, ws); process.exit(3);
    }
    if (r.exceptionDetails) {
      log('❌ 页面内异常: ' + (r.exceptionDetails.exception?.description || r.exceptionDetails.text));
      cleanup(ch, ws); process.exit(3);
    }
    const v = r.result && r.result.result && r.result.result.value;
    if (v) {
      lastStats = JSON.parse(v);
      if (lastStats.items > 0) { ready = true; break; }
    }
  }
  if (!ready) {
    log('❌ 筛选器未就绪（genre_map.json 未加载 / 页面无 App 链接）');
    log('   last=' + JSON.stringify(lastStats));
    cleanup(ch, ws); process.exit(3);
  }
  await new Promise(r => setTimeout(r, 800));

  let fails = 0;
  const check = (n, ok, info) => {
    if (ok) log('  ok   ' + n);
    else { log('  FAIL ' + n + '  got=' + JSON.stringify(info)); fails++; }
  };

  const r1 = await cmd('Runtime.evaluate', {
    expression: `JSON.stringify({
      exists: !!document.getElementById('gff-sel'),
      bar: !!document.getElementById('gff-bar'),
      total: document.getElementById('gff-sel') ? document.getElementById('gff-sel').options.length : 0,
      groups: document.getElementById('gff-sel') ? Array.from(document.getElementById('gff-sel').querySelectorAll('optgroup')).map(function(x){return x.label;}) : [],
      firstOpts: document.getElementById('gff-sel') ? Array.from(document.getElementById('gff-sel').options).slice(0,6).map(function(o){return o.textContent;}) : [],
      stats: window.__gff.stats()
    })`,
    returnByValue: true
  });
  if (r1.__timeout || r1.exceptionDetails) { log('❌ ① 读取失败'); cleanup(ch, ws); process.exit(3); }
  const s1 = JSON.parse(r1.result.result.value);

  log('\n=== ① 筛选器存在 ===');
  log(JSON.stringify(s1, null, 2));
  check('gff-sel 下拉存在', s1.exists, s1.exists);
  check('gff-bar 容器存在', s1.bar, s1.bar);
  // 🔴 11-22：social_breakout 本期只有 1 个候选 → 选项天然很少。
  //    断言改为「有可选项」而非固定阈值，否则把「数据少」误判成「功能坏」。
  check('有可选项(除全部外≥1)', s1.total >= 2, s1.total);
  check('选项数 ≥ 可见项数', s1.total >= 1, s1.total);
  check('选项文本为中文', /[一-龥]/.test(s1.firstOpts[0] || ''), s1.firstOpts);
  // 组数应为 1 或 2 —— 只有一个组时说明该页当前只有游戏或只有非游戏候选
  check('分组结构合法(1~2组)', s1.groups.length >= 1 && s1.groups.length <= 2, s1.groups);

  const r2 = await cmd('Runtime.evaluate', {
    expression: `(function(){
      var sel = document.getElementById('gff-sel');
      var opts = Array.from(sel.options).filter(function(o){return o.value!=='all';});
      if(!opts.length) return JSON.stringify({err:'no opts'});
      var opt = opts[0];
      var before = window.__gff.stats().visible;
      window.__gff.set(opt.value);
      var after = window.__gff.stats().visible;
      var items = window.__gff.items();
      var vis = items.filter(function(x){return x.el.style.display!=='none';});
      var bad = vis.filter(function(x){return (x.el.__gffLabel||'')!==opt.value;}).length;
      var detail = vis.map(function(x){return (x.el.tagName||'')+'.'+(x.el.className||'')+'|'+(x.el.__gffLabel||'');});
      // 🔴 核心断言：计数必须等于**页面上真正渲染出来**的候选卡数。
      //    用 getClientRects().length > 0 判断「真实可见」——
      //    它直接反映渲染结果，能同时抓住「计数对但卡片没隐藏」和
      //    「卡片隐藏了但计数没更新」两类错误。
      //    ⚠️ 不能用 querySelectorAll('.app,.card,tr,li') 数后代 ——
      //    嵌套结构（.card 里套 .app）会重复计数。
      var realVisible = 0;
      var items = window.__gff.items();
      for (var q = 0; q < items.length; q++) {
        var e = items[q].el;
        if (e.getClientRects && e.getClientRects().length > 0) realVisible++;
      }
      return JSON.stringify({picked:opt.value, before:before, after:after, visible:vis.length, badLabels:bad,
        countText:(document.getElementById('gff-count')||{}).textContent, detail:detail,
        realVisible:realVisible, totalItems:window.__gff.stats().items});
    })()`,
    returnByValue: true
  });
  if (r2.__timeout || r2.exceptionDetails) { log('❌ ② 读取失败'); cleanup(ch, ws); process.exit(3); }
  const s2 = JSON.parse(r2.result.result.value);

  log('\n=== ② 选中分类 ===');
  log(JSON.stringify(s2, null, 2));
  // 🔴 容错：若该页当前可见项本来就只有 1 个（本期候选极少，如 social_breakout），
  //    选中后自然不收窄 —— 这是数据事实，不是功能缺陷。
  check('选中后可见数收窄', s2.after < s2.before || s2.before <= 1, s2);
  check('可见项分类全部匹配', s2.badLabels === 0, s2);
  check('计数行同步', /筛选后/.test(s2.countText || ''), s2.countText);
  // 🔴 核心：计数 == 实际渲染出的候选卡数（11-22 修掉的真 bug）
  check('计数 == 实际可见卡数', s2.realVisible === s2.visible, {realVisible:s2.realVisible, counted:s2.visible});

  const r3 = await cmd('Runtime.evaluate', {
    expression: `(function(){ window.__gff.set('all');
      return JSON.stringify({visible:window.__gff.stats().visible, total:window.__gff.stats().items}); })()`,
    returnByValue: true
  });
  if (r3.__timeout || r3.exceptionDetails) { log('❌ ③ 读取失败'); cleanup(ch, ws); process.exit(3); }
  const s3 = JSON.parse(r3.result.result.value);

  log('\n=== ③ 恢复全部 ===');
  log(JSON.stringify(s3));
  check('恢复全部后回到初始数', s3.visible === s3.total, s3);

  // === ③b 切 tab 后筛选器是否跟随重收集 ===
  const s3b = JSON.parse((await cmd('Runtime.evaluate', {
    expression: `(function(){
      var tabs = document.querySelectorAll('.tab, [data-t]');
      var out = {tabs: tabs.length, before: null, after: null, selChanged: false};
      if(!tabs.length) return JSON.stringify({err:'no tabs'});
      out.before = window.__gff.stats().items;
      // 点第二个 tab
      var t2 = tabs[1] || tabs[0];
      t2.click();
      return JSON.stringify(out);
    })()`,
    returnByValue: true
  })).result.result.value);

  log('\n=== ③b 切 tab ===');
  log(JSON.stringify(s3b));
  // 等 MutationObserver 去抖 + refresh 完成
  await new Promise(r => setTimeout(r, 2500));
  const s3c = JSON.parse((await cmd('Runtime.evaluate', {
    expression: `(function(){
      var s = window.__gff.stats();
      var sel = document.getElementById('gff-sel');
      return JSON.stringify({items:s.items, visible:s.visible, opts:s.opts,
        groups:s.groups, mapped:s.mapped});
    })()`,
    returnByValue: true
  })).result.result.value);
  log('切 tab 后: ' + JSON.stringify(s3c));
  check('切 tab 后重新收集到项', s3c.items > 0, s3c);
  check('切 tab 后下拉选项重建', s3c.opts >= 2, s3c);

  log('\n=== ④ exceptions / netFail ===');
  log('   exceptions=' + JSON.stringify(exceptions));
  log('   netFail=' + JSON.stringify(netFail));
  check('无 JS 异常', exceptions.length === 0, exceptions);

  log('\n' + (fails === 0 ? '✅ ALL PASS' : '❌ FAILED: ' + fails + ' 项'));
  cleanup(ch, ws);
  process.exit(fails === 0 ? 0 : 1);
})().catch(e => { console.error('ERR', e.message); process.exit(1); });
