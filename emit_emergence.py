#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""第四阶段：输出最终「新涌现机会」报告（JSON + 站点 HTML）。

🔴 三类信号必须分开呈现，混在一起会误判
─────────────────────────────────────────────────────────────
A. 新品首发：上架 ≤30 天 + 窗口内开始上榜 + 扩散快 → 早期跟随
B. 老品出海：上架 >30 天，但窗口内新增多个国家上榜 → 二次爆发
C. 成熟产品：已在 score_emergence 的规模筛里剔出主表，只作参考

🔴 付费榜独占单列：买断制无留存飞轮，不与免费榜同权。

🔴 P0-3（11-25 审查整改）：产物必须落在站点根目录，不再写 /tmp。
   JSON  = emergence_report.json
   HTML  = emergence.html
   首页报告地图由 build_index.py 提供入口，服务器 cron 日更。

🔴 11-25 用户反馈整改：本页曾是全站唯一「没有详情弹窗、点了不跳七麦」的页面。
   两个根因叠加：
   ① app_card() 用 r["url"]（Apple apps.apple.com 链接），而全站 app_hover.js
      只扫描 a[href*="appid/"] 的七麦链接 → 图标/截图/hover 全部不会注入；
   ② render_html() 根本没引入 app_hover.js。
   另外本页 244 个 App 里有 81 个不在 app_media.json（10 天窗口含已掉榜 App，
   而媒体库只按当日在榜构建）→ app_hover.js 的 showTip() 遇到 !m 会直接 return，
   只补脚本仍有 1/3 卡片不弹。故本页同时注入精简明细 __APP_HOVER_FALLBACK__，
   由 app_hover.js 在无媒体数据时渲染兜底详情卡。

🔴 --from-report：只从 emergence_report.json 重渲染 HTML，不重算任何数据。
   改「长什么样」时用，避免为了刷一个外观把 4 阶段扫描结果回退到旧 scored。

运行：python3 emit_emergence.py --in emergence_scored.json
      python3 emit_emergence.py --from-report          # 仅重渲染外观
