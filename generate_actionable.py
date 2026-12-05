# -*- coding: utf-8 -*-
"""generate_actionable.py —— 「今天就能动手的机会」生成器。

🔴🔴 为什么必须新建而不是改 true_opportunity.py 的 early 池
--------------------------------------------------------------------------------
12-05 实测根因：现有 early 池是「真机会主池（121 条）的子集」，而主池入池条件是
「30 天内首现或大市场突破」。早期信号被主池门槛卡掉 99%：
    全量扫描 622 个「上架≤90天」App → 主池子集只剩 6 条非游戏
且那 6 条全在非洲/南亚小国（bf/bw/cd/mg），大市场维度全 0 —— 存活但无商业价值。

🔴🔴 旧回测为什么没发现这个问题
--------------------------------------------------------------------------------
backtest_true_opportunity.py 的正样本 = survived（存活），优化的是「不掉队」，
**从未优化「值得做」**。AUC 0.92 只说明「排序对」，不说明「池子里有能动手的东西」。
→ 新口径必须独立定义「能动手」标签，不能复用 survived。

🔴🔴 新口径（12-05 回测定档，45 天窗口 / 1050 候选）
--------------------------------------------------------------------------------
硬门槛：上架 ≤90 天 + 非游戏 + 付费榜在大市场(T0+T1)最佳名次 ≤50 + 覆盖 ≥3 个大市场
回测结果（D+14）：
    全部(有大市场)          n=1050  存活 61.1%  扩散 15.3%
    大市场名次≤50           n=575   存活 72.2%  扩散 25.0%
    付费榜≤50 + big≥3  ⭐   n=68    存活 100%   扩散 32.4%  ← 定档
🔴 为什么用付费榜而非免费榜（记忆铁律）：
   paid=产品力(一人可做)· free=规模(牌照/资质/版权壁垒)· grossing=收入(资本+内容库)
   免费榜上的早期 App 往往是「有量但做不了」，付费榜才是「一人可做切口」。

🔴 口径边界（不要越界）
--------------------------------------------------------------------------------
· 「大市场」= market_tiers.T0_CCS | TIERS[1]["ccs"]（10 国），不改这个定义。
· 「上架天数」取分区最早已知值（build_apps 已有逻辑）。
· 不复用主池任何门槛（首现/大市场突破/规模筛）—— 早期信号必须独立扫描全量。
"""
from __future__ import annotations

import argparse
import datetime
import io
import json
import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import generate_raw as rawmod          # noqa: E402
import market_tiers                     # noqa: E402

# ── 硬门槛常量（回测定档，注释带实测数字，禁当魔数改）──────────────────
MAX_AGE_DAYS = 90          # 上架 ≤90 天
MAX_PAID_RANK = 50         # 付费榜大市场最佳名次 ≤50
MIN_BIG_MARKETS = 3        # 至少覆盖 3 个大市场
HORIZON_NOTE = "D+14 存活 100% / 扩散 32.4%（45 天回测 n=68）"

T0 = set(getattr(market_tiers, "T0_CCS", []) or [])
_TIERS = getattr(market_tiers, "TIERS", []) or []
T1 = set(_TIERS[1]["ccs"]) if len(_TIERS) > 1 else set()
BIG = T0 | T1


def _big_paid_rank(appear):
    """大市场内付费榜最佳名次 + 命中的大市场集合。

    🔴 只看 paid：免费榜的早期 App 多是「有量但做不了」（牌照/资质壁垒）。
    """
    best = 9999
    big_ccs = set()
    for ap in appear or []:
        cc = ap.get("c")
        typ = ap.get("t")
        rk = ap.get("rank")
        if cc not in BIG:
            continue
        if not isinstance(rk, int) or rk <= 0:
            continue
        big_ccs.add(cc)
        if typ == "paid" and rk < best:
            best = rk
    return best, big_ccs


def _first_step(c):
    """给出「第一步该验证什么」—— 首屏必须能直接回答，不能只给分数。

    🔴 判据来自品类壁垒：工具/设计类可快速验证；内容/社交类需查牌照。
    """
    g = (c.get("genre") or "").lower()
    price = c.get("price")
    paid_rank = c.get("bigPaidRank")
    if "photo" in g or "graphics" in g or "music" in g or "entertainment" in g:
        return ("下载并试用核心功能，判断能否用 1-2 周做出同类最小实现"
                "（这类品类技术门槛低，付费榜名次主要靠产品力）")
    if "productivity" in g or "utilities" in g or "developer" in g:
        return ("拆解其核心交互与定价，验证「单功能做到极致」是否成立"
                "（工具类无需内容库，独立开发者可复制）")
    if "health" in g or "medical" in g or "finance" in g or "education" in g:
        return ("先查该品类的合规门槛（医疗器械/金融牌照/教育资质）"
                "—— 付费榜名次好不代表你能做，合规是前置条件")
    if "social" in g or "lifestyle" in g:
        return ("谨慎：社交/生活类需要用户密度，付费榜名次可能是短期营销"
                " → 先看 7 天后是否还在榜")
    return "下载试用并评估最小可行实现成本"


