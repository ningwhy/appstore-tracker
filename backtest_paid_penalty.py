#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""【回测】R4 付费降权档位 —— paid+grossing（无 free）到底该罚多少
==========================================================================
来源：emergence_upgrade_plan.md §R4：「-4 的取值不能拍脑袋：先用历史快照回测
paid+grossing 双榜来源候选的 D+14 覆盖跌幅，与纯 free / 纯 paid 对照，按实测
差距定档（0/-4/-8）。回测通过才上线。」

⚠️ 计划文档写的是用 backtest_chart_weight.py —— 那是给 true_opportunity 的
   market_tiers.CHART_WEIGHT（榜型权重 0.60/0.72/0.85）定档的，与 emergence
   的 score_emergence.paid_penalty 不是一回事。真正能回答这个问题的是
   emergence 自己的回测（backtest_emergence_recall），它跑的是生产同款闸门 +
   D+14 真机会判定。本脚本复用它的全部纯函数，只补「按榜型分组」这一刀。

═══ 问题定义 ════════════════════════════════════════════════════════════
  对每个测试日 t，取 C(t) = 生产准入闸门放进的候选池（与 recall 回测同定义）。
  按 score_emergence.paid_penalty 的**同一分组键**把 C(t) 切成三组：
      G_free   = {"free"}            含 free 的（penalty=0）
      G_pg     = paid ∈ charts 且 free ∉ charts（提案 -4，其中纯 paid 现行 -8）
      再把 G_pg 拆成 G_paid_only（=={"paid"}）与 G_paid_grossing（含 grossing）
  对每组算：
      hit_rate_g = |C_g ∩ U(t)| / |C_g|     D+14 被证明是真机会的比例
      lift_g     = hit_rate_g / hit_rate_all 相对全体候选的富集倍数
      spread_med = 该组 D+14 覆盖国数增量的中位数（「扩散力」）
      survived_g = D+14 仍在榜（bestRank≤100）的比例（「存活」，独立于扩散）

═══ 怎么读结果 → 定档 ════════════════════════════════════════════════════
  penalty 是绝对分数，不是倍数，所以不能从 lift 直接换算。本脚本给的是
  **相对位置**：G_paid_grossing 的 lift 落在 G_free（不罚 = 0）和 G_paid_only
  （-8）之间哪里 → 线性插值得建议值。最终档位看三件事：
    ① 样本量：某组候选总数 < MIN_GROUP_N → 该组数字不可信，不下结论
    ② 方向：若 G_paid_grossing 的 lift ≥ G_free → 该组不该罚（建议 0）
             若 ≤ G_paid_only                → 该组该重罚（建议 -8）
    ③ 一致性：逐日 lift 的方向是否稳定（看 sign_consistency）

🔴 AUC/lift 方向铁律：hit_rate 越大越好。lift < 1 = 这组比全体差。
🔴 内存纪律：与 recall 回测同款——只加载需要的日期范围、每份快照解析完即 del、
   生产机装 mem_guard。每个 App 多存一个 ≤3 元素的榜型 set，内存增量可忽略。

用法（服务器）：
  ionice -c 3 nice -n 15 python3 backtest_paid_penalty.py --days 20
  python3 backtest_paid_penalty.py --days 20 --out paid_penalty_backtest.json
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
import backtest_emergence_recall as R  # noqa: E402  复用全部纯函数

DATA = R.DATA
OUT = os.path.join(BASE, "paid_penalty_backtest.json")
# 某组候选总数低于此 → 数字不下结论（分组回测最怕小样本假显著）
MIN_GROUP_N = 30
# 建议档位的三档候选（与 score_emergence.paid_penalty 一致）
PENALTY_NONE = 0
PENALTY_HEAVY = -8


