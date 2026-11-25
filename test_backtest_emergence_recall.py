#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P1-3 回归测试：召回率 / 提前发现天数必须算对方向，不能被写反。

🔴 项目血泪：AUC 曾自己会算反，写排序指标前必须单元测试。
   召回率的分母是「事后真机会全集」而不是「入选池」，两者写反会让
   指标看起来很漂亮却完全没回答「有没有漏掉机会」。
"""
import datetime
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import backtest_emergence_recall as B  # noqa: E402
import opportunity_contract as c  # noqa: E402

FAILED = []
PASSED = []


def check(name, cond, detail=""):
    if cond:
        PASSED.append(name)
        print("  ok   %s" % name)
    else:
        FAILED.append((name, detail))
        print("  FAIL %s %s" % (name, detail))


CCS = ["c%02d" % i for i in range(40)]


def rec(ncc, rank, name="x"):
    return {"ccs": set(CCS[:ncc]), "bestRank": rank, "name": name}


def dates(a, b):
    d0 = datetime.date.fromisoformat(a)
    d1 = datetime.date.fromisoformat(b)
    out = []
    while d0 <= d1:
        out.append(d0.isoformat())
        d0 += datetime.timedelta(days=1)
    return out


def put(by_day, d, aid, ncc, rank):
    by_day.setdefault(d, {})[aid] = rec(ncc, rank, aid)


# ── T1 稳定窗口 ──────────────────────────────────────────────────────
print("[T1] 扩容日与稳定窗口")
bd = {d: {} for d in dates("2026-01-01", "2026-01-12")}
pre = B.stable_dates(bd, "2026-01-12", 10)
check("T1.1 扩容前整窗可比（不会被误判为空）",
      len(pre) == 10 and pre[0] == "2026-01-03", str(pre))
bd2 = {d: {} for d in dates("2026-11-18", "2026-11-25")}
post = B.stable_dates(bd2, "2026-11-25", 10)
check("T1.2 扩容日落在窗内只保留扩容后",
      post == dates("2026-11-22", "2026-11-25"), str(post))
check("T1.3 扩容日不出现在稳定窗口",
      not (set(post) & set(c.EXPANSION_DAYS)))

# ── T2 新增国家累计 ──────────────────────────────────────────────────
print()
print("[T2] 扩容后新增国家数")
bd = {d: {} for d in dates("2026-01-01", "2026-01-12")}
for i, d in enumerate(dates("2026-01-03", "2026-01-12")):
    put(bd, d, "A", 1 + i, 50 - i)
added, ndays = B.post_expansion_added(bd, "A", "2026-01-12", 10)
check("T2.1 逐日新增累计 == 9", added == 9, str(added))
check("T2.2 稳定窗口天数 == 10", ndays == 10, str(ndays))
check("T2.3 不在榜的 App 新增为 0",
      B.post_expansion_added(bd, "MISSING", "2026-01-12", 10)[0] == 0)

# ── T3 轨迹闸门 ──────────────────────────────────────────────────────
print()
print("[T3] 轨迹闸门")
bd = {d: {} for d in dates("2026-01-01", "2026-01-12")}
for i, d in enumerate(dates("2026-01-03", "2026-01-12")):
    put(bd, d, "UP", 2 + i, 50 - i)          # 覆盖涨 + 名次变好
    put(bd, d, "COLLAPSE", 2 + i, 10 + i * 4)  # 覆盖涨 + 名次回落
check("T3.1 正常爬升通过", B.trajectory_gate(bd, "UP", "2026-01-12", 10)[0])
ok, why = B.trajectory_gate(bd, "COLLAPSE", "2026-01-12", 10)
check("T3.2 覆盖涨但名次回落被剔除", not ok and why == "rank_collapse", str(why))
put(bd, "2026-01-12", "ONEDAY", 5, 20)
check("T3.3 观测不足 2 天被剔除",
      B.trajectory_gate(bd, "ONEDAY", "2026-01-12", 10)[1] == "stable_obs_lt_2")

# ── T4 真机会判定（存活 + 扩散 + 不掉队） ────────────────────────────
print()
print("[T4] 事后真机会判定")
bd = {d: {} for d in dates("2026-01-01", "2026-02-05")}
put(bd, "2026-01-20", "A", 3, 50)
put(bd, "2026-02-03", "A", 8, 20)     # survived + spread + rank better
put(bd, "2026-01-20", "B", 3, 50)
put(bd, "2026-02-03", "B", 3, 20)     # no spread
put(bd, "2026-01-20", "C", 3, 50)     # missing at horizon = not survived
put(bd, "2026-01-20", "D", 3, 20)
put(bd, "2026-02-03", "D", 9, 80)     # spread but rank dropped 60
check("T4.1 A 是真机会", B.is_true_opportunity(bd, "A", "2026-01-20", 14)[0])
check("T4.2 B 无扩散不算", not B.is_true_opportunity(bd, "B", "2026-01-20", 14)[0])
check("T4.3 C 未存活不算", not B.is_true_opportunity(bd, "C", "2026-01-20", 14)[0])
check("T4.4 D 名次大跌不算", not B.is_true_opportunity(bd, "D", "2026-01-20", 14)[0])
check("T4.5 无验证窗时不硬判为假",
      not B.is_true_opportunity(bd, "A", "2026-01-30", 14)[0])

# ── T5 完整 evaluate：分母必须是真机会全集 ───────────────────────────
print()
print("[T5] 召回率 / 富集 / 漏检归因")
bd = {d: {} for d in dates("2026-01-01", "2026-02-05")}
# A：窗口内新铺量 + 名次变好 → 入池；D+14 扩散存活 → 真机会
for i, d in enumerate(dates("2026-01-18", "2026-02-03")):
    put(bd, d, "A", min(3 + i, 12), 50 - min(i, 30))
# B：当日仅 2 国（门槛外），D+14 扩散 → 真机会但被漏
put(bd, "2026-01-20", "B", 2, 50)
put(bd, "2026-02-03", "B", 6, 30)
# C：无扩散 → 非真机会
put(bd, "2026-01-20", "C", 5, 50)
put(bd, "2026-02-03", "C", 5, 40)
# D：老品、窗口内零新增国家，D+14 才扩散 → 真机会但被「10 天窗口」漏
put(bd, "2026-01-01", "D", 4, 40)
for d in dates("2026-01-11", "2026-01-20"):
    put(bd, d, "D", 4, 40)
put(bd, "2026-02-03", "D", 9, 30)
# E：覆盖涨但名次回落 → 轨迹闸门剔除，D+14 扩散 → 真机会但被漏
for i, d in enumerate(dates("2026-01-16", "2026-01-20")):
    put(bd, d, "E", 2 + i * 2, 10 + i * 8)
put(bd, "2026-02-03", "E", 12, 20)

params = {"horizon": 14, "window": 10, "warmup": 20,
          "minSpread": B.MIN_SPREAD, "minLiveNcc": c.MIN_LIVE_NCC}
res = B.evaluate(bd, ["2026-01-20"], params)
row = res["dayRows"][0]
s = res["summary"]
check("T5.1 真机会全集 = 4（A/B/D/E）", row["universe"] == 4, str(row))
check("T5.2 入池 = 1（仅 A）", row["pool"] == 1, str(row))
check("T5.3 捕获 = 1", row["captured"] == 1, str(row))
check("T5.4 召回率 = 1/4 = 0.25（分母是真机会全集）",
      abs((row["recall"] or 0) - 0.25) < 1e-6, str(row["recall"]))
check("T5.5 命中率 = 1/1 = 1.0", abs((row["precision"] or 0) - 1.0) < 1e-6)
check("T5.6 富集倍数 > 1（优于随机同规模池）",
      (row["lift"] or 0) > 1, str(row["lift"]))
check("T5.7 漏检归因含低覆盖 / 老品 / 轨迹",
      res["missedBreakdown"].get("low_live_ncc") == 1
      and res["missedBreakdown"].get("too_old_no_recent_spread") == 1
      and any(k.startswith("trajectory_") for k in res["missedBreakdown"]),
      str(res["missedBreakdown"]))
check("T5.8 提前发现天数 = horizon（首次入池即命中）",
      s["earlyWarningDaysMedian"] == 14, str(s["earlyWarningDaysMedian"]))
check("T5.9 召回率落在 [0,1]", 0 <= (s["recall"] or -1) <= 1)
check("T5.10 扩容日不作测试日",
      len(B.evaluate(bd, list(c.EXPANSION_DAYS), params)["dayRows"]) == 0)

# ── T6 提前发现天数：早入池 → lead 更大 ──────────────────────────────
print()
print("[T6] 提前发现天数方向")
bd2 = {d: {} for d in dates("2026-01-01", "2026-02-05")}
for i, d in enumerate(dates("2026-01-14", "2026-02-03")):
    put(bd2, d, "A", min(3 + i, 15), 50 - min(i, 30))
res2 = B.evaluate(bd2, ["2026-01-18", "2026-01-20"], params)
check("T6.1 两个测试日都被评估", len(res2["dayRows"]) == 2)
# 01-18 首次入池；01-20 再次命中 → 提前发现天数应大于 horizon
ews = [B._d("2026-01-20") - B._d("2026-01-18")]
check("T6.2 早入池让提前发现天数增加",
      (res2["summary"]["earlyWarningDaysMean"] or 0) > 14,
      str(res2["summary"]["earlyWarningDaysMean"]))

# ── T7 完美闸门方向自检（防写反） ────────────────────────────────────
print()
print("[T7] 指标方向自检")
orig = B.candidate_pool
try:
    # 把闸门替换成「真机会全集」→ 召回率必须 == 1
    B.candidate_pool = lambda by_day, t, p: {
        a for a in (by_day.get(t) or {})
        if B.is_true_opportunity(by_day, a, t, p["horizon"])[0]}
    perfect = B.evaluate(bd, ["2026-01-20"], params)
    check("T7.1 完美闸门召回率 == 1.0",
          abs((perfect["summary"]["recall"] or 0) - 1.0) < 1e-6,
          str(perfect["summary"]["recall"]))
finally:
    B.candidate_pool = orig

# ── T8 采集扩容污染（11-25 线上实测发现） ────────────────────────────
print()
print("[T8] 验证窗跨扩容日必须作废")
check("T8.1 11-07 的 D+14 跨 11-21 被识别",
      B.horizon_crosses_expansion("2026-11-07", "2026-11-21"))
check("T8.2 11-06 的 D+14=11-20 不跨扩容",
      not B.horizon_crosses_expansion("2026-11-06", "2026-11-20"))
bd3 = {d: {} for d in dates("2026-11-01", "2026-11-25")}
put(bd3, "2026-11-07", "X", 2, 50)
put(bd3, "2026-11-21", "X", 40, 20)   # 覆盖暴涨纯属补采
check("T8.3 跨扩容日的假扩散不判为真机会",
      not B.is_true_opportunity(bd3, "X", "2026-11-07", 14)[0])
r3 = B.evaluate(bd3, ["2026-11-06", "2026-11-07"], params)
check("T8.4 被污染的测试日不进入 dayRows",
      [x["date"] for x in r3["dayRows"]] == ["2026-11-06"], str(r3["dayRows"]))
check("T8.5 剔除原因写进产物",
      any(x["reason"] == "horizon_crosses_expansion" for x in r3["excludedDates"]),
      str(r3["excludedDates"]))

print()
print("通过 %d / 失败 %d" % (len(PASSED), len(FAILED)))
if FAILED:
    for name, detail in FAILED:
        print("  - %s: %s" % (name, detail))
    sys.exit(1)
print("✅ P1-3 召回率 / 提前发现天数测试通过")