"""
from __future__ import annotations

import argparse
import datetime
import html as _html
import json
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import appstore_feed as feed  # noqa: E402
import market_tiers  # noqa: E402
import opportunity_contract as contract  # noqa: E402

BASE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_IN = os.path.join(BASE, "emergence_scored.json")
DEFAULT_OUT = os.path.join(BASE, "emergence_report.json")
DEFAULT_HTML = os.path.join(BASE, "emergence.html")
# 🔴 上架新品阈值唯一出处 = opportunity_contract.NEW_RELEASE_DAYS（30 天）。
#    本页原来自写 NEW_RELEASE_DAYS = 30，与 contract 是两份 → 改一处忘另一处。
NEW_RELEASE_DAYS = contract.NEW_RELEASE_DAYS

# 🔴 改了 app_hover.js 必须四处一起 bump：generate_report.ASSET_VER /
#    generate_raw.py / build_index.py / entry_age_trend.html；本页是第五处引用。
#    一致性由 test_app_media_gap.py V 组 + test_emergence_hover.py E 组锁死。
HOVER_ASSET_VER = "20261202a"


def esc(value):
    return _html.escape(str(value if value is not None else ""), quote=True)


def fmt_num(value, suffix=""):
    if value is None or value == "":
        return "—"
    if isinstance(value, float):
        return f"{value:.2f}{suffix}"
    return f"{value}{suffix}"


def funnel_line(funnel):
    """逐段渲染可核对的漏斗；数字全部来自 score_emergence 的算术自检结果。"""
    f = funnel or {}
    if not f:
        return "漏斗：上游计数未提供（旧版产物）。"

    def n(key):
        return esc(fmt_num(f.get(key)))

    parts = []
    for key, label in (("firstHits", "双口径命中"),
                       ("excludedSubjects", "主体排除"),
                       ("candidates", "候选"),
                       ("passedGate", "过生产门槛"),
                       ("verified", "逐日核验")):
        if f.get(key) is not None:
            parts.append(f"{label} {n(key)}")
    parts.append(f"真扩散 {n('realDiffusion')}")
    parts.append(f"规模筛掉 {n('scaledOut')}")
    if f.get("subjectRejected"):
        parts.append(f"主体再排除 {n('subjectRejected')}")
    parts.append(f"轨迹闸门剔除 {n('trajectoryRejected')}")
    parts.append(f"计分 {n('scored')}")
    return "漏斗：" + " → ".join(parts) + "。"


def chart_names(charts):
    return " / ".join(feed.TYPE_NAME.get(c, c) for c in (charts or [])) or "—"


def country_names(codes, limit=6):
    codes = [c for c in (codes or []) if c]
    if not codes:
        return "—"
    names = [f"{feed.COUNTRY_NAME.get(c, c)}" for c in codes[:limit]]
    more = f" +{len(codes) - limit}" if len(codes) > limit else ""
    return "、".join(names) + more


def market_codes(r: dict) -> set:
    """返回该 App 真实出现过的市场代码集合，用于挑七麦详情店面。

    🔴 不能用 bigHits 单独决定：bigHits 只有 10 个大市场，很多小国 App 会是空集。
       ccRankByChart = {榜型: {国家码: 名次}} 才是完整出现市场。
    """
    ccs = set()
    for per_cc in (r.get("ccRankByChart") or {}).values():
        if isinstance(per_cc, dict):
            ccs.update(str(c) for c in per_cc if c)
    ccs.update(str(c) for c in (r.get("bigHits") or []) if c)
    return ccs


def qimai_cc_priority():
    """七麦店面优先级，三级全部派生自既有唯一来源，不在本页硬编码国家顺序。

    ① feed.QIMAI_PRIMARY（七麦优先店面）→ ② market_tiers.TIERS 分档 T0/T1/T2
    → ③ feed.COUNTRIES 人口降序补齐 T3（32 个小国分档里没有显式列出）。

    🔴 不能直接 feed.pick_country(ccs)：它在 6 个优先市场都不命中时取
       sorted(ccs)[0]（字母序最小国）→ 实测 244 张卡里 41 张落到 bf/af 等
       小国店面，七麦上大概率无数据页。按市场价值排序才是有意义的默认值。
    """
    # 🔴 TIERS 里有 ae/hk 两个历史市场权重不在 63 国采集清单里（T2 遗留）。
    #    它们永远不会出现在 market_codes()，但混进优先级会让「覆盖 63 国」
    #    这条不变式失真，也容易被后来者误读成可采集市场 → 先按清单过滤。
    valid = {row[0] for row in feed.COUNTRIES}
    order, seen = [], set()

    def add(c):
        if c and c in valid and c not in seen:
            seen.add(c)
            order.append(c)

    for c in feed.QIMAI_PRIMARY:
        add(c)
    for tier in sorted(market_tiers.TIERS):
        for c in (market_tiers.TIERS[tier].get("ccs") or {}):
            add(c)
    for c in (row[0] for row in feed.COUNTRIES):
        add(c)
    return order


_QIMAI_CC_PRIORITY = None


def app_url(r: dict):
    """七麦详情链接：appid + 该 App 实际出现过的最有代表性的店面。

    🔴 绝不沿用 r['url'] —— 上游写的是 apps.apple.com/app/id...，
       既不是七麦，也不含 appid/，会让全站 hover 组件完全扫不到这张卡。
    """
    global _QIMAI_CC_PRIORITY
    aid = str(r.get("id") or "").strip()
    if not aid.isdigit():
        return None
    if _QIMAI_CC_PRIORITY is None:
        _QIMAI_CC_PRIORITY = qimai_cc_priority()
    ccs = market_codes(r)
    for c in _QIMAI_CC_PRIORITY:
        if c in ccs:
            return feed.qimai_url(aid, c)
    return feed.qimai_url(aid, "us")


def fallback_payload(out: dict) -> dict:
    """精简明细：给 app_media.json 里查不到的 App 做 hover 兜底详情卡。

    只留用户能读懂的 9 个字段，244 个 App ≈ 40KB，不复制整份 2.6MB 报告。
    键 = appid 字符串，与 app_hover.js 的 MEDIA[appId] 同构。
    """
    rows = list(out.get("byLine", {}).get("game") or [])
    rows += list(out.get("byLine", {}).get("nongame") or [])
    rows += list(out.get("paidOnly") or [])
    fb = {}
    for r in rows:
        aid = str(r.get("id") or "").strip()
        if not aid or aid in fb:
            continue
        v = r.get("verify") or {}
        fb[aid] = {
            "name": r.get("name") or "未命名",
            "developer": r.get("developer") or "—",
            "category": r.get("category") or "—",
            "signal": r.get("signalType") or "—",
            "line": "游戏" if r.get("isGame") else "非游戏",
            "charts": chart_names(r.get("charts")),
            "liveNcc": v.get("liveNcc", r.get("liveNcc", 0)),
            "postAdded": v.get("postExpansionAddedCcs", 0),
            "wLive": r.get("wLive"),
            "bigHits": country_names(r.get("bigHits")),
            "qimai": app_url(r),
        }
    return fb


def fallback_script(out: dict) -> str:
    """把兜底明细内联进 HTML。

    🔴 内联 JSON 必须转义 '<'，否则 App 名里出现 </script> 会提前闭合脚本标签
       （P3 测试的注入样本正是这个名字）。
    """
    raw = (json.dumps(fallback_payload(out), ensure_ascii=False,
                      separators=(",", ":"))
           .replace("<", "\\u003c").replace(">", "\\u003e")
           .replace("&", "\\u0026"))
    return ('<script id="__emergenceFallback" type="application/json">'
            + raw + '</script>')


def classify_signal(r: dict) -> str:
    rd = r.get("releaseDays")
    if isinstance(rd, int) and 0 <= rd <= NEW_RELEASE_DAYS:
        return "A_新品首发"
    if isinstance(rd, int) and rd < 0:
        return "A_新品首发"
    return "B_老品出海"


# 🔴🔴 R6（11-26 整改）：观察名单层
#   边缘样本 = liveNcc < MIN_LIVE_NCC 但已命中大市场。
#   它们被生产门槛（当日在榜 ≥3 国）挡在主池外，但「能进美国榜/日本榜」
#   本身是强信号——只是覆盖还太窄。以前直接丢弃，现在单独成层。
#   🔴 边界（三条，违反任意一条都会污染主池统计）：
#     ① 不进打分、不进漏斗、不进 byLine/signalTypes/paidOnly；
#     ② 每个 liveNcc 必须 < MIN_LIVE_NCC（否则就是主池样本，不是观察）；
#     ③ 也用净新增口径（R1）：postExpansionAddedCcs 字段同名透传，但观察层
#        只要求 >0（「有扩散迹象」），不要求 ≥3。
#   🔴 上限 WATCHLIST_MAX=30：观察名单是人工复核入口，不是第二个主池。
#      数值唯一出处 = opportunity_contract.WATCHLIST_MAX，本文件只转引。
WATCHLIST_MAX = contract.WATCHLIST_MAX


def build_watchlist(rows):
    """从边缘样本里捞观察名单。rows = 已被主池门槛拒绝的候选（含 verify）。"""
    out = []
    for r in rows or []:
        live = r.get("liveNcc")
        v = r.get("verify") or {}
        if isinstance(live, bool) or not isinstance(live, int):
            live = v.get("liveNcc") or 0
        if live >= contract.MIN_LIVE_NCC:
            continue
        if not r.get("bigHits"):
            continue
        v_post = v.get("postExpansionAddedCcs")
        if not isinstance(v_post, int) or v_post <= 0:
            continue
        out.append(r)
    out.sort(key=lambda r: (-(r.get("liveNcc") or 0), (r.get("wLive") or 999)))
    return out[:WATCHLIST_MAX]


def watchlist_card(r):
    """观察名单紧凑卡：只展示「为什么值得看」的 4 个字段，不复用主池卡的 5 项指标。"""
    v = r.get("verify") or {}
    name = esc(r.get("name") or "未命名")
    dev = esc(r.get("developer") or "—")
    url = app_url(r) or ""
    charts = set(r.get("charts") or [])
    badges = ['<span class="badge">观察</span>']
    if charts == {"paid"}:
        badges.append('<span class="badge warn">付费榜独占</span>')
    return f"""<article class="card watch">
  <div class="chead">
    <a class="cname" href="{esc(url)}" target="_blank" rel="noopener">{name}</a>
  </div>
  <div class="badges">{''.join(badges)}</div>
  <div class="dev">{dev} · {esc(r.get('category') or '—')}</div>
  <div class="metrics">
    <span>当日在榜 <b>{esc(v.get('liveNcc', r.get('liveNcc', 0)))}</b> 国</span>
    <span>扩容后净新增 <b>{esc(v.get('postExpansionAddedCcs', 0))}</b> 国</span>
    <span>等效名次 <b>#{esc(fmt_num(r.get('wLive')))}</b></span>
    <span>上架 <b>{esc(r.get('releaseDays') if r.get('releaseDays') is not None else '—')}</b> 天</span>
  </div>
  <div class="foot">
    <span>大市场命中：{esc(country_names(r.get('bigHits')))}</span>
    <span>榜型：{esc(chart_names(r.get('charts')))}</span>
  </div>