def _production_penalty(charts) -> int:
    """读生产当前档位：有 score_emergence.paid_penalty 就用（唯一出处），
    没有就返回 None。🔴 回测不能依赖「被回测的新版本」才能跑完——
    「回测通过才上线」若要求先上线新代码才能回测，就是先有鸡还是先有蛋。
    服务器上跑时 score_emergence 往往还是旧版（-8 if paid-only else 0）。"""
    try:
        import score_emergence as S
        if hasattr(S, "paid_penalty"):
            return int(S.paid_penalty(charts))
    except Exception:
        pass
    # 旧版语义（R4 之前）：只罚 paid 独占
    return -8 if set(charts or []) == {"paid"} else 0


# ── 加载（带榜型）────────────────────────────────────────────────────────
def load_by_day_with_types(start, end, data_dir=DATA):
    """同 R.load_by_day，但每条记录多存 types（榜型集合）。"""
    by_day = {}
    n_files = 0
    for p in sorted(glob.glob(os.path.join(data_dir, "snapshot_*.json"))):
        d = R._date_of(p)
        if d is None or d < start or d > end:
            continue
        m = re.match(r"snapshot_([a-z]{2})_(free|paid|grossing)_", os.path.basename(p))
        if not m:
            continue
        cc, typ = m.group(1), m.group(2)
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
                rec = {"ccs": set(), "bestRank": 999, "name": r.get("name"), "types": set()}
                slot[aid] = rec
            rec["ccs"].add(cc)
            rec["types"].add(typ)
            if rk < rec["bestRank"]:
                rec["bestRank"] = rk
            if not rec["name"]:
                rec["name"] = r.get("name")
        del charts
        n_files += 1
        if n_files % 500 == 0:
            gc.collect()
    return by_day, n_files


# ── 分组 ─────────────────────────────────────────────────────────────────
def group_key(types) -> str:
    """与 S.paid_penalty 的判定同一套条件，只是返回组名而不是分值。"""
    ch = set(types or [])
    if "free" in ch:
        return "free"                      # penalty 0
    if ch == {"paid"}:
        return "paid_only"                 # penalty -8
    if "paid" in ch:
        return "paid_grossing"             # paid 无 free（实测全是 paid+grossing）：提案 -4 档 ← 本回测要定的那档
                                           # 结论：否决。paid_only lift 0.99 与 free 无差，-4 不上线，生产返回 0
    return "other"                         # 纯 grossing：生产里 penalty=0，单独看


