#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P0-2 回归测试：逐日轨迹必须进入发现准入与打分。

锁死五条：
  T1 Tidy Room! 型「先铺量再提排名」被识别并拿到轨迹加分。
  T2 扩容日 0→37 国补采不被算成扩容后覆盖增长。
  T3 覆盖扩张但名次显著回落 → 轨迹闸门剔除。
  T4 断档重回被识别并加分。
  T5 稳定窗口观测不足 / 未合格轨迹不得拿分。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import emergence_trajectory as ET  # noqa: E402

FAILED = []
PASSED = []


def check(name, cond, detail=""):
    if cond:
        PASSED.append(name)
        print("  ok   %s" % name)
    else:
        FAILED.append((name, detail))
        print("  FAIL %s %s" % (name, detail))


def day(ccs, w_rank, present=None):
    return {
        "ccs": list(ccs),
        "wRank": w_rank,
        "present": bool(ccs) if present is None else present,
    }


EXP = {"2026-11-21"}
WINDOW = ["2026-11-20", "2026-11-21", "2026-11-22",
          "2026-11-23", "2026-11-24", "2026-11-25"]

# ── T1：先铺量再提排名 ────────────────────────────────────────────────
print("[T1] Tidy Room! 型轨迹：4 天 17→37 国、#23→#2")
tidy = {
    "2026-11-20": day([], None),
    "2026-11-21": day(["x"] * 37, 90.0),  # 扩容日：必须被排除
    "2026-11-22": day(["c"] * 17, 23.0),
    "2026-11-23": day(["c"] * 27, 10.0),
    "2026-11-24": day(["c"] * 35, 2.0),
    "2026-11-25": day(["c"] * 37, 2.0),
}
tr = ET.trajectory_features(tidy, WINDOW, EXP)
check("T1.1 稳定窗口从 11-22 开始", tr["stableDays"] == ["2026-11-22", "2026-11-25"], str(tr["stableDays"]))
check("T1.2 名次爬升 21 位", tr["rankRise"] == 21.0, str(tr["rankRise"]))
check("T1.3 爬升速度 = 7.0 位/天", tr["rankRiseSpeed"] == 7.0, str(tr["rankRiseSpeed"]))
check("T1.4 稳定窗口覆盖增长 20 国", tr["coverageGrowth"] == 20, str(tr["coverageGrowth"]))
check("T1.5 识别「先铺量再提排名」", tr["coverBeforeRank"] is True, str(tr))
check("T1.6 轨迹合格", tr["qualified"] is True, str(tr["disqualifyReason"]))
check("T1.7 shape = 先铺量再提排名", tr["shape"] == "先铺量再提排名", tr["shape"])
check("T1.8 轨迹分 13（6+4+3）", ET.trajectory_score(tr) == 13, str(ET.trajectory_score(tr)))

# ── T2：扩容日补采隔离 ────────────────────────────────────────────────
print()
print("[T2] 扩容日一次性补齐 37 国，不得算成稳定窗口扩散")
backfill = {
    "2026-11-20": day([], None),
    "2026-11-21": day(["x"] * 37, 90.0),
    "2026-11-22": day(["x"] * 37, 90.0),
    "2026-11-23": day(["x"] * 37, 90.0),
    "2026-11-24": day(["x"] * 37, 90.0),
    "2026-11-25": day(["x"] * 37, 90.0),
}
tr2 = ET.trajectory_features(backfill, WINDOW, EXP)
check("T2.1 扩容后覆盖增长 = 0", tr2["coverageGrowth"] == 0, str(tr2["coverageGrowth"]))
check("T2.2 扩容后名次变化 = 0", tr2["rankRise"] == 0.0, str(tr2["rankRise"]))
check("T2.3 不误判先铺量再提排名", tr2["coverBeforeRank"] is False, str(tr2))
check("T2.4 轨迹分 = 0", ET.trajectory_score(tr2) == 0, str(ET.trajectory_score(tr2)))

# ── T3：覆盖扩张但名次回落 → 准入剔除 ────────────────────────────────
print()
print("[T3] 覆盖扩张但等效名次显著回落，必须被轨迹闸门剔除")
collapse = {
    "2026-11-21": day(["x"] * 5, 5.0),
    "2026-11-22": day(["x"] * 5, 5.0),
    "2026-11-23": day(["x"] * 10, 30.0),
    "2026-11-24": day(["x"] * 20, 60.0),
    "2026-11-25": day(["x"] * 30, 90.0),
}
tr3 = ET.trajectory_features(collapse, WINDOW, EXP)
check("T3.1 rankRise <= -10", tr3["rankRise"] <= ET.TRAJECTORY_RANK_COLLAPSE, str(tr3["rankRise"]))
check("T3.2 qualified=false", tr3["qualified"] is False, str(tr3))
check("T3.3 有明确剔除原因", "名次" in str(tr3["disqualifyReason"]), str(tr3["disqualifyReason"]))
check("T3.4 未合格轨迹不得拿分", ET.trajectory_score(tr3) == 0, str(ET.trajectory_score(tr3)))
check("T3.5 shape = 覆盖扩张但名次回落", tr3["shape"] == "覆盖扩张但名次回落", tr3["shape"])

# ── T4：断档重回 ─────────────────────────────────────────────────────
print()
print("[T4] 稳定窗口内「在榜 → 掉榜 → 回榜」必须识别")
reentry = {
    "2026-11-21": day(["us"], 20.0),
    "2026-11-22": day(["us"], 20.0),
    "2026-11-23": day([], None),
    "2026-11-24": day(["us", "jp"], 15.0),
    "2026-11-25": day(["us", "jp", "de"], 10.0),
}
tr4 = ET.trajectory_features(reentry, WINDOW, EXP)
check("T4.1 reentryDetected=true", tr4["reentryDetected"] is True, str(tr4))
check("T4.2 记录掉榜日期", "2026-11-23" in tr4["reentryDates"], str(tr4["reentryDates"]))
check("T4.3 轨迹合格", tr4["qualified"] is True, str(tr4["disqualifyReason"]))
check("T4.4 断档重回拿到加分", ET.trajectory_score(tr4) >= 2, str(ET.trajectory_score(tr4)))

# ── T5：观测不足 ─────────────────────────────────────────────────────
print()
print("[T5] 稳定窗口观测不足与未合格轨迹")
sparse = {
    "2026-11-21": day([], None),
    "2026-11-22": day(["us"], 20.0),
    "2026-11-23": day([], None),
    "2026-11-24": day([], None),
    "2026-11-25": day([], None),
}
tr5 = ET.trajectory_features(sparse, WINDOW, EXP)
check("T5.1 观测不足时 qualified=false", tr5["qualified"] is False, str(tr5))
check("T5.2 观测不足时记录原因", bool(tr5["disqualifyReason"]), str(tr5["disqualifyReason"]))
check("T5.3 观测不足时 0 分", ET.trajectory_score(tr5) == 0, str(ET.trajectory_score(tr5)))
check("T5.4 None 轨迹 0 分", ET.trajectory_score(None) == 0)

print()
print("通过 %d / 失败 %d" % (len(PASSED), len(FAILED)))
if FAILED:
    for name, detail in FAILED:
        print("  - %s: %s" % (name, detail))
    sys.exit(1)
print("✅ P0-2 逐日轨迹测试通过")