</article>"""


def watchlist_section(watch):
    """观察名单区块（默认折叠，避免与主池抢视觉焦点）。"""
    watch = watch or []
    if not watch:
        return ('<section class="watchlist"><h2>观察名单 <small>0</small></h2>'
                '<p class="empty">本窗口无边缘样本（liveNcc&lt;3 但命中大市场）。</p></section>')
    cards = "".join(watchlist_card(r) for r in watch)
    return f"""<section class="watchlist">
<h2>观察名单 <small>{len(watch)}</small></h2>
<p class="note">当日在榜 &lt;{contract.MIN_LIVE_NCC} 国、未过主池门槛，但已命中大市场（T0/T1）且扩容后有净新增。
单独成层：不计入漏斗、不参与打分、不进新品/老品分栏。是「待确认」而不是「已确认」。</p>
<details class="watchdetails">
  <summary>展开 {len(watch)} 个边缘样本</summary>
  <div class="grid">{cards}</div>
</details>
</section>"""


def score_pills(s):
    s = s or {}
    items = [
        ("扩散", s.get("speed", 0)),
        ("覆盖", s.get("reach", 0)),
        ("名次", s.get("rank", 0)),
        ("大市场", s.get("big", 0)),
        ("轨迹", s.get("trajectory", 0)),
        ("新品", s.get("bonus", 0)),
        ("付费独占", s.get("penalty", 0)),
    ]
    return "".join(
        f'<span class="pill">{esc(k)} <b>{esc(v)}</b></span>' for k, v in items
    )


def trajectory_block(tr):
    tr = tr or {}
    if not tr:
        return '<div class="traj muted">轨迹数据缺失</div>'
    flags = []
    if tr.get("coverBeforeRank"):
        flags.append("先铺量再提排名")
    if tr.get("reentryDetected"):
        flags.append("断档重回")
    if not flags:
        flags.append(tr.get("shape") or "平稳")
    return (
        '<div class="traj">'
        f'<span class="shape">{esc(" · ".join(flags))}</span>'
        f'<span>名次 {esc(fmt_num(tr.get("firstWRank")))} → '
        f'{esc(fmt_num(tr.get("lastWRank")))}</span>'
        f'<span>爬升 {esc(fmt_num(tr.get("rankRiseSpeed")))} 位/天</span>'
        f'<span>覆盖 {esc(tr.get("firstNcc", 0))} → {esc(tr.get("lastNcc", 0))} 国</span>'
        '</div>'
    )


def app_card(r):
    v = r.get("verify") or {}
    tr = v.get("trajectory") or {}
    s = r.get("score") or {}
    aid = esc(r.get("id"))
    name = esc(r.get("name") or "未命名")
    dev = esc(r.get("developer") or "—")
    # 🔴 强制七麦：详见 app_url() 注释。r['url'] 是 Apple 链接，必须忽略。
    url = app_url(r) or ""
    charts = set(r.get("charts") or [])
    paid_only = charts == {"paid"}
    badges = [
        '<span class="badge">游戏</span>' if r.get("isGame") else '<span class="badge">非游戏</span>',
        f'<span class="badge">{esc(r.get("signalType") or "")}</span>',
    ]
    if paid_only:
        badges.append('<span class="badge warn">付费榜独占</span>')
    if tr.get("reentryDetected"):
        badges.append('<span class="badge">断档重回</span>')
    return f"""<article class="card">
  <div class="chead">
    <a class="cname" href="{esc(url)}" target="_blank" rel="noopener">{name}</a>
    <div class="score">{esc(s.get('total', 0))}<small>分</small></div>
  </div>
  <div class="badges">{''.join(badges)}</div>
  <div class="dev">{dev} · {esc(r.get('category') or '—')}</div>
  {trajectory_block(tr)}
  <div class="metrics">
    <span>当日在榜 <b>{esc(v.get('liveNcc', 0))}</b> 国</span>
    <span>扩容后新增 <b>{esc(v.get('postExpansionAddedCcs', 0))}</b> 国</span>
    <span>等效名次 <b>#{esc(fmt_num(r.get('wLive')))}</b></span>
    <span>在榜 <b>{esc(r.get('chartDays', 0))}</b> 天</span>
    <span>上架 <b>{esc(r.get('releaseDays') if r.get('releaseDays') is not None else '—')}</b> 天</span>
  </div>
  <div class="pills">{score_pills(s)}</div>
  <div class="foot">
    <span>榜型：{esc(chart_names(r.get('charts')))}</span>
    <span>大市场：{esc(country_names(r.get('bigHits')))}</span>
  </div>
