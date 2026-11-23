// CDP 验收脚本（11-21 · raw 页国家标签列修复 + 全站回归）
//
// 🔴 铁律（踩过的坑，写在这里防止重犯）：
//  1. Target.createTarget 在 headless 新版 Chrome 上必崩 → Inspector.targetCrashed
//     → WS 关闭 → pending promise 永不 resolve → 进程静默 exit 0、零报错。
//     必须复用已存在的 page target：Target.getTargets → Target.attachToTarget {flatten:true}。
//  2. 必须加 --no-sandbox --disable-setuid-sandbox --disable-features=RendererCodeIntegrity，
//     否则 attach 后立刻 crash（工具沙箱与 Chrome 沙箱冲突）。
//  3. WS 关闭时必须 reject 所有 pending promise —— 否则「静默 exit 0」伪装成成功。
//     静默成功是最危险的失败模式。
//  4. app_hover.js 的 MEDIA 在 IIFE 内，不是全局 → 不能用 typeof MEDIA 判断加载完成，
//     要用 DOM 证据（.app-mini-icon 数量）。
//  5. 页面内断言用 String.includes()；body.textContent 会算进 <script> 注释。
//
// 用法：node cdp_verify_raw.js <url> [更多 url...]
const WebSocket = require('ws');
const { spawn } = require('child_process');
const http = require('http');

const CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const PORT = 9333;

function getJSON(path) {
  return new Promise((res, rej) => {
    http.get({ host: '127.0.0.1', port: PORT, path }, (r) => {
      let d = '';
      r.on('data', (c) => (d += c));
      r.on('end', () => { try { res(JSON.parse(d)); } catch (e) { rej(e); } });
    }).on('error', rej);
  });
}

class CDP {
  constructor(ws) {
    this.ws = ws;
    this.id = 0;
    this.pending = new Map();
    this.events = [];
    ws.on('message', (raw) => {
      let m;
      try { m = JSON.parse(raw.toString()); } catch { return; }
      if (m.id && this.pending.has(m.id)) {
        const { resolve, reject } = this.pending.get(m.id);
        this.pending.delete(m.id);
        if (m.error) reject(new Error(JSON.stringify(m.error)));
        else resolve(m.result);
      } else if (m.method) {
        this.events.push(m);
      }
    });
    ws.on('close', () => {
      for (const [, p] of this.pending) p.reject(new Error('WS closed'));
      this.pending.clear();
    });
  }
  send(method, params = {}, sessionId) {
    const id = ++this.id;
    const payload = { id, method, params };
    if (sessionId) payload.sessionId = sessionId;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify(payload));
      setTimeout(() => {
        if (this.pending.has(id)) {
          this.pending.delete(id);
          reject(new Error('timeout: ' + method));
        }
      }, 60000);
    });
  }
}

let failures = 0;
function check(name, cond, detail) {
  if (cond) { console.log('  ok   ' + name); }
  else { console.log('  FAIL ' + name + (detail !== undefined ? '  → ' + JSON.stringify(detail) : '')); failures++; }
}