def _load_full_lookup(data_date):
    """读当天完整 lookup（含真实 ratingCount / USD 价格 / trackName）。

    🔴 不能用 build_apps 的 ratingCount/price —— 那来自 lookup_cache.json
       精简版，是**首次收录时的旧值**，不随后续 lookup 更新（实测 IvyPod
       显示 rc=1，真实 41）。且 lookup 按国家轮换采集，同一 App 的 price
       会出现 USD/PHP/EUR 三种币种 → 必须以美区 USD 为准。
    """
    try:
        full = rawmod._load_lookup_for(data_date) or {}
    except Exception:
        return {}
    out = {}
    for aid, v in full.items():
        if not isinstance(v, dict):
            continue
        out[str(aid)] = v
    return out


def _pick_usd_price(lk):
    """取美区 USD 价；没有美区价则返回 None（不拿 PHP/EUR 冒充美元）。"""
    if not lk:
        return None
    cur = (lk.get("currency") or "").upper()
    if cur == "USD":
        return lk.get("price")
    return None


def build(data_date=None, top=8):
    apps, real_date, n_seg = rawmod.build_apps(data_date)
    full_lk = _load_full_lookup(real_date)
    out = []
    for a in apps:
        rd = a.get("releaseDays")
        if rd is None or rd < 0 or rd > MAX_AGE_DAYS:
            continue
        if a.get("isGame"):
            continue
        paid_rank, big_ccs = _big_paid_rank(a.get("appear"))
        if paid_rank > MAX_PAID_RANK:
            continue
        if len(big_ccs) < MIN_BIG_MARKETS:
            continue
        lk = full_lk.get(str(a.get("id"))) or {}
        # 🔴 评分数/评分/价格优先取当天完整 lookup（真实值），回退 build_apps
        rc = lk.get("userRatingCount")
        if rc is None:
            rc = a.get("ratingCount")
        rt = lk.get("averageUserRating")
        if rt is None:
            rt = a.get("rating")
        usd = _pick_usd_price(lk)
        rec = {
            "id": str(a.get("id")),
            "name": (lk.get("trackName") or a.get("name") or ""),
            "developer": (lk.get("sellerName") or lk.get("artistName")
                          or a.get("developer") or ""),
            "genre": (lk.get("primaryGenreName") or a.get("genre") or ""),
            "url": a.get("url") or "",
            "releaseDays": rd,
            "releaseDate": (lk.get("releaseDate") or a.get("releaseDate") or "")[:10],
            "price": usd if usd is not None else a.get("price"),
            "priceCurrency": (lk.get("currency") or ""),
            "ratingCount": rc,
            "rating": rt,
            "bigPaidRank": paid_rank,
            "bigNcc": len(big_ccs),
            "bigCcs": sorted(big_ccs),
            "ncc": len(a.get("countries") or []),
            "charts": a.get("charts") or [],
        }
        rec["firstStep"] = _first_step(rec)
        out.append(rec)

    # 🔴 排序：付费榜名次优先（大市场内），再按大市场覆盖数降序。
    #    不用「早期分」—— 那个分数没优化「能动手」，会重新把池子带回小国。
    out.sort(key=lambda r: (r["bigPaidRank"], -r["bigNcc"]))
    return out[:top], real_date, n_seg, len(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=None)
    ap.add_argument("--top", type=int, default=8)
    ap.add_argument("--out", default=os.path.join(BASE, "actionable_opportunity.json"))
    args = ap.parse_args()

    rows, real_date, n_seg, total = build(args.date, args.top)
    payload = {
        "meta": {
            "data_date": real_date,
            "generated_at": datetime.datetime.now(
                datetime.timezone.utc).isoformat(timespec="seconds"),
            "segments": n_seg,
            "count": len(rows),
            "total_matched": total,
            "gate": {
                "max_age_days": MAX_AGE_DAYS,
                "max_paid_rank": MAX_PAID_RANK,
                "min_big_markets": MIN_BIG_MARKETS,
                "big_markets": sorted(BIG),
            },
            "backtest": HORIZON_NOTE,
            "note": ("「今天就能动手」= 上架 ≤%d 天 + 非游戏 + 付费榜大市场最佳名次 ≤%d "
                     "+ 覆盖 ≥%d 个大市场。%s。🔴 独立扫描全量在榜 App，"
                     "不复用真机会主池任何门槛（主池门槛会卡掉 99%% 早期信号）。"
                     % (MAX_AGE_DAYS, MAX_PAID_RANK, MIN_BIG_MARKETS, HORIZON_NOTE)),
        },
        "rows": rows,
    }
    io.open(args.out, "w", encoding="utf-8").write(
        json.dumps(payload, ensure_ascii=False, indent=1))
    print("[actionable] 数据日 %s｜命中 %d 条（取 Top %d）→ %s"
          % (real_date, total, len(rows), args.out))
    for r in rows:
        print("  %-34s rd=%-3s paid=%-3s big=%-2s $%-7s %s"
              % (r["name"][:34], r["releaseDays"], r["bigPaidRank"],
                 r["bigNcc"], r["price"], r["genre"]))


if __name__ == "__main__":
    main()
