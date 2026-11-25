#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P1-3：回测**召回率 / 提前发现天数**，不再只报池内 AUC。

🔴 为什么要补这两个指标
────────────────────────────────────────────────────────────────
既有回测（backtest_true_opportunity / backtest_chart_weight）回答的是
「**已入选候选里谁更好**」——AUC、存活率、假阳率全是池内排序指标。
它们无法回答审查提出的关键问题：
  「从榜单变化里发现新机会」这套准入闸门，**会不会把真机会漏在门外**？

本脚本把分母换成「事后被证明是真机会的全部 App」：

  U(t) = t 日当日在榜、且 D+14 满足「存活 + 覆盖国数增加 + 名次未大跌」的 App
  C(t) = t 日生产准入闸门会放进池子的 App
  recall(t) = |U(t) ∩ C(t)| / |U(t)|
  lift(t)   = recall(t) / (|C(t)| / |t 日全量在榜 App|)   ← 相对随机同规模池的富集倍数
  earlyWarningDays = (t + H) − 该 App 首次进入 C 的日期

🔴 口径与边界（必须写清楚，否则数字没有意义）
────────────────────────────────────────────────────────────────
· 「真机会」沿用项目既有定义 = spread + survived + 不掉队，
  **不是**「还能升多少名次」（peak_tier_up 对已 Top10 恒 0%，会惩罚最优候选）。
· C(t) 用生产闸门的可观测等价定义：当日在榜国数 ≥ MIN_LIVE_NCC、
  扩容后窗口内**净新增**国家 ≥3（见 net_added_ccs：当日在榜 − 基线日前曾在榜，
  不再是 Σ(当日−前一日)——旧口径把回榜重复计入，召回率虚高）、轨迹闸门通过。
  生产扫描还要求首现/新市场首登命中。⚠️ 「净新增 ≥3」与「通过新鲜度闸门」
  **不是无条件等价**（11-26 实测）：R2 的 `chartDays>10` 一刀切曾把净新增 29 国的
  TypeDraw 清空。R2 加第二条路径（chartDays ≥ 0.5×releaseDays，上架后一直在榜的新品）
  之后，对 releaseDays ≤365 的新品两者才重新等价；releaseDays>365 的老品不在此列——
  本回测的 C(t) 未建模该边界，故 recall 仍是**上界**。
· **规模筛（大厂/评分数）未建模** → 本回测的 recall 是生产召回率的**上界**。
· 首现日期在有限 warmup 窗口内计算；窗口之前就存在的 App 一律视为老品，
  这对「是否落在 10 天新鲜窗内」的判定没有影响。
· 采集扩容日不作为测试日，也不计入新增国家（与生产一致）。

🔴 内存纪律（项目已因内存停摆 5 次）
────────────────────────────────────────────────────────────────
· 只加载 [首测试日-warmup, 末测试日+horizon] 的快照，绝不一次性吃 3.2G。
· 每份快照解析完立即 del；只保留 ccs / bestRank / name 三个字段。
· 生产机自动装 mem_guard（RLIMIT_AS + RSS 自尽），并用 ionice/nice 跑。
· 用法（服务器）：
    ionice -c 3 nice -n 15 python3 backtest_emergence_recall.py --days 20
