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

运行：python3 emit_emergence.py --in emergence_scored.json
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
NEW_RELEASE_DAYS = 30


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


def classify_signal(r: dict) -> str:
    rd = r.get("releaseDays")
    if isinstance(rd, int) and 0 <= rd <= NEW_RELEASE_DAYS:
        return "A_新品首发"
    if isinstance(rd, int) and rd < 0:
        return "A_新品首发"
    return "B_老品出海"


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
    url = r.get("url") or f"https://apps.apple.com/app/id{aid}"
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


def render_html(out):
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
    groups = {
        "game_new": [r for r in game if r.get("signalType") == "A_新品首发"],
        "game_old": [r for r in game if r.get("signalType") == "B_老品出海"],
        "nongame_new": [r for r in nongame if r.get("signalType") == "A_新品首发"],
        "nongame_old": [r for r in nongame if r.get("signalType") == "B_老品出海"],
    }
    generated = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    cw_txt = " / ".join(f"{k} {v}" for k, v in cw.items())
    cats = list((out.get("gameCategories") or {}).items())[:8]
    cats_html = "".join(
        f'<li><span>{esc(k)}</span><b>{esc(v)}</b></li>' for k, v in cats
    ) or '<li><span>—</span><b>0</b></li>'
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
{section('游戏线 · 新品首发', groups['game_new'], note='上架 ≤30 天，窗口期还开着，适合早期跟随。')}
{section('游戏线 · 老品出海', groups['game_old'], note='上架 >30 天，但最近新增多个国家上榜，验证的是市场而非新品尝鲜。')}
{section('非游戏线 · 新品首发', groups['nongame_new'], note='非游戏新品，优先看付费榜独占之外的可持续形态。')}
{section('非游戏线 · 老品出海', groups['nongame_old'], note='老工具/老内容产品在新市场二次爆发。')}
{section('付费榜独占', out.get('paidOnly') or [], limit=15, note='买断制无留存飞轮，单独看，不与免费榜同权。')}
<section><h2>游戏品类分布 <small>前 8</small></h2><ul class="cats">{cats_html}</ul></section>
<footer>生成器：emit_emergence.py · 数据同源 REST /api/raw · 本页由服务器 cron 日更，生成时间 {esc(generated)}</footer>
</div></body></html>"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", default=DEFAULT_IN)
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--html", dest="html_out", default=DEFAULT_HTML)
    ap.add_argument("--top", type=int, default=25)
    args = ap.parse_args()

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
    html_text = render_html(out)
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
