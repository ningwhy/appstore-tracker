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


# 🔴🔴🔴 11-25 榜单类型权重（用户反馈触发）
#   用户原话：「你要调低付费榜的权重，主要提供参考。
#   因为付费榜的量远远小于免费榜和畅销榜的量。」
#
#   ── 实测依据（线上 63 国 × 3 榜 = 6694 个 App，2026-11-25）─────────
#     出现率：free 56.5% (3781) / paid 29.0% (1940) / grossing 21.9% (1466)
#     仅在单榜：free 3294 / paid 1934 / grossing 973
#     bestRank 来源：free 52.9% / paid 29.0% / grossing 18.1%
#     → **付费榜只有免费榜的一半体量**，却贡献了近三成的 bestRank。
#     1940 个 App（29.0%）的 bestRank **完全**由付费榜贡献，
#     其中 278 个是「付费榜 ≤10 但其他榜 >10」→ 小池塘第一名。
#
#   🔴🔴🔴 11-25 回测修正了「降权理由」——**最初的假设是错的**
#   ────────────────────────────────────────────────────────────────
#   最初假设：「付费榜名次含金量更低（老品长尾），所以该降权」。
#   回测（90 天历史 / 46 测试日 / 25782 候选 / h14）**推翻了它**：
#
#   ❌ 假设被推翻的部分：
#     · 付费榜来源候选的**存活率反而更高**：paid 54.1% vs free 52.7%
#     · 同样名次带 1-3：paid 存活 79.4% vs free 71.5%（付费榜更强！）
#     · 同样名次带 4-10：paid 存活 75.9% vs free 66.4%
#     · 付费榜候选**平均覆盖国数反而更多**（名次 4-10：paid 5.00 vs free 3.68）
#     · 扩散率差异：名次 1-20 全部**不显著**（p=0.31~0.57）
#     → 「付费榜名次更不值钱」是**错的**。付费榜头部是真强信号。
#
#   ✅ 回测找到的真正差异：**留存（掉榜速度）**
#     覆盖国数在 D+14 的**跌幅**（H天覆盖 − D日覆盖）：
#       名次  1-3   free −1.06 国  vs  paid −1.96 国  Δ=0.90 p=0.0003 ★
#       名次  4-10  free −1.19 国  vs  paid −2.68 国  Δ=1.50 p=0.0003 ★
#       名次 11-20  free −1.24 国  vs  paid −2.67 国  Δ=1.43 p=0.0003 ★
#       名次 21-50  free −1.12 国  vs  paid −1.83 国  Δ=0.72 p=0.0003 ★
#       名次 51-100 free −1.01 国  vs  paid −1.52 国  Δ=0.50 p=0.0003 ★
#     → **付费榜 App 起量快、掉榜也快**（跌幅是免费榜的 1.4~2.3 倍）。
#       买断制是一次性消费决策：用户买了就不复购、没有留存飞轮，
#       没有持续更新就会被新替代品迅速挤掉。
#
#   ── 所以降权的正确理由 ────────────────────────────────────────────
#     **付费榜的名次反映的是「一次性成交能力」，不是「持续市场地位」。**
#     名次本身是好信号（付费榜头部存活率更高），所以**不剔除**；
#     但它对「可持续经营」的预测力弱于免费榜，
#     因此在**只该给持续性更强信号**的「可攻击位」维度上适当折价，
#     让同等名次下「靠免费榜撑住」的 App 排名更前。
#
#   ── 权重取值（回测网格实测，非拍脑袋）─────────────────────────────
#     🔴 网格（90 天 / 46 测试日 / 25782 候选 / h14，Top100 口径）：
#       paid权重  Top100存活率  Top100付费榜占比  Top100平均覆盖国  AUC存活
#         1.00       97.0%          28.0%            4.61        0.6716
#         0.90       97.0%          19.0%            4.72        0.6732
#       ▶ 0.85       97.0%          19.0%            4.72        0.6733  ← AUC 最优
#         0.80       97.0%          19.0%            4.72        0.6730
#         0.75       97.0%          19.0%            4.72        0.6721
#         0.72       97.0%          19.0%            4.72        0.6713  ← 略差
#         0.65       97.0%           9.0%            5.25        0.6683  ← 付费榜压过头
#         0.50       97.0%           9.0%            5.25        0.6572  ← AUC 明显变差
#     → **paid = 0.85**：AUC 最高（0.6733 vs 基准 0.6716），
#       头部付费榜占比 28%→19%，而头部平均覆盖国数反而 4.61→4.72（更健康）。
#     → 0.72 不是「更降权」，反而 AUC 略低于 0.85 —— 取 0.85。
#     → 0.65 起付费榜被压过头（AUC 开始下降），不采纳。
#
#   ── 🔴 断点敏感性（必须知道，否则会误判参数）─────────────────────
#     可攻击位只有 15 分（满分 100）且**顶格边界极敏感**：
#     权重决定「付费榜 #几还能保住顶格（等效名次 ≤3）」：
#       w=1.00 → #3 顶格 · w=0.85 → #2 顶格 · w=0.72 → #2 顶格 · w=0.65 → #1 顶格
#     → 权重在 (0.66, 1.00] 区间内**只影响付费榜 #3 这一档**，
#       所以 0.90/0.85/0.80/0.75/0.72 的效果几乎相同（AUC 差 <0.002）。
#     → 真正产生大变化的是 0.65（付费榜 #2 也掉出顶格）→ 付费榜占比 19%→9%，
#       但 AUC 同时下降（0.6683）→ **过犹不及**。
#     🔴 结论：这个权重是「温和降权」，不是「把付费榜踢出竞争」。
#
#   ── 三条铁律 ────────────────────────────────────────────────────────
#     · 权重只作用于**名次**（可攻击位 / 大市场直通），**不作用于广度**——
#       广度是「在几个市场同时有量」，与榜型无关；实测付费榜覆盖国数
#       反而更多，若在广度上降权会误杀真正在扩散的产品。
#     · **不剔除付费榜**，只是降权 —— 付费榜仍是唯一能证明
#       「用户愿意掏钱」的信号（免费榜证明有量，畅销榜证明有收入，
#       付费榜证明有付费意愿）。付费榜头部存活率更高就是硬证据。
#     · 权重**只降不归零** —— 一个 App 只在付费榜有量（比如
#       Chromagraph Camera 24 国全 paid）完全合法，只是名次优势打折。
#
#   ── 落地方式：名次按权重折算，不是「取 min 后乘系数」─────────────
#     错误做法：bestRank = min(所有名次)，再乘 0.85
#       → 一个 App 在免费榜 #80、付费榜 #2，min=#2 折算成 #2.35，
#         但它其实在免费榜几乎不存在 → 仍是噪声。
#     正确做法：**分榜型取最小名次，各自折算后再取 min**：
#       有效名次 = min( 名次 / 权重 )   ← 权重越小，同样名次越吃亏
#       例：免费榜 #3 → 3/1.0 = 3.0；付费榜 #2 → 2/0.85 = 2.35 → 取 2.35
#           免费榜 #80 → 80.0；付费榜 #2 → 2.35 → 取 2.35（仍是付费榜）
#       这样「只在付费榜有量」会被真实地反映成「名次不够硬」，
#       而「免费榜也进了 #5」的 App 不受影响。
CHART_WEIGHT = {
    "free": 1.00,
    "paid": 0.85,
    "grossing": 0.90,
}
# 未知榜型（历史数据 / 口径缺失）按 1.0 处理，不惩罚
CHART_WEIGHT_DEFAULT = 1.00
# 🔴 付费榜在「本轮涨幅」等**方向性**指标里仍保留全权重 —— 降权只针对
#    「名次绝对值」，因为付费榜的**名次**是静态存量（老品长尾），
#    但它的**爬升**同样是真实的需求信号（有人买 = 有需求）。
CHART_WEIGHT_NOTE = (
    "榜单类型权重只作用于名次维度：free 1.00 / grossing 0.90 / paid 0.85。"
    "依据实测出现率（free 56.5% / paid 29.0% / grossing 21.9%）"
    "与回测（90 天 / 46 测试日 / 25782 候选）发现的付费榜留存劣势："
    "付费榜来源候选在 D+14 的覆盖国数跌幅是免费榜的 1.4~2.3 倍"
    "（名次 1-3：−1.96 vs −1.06 国，p=0.0003）。"
    "付费榜名次代表一次性成交能力，不等于可持续市场地位；"
    "付费榜不剔除，只降权——它是唯一证明付费意愿的信号。"
    "⚠️ 权重取值经网格回测定案（Top100 AUC 最优 0.85=0.6733）："
    "0.72（初值）并非最优，0.65 起压过头。"
)