# ── 主评估（纯函数，可注入合成数据）─────────────────────────────────────
def evaluate_groups(by_day, test_dates, params):
    horizon = params["horizon"]
    acc = {}            # group -> {"n": , "hit": , "survived": , "spreads": []}
    per_day = []        # 逐日各组的 (n, hit)，用于方向一致性检验
    total_n = total_hit = 0
    excluded = []

    def slot(g):
        return acc.setdefault(g, {"n": 0, "hit": 0, "survived": 0, "spreads": []})

    for t in test_dates:
        if t in contract.EXPANSION_DAYS:
            excluded.append({"date": t, "reason": "expansion_day"})
            continue
        hd = R.find_horizon_date(by_day, t, horizon)
        if R.horizon_crosses_expansion(t, hd):
            excluded.append({"date": t, "reason": "horizon_crosses_expansion", "horizonDate": hd})
            continue
        C = R.candidate_pool(by_day, t, params)
        day_g = {}
        for aid in C:
            rec0 = by_day[t][aid]
            g = group_key(rec0.get("types"))
            s = slot(g)
            s["n"] += 1
            total_n += 1
            dg = day_g.setdefault(g, [0, 0])
            dg[0] += 1
            ok, info = R.is_true_opportunity(by_day, aid, t, horizon)
            if ok:
                s["hit"] += 1
                total_hit += 1
                dg[1] += 1
                s["spreads"].append(info["nccTo"] - info["nccFrom"])
            # 存活独立看：D+14 仍在榜（不论扩散）
            r1 = (by_day.get(hd) or {}).get(aid) if hd else None
            if r1 and r1["bestRank"] <= R.ALIVE_RANK:
                s["survived"] += 1
        per_day.append({"date": t, "groups": day_g})

    hit_rate_all = total_hit / total_n if total_n else None
    groups = {}
    for g, s in acc.items():
        hr = s["hit"] / s["n"] if s["n"] else None
        groups[g] = {
            "n": s["n"], "hit": s["hit"],
            "hitRate": round(hr, 4) if hr is not None else None,
            "lift": round(hr / hit_rate_all, 3) if (hr is not None and hit_rate_all) else None,
            "survivedRate": round(s["survived"] / s["n"], 4) if s["n"] else None,
            "spreadMedian": statistics.median(s["spreads"]) if s["spreads"] else None,
            "credible": s["n"] >= MIN_GROUP_N,
        }
    # 逐日方向一致性：G_pg 的 hit_rate 低于 G_free 的天数占比（只在两组当日都有样本时计）
    sign = {"pg_below_free": 0, "pg_above_free": 0, "pg_below_paidonly": 0, "pg_above_paidonly": 0, "days": 0}
    for row in per_day:
        f = row["groups"].get("free"); pg = row["groups"].get("paid_grossing"); po = row["groups"].get("paid_only")
        if pg and pg[0]:
            if f and f[0]:
                sign["days"] += 1
                if pg[1] / pg[0] < f[1] / f[0]:
                    sign["pg_below_free"] += 1
                elif pg[1] / pg[0] > f[1] / f[0]:
                    sign["pg_above_free"] += 1
            if po and po[0]:
                if pg[1] / pg[0] < po[1] / po[0]:
                    sign["pg_below_paidonly"] += 1
                elif pg[1] / pg[0] > po[1] / po[0]:
                    sign["pg_above_paidonly"] += 1
    return {
        "params": dict(params),
        "testDates": list(test_dates),
        "excludedDates": excluded,
        "overall": {"n": total_n, "hit": total_hit,
                    "hitRate": round(hit_rate_all, 4) if hit_rate_all is not None else None},
        "groups": groups,
        "signConsistency": sign,
    }


