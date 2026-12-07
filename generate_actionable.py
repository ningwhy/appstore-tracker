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
MAX_OTHER_RANK = 50        # 免费/畅销榜大市场最佳名次 ≤50（与付费同门槛，便于对照）
CHART_TYPES = ("paid", "free", "grossing")
MIN_BIG_MARKETS = 3        # 至少覆盖 3 个大市场
HORIZON_NOTE = "D+14 存活 100% / 扩散 32.4%（45 天回测 n=68）"

T0 = set(getattr(market_tiers, "T0_CCS", []) or [])
_TIERS = getattr(market_tiers, "TIERS", []) or []
T1 = set(_TIERS[1]["ccs"]) if len(_TIERS) > 1 else set()
BIG = T0 | T1


def _big_rank(appear, typ):
    """大市场内**指定榜型**最佳名次 + 该榜型命中的大市场集合。

    🔴 与 _big_paid_rank 的区别：这里按 typ 过滤，用于三榜对照视图。
       原 _big_paid_rank 保持原样（付费池已回测定档，不能动）。
    """
    best = 9999
    big_ccs = set()
    for ap in appear or []:
        cc = ap.get("c")
        t = ap.get("t")
        rk = ap.get("rank")
        if cc not in BIG or t != typ:
            continue
        if not isinstance(rk, int) or rk <= 0:
            continue
        big_ccs.add(cc)
        if rk < best:
            best = rk
    return best, big_ccs


def _barrier(dev, genre):
    """判定免费/畅销条目「为什么单人做不了」——壁垒类型 + 人话说明。

    🔴 大厂名单复用 true_opportunity 的唯一出处，不另写一份（防漂移）。
    """
    import true_opportunity as topmod
    d = (dev or "").strip().lower()
    g = (genre or "").lower()
    exact = {x.strip().lower() for x in topmod.EXACT_PUBLISHERS}
    if d and d in exact:
        return "大厂/平台", "开发者本身是平台级公司，产品依赖其生态与用户存量"
    for k in topmod.BIG_PUBLISHERS:
        kk = k.strip().lower()
        if kk and kk in d:
            return "大厂/平台", "开发者属于已知大厂，靠品牌与渠道起量，非产品力单点突破"
    for k in topmod.INSTITUTION:
        kk = k.strip().lower()
        if kk and kk in d:
            return "机构/牌照", "银行/政府/机构主体，需牌照与线下资质，单人不可复制"
    for kw, label, note in (
        ("finance", "金融牌照", "金融类需牌照与合规前置，免费榜名次不代表可复制"),
        ("health", "医疗资质", "健康/医疗类需资质与合规审核"),
        ("medical", "医疗资质", "健康/医疗类需资质与合规审核"),
        ("education", "教育资质", "教育类需内容与资质积累"),
        ("social", "用户密度", "社交类靠用户密度与网络效应，不是产品力单点突破"),
        ("shopping", "供应链", "电商类靠供应链与商家资源"),
        ("entertainment", "版权/内容库", "内容类靠版权与片库，单人难以对等供给"),
        ("music", "版权/内容库", "内容类靠版权与曲库"),
        ("video", "版权/内容库", "内容类靠版权与片库"),
        ("news", "采编资质", "新闻类需采编资质与内容源"),
    ):
        if kw in g:
            return label, note
    return "规模/渠道", "免费榜靠规模与渠道分发，早期上量往往不是单人产品力所致"


def _big_paid_rank(appear):
    """付费池专用（已回测定档，口径不变）。"""
    return _big_rank(appear, "paid")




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
    paid_rows = out[:top]

    # ── 三榜视图（12-07 用户要求「加榜型切换」）──────────────────
    # 🔴 与付费池用**同一套基础门槛**（≤90天 / 非游戏 / 大市场≥3），
    #    只把「名次门槛」换成各自榜型 —— 保证三榜可比，不偷偷放宽。
    views = {"paid": paid_rows, "free": [], "grossing": []}
    for typ in ("free", "grossing"):
        vrows = []
        for a in apps:
            rd = a.get("releaseDays")
            if rd is None or rd < 0 or rd > MAX_AGE_DAYS:
                continue
            if a.get("isGame"):
                continue
            brank, bccs = _big_rank(a.get("appear"), typ)
            if brank > MAX_OTHER_RANK or len(bccs) < MIN_BIG_MARKETS:
                continue
            lk = full_lk.get(str(a.get("id"))) or {}
            rc = lk.get("userRatingCount")
            if rc is None:
                rc = a.get("ratingCount")
            usd = _pick_usd_price(lk)
            dev = (lk.get("sellerName") or lk.get("artistName")
                   or a.get("developer") or "")
            genre = (lk.get("primaryGenreName") or a.get("genre") or "")
            bkind, bnote = _barrier(dev, genre)
            vrows.append({
                "id": str(a.get("id")),
                "name": (lk.get("trackName") or a.get("name") or ""),
                "developer": dev,
                "genre": genre,
                "url": a.get("url") or "",
                "releaseDays": rd,
                "bigRank": brank,
                "bigNcc": len(bccs),
                "bigCcs": sorted(bccs),
                "ncc": len(a.get("countries") or []),
                "price": usd if usd is not None else a.get("price"),
                "ratingCount": rc,
                "charts": a.get("charts") or [],
                "chartType": typ,
                # 🔴 免费/畅销条目不得给 firstStep —— 那会把它误标成「可动手」
                "barrier": bkind,
                "barrierNote": bnote,
            })
        vrows.sort(key=lambda r: (r["bigRank"], -r["bigNcc"]))
        views[typ] = vrows[:top]

    _by_chart = {"paid": views["paid"]}
    for _t in ("free", "grossing"):
        _by_chart[_t] = views[_t]
    return paid_rows, real_date, n_seg, len(out), _by_chart


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=None)
    ap.add_argument("--top", type=int, default=8)
    ap.add_argument("--out", default=os.path.join(BASE, "actionable_opportunity.json"))
    args = ap.parse_args()

    rows, real_date, n_seg, total, by_chart = build(args.date, args.top)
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
            "chartViews": {t: len(by_chart.get(t) or []) for t in CHART_TYPES},
            "chartGate": {
                "max_other_rank": MAX_OTHER_RANK,
                "note": ("三榜同基础门槛（≤%d天/非游戏/大市场≥%d），"
                         "只换各自榜型名次≤%d；免费/畅销条目带 barrier，"
                         "不是可动手标的。" % (MAX_AGE_DAYS, MIN_BIG_MARKETS,
                                              MAX_OTHER_RANK)),
            },
            "note": ("「今天就能动手」= 上架 ≤%d 天 + 非游戏 + 付费榜大市场最佳名次 ≤%d "
                     "+ 覆盖 ≥%d 个大市场。%s。🔴 独立扫描全量在榜 App，"
                     "不复用真机会主池任何门槛（主池门槛会卡掉 99%% 早期信号）。"
                     % (MAX_AGE_DAYS, MAX_PAID_RANK, MIN_BIG_MARKETS, HORIZON_NOTE)),
        },
        "rows": rows,
        "rowsByChart": by_chart,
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
