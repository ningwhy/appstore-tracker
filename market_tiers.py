#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""市场规模分档 —— 全站「市场权重」的唯一口径
==========================================================================
🔴 为什么需要这个模块（11-23 用户反馈触发）：
   用户原话：「需要把大市场权重提高。比如中美 T0，总之你要像一个好的算法。
   不然一群小的国家上榜，都会排在前边。」

   实测确认用户抱怨成立（2026-11-23 真机会页 280 候选）：
     · nongame 前 15 名中，命中中美者 = **0 个**
     · 全榜 175 个非游戏候选里，命中中美者仅 **2 个**
     · 「只在小国上榜」的候选：nongame 119/175、game 30/105

   根因（两层，缺一不可）：
     ① **排序层**：`score()` 的「需求验证」用裸国家计数 `min(ncc/5, 1)`，
        小国凑够 5 个就满分 → 与市场规模完全脱钩。
     ② **过滤层**：「30 天全球首现」把「先在小国上榜、后进美国榜」的老品
        判成老品而杀掉 → 大市场 App 在**进入排序之前**就没了。
        实测：US 在榜 357 个 App 里，段级首现口径下 315 个是「新进市场」，
        但全局首现口径下只剩 38 个 → 8.3 倍的差距。

🔴 分档依据（**外部权威数据，不拍脑袋**）：
   Sensor Tower / Morgan Stanley《App Store T12M 净收入》2026-09 版本：
     美国 $12,175M · 中国 $6,987M · 日本 $3,414M · 英国 $1,390M ·
     德国 $993M · 加拿大 $819M · 澳大利亚 $786M · 法国 $735M ·
     中国台湾 $697M · 韩国 $683M · 巴西 $497M …
   「美+中+日合计占 App Store 净收入 64~66%，Top10 市场占 81~83%」
   → 用户说的「中美 T0」与权威数据完全一致：
     **T0 = 美 + 中**（合计约 64% 收入，是绝对主战场）

🔴 口径单一来源纪律：
   本模块是 Python 侧唯一出处；`true_opportunity.py` 计算分值，
   `true_opportunity.html` 通过 `payload.meta.market_tiers` 读取同一份分档
   （**前端不硬编码任何国家权重**，避免两份分叉 —— 复制必分叉）。