</article>"""


def section(title, rows, limit=25, note=""):
    rows = rows or []
    shown = rows[:limit]
    note_html = f'<p class="note">{esc(note)}</p>' if note else ""
    if not shown:
        return f'<section><h2>{esc(title)} <small>0</small></h2>{note_html}<p class="empty">本窗口暂无候选。</p></section>'
    cards = "".join(app_card(r) for r in shown)
    more = (f'<p class="more">仅展示前 {len(shown)} / {len(rows)} 个，完整名单见 emergence_report.json。</p>'
            if len(rows) > len(shown) else "")
    return f'<section><h2>{esc(title)} <small>{len(rows)}</small></h2>{note_html}<div class="grid">{cards}</div>{more}</section>'


def _line_block(title, rows, limit, note):
    """tab 内的单线区块（游戏线 / 非游戏线），复用 section()。"""
    return section(title, rows, limit=limit, note=note)


def render_tabs(by, sig, top):
    """R3：新品/老品两栏，默认新品。每栏内再分游戏线/非游戏线，各自按分降序。

    🔴 为什么是 tab 而不是两个平级 section：
      244 个候选里新品只占 12 个（4.9%），平级排布时新品被 232 个老品淹没，
      用户翻三屏都看不到。tab 让「新品首发」成为默认视图 = 第一眼就是目标。
    🔴 打分公式不改（回测已定案权重不动），只改展示分组——这是展示层改造。
    🔴 每个 tab 内两个 line 分组，而不是 4 个 tab：游戏/非游戏是「线」不是「信号」，
      新品/老品才是用户要做的决策（跟新品 vs 看老品出海）。
    """
    groups = {
        "game_new": [r for r in (by.get("game") or []) if r.get("signalType") == "A_新品首发"],
        "game_old": [r for r in (by.get("game") or []) if r.get("signalType") == "B_老品出海"],
        "nongame_new": [r for r in (by.get("nongame") or []) if r.get("signalType") == "A_新品首发"],
        "nongame_old": [r for r in (by.get("nongame") or []) if r.get("signalType") == "B_老品出海"],
    }
    for k in groups:
        groups[k].sort(key=lambda x: -((x.get("score") or {}).get("total") or 0))
    n_new = len(groups["game_new"]) + len(groups["nongame_new"])
    n_old = len(groups["game_old"]) + len(groups["nongame_old"])
    return f"""<div class="tabs" role="tablist">
  <button class="tab active" data-tab="new" role="tab" aria-selected="true">🆕 新品首发（≤{NEW_RELEASE_DAYS} 天）<small>{n_new}</small></button>
  <button class="tab" data-tab="old" role="tab" aria-selected="false">🚢 老品出海<small>{n_old}</small></button>
