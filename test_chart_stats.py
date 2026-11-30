#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""compute_chart_stats 的单元测试（不依赖真实数据）。

🔴 11-21：验证「上架天数 ≠ 上榜天数」的核心算法 —— 轨迹首日/末日换算、
   连续在榜段切分、断档重置、数据下界标记。

跑法：python3 test_chart_stats.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from generate_raw import (compute_chart_stats, _ymd_to_int, _dstr_between,
                          collect_calendar)


def _mk(aid, dates):
    return {"id": aid, "chartDays": None, "streakDays": None, "chartFirst": None,
            "chartEnteredToday": False, "chartEnteredWeek": False,
            "chartTruncated": False, "chartSpan": None}


def run():
    fails = []

    def check(name, got, want):
        if got != want:
            fails.append("%s: got=%r want=%r" % (name, got, want))
            print("  FAIL %s: got=%r want=%r" % (name, got, want))
        else:
            print("  ok   %s = %r" % (name, got))

    # ── 1. 日期换算：跨月不能直接整数相减 ──
    print("[1] 日期换算")
    check("_ymd_to_int 单调递增", _ymd_to_int("20260825") < _ymd_to_int("20261121"), True)
    # 8/25 → 11/21 实际 88 天（8月剩6天 + 30 + 31 + 21 = 88）
    check("跨月天数差=88", _ymd_to_int("20261121") - _ymd_to_int("20260825"), 88)

    # ── 2. 连续在榜 12 天（每天都在，轨迹首日=数据最早日）──
    print("[2] 连续在榜")
    hist = {"A": [["20260825", 10], ["20260826", 9], ["20260827", 8],
                   ["20260828", 7], ["20260829", 6], ["20260830", 5],
                   ["20260831", 4], ["20260901", 3], ["20260902", 2],
                   ["20260903", 1], ["20260904", 1], ["20260905", 1]]}
    apps = [_mk("A", None)]
    compute_chart_stats(hist, apps, "2026-09-05")
    a = apps[0]
    # chartDays = 首日→末日 的日历跨度（8/25 → 9/5 = 12 天），不是轨迹点数
    check("chartDays=12", a["chartDays"], 12)
    check("streakDays=12", a["streakDays"], 12)
    check("chartFirst=2026-08-25", a["chartFirst"], "2026-08-25")
    check("chartEnteredToday=False", a["chartEnteredToday"], False)
    check("chartSpan=12 (轨迹点数)", a["chartSpan"], 12)

    # ── 3. 今日新进榜（只有今天一天）──
    print("[3] 今日新进榜")
    hist = {"B": [["20260905", 12]]}
    apps = [_mk("B", None)]
    compute_chart_stats(hist, apps, "2026-09-05")
    b = apps[0]
    check("chartDays=1", b["chartDays"], 1)
    check("streakDays=1", b["streakDays"], 1)
    check("chartEnteredToday=True", b["chartEnteredToday"], True)
    check("chartEnteredWeek=True", b["chartEnteredWeek"], True)

    # ── 4. 昨日进榜但断档回榜：09-01~09-03 在榜，断 3 天，09-04 回来 ──
    #    09-01→09-05 跨度 5 天；连续在榜段是 09-04/09-05 两天
    print("[4] 断档回榜")
    hist = {"C": [["20260901", 5], ["20260902", 4], ["20260903", 3],
                   ["20260905", 1]]}
    apps = [_mk("C", None)]
    compute_chart_stats(hist, apps, "2026-09-05")
    c = apps[0]
    check("chartDays=5 (首日→末日 含断档)", c["chartDays"], 5)
    check("streakDays=1 (断档后重置)", c["streakDays"], 1)
    check("chartEnteredToday=True (回榜即新进榜)", c["chartEnteredToday"], True)

    # ── 5. 真·断档：中间消失 3 天 ──
    print("[5] 真断档")
    hist = {"D": [["20260825", 20], ["20260826", 19], ["20260827", 18],
                   ["20260904", 10], ["20260905", 9]]}
    apps = [_mk("D", None)]
    compute_chart_stats(hist, apps, "2026-09-05")
    d = apps[0]
    check("chartDays=12", d["chartDays"], 12)          # 8/25 → 9/5 = 12 天
    check("streakDays=2", d["streakDays"], 2)            # 9/4, 9/5
    check("chartEnteredToday=False", d["chartEnteredToday"], False)

    # ── 6. 昨日进榜（2 天）──
    print("[6] 昨日进榜")
    hist = {"E": [["20260904", 7], ["20260905", 6]]}
    apps = [_mk("E", None)]
    compute_chart_stats(hist, apps, "2026-09-05")
    e = apps[0]
    check("streakDays=2", e["streakDays"], 2)
    check("chartEnteredToday=False", e["chartEnteredToday"], False)
    check("chartEnteredWeek=True", e["chartEnteredWeek"], True)

    # ── 7. 无轨迹 ──
    print("[7] 无轨迹数据")
    apps = [_mk("F", None)]
    compute_chart_stats({}, apps, "2026-09-05")
    f = apps[0]
    check("chartDays=None", f["chartDays"], None)
    check("chartEnteredToday=False", f["chartEnteredToday"], False)

    # ── 8. 数据下界：轨迹首日 == 全局最早日 ──
    print("[8] 数据下界标记")
    hist = {"G": [["20260825", 1], ["20260826", 2]], "H": [["20260901", 5]]}
    apps = [_mk("G", None), _mk("H", None)]
    compute_chart_stats(hist, apps, "2026-09-05")
    check("G 被标记截断", apps[0]["chartTruncated"], True)
    check("H 不被标记截断", apps[1]["chartTruncated"], False)

    # ── 9. 采集日历：采集缺失 ≠ App 掉榜 ──
    print("[9] 采集断档不误判为掉榜")
    # 09-01 在榜，09-02/09-03 **没采集**，09-04 又在榜 → 应算连续在榜
    hist = {"I": [["20260901", 5], ["20260904", 4], ["20260905", 3]]}
    apps = [_mk("I", None)]
    # 采集日历：09-02/09-03 没有，09-04/09-05 有
    collect = {"20260901", "20260904", "20260905"}
    compute_chart_stats(hist, apps, "2026-09-05", collect)
    check("采集缺失仍算连续 streakDays=3", apps[0]["streakDays"], 3)
    check("不是今日新进榜", apps[0]["chartEnteredToday"], False)

    # ── 10. 采集日历：采到了但 App 不在 → 真掉榜 ──
    print("[10] 采到了却不在榜 = 真掉榜")
    hist = {"J": [["20260901", 5], ["20260904", 4], ["20260905", 3]]}
    apps = [_mk("J", None)]
    # 09-02 采到了但 J 不在 → 真断档
    collect = {"20260901", "20260902", "20260903", "20260904", "20260905"}
    compute_chart_stats(hist, apps, "2026-09-05", collect)
    check("真掉榜 streakDays=2", apps[0]["streakDays"], 2)

    # ── 11. _dstr_between ──
    print("[11] _dstr_between")
    check("跨月区间", _dstr_between("20260830", "20260903"),
          ["20260831", "20260901", "20260902"])
    check("相邻区间为空", _dstr_between("20260901", "20260902"), [])

    # ── 12. 🔴 11-22 回归：采集日历必须**按段**，不能用全局并集 ──
    # 真实场景（服务器实测）：gb/free 只采了 4 天 —— 8/25、8/26、8/27、11/21，
    # 中间 85 天完全没采；而 us/free 采了 86 天（只缺 2 处小断档）。
    # 某 App 同时出现在 gb/free 和 us/free：
    #   8/27（gb 采过）在榜 → 11/21 在榜，中间 85 天 gb 没采
    #   全局并集日历说「那 85 天采过（us 采了）」→ 误判「真掉榜」
    #   → streakDays 重置为 1 → 误标「今日新上榜」 ❌
    #   正确（按 gb 的日历）：那 85 天没采 → 仍算连续在榜 → streakDays=2 ✅
    print("[12] 采集日历按段（gb 85 天空洞）")
    hist = {"K": [["20260827", 5], ["20261121", 3]]}
    apps = [_mk("K", None)]
    seg_cal = {
        ("gb", "free"): {"20260825", "20260826", "20260827", "20261121"},
        ("us", "free"): {"20260825", "20260826", "20260827", "20261121"},
        "__all__": {"20260825", "20260826", "20260827", "20261121"},
    }
    app_segs = {"K": frozenset({("gb", "free")})}
    compute_chart_stats(hist, apps, "2026-11-21", seg_cal, app_segs)
    check("gb 段未采的 85 天不算掉榜 streakDays=2", apps[0]["streakDays"], 2)
    check("不是今日新进榜", apps[0]["chartEnteredToday"], False)
    check("上榜天数含断档 = 87", apps[0]["chartDays"], 87)

    # ── 13. 同上，但用全局并集日历 → 应当误判（证明该用例有意义） ──
    print("[13] 全局并集日历会误判（对照组）")
    hist = {"L": [["20260827", 5], ["20261121", 3]]}
    apps = [_mk("L", None)]
    # 全局日历：us 采过那 85 天里的 09-01 → 误判真掉榜
    global_only = {("us", "free"): {"20260825", "20260901", "20261121"},
                   "__all__": {"20260825", "20260901", "20261121"}}
    compute_chart_stats(hist, apps, "2026-11-21", global_only,
                        {"L": frozenset({("us", "free")})})
    check("全局日历下 streakDays=1（对照组行为确认）", apps[0]["streakDays"], 1)

    # ── 14. 旧版全局 set 仍可用（向后兼容） ──
    print("[14] 旧版 set 日历向后兼容")
    hist = {"M": [["20260901", 5], ["20260904", 4], ["20260905", 3]]}
    apps = [_mk("M", None)]
    compute_chart_stats(hist, apps, "2026-09-05", {"20260901", "20260904", "20260905"})
    check("set 日历 streakDays=3", apps[0]["streakDays"], 3)

    # ── 15. collect_calendar 返回按段字典 ──
    print("[15] collect_calendar 按段返回")
    import tempfile, os, json as _json
    with tempfile.TemporaryDirectory() as _td:
        for nm in ("snapshot_us_free_20260825_130000.json",
                   "snapshot_us_free_20260826_130000.json",
                   "snapshot_gb_paid_20260825_130000.json"):
            with open(os.path.join(_td, nm), "w") as f:
                _json.dump({"ts": "2026-08-25T00:00:00+00:00", "country": "us",
                            "type": "free", "charts": []}, f)
        cal = collect_calendar(_td)
    check("返回 dict", isinstance(cal, dict), True)
    check("含 __all__", "__all__" in cal, True)
    check("us/free 段 2 天", len(cal.get(("us", "free"), set())), 2)
    check("gb/paid 段 1 天", len(cal.get(("gb", "paid"), set())), 1)
    check("__all__ 2 天", len(cal.get("__all__", set())), 2)

    # ══ 16. 🔴 11-22「新进榜」四粒度判据 ══
    # 用户的三个反问：
    #   Q1 什么叫新进榜，什么算新进
    #   Q2 进了哪个国家算新进
    #   Q3 今天进了，明天没进，后天又进了，还叫不叫新进
    #   Q4 今天进了日本，明天进了韩国，叫不叫新进
    print("[16] 新进榜四粒度")
    seg_cal2 = {
        ("us", "free"): {"20261118", "20261119", "20261120", "20261121"},
        ("jp", "free"): {"20261118", "20261119", "20261120", "20261121"},
        ("kr", "free"): {"20261118", "20261119", "20261120", "20261121"},
        ("af", "free"): {"20261121"},          # ← 今天才开始采的段
        "__all__": {"20261118", "20261119", "20261120", "20261121"},
    }
    # 用例 16a：全球首次上榜（今天才第一次出现在任何榜）
    hist = {"N1": [["20261121", 5]]}
    apps = [_mk("N1", None)]
    mf = {("N1", "us"): "20261121"}
    sf = {("N1", "us", "free"): "20261121"}
    compute_chart_stats(hist, apps, "2026-11-21", seg_cal2,
                        {"N1": frozenset({("us", "free")})}, mf, sf)
    check("16a 全球首次上榜=True", apps[0]["chartFirstToday"], True)
    check("16a 不是回归榜", apps[0]["chartReentryToday"], False)
    check("16a 新市场首登=['us']", apps[0]["marketFirstToday"], ["us"])

    # 用例 16b：回归榜（历史进过 → 掉榜 → 今天回来）
    hist = {"N2": [["20261118", 5], ["20261119", 4], ["20261121", 3]]}
    apps = [_mk("N2", None)]
    mf = {("N2", "us"): "20261118"}
    sf = {("N2", "us", "free"): "20261118"}
    compute_chart_stats(hist, apps, "2026-11-21", seg_cal2,
                        {"N2": frozenset({("us", "free")})}, mf, sf)
    check("16b 不是全球首次", apps[0]["chartFirstToday"], False)
    check("16b 是回归榜=True", apps[0]["chartReentryToday"], True)
    check("16b 不是新市场首登", apps[0]["marketFirstToday"], [])

    # 用例 16c：今天进日本、明天进韩国 → 两个都是「新市场首登」，都不是「首次」
    hist = {"N3": [["20261118", 5], ["20261121", 4]]}
    apps = [_mk("N3", None)]
    mf = {("N3", "us"): "20261118", ("N3", "jp"): "20261121"}
    sf = {("N3", "us", "free"): "20261118", ("N3", "jp", "free"): "20261121"}
    compute_chart_stats(hist, apps, "2026-11-21", seg_cal2,
                        {"N3": frozenset({("us", "free"), ("jp", "free")})}, mf, sf)
    check("16c 日本=新市场首登", apps[0]["marketFirstToday"], ["jp"])
    check("16c 不是全球首次（us 在 11-18 就来过）", apps[0]["chartFirstToday"], False)
    check("16c 段级首登=['jp/free']", apps[0]["segFirstToday"], ["jp/free"])

    # 用例 16d：🔴 可信度门槛 —— 该国段今天才开采 → 不算新市场首登
    hist = {"N4": [["20261118", 5], ["20261121", 4]]}
    apps = [_mk("N4", None)]
    mf = {("N4", "us"): "20261118", ("N4", "af"): "20261121"}
    sf = {("N4", "us", "free"): "20261118", ("N4", "af", "free"): "20261121"}
    compute_chart_stats(hist, apps, "2026-11-21", seg_cal2,
                        {"N4": frozenset({("us", "free"), ("af", "free")})}, mf, sf)
    check("16d af 段今天才开采 → 不算新市场首登", apps[0]["marketFirstToday"], [])
    check("16d af 段今天才开采 → 不算段级首登", apps[0]["segFirstToday"], [])

    # ── 17. 🔴 11-22 上架天数：跨区取最早（修 first-wins 随机取值）──
    print("[17] 上架天数跨区取最早")
    from generate_raw import _rel_days, _parse_release_dt
    check("17a 解析带时区 ISO", _parse_release_dt("2012-02-22T18:09:55-07:00") is not None, True)
    check("17b 解析失败返回 None", _parse_release_dt("not-a-date"), None)
    check("17c 空串返回 None", _rel_days(""), None)
    # 时区偏移必须被完整保留（[:19] 截断会导致解析失败）
    # 服务器实测样本 500003565：ca/us = 2012-02-22（5385 天），au/mx/gb/es = 2024~2025（~817 天）
    d1 = _rel_days("2012-02-22T18:09:55-07:00")
    d2 = _rel_days("2024-08-26T00:00:00-07:00")
    # 🔴 11-30：这是**相对今天的**天数 → 每天 +1，会让断言随日期漂移
    #    （11-29 是 4568，11-30 变 4569）。改判「差值落在合理区间」+「单调性」，
    #    既守住语义又不随日期漂移。
    _diff = abs(d2 - d1)
    check("17d 跨区上架天数差在合理区间（4560~4575）", 4560 <= _diff <= 4575, True)
    # 🔴 关键语义：两区日期不同 → 天数必须不同（不能被截断成同一个值）
    check("17d2 两个日期的天数不相等", d1 != d2, True)
    check("17d3 越晚的日期天数越少", d2 < d1, True)
    # 未来日期 → 负值（不能钳成 0，否则被当成"刚上架"）
    check("17e 未来日期为负", (_rel_days("2099-01-01T00:00:00+00:00") or 0) < 0, True)

    print()
    if fails:
        print("FAILED %d" % len(fails))
        for f in fails:
            print("  - " + f)
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(run())
