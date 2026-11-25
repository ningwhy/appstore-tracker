#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P0-2：把「逐日名次 / 覆盖国数序列」变成可测试的新涌现轨迹特征。

🔴 为什么单独成模块
─────────────────────────────────────────────────────────────
审查裁定（11-25）：项目有 90 天 Top100 日频快照和精确的单 App history，
但发现链路只按「当日截面」打分，逐日 rank 序列只用于展示。
本模块把逐日序列提炼成四类可解释信号，接入新涌现管线的准入与打分：

  1. 爬升速度 rankRiseSpeed      = 首日等效名次 - 末日等效名次 / 跨度天数
  2. 覆盖扩散 coverageSpeed      = 末日国家数 - 首日国家数 / 跨度天数
  3. 先铺量再提排名              = 前半段覆盖增长 + 后半段名次改善
  4. 断档重回 reentryDetected    = 稳定窗口内「在榜 → 掉榜 → 回榜」

🔴 扩容日隔离：features 只在「扩容后稳定窗口」计算。
   11-21 从 17 国扩到 63 国，当天 0→37 国是补采，不是扩散。
"""
from __future__ import annotations

import os
import sys
from datetime import date

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import opportunity_contract as contract  # noqa: E402

TRAJECTORY_MIN_STABLE_OBS = 2
TRAJECTORY_RANK_COLLAPSE = -10.0
TRAJECTORY_MAX_SCORE = 15

# 🔴 P1-2：与 verify_diffusion.py / scan_new_emergence.py 共用唯一出处；
#    调用方可显式传 expansion_days，本值只是兜底。
DEFAULT_EXPANSION_DAYS = set(contract.EXPANSION_DAYS)


def _ncc(daily, day):
    return len((daily.get(day) or {}).get("ccs") or [])


def _wrank(daily, day):
    v = (daily.get(day) or {}).get("wRank")
    return float(v) if isinstance(v, (int, float)) and v > 0 else None


def _present(daily, day):
    rec = daily.get(day) or {}
    return bool(rec.get("present")) and bool(rec.get("ccs"))


def _span_days(first_day, last_day, fallback):
    try:
        return max(1, (date.fromisoformat(last_day) - date.fromisoformat(first_day)).days)
    except Exception:
        return max(1, int(fallback))


def trajectory_features(daily, window, expansion_days=None):
    """从 verify_diffusion 的 daily 索引提炼轨迹特征。

    daily: {date: {"ccs": [...], "wRank": float|None, "present": bool}}
    window: 有序日期列表
    expansion_days: 采集扩容日集合；只取 max(expansion_days) 之后的日期算稳定窗口。
    """
    daily = daily or {}
    window = [str(d) for d in (window or [])]
    exp = set(expansion_days if expansion_days is not None else DEFAULT_EXPANSION_DAYS)
    stable_from = max(exp) if exp else None
    if stable_from:
        stable_days = [d for d in window if d > stable_from]
        stable_window = bool(stable_days)
        if not stable_days:
            stable_days = window[:]
    else:
        stable_days = window[:]
        stable_window = bool(stable_days)

    obs_days = [d for d in stable_days if _present(daily, d)]
    base = {
        "stableWindow": stable_window,
        "stableFrom": stable_from,
        "stableDays": [stable_days[0], stable_days[-1]] if stable_days else [],
        "stableDayCount": len(stable_days),
        "observations": len(obs_days),
        "firstObserved": obs_days[0] if obs_days else None,
        "lastObserved": obs_days[-1] if obs_days else None,
        "firstWRank": None,
        "lastWRank": None,
        "firstNcc": 0,
        "lastNcc": 0,
        "rankRise": 0.0,
        "rankRiseSpeed": 0.0,
        "coverageGrowth": 0,
        "coverageSpeed": 0.0,
        "earlyCoverageGain": 0,
        "lateRankRise": 0.0,
        "coverBeforeRank": False,
        "reentryDetected": False,
        "reentryDates": [],
        "shape": "平稳/数据不足",
        "qualified": False,
        "disqualifyReason": None,
    }
    if not stable_window:
        base["disqualifyReason"] = "无扩容后稳定窗口"
        return base
    if len(obs_days) < TRAJECTORY_MIN_STABLE_OBS:
        base["disqualifyReason"] = f"稳定窗口在榜观测不足 {TRAJECTORY_MIN_STABLE_OBS} 天"
        return base

    first_day, last_day = obs_days[0], obs_days[-1]
    first_w = _wrank(daily, first_day)
    last_w = _wrank(daily, last_day)
    first_ncc = _ncc(daily, first_day)
    last_ncc = _ncc(daily, last_day)
    span = _span_days(first_day, last_day, len(stable_days) - 1)

    rank_rise = round((first_w - last_w), 2) if first_w is not None and last_w is not None else 0.0
    coverage_growth = int(last_ncc - first_ncc)

    # 前半段铺量、后半段提排名：用重叠中点避免 4 天窗口被切成 2+2 后没有后半段趋势。
    half = max(2, len(stable_days) // 2)
    early = stable_days[:half]
    late = stable_days[half - 1:]
    early_gain = _ncc(daily, early[-1]) - _ncc(daily, early[0]) if early else 0
    late_ranks = [(d, _wrank(daily, d)) for d in late]
    late_ranks = [(d, w) for d, w in late_ranks if w is not None]
    late_rise = round(late_ranks[0][1] - late_ranks[-1][1], 2) if len(late_ranks) >= 2 else 0.0
    cover_before_rank = early_gain >= 3 and late_rise >= 5

    # 断档重回：稳定窗口内出现过「在榜 → 不在榜 → 再次在榜」。
    reentry_dates = []
    seen = False
    for i, d in enumerate(stable_days):
        if _present(daily, d):
            seen = True
        elif seen and any(_present(daily, x) for x in stable_days[i + 1:]):
            reentry_dates.append(d)

    if cover_before_rank:
        shape = "先铺量再提排名"
    elif rank_rise > 0 and coverage_growth > 0:
        shape = "同步扩散"
    elif rank_rise > 0:
        shape = "名次先动"
    elif rank_rise <= TRAJECTORY_RANK_COLLAPSE and coverage_growth > 0:
        shape = "覆盖扩张但名次回落"
    elif reentry_dates:
        shape = "断档重回"
    else:
        shape = "平稳/数据不足"

    qualified = True
    reason = None
    if rank_rise <= TRAJECTORY_RANK_COLLAPSE and coverage_growth > 0:
        qualified = False
        reason = "覆盖扩张但等效名次显著回落（≥10 位）"

    base.update({
        "firstWRank": first_w,
        "lastWRank": last_w,
        "firstNcc": first_ncc,
        "lastNcc": last_ncc,
        "rankRise": rank_rise,
        "rankRiseSpeed": round(rank_rise / span, 2),
        "coverageGrowth": coverage_growth,
        "coverageSpeed": round(coverage_growth / span, 2),
        "earlyCoverageGain": early_gain,
        "lateRankRise": late_rise,
        "coverBeforeRank": cover_before_rank,
        "reentryDetected": bool(reentry_dates),
        "reentryDates": reentry_dates,
        "shape": shape,
        "qualified": qualified,
        "disqualifyReason": reason,
    })
    return base


def trajectory_score(tr):
    """轨迹加分 0–15：爬升速度 6 + 覆盖速度 4 + 先铺量 3 + 断档重回 2。"""
    tr = tr or {}
    if not tr.get("qualified"):
        return 0
    s = 0
    rs = float(tr.get("rankRiseSpeed") or 0)
    cs = float(tr.get("coverageSpeed") or 0)
    if rs >= 5:
        s += 6
    elif rs >= 2:
        s += 4
    elif rs > 0:
        s += 2
    if cs >= 3:
        s += 4
    elif cs >= 1:
        s += 2
    elif cs > 0:
        s += 1
    if tr.get("coverBeforeRank"):
        s += 3
    if tr.get("reentryDetected"):
        s += 2
    return min(TRAJECTORY_MAX_SCORE, s)
