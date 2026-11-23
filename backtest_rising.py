#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
回测 rising-stars 算法在历史数据上的表现
=========================================
对每个历史快照日 D（从 8-27 到 9-22），生成"D 当天的初期机会候选"，
并产出单文件 HTML 报告（按日期倒序，每个候选带链接到 qimai 详情页）。

可复用：换目标日期范围、加新算法、调排序，只改 main() 即可。
⚠️ **本脚本已被 backtest_opportunity.py 取代（批次F）**

本脚本测的是**算法输出量**（每天发现多少候选），不是**算法准确度**。
一个恒定返回"每天 3 款"的随机算法也能在这里拿到满分 KPI，
所以它无法回答"这个算法挑出来的机会，后来真的起来了吗"。

批次F 的 backtest_opportunity.py 补上了真实 outcome 回测：
D 日出候选 → D+7 / D+14 核对真实名次与覆盖国家数 →
存活率 / 升段率 / 跨市扩散率 / 假阳性率。

保留本脚本的唯一价值：作为**候选清单浏览器**（按日期倒序列出每天的候选，
带 qimai 详情页链接），用于人工抽查。**不要用它的数字做决策。**

零第三方依赖。
"""
import os
import sys
import datetime
import json
import html as _html_mod

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import generate_raw as rawmod
import api_server as srv
import watch_support


def _iter_history_dates(earliest="2026-08-27", latest=None):
    """扫描可用快照日期（YYYY-MM-DD），按今天到最早排序。"""
    if latest is None:
        latest = datetime.date.today().isoformat()
    # 用 rawmod 内部可用的方式：列 snapshot 文件名提取日期
    import glob, re
    dates = set()
    for f in glob.glob(os.path.join(BASE, "data", "snapshot_*.json")):
        m = re.search(r"(\d{8})", os.path.basename(f))
        if m:
            d = m.group(1)
            dates.add(f"{d[:4]}-{d[4:6]}-{d[6:8]}")
    out = sorted([d for d in dates if earliest <= d <= latest], reverse=True)
    return out


def _safe_build(date_str):
    """生成某日聚合；返回 (apps, real_date, n_seg)。失败返回空。"""
    try:
        return rawmod.build_apps(date_str)
    except Exception as e:
        print(f"  [skip] {date_str}: {e}")
        return ([], date_str, 0)


def _rising_for_date(target_date, lookback_days=7):
    """对 target_date 跑一次 _build_rising_stars。

    🔴 批次F：改为**显式传 today_date**，不再往 api_server.CACHE 里
    临时写一个键来"骗"算法推断今天是哪天。

    旧写法（临时写 CACHE）的三个问题：
      1. CACHE 是 Web 服务进程内的**全局状态**，CLI 跑一次污染一次；
         万一算法在中途抛异常，finally 虽 pop 了，但中途读到的
         其他 CACHE 键（真实服务留下的）会让 today_date 取到**随机日期**。
      2. 批次D 给 _build_rising_stars 加了显式 today_date 参数后，
         这条注入路径已经多余 —— 继续留着等于给自己留一个
         「静默用错日期」的后门（批次D 的 P0-3 就是这么发生的：
         33 天回填的每张日报里的"初期机会"块全都显示最新日数据）。
      3. 它把"日期语义"这个**正确性关键项**藏在一个副作用里，
         读代码的人完全看不出来算法跑的是哪一天。
    """
    apps_today, real_date, _n_seg = _safe_build(target_date)
    if not apps_today:
        return []
    return srv._build_rising_stars(apps_today, lookback_days=lookback_days,
                                   limit=30, today_date=real_date or target_date)


def render_html(daily_results):
    """daily_results: list[(date_str, [rising_apps])] 按日期倒序。"""
    today = datetime.date.today().strftime("%Y-%m-%d")
    total_dates = len(daily_results)
    total_unique = len({a["id"] for _, apps in daily_results for a in apps})

    # CSS
    css = """
    * { box-sizing: border-box; }
    body { font-family: -apple-system, "PingFang SC", "Microsoft YaHei", sans-serif;
           margin: 0; background: #f5f6f8; color: #1f2329; line-height: 1.55; }
    .wrap { max-width: 1180px; margin: 0 auto; padding: 24px 18px 60px; }
    h1 { font-size: 22px; margin: 0 0 4px; }
    .sub { color: #8a8f99; font-size: 12px; margin: 0 0 18px; }
    .kpi { display: flex; gap: 24px; flex-wrap: wrap; background: #fff;
           border: 1px solid #e6e9ef; border-radius: 12px; padding: 12px 18px; margin-bottom: 18px; }
    .kpi > div { display: flex; flex-direction: column; }
    .kpi b { font-size: 22px; color: #1f2329; }
    .kpi span { font-size: 12px; color: #8a8f99; }
    .day-block { background: #fff; border: 1px solid #e6e9ef; border-radius: 12px;
                 padding: 14px 18px; margin-bottom: 16px; box-shadow: 0 1px 3px rgba(0,0,0,.04); }
    .day-block h2 { font-size: 16px; margin: 0 0 4px; color: #1971c2; }
    .day-block .ds { color: #8a8f99; font-size: 12px; margin-bottom: 10px; }
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th, td { padding: 6px 8px; text-align: left; border-bottom: 1px solid #f1f3f5; }
    th { color: #8a8f99; font-weight: 600; font-size: 12px; }
    tr:hover { background: #f8f9fa; }
    .badge { display: inline-block; padding: 1px 6px; border-radius: 4px;
             font-size: 11px; margin-left: 4px; }
    .badge-first { background: #e7f5ff; color: #1971c2; }
    .badge-big { background: #fff5f5; color: #c92a2a; }
    .badge-watch { background: #f3f0ff; color: #6741d9; }
    .badge-rising { background: #d3f9d8; color: #2b8a3e; font-weight: 700; }
    .score { color: #0c8599; font-weight: 700; font-size: 15px; }
    .delta-up { color: #2b8a3e; font-weight: 600; }
    .delta-down { color: #c92a2a; font-weight: 600; }
    .delta-new { color: #1971c2; font-weight: 600; }
    .sc-detail { font-size: 10.5px; color: #868e96; }
    .empty { color: #adb5bd; font-size: 12px; padding: 12px; text-align: center; }
    """

    body_parts = []
    body_parts.append(f"""<div class="wrap">
<h1>🌱 Rising Stars · 历史回测报告</h1>
<div class="sub">用新初期机会算法（5 维评分：上架 / 评论 / 覆盖 / 上升 / 首次）扫描 {total_dates} 个历史快照日
· 累计发现 <b>{total_unique}</b> 个独立 App 被识别为"初期机会"
· 算法详见 <code>api_server._build_rising_stars</code> · 实时端点 <code>/api/rising-stars</code> · 报告日期 {today}</div>
<div class="kpi">
  <div><b>{total_dates}</b><span>回测日期数</span></div>
  <div><b>{total_unique}</b><span>独立初期机会 App</span></div>
  <div><b>{sum(len(apps) for _, apps in daily_results)}</b><span>累计候选条目</span></div>
</div>
""")

    if not daily_results:
        body_parts.append('<div class="day-block"><div class="empty">无回测数据</div></div>')
    else:
        for date_str, apps in daily_results:
            if not apps:
                body_parts.append(f"""<div class="day-block">
<h2>📅 {date_str}</h2>
<div class="ds">当日未发现符合「刚被发现 · 未铺开 · 持续上升」的初期机会</div>
</div>""")
                continue
            rows = []
            for r in apps:
                sig = r.get("signals", {})
                sc = r.get("scores", {})
                rc = sig.get("ratingCount")
                rc_txt = f"{rc}" if rc is not None else "—"
                # 批次D P0 修复：rank_delta 负数=上升，正数是**下滑**。
                # 原代码 delta > 0 → 标 delta-up（绿/上升），方向完全反了，
                # 等于把"跌出榜"的 App 标成上升。优先读归一后的 rank_rise。
                _rise = sig.get("rank_rise")
                if _rise is None:
                    _rise = -(sig.get("rank_delta") or 0)
                if _rise > 0:
                    delta_txt = f'<span class="delta-up">↑{abs(_rise)} 位</span>'
                elif _rise < 0:
                    delta_txt = f'<span class="delta-down">↓{abs(_rise)} 位</span>'
                else:
                    delta_txt = '<span class="delta-new">新上榜</span>' if sig.get("is_first_seen") else "—"
                watch = ' <span class="badge badge-watch">⌚</span>' if r.get("isWatch") else ""
                first = ' <span class="badge badge-first">首次上榜</span>' if sig.get("is_first_seen") else ""
                big = ' <span class="badge badge-big">已进入大市场</span>' if sig.get("in_big_market") else ""
                name = (_html_mod.escape(r.get("name", ""))[:36])
                cat = r.get("category", "—")
                url = r.get("url", "#")
                sc_zh = (f"新{sc.get('freshness', 0):.0f} 评{sc.get('rating', 0):.0f} "
                         f"覆盖{sc.get('reach', sc.get('small_market', 0)):.0f} 上升{sc.get('rank_up', 0):.0f} "
                         f"冒头{sc.get('first_seen', 0):.0f}")
                rows.append(f"""<tr>
<td><a href="{url}" target="_blank">{name}</a>{watch}{first}{big}</td>
<td style="font-size:12px">{cat}</td>
<td style="text-align:center">{sig.get("releaseDays", "—")}天</td>
<td style="text-align:center">{rc_txt}</td>
<td style="text-align:center">{sig.get("countries_count", "—")}</td>
<td style="text-align:center">{sig.get("rank_now", "—")}</td>
<td style="text-align:center">{delta_txt}</td>
<td style="text-align:center"><span class="score">{r.get("score", "—")}</span><br><span class="sc-detail">{sc_zh}</span></td>
</tr>""")
            body_parts.append(f"""<div class="day-block">
<h2>📅 {date_str} · Top {len(apps)}</h2>
<div class="ds">当日评分前 {len(apps)} 个初期机会（5 维加权：上架 / 评论 / 覆盖 / 上升 / 首次）</div>
<table>
<thead><tr>
<th>App</th><th>分类</th><th>上架</th><th>评论</th><th>国数</th><th>当前</th><th>趋势</th><th>评分</th>
</tr></thead>
<tbody>{''.join(rows)}</tbody>
</table>
</div>""")

    body_parts.append('<div class="sub">end of report · generated by backtest_rising.py</div></div>')

    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Rising Stars · 历史回测 · {today}</title>
<style>{css}</style></head>
<body>
{''.join(body_parts)}
</body></html>"""


def main():
    earliest = "2026-08-27"  # 第一批完整 51 个/天 snapshot 起始
    latest = datetime.date.today().isoformat()
    dates = _iter_history_dates(earliest=earliest, latest=latest)
    print(f"回测日期范围 {earliest} → {latest}：{len(dates)} 天")

    daily_results = []
    for d in dates:
        apps = _rising_for_date(d, lookback_days=7)
        # 8-27 没有 7 天前的对照数据，但 build_apps 会回退到最早可用日 —— 算法仍能跑
        # 不过 lookback 那天的 bestRank 都视为不在榜 → 全是 first_seen=10 分，bias 高
        print(f"  {d}: {len(apps)} 个初期机会")
        daily_results.append((d, apps))

    html = render_html(daily_results)
    out_path = os.path.join(BASE, "backtest_rising.html")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"\n报告写入: {out_path}  size: {os.path.getsize(out_path)/1024:.1f} KB")
    print(f"累计独立 App: {len({a['id'] for _, apps in daily_results for a in apps})}")


if __name__ == "__main__":
    main()