async function main() {
  const urls = process.argv.slice(2);
  if (!urls.length) { console.error('usage: node cdp_verify_raw.js <url> [...]'); process.exit(2); }

  const chrome = spawn(CHROME, [
    '--headless=new', '--disable-gpu', '--no-sandbox', '--disable-setuid-sandbox',
    '--disable-features=RendererCodeIntegrity', '--disable-dev-shm-usage',
    '--host-resolver-rules=MAP opening.yan.pub 127.0.0.1', '--remote-debugging-port=' + PORT,
    '--user-data-dir=/tmp/cdp_verify_raw_profile',
    'about:blank',
  ], { stdio: 'ignore' });

  const cleanup = () => { try { chrome.kill('SIGKILL'); } catch {} };
  process.on('exit', cleanup);

  // 等 Chrome 起来
  let ver = null;
  for (let i = 0; i < 40; i++) {
    try { ver = await getJSON('/json/version'); break; } catch { await new Promise(r => setTimeout(r, 500)); }
  }
  if (!ver) { console.error('Chrome 未启动'); cleanup(); process.exit(3); }
  console.log('Chrome:', ver['Browser']);

  const wsUrl = ver.webSocketDebuggerUrl;
  const ws = new WebSocket(wsUrl, { perMessageDeflate: false, maxPayload: 256 * 1024 * 1024 });
  await new Promise((res, rej) => { ws.on('open', res); ws.on('error', rej); });
  const cdp = new CDP(ws);

  const targets = await cdp.send('Target.getTargets');
  const page = targets.targetInfos.find((t) => t.type === 'page');
  if (!page) { console.error('找不到 page target'); cleanup(); process.exit(4); }
  const att = await cdp.send('Target.attachToTarget', { targetId: page.targetId, flatten: true });
  const sid = att.sessionId;

  await cdp.send('Page.enable', {}, sid);
  // 🔴 显式设置视口：headless 默认 800px，表格宽 1104px 会被误判横向溢出
  await cdp.send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false }, sid);
  await cdp.send('Runtime.enable', {}, sid);

  for (const url of urls) {
    console.log('\n=== ' + url + ' ===');
    await cdp.send('Page.navigate', { url }, sid);
    await new Promise((r) => setTimeout(r, 9000));   // 等 app_media.json (8MB) 下载

    const errs = cdp.events
      .filter((e) => e.method === 'Runtime.exceptionThrown')
      .map((e) => e.params.exceptionDetails?.exception?.description || e.params.exceptionDetails?.text);
    check('无 JS 运行时异常', errs.length === 0, errs.slice(0, 3));

    const evalJs = async (expr) => {
      const r = await cdp.send('Runtime.evaluate',
        { expression: expr, returnByValue: true, awaitPromise: true }, sid);
      if (r.exceptionDetails) {
        const d = r.exceptionDetails;
        throw new Error('eval: ' + (d.text || '') + ' | ' +
          JSON.stringify(d.exception && (d.exception.description || d.exception.value) || ''));
      }
      return r.result.value;
    };

    const isRaw = url.includes('/raw');
    if (isRaw) {
      const stats = await evalJs(`(function(){
        var tags = document.querySelectorAll('#tbody .tag-c');
        var more = document.querySelectorAll('#tbody .tag-c-more');
        // 国家标签列的最大宽度（列撑开的直接证据）
        var ths = document.querySelectorAll('#tbl thead th');
        var ccTh = null;
        for (var i=0;i<ths.length;i++) if (ths[i].textContent.indexOf('国家标签')>=0) ccTh=ths[i];
        var ccW = (ccTh && ccTh.getBoundingClientRect) ? ccTh.getBoundingClientRect().width : -1;
        var tblEl = document.getElementById('tbl');
        var thTexts = [];
        for (var ti=0; ti<ths.length; ti++) thTexts.push(ths[ti].textContent.trim());
        var decorated = 0;
        for (var j=0;j<tags.length;j++){
          if (tags[j].querySelector('.app-mini-icon') || tags[j].querySelector('.app-country-badge')
              || tags[j].querySelector('.app-price-badge')) decorated++;
        }
        // 🔴 11-21 语义回归：上架（商店上架）与上榜（进入榜单）必须是两列两个事实。
        var upCell = document.querySelector('#tbody tr:not(.detail) td.up');
        var chCell = document.querySelector('#tbody tr:not(.detail) td.ch');
        var chTags = Array.prototype.slice.call(
          document.querySelectorAll('#tbody tr:not(.detail) td.ch .up-tag'))
          // 🔴 11-22：标记改成小圆标后语义在 title 里
          .map(function(t){return (t.getAttribute('title')||'').trim()});
        // 🔴 11-22：上架列标记也改成小圆标 → 语义读 title
        var upTags = Array.prototype.slice.call(
          document.querySelectorAll('#tbody tr:not(.detail) td.up .up-tag'))
          .map(function(t){return (t.getAttribute('title')||'').trim()});
        return {
          tagCount: tags.length, moreCount: more.length, decorated: decorated,
          ccThWidth: Math.round(ccW),
          tableWidth: tblEl ? Math.round(tblEl.getBoundingClientRect().width) : -1,
          thTexts: thTexts,
          bodyScrollW: document.documentElement.scrollWidth,
          bodyClientW: document.documentElement.clientWidth,
          firstTagText: tags.length ? tags[0].textContent.trim() : '',
          firstTagHTML: tags.length ? tags[0].outerHTML.slice(0,220) : '',
          colCount: ths.length,
          chCellCount: document.querySelectorAll('#tbody tr:not(.detail) td.ch').length,
          upText: upCell ? upCell.textContent.replace(/\\s+/g,' ').trim() : null,
          chText: chCell ? chCell.textContent.replace(/\\s+/g,' ').trim() : null,
          chTagKinds: Array.prototype.slice.call(new Set(chTags)),
          chOverflow: (function(){
            const tds = Array.prototype.slice.call(document.querySelectorAll('#tbody tr:not(.detail) td.ch')).slice(0,60);
            return { n: tds.length, over: tds.filter(function(td){return td.scrollWidth > td.clientWidth + 1;}).length };
          })(),
          chTdHeights: (function(){
            const tds = Array.prototype.slice.call(document.querySelectorAll('#tbody tr:not(.detail) td.ch')).slice(0,60);
            const hs = tds.map(function(td){return Math.round(td.getBoundingClientRect().height);});
            return Array.prototype.slice.call(new Set(hs)).sort(function(a,b){return a-b;});
          })(),
          upTagKinds: Array.prototype.slice.call(new Set(upTags)),
          hasDaysFilter: !!document.getElementById('fDays'),
          hasChartDaysFilter: !!document.getElementById('fChartDays'),
          // 🔴 11-22：四粒度新进榜标签验收
          newKindTags: (function(){
            var o = {first:0, mkt:0, seg:0, re:0};
            var all = document.querySelectorAll('#tbody tr:not(.detail) td.ch .up-tag');
            for (var k=0;k<all.length;k++){
              var cn = all[k].className || '';
              if (cn.indexOf('up-first')>=0) o.first++;
              else if (cn.indexOf('up-mkt')>=0) o.mkt++;
              else if (cn.indexOf('up-seg')>=0) o.seg++;
              else if (cn.indexOf('up-re')>=0) o.re++;
            }
            return o;
          })(),
          newKindTagTitles: (function(){
            var out = {};
            ['up-first','up-mkt','up-seg','up-re'].forEach(function(c){
              var el = document.querySelector('#tbody tr:not(.detail) td.ch .'+c);
              out[c] = el ? (el.getAttribute('title')||'') : null;
            });
            return out;
          })(),
          hasNewFilter: !!document.getElementById('fNew'),
          newFilterOptions: (function(){
            var s2 = document.getElementById('fNew');
            return s2 ? Array.prototype.slice.call(s2.options).map(function(o){return o.value}) : null;
          })(),
          chRowHeightsAll: (function(){
            // 🔴 全表行高分布（不只前 60 行）—— 新标签可能只在后面的行出现
            var tds = document.querySelectorAll('#tbody tr:not(.detail) td.ch');
            var h = {};
            for (var i=0;i<tds.length;i++){ var v=Math.round(tds[i].getBoundingClientRect().height); h[v]=(h[v]||0)+1; }
            return h;
          })(),
        };
      })()`);
      console.log('  stats:', JSON.stringify(stats));

      check('国家标签列宽度被限制（未撑开）', stats.ccThWidth > 0 && stats.ccThWidth <= 380, stats.ccThWidth);
      check('国家标签未被注入 App 徽章（0 个被装饰）', stats.decorated === 0, stats.decorated);
      check('超 6 国时折叠为 +N', stats.moreCount > 0, stats.moreCount);
      check('页面无横向溢出', stats.bodyScrollW <= stats.bodyClientW + 2,
            { scrollW: stats.bodyScrollW, clientW: stats.bodyClientW });
      check('标签含名次（#N）', /#\d+/.test(stats.firstTagText), stats.firstTagText);
      // 🔴 11-21：上架/上榜 语义分离回归
      check('表格 9 列（上架/上榜 分列）', stats.colCount === 9, stats.colCount);
      check('存在独立「上榜」列', stats.chCellCount > 0, stats.chCellCount);
      // 🔴 11-22：四粒度新进榜标签验收
      // 旧断言「上榜列只出现今日新进榜/近7天进榜」已失效 ——
      // 11-22 把「新进榜」拆成四个粒度（首/市/榜/回），语义写进 title。
      check('新进榜筛选器存在', stats.hasNewFilter === true, stats.hasNewFilter);
      check('新进榜筛选器四粒度齐全',
        stats.newFilterOptions && ['all','first','market','seg','reentry']
          .every(function(v){return stats.newFilterOptions.indexOf(v)>=0;}), stats.newFilterOptions);
      check('四粒度标签均已渲染（首/市/榜/回）',
        stats.newKindTags.first > 0 && stats.newKindTags.mkt > 0 &&
        stats.newKindTags.seg > 0 && stats.newKindTags.re > 0, stats.newKindTags);
      check('「首」标签语义=全球首次上榜',
        /全球首次上榜/.test(stats.newKindTagTitles['up-first']||''), stats.newKindTagTitles['up-first']);
      check('「市」标签语义=新市场首登',
        /新市场首登/.test(stats.newKindTagTitles['up-mkt']||''), stats.newKindTagTitles['up-mkt']);
      check('「榜」标签语义=段级首登',
        /段级首登/.test(stats.newKindTagTitles['up-seg']||''), stats.newKindTagTitles['up-seg']);
      check('「回」标签语义=回归榜（非首次）',
        /回归榜/.test(stats.newKindTagTitles['up-re']||''), stats.newKindTagTitles['up-re']);
      // 🔴 新标签是 1 汉字小圆标，四个同时出现也不能撑破行高
      check('全表上榜列行高一致（新增四标签不撑行）',
        Object.keys(stats.chRowHeightsAll).length <= 1, stats.chRowHeightsAll);
      // 🔴 11-22：上架列不得溢出换行（否则同行所有 td 等高 → 行高暴涨）
      check('上榜列无横向溢出', stats.chOverflow.over === 0, stats.chOverflow);
      check('上榜列行高一致', stats.chTdHeights.length <= 1, stats.chTdHeights);
      check('上架列只出现上架维度标记',
        stats.upTagKinds.every(function(k){return /今天刚上架|本周新上架|上架 ≤180 天/.test(k);}), stats.upTagKinds);
      check('两个天数筛选器并存', stats.hasDaysFilter && stats.hasChartDaysFilter,
        [stats.hasDaysFilter, stats.hasChartDaysFilter]);

      // 展开交互
      const before = await evalJs(`document.querySelectorAll('#tbody .tag-c').length`);
      await evalJs(`(function(){var m=document.querySelector('#tbody .tag-c-more'); if(m) m.click(); return 1;})()`);
      await new Promise((r) => setTimeout(r, 600));
      const after = await evalJs(`document.querySelectorAll('#tbody .tag-c').length`);
      check('点 +N 可展开更多国家标签', after > before, { before, after });
    } else {
      const stats = await evalJs(`(function(){
        return {
          icons: document.querySelectorAll('.app-mini-icon').length,
          badges: document.querySelectorAll('.app-country-badge').length,
          priceBadges: document.querySelectorAll('.app-price-badge').length,
          bodyScrollW: document.documentElement.scrollWidth,
          bodyClientW: document.documentElement.clientWidth,
        };
      })()`);
      console.log('  stats:', JSON.stringify(stats));
      check('App 图标已注入', stats.icons > 0, stats.icons);
      check('页面无横向溢出', stats.bodyScrollW <= stats.bodyClientW + 2,
            { scrollW: stats.bodyScrollW, clientW: stats.bodyClientW });
    }
  }

  ws.close();
  cleanup();
  console.log('\n' + (failures === 0 ? 'ALL PASS' : 'FAILED (' + failures + ')'));
  process.exit(failures === 0 ? 0 : 1);
}

main().catch((e) => { console.error('FATAL', e); process.exit(1); });