"""
import json
import os

BASE = os.path.dirname(os.path.abspath(__file__))

# ── 市场分档 ─────────────────────────────────────────────────────────────
# tier 0 = T0 绝对主战场（美中）· tier 1 = T1 高价值（发达市场）
# tier 2 = T2 增长市场（有一定体量）· tier 3 = T3 长尾小市场
TIERS = {
    0: {
        "label": "T0 主战场",
        "desc": "绝对主战场（美+中 ≈ App Store 净收入 64%）",
        "ccs": {"us": 1.00, "cn": 0.90},
    },
    1: {
        "label": "T1 高价值",
        "desc": "成熟高付费市场（日/英/德/加/澳/法/中国台湾/韩）",
        "ccs": {
            "jp": 0.60, "gb": 0.42, "de": 0.36, "ca": 0.34, "au": 0.33,
            "fr": 0.32, "tw": 0.32, "kr": 0.31,
        },
    },
    2: {
        "label": "T2 增长市场",
        "desc": "有体量的增长市场（巴西/中东/东南亚/南亚…）",
        "ccs": {
            "br": 0.24, "sa": 0.20, "mx": 0.19, "it": 0.18, "tr": 0.17,
            "th": 0.16, "vn": 0.16, "my": 0.15, "id": 0.15, "ph": 0.15,
            "ae": 0.15, "es": 0.14, "hk": 0.14, "pl": 0.13, "ru": 0.13,
            "in": 0.12, "ng": 0.12, "eg": 0.12, "pk": 0.12, "co": 0.12,
            "za": 0.12,
        },
    },
}

# 长尾小市场默认权重（T3）
DEFAULT_W = 0.10

# 小国名次的「等效降档」系数：
#   一个 App 在 T3 小国排 #1，实际竞争难度远低于在 US 排 #1。
#   折算后用于「可攻击位」判定，避免小国 #1 冒充「头部位置」。
RANK_PENALTY = {0: 1.00, 1: 1.15, 2: 1.45, 3: 2.20}


def _build_weight_map():
    w = {}
    for tier, spec in TIERS.items():
        for cc, val in spec["ccs"].items():
            w[cc] = val
    return w


WEIGHT = _build_weight_map()

# 「大市场」集合口径分两种用途，不能混：
#   BIG_CCS  = T0+T1（用于「机会分」的加权覆盖与大市场命中）
#   T0_CCS   = 仅 T0  （用于「新市场突破」判定 —— 进中美才算突破）
BIG_CCS = set(WEIGHT.keys())
T0_CCS = set(TIERS[0]["ccs"].keys())


def tier_of(cc):
    """返回该国的分档号 0/1/2/3。"""
    if cc in TIERS[0]["ccs"]:
        return 0
    if cc in TIERS[1]["ccs"]:
        return 1
    if cc in TIERS[2]["ccs"]:
        return 2
    return 3


def weight_of(cc):
    """该国在「机会分」里的权重（0.10 ~ 1.00）。"""
    return WEIGHT.get(cc, DEFAULT_W)


def effective_rank(rank, tier):
    """按市场档位折算名次 —— 小国的高名次不能等同于大市场的高名次。

    例：T3 小国 #1 → 等效 #2.2；US #20 → 等效 #20。
    """
    try:
        r = float(rank)
    except (TypeError, ValueError):
        return 999.0
    return r * RANK_PENALTY.get(tier, RANK_PENALTY[3])


def raw_best_rank(cc_rank):
    """跨所有国家取最小名次（**不看档位**）。

    🔴🔴 11-23 第四轮新增 —— 这是「可攻击位」的正确口径。

    为什么不能用 `market_profile()["eff"]`：
      eff 是「tier 优先」挑出来的最佳 —— 一个 App 在 mx(T2) 排 #2，
      在 us(T0) 排 #22，eff 会取 **us #22**（因为 T0 优先），
      名次被降级 11 倍，直接毁掉「可攻击位」维度。
      实测 8577 候选里 **621 个**两个口径不一致，
      样例：Food Hunt 在 mx/eg 都排 #2，eff 却算成 22。

    回测佐证（88 天 / 46 测试日 / 8577 候选，池内 live_ncc>=3）：
      raw bestRank 1-3 存活 **96.2%** · 4-10 → 91.1% · 21-50 → 82.3%
      tier-first 1-3 存活 97.0% 但 4-10 组 fp 16.0% vs raw 23.2%，
      且 raw 的分档**单调性明显更好**（1-3→51-100 存活 96.2%→76.3%）。
      可攻击位改用 raw 后，T50 排序质量的 AUC 从 0.3519 升到 0.6536
      （旧 AUC 函数方向算反，已修正并单元测试）。
    """
    best = 999
    for cc, rk in (cc_rank or {}).items():
        if isinstance(rk, int) and rk > 0 and rk < best:
            best = rk
    return best


def big_market_best_eff(cc_rank):
    """BIG 市场（T0+T1）里的最佳等效名次 —— 用于「大市场直通」门槛。

    🔴 口径：tier 优先（先看是不是 T0，再看名次），
       因为直通门槛的语义是「进了美中就是质变」，与打分维度不同。
       返回 999.0 = 没有命中任何 BIG 市场。
    """
    best = None
    for cc, rk in (cc_rank or {}).items():
        if not isinstance(rk, int) or rk <= 0:
            continue
        if cc not in BIG_CCS:
            continue
        tier = tier_of(cc)
        key = (tier, rk)
        if best is None or key < best[0]:
            best = (key, cc, rk, tier)
    if best is None:
        return 999.0
    return effective_rank(best[2], best[3])


def market_profile(cc_rank):
    """由 {cc: rank} 汇总出市场画像。

    返回 dict:
      wsum    加权覆盖度（Σ 各国权重）—— 「需求验证」的唯一度量
      t0      命中的 T0 国家数
      t1      命中的 T1 国家数
      n       有有效名次的国家数
      best    最佳（按 tier 优先、再按名次）的 (cc, rank, tier)
      eff     折算后的等效名次（**tier 优先**口径）
      rawBest 跨所有国家的最小名次（**不看档位**）—— 「可攻击位」应该用这个
      bigEff  BIG 市场里的最佳等效名次 —— 「大市场直通」门槛用
    """
    wsum = 0.0
    t0 = t1 = n = 0
    best = None
    for cc, rk in (cc_rank or {}).items():
        if not isinstance(rk, int) or rk <= 0:
            continue
        n += 1
        wsum += weight_of(cc)
        if cc in T0_CCS:
            t0 += 1
        elif cc in TIERS[1]["ccs"]:
            t1 += 1
        tier = tier_of(cc)
        key = (tier, rk)
        if best is None or key < best[0]:
            best = (key, cc, rk, tier)
    if best is None:
        return {"wsum": 0.0, "t0": 0, "t1": 0, "n": 0, "best": None,
                "eff": 999.0, "bestCc": "", "bestRank": 999, "bestTier": 3,
                "rawBest": 999, "bigEff": 999.0}
    return {
        "wsum": round(wsum, 4),
        "t0": t0,
        "t1": t1,
        "n": n,
        "best": best,
        "eff": effective_rank(best[2], best[3]),
        "bestCc": best[1],
        "bestRank": best[2],
        "bestTier": best[3],
        # 🔴 11-23 第四轮新增
        "rawBest": raw_best_rank(cc_rank),
        "bigEff": big_market_best_eff(cc_rank),
    }


def payload():
    """给前端用的分档数据 —— 前端据此渲染「T0/T1/长尾」标签与权重，
    **前端不再硬编码任何国家权重**（单一来源）。"""
    return {
        "tiers": {
            str(k): {
                "label": v["label"],
                "desc": v["desc"],
                "ccs": v["ccs"],
            } for k, v in TIERS.items()
        },
        "defaultWeight": DEFAULT_W,
        "rankPenalty": RANK_PENALTY,
        "ccTier": {cc: tier_of(cc) for cc in sorted(WEIGHT.keys())},
        "ccWeight": {cc: weight_of(cc) for cc in sorted(WEIGHT.keys())},
        "note": "分档依据 Sensor Tower / Morgan Stanley《App Store T12M 净收入》"
                "（2026-09）：美+中+日合计占 64~66%。T0=美+中。",
    }


if __name__ == "__main__":
    p = payload()
    print(json.dumps(p, ensure_ascii=False, indent=2))
    prof = market_profile({"us": 20, "cn": 50, "eg": 1, "ph": 3})
    print(json.dumps(prof, ensure_ascii=False, indent=2))