"""
from __future__ import annotations

import argparse
import datetime
import gc
import glob
import json
import os
import re
import statistics
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import opportunity_contract as contract  # noqa: E402
import emergence_trajectory as ET  # noqa: E402  （轨迹阈值唯一出处）

DATA = os.path.join(BASE, "data")
OUT = os.path.join(BASE, "recall_backtest.json")
HORIZON_DEFAULT = 14
WINDOW_DEFAULT = 10
WARMUP_DEFAULT = 20
MIN_SPREAD = 3          # 生产真扩散判据：扩容后新增国家数 ≥3
ALIVE_RANK = 100
FP_SLIDE = 20

# 🔴 服务器侧自动装内存护栏（本机调试不装，避免 RLIMIT_AS 干扰）
if os.path.isdir("/www/wwwroot/opening"):
    import mem_guard  # noqa: E402
    mem_guard.install(limit_mb=1200)


# ══════════════════════════════════════════════════════════════════════
# 数据层：有界加载（与 load_all_series 的全量加载不同）
# ══════════════════════════════════════════════════════════════════════
def _date_of(path):
    m = re.search(r"_(\d{8})_", os.path.basename(path))
    if not m:
        return None
    ds = m.group(1)
    return "%s-%s-%s" % (ds[:4], ds[4:6], ds[6:])


def load_by_day(start, end, data_dir=DATA):
    """只加载 [start, end] 的快照，返回 {date: {aid: {ccs, bestRank, name}}}。

    🔴 每份快照用完立即释放，绝不保留 charts 列表。
    """
    by_day = {}
    n_files = 0
    for p in sorted(glob.glob(os.path.join(data_dir, "snapshot_*.json"))):
        d = _date_of(p)
        if d is None or d < start or d > end:
            continue
        m = re.match(r"snapshot_([a-z]{2})_(free|paid|grossing)_",
                     os.path.basename(p))
        if not m:
            continue
        cc = m.group(1)
        try:
            with open(p, encoding="utf-8") as f:
                charts = json.load(f).get("charts", [])
        except Exception:
            continue
        slot = by_day.setdefault(d, {})
        for r in charts:
            aid = str(r.get("app_id") or "")
            rk = r.get("rank")
            if not aid or rk is None:
                continue
            rec = slot.get(aid)
            if rec is None:
                rec = {"ccs": set(), "bestRank": 999, "name": r.get("name")}
                slot[aid] = rec
            rec["ccs"].add(cc)
            if rk < rec["bestRank"]:
                rec["bestRank"] = rk
            if not rec["name"]:
                rec["name"] = r.get("name")
        del charts
        n_files += 1
        if n_files % 500 == 0:
            gc.collect()
    return by_day, n_files


def compute_first_seen(by_day):
    """每个 App 在已加载窗口内的首次出现日（窗口前存在的即视为老品）。"""
    first = {}
    for d in sorted(by_day):
        for aid in by_day[d]:
            if aid not in first:
                first[aid] = d
    return first


# ══════════════════════════════════════════════════════════════════════
# 纯计算层（可被单元测试注入合成 by_day）
# ══════════════════════════════════════════════════════════════════════
def _d(s):
    return datetime.date.fromisoformat(s)


def window_dates(by_day, t, window):
    """t 及之前 window-1 天的、确实有数据的日期（升序）。"""
    td = _d(t)
    out = []
    for k in range(window - 1, -1, -1):
        d = (td - datetime.timedelta(days=k)).isoformat()
        if d in by_day:
            out.append(d)
    return out


def stable_dates(by_day, t, window):
    """可比窗口日期（升序）。

    🔴 若扩容日落在窗口内，只保留扩容后的日期（生产 postExpansionAddedCcs 口径）；
       若窗口整体在扩容之前（早期历史日），则整窗都可比 —— 否则 20 个测试日
       会全部落在 11-21 之前，稳定窗口恒空、召回率恒 0，回测作废。
    """
    days = window_dates(by_day, t, window)
    exp_hits = [d for d in days if d in contract.EXPANSION_DAYS]
    if exp_hits:
        cutoff = max(exp_hits)
        return [d for d in days if d > cutoff]
    return [d for d in days if d not in contract.EXPANSION_DAYS]


def post_expansion_added(by_day, aid, t, window):
    """扩容后稳定窗口的**净新增国家数**（生产 postExpansionAddedCcs 口径）。

    🔴 R1（11-26 整改）：与 verify_diffusion.net_new_after_expansion 同公式。
    旧口径 Σ(当日−前一日) 会把掉榜又回榜的国家重复计入 → 回测召回率虚高、
    与生产判据脱节。净新增 = 当日在榜 − 基线日前曾在榜的国家。

    🔴 基线日选择（与生产 base_day 完全一致，否则早期历史日回测作废）：
      · 窗口内有扩容日 → 基线 = 扩容日（pre_seen 覆盖扩容日及之前，扩容日补采算已知）
      · 窗口内无扩容日 → 基线 = 窗口首日（pre_seen 只覆盖首日，之后新增的都是扩散）
    ⚠️ 曾踩坑：无扩容日时若把 pre_seen 覆盖整个窗口（含 t 日本身），
      会把所有真扩散抹成 0 → 20 个测试日召回率恒 0 → 回测完全作废。
    """
    days = window_dates(by_day, t, window)
    if len(days) < 2:
        return 0, 0
    exp = contract.EXPANSION_DAYS
    exp_in_win = [d for d in days if d in exp]
    cutoff = max(exp_in_win) if exp_in_win else days[0]
    pre_seen = set()
    for d in days:
        if d > cutoff:
            break
        rec = by_day[d].get(aid)
        if rec:
            pre_seen |= set(rec["ccs"])
    rec_t = by_day.get(t, {}).get(aid)
    today = set(rec_t["ccs"]) if rec_t else set()
    stable = stable_dates(by_day, t, window)
    return len(today - pre_seen), len(stable)


def trajectory_gate(by_day, aid, t, window):
    """生产轨迹闸门的可观测等价：稳定窗口观测 ≥2 天 + 名次未大幅回落。"""
    days = stable_dates(by_day, t, window)
    obs = [d for d in days if aid in by_day[d]]
    if len(obs) < ET.TRAJECTORY_MIN_STABLE_OBS:
        return False, "stable_obs_lt_2"
    first_rank = by_day[obs[0]][aid]["bestRank"]
    last_rank = by_day[obs[-1]][aid]["bestRank"]
    first_ncc = len(by_day[obs[0]][aid]["ccs"])
    last_ncc = len(by_day[obs[-1]][aid]["ccs"])
    rise = first_rank - last_rank          # 正 = 名次变好
    if last_ncc > first_ncc and rise <= ET.TRAJECTORY_RANK_COLLAPSE:
        return False, "rank_collapse"
    return True, None


def candidate_pool(by_day, t, params):
    """C(t)：t 日生产准入闸门会放进池子的 App 集合。"""
    window = params["window"]
    pool = set()
    for aid, rec in (by_day.get(t) or {}).items():
        if rec["bestRank"] > ALIVE_RANK:
            continue
        if len(rec["ccs"]) < contract.MIN_LIVE_NCC:
            continue
        added, _ = post_expansion_added(by_day, aid, t, window)
        if added < MIN_SPREAD:
            continue
        ok, _ = trajectory_gate(by_day, aid, t, window)
        if not ok:
            continue
        pool.add(aid)
    return pool


def horizon_crosses_expansion(t, horizon_date):
    """验证窗是否横跨采集扩容日。

    🔴 11-25 实测：t=11-07 的 D+14 落在 11-21（17 国→63 国），
       所有 App 的覆盖国数一次性暴涨 → 「真机会」从 ~200 假涨到 ~1060。
       这不是扩散，是补采。跨扩容日的验证窗必须整段作废。
    """
    if not horizon_date:
        return False
    lo = _d(t)
    hi = _d(horizon_date)
    return any(lo <= _d(e) <= hi for e in contract.EXPANSION_DAYS)


def find_horizon_date(by_day, t, horizon, tolerance=3):
    td = _d(t) + datetime.timedelta(days=horizon)
    for k in range(0, tolerance + 1):
        d = (td + datetime.timedelta(days=k)).isoformat()
        if d in by_day:
            return d
    return None


def is_true_opportunity(by_day, aid, t, horizon):
    """U(t) 判定：存活 + 覆盖国数增加 + 名次未大跌。"""
    hd = find_horizon_date(by_day, t, horizon)
    if not hd or horizon_crosses_expansion(t, hd):
        return False, None
    r0 = (by_day.get(t) or {}).get(aid)
    r1 = (by_day.get(hd) or {}).get(aid)
    if not r0:
        return False, None
    if not r1 or r1["bestRank"] > ALIVE_RANK:
        return False, None
    if len(r1["ccs"]) <= len(r0["ccs"]):
        return False, None
    if r1["bestRank"] > r0["bestRank"] + FP_SLIDE:
        return False, None
    return True, {"horizonDate": hd,
                  "nccFrom": len(r0["ccs"]), "nccTo": len(r1["ccs"]),
                  "rankFrom": r0["bestRank"], "rankTo": r1["bestRank"]}


def classify_miss(by_day, aid, t, params, first_seen):
    """U(t) 里没被 C(t) 捕获的 App，按生产闸门逐条归因。"""
    rec = (by_day.get(t) or {}).get(aid)
    if not rec:
        return "unknown"
    if len(rec["ccs"]) < contract.MIN_LIVE_NCC:
        return "low_live_ncc"
    added, stable_len = post_expansion_added(by_day, aid, t, params["window"])
    ok, why = trajectory_gate(by_day, aid, t, params["window"])
    if not ok:
        return "trajectory_" + (why or "unknown")
    if added < MIN_SPREAD:
        fs = first_seen.get(aid)
        if fs and (_d(t) - _d(fs)).days >= params["window"]:
            return "too_old_no_recent_spread"
        return "no_recent_spread"
    return "unknown"


def evaluate(by_day, test_dates, params):
    """逐测试日算召回 / 富集 / 提前发现天数。纯函数，可注入合成数据。"""
    horizon = params["horizon"]
    first_seen = compute_first_seen(by_day)
    first_entry = {}      # aid -> 首次进入 C 的日期
    day_rows = []
    excluded_dates = []
    missed_all = {}
    early_warnings = []
    captured_all = 0
    universe_all = 0
    pool_all = 0
    live_all = 0

    for t in test_dates:
        if t in contract.EXPANSION_DAYS:
            excluded_dates.append({"date": t, "reason": "expansion_day"})
            continue
        hd = find_horizon_date(by_day, t, horizon)
        if horizon_crosses_expansion(t, hd):
            excluded_dates.append({"date": t, "reason": "horizon_crosses_expansion",
                                   "horizonDate": hd})
            continue
        live = by_day.get(t) or {}
        live_ids = {a for a, r in live.items() if r["bestRank"] <= ALIVE_RANK}
        C = candidate_pool(by_day, t, params)
        for aid in C:
            if aid not in first_entry:
                first_entry[aid] = t
        U = set()
        for aid in live_ids:
            ok, _ = is_true_opportunity(by_day, aid, t, horizon)
            if ok:
                U.add(aid)
        hit = U & C
        recall = len(hit) / len(U) if U else None
        base = len(C) / len(live_ids) if live_ids else 0
        lift = (recall / base) if (recall is not None and base > 0) else None
        for aid in hit:
            lead = (_d(t) - _d(first_entry[aid])).days
            early_warnings.append(lead + horizon)
        for aid in (U - C):
            why = classify_miss(by_day, aid, t, params, first_seen)
            missed_all[why] = missed_all.get(why, 0) + 1

        day_rows.append({
            "date": t, "live": len(live_ids), "pool": len(C),
            "universe": len(U), "captured": len(hit),
            "recall": round(recall, 4) if recall is not None else None,
            "precision": round(len(hit) / len(C), 4) if C else None,
            "lift": round(lift, 2) if lift is not None else None,
        })
        live_all += len(live_ids)
        pool_all += len(C)
        universe_all += len(U)
        captured_all += len(hit)

    valid = [r for r in day_rows if r["recall"] is not None]
    return {
        "params": dict(params),
        "testDates": test_dates,
        "excludedDates": excluded_dates,
        "dayRows": day_rows,
        "summary": {
            "days": len(valid),
            "liveTotal": live_all,
            "poolTotal": pool_all,
            "universeTotal": universe_all,
            "capturedTotal": captured_all,
            "recall": round(captured_all / universe_all, 4) if universe_all else None,
            "recallMedian": round(statistics.median([r["recall"] for r in valid]), 4) if valid else None,
            "liftMedian": round(statistics.median([r["lift"] for r in valid if r["lift"] is not None]), 2)
                          if any(r["lift"] is not None for r in valid) else None,
            "earlyWarningDaysMedian": statistics.median(early_warnings) if early_warnings else None,
            "earlyWarningDaysMean": round(statistics.mean(early_warnings), 2) if early_warnings else None,
            "earlyWarningSamples": len(early_warnings),
        },
        "missedBreakdown": dict(sorted(missed_all.items(), key=lambda kv: -kv[1])),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=20, help="测试日数量（默认 20）")
    ap.add_argument("--horizon", type=int, default=HORIZON_DEFAULT)
    ap.add_argument("--window", type=int, default=WINDOW_DEFAULT)
    ap.add_argument("--warmup", type=int, default=WARMUP_DEFAULT)
    ap.add_argument("--out", default=OUT)
    args = ap.parse_args()

    params = {"horizon": args.horizon, "window": args.window,
              "warmup": args.warmup, "minSpread": MIN_SPREAD,
              "minLiveNcc": contract.MIN_LIVE_NCC}

    all_dates = sorted({_date_of(p) for p in glob.glob(os.path.join(DATA, "snapshot_*.json"))}
                       - {None})
    if len(all_dates) < args.warmup + args.horizon + 2:
        raise SystemExit("可用日期不足，无法回测")
    # 末测试日必须留出 horizon 天验证窗
    latest_usable = (_d(all_dates[-1]) - datetime.timedelta(days=args.horizon)).isoformat()
    candidates = [d for d in all_dates if d <= latest_usable]
    test_dates = candidates[-args.days:]
    start = (_d(test_dates[0]) - datetime.timedelta(days=args.warmup)).isoformat()
    end = all_dates[-1]

    print("[load] 日期范围 %s → %s；测试日 %d 个（%s → %s）"
          % (start, end, len(test_dates), test_dates[0], test_dates[-1]), flush=True)
    by_day, n_files = load_by_day(start, end)
    print("[load] %d 份快照 → %d 天数据；App 日记录 %d 条"
          % (n_files, len(by_day), sum(len(v) for v in by_day.values())), flush=True)

    result = evaluate(by_day, test_dates, params)
    s = result["summary"]
    print("\n" + "=" * 72)
    print("P1-3 召回率 / 提前发现天数回测")
    print("=" * 72)
    print("测试日 %d（剔除 %d 个：扩容日/验证窗跨扩容日）| 当日全量在榜 %d | 准入池 %d | 事后真机会 %d | 捕获 %d"
          % (s["days"], len(result["excludedDates"]), s["liveTotal"],
             s["poolTotal"], s["universeTotal"], s["capturedTotal"]))
    if result["excludedDates"]:
        print("剔除明细：%s" % ", ".join(
            "%s(%s)" % (x["date"], x["reason"]) for x in result["excludedDates"]))
    print("总体召回率 %.1f%% | 逐日中位数 %.1f%% | 相对随机池富集 %.2f×"
          % ((s["recall"] or 0) * 100, (s["recallMedian"] or 0) * 100,
             s["liftMedian"] or 0))
    print("提前发现天数：中位 %s 天 / 均值 %s 天（样本 %d，= 机会确认日 - 首次入池日）"
          % (s["earlyWarningDaysMedian"], s["earlyWarningDaysMean"],
             s["earlyWarningSamples"]))
    print("\n漏掉的真机会归因：")
    for k, v in result["missedBreakdown"].items():
        print("  %-32s %d" % (k, v))
    print("\n逐日（尾部 8 天）：")
    print("  %-12s %8s %8s %9s %9s %8s %8s" %
          ("日期", "在榜", "入池", "真机会", "捕获", "召回%", "富集×"))
    for r in result["dayRows"][-8:]:
        print("  %-12s %8d %8d %9d %9d %8s %8s" %
              (r["date"], r["live"], r["pool"], r["universe"], r["captured"],
               "-" if r["recall"] is None else round(r["recall"] * 100, 1),
               "-" if r["lift"] is None else r["lift"]))

    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    print("\n→ %s" % args.out)


if __name__ == "__main__":
    main()