</div>
<div class="panel active" id="panel-new" role="tabpanel">
  <p class="note">上架 ≤{NEW_RELEASE_DAYS} 天且窗口内开始上榜、扩散快 → 窗口期还开着，适合早期跟随。默认视图。</p>
  {_line_block('游戏线 · 新品首发', groups['game_new'], top, '上架 ≤30 天的新游戏。')}
  {_line_block('非游戏线 · 新品首发', groups['nongame_new'], top, '非游戏新品，优先看付费榜独占之外的可持续形态。')}
</div>
<div class="panel" id="panel-old" role="tabpanel">
  <p class="note">上架 &gt;{NEW_RELEASE_DAYS} 天，但最近新增多个国家上榜 → 验证的是市场而非新品尝鲜。老品出海的机会在于「已被验证的产品进入新市场」，不在于产品本身的新鲜度。</p>
  {_line_block('游戏线 · 老品出海', groups['game_old'], top, '上架 >30 天的游戏在新市场二次爆发。')}
  {_line_block('非游戏线 · 老品出海', groups['nongame_old'], top, '老工具/老内容产品在新市场二次爆发。')}
</div>"""


def render_html(out, top=25):
    """纯函数：从最终报告 dict 生成站点 HTML。所有动态文本必须 esc()。"""
    window = out.get("window") or ["—", "—"]
    exp = out.get("expansionDays") or []
    cw = out.get("chartWeight") or market_tiers.CHART_WEIGHT
    tf = out.get("trajectoryFilter") or {}
    funnel = out.get("funnel") or {}
    by = out.get("byLine") or {}
    sig = out.get("signalTypes") or {}
    game = by.get("game") or []
    nongame = by.get("nongame") or []
    watch = out.get("watchlist") or []
    generated = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    cw_txt = " / ".join(f"{k} {v}" for k, v in cw.items())
    cats = list((out.get("gameCategories") or {}).items())[:8]
    cats_html = "".join(
        f'<li><span>{esc(k)}</span><b>{esc(v)}</b></li>' for k, v in cats
    ) or '<li><span>—</span><b>0</b></li>'
    fb_html = fallback_script(out)
    return f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>新涌现机会 · App Store 多市场榜单</title>
<style>
:root{{--bg:#f6f7fb;--surface:#fff;--ink:#1f2733;--muted:#667085;--line:#e6e9f0;--accent:#3654c8;--warn:#b45309}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:14px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif}}
a{{color:inherit;text-decoration:none}}.wrap{{max-width:1280px;margin:0 auto;padding:28px 22px 60px}}
header{{background:var(--surface);border:1px solid var(--line);border-radius:14px;padding:24px 26px;margin-bottom:18px}}
h1{{margin:0 0 6px;font-size:26px;letter-spacing:.2px}}.sub{{color:var(--muted);font-size:13px}}
.tomap{{float:right;color:var(--accent);font-size:13px;margin-top:-30px}}
.kpis{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin-top:18px}}
.kpi{{background:#fafbff;border:1px solid var(--line);border-radius:10px;padding:10px 12px}}.kpi b{{display:block;font-size:20px}}.kpi span{{color:var(--muted);font-size:12px}}
.method{{background:#fffdf7;border:1px solid #f0e2bd;border-radius:12px;padding:14px 18px;margin-bottom:20px;color:#5b4a2b;font-size:13px}}
.method code{{background:#f5ecd4;padding:1px 5px;border-radius:4px}}
section{{margin:26px 0}}h2{{font-size:18px;margin:0 0 10px}}h2 small{{color:var(--muted);font-size:12px;margin-left:6px}}
.note{{color:var(--muted);font-size:12px;margin:0 0 12px}}.empty{{color:var(--muted);background:var(--surface);border:1px dashed var(--line);padding:18px;border-radius:10px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(310px,1fr));gap:12px}}
.card{{background:var(--surface);border:1px solid var(--line);border-radius:12px;padding:14px 15px;display:flex;flex-direction:column;gap:9px}}
.chead{{display:flex;justify-content:space-between;gap:10px;align-items:flex-start}}.cname{{font-weight:650;font-size:15px;line-height:1.35;word-break:break-word}}.cname:hover{{color:var(--accent)}}
.score{{font-size:22px;font-weight:700;color:var(--accent);white-space:nowrap}}.score small{{font-size:11px;color:var(--muted);margin-left:2px}}
.badges{{display:flex;gap:5px;flex-wrap:wrap}}.badge{{font-size:11px;border:1px solid var(--line);background:#f8f9fc;border-radius:999px;padding:1px 7px;color:var(--muted)}}.badge.warn{{background:#fff7ed;border-color:#fed7aa;color:var(--warn)}}
.dev{{color:var(--muted);font-size:12px;word-break:break-word}}
.traj{{background:#f4f7ff;border-radius:8px;padding:8px 10px;display:flex;flex-wrap:wrap;gap:4px 12px;font-size:12px;color:#3b4a72}}.traj .shape{{font-weight:650;color:var(--accent)}}.traj.muted{{color:var(--muted);background:#f8f9fc}}
.metrics{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:3px 10px;font-size:12px;color:var(--muted)}}.metrics b{{color:var(--ink)}}
.pills{{display:flex;gap:4px;flex-wrap:wrap}}.pill{{font-size:11px;background:#f1f3f8;border-radius:5px;padding:2px 6px;color:var(--muted)}}.pill b{{color:var(--ink)}}
.foot{{border-top:1px dashed var(--line);padding-top:8px;color:var(--muted);font-size:11px;display:flex;flex-direction:column;gap:2px;word-break:break-word}}
.more{{color:var(--muted);font-size:12px}}.cats{{list-style:none;padding:0;margin:0;display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:6px 18px}}.cats li{{display:flex;justify-content:space-between;background:var(--surface);border:1px solid var(--line);border-radius:8px;padding:7px 10px}}
.tabs{{display:flex;gap:8px;margin:22px 0 0;border-bottom:2px solid var(--line)}}
.tab{{appearance:none;border:0;background:transparent;color:var(--muted);font:inherit;font-weight:600;font-size:14px;padding:10px 14px;cursor:pointer;border-bottom:2px solid transparent;margin-bottom:-2px}}
.tab small{{margin-left:6px;background:#f1f3f8;border-radius:999px;padding:0 7px;font-size:11px;font-weight:500}}
.tab.active{{color:var(--accent);border-bottom-color:var(--accent)}}.tab.active small{{background:#e8ecfb;color:var(--accent)}}
.panel{{display:none}}.panel.active{{display:block}}
.watchlist{{margin-top:34px}}.watchdetails summary{{cursor:pointer;color:var(--muted);font-size:13px;padding:8px 0;user-select:none}}
.watchdetails summary:hover{{color:var(--accent)}}.watchdetails[open] summary{{margin-bottom:12px}}
.card.watch{{background:#fcfcfd;border-style:dashed}}.card.watch .metrics{{grid-template-columns:repeat(2,minmax(0,1fr))}}
footer{{color:var(--muted);font-size:12px;margin-top:30px;border-top:1px solid var(--line);padding-top:14px}}
@media(max-width:640px){{.wrap{{padding:16px 12px 40px}}.tomap{{float:none;display:block;margin:8px 0 0}}.metrics{{grid-template-columns:1fr}}}}
</style></head><body><div class="wrap">
<header>
  <a class="tomap" href="index.html">返回首页 / 报告地图</a>
  <h1>新涌现机会</h1>
  <div class="sub">数据日 {esc(out.get('dataDate'))} · 窗口 {esc(window[0])} ~ {esc(window[-1])} · 采集扩容日已剔除：{esc(', '.join(exp) or '无')}</div>
  <div class="kpis">
    <div class="kpi"><b>{esc(out.get('total', 0))}</b><span>计分候选</span></div>
    <div class="kpi"><b>{esc(len(game))}</b><span>游戏</span></div>
    <div class="kpi"><b>{esc(len(nongame))}</b><span>非游戏</span></div>
    <div class="kpi"><b>{esc(len(sig.get('A_新品首发') or []))}</b><span>新品首发</span></div>
    <div class="kpi"><b>{esc(len(sig.get('B_老品出海') or []))}</b><span>老品出海</span></div>
    <div class="kpi"><b>{esc(len(out.get('paidOnly') or []))}</b><span>付费榜独占</span></div>
  </div>
</header>
<div class="method">
  <b>口径</b>：双口径首现（全球首次 + 新市场首登）→ 剔除扩容日 → 逐日差分确认真扩散 →
  规模筛排除不可复制主体 → 轨迹闸门（稳定窗口观测 ≥{esc(tf.get('MIN_STABLE_OBS', 2))} 天、
  覆盖扩张但名次回落 ≥{esc(abs(tf.get('RANK_COLLAPSE', -10)))} 位则剔除）→ 机会分排序。
  榜单权重 <code>{esc(cw_txt)}</code>；轨迹最高加 {esc(tf.get('MAX_SCORE', 15))} 分。
  {funnel_line(funnel)}
</div>
{render_tabs(by, sig, top)}
{watchlist_section(watch)}
{section('付费榜独占', out.get('paidOnly') or [], limit=15, note='买断制无留存飞轮，单独看，不与免费榜同权。')}
<section><h2>游戏品类分布 <small>前 8</small></h2><ul class="cats">{cats_html}</ul></section>
<footer>生成器：emit_emergence.py · 数据同源 REST /api/raw · 本页由服务器 cron 日更，生成时间 {esc(generated)}</footer>
</div>
{fb_html}
<script>
(function(){{
  // 🔴 R3 tab 切换：事件委托到 .tabs（不重建的父节点），不在每个按钮上绑 onclick。
  //    按 MEMORY 铁律「事件委托到不重建的父节点」——避免任何后续 renderGrid 重写 innerHTML 丢事件。
  var box = document.querySelector('.tabs');
  if (!box) return;
  box.addEventListener('click', function(ev){{
    var btn = ev.target.closest('.tab');
    if (!btn) return;
    var key = btn.getAttribute('data-tab');
    box.querySelectorAll('.tab').forEach(function(t){{ t.classList.toggle('active', t === btn); }});
    document.querySelectorAll('.panel').forEach(function(p){{
      p.classList.toggle('active', p.id === 'panel-' + key);
    }});
  }});
}})();
</script>
<script src="app_hover.js?v={HOVER_ASSET_VER}"></script>
</body></html>"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", default=DEFAULT_IN)
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--html", dest="html_out", default=DEFAULT_HTML)
    ap.add_argument("--top", type=int, default=25)
    ap.add_argument("--from-report", action="store_true",
                    help="只从 --out 的最终报告重渲染 HTML，不重算任何数据")
    args = ap.parse_args()

    # 🔴 改外观时绝不重跑 4 阶段扫描：线上 emergence_scored.json 与 report 可能
    #    不同步，用旧 scored 重算会把已发布的报告内容悄悄回退。此分支只读 report。
    if args.from_report:
        with open(args.out, encoding="utf-8") as f:
            out = json.load(f)
        html_text = render_html(out, args.top)
        with open(args.html_out, "w", encoding="utf-8") as f:
            f.write(html_text)
        print(f"[from-report] 仅重渲染 {args.html_out}（{len(html_text)} 字符）")
        print(f"[from-report] 未改动 {args.out}，数据日 {out.get('dataDate')}")
        return

    src = json.load(open(args.inp, encoding="utf-8"))
    rows = src["rows"]

    groups = {}
    for r in rows:
        sig = classify_signal(r)
        r["signalType"] = sig
        for line in ("game" if r["isGame"] else "nongame", "all"):
            groups.setdefault(f"{line}|{sig}", []).append(r)
    for k in groups:
        groups[k].sort(key=lambda x: -x["score"]["total"])

    paid_only = [r for r in rows if set(r.get("charts") or []) == {"paid"}]
    paid_only.sort(key=lambda x: -x["score"]["total"])

    # 🔴 R6：观察名单。数据源 = verify 的 watchPool（已排除主池门槛）。
    #    build_watchlist 再做一次防御性过滤：liveNcc < MIN_LIVE_NCC + 大市场命中 + 净新增>0，
    #    并 cap 到 WATCHLIST_MAX。🔴 绝不从 rows 里捞——rows 是已计分主池，
    #    若从 rows 捞会让观察样本进打分/漏斗，违反「不进打分」边界。
    watch_src = src.get("watchPool") or []
    watchlist = build_watchlist(watch_src)
    watch_ids = {str(r.get("id")) for r in watchlist}
    row_ids = {str(r.get("id")) for r in rows}
    if watch_ids & row_ids:
        raise contract.ContractViolation(
            f"观察名单与主池重叠 {len(watch_ids & row_ids)} 条：{sorted(watch_ids & row_ids)[:5]}。"
            "观察层必须与主池互斥。")

    cats = Counter(r.get("category") or "—" for r in rows)
    game_cats = Counter(r.get("category") or "—" for r in rows if r["isGame"])
    nongame_cats = Counter(r.get("category") or "—" for r in rows if not r["isGame"])

    out = {
        "dataDate": src.get("dataDate"),
        "window": src.get("window"),
        "expansionDays": src.get("expansionDays") or [],
        "chartWeight": market_tiers.CHART_WEIGHT,
        "scaleFilter": src.get("scaleFilter"),
        "trajectoryFilter": src.get("trajectoryFilter"),
        # 🔴 漏斗由 score_emergence.py 逐段透传并做算术自检；
        #    这里不再从下游 total 反推「扫描数」（会得出 scanned == scored 的假漏斗）。
        "scanSummary": src.get("scanSummary") or {},
        "verifySummary": src.get("verifySummary") or {},
        "funnel": src.get("funnel") or {},
        "total": len(rows),
        "scaledOut": src.get("scaledOut"),
        "trajectoryRejected": src.get("trajectoryRejected") or [],
        "signalTypes": {
            "A_新品首发": [r for r in rows if r["signalType"] == "A_新品首发"],
            "B_老品出海": [r for r in rows if r["signalType"] == "B_老品出海"],
        },
        "byLine": {
            "game": [r for r in rows if r["isGame"]],
            "nongame": [r for r in rows if not r["isGame"]],
        },
        "paidOnly": paid_only,
        # 🔴 R6：观察名单独立数组（≤30 条）。不进 byLine/signalTypes/paidOnly，
        #    不参与 total 计数，契约断言单独校验。
        "watchlist": watchlist,
        "categories": dict(cats.most_common()),
        "gameCategories": dict(game_cats.most_common()),
        "nongameCategories": dict(nongame_cats.most_common()),
    }
    # 🔴 P1-2：写盘前跑口径一致性断言。数字对不上必须让整个 emit 失败，
    #    绝不能把不自洽的页面/JSON 推到线上再靠人工发现。
    contract.assert_emergence_report(out, where=os.path.basename(args.out))
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)

    # 🔴 P0-3：HTML 是站点根目录的一等产物，不包 try/except（失败必须抛出来）。
    html_text = render_html(out, args.top)
    with open(args.html_out, "w", encoding="utf-8") as f:
        f.write(html_text)

    print(f"数据日 {src.get('dataDate')}｜窗口 {src.get('window')}")
    print(f"计分候选 {len(rows)}（游戏 {len(out['byLine']['game'])}｜非游戏 {len(out['byLine']['nongame'])}）")
    print(f"信号分型：A_新品首发 {len(out['signalTypes']['A_新品首发'])}｜"
          f"B_老品出海 {len(out['signalTypes']['B_老品出海'])}")
    print(f"付费榜独占 {len(paid_only)}｜规模筛掉 {len(src.get('scaledOut') or [])}｜"
          f"轨迹闸门剔除 {len(src.get('trajectoryRejected') or [])}\n")

    def show(title, arr, n=20):
        print(f"== {title}（{len(arr)}）")
        hdr = f"{'分':>3s} {'轨迹':>4s} {'App':34s} {'开发者':22s} {'当日国':>5s} {'后扩+':>5s} {'等效名次':>7s} {'榜型':14s} {'大市场':10s}"
        print(hdr)
        print("-" * len(hdr))
        for r in arr[:n]:
            v = r["verify"]
            s = r["score"]
            print(f"{s['total']:3d} {s.get('trajectory', 0):4d} {(r['name'] or '')[:32]:34s} "
                  f"{(r['developer'] or '')[:20]:22s} {v['liveNcc']:5d} "
                  f"{v.get('postExpansionAddedCcs', 0):5d} {r.get('wLive') or 0:7.1f} "
                  f"{','.join(r.get('charts') or [])[:12]:14s} "
                  f"{','.join(r.get('bigHits') or [])[:8]:10s}")
        print()

    show("【游戏线】A_新品首发", groups.get("game|A_新品首发", []))
    show("【游戏线】B_老品出海", groups.get("game|B_老品出海", []))
    show("【非游戏线】A_新品首发", groups.get("nongame|A_新品首发", []))
    show("【非游戏线】B_老品出海", groups.get("nongame|B_老品出海", []))
    show("【付费榜独占】单独看（无留存飞轮）", paid_only, 15)

    print("== 品类分布（游戏）")
    for k, v in list(out["gameCategories"].items())[:8]:
        print(f"   {k:22s} {v}")
    print("== 品类分布（非游戏）")
    for k, v in list(out["nongameCategories"].items())[:10]:
        print(f"   {k:22s} {v}")
    print(f"\n→ {args.out}")
    print(f"→ {args.html_out}")


if __name__ == "__main__":
    main()
