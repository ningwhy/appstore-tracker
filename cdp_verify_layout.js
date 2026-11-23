// CDP 排版专项验收（11-21 raw 页重排后）
// 检查点：① 国家标签列不再逐国平铺  ② 筛选 chips 折叠生效
//         ③ 无字面量 +{restC} 残留  ④ 各列实际宽度与内容行数
const WebSocket = require('ws');
const { spawn } = require('child_process');
const http = require('http');

const PORT = 9351;
const CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
// 🔴 11-21：本地自测时用别的端口（macOS 的 80 端口被系统占用）。
//    --host-resolver-rules 只映射主机名，端口必须一致 → 用 PORT_OVERRIDE 环境变量。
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
    // 🔴 11-22：headless Chrome 的视口靠启动参数更可靠（CDP 的
    //    setDeviceMetricsOverride 在部分版本导航后会被重置回 800px，
    //    导致「筛选器换行」这类宽度断言全部失真）。
    '--window-size=1440,900', '--window-position=0,0',
    '--host-resolver-rules=MAP opening.yan.pub:' + LOCAL_PORT + ' 127.0.0.1:' + LOCAL_PORT,
    '--remote-debugging-port=' + PORT, '--user-data-dir=' + (process.env.CHROME_PROFILE || '/tmp/layout_verify_profile'),
    'about:blank',
  ], { stdio: 'ignore' });

  let ver = null;
  // 🔴 11-22：重试 40 次（20s）不够 —— 新 profile 首次启动要下载字体/初始化，
  //    实测偶尔超过 20s。延长到 90 次（45s），且**失败时明确报错**，
  //    否则下面 getJSON('/json/list') 拿到 undefined 会报
  //    「"undefined" is not valid JSON」，掩盖真实原因。
  for (let i = 0; i < 90; i++) {
    try { ver = await getJSON('/json/version'); if (ver) break; } catch (e) {}
    await new Promise(r => setTimeout(r, 500));
  }
  if (!ver) {
    console.error('❌ Chrome 调试端口未就绪（' + PORT + '），请检查是否被占用或 Chrome 启动失败');
    try { ch.kill(); } catch (e) {}
    process.exit(2);
  }
  const list = await getJSON('/json/list');
  const t = (list || []).find(x => x.type === 'page');
  if (!t) {
    console.error('❌ 没有找到 page target（type=page），Chrome 状态异常');
    try { ch.kill(); } catch (e) {}
    process.exit(2);
  }
  const ws = new WebSocket(t.webSocketDebuggerUrl, { maxPayload: 200 * 1024 * 1024 });
  await new Promise(r => ws.on('open', r));

  let id = 0; const pend = new Map(); const errors = [];
  ws.on('message', (m) => {
    const d = JSON.parse(m);
    if (d.method === 'Runtime.exceptionThrown') {
      errors.push(d.params.exceptionDetails.exception?.description || d.params.exceptionDetails.text);
    }
    if (d.id && pend.has(d.id)) {
      const p = pend.get(d.id); pend.delete(d.id);
      d.error ? p.rej(new Error(JSON.stringify(d.error))) : p.res(d.result);
    }
  });
  const cmd = (method, params = {}) => new Promise((res, rej) => {
    const i = ++id; pend.set(i, { res, rej }); ws.send(JSON.stringify({ id: i, method, params }));
  });
  // 🔴 11-22：不再用 Target.attachToTarget + sessionId。
  //    直连 page target 的 webSocketDebuggerUrl 发送命令（不带 sessionId），
  //    与已验证可用的 tools/probe_*.js 保持完全一致 —— session 模式在
  //    Chrome 157 上会让 Runtime.evaluate 返回 undefined 而不报错。
  const ev = (m, p) => cmd(m, p);
  await ev('Page.enable', {}); await ev('Runtime.enable', {});
  // 🔴 必须显式设置视口：headless 默认 800px，表格 1104px 会被误判成「横向溢出」。
  //    真实用户视口 ≥1180px（.wrap max-width:1180px）。
  await ev('Emulation.setDeviceMetricsOverride', {
    width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });
  await ev('Page.navigate', { url });
  await new Promise(r => setTimeout(r, 20000));
  // 🔴 11-22：导航后**补设一次**视口 —— headless 部分版本导航会重置视口，
  //    实测出现过 innerWidth=756（headless 默认 800 减去滚动条）。
  //    宽度相关断言（筛选器行数、横向溢出）在错误视口下全部失真。
  await ev('Emulation.setDeviceMetricsOverride', {
    width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });

  const expr = `(() => {
    const out = {};
    // ① 国家标签列：每格有多少行、多少个标签
    // 🔴 11-21：列数从 9 → 8（上架日期/上架天数合并为「上架」列），
    //    国家标签列的序号从第 8 列变成第 7 列。验收脚本必须跟着改，
    //    否则会静默取到「最佳排名」列（firstCell = "#1" 即征兆）→ 误判为「无摘要」。
    const cells = Array.from(document.querySelectorAll('#tbody tr:not(.detail) td.cc-cell'));
    // 行高（含所有列）—— 排版是否被撑开，看的是整行高度
    const rowsAll = Array.from(document.querySelectorAll('#tbody tr:not(.detail)'));
    out.rowHeights = rowsAll.slice(0,20).map(r=>Math.round(r.getBoundingClientRect().height));
    // 🔴 11-22 诊断：全表行高分布 + 53px 行的索引与特征
    {
      const hMap = {}, tallRows = [];
      rowsAll.forEach((r, i) => {
        const h = Math.round(r.getBoundingClientRect().height);
        hMap[h] = (hMap[h]||0)+1;
        if (h > 40) tallRows.push(i);
      });
      out.allRowHeightDist = hMap;
      out.allRowCount = rowsAll.length;
      out.tallRowIdx = tallRows.slice(0,12);
      out.tallRowTotal = tallRows.length;
      // 取第一个 53px 行，逐 td 看行盒
      if (tallRows.length) {
        const tr = rowsAll[tallRows[0]];
        const range = document.createRange();
        out.tallRowCells = Array.from(tr.children).map((td, i) => {
          range.selectNodeContents(td);
          const rs = Array.from(range.getClientRects()).map(x=>({w:Math.round(x.width),h:Math.round(x.height),top:Math.round(x.top)}));
          return { i, cls: td.className||'-', nBoxes: rs.length, boxes: rs,
                   txt: td.textContent.replace(/\\s+/g,' ').trim().slice(0,26) };
        });
        out.tallRowIdx0 = tallRows[0];
        // 分类 td 的内部结构 + 计算样式
        const ctTd = tr.querySelector('td.cats');
        if (ctTd) {
          const ctEl = ctTd.querySelector('.ct');
          const ccs = ctEl ? getComputedStyle(ctEl) : null;
          const ctr = ctEl ? ctEl.getBoundingClientRect() : null;
          out.tallCats = {
            tdH: Math.round(ctTd.getBoundingClientRect().height),
            tdScrollW: ctTd.scrollWidth, tdClientW: ctTd.clientWidth,
            inner: ctTd.innerHTML.slice(0,120),
            elH: ctr ? Math.round(ctr.height) : null,
            elW: ctr ? Math.round(ctr.width) : null,
            elScrollW: ctEl ? ctEl.scrollWidth : null,
            elClientW: ctEl ? ctEl.clientWidth : null,
            disp: ccs ? ccs.display : null,
            ws: ccs ? ccs.whiteSpace : null,
            ow: ccs ? ccs.overflowWrap : null,
            wb: ccs ? ccs.wordBreak : null,
            of: ccs ? ccs.overflow : null,
            maxW: ccs ? ccs.maxWidth : null,
            lh: ccs ? ccs.lineHeight : null,
          };
        }
        // App 名 td 的内部结构
        const a = tr.querySelector('td.name a');
        if (a) {
          const ar = a.getBoundingClientRect();
          const acs = getComputedStyle(a);
          out.tallA = {
            h: Math.round(ar.height), w: Math.round(ar.width),
            disp: acs.display, alignItems: acs.alignItems, flexWrap: acs.flexWrap,
            children: Array.from(a.children).map(k => {
              const kr = k.getBoundingClientRect();
              const kcs = getComputedStyle(k);
              return { tag: k.tagName, cls: (k.className||''), h: Math.round(kr.height),
                       w: Math.round(kr.width), disp: kcs.display, flex: kcs.flex,
                       minWidth: kcs.minWidth, txt: k.textContent.replace(/\\s+/g,' ').trim().slice(0,24) };
            })
          };
        }
      }
    }
    out.maxRowH = Math.max(...out.rowHeights, 0);
    out.avgRowH = +(out.rowHeights.reduce((a,b)=>a+b,0)/Math.max(out.rowHeights.length,1)).toFixed(1);
    // 国家标签格自身高度
    const ccH = cells.map(c=>Math.round(c.getBoundingClientRect().height));
    out.maxCcCellH = Math.max(...ccH, 0);
    out.ccCells = cells.length;
    out.tagsPerCell = +(cells.map(c=>c.querySelectorAll('.tag-c').length).reduce((a,b)=>a+b,0)/Math.max(cells.length,1)).toFixed(2);
    out.hasSummary = cells.filter(c=>c.querySelector('.cc-sum')).length;
    out.firstCell = cells[0] ? cells[0].innerText.replace(/\\n/g,' | ') : null;
    // ② 字面量 +{restC} 残留
    out.restCLiteral = (document.body.textContent.match(/\\+\\{restC\\}/g)||[]).length;
    out.restCProper = document.querySelectorAll('.tag-c-more').length;
    // ③ 筛选 chips
    const chips = document.querySelectorAll('#countryChips .chip');
    out.chipCount = chips.length;
    out.chipRows = Math.max(1, Math.round(document.getElementById('countryChips').getBoundingClientRect().height/26));
    out.ccFoldBtn = (document.getElementById('ccFoldBtn')||{}).textContent||null;
    out.ccCount = (document.getElementById('ccCount')||{}).textContent||null;
    // ④ 整表宽度 / 有效列
    const tbl = document.getElementById('tbl');
    out.tblWidth = Math.round(tbl.getBoundingClientRect().width);
    out.thWidths = Array.from(document.querySelectorAll('#tbl thead th')).map(th=>Math.round(th.getBoundingClientRect().width));
    out.noHScroll = document.body.scrollWidth <= document.body.clientWidth + 1;
    // 🔴 11-22：视口自检 —— 所有宽度相关断言的前提。
    //    headless Chrome 若没拿到 1440 视口（实测出现过 756），
    //    「筛选器占 1 行」「无横向溢出」等断言会**假失败或假通过**。
    out.innerWidth = window.innerWidth;
    out.viewportOk = (window.innerWidth === 1440);
    // ⑤ 🔴 11-21 核心目标：App 名后的**重复徽章**必须为 0
    //    （付费 / 💰价格 / 📱二级分类 / 🌍N国 / 游戏非游戏 / 当日新上榜 …）
    //    这些信息分别在 榜单类型列 / 分类列 / 国家标签列 / 上架列 里已有。
    //    判据：App 链接内除图标外不应再有 .app-paid-badge/.app-price-badge/
    //    .app-genre-badge/.app-country-badge，以及旧的 .badge-game 等。
    const nameLinks = Array.from(document.querySelectorAll('#tbody tr:not(.detail) td.name a'));
    out.appLinkCount = nameLinks.length;
    const dupSel = '.app-paid-badge,.app-price-badge,.app-genre-badge,.app-country-badge,.badge-game,.badge-nongame,.badge-today,.badge-week,.badge-new';
    out.dupBadges = document.querySelectorAll('#tbody tr:not(.detail) td.name a ' + dupSel).length;
    // App 名单行截断：名字 span 不应换行（高度应 ≈ 单行）
    const nms = Array.from(document.querySelectorAll('#tbody tr:not(.detail) td.name a .nm'));
    out.nmMaxH = Math.max(...nms.map(n=>Math.round(n.getBoundingClientRect().height)), 0);
    // 首屏可见行数（排版是否真的变紧凑）
    out.visibleRows = rowsAll.filter(r=>{const b=r.getBoundingClientRect();return b.top<window.innerHeight&&b.bottom>0}).length;
    // 分类列应为中文（说明 CAT_ZH 生效）
    const catCell = document.querySelector('#tbody tr:not(.detail) td.cats');
    out.firstCat = catCell ? catCell.textContent.trim() : null;
    // 上架列：日期 + 天数 合一
    // 🔴 分隔符「·」是 CSS ::after 渲染的 —— textContent/innerText **读不到**
    //    （MEMORY 铁律）。所以「日期和天数是否被正确分隔」不能用文本正则判断，
    //    要用几何：.up-d 的右边界 与 .up-t 的左边界之间必须留有间距。
    const upCell = document.querySelector('#tbody tr:not(.detail) td.up');
    out.firstUp = upCell ? upCell.textContent.trim().replace(/\\s+/g,' ') : null;
    out.firstUpHasDay = !!(upCell && /\\d+\\s*天/.test(upCell.textContent));
    out.firstUpHasDate = !!(upCell && /\\d{4}-\\d{2}-\\d{2}/.test(upCell.textContent));
    if (upCell) {
      const dEl = upCell.querySelector('.up-d'), tEl = upCell.querySelector('.up-t');
      if (dEl && tEl) {
        const dr = dEl.getBoundingClientRect(), tr2 = tEl.getBoundingClientRect();
        out.upSepGap = Math.round(tr2.left - dr.right);   // 应 > 0（有分隔符空间）
        out.upSepContent = getComputedStyle(dEl, '::after').content;
      }
    }
    // 🔴 11-21 语义断言：「上架」列与「上榜」列必须是**两列两个事实**。
    //    上架列 = App Store 商店上架至今；上榜列 = 进入我方榜单至今。
    //    混为一谈会让用户以为看到重复信息（正是排版整改要消灭的）。
    const chCell = document.querySelector('#tbody tr:not(.detail) td.ch');
    out.firstCh = chCell ? chCell.textContent.trim().replace(/\\s+/g,' ') : null;
    // 🔴 11-22：天数紧凑写法有两种 —— 「90 天」（普通）与「90+天」（chartTruncated 下界）。
    //    正则必须同时接受可选的「+」与可选空格，否则紧凑写法被误判为「不含天数」。
    out.firstChHasDay = !!(chCell && /\\d+\\+?\\s*天/.test(chCell.textContent));
    out.colCount = document.querySelectorAll('#tbl thead th').length;
    // 上榜列存在性：必须有独立的 td.ch（不是把两个数字塞进上架列）
    out.chCells = document.querySelectorAll('#tbody tr:not(.detail) td.ch').length;
    // 上榜标记语义：必须是「上榜维度」语义，不能是「刚上架」（那是上架维度）
    // 🔴 11-22 修正断言：旧断言找「今日新进榜」，但该概念已被**四粒度**取代：
    //   chartEnteredToday = chartFirstToday（全球首次上榜，「首」）
    //                + chartReentryToday（回归榜，「回」）—— 实测 586 + 416 = 1002，差 0。
    //   另两粒度：新市场首登（「市」）、段级首登（「榜」）。
    // 所以正确断言 = 存在「首」或「回」标记，且**不含**上架维度语义。
    const chTagEls = Array.from(document.querySelectorAll('#tbody tr:not(.detail) td.ch .up-tag'));
    const chTags = chTagEls.map(t=>(t.getAttribute('title')||'').trim());
    out.chTagKinds = Array.from(new Set(chTags));
    // 「首」= 全球首次上榜；「回」= 回归榜。两者合起来覆盖「今日新进榜」全集。
    out.chHasNewBadge = chTags.some(function(t){
      return t.indexOf('全球首次上榜')>=0 || t.indexOf('回归榜')>=0;
    });
    out.chHasFirstBadge = chTags.some(function(t){return t.indexOf('全球首次上榜')>=0;});
    out.chHasReentryBadge = chTags.some(function(t){return t.indexOf('回归榜')>=0;});
    out.chNoWrongBadge = !chTags.some(function(t){return t.indexOf('上架')>=0;});
    // 上架列的标记必须是上架维度语义（🔴 11-22 也改成小圆标，语义在 title 里）
    const upTags = Array.from(document.querySelectorAll('#tbody tr:not(.detail) td.up .up-tag'))
      .map(t=>(t.getAttribute('title')||'').trim());
    out.upTagKinds = Array.from(new Set(upTags));
    out.upTagTexts = Array.from(new Set(Array.from(
      document.querySelectorAll('#tbody tr:not(.detail) td.up .up-tag'))
      .map(t=>t.textContent.trim())));
    // 🔴 11-22：全表行高分布 —— 必须**只有一个**高度值。
    //    起因：6410/6513 行被撑到 73px（dev 匿名行盒 + idx 列「▸ 2000」断行）。
    const allTrs = Array.from(document.querySelectorAll('#tbody tr:not(.detail)'));
    const hMap = {};
    allTrs.forEach(tr => { const h = Math.round(tr.getBoundingClientRect().height); hMap[h] = (hMap[h]||0)+1; });
    out.rowHeightDist = hMap;
    out.rowHeightKinds = Object.keys(hMap).map(Number).sort((a,b)=>a-b);
    out.rowCount = allTrs.length;
    // 每列溢出统计（scrollWidth > clientWidth → 内容换行 → 同行所有 td 等高）
    out.colOverflow = {};
    Array.from(document.querySelectorAll('#tbl thead th')).forEach((th, i) => {
      const tds = Array.from(document.querySelectorAll('#tbody tr:not(.detail)'))
        .map(tr => tr.children[i]).filter(Boolean);
      const over = tds.filter(td => td.scrollWidth > td.clientWidth + 1).length;
      out.colOverflow[th.textContent.trim() || ('#'+i)] = { n: tds.length, over: over };
    });

    // 🔴 11-22 新增：上榜列不得换行溢出（溢出 → 同行所有 td 等高 → 行高暴涨）
    const chTds = Array.from(document.querySelectorAll('#tbody tr:not(.detail) td.ch')).slice(0,60);
    out.chOverflow = chTds.filter(td=>td.scrollWidth > td.clientWidth + 1).length;
    out.chSampleN = chTds.length;
    const chHs = chTds.map(td=>Math.round(td.getBoundingClientRect().height));
    out.chTdHeights = Array.from(new Set(chHs)).sort(function(a,b){return a-b;});
    out.chTdMaxH = chHs.length ? Math.max.apply(null, chHs) : 0;
    // 筛选器：上架天数 与 上榜天数 必须是**两个独立控件**
    out.hasDaysFilter = !!document.getElementById('fDays');
    out.hasChartDaysFilter = !!document.getElementById('fChartDays');
    out.daysFilterLabel = (document.querySelector('.fgroup b') ? null : null);
    const labels = Array.from(document.querySelectorAll('.fgroup > b')).map(b=>b.textContent.trim());
    out.filterLabels = labels;
    // 🔴 筛选面板行数：所有 fgroup（除国家标签那组）应在同一行。
    //    多一个 fgroup 就可能把「搜索」挤到第二行 → 面板 +1 行 → 首屏少 1 行数据。
    //    注意：同一行的元素 top 可能差 1-2px（字号不同 → 基线对齐差异），
    //    所以要按「聚类后的行数」判断，而不是「唯一 top 值个数」。
    const fg = Array.from(document.querySelectorAll('.panel .row .fgroup'));
    const tops = fg.map(g=>Math.round(g.getBoundingClientRect().top)).sort((a,b)=>a-b);
    let rows = 0;
    for (let i = 0; i < tops.length; i++) {
      if (i === 0 || tops[i] - tops[i-1] > 6) rows++;   // 差 >6px 才算换行
    }
    out.filterRowTops = tops;
    out.filterRows = rows;
    return JSON.stringify(out);
  })()`;

  const r = await ev('Runtime.evaluate', { expression: expr, returnByValue: true });
  // 🔴 11-22：把「页面内 JS 抛异常」显式暴露出来。
  //    旧代码直接 JSON.parse(r.result.value)，value 为 undefined 时报
  //    「"undefined" is not valid JSON」—— 掩盖了真实原因（页面内表达式崩了）。
  if (r.exceptionDetails) {
    console.error('❌ 页面内表达式抛异常：');
    console.error(JSON.stringify(r.exceptionDetails, null, 2).slice(0, 4000));
    try { ch.kill(); } catch (e) {}
    process.exit(3);
  }
  if (!r.result || r.result.value === undefined) {
    console.error('❌ Runtime.evaluate 无返回值，原始响应：');
    console.error(JSON.stringify(r, null, 2).slice(0, 4000));
    try { ch.kill(); } catch (e) {}
    process.exit(3);
  }
  const s = JSON.parse(r.result.value);
  console.log('STATS:', JSON.stringify(s, null, 2));

  let fails = 0;
  const check = (name, ok, got) => {
    console.log((ok ? '  ok   ' : '  FAIL ') + name + (ok ? '' : '  got=' + JSON.stringify(got)));
    if (!ok) fails++;
  };
  console.log('');
  check('表格行高正常（≤70px，原 236px）', s.maxRowH <= 70, s.maxRowH);
  check('平均行高正常（≤70px）', s.avgRowH <= 70, s.avgRowH);
  // 🔴 11-22：行高必须全表统一（曾 6410/6513 行被撑到 73px）
  check('行高全表统一（只有 1 种高度）', s.rowHeightKinds.length === 1, s.rowHeightDist);
  check('行高 ≤ 40px（紧凑）', s.rowHeightKinds.every(h=>h<=40), s.rowHeightKinds);
  // 🔴 11-22：任何一列都不得有溢出单元格
  check('所有列零溢出', Object.keys(s.colOverflow).every(k=>s.colOverflow[k].over===0), s.colOverflow);
  check('平均每格标签数 ≤ 4', s.tagsPerCell <= 4, s.tagsPerCell);
  check('每格都有覆盖广度摘要', s.hasSummary >= s.ccCells * 0.95, [s.hasSummary, s.ccCells]);
  check('无字面量 +{restC} 残留', s.restCLiteral === 0, s.restCLiteral);
  check('折叠标记数量合理', s.restCProper > 0, s.restCProper);
  check('筛选 chips 已折叠（≤20 个）', s.chipCount <= 20, s.chipCount);
  check('chips 区域 ≤2 行', s.chipRows <= 2, s.chipRows);
  check('页面无横向溢出', s.noHScroll, s.noHScroll);
  // 🔴 11-22：视口自检必须排在所有宽度断言**之前**判定，
  //    否则视口不对时后面全是噪声（曾经误判「筛选器占 2 行」）。
  check('视口为 1440px（宽度断言的前提）', s.viewportOk, s.innerWidth);
  check('App 名后无重复徽章（本轮核心）', s.dupBadges === 0, s.dupBadges);
  check('App 名单行截断（≤24px）', s.nmMaxH <= 24, s.nmMaxH);
  check('首屏可见行数 ≥ 12', s.visibleRows >= 12, s.visibleRows);
  check('分类列为中文', s.firstCat && /[一-龥]/.test(s.firstCat), s.firstCat);
  check('上架列含日期+天数', s.firstUpHasDate && s.firstUpHasDay, s.firstUp);
  check('上架列日期与天数有分隔间距（::after 分隔符生效）',
    s.upSepContent && s.upSepContent !== 'none' && s.upSepGap >= 0, [s.upSepGap, s.upSepContent]);
  // 🔴 11-21 语义铁律：上架天数 ≠ 上榜天数，必须是两列两个独立事实
  check('表格为 9 列（上架/上榜 分列）', s.colCount === 9, s.colCount);
  check('存在独立「上榜」列', s.chCells > 0 && s.chCells === s.ccCells, [s.chCells, s.ccCells]);
  check('上榜列含天数', s.firstChHasDay, s.firstCh);
  check('上榜列有「今日新进榜」标记', s.chHasNewBadge, s.chTagKinds);
  check('上榜列无上架维度文案', s.chNoWrongBadge, s.chTagKinds);
  check('上架列标记为上架维度语义', s.upTagKinds.every(k=>/今天刚上架|本周新上架|上架 ≤180 天/.test(k)), s.upTagKinds);
  check('上架列标记短文案（今/近7/新）', s.upTagTexts.every(k=>['今','近7','新'].includes(k)), s.upTagTexts);
  check('存在「上架天数 ≤」筛选器', s.hasDaysFilter, s.hasDaysFilter);
  check('存在「上榜天数 ≤」筛选器（两个独立控件）', s.hasChartDaysFilter, s.hasChartDaysFilter);
  // 🔴 11-22：这条按 **控件 id** 判定（fDays / fChartDays），不按文案 ——
  //   11-22 为把筛选面板压回 1 行，标签文案从「上架天数 ≤」压成了「上架天」，
  //   硬编码文案的断言就此失效（误报 FAILED: 1 项）。
  //   MEMORY 铁律的推论：**改了文案必须同步改验收脚本**；
  //   更稳的做法是**按 id / 语义判定**，别把易变文案写进断言。
  check('筛选器含两个独立天数控件（按 id 判定）', s.hasDaysFilter && s.hasChartDaysFilter, {
    hasDaysFilter: s.hasDaysFilter, hasChartDaysFilter: s.hasChartDaysFilter, labels: s.filterLabels
  });
  check('筛选器占 1 行（不换行挤掉首屏数据）', s.filterRows === 1, s.filterRowTops);
  // 🔴 11-22：上榜列不得溢出换行（溢出 → 同行所有 td 等高 → 行高 35px 撑到 53px）
  check('上榜列无横向溢出', s.chOverflow === 0, {overflow: s.chOverflow, sample: s.chSampleN});
  check('上榜列行高一致（未撑高）', s.chTdHeights.length <= 1, s.chTdHeights);
  check('无 JS 异常', errors.length === 0, errors);

  console.log('\n' + (fails === 0 ? 'ALL PASS' : 'FAILED: ' + fails + ' 项'));
  ch.kill();
  process.exit(fails === 0 ? 0 : 1);
})().catch(e => { console.error('ERR', e.message); process.exit(1); });
