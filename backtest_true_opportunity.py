#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
真机会页（true_opportunity）专属回测 —— 回答一个问题：

    「什么样的候选真的有潜力？」

🔴 为什么必须回测而不是拍脑袋
--------------------------------
11-23 用户反馈「本周一下筛出来这么多」（488 个候选），问是不是因为第一周。
实测：WINDOW=30 与周几无关 → **不是第一周**。
真因是候选池定义过宽 + 打分维度塌陷（nongame 中位数仅 24.4 分，
其中 136/240 = 57% 卡在「20-30 分的小国单点」区间）。

要回答「什么阈值能筛出真有潜力的」，只能让历史数据说话：
  对每个历史日期 D → 跑生产同款候选逻辑 → 看 D+7 / D+14 这些候选
  到底有没有进大市场、有没有走强、有没有掉榜。

🔴 与 backtest_opportunity.py 的区别
------------------------------------
backtest_opportunity 回测的是 api_server._build_rising_stars（机会发现/升段），
本脚本回测的是 true_opportunity.py 的候选池与打分 —— **两者是不同算法**，
判定语义可以借用（存活/升段/扩散/假阳性/峰值），但候选来源必须重写。

判定语义（沿用 backtest_opportunity.check_outcome 的口径）：
  survived      = D+H 仍在榜且 bestRank < 100
  tier_up       = survived 且段位比 D 日更好
  spread        = survived 且覆盖国家数变多（市场扩散）
  peak_tier_up  = D…D+H 期间到过的最好段位比 D 日更好（信号对错）
  false_pos     = 没存活 或 名次下滑 >= 20 位

用法：
  python3 backtest_true_opportunity.py                  # 跑全量
  python3 backtest_true_opportunity.py --days 20        # 只跑最近 20 个日期
  python3 backtest_true_opportunity.py --dump out.json  # 导出逐候选明细
