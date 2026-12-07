#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
入口页生成器（每日自动化在 generate_analysis.py 之后调用）
==========================================================
生成 index.html（数据展示入口页）：
  - 头条 KPI：去重 App 数 / 游戏 / 非游戏 / 蓝海候选赛道数
  - 当日「报告」主入口 → 趋势信号 + 蓝海候选研判（analysis_*.html）
  - 当日「数据明细」次入口 → 原始榜单快照卡片（report_*.html）
  - 历史每日列表：日期 / App 数 / 蓝海候选 / 研判 / 数据

零第三方依赖（仅标准库）。
"""
import os
import json
import glob
import datetime
import html as _html


def _esc(s):
    """HTML 转义（防 XSS）。🔴 所有拼进 HTML 的动态值必须过这里。"""
    return _html.escape(str(s if s is not None else ""), quote=True)

import appstore_feed as feed
import generate_raw as rawmod
import api_server as apisrv

BASE = os.path.dirname(os.path.abspath(__file__))
INDEX = os.path.join(BASE, "index.html")
EMERGENCE_HTML = os.path.join(BASE, "emergence.html")


def ensure_emergence_placeholder():
    """🔴 P0-3：首页报告地图加了 emergence.html 入口，就必须保证链接不是死链。

    emergence.html 由 10:15 的独立 cron 生成；09:00 build_index 先写一个占位页，
    真实产物生成后直接覆盖。只用「文件不存在」判断，不覆盖已有真实报告。
    """
    if os.path.exists(EMERGENCE_HTML):
        return
    with open(EMERGENCE_HTML, "w", encoding="utf-8") as f:
        f.write("""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>新涌现机会</title><style>body{margin:0;background:#f6f7fb;color:#1f2733;
font:14px/1.7 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC",sans-serif}
.wrap{max-width:720px;margin:80px auto;padding:28px;background:#fff;border:1px solid #e6e9f0;
border-radius:14px}a{color:#3654c8}h1{font-size:24px;margin:0 0 10px}p{color:#667085}</style>
</head><body><div class="wrap"><h1>新涌现机会</h1>
<p>今日报告正在生成。服务器每日 10:15 运行逐日差分与轨迹打分后更新本页。</p>
<p><a href="index.html">返回首页 / 报告地图</a></p></div></body></html>""")


ensure_emergence_placeholder()


def ensure_blueocean_placeholder():
    """R5：蓝海带页同 emergence 占位策略——首页有入口就不能是死链。

    由 10:15 的 emergence 链路（emit 之后）生成；09:00 build_index 先写占位页。
    🔴 必须认「真实报告标记」而不是「文件存在」：占位页本身也是文件，
       若只判存在就永远不更新。与 run_emergence_pipeline.assert_outputs 同思路。
    """
    p = os.path.join(BASE, "blueocean_paid_tools.html")
    marker = "生成器：blueocean_band.py"
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8") as f:
                if marker in f.read():
                    return
        except Exception:
            pass
    with open(p, "w", encoding="utf-8") as f:
        f.write("""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>蓝海带 · 付费榜轻量专业工具</title><style>body{margin:0;background:#f6f7fb;color:#1f2733;
font:14px/1.7 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC",sans-serif}
.wrap{max-width:720px;margin:80px auto;padding:28px;background:#fff;border:1px solid #e6e9f0;
border-radius:14px}a{color:#3654c8}h1{font-size:24px;margin:0 0 10px}p{color:#667085}</style>
</head><body><div class="wrap"><h1>蓝海带 · 付费榜轻量专业工具</h1>
<p>今日报告正在生成。服务器每日 10:15 新涌现链路生成主池后立即切片产出本页。</p>
<p><a href="index.html">返回首页 / 报告地图</a></p></div></body></html>""")


ensure_blueocean_placeholder()

# 批次K：App 名统一走超链接。
# 修复前：初期机会表、涨跌榜表的 App 名全是裸文本，读者无法从入口页跳到七麦详情。
# 统一助手在这里，raw / analysis / report 三个生成器共用同一套转义与降级规则。
_LINK_COLOR = "#1f2329"


def app_anchor(name, url=None, bold=False):
    """把 App 名渲染成指向七麦详情的外链。

    - 名称做 HTML 转义：App 名含 & < >（如 "Langauge & Voice"）时会破坏表格。
    - url 缺失或为 "#" 时降级为纯文本，绝不输出 href="#" —— 那会让整行
      变成"可点但没去处"，比不加链接更糟。
    - bold 控制是否加粗，让表格里的主字段和解释文本能区分开。
    """
    txt = _html.escape(str(name or ""), quote=True)
    if bold:
        txt = f"<b>{txt}</b>"
    u = (url or "").strip()
    if not u or u == "#":
        return txt
    return (
        f'<a href="{_html.escape(u, quote=True)}" target="_blank" '
        f'rel="nofollow noopener" style="color:{_LINK_COLOR};text-decoration:none">{txt}</a>'
    )


def app_anchor_from(obj, name_key="name", url_key="url", maxlen=None, bold=False):
    """从 app 字典取名/链接并渲染；maxlen 用于表格里截断长名。"""
    n = obj.get(name_key) or ""
    if maxlen:
        n = n[:maxlen]
    return app_anchor(n, obj.get(url_key), bold=bold)


def _rising_archives_range():
    """fragments 存档里可用的日期范围 (min_date, max_date)。

    「初期机会」区块自 2026-09-01 起每日写入 analysis_fragments（更早的
    08-25~08-31 存档里没有这个区块），所以历史回看的 min 取 fragments
    最早日期即可，浏览器端对无区块的日子会单独提示。
    """
    files = sorted(glob.glob(os.path.join(BASE, "analysis_fragments_*.json")))
    if not files:
        return None, None
    dates = [
        os.path.basename(f).replace("analysis_fragments_", "").replace(".json", "")
        for f in files
    ]
    return dates[0], dates[-1]


# 「初期机会」历史回看：注入样式（浅色主题，与 index 一致）。
# 历史区块来自 analysis_fragments 的 HTML 切片，自带内联样式，缺的是
# index 页没有的 .pill/.zh/.en —— .en 直接隐藏（入口页不需要双语）。
_RISING_HIST_CSS = """<style>
#rs-nav{display:flex;gap:6px;align-items:center;flex-wrap:wrap;margin:0 0 10px}
#rs-nav button{border:1px solid #dee2e6;background:#fff;color:#1f2329;border-radius:6px;padding:3px 10px;font-size:12px;cursor:pointer}
#rs-nav button:hover{background:#eef2ff}
#rs-nav input[type=date]{border:1px solid #dee2e6;border-radius:6px;padding:2px 6px;font-size:12px;color:#1f2329;background:#fff}
#rs-mode{font-size:12px;color:#868e96;margin-left:4px}
#rs-mode.hist{color:#1971c2;font-weight:600}
#rs-body .rs-archived .sec{border:none;padding:0;margin:0}
#rs-body .rs-archived h3{font-size:14px;margin:0 0 8px}
#rs-body .rs-archived p{font-size:12px;color:#868e96}
#rs-body .rs-archived table{width:100%;border-collapse:collapse}
#rs-body .rs-archived th{font-size:12px;color:#868e96;text-align:left;padding:6px 8px;border-bottom:1px solid #dee2e6}
#rs-body .rs-archived td{padding:6px 8px;border-bottom:1px solid #eef0f3;font-size:13px}
#rs-body .rs-archived .pill{display:inline-block;padding:1px 6px;border-radius:4px;font-size:11px;background:#eef2ff;color:#3b5bdb}
#rs-body .rs-archived .en{display:none}
#rs-body .rs-archived a{color:#1c7ed6;text-decoration:none}
/* ── 🔴🔴 12-05 行动台首屏 ── */
.desk { background:#fff; border:1px solid #e3e8ef; border-radius:14px; padding:20px 22px; margin:0 0 18px; }
.dhead h2 { margin:0 0 6px; font-size:21px; color:#1a202c; }
.dsub { font-size:12.5px; color:#5a6472; line-height:1.6; }
.acards { display:grid; grid-template-columns:repeat(auto-fill,minmax(320px,1fr)); gap:12px; margin-top:14px; }
.acard { border:1px solid #e3e8ef; border-radius:11px; padding:13px 14px; background:#fbfcfd; display:flex; flex-direction:column; gap:9px; }
.acard:hover { border-color:#5c7cfa; box-shadow:0 3px 10px rgba(60,90,200,.09); }
.ahead { display:flex; align-items:flex-start; gap:9px; }
.arank { flex:0 0 auto; width:23px; height:23px; border-radius:50%; background:#3b5bdb; color:#fff; font-size:12px; font-weight:700; display:flex; align-items:center; justify-content:center; }
.atitle { flex:1 1 auto; min-width:0; }
.aname { font-size:14.5px; font-weight:700; color:#1a202c; text-decoration:none; display:block; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.aname:hover { color:#3b5bdb; text-decoration:underline; }
.adev { font-size:11.5px; color:#7a8594; margin-top:2px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
/* 🔴 行动台卡片已用指标格展示定价/品类/大市场 -> 隐藏 app_hover 注入的重复徽标。
   否则 .aname 是 nowrap+ellipsis，徽标会把 App 名称挤成 "..."。 */
.acard .aname .app-paid-badge,
.acard .aname .app-price-badge,
.acard .aname .app-genre-badge,
.acard .aname .app-country-badge { display:none !important; }
.afresh { flex:0 0 auto; font-size:11px; font-weight:700; padding:3px 8px; border-radius:20px; white-space:nowrap; }
.afresh.hot { background:#fff0f0; color:#c92a2a; }
.afresh.warm { background:#fff8e1; color:#b06000; }
.afresh.cool { background:#eef2ff; color:#3b5bdb; }
.ametrics { display:grid; grid-template-columns:repeat(4,1fr); gap:6px; }
.am { background:#fff; border:1px solid #edf0f4; border-radius:7px; padding:6px 7px; text-align:center; }
.amk { display:block; font-size:10.5px; color:#8a94a3; }
.amv { display:block; font-size:13px; font-weight:700; color:#1a202c; margin-top:2px; }
.accs { font-size:11.5px; color:#5a6472; }
.astep { font-size:12px; color:#2b3440; background:#f1f5ff; border-left:3px solid #5c7cfa; padding:7px 9px; border-radius:0 7px 7px 0; line-height:1.55; }
.astep b { display:block; font-size:11px; color:#3b5bdb; margin-bottom:2px; }
.dfoot { margin-top:13px; font-size:11.5px; color:#7a8594; line-height:1.7; }
.dfoot a { color:#3b5bdb; text-decoration:none; }
.dfoot a:hover { text-decoration:underline; }
.desk-empty { padding:26px; text-align:center; color:#8a94a3; font-size:13px; }
.ctabs { display:flex; gap:8px; margin-top:13px; flex-wrap:wrap; }
.ctab { border:1px solid #dee2e6; background:#fff; color:#5a6472; border-radius:8px;
  padding:7px 13px; font-size:12.5px; font-weight:700; cursor:pointer; transition:.15s; }
.ctab:hover { border-color:#5c7cfa; color:#3b5bdb; }
.ctab.active { background:#3b5bdb; color:#fff; border-color:#3b5bdb; }
.ctn { display:inline-block; min-width:18px; padding:0 5px; margin-left:5px; border-radius:9px;
  background:#eef2ff; color:#3b5bdb; font-size:11px; text-align:center; }
.ctab.active .ctn { background:rgba(255,255,255,.22); color:#fff; }
.ctabnote { margin:9px 0 2px; font-size:11.5px; color:#5a6472; line-height:1.6; }
.cview[hidden] { display:none !important; }
.cnoteinline { margin-top:10px; font-size:11px; color:#8a94a3; line-height:1.6; }
.abarrier { display:inline-block; margin-bottom:7px; padding:3px 9px; border-radius:20px;
  background:#fff4e6; color:#a15c00; font-size:11px; font-weight:700; }
.ablock { font-size:12px; color:#5a3a12; background:#fff8ed;
  border-left:3px solid #f08c00; padding:7px 9px; border-radius:0 7px 7px 0; line-height:1.55; }
.ablock b { display:block; font-size:11px; color:#a15c00; margin-bottom:2px; }
.anotable { display:block; margin-top:4px; font-size:10.5px; color:#a15c00; font-weight:700; }
.cempty { grid-column:1/-1; padding:26px 14px; text-align:center; font-size:12.5px;
  color:#7a8594; background:#fbfcfd; border:1px dashed #dee2e6; border-radius:9px; }
/* ── 分组导航 ── */
.gnav { background:#fff; border:1px solid #e3e8ef; border-radius:14px; padding:18px 20px; margin:0 0 18px; }
.gnav h3 { margin:0 0 13px; font-size:15px; color:#1a202c; }
.ggroup { margin-bottom:14px; }
.ggroup:last-child { margin-bottom:0; }
.gt { font-size:13.5px; font-weight:700; color:#2b3440; }
.gs { font-size:11.5px; color:#8a94a3; margin:2px 0 7px; }
.gitems { display:grid; grid-template-columns:repeat(auto-fill,minmax(230px,1fr)); gap:7px; }
.gitem { display:flex; flex-direction:column; gap:1px; padding:8px 10px; border:1px solid #edf0f4; border-radius:8px; text-decoration:none; background:#fbfcfd; }
.gitem:hover { border-color:#5c7cfa; background:#f5f8ff; }
.gn { font-size:12.5px; font-weight:700; color:#1a202c; }
.gd { font-size:11px; color:#8a94a3; }
</style>
"""

# 「初期机会」历史回看逻辑：非 f-string 原文，{} 不需要转义。
# 数据源：analysis_fragments_<date>.json（free tab 的 HTML 切片），
# 切片边界 = 「初期机会」标题向前最近的 <div class="sec" 到下一个 <div class="sec"。
_RISING_HIST_JS = """
(function(){
  var body=document.getElementById('rs-body');
  var mode=document.getElementById('rs-mode');
  var dateEl=document.getElementById('rs-date');
  if(!body||!mode||!dateEl) return;
  var INIT=body.innerHTML;
  var TODAY='__TODAY__', MIN='__MIN__';
  dateEl.max=TODAY; dateEl.min=MIN;
  function pad(n){return (n<10?'0':'')+n;}
  function fmt(d){return d.getFullYear()+'-'+pad(d.getMonth()+1)+'-'+pad(d.getDate());}
  function shift(n){
    var base=dateEl.value||TODAY;
    var p=base.split('-');
    var d=new Date(+p[0],+p[1]-1,+p[2]);
    d.setDate(d.getDate()+n);
    var s=fmt(d);
    if(s<MIN)s=MIN; if(s>TODAY)s=TODAY;
    dateEl.value=s; go();
  }
  function load(d){
    mode.textContent='加载中…'; mode.className='';
    fetch('analysis_fragments_'+d+'.json',{cache:'no-store'})
      .then(function(r){ if(!r.ok) throw new Error(r.status===404?'404':'http '+r.status); return r.json(); })
      .then(function(j){
        var v=(j&&j.free)||'';
        if(typeof v!=='string'||!v) throw new Error('empty');
        var i=v.indexOf('初期机会（分层输出');
        if(i<0) i=v.indexOf('初期机会');
        if(i<0) throw new Error('nosec');
        var s=v.lastIndexOf('<div class="sec"', i);
        if(s<0) throw new Error('nosec');
        var nxt=v.indexOf('<div class="sec"', i+10);
        var end=(nxt>s)?nxt:v.length;
        var frag=v.substring(s,end).replace(/<span class="en">[\\s\\S]*?<\\/span>/g,'');
        body.innerHTML='<div class="rs-archived">'+frag+'</div>';
        mode.textContent='历史存档 · '+d+'（当时算法口径，仅供参考）'; mode.className='hist';
      })
      .catch(function(e){
        var msg=(e.message==='404')?d+' 无存档文件（初期机会存档自 '+MIN+' 起）'
              :(e.message==='nosec')?d+' 的存档中没有初期机会区块'
              :'加载失败（'+e.message+'）';
        body.innerHTML='<p style="color:#868e96;font-size:12px;margin:0">⚠️ '+msg+'</p>';
        mode.textContent='无数据'; mode.className='';
      });
  }
  function go(){
    var d=dateEl.value;
    if(!d) return;
    if(d===TODAY){ body.innerHTML=INIT; mode.textContent='今日 · 实时生成'; mode.className=''; }
    else load(d);
  }
  document.getElementById('rs-prev').onclick=function(){shift(-1);};
  document.getElementById('rs-next').onclick=function(){shift(1);};
  document.getElementById('rs-today').onclick=function(){dateEl.value=TODAY;go();};
  dateEl.addEventListener('change',go);
  var dps=document.getElementById('dp-sel');
  if(dps) dps.addEventListener('change',function(){ if(dps.value){ dateEl.value=dps.value; go(); } });
})();
"""


def _rising_shell(inner, today, min_d):
    """「初期机会」区块统一外壳：标题 + 日期导航 + 内容体 + 注入 JS。

    三个分支（正常 / 当日无候选 / 数据不可用）都走这里，保证任何状态下
    历史导航都可用 —— 今日算不出来不代表历史存档也不可用。
    """
    js = _RISING_HIST_JS.replace("__TODAY__", today or "").replace("__MIN__", min_d or "")
    css = _RISING_HIST_CSS
    return f"""{css}
<div class="sec" id="rising-sec" style="border-left:4px solid #20c997">
  <h3>🌱 初期机会 <span style="font-size:12px;color:#adb5bd;font-weight:400">（刚冒头 · 跨市场验证中 · 持续上升 · 可回看历史）</span></h3>
  <div id="rs-nav">
    <button id="rs-prev" type="button" title="前一天">‹ 前一日</button>
    <input type="date" id="rs-date" value="{today}" min="{min_d}" max="{today}">
    <button id="rs-next" type="button" title="后一天">后一日 ›</button>
    <button id="rs-today" type="button">今天</button>
    <span id="rs-mode">今日 · 实时生成</span>
  </div>
  <div id="rs-body">
{inner}
  </div>
</div>
<script>{js}</script>"""


def build_rising_stars_block():
    """生成「初期机会」HTML 卡片（与 /api/rising-stars 同源逻辑，生成期算好嵌入静态页）。

    算法来自 apisrv._build_rising_stars —— 真正区分"刚被发现"与"刚上架已爆"。
    与蓝海候选（aggregate 维度）互补：蓝海看赛道级，这里看 App 级初期机会。
    """
    amin, amax = _rising_archives_range()
    today = amax or datetime.date.today().isoformat()
    min_d = amin or today
    try:
        apps, meta, _ = apisrv.load_data(None)
        # 🔴 与 analysis 页「初期机会」保持同一口径：同一算法 + 同一 limit + 显式日期。
        # 旧代码 limit=12 且不传 today_date（算法会扫 CACHE 第一个键猜今天），
        # 导致首页与 analysis 同名区块名单不同、参数不一致 —— 对外口径分裂。
        data_date = meta.get("data_date") or today
        rising = apisrv._build_rising_stars(apps, limit=15, today_date=data_date)
    except Exception as e:
        inner = f'<p style="color:#868e96;font-size:12px;margin:0">今日数据暂不可用（{e}），可用下方导航回看历史存档。</p>'
        return _rising_shell(inner, today, min_d)
    if not rising:
        inner = '<p style="color:#868e96;font-size:12px;margin:0">当日无符合「刚冒头·跨市场验证中·持续上升」的初期机会信号。可用下方导航回看历史存档。</p>'
        return _rising_shell(inner, today, min_d)
    rows = ""
    for r in rising:
        sig = r.get("signals", {})
        sc = r.get("scores", {})
        rc = sig.get("ratingCount")
        rc_txt = f"{rc}" if rc is not None else "—"
        # 批次D P0 修复：rank_delta = rank_now - rank_then，**负数=上升**。
        # 原写法把正数渲染成 ↑，等于把"排名下滑"显示成"上升"。
        # 优先读归一后的 rank_rise（正数=上升）；老数据无此字段时回退并取反。
        _rise = sig.get("rank_rise")
        if _rise is None:
            _rise = -(sig.get("rank_delta") or 0)
        delta_txt = (f"↑{abs(_rise)} 位" if _rise and _rise > 0 else
                     f"↓{abs(_rise)} 位" if _rise and _rise < 0 else
                     "新上榜" if sig.get("is_first_seen") else "—")
        watch = " ⌚" if r.get("isWatch") else ""
        first = " <span style='background:#e7f5ff;color:#1971c2;padding:1px 5px;border-radius:4px;font-size:10.5px'>首次上榜</span>" if sig.get("is_first_seen") else ""
        big = " <span style='background:#fff5f5;color:#c92a2a;padding:1px 5px;border-radius:4px;font-size:10.5px'>已进入大市场</span>" if sig.get("in_big_market") else ""
        # 评分明细
        sc_zh = (f"新{sc.get('freshness', 0):.0f} 评{sc.get('rating', 0):.0f} "
                 f"覆盖{sc.get('reach', sc.get('small_market', 0)):.0f} 上升{sc.get('rank_up', 0):.0f} "
                 f"冒头{sc.get('first_seen', 0):.0f}")
        rows += f"""<tr>
        <td>{app_anchor_from(r, maxlen=40)}{watch}{first}{big}</td>
        <td style='font-size:12px'>{r.get('category', '—')}</td>
        <td style='text-align:center'>{sig.get('releaseDays', '—')}天</td>
        <td style='text-align:center'>{rc_txt}</td>
        <td style='text-align:center'>{sig.get('countries_count', '—')}</td>
        <td style='text-align:center;font-weight:600;color:#0c8599'>{delta_txt}</td>
        <td style='text-align:center'><b style='color:#0c8599;font-size:15px'>{r.get('score', '—')}</b><br><span style='font-size:10.5px;color:#868e96'>{sc_zh}</span></td>
      </tr>"""
    inner = f"""  <p style="font-size:12px;color:#868e96;margin:0 0 10px">入选：上架 14-180 天 + 今日首次上榜或排名改善 ≥20 位 · 评分 0-100<br><span style="font-size:11px">📌 <b>不限制在榜国家数</b> —— 实测早期品铺到 8–11 国恰恰是「正在起量」的信号，按国数上限过滤会误杀真机会（2026-11 批次D 已废止该过滤）。</span><br>
    <span style="font-size:11px">⚠️ 评分数<b>不作为门槛也不参与打分</b>（数据源不可信：lookup 写死美国区 + 存在 4900 万异常值 + 30% App 无该字段）</span></p>
  <table><thead><tr>
    <th>App</th>
    <th>分类</th>
    <th>上架</th>
    <th>评论</th>
    <th>国数</th>
    <th>趋势</th>
    <th>评分明细</th>
  </tr></thead>
  <tbody>{rows}</tbody></table>"""
    return _rising_shell(inner, today, min_d)


def _trend_pane_html(t):
    """单周趋势内容（不含外层 .sec 与周导航）。"""
    w, s = t["window"], t["summary"]
    skip = w.get("skipped_incomplete_dates") or []
    skip_note = ""
    if skip:
        skip_note = (f'<div style="font-size:11px;color:#adb5bd;margin-top:8px">'
                     f'⚠️ 已跳过 {len(skip)} 个采集不全的日期（'
                     + ", ".join(f"{x['date']}({x['apps']}款)" for x in skip)
                     + '）</div>')
    wd = s["watch_delta"]
    wd_col = "#e03131" if wd > 0 else ("#2f9e44" if wd < 0 else "#868e96")
    wd_txt = f"+{wd}" if wd > 0 else str(wd)

    def rank_rows(items, is_riser):
        out = ""
        for x in items[:6]:
            d = x["rank_delta"]
            arrow = f"↑{abs(d)}" if is_riser else f"↓{abs(d)}"
            col = "#e03131" if is_riser else "#2f9e44"
            wid = ' <span style="color:#6741d9">⌚</span>' if x.get("isWatch") else ""
            out += (f"<tr><td style='color:{col};font-weight:600'>{arrow}</td>"
                    f"<td>#{x['rank_yesterday']} → #{x['rank_today']}</td>"
                    f"<td>{app_anchor_from(x, maxlen=34)}{wid}</td>"
                    f"<td style='color:#868e96;font-size:11px'>{x['category'][:16]}</td></tr>")
        return out or "<tr><td colspan='4' style='color:#adb5bd'>无</td></tr>"

    cats = ""
    for c in t["category_momentum"][:6]:
        cats += (f"<tr><td>{c['category'][:18]}</td><td><b>{c['new_apps']}</b></td>"
                 f"<td style='color:#6741d9'>{c['new_watch_apps'] or '—'}</td></tr>")

    return f"""<div class="kpi">
    <div><b>{s['new_apps']}</b><span>新进榜 App</span></div>
    <div><b>{s['dropped_apps']}</b><span>掉榜 App</span></div>
    <div><b style="color:{wd_col}">{wd_txt}</b><span>⌚ 手表 App 净变化</span></div>
    <div><b>{s['penetration_to_pct']}%</b><span>当前手表渗透率（{s['watch_apps_to']} 款）</span></div>
  </div>
  <div style="display:grid;grid-template-columns:1fr 1fr;gap:18px;margin-top:8px" class="wk-grid2">
    <div>
      <div style="font-size:12px;color:#8a8f99;font-weight:600;margin-bottom:6px">⬆️ 涨得最猛</div>
      <table><tbody>{rank_rows(t['top_risers'], True)}</tbody></table>
    </div>
    <div>
      <div style="font-size:12px;color:#8a8f99;font-weight:600;margin-bottom:6px">⬇️ 跌得最惨</div>
      <table><tbody>{rank_rows(t['top_fallers'], False)}</tbody></table>
    </div>
  </div>
  <div style="margin-top:14px">
    <div style="font-size:12px;color:#8a8f99;font-weight:600;margin-bottom:6px">🔥 分类动能（本周新进榜数 · 其中支持手表）</div>
    <table><thead><tr><th>分类</th><th>新进榜</th><th>⌚ 其中手表</th></tr></thead><tbody>{cats}</tbody></table>
  </div>
  {skip_note}"""


# 预生成几周：默认 8 周（约两个月，覆盖当前 67 天数据的 9.5 周大部分）。
# 每周要 load_data(from) + load_data(to)，实测 6 周构建仅 2.8s、8 周约 4s，
# 体积 76KB → 约 95KB，可接受。真要调大用环境变量，别硬改。
TREND_WEEKS = max(1, int(os.environ.get("OPENING_TREND_WEEKS", "8")))


def build_schedule_axis():
    """全站调度时间轴：把每个报告的「发布时刻」与「统计窗口」并排列出。

    11-20 用户反馈：「30 天资讯的更新怎么是每日？」「每周更新的报告里怎么写着 30 日首现法？」
    根因：全站只标了「更新频率」一个维度，把「多久发布一次」和「统计多少天数据」
    混成了同一个标签。首页作为总入口，必须先把这个区分讲清楚。

    数据来源是服务器 crontab 的真实调度表（不是手填文案）：
      09:00 run_pipeline  → analysis / report / raw / index（榜单数据）
      09:20 true_opportunity（每周一）→ 真机会周报
      09:25 social_breakout（每日）→ 社媒爆发雷达
      09:35 momentum（每日）→ 动量看板
      09:50 last30days（每日）→ 30 天资讯
      09:55 build_app_media（每日）→ App 图标/付费价格徽章
      10:15 run_emergence_pipeline（每日）→ 新涌现机会 HTML + JSON
    """
    rows = [
        ("09:00", "每日", "每日研判 · 分榜段日报 · 原始数据 · 本页",
         "跨日差分（今日 vs 昨日）", "mfreq-daily"),
        ("09:00", "每日", "新进分布趋势",
         "近 60 天逐日分布（每日重算）", "mfreq-daily"),
        ("09:22", "每日", "早期机会 · 真机会",
         "早期=上架 ≤90 天硬门槛 + 发现延迟 · 真机会=30 天滚动首现池", "mfreq-daily"),
        ("09:25", "每日", "社媒爆发雷达",
         "21 天首现窗 · 速度回看 7 天", "mfreq-daily"),
        ("09:35", "每日", "动量看板",
         "名次位移回看 7 天", "mfreq-daily"),
        ("09:50", "每日", "30 天资讯",
         "滚动 30 天 · <b>每日重建但可能零新增</b>", "mfreq-daily"),
        ("10:15", "每日", "新涌现机会",
         "10 天滚动窗 · 扩容后逐日差分 + 名次/覆盖轨迹", "mfreq-daily"),
        ("09:10", "每日", "专题候选池扫描",
         "大市场首次突破 → 主题聚类 → 候选 · <b>45 天滚动窗</b>", "mfreq-daily"),
        ("09:12", "每日", "专题断言复核",
         "实测值 vs 阈值 → 四态裁决", "mfreq-daily"),
    ]
    out = ['<div class="sched" id="schedule-axis">'
           '<div class="shead"><h3>🕒 全站更新时刻表</h3>'
           '<span>「更新时刻」= 多久发一次 · 「统计窗口」= 这份报告覆盖多少天的数据</span></div>'
           '<div class="stbl">'
           '<div class="srow sh"><span>时刻</span><span>节奏</span><span>报告</span><span>统计窗口</span></div>']
    for t, f, name, win, cls in rows:
        out.append(f'<div class="srow"><span class="st">{t}</span>'
                   f'<span><span class="freq {cls}">{f}</span></span>'
                   f'<span class="sn">{name}</span>'
                   f'<span class="sw">{win}</span></div>')
    out.append('</div>'
               '<p class="snote">🔴 常见误解澄清：<b>「每日更新」不等于「每天都有新内容」</b>——'
               '「30 天资讯」每天重建的是<b>滚动 30 天</b>的窗口，某天可能零新增；'
               '「早期机会 / 真机会」<b>12-04 起改为每日 09:22 重算</b>（早期池对时效敏感，周更会漏掉刚冒头的），'
               '但它的候选池统计的是<b>滚动 30 天</b>首现的新面孔，不是「今天的新品」。</p>'
               '</div>')
    return "\n".join(out)


_TOPIC_DATA_CACHE = None


_AUTO = object()      # 哨兵：区分「没传」与「显式传 None」


def topic_page_states(track=None, blueocean=_AUTO):
    """专题页 → 生命周期三态（#105）。

    🔴 唯一来源是 ``topic_tracking.json`` 的 ``verdicts[].topic/state``，
       不手写页面清单、不写死状态。三种语义：
         ``candidate`` 候选中 = 候选池里攒信号、尚未登记断言的页面；
         ``tracking``  跟踪中 = 已发布且有活跃可证伪断言；
         ``misread``   已误读 = 断言被实测判为「信号误读」，需重写或下架。
    🔴 同一页多条断言时 misread 优先（最严重状态不能被 held 覆盖）。

    ``blueocean``：R5 蓝海带页的裁决（见函数末尾）。默认读盘（生产两处调用）；
    显式传 ``None`` = 不合并，返回值只由 ``track`` 决定 —— 测试注入夹具时必须
    显式传 None，否则函数会去读磁盘上真实的 blueocean_band.json，把被测链路
    之外的页面混进返回值（入参相同、返回值却随另一个文件变化 = 隔离泄漏）。
    """
    if track is None:
        _c, track = _load_topic_data()
    verdicts = track.get("verdicts") or []
    # 🔴 页面→断言 id 的唯一出处是 topic_page_kit.TOPICS，不能按 verdict.topic
    #    反查：6 页共用 4 条断言（两对页面共用 claim id），按 topic 反查会把
    #    「清单页」误判成「候选中」。
    try:
        import topic_page_kit
        page_claim = {p: (v.get("id") or "")
                      for p, v in topic_page_kit.TOPICS.items()}
    except Exception:
        page_claim = {}
    by_claim = {}
    for v in verdicts:
        cid = v.get("id") or ""
        if not cid:
            continue
        st = v.get("state")
        if st == "misread" or cid not in by_claim:
            by_claim[cid] = st

    def state_of(st):
        if st == "misread":
            return "misread"
        if st:
            return "tracking"
        return "candidate"          # 有页面但断言未登记/未产出 → 候选中

    out = {p: state_of(by_claim.get(cid)) for p, cid in page_claim.items()}
    # verdicts 里出现、但尚未写进 TOPICS 的新页面也要能显示状态
    for v in verdicts:
        p = v.get("topic") or ""
        if p and p not in out:
            out[p] = state_of(v.get("state"))
    # 🔴 R5：蓝海带页的裁决在独立产物 blueocean_band.json 里（不在 topic_tracking）。
    #    它和专题系统走同一个 judge()，但数据源/链路独立，这里补读一份。
    #    no_sample / lowSample → candidate（无可裁决样本 = 仍在攒证据，不能标「跟踪中」）。
    # 🔴 由 blueocean 参数决定是否合并：_AUTO=读盘（生产）、None=不合并（测试隔离）、
    #    dict=直接用（注入夹具）。不能无条件读盘——见 docstring 的隔离泄漏说明。
    if blueocean is None:
        return out
    if blueocean is _AUTO:
        try:
            with open(os.path.join(BASE, "blueocean_band.json"), encoding="utf-8") as f:
                blueocean = json.load(f)
        except Exception:
            blueocean = {}
    bo = blueocean or {}
    bo_topic = (bo.get("claim") or {}).get("topic") or "blueocean_paid_tools.html"
    bo_state = (bo.get("claim") or {}).get("state")
    if bo_state in ("misread",):
        out[bo_topic] = "misread"
    elif bo_state in ("held", "strengthened", "refine") and not (bo.get("claim") or {}).get("lowSample"):
        out[bo_topic] = "tracking"
    else:
        out[bo_topic] = "candidate"
    return out


def _load_topic_data():
    """读取专题候选池与跟踪复核结果（服务器端 cron 产出）。

    🔴 缺失时**静默降级**为「机制未启用」提示 —— 不能因缺文件让首页生成失败。
    🔴 #105：报告地图与机制看板都要用，进程内缓存一次，避免重复读盘。
    """
    global _TOPIC_DATA_CACHE
    if _TOPIC_DATA_CACHE is not None:
        return _TOPIC_DATA_CACHE
    cands = {"meta": {}, "candidates": []}
    track = {"meta": {}, "verdicts": [], "summary": {}}
    # 🔴 从站点根目录读（topic_signals/topic_tracker 输出到根目录）
    for path, key in ((os.path.join(BASE, "topic_candidates.json"), "c"),
                      (os.path.join(BASE, "topic_tracking.json"), "t")):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            continue
        if key == "c":
            cands = data
        else:
            track = data
    _TOPIC_DATA_CACHE = (cands, track)
    return _TOPIC_DATA_CACHE


def build_topic_pipeline_block():
    """「专题深读」的更新机制看板 —— 回答「什么时候会有新专题 / 旧专题怎么复核」。

    🔴 这是第六轮新增的核心区块：把「专题深读」从「不定期的一次性研究」
       变成「有触发源、有候选池、有跟踪裁决」的可见流程。
    """
    cands, track = _load_topic_data()
    meta = cands.get("meta") or {}
    prm = meta.get("params") or {}
    clist = cands.get("candidates") or []
    verdicts = track.get("verdicts") or []

    if not clist and not verdicts:
        return ('<div class="map" id="topic-pipeline"><div class="mhead">'
                '<h3>🔁 专题深读 · 更新机制</h3><span>专题从哪来 · 什么时候写 · 写完怎么复核</span>'
                '</div><div class="topic-note">机制尚未启用 —— 候选池与跟踪结果文件缺失。</div></div>')

    # ── 统计条：专题生命周期三态（#105）──
    # 🔴 原 5 格是「四态裁决细分」，与标签语义混在一起；改为三格「候选 /
    #    跟踪 / 误读」，且**必须与报告地图右上角标签同源**（topic_page_states），
    #    不能各算各的 —— 否则「卡片写跟踪中、统计条说 4 篇」会自相矛盾。
    states = topic_page_states(track)
    n_tracking = sum(1 for s in states.values() if s == "tracking")
    n_misread = sum(1 for s in states.values() if s == "misread")
    stats = [
        (str(len(clist)), "待深读 · 候选中"),
        (str(n_tracking), "跟踪中 · 已发布"),
        (str(n_misread), "已误读 · 需重写"),
    ]
    stat_html = "".join(
        f'<div class="tstat"><b>{v}</b><span>{k}</span></div>' for v, k in stats)

    # ── 候选主题列表 ──
    cand_rows = []
    for c in clist[:12]:
        # 代表产品：按 aid 去重后取前 3。
        # 🔴 本轮实测修（两处）：
        #   ① 同一 App 多国上榜时，展示若不标注 → 「独立开发者 4 个」与
        #      「同名产品出现 3 次」自相矛盾 → 用「·N国」副标。
        #   ② 产品名 + 「上架N天」拼在同一行会把列挤成每格 3–4 行换行，
        #      视觉过密 → 拆成「产品名」+「小字副标」两行。
        # 🔴 第七轮实测补：原来直接取 apps[:3]（按 cc 排序）→ 展示的 3 个产品
        #    可能全来自同一个国家，而同一行右侧写着「涉及国家 4」→ 数字对不上。
        #    实测 camera 主题 4 国 4 App，但列表只显示 3 个且缺的恰是
        #    YoungPhoto（唯一覆盖 2 国的那个）→ 广度信号被藏掉了。
        #    解：**每个国家优先出 1 个**，剩余名额再按原顺序补 → 列表能解释广度。
        _seen_cc = set()
        _picked = []
        for a in c["apps"]:
            if a.get("cc") not in _seen_cc:
                _seen_cc.add(a.get("cc"))
                _picked.append(a)
        for a in c["apps"]:
            if len(_picked) >= 3:
                break
            if a not in _picked:
                _picked.append(a)
        prod_html = []
        for a in _picked[:3]:
            rd = a.get("rel_days")
            subs = []
            if isinstance(rd, int):
                subs.append(f'上架{rd}天')
            ncc = a.get("n_cc") or 1
            if ncc > 1:
                subs.append(f'{ncc}国')
            sub_html = f'<span class="tsub">{" · ".join(subs)}</span>' if subs else ""
            prod_html.append(
                f'<div class="tprod"><span class="tname" title="{a["name"]}">'
                f'{a["name"]}</span>{sub_html}</div>')
        devs = c.get("dev_count", 0)
        cand_rows.append(
            f'<tr><td class="tt"><span class="tagline">{c["theme"]}</span></td>'
            f'<td class="tn">{"".join(prod_html)}</td>'
            f'<td class="tnum">{devs}</td>'
            f'<td class="tnum">{c.get("n_countries", 0)}</td>'
            f'<td class="td">{c.get("first_hit", "")}</td></tr>')

    cand_table = ""
    if cand_rows:
        cand_table = (
            '<table class="ttab ttab-cand"><thead><tr><th>主题</th><th>代表产品</th>'
            '<th>独立开发者</th><th>涉及国家</th><th>首次达标</th></tr></thead>'
            '<tbody>' + "".join(cand_rows) + '</tbody></table>')

    # ── 跟踪裁决列表 ──
    tr_rows = []
    for v in verdicts:
        st = v.get("state", "held")
        topic = v.get("topic", "")
        # 🔴 专题页文件名较长，右栏列窄 → 硬截断会丢信息。
        #    解：允许换行 + title 提示完整路径。
        # 🔴 第七轮实测修：文件名里**插入零宽空格**（U+200B）作为软断点 ——
        #    只靠 CSS 无法控制断行位置（文件名没有空格/连字符可断），
        #    会在字符中间劈开（实测：research_antizu / ck.html）。
        #    在 _ - . 之后插 U+200B → 浏览器优先在这些位置换行。
        #    注意：不能把 U+200B 直接写进源码（不可见字符难维护），
        #    必须用 \u200b 转义，否则会被编辑器/工具链悄悄吃掉。
        _ZWSP = "\u200b"
        topic_html = topic.replace("_", "_" + _ZWSP) if topic else ""
        topic_html = topic_html.replace("-", "-" + _ZWSP)
        topic_html = topic_html.replace(".html", _ZWSP + ".html")
        tr_rows.append(
            f'<tr><td class="tt">{v.get("title", v.get("id", ""))}</td>'
            f'<td class="tnum">{v.get("value")} / {v.get("threshold")}</td>'
            f'<td><span class="tstate st-{st}">{v.get("state_label", st)}</span></td>'
            f'<td class="td tlink" title="{topic}">{topic_html}</td></tr>')
    tr_table = ""
    if tr_rows:
        tr_table = (
            '<table class="ttab ttab-track"><thead><tr><th>断言</th><th>实测 / 阈值</th>'
            '<th>裁决</th><th>专题页</th></tr></thead><tbody>'
            + "".join(tr_rows) + '</tbody></table>')

    data_date = (meta.get("data_date") or "")[:8]
    dd = f"{data_date[:4]}-{data_date[4:6]}-{data_date[6:8]}" if len(data_date) == 8 else "—"
    rel_max = prm.get("release_max_days", 365)
    win_days = prm.get("window_days", 45)
    return f"""<div class="map" id="topic-pipeline">
<div class="mhead"><h3>🔁 专题深读 · 更新机制</h3>
<span>专题不是凭感觉写的 —— 从每日榜单变化自动识别 → 攒够信号才动笔 → 发布后每日自动复核</span></div>
<div class="tstats">{stat_html}</div>
<p class="tdesc" style="margin:-6px 0 12px">三态口径：<b>候选中</b> = 候选池里攒信号、尚未写成专题（单位：条）；
  <b>跟踪中</b> = 已发布且带活跃可证伪断言（单位：篇）；
  <b>已误读</b> = 断言被实测判为「信号误读」，需重写或下架（单位：条）。
  裁决用倍数 z，只有跨阈值才写回专题页，避免每日刷屏。</p>
<div class="tcols">
 <div class="tcol">
   <h4>① 待深读主题候选池 <span class="thint">数据日 {dd} · 近 {win_days} 天滚动窗</span></h4>
   <p class="tdesc">触发源：某主题在<b>大市场（美中+日英德加澳法台韩 10 国）</b>出现
     <b>≥{prm.get('theme_min_dev', 3)} 个独立开发者</b>同时上榜，且已排除发行商、
     本地实体、红海玩法与<b>上架超过 {rel_max} 天的老产品</b>（巨头换区上架不算突破）。
     <b>只看近 {win_days} 天</b>——旧主题会滑出窗口，池子始终是「当下正在发生」，
     不是历史堆积。攒够一个主题就值得写一篇深读。</p>
   {cand_table}
 </div>
  <div class="tcol">
    <h4>② 已发布专题 · 跟踪裁决</h4>
    <p class="tdesc">每篇专题必须带一条<b>可证伪的断言</b>。系统每日重算实测值并裁决：
      <span class="tstate st-held">仍成立</span>
      <span class="tstate st-strengthened">观点被加强</span>
      <span class="tstate st-refine">需修正措辞</span>
      <span class="tstate st-misread">信号误读</span>。
      只有跨过阈值才写回专题页，避免每日刷屏。</p>
    {tr_table}
  </div>
</div>
</div>"""


# ══════════════════════════════════════════════════════════════════
# 🔴🔴 12-05：行动台首屏（首页重构 —— 从「数据仓库」改成「今天该做什么」）
# ══════════════════════════════════════════════════════════════════
# 为什么必须重做首页：
#   旧首页是「这是一个数据仓库」的叙事 —— 首屏文案写着「下面先看全站更新
#   时刻表，再看报告地图，按需取用」，19 个链接让用户自己判断该看哪个。
#   实测：早期机会在首页只占 2.3% 的纵向位置，首屏在把用户往「查阅数据」引。
#   用户目标是「尽早从榜单发现机会」→ 首页必须直接回答「今天该做什么」。
#
# 🔴 数据来源：actionable_opportunity.json（generate_actionable.py 产出）
#   口径：上架≤90天 + 非游戏 + 付费榜大市场最佳名次≤50 + 覆盖≥3 个大市场
#   回测：D+14 存活 100% / 扩散 32.4%（45 天 n=68，全池基准 15.3%）
#   🔴 不复用 true_opportunity_data.json 的 early 池 —— 那个池是主池子集，
#      622 个早期 App 被卡成 6 条非洲小国 App，大市场维度全 0。


def _load_json(name):
    import os as _os
    try:
        with open(_os.path.join(BASE, name), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _cc_zh(cc):
    """国家码 → 中文名。唯一出处 appstore_feed.COUNTRY_NAME（禁硬编码）。"""
    try:
        import appstore_feed as _feed
        m = getattr(_feed, "COUNTRY_NAME", {}) or {}
        return m.get(cc, cc)
    except Exception:
        return cc


def build_action_desk():
    """首屏行动台：榜型切换（付费=可动手 / 免费 / 畅销=看壁垒）。

    🔴 12-07：用户问「怎么全是付费产品」→ 加切换，但免费/畅销条目
       必须显著标注壁垒，且不得渲染成「可动手标的」。
    """
    d = _load_json("actionable_opportunity.json")
    if not d or not (d.get("rows") or []):
        return ('<section class="desk" id="desk"><div class="desk-empty">'
                '今日行动台数据未生成（actionable_opportunity.json 缺失）'
                '</div></section>')
    rows = d["rows"]
    meta = d.get("meta") or {}
    gate = meta.get("gate") or {}
    big = gate.get("big_markets") or []
    views = meta.get("chartViews") or {}
    by_chart = d.get("rowsByChart") or {}
    if not by_chart:
        by_chart = {"paid": rows, "free": [], "grossing": []}

    VIEW_LABEL = {"paid": "付费榜", "free": "免费榜", "grossing": "畅销榜"}
    VIEW_NOTE = {
        "paid": "付费榜 = 产品力。这里每条都能一个人动手做 —— 回测 D+14 存活 100%、扩散 32.4%。",
        "free": "免费榜 = 规模壁垒。下面条目**做不了**，只标出壁垒来源供你判断赛道，不是可复制标的。",
        "grossing": "畅销榜 = 资本 + 内容库 + 买量。下面条目不是单人切口。",
    }

    def _fresh(rd):
        if rd is not None and rd <= 7:
            return "刚上架 %d 天" % rd, "hot"
        if rd is not None and rd <= 30:
            return "上架 %d 天" % rd, "warm"
        return "上架 %s 天" % rd, "cool"

    def _cc_text(ccs):
        t = " · ".join(_cc_zh(c) for c in ccs[:6])
        if len(ccs) > 6:
            t += " 等 %d 国" % len(ccs)
        return t

    def _price(price):
        if price in (None, "", 0, "0", 0.0):
            return "免费"
        return "$%s" % price

    def _card(r, i, typ):
        name = _esc(r.get("name") or "—")
        url = r.get("url") or ""
        dev = _esc((r.get("developer") or "—")[:34])
        genre = _esc(r.get("genre") or "—")
        rd = r.get("releaseDays")
        pr = (r.get("bigPaidRank") if typ == "paid" else r.get("bigRank"))
        bn = r.get("bigNcc")
        ccs = r.get("bigCcs") or []
        rc = r.get("ratingCount")
        price_txt = _price(r.get("price"))
        fresh, fcls = _fresh(rd)

        if typ == "paid":
            step = _esc(r.get("firstStep") or "—")
            foot = ('<div class="astep"><b>第一步验证</b>%s</div>' % step)
            badge = ""
        else:
            barrier = _esc(r.get("barrier") or "壁垒未标注")
            note = _esc(r.get("barrierNote") or "")
            badge = ('<span class="abarrier">壁垒 · %s</span>' % barrier)
            foot = ('<div class="ablock"><b>为什么做不了</b>%s'
                    '<span class="anotable">非可动手标的 · 仅供赛道参考</span></div>'
                    % note)

        return (
            '<article class="acard" data-appid="%s" data-chart="%s">'
            '<div class="ahead">'
            '<span class="arank">%d</span>'
            '<div class="atitle">'
            '<a class="aname" href="%s" target="_blank" rel="noopener">%s</a>'
            '<div class="adev">%s · %s · %s</div>'
            '</div>'
            '<span class="afresh %s">%s</span>'
            '</div>'
            '<div class="ametrics">'
            '<div class="am"><span class="amk">%s最佳</span>'
            '<span class="amv">第 %s 名</span></div>'
            '<div class="am"><span class="amk">大市场</span>'
            '<span class="amv">%s 国</span></div>'
            '<div class="am"><span class="amk">定价</span>'
            '<span class="amv">%s</span></div>'
            '<div class="am"><span class="amk">评分数</span>'
            '<span class="amv">%s</span></div>'
            '</div>'
            '<div class="accs">%s</div>'
            '%s%s'
            '</article>'
            % (_esc(str(r.get("id") or "")), typ,
               i, _esc(url), name, dev, genre, price_txt, fcls, fresh,
               VIEW_LABEL[typ], pr, bn, price_txt,
               ("{:,}".format(rc) if isinstance(rc, int) else "—"),
               _esc(_cc_text(ccs)), badge, foot))

    groups = []
    for typ in ("paid", "free", "grossing"):
        vr = by_chart.get(typ) or []
        if vr:
            cards = "".join(_card(r, k, typ) for k, r in enumerate(vr, 1))
        else:
            empty = {
                "paid": "今日付费榜无符合门槛的新品。",
                "free": "今日免费榜无符合门槛的新品。",
                "grossing": ("今日畅销榜无符合门槛的新品 —— 畅销榜由资本、内容库与买量主导，"
                             "新上架产品很难在 90 天内进大市场前 50。"),
            }[typ]
            cards = '<div class="cempty">%s</div>' % empty
        groups.append(
            '<div class="cview" data-cview="%s"%s>'
            '<div class="acards">%s</div>'
            '<div class="cnoteinline">%s</div>'
            '</div>'
            % (typ, "" if typ == "paid" else " hidden", cards,
               _esc(VIEW_NOTE[typ]).replace("**", "")))

    tabs = "".join(
        '<button type="button" class="ctab%s" data-ct="%s" aria-pressed="%s">'
        '%s <span class="ctn">%d</span></button>'
        % (" active" if t == "paid" else "", t,
           "true" if t == "paid" else "false",
           VIEW_LABEL[t], views.get(t, len(by_chart.get(t) or [])))
        for t in ("paid", "free", "grossing"))

    js = """
<script>
(function(){
  var desk=document.getElementById('desk');
  if(!desk||desk.dataset.tabBound)return;
  desk.dataset.tabBound='1';
  desk.addEventListener('click',function(e){
    var b=e.target&&e.target.closest?e.target.closest('[data-ct]'):null;
    if(!b)return;
    var t=b.getAttribute('data-ct');
    var bs=desk.querySelectorAll('[data-ct]');
    for(var i=0;i<bs.length;i++){
      var on=bs[i].getAttribute('data-ct')===t;
      bs[i].classList.toggle('active',on);
      bs[i].setAttribute('aria-pressed',on?'true':'false');
    }
    var vs=desk.querySelectorAll('[data-cview]');
    for(var j=0;j<vs.length;j++){
      vs[j].hidden=vs[j].getAttribute('data-cview')!==t;
    }
    var note=desk.querySelector('[data-cnote]');
    if(note){
      var map={
        paid:'付费榜 = 产品力。这里每条都能一个人动手做 —— 回测 D+14 存活 100%、扩散 32.4%。',
        free:'免费榜 = 规模壁垒。下面条目做不了，只标出壁垒来源供你判断赛道，不是可复制标的。',
        grossing:'畅销榜 = 资本 + 内容库 + 买量。下面条目不是单人切口。'
      };
      note.textContent=map[t]||'';
    }
  });
})();
</script>
"""

    return (
        '<section class="desk" id="desk">'
        '<div class="dhead">'
        '<h2>🎯 今天就能动手的机会</h2>'
        '<div class="dsub">上架 ≤%s 天 · 大市场覆盖 ≥%s 个 · 三榜同门槛对照'
        '（各自榜型名次 ≤%s）</div>'
        '</div>'
        '<div class="ctabs" role="tablist">%s</div>'
        '<p class="ctabnote" data-cnote>付费榜 = 产品力。这里每条都能一个人动手做 —— '
        '回测 D+14 存活 100%%、扩散 32.4%%。</p>'
        '%s'
        '<div class="dfoot">口径：付费榜 = 产品力（一人可做切口）；免费榜 = 规模'
        '（牌照/资质/版权壁垒）；畅销榜 = 资本 + 内容库 + 买量。'
        '大市场 = %s。'
        '<a href="early_opportunity.html">看全部早期信号（含小国）→</a></div>'
        '%s'
        '</section>'
        % (gate.get("max_age_days"), gate.get("min_big_markets"),
           (meta.get("chartGate") or {}).get("max_other_rank") or gate.get("max_paid_rank"),
           tabs, "".join(groups),
           "、".join(_cc_zh(c) for c in big), js))


# ── 旧页按用途分组（用户选择：保留但按用途分组）──────────────────
NAV_GROUPS = [
    ("🔍 发现机会", "还在冒头、值得今天就看",
     [("index.html#desk", "今天就能动手", "首页首屏"),
      ("early_opportunity.html", "早期机会", "上架 ≤90 天全量（含小国）"),
      ("emergence.html", "新涌现", "10 天滚动窗"),
      ("social_breakout.html", "社媒爆发", "需社媒取证"),
      ("true_opportunity.html", "真机会", "已被验证（含老品）"),
      ("blueocean_paid_tools.html", "蓝海带", "付费榜轻量工具")]),
    ("🧪 验证赛道", "先看清能不能做再投入",
     [("analysis.html", "趋势研判", "赛道分级 / 行动建议"),
      ("topic_film_camera.html", "专题 · 胶片相机", "多人独立验证"),
      ("research_small_tool_opportunities.html", "小工具机会清单", "Antizuck 模式"),
      ("research_sensor_analysis_tools.html", "传感器工具", "机会清单"),
      ("research_sensor_competition.html", "传感器竞争度", "校准报告"),
      ("research_antizuck.html", "Antizuck 单品", "深度研究"),
      ("opportunity_2026-11-05_v9_photo_filter_metapreset.html",
       "相机滤镜原理", "元滤镜可行性")]),
    ("📊 查原始数据", "要自己动手筛选时用",
     [("raw.html", "原始榜单", "63 国 × 全量 Top100"),
      ("report.html", "结论日报", "免费/付费/畅销分榜"),
      ("momentum.html", "榜单动量", "名次变化"),
      ("entry_age_trend.html", "上架天数分布", "新进产品趋势")]),
    ("🗄️ 方法与历史", "复盘与回测，不看也不影响日常",
     [("last30days.html", "30 天研究", "真实命中复盘"),
      ("backtest_opportunity.html", "回测报告", "口径验证"),
      ("index.html#dp-sel", "历史每日报告", "按日归档")]),
]


def build_grouped_nav():
    """旧页按用途分组导航（替代原来 19 个链接平铺）。"""
    out = []
    for title, sub, items in NAV_GROUPS:
        lis = []
        for href, name, desc in items:
            lis.append(
                '<a class="gitem" href="%s"><span class="gn">%s</span>'
                '<span class="gd">%s</span></a>' % (_esc(href), _esc(name), _esc(desc)))
        out.append(
            '<div class="ggroup"><div class="gt">%s</div>'
            '<div class="gs">%s</div><div class="gitems">%s</div></div>'
            % (_esc(title), _esc(sub), "".join(lis)))
    return '<section class="gnav"><h3>🗺️ 全站导航 · 按用途分组</h3>%s</section>' % "".join(out)



def build_today_nav():
    """「今天先看哪页」决策条：各机会页今日标的数 + 自动推荐。

    🔴 三个纪律：
      ① 数字全部从各页**真实 JSON** 读，绝不手写 —— 手写会在口径变化后静默说谎。
      ② 拿不到就显示「—」，不显示 0（0 会被误读成「今天没机会」，实际可能只是没生成）。
      ③ 推荐语按「非游戏条数」自动选，不写死 —— 非游戏是用户的核心关注面，
         哪页非游戏多就先看哪页。
    """
    import os as _os

    def _load(name):
        try:
            with open(_os.path.join(BASE, name), encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None

    pages = []

    # 早期机会（本轮新增页）
    d = _load("true_opportunity_data.json")
    if d:
        eg = len(d.get("early_game") or [])
        en = len(d.get("early_nongame") or [])
        ds = ((d.get("meta") or {}).get("early") or {}).get("delay_stats") or {}
        med = ds.get("median")
        pages.append({
            "href": "early_opportunity.html", "icon": "🌱", "name": "早期机会",
            "game": eg, "nongame": en,
            "extra": (f"中位延迟 {med} 天 · 3 天内发现 {ds.get('within3_pct')}%"
                      if med is not None else "上架 ≤90 天硬门槛"),
            "why": "上架 ≤90 天 + 披露发现延迟",
        })
    else:
        pages.append({"href": "early_opportunity.html", "icon": "🌱", "name": "早期机会",
                      "game": None, "nongame": None, "extra": "数据未生成", "why": "—"})

    # 真机会（主池）
    if d:
        pages.append({
            "href": "true_opportunity.html", "icon": "🎯", "name": "真机会",
            "game": len(d.get("game") or []), "nongame": len(d.get("nongame") or []),
            "extra": "全池（含老品）· 按机会分排序", "why": "哪些品被市场验证了",
        })
    else:
        pages.append({"href": "true_opportunity.html", "icon": "🎯", "name": "真机会",
                      "game": None, "nongame": None, "extra": "数据未生成", "why": "—"})

    # 社媒爆发雷达
    d2 = _load("social_breakout_data.json")
    if d2:
        pages.append({
            "href": "social_breakout.html", "icon": "🚀", "name": "社媒爆发",
            "game": len(d2.get("game") or []), "nongame": len(d2.get("nongame") or []),
            "extra": "要社媒取证 · 非游戏天然少", "why": "哪个正在爆发且可复制",
        })
    else:
        pages.append({"href": "social_breakout.html", "icon": "🚀", "name": "社媒爆发",
                      "game": None, "nongame": None, "extra": "数据未生成", "why": "—"})

    # 新涌现机会
    # 🔴 数据源是 emergence_scored.json 的 rows（初版猜 emergence_data.json → 永远拿不到）。
    #    行内用 isGame 判定游戏/非游戏（实测 17/11）。
    d3 = _load("emergence_scored.json")
    if d3 and isinstance(d3.get("rows"), list):
        _rows = d3["rows"]
        _g = sum(1 for r in _rows if r.get("isGame"))
        pages.append({
            "href": "emergence.html", "icon": "🆕", "name": "新涌现",
            "game": _g, "nongame": len(_rows) - _g,
            "extra": "10 天滚动窗 · 不依赖既有专题", "why": "最近新冒头还没被归纳的",
        })
    else:
        pages.append({"href": "emergence.html", "icon": "🆕", "name": "新涌现",
                      "game": None, "nongame": None, "extra": "数据未生成", "why": "—"})

    # ── 🔴🔴 推荐：固定指向早期页，不按数量选 ──
    #
    # 🔴 为什么推翻「按非游戏数量最多推荐」（初版）：
    #   初版推荐了「真机会」（27 个非游戏，最多）—— 但真机会是**含老品的已验证池**
    #   （中位上架 131 天），恰好是全站**最不早期**的页面。
    #   按数量推荐会把用户引向与「尽早发现机会」完全相反的地方。
    #   **数量多 ≠ 更值得看；早期性才是目的。**
    #
    #   所以推荐只看一件事：哪页的**早期性最强**。当前唯一有硬门槛的是早期页
    #   （上架 ≤90 天 + 披露发现延迟），因此固定推荐它；其余页各自回答不同问题，
    #   卡片上写清「回答什么」，由读者按需取用。
    rec = next((p for p in pages if p["href"] == "early_opportunity.html"), None)
    # 早期页数据未生成时不推荐（不编建议）
    if rec is not None and not isinstance(rec.get("nongame"), int):
        rec = None

    def _num(v):
        return "—" if v is None else str(v)

    rows = []
    for p in pages:
        is_rec = (rec is not None and p["href"] == rec["href"])
        tot = (p["game"] or 0) + (p["nongame"] or 0) if p["game"] is not None else None
        # 🔴 Python 3.11 f-string 内不能嵌同种引号（PEP 701 是 3.12+）→ 预先拼好片段
        cls = "tnav rec" if is_rec else "tnav"
        badge = '<span class="tn-badge">今天先看</span>' if is_rec else ""
        rows.append(
            f'<a class="{cls}" href="{p["href"]}" target="_blank">'
            f'<div class="tn-top"><span class="tn-ic">{p["icon"]}</span>'
            f'<span class="tn-nm">{p["name"]}</span>'
            + badge +
            f'</div>'
            f'<div class="tn-nums"><span class="tn-ng">非游戏 <b>{_num(p["nongame"])}</b></span>'
            f'<span class="tn-g">游戏 <b>{_num(p["game"])}</b></span>'
            f'<span class="tn-tot">共 <b>{_num(tot)}</b></span></div>'
            f'<div class="tn-extra">{p["extra"]}</div>'
            f'<div class="tn-why">回答：{p["why"]}</div>'
            f'</a>')

    rec_txt = ""
    if rec:
        # 🔴 推荐理由必须讲「早期性」而不是「数量」—— 数量不是本页的目的。
        rec_txt = (f'<p class="tn-rec">👉 <b>今天先看「{rec["icon"]} {rec["name"]}」</b>'
                   f'—— 它是全站唯一按<b>上架 ≤90 天硬门槛</b>筛的页面，'
                   f'并披露<b>我们发现得够早吗</b>（上架→首现延迟）。'
                   f'本期 <b>{rec["nongame"]}</b> 个非游戏 / <b>{rec["game"]}</b> 个游戏。'
                   f'<br>🔴 <b>为什么不按数量推荐</b>：「真机会」条数最多（非游戏 '
                   f'{next((p["nongame"] for p in pages if p["href"] == "true_opportunity.html"), "—")} 个），'
                   f'但它是<b>含老品的已验证池</b>（中位上架 131 天）—— '
                   f'<b>数量多 ≠ 更早期</b>，它的用途是回答「哪些品被市场验证了」，不是「现在动手还来得及吗」。'
                   f'<br>其余三页各答一个问题：'
                   f'<a href="true_opportunity.html" target="_blank">真机会</a>=被验证了吗 · '
                   f'<a href="social_breakout.html" target="_blank">社媒爆发</a>=正在爆发且可复制吗 · '
                   f'<a href="emergence.html" target="_blank">新涌现</a>=最近新冒头还没被归纳的。</p>')
    else:
        rec_txt = ('<p class="tn-rec">⚠️ 早期机会数据本轮未生成，无法给出推荐 —— '
                   '请直接看上方「报告地图」。</p>')

    # 🔴 一律显式 + 连接：隐式相邻字符串拼接与 + 混用会让解析器括号不匹配。
    html = (
        '<div class="todaynav" id="today-nav">'
        + '<div class="tn-head"><h3>🧭 今天先看哪页</h3>'
        + '<span>各页今日标的数 · 数字从各页真实数据实算，非手写</span></div>'
        + '<div class="tn-grid">' + "".join(rows) + '</div>'
        + rec_txt
        + '<p class="tn-note">🔴 <b>为什么固定推荐早期页</b>：本站的目的是<b>尽早发现机会</b>，'
        + '而「早期性」只有早期页有硬门槛保证（上架 ≤90 天 + 发现延迟披露）。'
        + '<b>条数多不代表更值得看</b>——「真机会」条数最多但含老品（中位上架 131 天）。'
        + '「—」= 该页数据本轮未生成（不是「今天没机会」）。</p>'
        + '</div>'
    )
    return html


def build_report_map():
    """全站报告地图：按「每天看 / 查底层数据 / 看趋势 / 外部情报 / 专题」分组，
    给出每个页面的定位、更新节奏、统计窗口与一句话说明。
    目的：消除多页之间的认知重叠——每个页回答一个明确问题，不重复讲同一件事。

    🔴 两个时间维度必须分开写（11-20 用户反馈踩坑）：
      · 节奏（freq）：多久**发布**一次 —— 每日 / 每周一 / 不定期
      · 窗口（win） ：一次发布的结论覆盖**多少天**的数据 —— 跨日 / 7 天 / 21 天 / 30 天滚动
    混为一谈会产生「周报却写着 30 天」「每日更新却只有 30 天窗口」的误解。
    窗口一律独立成行，读者能直接看出「这份报告的新鲜度」。

    🔴 11-21：国家数从 17 扩到 63，**国数必须动态取**，写死会在扩国后静默说谎。
    """
    _nc = len(feed.COUNTRY_NAME)
    def card(href, title, desc, scope, freq="daily", badge=None, answer=None, win=None):
        fcls = {"daily": "mfreq-daily", "weekly": "mfreq-weekly",
                "topic": "mfreq-topic", "irregular": "mfreq-irregular",
                "tracked": "mfreq-tracked",
                # #105 专题生命周期三态（不是发布节奏）
                "candidate": "mfreq-candidate",
                "tracking": "mfreq-tracking",
                "misread": "mfreq-misread"}.get(freq, "")
        flab = {"daily": "每日", "weekly": "每周一", "topic": "候选触发",
                "irregular": "不定期", "tracked": "每日复核",
                "candidate": "候选中", "tracking": "跟踪中",
                "misread": "已误读"}.get(freq, freq)
        tag = f'<span class="freq">{badge or flab}</span>' if (badge or flab) else ""
        ans = f'<div class="ma">回答：{answer}</div>' if answer else ""
        winrow = f'<div class="mw"><span class="wl">统计窗口</span>{win}</div>' if win else ""
        return (f'<a class="mcard {fcls}" href="{href}" target="_blank">'
                f'<div class="mt">{title}{tag}</div>'
                f'{ans}'
                f'<div class="md">{desc}</div>'
                f'{winrow}'
                f'<div class="ms">口径：{scope}</div></a>')

    # 🔴 #105：专题卡的右上角标签是**生命周期状态**，按 topic_tracking.json
    #    的裁决动态分配，不是「发布节奏」。页面缺断言 → 候选中；断言被判
    #    误读 → 已误读。绝不手写页面→状态映射。
    _states = topic_page_states()

    def tcard(href, title, desc, scope, answer=None, win=None):
        return card(href, title, desc, scope,
                    freq=_states.get(href, "candidate"),
                    answer=answer, win=win)

    groups = [
        ("每天看", "⏱️", [
            # 🔴🔴 12-04：早期机会独立页 —— 全站唯一按「上架 ≤90 天」硬门槛筛的入口。
            #   审计结论：真正符合「尽早发现机会」目的的内容，此前被降级在首页中段、
            #   无独立页、不在四层分工里。提为独立页并置于本组首位。
            card("early_opportunity.html", "🌱 早期机会",
                 "上架 ≤90 天的硬门槛池，按早期分排序；并披露「我们发现得够早吗」（上架→首现延迟）。",
                 "主池 ≤90 天子集 + 早期分六维（早期 50/首现 10/广度 10/大市场 5/名次 10/持续 15）"
                 " + 发现延迟分档 + 每卡「第一步该验证什么」", "daily",
                 answer="现在动手还来得及吗、我们发现得够早吗",
                 win="上架 <b>≤90 天</b>硬门槛 · 延迟 = 上架天数 − 首现距今 · 每日 09:22 重算"),
            card("analysis.html", "🔍 每日研判",
                 "今天谁在涨、哪些赛道是蓝海、该先验证什么。跨日对比得出，含行动建议。",
                 "今日 vs 昨日快照差分 + 分类起量率 + 赛道红黄绿分级", "daily",
                 answer="今天发生了什么变化，我该先看哪个赛道",
                 win="<b>跨日差分</b>（今日 vs 昨日）· 赛道起量率用 <b>3 天</b>基线"),
            card("social_breakout.html", "🚀 社媒爆发雷达",
                 "独立筛选链：已在多国高位占领、排名正在加速、且社交媒体有扩散迹象。",
                 "首现≤21天 + ≥3国 + 榜位≤60 + 社媒取证证据", "daily",
                 answer="哪个标的正在爆发、能不能复制",
                 win="<b>21 天首现窗</b> · 爆发速度回看 <b>7 天</b>"),
            card("emergence.html", "新涌现机会",
                 "不依赖既有专题：直接从最近 10 天榜单变化里扫新冒头的游戏与非游戏。",
                 "双口径首现 + 剔除扩容日 + 逐日差分 + 轨迹闸门 + 规模筛", "daily",
                 answer="最近 7/10 天从榜单变化里新冒出来、还没被专题归纳的机会",
                 win="<b>10 天滚动窗</b> · 扩容后逐日差分 + 名次/覆盖轨迹"),
        ]),
        ("每周看", "📆", [
            card("true_opportunity.html", "🎯 真机会周报",
                 "最近 30 天首次上榜的新面孔，经过滤留下的候选清单。人群更少但更真。",
                 "双口径首现 + 六重过滤（当日≥3国 或 大市场直通 + 在榜≥3天 + 榜位≤100 + 非孤岛 + 非大厂）", "weekly",
                 answer="这一周真正值得看的新产品是哪几个",
                 win="<b>30 天滚动首现窗</b>（不是只看本周）·「本周新增」= 近 7 天首现 · 每卡带机会分与六维拆解"),
        ]),
        ("查底层数据", "🗂️", [
            card("raw.html", "📊 原始榜单数据",
                 "全量明细底表，可自由筛选、展开看排名轨迹与相似 App。自己挖结论用。",
                 f"{_nc} 国 × 3 榜 Top100 去重，共约 3100 款，无研判", "daily",
                 answer="某个 App / 某个国家 / 某段时间的全部原始记录",
                 win="全量历史快照，可自选日期回看"),
            card("report.html", "📋 分榜段日报",
                 "按市场×榜段看新晋 App 卡片，含开发者、评论、逐国榜位与分析师短评。",
                 "新晋 = 上架≤180天 或 跟踪窗口内真实新进榜", "daily",
                 answer="某个市场某个榜段，今天新冒出来的是哪些",
                 win="<b>当日快照</b> · 新晋判定用「今日 vs 昨日」跨日差分"),
        ]),
        ("看趋势", "📈", [
            card("entry_age_trend.html", "📈 新进分布趋势",
                 "榜单新进产品的上架天数分布，看新机会窗口在扩大还是收窄。",
                 f"{_nc} 国 + 全球 × 免费/畅销 × 首现/换手，已剔除首周左截断", "daily",
                 answer="榜单新血是越来越新，还是越来越老",
                 win="近 <b>60 天</b>逐日分布（每日重算）"),
            card("momentum.html", "💨 动量看板",
                 "4 强市场（中美日德）逐榜名次位移，谁在往上爬、谁是新进榜。",
                 "当前榜位 vs 7 日前位移，无质量筛选", "daily",
                 answer="此刻正在爬榜的是谁（原始热度，不做质量判断）",
                 win="名次位移回看 <b>7 天</b>（当前 vs 7 日前）"),
        ]),
        ("外部情报", "🌐", [
            card("last30days.html", "🌐 30 天资讯",
                 "Hacker News / GitHub 上近 30 天的行业动态：政策、平台变化、独立开发变现。",
                 "外部抓取聚类，与榜单数据无交集", "daily",
                 answer="行业/平台最近发生了什么（榜单之外的变量）",
                 win="<b>30 天滚动窗</b> · 每日重建，<b>每天可能零新增</b>"),
        ]),
        ("专题深读", "📚", [
            tcard("research_small_tool_opportunities.html", "🔬 Antizuck 模式 · 小工具机会清单",
                  "从 Antizuck 这类单品拆出的同类小工具机会清单（与下方单品深读配套看）。",
                  "单品拆解 + 同类扫描，非日更数据",
                  answer="这个单品能不能复制、还有哪些同类可做",
                  win="<b>45 天滚动窗</b>内同主题 ≥3 个独立开发者进大市场 → 触发 · 断言<b>每日复核</b>"),
            tcard("research_antizuck.html", "🔬 Antizuck 单品深度研究",
                  "Antizuck Smart Glasses Scanner 的功能、壁垒、可复制性逐项拆解。",
                  "单品级研究，非日更数据",
                  answer="这个产品具体是怎么做的、壁垒在哪",
                  win="<b>45 天滚动窗</b>触发 · 断言「不是可长期经营的赛道」<b>每日复核</b>"),
            tcard("research_sensor_analysis_tools.html", "📐 传感器数据分析 · 机会清单",
                  "传感器数据分析类小工具的机会清单（配套下方竞争度校准报告看）。",
                  "赛道扫描 + 竞品对照，非日更数据",
                  answer="传感器类小工具还有哪些空白",
                  win="<b>45 天滚动窗</b>触发 · 清单有效性断言<b>每日复核</b>"),
            tcard("research_sensor_competition.html", "📐 传感器小工具 · 竞争度校准",
                  "对上述清单逐个做 App Store 竞争度校准，剔除看起来热但其实已红海的。",
                  "清单项逐一对照榜单数据校准",
                  answer="清单里的机会是不是已经被人做掉了",
                  win="<b>45 天滚动窗</b>触发 · 断言「看着热其实已红海」<b>每日复核</b>"),
            tcard("topic_film_camera.html", "🎞️ 胶片相机 · 细分模式验证",
                  "机制自动触发的第一篇专题：胶片相机 App 已被 4+ 家独立开发者同时验证。",
                  "主题 token 聚类 + 大市场首次突破，非日更数据",
                  answer="这个细分模式成立了吗、能不能进",
                  win="<b>45 天滚动窗</b>内 ≥4 个独立开发者 · 断言<b>每日复核</b>"),
            tcard("blueocean_paid_tools.html", "💎 付费轻工具 · 蓝海带",
                  "付费榜 $0.99–$9.99 的独立开发者轻工具：谁刚进来、哪些品类已有多人独立验证。",
                  "新涌现主池切片：付费榜 × 价格带 × 品类白名单 × 上架≤120 天 × 独立开发者",
                  answer="哪个付费轻工具带有真实供给进入、我能不能切一刀",
                  win="<b>10 天滚动窗</b>主池 · 集群用<b>不限上架天数</b>的宽口径 · 断言「新进入者 14 天 liveNcc 中位数≥5」<b>每日复核</b>"),
            tcard("opportunity_2026-11-05_v9_photo_filter_metapreset.html", "🎞️ 相机滤镜 · 元滤镜可行性",
                  "相机滤镜原理、AI 生成 LUT 的「元滤镜」产品可行性、拍照辅助需求包全景。",
                  "技术可行性研究 + 需求包扫描，非日更数据",
                  answer="滤镜这个方向能不能做、怎么做",
                  win="<b>45 天滚动窗</b>触发 · 断言「元滤镜是否成立」<b>每日复核</b>"),
        ]),
    ]

    out = ['<div class="map" id="report-map"><div class="mhead"><h3>📚 报告地图</h3>'
           '<span>每个报告回答一个明确问题 · 榜单数据每日 09:00 更新 · 历史数据可按日期回看</span></div>']
    for label, icon, cards in groups:
        out.append(f'<div class="mgroup"><div class="mglabel"><i>{icon}</i>{label}</div>'
                   f'<div class="mgrid2">{"".join(cards)}</div></div>')
    # 说明「节奏 ≠ 窗口」——这是用户最容易误解的地方，必须在地图上就说清
    out.append(
        '<p style="font-size:12px;color:#5b636e;margin:14px 0 0;line-height:1.7;'
        'border-top:1px dashed #e4e8f0;padding-top:11px">'
        '<b style="color:#364fbd">标签怎么读：</b>'
        '右上角彩色标签 = <b>发布节奏</b>（多久发一次）；'
        '卡片里「统计窗口」一行 = <b>这份报告覆盖多少天的数据</b>。'
        '🔴 <b>「专题深读」组是例外</b>：它的右上角是<b>生命周期状态</b>'
        '（候选中 / 跟踪中 / 已误读），由每日断言裁决动态决定，不是发布节奏；'
        '专题仍按「攒够信号才动笔」，发布后断言每日复核。'
        '两者<b>不是一回事</b>——「真机会周报」每周一发布，但它的候选池统计的是'
        '<b>滚动 30 天</b>内首次上榜的新面孔，所以周报里会出现「30 天首现窗」；'
        '「30 天资讯」每天重建，但内容是<b>滚动 30 天</b>的外部情报，某天可能零新增。'
        '</p>')
    # 末尾互查说明：告诉读者「为什么有这么多页」——它们不是同一件事的重复展示
    out.append(
        '<p style="font-size:12px;color:#5b636e;margin:10px 0 0;line-height:1.7;">'
        '<b style="color:#364fbd">为什么这么多页？它们不重复：</b>'
        '<b>日变</b>（今天发生什么）→ <b>早期</b>（现在动手还来得及吗）→ '
        '<b>周选</b>（这周值得看谁）→ '
        '<b>快信号</b>（正在爆发且可复制）→ <b>底表</b>（全部原始记录，自己挖）→ '
        '<b>趋势</b>（结构在变好还是变坏）。'
        '每页顶部都写明了它<b>回答什么问题</b>与<b>数据口径</b>；'
        '如果你只想看一个入口，从上面「每天看」三张卡开始。'
        '</p>')
    out.append('</div>')
    return "\n".join(out)


def _cc_map_json():
    """国家代码 → 中文名。**从 appstore_feed.COUNTRIES 动态派生**，不硬编码 ——
    11-21 扩到 63 国时，首页曾因为这张手写表只列了 19 国而漏显示新国家名。
    """
    return json.dumps({c[0]: c[1] for c in feed.COUNTRIES}, ensure_ascii=False)


def build_trends_block():
    """生成「周度趋势」卡片：预生成最近 N 周，前端用周选择器切换。

    原来只算 window_days=7 且 to_date 写死最新日 → 页面上永远只有"最近一周"，
    读者回看上周/上上周时无从查起（历史 fragments 里其实也没有这个区块）。
    现在把最近 N 周全部算好嵌进静态页，切换是纯前端行为，不增加任何请求。
    """
    try:
        ds = sorted(apisrv.available_dates())
    except Exception as e:
        return f'<div class="sec"><h3>📈 周度趋势</h3><p style="color:#adb5bd;font-size:12px">趋势数据暂不可用（{e}）</p></div>'
    if not ds:
        return ""
    latest = ds[-1]
    try:
        latest_d = datetime.date.fromisoformat(latest)
    except Exception:
        return ""

    panes, seen = [], set()
    for k in range(TREND_WEEKS):
        to_date = (latest_d - datetime.timedelta(days=7 * k)).isoformat()
        try:
            t = apisrv._build_trends(window_days=7, to_date=to_date)
        except Exception as e:
            print(f"[warn] trends week {k} ({to_date}) 失败: {e}")
            break
        if not t:
            break
        # 数据不足时 _build_trends 会不断对齐到同一个窗口，去重避免重复 pane
        key = (t["window"]["from"], t["window"]["to"])
        if key in seen:
            break
        seen.add(key)
        panes.append(t)
        if len(ds) and t["window"]["from"] <= ds[0]:
            # 已经顶到最早数据，不必再往前
            break

    if not panes:
        return ""

    opts, bodies = [], []
    for i, t in enumerate(panes):
        w = t["window"]
        tag = "（最新）" if i == 0 else ""
        opts.append(f'<option value="{i}">{w["from"]} → {w["to"]}{tag}</option>')
        hidden = "" if i == 0 else " hidden"
        # 最新周：追加「真机会池·本周名次变化」占位（前端 fetch 真机会 JSON 渲染，
        # 不引入 pipeline 构建顺序依赖；该 JSON 每周单独生成、站点根目录可访问）
        mv_slot = ('<div id="wkOpportunityMoves" style="margin-top:14px"></div>') if i == 0 else ''
        bodies.append(
            f'<div class="wk-pane" data-wk="{i}"{hidden}>'
            f'<div class="wk-range">{w["from"]} → {w["to"]} · {w["dates_used"]} 个数据日</div>'
            f'{_trend_pane_html(t)}{mv_slot}</div>'
        )

    # 前端补渲染：读 true_opportunity_data.json 的 chart_moves，展示机会池本周涨跌 TOP5
    moves_js = """
<script>
(function(){
  var slot=document.getElementById('wkOpportunityMoves');
  if(!slot) return;
  fetch('true_opportunity_data.json',{cache:'no-cache'}).then(function(r){return r.json();}).then(function(d){
    var cm=(d&&d.meta&&d.meta.chart_moves)||{};
    var names={}; (d.game||[]).concat(d.nongame||[]).forEach(function(c){names[c.id]=c;});
    var arr=Object.keys(cm).map(function(k){return cm[k];}).filter(function(x){return x&&x.series&&x.delta;});
    if(!arr.length){return;}
    var up=arr.filter(function(x){return x.delta<0;}).sort(function(a,b){return a.delta-b.delta;}).slice(0,5);
    var dn=arr.filter(function(x){return x.delta>0;}).sort(function(a,b){return b.delta-a.delta;}).slice(0,5);
    var CC=__CC_JSON__;
    var TY={paid:'付费',free:'免费',grossing:'畅销'};
    function rows(list,rising){
      if(!list.length) return '<tr><td colspan="3" style="color:#adb5bd">无</td></tr>';
      return list.map(function(m){
        var c=names[m.id]||{}, nm=(c.name||m.id).slice(0,20), dd=Math.abs(m.delta);
        var link=c.url?'<a href="'+c.url+'" target="_blank" rel="noopener">'+nm+'</a>':nm;
        return '<tr><td style="color:'+(rising?'#e03131':'#2f9e44')+';font-weight:700;white-space:nowrap">'+(rising?'▲':'▼')+dd+'</td>'
          +'<td>'+link+' <span style="color:#9aa1ab;font-size:10px">'+(CC[m.cc]||m.cc)+(TY[m.typ]||'')+'</span></td>'
          +'<td style="color:#868e96;white-space:nowrap">#'+m.first+' → #'+m.last+'</td></tr>';
      }).join('');
    }
    var date=(d.meta&&d.meta.data_date)||'';
    slot.innerHTML='<div style="border-top:1px dashed #e2e6ec;padding-top:12px;margin-top:6px">'
      +'<div style="font-size:12px;font-weight:650;color:#8a8f99;margin-bottom:8px">🎯 真机会池 · 本周名次变化 <span style="font-weight:400;color:#adb5bd">（'+date+' 快照 · 详见 <a href="true_opportunity.html">真正的新机会 ↗</a>）</span></div>'
      +'<div style="display:grid;grid-template-columns:1fr 1fr;gap:16px" class="wk-grid2">'
      +'<div><div style="font-size:11px;color:#e03131;font-weight:600;margin-bottom:4px">🔴 冲榜最快</div><table><tbody>'+rows(up,true)+'</tbody></table></div>'
      +'<div><div style="font-size:11px;color:#2f9e44;font-weight:600;margin-bottom:4px">🟢 下滑最多</div><table><tbody>'+rows(dn,false)+'</tbody></table></div>'
      +'</div></div>';
  }).catch(function(){});
})();
</script>
"""

    return f"""
<div class="sec" id="trend-sec">
  <div class="wk-head">
    <h3>📈 周度趋势</h3>
    <div class="wk-nav">
      <button type="button" class="wkbtn" id="wk-prev" aria-label="更早一周">← 更早</button>
      <select id="wk-sel" aria-label="选择周">{''.join(opts)}</select>
      <button type="button" class="wkbtn" id="wk-next" aria-label="更新一周">更新 →</button>
      <span class="wk-hint">共 {len(panes)} 周</span>
    </div>
  </div>
  {''.join(bodies)}
</div>
{moves_js}"""

# 收集每日概要（原始快照）
summaries = {}
for f in glob.glob(os.path.join(BASE, "summary_*.json")):
    d = os.path.basename(f)[len("summary_"):-len(".json")]
    try:
        summaries[d] = json.load(open(f, encoding="utf-8"))
    except Exception:
        pass

# 收集研判概要（蓝海候选）
analyses = {}
for f in glob.glob(os.path.join(BASE, "analysis_summary_*.json")):
    d = os.path.basename(f)[len("analysis_summary_"):-len(".json")]
    try:
        analyses[d] = json.load(open(f, encoding="utf-8"))
    except Exception:
        pass

# 报告文件
reports = {}
for f in glob.glob(os.path.join(BASE, "report_*.html")):
    d = os.path.basename(f)[len("report_"):-len(".html")]
    reports[d] = "report_" + d + ".html"
analysis_reports = {}
for f in glob.glob(os.path.join(BASE, "analysis_*.html")):
    d = os.path.basename(f)[len("analysis_"):-len(".html")]
    analysis_reports[d] = "analysis_" + d + ".html"

days = sorted(set(summaries) | set(analyses) | set(reports) | set(analysis_reports), reverse=True)
today = datetime.date.today().strftime("%Y-%m-%d")

today_analysis = analysis_reports.get(today) or (sorted(analysis_reports.values())[-1] if analysis_reports else "analysis.html")
today_report = reports.get(today) or "report.html"
today_label = ("📅 今日报告 · " + today) if today in analysis_reports else ("📅 最新报告 · " + (sorted(analysis_reports)[-1] if analysis_reports else today))
# 🔴 本地旧快照里 analyses 可能存 None；直接 .get() 会让首页生成器崩在 f-string。
# 用 {} 兜底只影响 KPI 显示（显示 —），不改变线上有数据时的取值。
head = (analyses.get(days[0]) if days else {}) or {}
n_country = len(feed.COUNTRY_NAME)

CSS = """
* { box-sizing: border-box; }
body { font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif; margin:0; background:#f5f6f8; color:#1f2329; line-height:1.6; }
.wrap { max-width:980px; margin:0 auto; padding:28px 18px 60px; }
h1 { font-size:22px; margin:0; }
.sub { color:#8a8f99; font-size:12px; margin:4px 0 18px; }
.hero { background:linear-gradient(135deg,#3b5bdb,#5c7cfa); color:#fff; border-radius:14px; padding:20px 22px; margin-bottom:6px; }
.hero .tlabel { font-size:18px; font-weight:700; }
.hero .tdesc { font-size:12px; color:#fff; opacity:.95; margin-top:4px; max-width:560px; line-height:1.6; }
.hero .btns { margin-top:16px; display:flex; gap:12px; flex-wrap:wrap; align-items:stretch; }
/* 主按钮：研判（白底突出） */
/* 🔴 12-04：b0 = 早期机会（第一入口）。用青绿实心 + 左侧粗边，视觉权重高于 b1。 */
.hero a.b0 { background:#e3fafc; color:#0b7285; text-decoration:none; border-radius:11px; padding:12px 20px; display:inline-flex; flex-direction:column; gap:2px; min-width:190px; flex:1 1 220px; border-left:4px solid #0c8599; transition:background .15s; }
.hero a.b0 .bi { font-size:15px; font-weight:700; }
.hero a.b0 .bs { font-size:11px; color:#0c6b7d; font-weight:400; }
.hero a.b0:hover { background:#c5f6fa; transform:translateY(-1px); box-shadow:0 4px 12px rgba(0,0,0,.15); }
.hero a.b1 { background:#fff; color:#3b5bdb; text-decoration:none; border-radius:11px; padding:12px 20px; display:inline-flex; flex-direction:column; gap:2px; min-width:170px; flex:1 1 200px; transition:background .15s; }
.hero a.b1 .bi { font-size:15px; font-weight:700; }
.hero a.b1 .bs { font-size:11px; color:#3654c8; font-weight:400; }
.hero a.b1:hover { background:#eef2ff; transform:translateY(-1px); box-shadow:0 4px 12px rgba(0,0,0,.15); }
/* 次按钮：原始数据（半透明底 + 左色条） */
.hero a.b2 { background:#eef2ff; color:#2b3f8f; text-decoration:none; border-radius:11px; padding:12px 18px; display:inline-flex; flex-direction:column; gap:2px; min-width:160px; flex:1 1 180px; border-left:3px solid #3b5bdb; transition:background .15s; }
.hero a.b2 .bi { font-size:14px; font-weight:700; }
.hero a.b2 .bs { font-size:11px; color:#3654c8; font-weight:400; }
.hero a.b2:hover { background:#e3e9ff; transform:translateY(-1px); box-shadow:0 4px 12px rgba(0,0,0,.15); }
/* 三级按钮：结论日报（虚线框 + 右箭头） */
.hero a.b3 { background:transparent; color:#fff; text-decoration:none; border-radius:11px; padding:12px 18px; display:inline-flex; flex-direction:column; gap:2px; min-width:160px; flex:1 1 180px; border:1px dashed rgba(255,255,255,.45); transition:all .15s; }
.hero a.b3 .bi { font-size:14px; font-weight:700; }
.hero a.b3 .bs { font-size:11px; color:#fff; font-weight:400; }
.hero a.b3:hover { background:rgba(255,255,255,.1); border-color:rgba(255,255,255,.7); transform:translateY(-1px); }
/* 🔴 12-04：今天先看哪页（各机会页标的数 + 自动推荐） */
.todaynav { background:#fff; border:1px solid #e4e8f0; border-radius:14px; padding:16px 20px; margin:18px 0; }
.todaynav .tn-head { display:flex; align-items:baseline; gap:12px; flex-wrap:wrap; margin-bottom:13px; }
.todaynav .tn-head h3 { margin:0; font-size:16px; font-weight:650; }
.todaynav .tn-head span { font-size:12px; color:#8a8f99; }
.tn-grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(210px,1fr)); gap:11px; }
.tnav { display:block; text-decoration:none; color:inherit; background:#fafbfc;
  border:1px solid #e7e9ed; border-radius:11px; padding:12px 14px; transition:.15s; }
.tnav:hover { border-color:#c7cdd6; transform:translateY(-1px); box-shadow:0 3px 10px rgba(20,25,35,.06); }
.tnav.rec { border-color:#0c8599; background:#e3fafc; box-shadow:0 2px 10px rgba(12,133,153,.10); }
.tnav .tn-top { display:flex; align-items:center; gap:7px; margin-bottom:8px; }
.tnav .tn-ic { font-size:15px; }
.tnav .tn-nm { font-size:14px; font-weight:650; }
.tnav.rec .tn-nm { color:#0c8599; }
.tnav .tn-badge { margin-left:auto; font-size:10px; font-weight:700; padding:2px 8px;
  border-radius:20px; background:#0c8599; color:#fff; white-space:nowrap; }
.tnav .tn-nums { display:flex; gap:10px; flex-wrap:wrap; font-size:11.5px; color:#5b636e; margin-bottom:7px; }
.tnav .tn-nums b { font-size:15px; font-weight:700; color:#1c1f24; font-variant-numeric:tabular-nums; }
.tnav .tn-ng b { color:#0c8599; }
.tnav .tn-extra { font-size:11px; color:#7b828c; line-height:1.5; }
.tnav .tn-why { font-size:11px; color:#8a8f99; margin-top:5px; padding-top:5px; border-top:1px dashed #e7e9ed; }
.todaynav .tn-rec { margin:13px 0 0; font-size:13px; color:#155e63; line-height:1.75;
  background:#f0fdfa; border-left:3px solid #0c8599; padding:10px 13px; border-radius:0 8px 8px 0; }
.todaynav .tn-rec b { color:#0b7285; }
.todaynav .tn-rec a { color:#0c8599; font-weight:600; }
.todaynav .tn-note { margin:10px 0 0; font-size:11.5px; color:#8a8f99; line-height:1.7; }
/* 报告地图：全站页面定位速查，避免访客在多个报告间迷路 */
.map { background:#fff; border:1px solid #e4e8f0; border-radius:14px; padding:16px 18px; margin:14px 0; }
/* 全站更新时刻表 */
.sched{background:#fff;border:1px solid #e4e8f0;border-radius:14px;padding:16px 18px;margin:14px 0;border-left:4px solid #d9480f}
.sched .shead{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;margin-bottom:10px}
.sched .shead h3{margin:0;font-size:16px;font-weight:700;color:#1f2329}
.sched .shead span{font-size:12px;color:#8a8f99}
.sched .stbl{border:1px solid #eef0f4;border-radius:9px;overflow:hidden}
.sched .srow{display:grid;grid-template-columns:64px 76px 1.25fr 1.4fr;gap:10px;padding:8px 12px;border-bottom:1px solid #f2f4f7;align-items:center;font-size:12.5px;color:#495057}
.sched .srow:last-child{border-bottom:0}
.sched .srow:nth-child(even){background:#fafbfc}
.sched .srow.sh{background:#f4f6fd;color:#364fbd;font-weight:700;font-size:11.5px}
.sched .srow .st{font-variant-numeric:tabular-nums;color:#1f2329;font-weight:600}
.sched .srow .sn{color:#1f2329}
.sched .srow .sw{color:#5b636e;line-height:1.5}
.sched .srow .sw b{color:#364fbd}
.sched .freq{display:inline-block;font-size:10px;font-weight:600;padding:1px 6px;border-radius:20px;background:#eef2ff;color:#3b5bdb}
.sched .freq.mfreq-daily{background:#e6fcf5;color:#0c8599}
.sched .freq.mfreq-weekly{background:#fff4e6;color:#d9480f}
.sched .freq.mfreq-irregular{background:#f1f3f5;color:#5b636e}
.sched .snote{font-size:12px;color:#5b636e;margin:11px 0 0;line-height:1.7}
.sched .snote b{color:#364fbd}
@media (max-width:760px){.sched .srow{grid-template-columns:56px 66px 1fr}.sched .srow .sw{grid-column:1/-1;padding-left:0}}
.map .mhead { display:flex; align-items:baseline; gap:10px; flex-wrap:wrap; margin-bottom:4px; }
.map .mhead h3 { margin:0; font-size:16px; font-weight:700; color:#1f2329; }
.map .mhead span { font-size:12px; color:#8a8f99; }
.map .mgroup { margin-top:12px; }
.map .mglabel { font-size:11.5px; font-weight:700; color:#3b5bdb; letter-spacing:.3px; margin-bottom:7px; display:flex; align-items:center; gap:6px; }
.map .mglabel i { font-style:normal; font-size:13px; }
.map .mgrid2 { display:grid; grid-template-columns:repeat(auto-fill,minmax(300px,1fr)); gap:9px; }
.map a.mcard { display:block; text-decoration:none; color:inherit; background:#fafbfc; border:1px solid #eef0f4; border-radius:10px; padding:10px 12px; transition:.15s; }
.map a.mcard:hover { background:#f2f6fd; border-color:#c5d0f5; transform:translateY(-1px); }
.map a.mcard .mt { font-size:13.5px; font-weight:700; color:#1f2329; display:flex; align-items:center; gap:6px; }
.map a.mcard .mt .freq { margin-left:auto; font-size:10px; font-weight:600; padding:1px 6px; border-radius:20px; background:#eef2ff; color:#3b5bdb; }
.map a.mcard.mfreq-daily .freq { background:#e6fcf5; color:#0c8599; }
.map a.mcard.mfreq-weekly .freq { background:#fff4e6; color:#d9480f; }
.map a.mcard.mfreq-topic .freq { background:#f3f0ff; color:#6741d9; }
.map a.mcard.mfreq-irregular .freq { background:#f1f3f5; color:#5b636e; }
.map a.mcard.mfreq-tracked .freq { background:#e7f5ff; color:#1971c2; }
/* #105 专题生命周期三态。🔴 同元素类必须连写（.map a.mcard.mfreq-xxx .freq），
   写成后代选择器 .map a.mcard .mfreq-xxx .freq 不生效 —— 验收读 getComputedStyle()。 */
.map a.mcard.mfreq-candidate .freq { background:#f3f0ff; color:#6741d9; }
.map a.mcard.mfreq-tracking .freq { background:#e7f5ff; color:#1971c2; }
.map a.mcard.mfreq-misread .freq { background:#fff0f0; color:#c92a2a; }

/* ── 专题机制看板（第六轮新增）────────────────────────────── */
#topic-pipeline { margin:16px 0 0; }
.tstats { display:flex; flex-wrap:wrap; gap:8px; margin:10px 0 14px; }
.tstat { background:#fff; border:1px solid #e4e8f0; border-radius:10px;
  padding:7px 13px; min-width:88px; }
.tstat b { display:block; font-size:19px; color:#1f2329; line-height:1.25; }
.tstat span { font-size:11px; color:#5b636e; }
/* 🔴 两栏不等宽：左栏候选池需要更多宽度放产品名 */
.tcols { display:grid; grid-template-columns:1.15fr 1fr; gap:14px; }
@media (max-width:900px){ .tcols { grid-template-columns:1fr; } }
.tcol { background:#fff; border:1px solid #e4e8f0; border-radius:12px; padding:13px 15px; }
.tcol h4 { margin:0 0 5px; font-size:14px; color:#364fbd; }
.thint { font-weight:400; font-size:11px; color:#8a8f99; margin-left:6px; }
.tdesc { font-size:12px; color:#5b636e; margin:0 0 9px; line-height:1.65; }
.ttab { width:100%; border-collapse:collapse; font-size:12px; }
.ttab th { text-align:left; color:#8a8f99; font-weight:600; font-size:11px;
  padding:5px 6px; border-bottom:1px solid #e4e8f0; }
.ttab td { padding:6px; border-bottom:1px solid #f1f3f5; vertical-align:top;
  line-height:1.5; }
.ttab tr:last-child td { border-bottom:none; }
/* 🔴 候选池列宽：产品名列要宽，数字列窄
   「独立开发者」表头 5 个字，60px 会折成两行 → 给到 72px */
.ttab-cand { table-layout:fixed; }
.ttab-cand th:nth-child(1), .ttab-cand td:nth-child(1) { width:74px; }
.ttab-cand th:nth-child(3), .ttab-cand td:nth-child(3) { width:72px; }
.ttab-cand th:nth-child(4), .ttab-cand td:nth-child(4) { width:58px; }
.ttab-cand th:nth-child(5), .ttab-cand td:nth-child(5) { width:76px; }
/* 表头不折行 */
.ttab-cand th { white-space:nowrap; }
/* 🔴 断言文本较长，允许换行并收紧行距 */
.tt { font-weight:600; color:#1f2329; line-height:1.45; }
.tn { color:#343a40; }
.tprod { line-height:1.5; }
/* 🔴 产品名不换行 + 省略号：左栏列宽有限时，
   长名硬换行会变成 3–4 行把表格撑得很高（实测截图确认）。 */
.tprod > span.tname { display:inline-block; max-width:100%; overflow:hidden;
  text-overflow:ellipsis; white-space:nowrap; vertical-align:bottom; }
.tsub { color:#9aa0a6; font-size:10px; margin-left:5px; white-space:nowrap; }
.tnum { text-align:right; white-space:nowrap; color:#364fbd; font-weight:600; }
.td { color:#8a8f99; font-size:11px; white-space:nowrap; }
/* 🔴 专题页文件名：允许换行（列窄时硬截断会丢掉后半段）
   🔴 第七轮实测修：`word-break:break-all` 会把文件名**从单词中间劈开**
      （实测截图：research_antizu / ck.html、opportunity_202 / 6-11-05_v9_ph…）
      → 改用 `overflow-wrap:anywhere`：优先在分隔符（_ - . /）处断行，
      实在放不下才在任意字符间断。 */
.tlink { white-space:normal; overflow-wrap:anywhere; word-break:normal;
  line-height:1.45; }
/* 🔴 第七轮实测修：裁决表原来**没有** table-layout:fixed →
   「断言」列（长中文）吃掉几乎全部宽度，专题页列被压到最窄 → 文件名只能
   从字符中间劈开。给固定列宽后，专题页列有稳定空间。 */
.ttab-track { table-layout:fixed; }
.ttab-track th:nth-child(1), .ttab-track td:nth-child(1) { width:40%; }
/* 🔴 第七轮实测修：「实测 / 阈值」与「裁决」两个表头挤成
   「实测 / 阈值裁决」（实测截图确认）→ 两列各给足宽度。 */
.ttab-track th:nth-child(2), .ttab-track td:nth-child(2) { width:18%; }
.ttab-track th:nth-child(3), .ttab-track td:nth-child(3) { width:18%; }
.ttab-track th:nth-child(4), .ttab-track td:nth-child(4) { width:24%; }
.ttab-track th { white-space:nowrap; }
.tagline { background:#f3f0ff; color:#6741d9; padding:1px 7px;
  border-radius:6px; font-size:11px; }
.tstate { display:inline-block; padding:1px 7px; border-radius:6px; font-size:11px;
  white-space:nowrap; }
.st-held { background:#e6fcf5; color:#0c8599; }
.st-strengthened { background:#e7f5ff; color:#1971c2; }
.st-refine { background:#fff4e6; color:#d9480f; }
.st-misread { background:#ffe3e3; color:#c92a2a; }
.topic-note { font-size:12px; color:#8a8f99; padding:12px 0; }
.map a.mcard .mw { font-size:10.5px; color:#495057; margin-top:5px; line-height:1.5; }
.map a.mcard .mw .wl { display:inline-block; background:#eef2ff; color:#3b5bdb; font-weight:600; border-radius:4px; padding:1px 5px; margin-right:5px; font-size:10px; }
.map a.mcard .mw b { color:#1f2329; font-weight:600; }
.map a.mcard .md { font-size:11.5px; color:#5b636e; margin-top:4px; line-height:1.55; }
.map a.mcard .ma { font-size:11.5px; color:#364fbd; background:#f2f5fd; border-radius:5px; padding:4px 7px; margin-top:6px; line-height:1.5; }
.map a.mcard .ms { font-size:10.5px; color:#9aa1ab; margin-top:5px; }
.map a.mcard .ms b { color:#3b5bdb; font-weight:600; }
.kpi { display:flex; gap:12px; flex-wrap:wrap; margin:18px 0; }
.kpi>div { flex:1; min-width:130px; background:#eef2ff; border-radius:10px; padding:12px 14px; }
.kpi b { font-size:20px; color:#3b5bdb; display:block; }
.kpi span { font-size:11px; color:#5b6b8a; }
.sec { background:#fff; border-radius:12px; padding:16px 18px; margin:14px 0; box-shadow:0 1px 3px rgba(0,0,0,.05); }
.sec h3 { margin:0 0 12px; font-size:16px; }
table { width:100%; border-collapse:collapse; font-size:13px; }
th,td { text-align:left; padding:9px 10px; border-bottom:1px solid #eef0f3; }
th { color:#8a8f99; font-weight:600; }
tr:hover td { background:#f8f9fb; }
.open { color:#3b5bdb; text-decoration:none; font-weight:600; white-space:nowrap; margin-right:10px; }
.open:hover { text-decoration:underline; }
.badge { display:inline-block; background:#fff0f6; color:#c2255c; font-size:10px; padding:2px 7px; border-radius:5px; margin-left:6px; }
.foot { color:#8a8f99; font-size:11px; margin-top:24px; text-align:center; }
.kgrid { display:flex; gap:12px; flex-wrap:wrap; margin:16px 0 6px; }
.kg { flex:1; min-width:230px; background:#fff; border-radius:12px; padding:14px 16px; box-shadow:0 1px 3px rgba(0,0,0,.05); }
.kg h4 { margin:0 0 10px; font-size:15px; }
.kg .kpi { margin:0; }
.kg .kpi>div { background:#f3f6ff; min-width:0; flex:1 1 44%; }
/* 顶部按日期查看：历史表在页底，这里给显式入口 */
.datepick { display:flex; align-items:center; gap:10px; flex-wrap:wrap; margin:12px 0 4px; padding:12px 16px; background:#f3f6ff; border:1px solid #dde4f7; border-radius:12px; }
.datepick .dp-label { font-size:13px; font-weight:700; color:#3b5bdb; }
.datepick select { padding:7px 12px; font-size:13px; font-weight:600; color:#1f2329; background:#fff; border:1px solid #c5d0f5; border-radius:8px; cursor:pointer; min-width:150px; }
.datepick .dp-btn { display:inline-flex; align-items:center; padding:7px 14px; font-size:13px; font-weight:600; color:#1f2329; background:#fff; border:1px solid #c5d0f5; border-radius:8px; text-decoration:none; white-space:nowrap; }
.datepick .dp-btn:hover { background:#eef2ff; border-color:#3b5bdb; }
.datepick .dp-btn.dp-a { background:#3b5bdb; color:#fff; border-color:#3b5bdb; }
.datepick .dp-btn.dp-a:hover { background:#2f4bc9; }
.datepick .dp-hint { font-size:11.5px; color:#7b8494; }
/* 周度趋势：多周切换 */
.wk-head { display:flex; align-items:center; gap:12px; flex-wrap:wrap; margin-bottom:12px; }
.wk-head h3 { margin:0; }
.wk-nav { display:flex; align-items:center; gap:8px; margin-left:auto; flex-wrap:wrap; }
.wkbtn { padding:6px 12px; font-size:12.5px; font-weight:600; color:#3b5bdb; background:#fff; border:1px solid #c5d0f5; border-radius:8px; cursor:pointer; }
.wkbtn:hover:not([disabled]) { background:#3b5bdb; color:#fff; border-color:#3b5bdb; }
.wkbtn[disabled] { color:#b6bcc9; background:#f7f8fa; border-color:#e6e9ef; cursor:not-allowed; }
#wk-sel { padding:6px 10px; font-size:12.5px; font-weight:600; color:#1f2329; background:#fff; border:1px solid #c5d0f5; border-radius:8px; cursor:pointer; }
.wk-hint { font-size:11.5px; color:#7b8494; }
.wk-range { font-size:12px; color:#8a8f99; margin:-2px 0 10px; font-weight:600; }
.wk-pane[hidden] { display:none; }
"""

rows = ""
for d in days:
    s = summaries.get(d, {})
    sf = s.get("free", s); sp = s.get("paid", {}); sg = s.get("grossing", {})
    a = analyses.get(d, {})
    af = a.get("free", a)
    free_apps = sf.get("total", "—")
    paid_apps = sp.get("total", "—")
    gross_apps = sg.get("total", "—")
    games = af.get("games", "—")
    non = af.get("non_game", "—")
    blue = af.get("blue_candidates", "—")
    ar = analysis_reports.get(d, "analysis.html")
    rr = reports.get(d, "report.html")
    is_today = (d == today)
    badge = '<span class="badge">今日</span>' if is_today else ""
    rows += (f"<tr><td><b>{d}</b>{badge}</td><td>{free_apps}</td><td>{paid_apps}</td><td>{gross_apps}</td>"
             f"<td>{games}</td><td>{non}</td><td><b style='color:#0c8599'>{blue}</b></td>"
             f"<td><a class='open' href='{ar}' target='_blank'>研判 ↗</a>"
             f"<a class='open' href='{rr}' target='_blank'>数据 ↗</a></td></tr>")

# ---- 顶部「按日期查看」选择器 ----
# 加它的原因：历史每日表在页面最底部（60+ 行），要翻很久才找到。
# 这里给一个显式入口：选一个日期 → 两个按钮跟着换目标，研判/数据都能直达。
# 只列出真正有 fragments 的日期，避免点进去是空白页。
def _has_frag(d, kind):
    if kind == "analysis":
        return os.path.exists(os.path.join(BASE, "analysis_fragments_" + d + ".json"))
    return os.path.exists(os.path.join(BASE, "report_fragments_" + d + ".json"))

pick_days = [d for d in days if _has_frag(d, "analysis") or _has_frag(d, "report")]
_pg, _po = {}, []
for _d in pick_days:
    _m = _d[:7]
    if _m not in _pg:
        _pg[_m] = []
        _po.append(_m)
    _pg[_m].append(_d)
_pick_opts = []
for _m in _po:
    _pick_opts.append(f'<optgroup label="{_m}">')
    for _d in _pg[_m]:
        _pick_opts.append(f'<option value="{_d}"{" selected" if _d == pick_days[0] else ""}>{_d}</option>')
    _pick_opts.append("</optgroup>")
_first = pick_days[0] if pick_days else ""
_first_a = ("analysis_" + _first + ".html") if _first and _has_frag(_first, "analysis") else "analysis.html"
_first_r = ("report_" + _first + ".html") if _first and _has_frag(_first, "report") else "report.html"
date_picker = f"""<div class="datepick">
  <span class="dp-label">🗓️ 按日期查看</span>
  <select id="dp-sel" aria-label="选择日期">{''.join(_pick_opts)}</select>
  <a id="dp-analysis" class="dp-btn dp-a" href="{_first_a}">🔍 当日研判 ↗</a>
  <a id="dp-report" class="dp-btn" href="{_first_r}">📋 当日日报 ↗</a>
  <span class="dp-hint">共 {len(pick_days)} 天 · 其他报告见上方「报告地图」</span>
</div>"""

# 报告地图：全站页面定位速查（消除多报告认知重叠）
report_map = build_report_map()
# 🔴🔴 12-05：行动台首屏（首页重构核心 —— 直接回答「今天该做什么」）
try:
    action_desk = build_action_desk()
except Exception as e:
    print(f"[warn] action desk failed: {e}")
    action_desk = ''
# 🔴 12-05：旧页按用途分组（替代 19 个链接平铺）
try:
    grouped_nav = build_grouped_nav()
except Exception as e:
    print(f"[warn] grouped nav failed: {e}")
    grouped_nav = ''
# 🔴 12-04：今天先看哪页（各机会页今日标的数 + 自动推荐）
try:
    today_nav = build_today_nav()
except Exception as e:
    print(f"[warn] today nav failed: {e}")
    today_nav = ''
# 全站调度时间轴：先把「更新节奏 vs 统计窗口」讲清楚，再列页面
schedule_axis = build_schedule_axis()


# 🔴 专题机制看板（第六轮新增）：候选池 + 跟踪裁决
#    必须在 f-string 之前构造 —— f-string 里的 {topic_pipeline} 会被直接求值。
try:
    topic_pipeline = build_topic_pipeline_block()
except Exception as e:
    # 🔴 不能因专题数据缺失而让整个首页生成失败（静默降级 + 留痕）
    print(f"[warn] topic pipeline block failed: {e}")
    topic_pipeline = ('<div class="map" id="topic-pipeline"><div class="mhead">'
                      '<h3>🔁 专题深读 · 更新机制</h3></div>'
                      '<div class="topic-note">机制数据暂不可用。</div></div>')

html = f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>今天就能动手的机会 · App Store 多市场榜单</title>
<style>{CSS}/*opening-a11y*/table{{border-collapse:collapse;width:100%;table-layout:fixed;font-size:13px}}td,th{{padding:6px 8px;text-align:left;word-break:break-word;overflow-wrap:anywhere}}a:focus-visible,button:focus-visible,[tabindex]:focus-visible{{outline:2px solid #3b5bdb;outline-offset:2px;border-radius:6px}}@media (prefers-reduced-motion: reduce){{*,*::before,*::after{{animation-duration:.01ms!important;transition-duration:.01ms!important}}}}</style></head><body><div class="wrap">
<h1>今天就能动手的机会 · App Store 多市场榜单</h1>
<div class="sub">数据每日由自动化更新 · 覆盖 {n_country} 国（按人口降序）× 免费榜/付费榜/畅销榜 · 按 appID 去重 · 报告默认显示免费榜 · 中英双语</div>

{action_desk}

<div class="hero">
  <div>
    <div class="tlabel">{today_label}</div>
    <div class="tdesc">🎯 <b>行动台只覆盖付费榜</b>：想自己动手筛、看免费榜与畅销榜、或按日期回看历史，用下面这些入口。全站 {n_country} 国 × 免费榜/付费榜/畅销榜每日自动更新，页面按用途分组收在「全站导航」里。</div>
  </div>
  <div class="btns">
    <!-- 🔴 12-04：早期机会提为第一入口（全站唯一按上架 ≤90 天硬门槛筛的页面） -->
    <a class="b0" href="early_opportunity.html" target="_blank">
      <span class="bi">🌱 早期机会 · 刚冒头</span>
      <span class="bs">上架 ≤90 天 · 按早期分排序 · 披露发现延迟</span>
    </a>
    <a class="b1" href="analysis.html" target="_blank">
      <span class="bi">🔍 趋势研判 + 蓝海</span>
      <span class="bs">赛道分级 / 可进入机会 / 行动建议</span>
    </a>
    <a class="b2" href="raw.html" target="_blank">
      <span class="bi">📊 原始榜单数据</span>
      <span class="bs">{n_country} 国 × 全量 Top100 明细（可筛选）</span>
    </a>
    <a class="b3" href="report.html" target="_blank">
      <span class="bi">📋 结论日报</span>
      <span class="bs">免费 / 付费 / 畅销 · 分榜段摘要卡片 →</span>
    </a>
  </div>
</div>

{grouped_nav}

{schedule_axis}

{report_map}

{topic_pipeline}

{today_nav}

{date_picker}

<div class="kgrid">
  <div class="kg"><h4>🆓 免费榜</h4><div class="kpi">
    <div><b>{head.get('free',{}).get('total','—')}</b><span>App 数</span></div>
    <div><b>{head.get('free',{}).get('games','—')}</b><span>游戏</span></div>
    <div><b>{head.get('free',{}).get('non_game','—')}</b><span>非游戏</span></div>
    <div><b style="color:#0c8599">{head.get('free',{}).get('blue_candidates','—')}</b><span>蓝海候选</span></div>
  </div></div>
  <div class="kg"><h4>💰 付费榜</h4><div class="kpi">
    <div><b>{head.get('paid',{}).get('total','—')}</b><span>App 数</span></div>
    <div><b>{head.get('paid',{}).get('games','—')}</b><span>游戏</span></div>
    <div><b>{head.get('paid',{}).get('non_game','—')}</b><span>非游戏</span></div>
    <div><b style="color:#0c8599">{head.get('paid',{}).get('blue_candidates','—')}</b><span>蓝海候选</span></div>
  </div></div>
  <div class="kg"><h4>📈 畅销榜</h4><div class="kpi">
    <div><b>{head.get('grossing',{}).get('total','—')}</b><span>App 数</span></div>
    <div><b>{head.get('grossing',{}).get('games','—')}</b><span>游戏</span></div>
    <div><b>{head.get('grossing',{}).get('non_game','—')}</b><span>非游戏</span></div>
    <div><b style="color:#0c8599">{head.get('grossing',{}).get('blue_candidates','—')}</b><span>蓝海候选</span></div>
  </div></div>
</div>

{build_trends_block()}

{build_rising_stars_block()}

<div class="sec">
  <h3>🗓️ 历史每日报告</h3>
  <table><thead><tr><th>日期</th><th>免费App</th><th>付费App</th><th>畅销App</th><th>游戏(免费)</th><th>非游戏(免费)</th><th>蓝海候选</th><th>操作</th></tr></thead>
  <tbody>{rows}</tbody></table>
</div>

<div class="foot">多市场榜单每日结论 · 由 appstore-tracker 自动化生成（collect → generate_report → generate_analysis → build_index）</div>

<div class="yanpub-icp" style="text-align:center;padding:12px 0 22px;font-size:12px;color:#8a8f99;line-height:1.6"><a href="https://beian.miit.gov.cn/" target="_blank" rel="noopener noreferrer" style="color:inherit;text-decoration:none">京ICP备2026057469号</a></div>
</div>
<script>
(function(){{
  var sel = document.getElementById('dp-sel');
  var a = document.getElementById('dp-analysis');
  var r = document.getElementById('dp-report');
  if (!sel || !a || !r) return;
  function sync(){{
    var d = sel.value;
    if (!d) return;
    a.setAttribute('href', 'analysis_' + d + '.html');
    r.setAttribute('href', 'report_' + d + '.html');
  }}
  sel.addEventListener('change', sync);
  sync();
}})();

/* 周度趋势多周切换：纯前端，不请求后端 */
(function(){{
  var sel = document.getElementById('wk-sel');
  if (!sel) return;
  var panes = Array.prototype.slice.call(document.querySelectorAll('.wk-pane'));
  var prev = document.getElementById('wk-prev');
  var next = document.getElementById('wk-next');
  var total = panes.length;
  function show(i){{
    if (i < 0 || i >= total) return;
    panes.forEach(function(p, k){{ p.hidden = (k !== i); }});
    sel.value = String(i);
    // panes 是「越往后越早」，所以 i=0 时"更早"可用、"更新"不可用
    prev.disabled = (i >= total - 1);
    next.disabled = (i <= 0);
  }}
  sel.addEventListener('change', function(){{ show(parseInt(sel.value, 10) || 0); }});
  prev.addEventListener('click', function(){{ show((parseInt(sel.value, 10) || 0) + 1); }});
  next.addEventListener('click', function(){{ show((parseInt(sel.value, 10) || 0) - 1); }});
  show(0);
}})();
</script>
<script src="app_hover.js?v=20261202a"></script>
</body></html>"""

# 国家名表从 appstore_feed.COUNTRIES 动态注入（不硬编码，避免扩国家时漏更新）
html = html.replace("__CC_JSON__", _cc_map_json())

# 🔴🔴 12-05 写盘前自检：CSS 规则不得落在 </style> 之外。
# 真踩过：行动台 + 分组导航约 60 行 CSS 写在 </style> 之后 → 变裸文本节点 →
# 浏览器不解析 → 卡片全部裸奔（指标竖排/名次徽标掉行），**无任何报错**。
# 判据：最后一个 </style> 之后不应出现以 "." 或 "#" 开头且含 "{" 的规则行。
_last_style = html.rfind("</style>")
_tail = html[_last_style + len("</style>"):] if _last_style >= 0 else html
# 🔴 判据必须排除 JS：`.then(function(r){` 这类行也以 . 开头且含 {。
_JS_MARK = ("function(", "=>", ".then(", ".catch(", "var ", "const ",
            "let ", "return", "if(", "document.", "window.", "JSON.")
_leaked = []
for _ln in _tail.splitlines():
    _st = _ln.lstrip()
    if not _st.startswith((".", "#")) or "{" not in _ln:
        continue
    if any(_m in _ln for _m in _JS_MARK):
        continue          # JS 代码，不是 CSS
    _leaked.append(_ln)
assert _last_style >= 0, "index.html 缺少 </style>"
assert not _leaked, ("CSS 规则落在 </style> 之外（浏览器不会解析）：%r"
                     % _leaked[:5])
# 关键选择器必须在 style 块内（防「拼错了但恰好没泄漏到外面」）
for _sel in (".acards", ".ametrics", ".arank", ".gnav", ".gitem"):
    assert _sel in html[:_last_style], ("选择器 %s 不在 style 块内" % _sel)

open(INDEX, "w", encoding="utf-8").write(html)
print(f"index generated: {INDEX}  (days={len(days)}, headlines={head.get('date','—')})")