def chart_weight(chart_type):
    """某榜型的名次权重（未知类型按 1.0，不惩罚）。"""
    return CHART_WEIGHT.get(str(chart_type or "").lower(), CHART_WEIGHT_DEFAULT)


def weighted_best_rank(cc_rank_by_chart):
    """**按榜型加权**后的等效名次 —— 「可攻击位」的正确口径。

    🔴 11-25 新增，取代裸的 `raw_best_rank()`。

    入参：{chart_type: {cc: rank}}，即每个榜型下的各国名次。
    返回：min( rank / chart_weight )，找不到有效名次返回 999。

    为什么不能先取 min 再乘权重（见 CHART_WEIGHT 注释）：
      一个 App 在免费榜 #80、付费榜 #2 —— 裸 min = #2，
      但它在免费榜几乎不存在，这个 #2 是「小池塘里的第一名」，
      应当被真实地反映成「名次不够硬」。
    """
    best = 999.0
    for typ, cc_rank in (cc_rank_by_chart or {}).items():
        w = chart_weight(typ)
        for cc, rk in (cc_rank or {}).items():
            if not isinstance(rk, int) or rk <= 0:
                continue
            eff = rk / w
            if eff < best:
                best = eff
    return best if best < 999 else 999


def raw_best_rank(cc_rank):
    """跨所有国家取最小名次（**不看档位**，**不按榜型加权**）。

    🔴🔴 11-23 第四轮新增 —— 这是「可攻击位」的正确口径。

    🔴 11-25 起，打分链路改用 `weighted_best_rank()`（分榜型加权）。
       本函数保留给**纯展示**用途与历史对照（口径未变：跨所有国家取最小名次）。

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


def big_market_best_eff(cc_rank, cc_rank_by_chart=None):
    """BIG 市场（T0+T1）里的最佳等效名次 —— 用于「大市场直通」门槛。

    🔴 口径：tier 优先（先看是不是 T0，再看名次），
       因为直通门槛的语义是「进了美中就是质变」，与打分维度不同。
       返回 999.0 = 没有命中任何 BIG 市场。

    🔴 11-25：传入 `cc_rank_by_chart` 时改用**分榜型加权**名次 ——
       付费榜 #2 的等效名次是 2/0.85 = 2.35（不再是 2.0），
       直通门槛不会被「付费榜小池塘第一名」轻松骗过。
    """
    best = None
    if cc_rank_by_chart:
        # 分榜型加权口径：只在大市场国家里取加权名次最小者
        for typ, ccr in (cc_rank_by_chart or {}).items():
            w = chart_weight(typ)
            for cc, rk in (ccr or {}).items():
                if not isinstance(rk, int) or rk <= 0:
                    continue
                if cc not in BIG_CCS:
                    continue
                eff = effective_rank(rk / w, tier_of(cc))
                if best is None or eff < best:
                    best = eff
        return round(best, 2) if best is not None else 999.0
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


def market_profile(cc_rank, cc_rank_by_chart=None):
    """由 {cc: rank} 汇总出市场画像。

    返回 dict:
      wsum    加权覆盖度（Σ 各国权重）—— 「需求验证」的唯一度量
      t0      命中的 T0 国家数
      t1      命中的 T1 国家数
      n       有有效名次的国家数
      best    最佳（按 tier 优先、再按名次）的 (cc, rank, tier)
      eff     折算后的等效名次（**tier 优先**口径）
      rawBest 跨所有国家的最小名次（**不看档位**）—— 纯展示口径
      wBest   **按榜型加权**后的等效名次 —— 「可攻击位」用这个（11-25）
      bigEff  BIG 市场里的最佳等效名次 —— 「大市场直通」门槛用

    🔴 11-25：`cc_rank_by_chart` = {chart_type: {cc: rank}}。
       传入时 `wBest` 用分榜型加权口径；不传则退回 `rawBest`（保持向后兼容）。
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
    raw = raw_best_rank(cc_rank)
    # 🔴 11-25：分榜型加权名次（付费榜 0.85 / 畅销榜 0.90 / 免费榜 1.00）
    if cc_rank_by_chart:
        w_best = weighted_best_rank(cc_rank_by_chart)
    else:
        w_best = float(raw)
    if best is None:
        return {"wsum": 0.0, "t0": 0, "t1": 0, "n": 0, "best": None,
                "eff": 999.0, "bestCc": "", "bestRank": 999, "bestTier": 3,
                "rawBest": 999, "wBest": 999.0, "bigEff": 999.0}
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
        "rawBest": raw,
        # 🔴 11-25 新增：分榜型加权名次（「可攻击位」打分用）
        "wBest": round(w_best, 2),
        "bigEff": big_market_best_eff(cc_rank, cc_rank_by_chart),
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
        # 🔴 11-25：榜单类型权重（前端据此渲染「付费榜名次仅供参考」提示）
        "chartWeight": CHART_WEIGHT,
        "chartWeightNote": CHART_WEIGHT_NOTE,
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