"""

import os
import sys
import json
import glob
import re
import argparse
import datetime
import collections

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import market_tiers

DATA = os.path.join(BASE, "data")

# ── 参数（与生产 true_opportunity.py 对齐）────────────────────────────
WINDOW = 30         # 首现窗口
MAX_AGE = 365       # releaseDays 上限
MIN_RANK = 100      # bestRank 上限（🔴 11-23 对齐线上 true_opportunity.MIN_RANK=100，
                    #    旧值 60 会漏掉 bestRank 60~100 的候选 → 门槛不可迁移）
HORIZONS = [7, 14]  # 验证窗口（天）
FP_SLIDE = 20       # 下滑多少位算假阳性
ALIVE_RANK = 100    # 多少名内算还活着

BIG_CCS = market_tiers.BIG_CCS


# ── 数据层 ──────────────────────────────────────────────────────────
def load_all_series():
    """一次读盘 → 建立完整索引。

    返回 {date: {aid: {cc: best_rank, ccs:set, types:set, name, developer,
                        releaseDate, is_game}}}，以及 seq_by_day（按国家/榜型）。

    🔴 为什么一次读盘：回测要对每个日期反复切片，重读 5819 个文件会慢 10 倍以上。
    """
    by_day = collections.defaultdict(dict)   # date -> aid -> 聚合
    by_day_cc = collections.defaultdict(dict)  # date -> (cc,type) -> {aid: rank}
    for p in glob.glob(os.path.join(DATA, "snapshot_*.json")):
        bn = os.path.basename(p)
        m = re.match(r"snapshot_([a-z]{2})_(free|paid|grossing)_(\d{8})_", bn)
        if not m:
            continue
        cc, typ, ds = m.group(1), m.group(2), m.group(3)
        d = "%s-%s-%s" % (ds[:4], ds[4:6], ds[6:])
        try:
            with open(p, encoding="utf-8") as f:
                charts = json.load(f).get("charts", [])
        except Exception:
            continue
        for r in charts:
            aid = str(r.get("app_id") or "")
            rk = r.get("rank")
            if not aid or rk is None:
                continue
            by_day_cc[d][(cc, typ)] = None   # 占位，实际写入下面
            slot = by_day[d].setdefault(aid, {
                "ccs": set(), "types": set(), "cc_rank": {},
                # 🔴🔴 11-25：分榜型的分国名次 —— 用于回测「榜单类型权重」口径
                "cc_rank_by_chart": {},
                "name": r.get("name"), "developer": r.get("developer"),
                "releaseDate": r.get("releaseDate"), "is_game": _is_game(r),
                "bestRank": 999,
            })
            slot["ccs"].add(cc)
            slot["types"].add(typ)
            cur = slot["cc_rank"].get(cc)
            if cur is None or rk < cur:
                slot["cc_rank"][cc] = rk
            # 🔴 11-25：同一国家在多榜时，各榜分别记最佳名次（不混）
            dchart = slot["cc_rank_by_chart"].setdefault(typ, {})
            if cc not in dchart or rk < dchart[cc]:
                dchart[cc] = rk
            if rk < slot["bestRank"]:
                slot["bestRank"] = rk
            if not slot.get("name"):
                slot["name"] = r.get("name")
            if not slot.get("developer"):
                slot["developer"] = r.get("developer")
            if not slot.get("releaseDate"):
                slot["releaseDate"] = r.get("releaseDate")
    return dict(by_day), dict(by_day_cc)


def _is_game(r):
    """与生产一致的「游戏」判定：category_id == 6014 或 category 名含 Games。"""
    cid = r.get("category_id")
    if cid is not None:
        try:
            if int(cid) == 6014:
                return True
        except Exception:
            pass
    cat = str(r.get("category") or "")
    return cat.strip().lower() in ("games", "game")


def rank_tier(rank):
    """段位分档：0=Top10 最好。与 backtest_opportunity 同口径。"""
    if rank is None:
        return 99
    if rank <= 10:
        return 0
    if rank <= 30:
        return 1
    if rank <= 50:
        return 2
    if rank <= 100:
        return 3
    return 4


def compute_first_seen_upto(by_day, cutoff):
    """算「截至 cutoff 日」的首现信息（段级首现 + 大市场段级首现）。

    与生产 compute_first_seen 同逻辑，但**只处理 cutoff 之前的数据**，
    这样回测 D 日时不会用到未来信息（否则是前视偏差，指标会虚高）。
    """
    seen = set()
    info = {}
    for d in sorted(by_day.keys()):
        if d > cutoff:
            break
        day = by_day[d]
        today = set(day.keys())
        for aid in today - seen:
            slot = day[aid]
            info[aid] = {
                "first": d, "days": 0,
                "ccs": set(slot["ccs"]), "types": set(slot["types"]),
                "game": slot["is_game"],
                "segFirst": {cc: d for cc in slot["ccs"]},
            }
        for aid in today:
            r = info.get(aid)
            if r:
                r["days"] += 1
                r["ccs"] |= day[aid]["ccs"]
                r["types"] |= day[aid]["types"]
                # 🔴🔴 12-04 修复：老 App 新进国家时必须补记 segFirst。
                #   旧代码只在 `today - seen`（全新 App）时设 segFirst，
                #   于是老 App 后进大市场的日期永远不记 → bigSegFirst 恒等于
                #   first 的子集 → big_new 必然等于 is_global_new →
                #   **回测里 100% 是「双命中」，「大市场突破」候选为 0**。
                #   而线上 59.7% 的标的来自「大市场突破」→ 回测候选池与线上
                #   结构性不一致，所有基于该池的调参结论都不可信。
                #   对齐线上 compute_first_seen()：取最早，不覆盖。
                for cc in day[aid]["ccs"]:
                    cur = r["segFirst"].get(cc)
                    if cur is None or d < cur:
                        r["segFirst"][cc] = d
        seen |= today

    for aid, r in info.items():
        seg = r.get("segFirst") or {}
        r["bigSegFirst"] = {cc: ds for cc, ds in seg.items() if cc in BIG_CCS}
        r["bigFirst"] = min(r["bigSegFirst"].values()) if r["bigSegFirst"] else None
    return info


def day_state(by_day, d):
    """某天的全局状态（由 load_all_series 建好的索引直接取）。"""
    return by_day.get(d, {})


# ── 候选构造（与生产同逻辑，参数化以便做门槛实验）────────────────────
BIG_PUB_KEYS = ["tencent", "level infinite", "netease", "supercell", "activision",
                "ubisoft", "google", "apple", "microsoft", "anthropic", "krafton",
                "pubg", "nintendo", "sony", "sega", "capcom", "mihoyo", "hoyoverse",
                "roblox", "netflix", "spotify", "bytedance", "字节", "腾讯", "网易"]


def build_candidates(by_day, target_date, info, params):
    """对 target_date 跑生产同款候选构造。"""
    today = datetime.date.fromisoformat(target_date)
    cur = by_day.get(target_date, {})
    out = []
    for aid, live in cur.items():
        fs = info.get(aid)
        if not fs:
            continue
        fd = (today - datetime.date.fromisoformat(fs["first"])).days
        br = live["bestRank"]
        if br is None or br > MIN_RANK:
            continue
        rd = _release_days(live.get("releaseDate"), today)
        if rd is not None and rd > MAX_AGE:
            continue
        # 🔴 11-23：候选池放宽选项。
        #   生产逻辑是「mix_ncc<2 且 seenDays<3 才淘汰」（单国但上榜≥3天仍保留）；
        #   回测默认 min_cc=2 会把线上那批单国候选整个漏掉 → 无法量化它们的噪声。
        #   --min-cc 1 时改用生产同款判定（单国单日孤岛才淘汰）。
        #   🔴 ncc 口径必须与生产一致：生产用「当日 countries ∪ 历史累计 ccs」。
        #      早期回测用「当日 ccs」→ 系统性偏低 → 门槛迁移到线上会失准。
        live_ncc = len(live["ccs"])
        mix_ncc = len(live["ccs"] | fs["ccs"])
        min_cc = params.get("min_cc", 2)
        if min_cc <= 1:
            if mix_ncc < 2 and fs["days"] < 3:
                continue
        elif mix_ncc < min_cc:
            continue
        dev = (" " + str(live.get("developer") or "") + " ").lower()
        if any(k in dev for k in BIG_PUB_KEYS):
            continue

        big_seg_first = fs.get("bigSegFirst") or {}
        is_global_new = (0 <= fd <= WINDOW)
        big_new = False
        for cc, ds8 in big_seg_first.items():
            age = (today - datetime.date.fromisoformat(ds8)).days
            if 0 <= age <= WINDOW:
                big_new = True
                break
        if not (is_global_new or big_new):
            continue
        src_type = ("双命中" if (is_global_new and big_new)
                    else "全球首现" if is_global_new else "大市场突破")

        prof = market_tiers.market_profile(live["cc_rank"], live.get("cc_rank_by_chart"))
        live2 = dict(live)
        live2["releaseDays"] = rd
        sc = score(prof, fs, live2, fd, params)
        # 🔴 11-23：ncc 三种口径都记录下来，用于确认线上口径与回测一致。
        #   live_ncc : 当日在榜国家数
        #   hist_ncc : 历史累计出现过的国家数（fs["ccs"]，截至 D 日）
        #   mix_ncc  : 线上生产口径 = 当日 ∪ 历史累计
        hist_ncc = len(fs["ccs"])
        out.append({
            "id": aid, "name": live.get("name"),
            "isGame": fs.get("game"), "srcType": src_type, "score": sc,
            "market": prof, "bestRank": br,
            "ncc": mix_ncc, "live_ncc": live_ncc, "hist_ncc": hist_ncc,
            # 🔴 11-23：记录当日在榜国家明细（离线才能算任意门槛组合，
            #    不用反复回服务器重跑 5819 文件）
            "ccs": sorted(live["ccs"]),
            "cc_rank": live["cc_rank"],
            # 🔴 11-25：分榜型名次（榜单权重回测需要）
            "cc_rank_by_chart": live.get("cc_rank_by_chart") or {},
            "seenDays": fs["days"],
            "firstAgeDays": fd, "releaseDays": rd,
        })
    return out


def _release_days(rel, today):
    """releaseDate → 上架天数（None = 无数据）。"""
    if not rel:
        return None
    try:
        dt = datetime.date.fromisoformat(str(rel)[:10])
    except Exception:
        return None
    return (today - dt).days


def score(prof, fs, live, fd, params):
    """🔴 12-18 审计纠正：这是 11-23 之前的**旧公式**，与当前生产 score() 不同结构。

    本函数仍保留三项已被回测证伪的旧口径：
      ① wsum「需求验证」—— 生产已证非单调，改用当日在榜国家数；
      ② 可攻击位旧分档 —— 旧代码给 Top10 最低分，生产已反转（Top10 最优）；
      ③ 「首现新鲜」正向 —— 生产已反转成「已验证时长」（fd 小 = 噪声）。

    因此本脚本的权重实验结论**不可迁移**到当前生产；它只用于复现 11-23 前的
    候选池与阈值裁定。当前生产公式见 true_opportunity.score()（六维：
    市场广度38 / 大市场18 / 可攻击位15 / 持续性12 / 上架年龄8 / 已验证时长9）。
    """
    w = params.get("weights") or {}
    w_mkt = w.get("market", 30.0)
    w_big = w.get("big", 20.0)
    w_att = w.get("attack", 20.0)
    w_persist = w.get("persist", 15.0)
    w_fresh = w.get("fresh", 15.0)
    p = {}
    p["市场验证"] = min(prof["wsum"] / 2.6, 1.0) * w_mkt
    p["大市场命中"] = min(prof["t0"], 2) * (w_big * 0.30) + min(prof["t1"], 3) * (w_big * 0.13)
    eff = prof["eff"]
    if eff <= 10:
        p["可攻击位"] = w_att * 0.4
    elif eff <= 30:
        p["可攻击位"] = w_att * 1.0
    elif eff <= 60:
        p["可攻击位"] = w_att * 0.8
    elif eff <= 100:
        p["可攻击位"] = w_att * 0.5
    else:
        p["可攻击位"] = 0.0
    p["持续性"] = min(fs["days"] / 6.0, 1.0) * w_persist
    p["首现新鲜"] = max(1.6, w_fresh * (10.0 / 15.0) - fd / 3.0)
    rd = live.get("releaseDays")
    if rd is None:
        p["上架年龄"] = w_fresh * (2.0 / 15.0)
    elif 14 <= rd <= 120:
        p["上架年龄"] = w_fresh * (5.0 / 15.0)
    elif rd < 14:
        p["上架年龄"] = w_fresh * (3.0 / 15.0)
    elif rd <= 365:
        p["上架年龄"] = w_fresh * (3.5 / 15.0)
    else:
        p["上架年龄"] = w_fresh * (1.0 / 15.0)
    p["total"] = round(sum(p.values()), 1)
    p["_t0"] = prof["t0"]
    p["_t1"] = prof["t1"]
    p["_wsum"] = prof["wsum"]
    p["_eff"] = eff
    return p


# ── outcome 核对 ────────────────────────────────────────────────────
def outcome_for(cand, by_day, target_date, horizon):
    """看 target_date+H 天时这个候选怎么样了。"""
    d0 = datetime.date.fromisoformat(target_date)
    dh = (d0 + datetime.timedelta(days=horizon)).isoformat()
    fut = by_day.get(dh, {})
    f = fut.get(cand["id"])
    r1 = f["bestRank"] if f else None
    c1 = len(f["ccs"]) if f else 0
    in_future = f is not None
    t0 = rank_tier(cand.get("bestRank"))
    c0 = cand.get("ncc") or 0
    survived = bool(in_future and r1 is not None and r1 < ALIVE_RANK)
    tier_up = survived and rank_tier(r1) < t0
    spread = survived and c1 > c0
    slide = (r1 - cand["bestRank"]) if (cand.get("bestRank") is not None and r1 is not None) else 999
    is_fp = (not survived) or slide >= FP_SLIDE
    peak = None
    for i in range(1, horizon + 1):
        dd = (d0 + datetime.timedelta(days=i)).isoformat()
        st = by_day.get(dd, {}).get(cand["id"])
        if st and st.get("bestRank") is not None and st["bestRank"] < 999:
            peak = st["bestRank"] if peak is None else min(peak, st["bestRank"])
    peak_tier_up = bool(peak is not None and rank_tier(peak) < t0)
    entered_big = bool(f and (set(f["ccs"]) & BIG_CCS))
    return {
        "survived": survived, "tier_up": tier_up, "spread": spread,
        "is_fp": is_fp, "peak_tier_up": peak_tier_up, "entered_big": entered_big,
        "rank_then": r1, "cc_then": c1, "slide": slide, "peak_rank": peak,
    }


# ── 主流程 ──────────────────────────────────────────────────────────
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=0, help="只跑最近 N 个日期")
    ap.add_argument("--dump", default="", help="导出逐候选明细 JSON")
    ap.add_argument("--min-cc", type=int, default=2)
    args = ap.parse_args()

    print("⚠ 本脚本的 score() 是 11-23 前的旧公式（wsum / 可攻击位反向 / 首现新鲜正向），")
    print("  与当前生产 true_opportunity.score() 不同；结论只适用于历史口径复现。")
    print("[load] 读全部快照…")
    by_day, _cc = load_all_series()
    dates = sorted(by_day.keys())
    print("[load] %d 天 (%s → %s)" % (len(dates), dates[0], dates[-1]))

    start = (datetime.date.fromisoformat(dates[0]) +
             datetime.timedelta(days=WINDOW)).isoformat()
    end_cut = (datetime.date.fromisoformat(dates[-1]) -
               datetime.timedelta(days=max(HORIZONS))).isoformat()
    test_dates = [d for d in dates if start <= d <= end_cut]
    if args.days:
        test_dates = test_dates[-args.days:]
    print("[run] 测试日 %d 个 (%s → %s)" % (len(test_dates), test_dates[0], test_dates[-1]))

    params = {"min_cc": args.min_cc}
    rows = []
    day_rows = []
    for di, d in enumerate(test_dates):
        if di % 5 == 0:
            print("  ... %d/%d %s" % (di + 1, len(test_dates), d))
        info = compute_first_seen_upto(by_day, d)
        cands = build_candidates(by_day, d, info, params)
        cands.sort(key=lambda c: -c["score"]["total"])
        for c in cands:
            rec = {"date": d, "id": c["id"], "name": c.get("name"),
                   "srcType": c["srcType"], "score": c["score"]["total"],
                   "t0": c["score"].get("_t0"), "t1": c["score"].get("_t1"),
                   "wsum": c["score"].get("_wsum"), "eff": c["score"].get("_eff"),
                   "ncc": c["ncc"], "live_ncc": c["live_ncc"],
                   "hist_ncc": c["hist_ncc"],
                   "ccs": c.get("ccs"), "cc_rank": c.get("cc_rank"),
                   "seenDays": c["seenDays"],
                   "bestRank": c.get("bestRank"), "isGame": c.get("isGame"),
                   # 🔴 11-23：dump 原始特征 + 分维度分值 → 之后可在本地离线做
                   #    权重实验（不必反复在服务器重跑 5819 文件的全量回测）
                   "fd": c.get("firstAgeDays"), "rd": c.get("releaseDays"),
                   "dims": {k: v for k, v in c["score"].items()
                            if not k.startswith("_") and k != "total"}}
            for h in HORIZONS:
                rec["h%d" % h] = outcome_for(c, by_day, d, h)
            rows.append(rec)
        day_rows.append({"date": d, "n": len(cands)})
        sys.stdout.write(".")
        sys.stdout.flush()
    print()

    summarize(rows, day_rows, args.dump)


def summarize(rows, day_rows, dump_path):
    """按不同维度切片，给出「筛多紧才划算」的量化结论。"""
    print("\n" + "=" * 72)
    print("回测汇总")
    print("=" * 72)
    n_days = len(day_rows)
    avg_n = sum(r["n"] for r in day_rows) / max(n_days, 1)
    print("测试日 %d 天 | 平均候选 %.0f 个/天 | 总候选 %d" % (n_days, avg_n, len(rows)))

    for h in HORIZONS:
        base = len(rows)
        surv = sum(1 for r in rows if r["h%d" % h]["survived"])
        fp = sum(1 for r in rows if r["h%d" % h]["is_fp"])
        tier = sum(1 for r in rows if r["h%d" % h]["tier_up"])
        peak = sum(1 for r in rows if r["h%d" % h]["peak_tier_up"])
        eb = sum(1 for r in rows if r["h%d" % h]["entered_big"])
        print("\n── H=%d 天 ──" % h)
        print("  存活 %.1f%% | 升段 %.1f%% | 峰值升段 %.1f%% | 进大市场 %.1f%% | 假阳性 %.1f%%" % (
            surv * 100.0 / max(base, 1), tier * 100.0 / max(base, 1),
            peak * 100.0 / max(base, 1), eb * 100.0 / max(base, 1),
            fp * 100.0 / max(base, 1)))

    # ── 按分数分档看「好候选」的密度 ──
    print("\n" + "=" * 72)
    print("按机会分分档：分数越高，信号越好吗？")
    print("=" * 72)
    edges = [0, 20, 30, 40, 50, 60, 70, 80, 101]
    for h in HORIZONS:
        print("\n── H=%d ──" % h)
        print("  %-12s %6s %8s %8s %8s %8s" % ("分数段", "n", "存活%", "峰值升段%", "进大市场%", "假阳性%"))
        for i in range(len(edges) - 1):
            lo, hi = edges[i], edges[i + 1]
            sub = [r for r in rows if lo <= r["score"] < hi]
            if not sub:
                continue
            n = len(sub)
            print("  %-12s %6d %8.1f %8.1f %8.1f %8.1f" % (
                "%d-%d" % (lo, hi - 1), n,
                sum(1 for r in sub if r["h%d" % h]["survived"]) * 100.0 / n,
                sum(1 for r in sub if r["h%d" % h]["peak_tier_up"]) * 100.0 / n,
                sum(1 for r in sub if r["h%d" % h]["entered_big"]) * 100.0 / n,
                sum(1 for r in sub if r["h%d" % h]["is_fp"]) * 100.0 / n))

    # ── 按 T0/T1/小国 看市场档位的预测力 ──
    print("\n" + "=" * 72)
    print("按市场档位：进大市场的信号从哪来？")
    print("=" * 72)
    for h in HORIZONS:
        print("\n── H=%d ──" % h)
        print("  %-10s %6s %8s %8s %8s" % ("档位", "n", "存活%", "进大市场%", "假阳性%"))
        for label, fn in [("T0命中", lambda r: r["t0"]),
                          ("T1命中", lambda r: not r["t0"] and r["t1"]),
                          ("仅小国", lambda r: not r["t0"] and not r["t1"])]:
            sub = [r for r in rows if fn(r)]
            if not sub:
                continue
            n = len(sub)
            print("  %-10s %6d %8.1f %8.1f %8.1f" % (
                label, n,
                sum(1 for r in sub if r["h%d" % h]["survived"]) * 100.0 / n,
                sum(1 for r in sub if r["h%d" % h]["entered_big"]) * 100.0 / n,
                sum(1 for r in sub if r["h%d" % h]["is_fp"]) * 100.0 / n))

    # ── 按上榜国家数 ──
    print("\n" + "=" * 72)
    print("按上榜国家数：多国覆盖是不是真信号？")
    print("=" * 72)
    for h in HORIZONS:
        print("\n── H=%d ──" % h)
        print("  %-10s %6s %8s %8s %8s" % ("国家数", "n", "存活%", "进大市场%", "假阳性%"))
        for lo, hi in [(1, 1), (2, 2), (3, 4), (5, 8), (9, 999)]:
            sub = [r for r in rows if lo <= r["ncc"] <= hi]
            if not sub:
                continue
            n = len(sub)
            print("  %-10s %6d %8.1f %8.1f %8.1f" % (
                "%d-%d" % (lo, min(hi, 999)), n,
                sum(1 for r in sub if r["h%d" % h]["survived"]) * 100.0 / n,
                sum(1 for r in sub if r["h%d" % h]["entered_big"]) * 100.0 / n,
                sum(1 for r in sub if r["h%d" % h]["is_fp"]) * 100.0 / n))

    # ── 按来源口径 ──
    print("\n" + "=" * 72)
    print("按来源口径：双口径入池是否引入噪声？")
    print("=" * 72)
    for h in HORIZONS:
        print("\n── H=%d ──" % h)
        print("  %-10s %6s %8s %8s %8s" % ("口径", "n", "存活%", "进大市场%", "假阳性%"))
        for st in ["双命中", "大市场突破", "全球首现"]:
            sub = [r for r in rows if r["srcType"] == st]
            if not sub:
                continue
            n = len(sub)
            print("  %-10s %6d %8.1f %8.1f %8.1f" % (
                st, n,
                sum(1 for r in sub if r["h%d" % h]["survived"]) * 100.0 / n,
                sum(1 for r in sub if r["h%d" % h]["entered_big"]) * 100.0 / n,
                sum(1 for r in sub if r["h%d" % h]["is_fp"]) * 100.0 / n))

    # ── 「取前 N 个」的性价比 ──
    print("\n" + "=" * 72)
    print("每日只取前 N 名：召回 vs 噪声")
    print("=" * 72)
    for h in HORIZONS:
        print("\n── H=%d ──" % h)
        print("  %-8s %8s %10s %10s %10s" % ("取前N", "覆盖%", "存活%", "峰值升段%", "假阳性%"))
        for N in [10, 20, 30, 50, 100, 200]:
            sub = []
            by_day = collections.defaultdict(list)
            for r in rows:
                by_day[r["date"]].append(r)
            for d, rs in by_day.items():
                rs.sort(key=lambda x: -x["score"])
                sub.extend(rs[:N])
            if not sub:
                continue
            n = len(sub)
            print("  %-8s %8.1f %10.1f %10.1f %10.1f" % (
                N, n * 100.0 / max(len(rows), 1),
                sum(1 for r in sub if r["h%d" % h]["survived"]) * 100.0 / n,
                sum(1 for r in sub if r["h%d" % h]["peak_tier_up"]) * 100.0 / n,
                sum(1 for r in sub if r["h%d" % h]["is_fp"]) * 100.0 / n))

    if dump_path:
        with open(dump_path, "w", encoding="utf-8") as f:
            json.dump({"rows": rows, "day_rows": day_rows}, f, ensure_ascii=False)
        print("\n[dump] %s" % dump_path)


if __name__ == "__main__":
    # 🔴 #87：服务器 90 天快照回测属重任务，生产机强制装进程内护栏。
    import mem_guard
    mem_guard.maybe_install()
    main()
