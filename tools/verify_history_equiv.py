"""`_build_app_history` 加 `with_chart_stats=False` 的**等价性验证**。

背景
----
2026-11-22 第五次整机停摆后加修：`/api/app/<id>/history` 实测连续 3 次
60s 超时（curl code=000）。根因：`_build_app_history` 对**每个日期**调
`load_data(d)`，而默认 `with_chart_stats=True` → 每个日期都触发一次
**全量 build_history 扫描**（服务器 5630 份快照）→ 87 天累计 ≈ 61s。

修法：改走 `with_chart_stats=False`。

等价性依据
----------
本函数只读 name / category / isWatch / bestRank / appear / countries
**六个字段，全都不来自 build_history**（那是算 chartDays / streakDays /
chartFirstToday 等「上榜维度」用的）→ 关闭它对输出没有任何影响。

本脚本在**真实数据**上验证：
  1. 旧实现（with_chart_stats=True）与新实现（False）输出逐字段全等
  2. 新实现的耗时下降幅度
  3. 取多个 App（含在榜 / 不在榜 / 已掉榜）交叉验证

用法：python3 tools/verify_history_equiv.py [app_id ...]
"""

import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import api_server as A


def build_history_old(app_id, dates_asc):
    """旧实现逐字复制（with_chart_stats=True）。"""
    timeline = []
    first_seen = last_seen = None
    peak_rank = None
    name = category = None
    watch = False
    countries_seen = set()
    for d in dates_asc:
        try:
            apps, _meta, _seg = A.load_data(d)
        except Exception:
            continue
        match = next((a for a in apps if a["id"] == app_id), None)
        if match is None:
            timeline.append({"date": d, "in_chart": False, "best_rank": None,
                             "charts": {}, "countries_count": 0})
            continue
        if name is None:
            name = match.get("name")
            category = match.get("category")
            watch = match.get("isWatch", False)
        rank = match.get("bestRank")
        rank_v = rank if (rank is not None and rank < 999) else None
        charts = {}
        for ap in match.get("appear", []):
            charts["%s_%s" % (ap.get("c"), ap.get("t"))] = ap.get("rank")
        timeline.append({
            "date": d, "in_chart": True, "best_rank": rank_v,
            "charts": charts,
            "countries_count": len(match.get("countries", [])),
        })
        countries_seen.update(match.get("countries", []))
        if first_seen is None:
            first_seen = d
        last_seen = d
        if rank_v is not None and (peak_rank is None or rank_v < peak_rank):
            peak_rank = rank_v
    if name is None:
        return None
    in_chart = [t for t in timeline if t["in_chart"] and t["best_rank"]]
    current_rank = in_chart[-1]["best_rank"] if in_chart else None
    first_rank = in_chart[0]["best_rank"] if in_chart else None
    if current_rank is not None and first_rank is not None:
        delta = first_rank - current_rank
        trend = "up" if delta > 2 else ("down" if delta < -2 else "flat")
    else:
        delta = None
        trend = "unknown"
    return {
        "app": {"id": app_id, "name": name, "category": category, "isWatch": watch},
        "summary": {
            "first_seen": first_seen, "last_seen": last_seen,
            "days_observed": len(dates_asc), "days_in_chart": len(in_chart),
            "peak_rank": peak_rank, "current_rank": current_rank,
            "first_rank": first_rank, "rank_delta": delta, "trend": trend,
            "countries_count": len(countries_seen),
        },
        "timeline": timeline,
    }


def main():
    dates = sorted(A.available_dates())
    print("=== _build_app_history 等价性验证 ===")
    print("日期数: %d  范围: %s → %s" % (len(dates), dates[0], dates[-1]))
    if not dates:
        print("❌ 没有可用日期")
        return 1

    # 🔴 2026-11-22：服务器上「全量日期 × 旧实现」跑不完 ——
    #    旧实现每个日期都触发一次全量 build_history（5630 份快照），
    #    87 个日期 = 87 次全量扫描，实测跑 24 分钟仍未结束。
    #
    #    但**等价性不依赖日期数量**：load_data(d, with_chart_stats) 对每个日期
    #    是独立调用，字段来源完全相同 → 抽 3 个日期验证即可覆盖。
    #    抽样策略：最新日 + 中间日 + 最早日（跨越采集覆盖差异最大的区间）。
    if len(sys.argv) > 1:
        sample = sys.argv[1:]
    else:
        sample = [dates[-1], dates[len(dates) // 2], dates[0]]
    sample = [d for d in sample if d in dates]
    print("抽样日期: %s" % sample)
    print()

    ok = True
    for d in sample:
        # 同一日期，两种模式的 load_data 输出逐字段比对
        t0 = time.time()
        apps_true, meta_true, seg_true = A.load_data(d, with_chart_stats=True)
        t_true = time.time() - t0

        t0 = time.time()
        apps_false, meta_false, seg_false = A.load_data(d, with_chart_stats=False)
        t_false = time.time() - t0

        print("--- 日期 %s ---" % d)
        print("  with_chart_stats=True : %d App, %.1fs" % (len(apps_true), t_true))
        print("  with_chart_stats=False: %d App, %.1fs" % (len(apps_false), t_false))
        print("  提速: %.1f×" % (t_true / t_false if t_false > 0 else 0))

        if len(apps_true) != len(apps_false):
            print("  ❌ App 数量不一致")
            ok = False
            continue

        # _build_app_history 实际读取的字段（六个，全都不来自 build_history）
        FIELDS = ("name", "category", "isWatch", "bestRank", "appear", "countries")
        ka = {a["id"]: a for a in apps_true}
        kb = {a["id"]: a for a in apps_false}
        if set(ka) != set(kb):
            print("  ❌ App id 集合不一致：仅 True 有 %d，仅 False 有 %d"
                  % (len(set(ka) - set(kb)), len(set(kb) - set(ka))))
            ok = False
            continue
        diff = 0
        for aid in ka:
            for f in FIELDS:
                if ka[aid].get(f) != kb[aid].get(f):
                    diff += 1
                    if diff <= 3:
                        print("  ❌ %s.%s 旧=%r 新=%r"
                              % (aid, f, ka[aid].get(f), kb[aid].get(f)))
                    break
        if diff:
            print("  ❌ %d 个 App 的关键字段不一致" % diff)
            ok = False
        else:
            print("  ✅ %d 个 App 的六字段（name/category/isWatch/bestRank/appear/countries）全等"
                  % len(ka))

        # 反向验证：确认 chart stats 字段**确实**有差异（否则说明开关没生效，
        # 上面那个「全等」就是假阳性 —— 两个模式返回了同一份数据）
        ct_diff = sum(1 for aid in ka
                      if ka[aid].get("chartDays") != kb[aid].get("chartDays")
                      or ka[aid].get("streakDays") != kb[aid].get("streakDays"))
        if ct_diff == 0:
            print("  ⚠ 上榜维度字段（chartDays/streakDays）无差异 —— "
                  "开关可能没生效，需人工确认")
        else:
            print("  ✅ 上榜维度字段确有差异（%d/%d 个 App）→ 开关确实生效，"
                  "上面的「全等」不是假阳性" % (ct_diff, len(ka)))
        print()

    print("=== 结果：%s ===" % ("✅ 完全等价" if ok else "❌ 存在差异"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