def recommend(groups) -> dict:
    """按 lift 的相对位置给 paid_grossing 的建议档位。credibility 不足 → 不下结论。"""
    pg, fr, po = groups.get("paid_grossing") or {}, groups.get("free") or {}, groups.get("paid_only") or {}
    out = {"suggested": None, "basis": None, "credible": False}
    if not pg.get("credible"):
        out["basis"] = "paid_grossing 样本 n=%s < %d，不可信" % (pg.get("n"), MIN_GROUP_N)
        return out
    if not (pg.get("lift") is not None and fr.get("lift") is not None):
        out["basis"] = "缺 free 对照组"
        return out
    out["credible"] = True
    l_pg, l_fr, l_po = pg["lift"], fr["lift"], po.get("lift")
    # 方向裁定
    if l_pg >= l_fr:
        out["suggested"] = PENALTY_NONE
        out["basis"] = "paid_grossing lift %.3f ≥ free lift %.3f → 不比免费榜来源差，不该罚" % (l_pg, l_fr)
        return out
    if l_po is not None and l_pg <= l_po:
        out["suggested"] = PENALTY_HEAVY
        out["basis"] = "paid_grossing lift %.3f ≤ paid_only lift %.3f → 与付费独占同样差，该重罚" % (l_pg, l_po)
        return out
    # 落在 free(0) 与 paid_only(-8) 之间 → 线性插值（按 lift 距 free 的落差占比）
    if l_po is not None and l_fr != l_po:
        frac = (l_fr - l_pg) / (l_fr - l_po)
        frac = max(0.0, min(1.0, frac))
        out["suggested"] = round(PENALTY_HEAVY * frac)
        out["basis"] = ("lift 位置：free %.3f > paid_grossing %.3f > paid_only %.3f；"
                        "落差占比 %.0f%% → %d" % (l_fr, l_pg, l_po, frac * 100, out["suggested"]))
    else:
        out["suggested"] = -4
        out["basis"] = "无 paid_only 对照，按 lift %.3f < free %.3f 取默认 -4（需补样本复核）" % (l_pg, l_fr)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=20)
    ap.add_argument("--horizon", type=int, default=R.HORIZON_DEFAULT)
    ap.add_argument("--window", type=int, default=R.WINDOW_DEFAULT)
    ap.add_argument("--warmup", type=int, default=R.WARMUP_DEFAULT)
    ap.add_argument("--out", default=OUT)
    args = ap.parse_args()
    params = {"horizon": args.horizon, "window": args.window,
              "warmup": args.warmup, "minSpread": R.MIN_SPREAD,
              "minLiveNcc": contract.MIN_LIVE_NCC}

    all_dates = sorted({R._date_of(p) for p in glob.glob(os.path.join(DATA, "snapshot_*.json"))} - {None})
    if len(all_dates) < args.warmup + args.horizon + 2:
        raise SystemExit("可用日期不足，无法回测")
    latest_usable = (R._d(all_dates[-1]) - datetime.timedelta(days=args.horizon)).isoformat()
    cands = [d for d in all_dates if d <= latest_usable]
    test_dates = cands[-args.days:]
    start = (R._d(test_dates[0]) - datetime.timedelta(days=args.warmup)).isoformat()
    end = all_dates[-1]
    print("[load] %s → %s；测试日 %d 个" % (start, end, len(test_dates)), flush=True)
    by_day, n_files = load_by_day_with_types(start, end)
    print("[load] %d 份快照 → %d 天" % (n_files, len(by_day)), flush=True)

    result = evaluate_groups(by_day, test_dates, params)
    result["recommendation"] = recommend(result["groups"])
    result["currentPenalty"] = {"free": _production_penalty(["free"]),
                                "paid_grossing": _production_penalty(["paid", "grossing"]),
                                "paid_only": _production_penalty(["paid"])}
    result["productionHasPaidPenalty"] = _production_penalty(["paid", "grossing"]) != 0
    result["minGroupN"] = MIN_GROUP_N

    print("\n" + "=" * 78)
    print("R4 付费降权档位回测 · D+%d 真机会率（真机会 = 存活 + 覆盖增加 + 名次未大跌）" % args.horizon)
    print("=" * 78)
    o = result["overall"]
    print("测试日 %d（剔除 %d）| 候选总数 %d | D+%d 真机会 %d（%.1f%%）"
          % (len(test_dates) - len(result["excludedDates"]), len(result["excludedDates"]),
             o["n"], args.horizon, o["hit"], (o["hitRate"] or 0) * 100))
    print("\n%-16s %6s %6s %9s %8s %10s %10s %s" % ("组", "n", "hit", "真机会率", "lift", "存活率", "扩散中位", "可信"))
    for g in ("free", "paid_grossing", "paid_only", "other"):
        x = result["groups"].get(g)
        if not x:
            continue
        print("%-16s %6d %6d %8.1f%% %8s %9.1f%% %10s %s"
              % (g, x["n"], x["hit"], (x["hitRate"] or 0) * 100,
                 "-" if x["lift"] is None else "%.2f" % x["lift"],
                 (x["survivedRate"] or 0) * 100,
                 "-" if x["spreadMedian"] is None else "%.1f" % x["spreadMedian"],
                 "✓" if x["credible"] else "✗ n<%d" % MIN_GROUP_N))
    sc = result["signConsistency"]
    print("\n逐日方向一致性（paid_grossing vs free，%d 个可比日）：低于 %d / 高于 %d"
          % (sc["days"], sc["pg_below_free"], sc["pg_above_free"]))
    print("当前生产档位：%s%s" % (result["currentPenalty"],
                                 "" if result["productionHasPaidPenalty"] else "（旧版：paid+grossing 尚无惩罚，R4 未部署）"))
    rc = result["recommendation"]
    print("\n建议：%s" % ("（不下结论）" if rc["suggested"] is None else "%d" % rc["suggested"]))
    print("依据：%s" % rc["basis"])
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1, default=list)
    print("\n→ %s" % args.out)


if __name__ == "__main__":
    import mem_guard
    mem_guard.maybe_install()
    main()
