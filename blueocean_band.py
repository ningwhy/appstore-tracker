#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R5：蓝海带专题固化 ——「付费榜轻量专业工具」结构性机会
==========================================================================
来源：emergence_upgrade_plan.md §R5（2026-11-26）。

🔴 为什么需要独立模块（而不是再加一个 topic 主题）
─────────────────────────────────────────────────────────────
专题系统（topic_signals/topic_tracker）是「同功能主题 token ≥3 独立开发者」
的聚类逻辑。付费轻工具带**不是功能主题**——胶片相机 / 乐谱工具 / 冰箱清单
功能互不相干，它们的共同点是「价格带 × 榜型 × 品类」的结构：
    付一点钱买断（不是免费+内购，也不是 $19.99+ 重专业工具）
  × 已在多国付费榜（有人真金白银投票）
  × 独立开发者（一人公司可复制，不是资本/内容库/买量壁垒）
硬塞进 topic 的 theme token 聚类会把它的 filter 语义改坏。故独立成模块，
但**四态裁决复用 topic_tracker.judge()**（同一函数、同一 z 阈值、同一写回纪律）。

═══ 数据源与边界 ══════════════════════════════════════════════════════
  输入 = emergence_report.json 的 byLine（主池）。
  🔴 蓝海带候选 ⊆ 新涌现主池。本模块不是第二个扫描器，是主池的结构性切片。
     主池外的付费轻工具（规模筛掉 / 轨迹闸门剔除 / 未过门槛）不在本带内。
  🔴 绝不读 data/ 历史快照 —— 本项目「内存是头号杀手」，五次停摆元凶全是
     全量加载快照。所需字段主池里全有，没有理由碰快照。

═══ 判据（六条全满足才入带）═════════════════════════════════════════════
  ① 榜型   paid ∈ charts（不要求独占；paid+free 也算）
  ② 价格带 PRICE_MIN ≤ price ≤ PRICE_MAX
  ③ 品类   category ∈ CATEGORY_WHITELIST
  ④ 规模   liveNcc ≥ MIN_LIVE_NCC（与主池同门槛，转引 contract）
  ⑤ 上架   releaseDays ≤ BAND_MAX_RELEASE_DAYS（120）
  ⑥ 独立性 classify_exclude(name, dev) is None（复用 true_opportunity 分类器）

  ⚠️ 对计划文档的两处明示修订：
  (a) 白名单在文档的 6 类之上加了 **Lifestyle**。原因有三：① 文档自己的验收
      清单要求 DuoFridge 必中，而 DuoFridge 的品类正是 Lifestyle——判据与
      验收自相矛盾，以验收为准；② Apple 官方定义 Lifestyle = 「general-interest
      subject matter or service，如 crafts / hobbies / home improvement」，
      与 Utilities 同属单任务轻工具，无资本壁垒；③ 价格带内该品类只有
      DuoFridge 一个候选，加进来不会放噪声。
  (b) 补回判据 ⑤「上架 ≤120 天」。文档 §4.1 数据底稿的标题就带着这个条件，
      但 R5 判据清单漏抄。实测（11-25）：不加这条会把 Slow Shutter Cam（6118 天）
      / Streaks（4195 天）/ HeartWatch（4005 天）等十年老品收进带 → 入带 29 个
      而不是文档说的 7 个。老品是「需求长青」的证据，不是「带的进入者」。

═══ 集群信号 ════════════════════════════════════════════════════════════
  同一品类内 ≥CLUSTER_MIN_DEVS 家独立开发者，且各自 spreadNcc ≥ CLUSTER_MIN_SPREAD
  → 触发「蓝海带告警」（例：「付费相机工具带 4 家」）。
  🔴 必须按「独立开发者数」而不是「App 数」计——同一开发者上架 3 个 App
     不是 3 家验证。

═══ 可证伪断言（接 topic_tracker 四态裁决）═══════════════════════════════
  CLAIM = 「付费轻工具带的新进入者在 14 天内 liveNcc 中位数 ≥ 5」
    metric = blueocean_entrant_live_median · 方向 gte · 阈值 CLAIM_THRESHOLD
    只认新进入者 = releaseDays ≤ ENTRANT_MAX_RELEASE_DAYS（30）。
    取值日 = min(进入日 + 14 天, 数据日)。进入日 ≥14 天的样本才「成熟」，
    **中位数只用成熟样本**；未满 14 天的（immature）还在铺，不计入、单独暴露。
  🔴 为什么这样切（11-25 真实数据校准）：Pocket Mac Lab（上架 24 天）
     chartFirst=11-04，数据日 11-25 距进入 21 天 ≥14 → 观测期已满，是有效样本；
     而最初版按「进入日是否在窗口内观测到」切样本，把它和 Streaks（4195 天）
     一起扔进 unobserved → 成熟样本 0 个 → 裁决 held 是假象。
     「观测不到进入日」≠「样本无效」，要按「进入至今是否满 14 天」判。
  🔴 进入日来源：charts 只有 paid → chartFirst（首登日，项目四个「天」里精确的
     那个）；混榜 → 窗口内逐日近似（见 band_entry_date）。
  🔴 成熟样本 < CLAIM_MIN_MATURE(3) → lowSample=True：页面显式提示「不具统计
     意义」，MCP 不得把它当结论透传。无样本 ≠ 证伪（不调 judge，标 no_sample）。

═══ 产物 ════════════════════════════════════════════════════════════════
  blueocean_band.json        结构化结果（含判据参数、集群、断言裁决）
  blueocean_paid_tools.html  专题页（每卡：独立开发者验证 N 家 / 价格带 /
                             扩散中位数 / 大市场命中）
  🔴 全部落站点根目录（nginx 屏蔽 data/ → 404）。

═══ 接线 ════════════════════════════════════════════════════════════════
  run_emergence_pipeline.py 的 emit 步骤之后。
  ⚠️ 计划文档写「并入 run_pipeline.py 的 generate 阶段」是错的：
     09:00 run_pipeline → 10:15 run_emergence_pipeline → 10:30 契约审计。
     接在 09:00 读到的是**前一天**的主池，且数据日与同页其他区块错一天。
     本模块的数据唯一来源是 emergence_report.json，必须与它同链路同锁同日。
  自洽断言并入 check_opportunity_contract.py（10:30 已有的审计 cron）。

用法：
  python3 blueocean_band.py                      # 读默认 emergence_report.json
  python3 blueocean_band.py --report X.json --out Y.json --html Z.html
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import statistics
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import appstore_feed as feed  # noqa: E402
import opportunity_contract as contract  # noqa: E402
import topic_tracker  # noqa: E402  复用 judge()/STATE_LABEL，不复制阈值
from true_opportunity import classify_exclude  # noqa: E402

# ── 判据参数（唯一出处；HTML/JSON/MCP 都从这里取，不在别处重写）──────────
PRICE_MIN = 0.99
PRICE_MAX = 9.99
CATEGORY_WHITELIST = (
    "Photo & Video", "Music", "Utilities", "Productivity", "Navigation",
    "Health & Fitness",
    "Lifestyle",   # ⚠️ 见模块头「对计划文档的明示修订」
)
# 上架天数上限（入带条件 ⑥）。⚠️ 计划文档 §4.1 的数据底稿标题是「付费榜 +
# 上架 ≤120 天 + 非游戏」，但 R5 判据清单漏抄了这一条。照判据原样实现会把
# Slow Shutter Cam（6118 天）/ Streaks（4195 天）等十年老品收进带——它们是
# 「需求长青」的证据，不是「带的进入者」，混在一起会让专题页失焦（与 R3 要
# 解决的「新品被老品淹没」同病）。按文档自己的数据底稿补回。
# 🔴 与 ENTRANT_MAX_RELEASE_DAYS（30，断言用）是两个轴：120 = 「进带范围」，
#    30 = 「新进入者」（断言只问新产品进带后能不能铺开）。
BAND_MAX_RELEASE_DAYS = 120
# 集群告警：同品类 ≥3 家独立开发者，且各自 spreadNcc ≥ 5
CLUSTER_MIN_DEVS = 3
CLUSTER_MIN_SPREAD = 5
# 可证伪断言
CLAIM_ID = "blueocean_paid_light_tools"
CLAIM_TOPIC = "blueocean_paid_tools.html"
CLAIM_TITLE = "付费轻工具带的新进入者在 14 天内 liveNcc 中位数 ≥ 5"
CLAIM_METRIC = "blueocean_entrant_live_median"
CLAIM_THRESHOLD = 5
CLAIM_WINDOW_DAYS = 14
# 裁决最少需要的成熟样本数。低于此 → lowSample=True（页面提示，MCP 不得当结论透传）。
# 3 = 中位数至少由 3 个独立产品支撑；取 1/2 会让单个 App 的起落直接翻转裁决。
CLAIM_MIN_MATURE = 3
# 「新进入者」= 上架天数 ≤ 此值（与主池 NEW_RELEASE_DAYS 同为 30，但含义不同：
# 这里问的是「新上架的产品进入这个带后能不能铺开」，不是「新品/老品分栏」）
ENTRANT_MAX_RELEASE_DAYS = contract.NEW_RELEASE_DAYS

DEFAULT_REPORT = os.path.join(BASE, "emergence_report.json")
DEFAULT_OUT = os.path.join(BASE, "blueocean_band.json")
DEFAULT_HTML = os.path.join(BASE, "blueocean_paid_tools.html")

GENERATOR = "blueocean_band.py"


class ContractViolation(contract.ContractViolation):
    """蓝海带自洽断言失败。继承契约模块的异常类型，审计器可统一捕获。"""


# ── 纯函数：判据 ────────────────────────────────────────────────────────
def in_price_band(price) -> bool:
    """price 可能是 None / 0 / 0.49 / 4.99 / 29.99。非数值一律 False。"""
    try:
        p = float(price)
    except (TypeError, ValueError):
        return False
    return PRICE_MIN <= p <= PRICE_MAX


def _price_for_band(r: dict):
    """取用于价格带判定的价格 + 该价格是否可信（是否为美区价）。

    🔴🔴 11-29：price 字段的**币种曾每天漂移**（lookup 遍历 63 国，
       first-wins 决定币种）→ 实测 TypeDraw 三天分别是 CNY 15.0 /
       NGN 7900 / EUR 5.99 → 美元带把 25 个里的 21 个误判「价格出带」
       → 入带数 6 掉到 2（口径漂移，不是市场变化）。
       → generate_report.raw_lookup 已修为「美区优先」，price 现在恒为美区价。
       → 这里再兜一层：**只有美区价才参与美元带判定**；
         若该 App 只有本币价（美区不存在的区域独占产品），
         返回可信=False → 判据跳过（宁缺毋滥，不误杀）。

    返回 (price, is_usd)。
    """
    cur = (r.get("priceCurrency") or "").upper()
    p = r.get("price")
    # priceCurrency 为空 = 旧数据，假定 USD（历史 lookup 都是 us 区）
    if not cur or cur == "USD":
        return p, True
    return p, False


def is_independent(r: dict) -> bool:
    """独立开发者 = true_opportunity.classify_exclude 返回 None。
    🔴 不能自己另写大厂名单——Apple 开发者字段是子品牌名（TikTok Ltd. 不含
       bytedance），整词相等先判、再子串判，这套逻辑只有分类器里是对的。
    """
    return classify_exclude(r.get("name") or "", r.get("developer") or "") is None


def in_band(r: dict) -> bool:
    """六条判据全满足才入带。任何一条字段缺失 → 不入带（宁缺毋滥）。"""
    return not reject_reasons(r)


def _release_days_ok(r: dict) -> bool:
    rd = r.get("releaseDays")
    return isinstance(rd, int) and not isinstance(rd, bool) and 0 <= rd <= BAND_MAX_RELEASE_DAYS


def reject_reasons(r: dict) -> list:
    """返回不入带的原因列表（空列表 = 入带）。给漏斗对账与测试用。"""
    reasons = []
    if "paid" not in set(r.get("charts") or []):
        reasons.append("no_paid")
    # 🔴 11-29：价格判定用「是否美区价」兜底（本币价无法与美元带比较）。
    _p, _is_usd = _price_for_band(r)
    if not _is_usd:
        reasons.append("price_not_usd")
    elif not in_price_band(_p):
        reasons.append("price_out_of_band")
    if (r.get("category") or "") not in CATEGORY_WHITELIST:
        reasons.append("category_not_whitelisted")
    live = r.get("liveNcc")
    if isinstance(live, bool) or not isinstance(live, int) or live < contract.MIN_LIVE_NCC:
        reasons.append("live_below_min")
    if not _release_days_ok(r):
        reasons.append("release_days_out_of_band")
    if not is_independent(r):
        reasons.append("excluded_subject")
    return reasons


# ── 纯函数：进入日与断言实测值 ──────────────────────────────────────────
def band_entry_date(r: dict, window) -> str | None:
    """App 进入带内（首次出现在付费榜）的日期。返回 (date, basis)；观测不到时 date=None。

    basis 三种：
      chartFirst  charts 只有 paid → chartFirst（首登日）本身就是进付费榜的日子，
                  这是全项目四个「天」口径里精确的那个，优先用它。
      window      charts 含 free/grossing 时 chartFirst 可能是进免费榜的日子，
                  不能当付费榜进入日 → 退回窗口内逐日判定：第一个满足
                  「当天 daily.ccs ∩ ccRankByChart.paid ≠ ∅」的日期。
                  ⚠️ 近似（ccRankByChart.paid 是数据日的命中国，不分日期），
                     误差方向 = 进入日偏早 → 观测期偏长 → 对断言偏保守。
      None        free+paid 混榜且窗口首日已满足 → 进入早于窗口，观测不到。
    """
    charts = set(r.get("charts") or [])
    if charts == {"paid"}:
        cf = r.get("chartFirst")
        return (str(cf) if cf else None), "chartFirst"
    daily = (r.get("verify") or {}).get("daily") or {}
    paid_ccs = set((r.get("ccRankByChart") or {}).get("paid") or {})
    if not daily or not paid_ccs:
        return None, "unobserved"
    days = sorted(str(d) for d in (window or []) if str(d) in daily)
    if not days:
        return None, "unobserved"
    if set(daily[days[0]].get("ccs") or []) & paid_ccs:
        return None, "unobserved"
    for d in days[1:]:
        if set(daily[d].get("ccs") or []) & paid_ccs:
            return d, "window"
    return None, "unobserved"


def live_on(r: dict, day: str):
    daily = (r.get("verify") or {}).get("daily") or {}
    rec = daily.get(str(day))
    if not rec:
        return None
    return rec.get("segs") if rec.get("segs") is not None else len(rec.get("ccs") or [])


def claim_value(rows, data_date, window):
    """断言实测值：带内**新进入者**（上架 ≤30 天）在其「进入日 +14 天」的 liveNcc 中位数。

    🔴 样本纳入规则（2026-11-26 用 11-25 真实数据校准）：
      只认新进入者 = releaseDays ≤ ENTRANT_MAX_RELEASE_DAYS。老品（Streaks 4195 天）
      今天在多少国，与「新产品进入这个带后能不能铺开」无关 → 不计入。
    🔴 观测期规则：取值日 = min(进入日 + 14 天, 数据日)。
      · 已满 14 天 → 取第 14 天的 liveNcc（标准观测点）；
      · 未满 14 天 → 取数据日的 liveNcc，标 immature=True（还在铺，数字偏小是常态，
        不是证伪）。断言只用成熟样本算中位数，immature 数量单独暴露。
    ⚠️ liveNcc 在进入日当天若 daily 缺记录（掉榜日）→ 该样本取不到值 → 计入
       missing，不硬凑 0（掉榜一天 ≠ 永久铺不开）。
    """
    dd = str(data_date)
    dd_d = _date(dd)
    mature, immature, missing, not_entrant = [], [], 0, 0
    samples = []
    for r in rows or []:
        rd = r.get("releaseDays")
        if not isinstance(rd, int) or rd < 0 or rd > ENTRANT_MAX_RELEASE_DAYS:
            not_entrant += 1
            continue
        entry, basis = band_entry_date(r, window)
        e_d = _date(entry) if entry else None
        if e_d is None or dd_d is None:
            # 进入日观测不到的新品（混榜 App 早于窗口进带）→ 无法定观测点，不计
            missing += 1
            samples.append({"id": str(r.get("id")), "name": r.get("name"),
                            "entry": entry, "basis": basis, "value": None,
                            "status": "unobserved"})
            continue
        horizon = e_d + datetime.timedelta(days=CLAIM_WINDOW_DAYS)
        if horizon <= dd_d:
            target, is_mature = horizon.isoformat(), True
        else:
            target, is_mature = dd, False
        lv = live_on(r, target)
        status = "mature" if is_mature else "immature"
        note = None
        if lv is None:
            # 观测点没有记录，两种成因要分开处理：
            #  (a) 成熟样本的观测点早于 verify 窗口（daily 只覆盖 10 天）→
            #      退到窗口内**最早**有记录的日子。那是「第 14 天之后」的值，
            #      对断言 ≥ 是**下界**（只会更铺开），保守、不会假阳。
            #  (b) 观测点当天恰好掉榜 → 退到之前最近有记录的日子。
            daily = (r.get("verify") or {}).get("daily") or {}
            if is_mature and target < min(daily, default=target):
                cand = sorted(d for d in daily if live_on(r, d) is not None)
                note = f"观测点 {target} 早于窗口，取窗口内最早 {cand[0] if cand else '—'} 的值（下界）"
            else:
                cand = [d for d in sorted(daily) if d <= target and live_on(r, d) is not None]
            lv = live_on(r, cand[0]) if (is_mature and target < min(daily, default=target) and cand) else (live_on(r, cand[-1]) if cand else None)
            if lv is None:
                status = "missing"
                missing += 1
            elif note:
                status = "mature_lower_bound"
        if lv is not None:
            (mature if is_mature else immature).append(lv)
        samples.append({"id": str(r.get("id")), "name": r.get("name"),
                        "entry": entry, "basis": basis, "value": lv,
                        "target": target, "status": status, "note": note})
    vals = sorted(mature)
    median = float(statistics.median(vals)) if vals else None
    return median, {
        "matureCount": len(vals), "matureValues": vals,
        "immatureCount": len(immature), "immatureValues": sorted(immature),
        "unobservedCount": missing, "notEntrantCount": not_entrant,
        "samples": samples,
    }


def _date(s):
    try:
        return datetime.date.fromisoformat(str(s)[:10])
    except (TypeError, ValueError):
        return None


# ── 集群 ────────────────────────────────────────────────────────────────
def detect_clusters(rows):
    """同品类 ≥3 家独立开发者且各自 spreadNcc ≥5 → 集群告警。"""
    by_cat = {}
    for r in rows or []:
        by_cat.setdefault(r.get("category") or "—", []).append(r)
    out = []
    for cat, items in by_cat.items():
        devs = {r.get("developer") for r in items if r.get("developer")}
        strong = [r for r in items if (r.get("spreadNcc") or 0) >= CLUSTER_MIN_SPREAD]
        strong_devs = {r.get("developer") for r in strong if r.get("developer")}
        if len(strong_devs) >= CLUSTER_MIN_DEVS:
            spreads = sorted((r.get("spreadNcc") or 0) for r in strong)
            out.append({
                "category": cat,
                "appCount": len(items),
                "devCount": len(devs),
                "strongApps": len(strong),
                "strongDevs": len(strong_devs),
                "spreadMedian": float(statistics.median(spreads)),
                "appIds": sorted(str(r.get("id")) for r in strong),
            })
    out.sort(key=lambda c: (-c["strongDevs"], -c["spreadMedian"], c["category"]))
    return out


# ── 主计算 ──────────────────────────────────────────────────────────────
def build(report: dict) -> dict:
    """纯函数：emergence_report dict → blueocean_band dict。不做任何 IO。"""
    by = report.get("byLine") or {}
    rows = list(by.get("game") or []) + list(by.get("nongame") or [])
    window = report.get("window") or []
    data_date = str(report.get("dataDate") or "")

    hit, funnel = [], {}
    # 宽口径池：满足 ①~④⑥（不加 ⑤ 上架 ≤120）。给集群检测用。
    # 🔴 为什么集群要用宽口径：「进带」问的是「谁刚进来」（要新），「集群」问的是
    #    「这个品类有没有多人独立验证」（要成熟）。两者是不同的问题，不该共用
    #    同一个上架天数门槛。实测 11-25：胶片相机带的独立验证者 IIWII(322 天)/
    #    YoungPhoto(152 天)/EE35(3296 天) 全是老品，用 ≤120 卡会把这条已验证的
    #    带整条抹掉。老品只进集群计数，不进带内卡片（items 仍只收 ≤120）。
    wide = []
    for r in rows:
        reasons = reject_reasons(r)
        if not reasons:
            hit.append(r)
            wide.append(r)
        elif reasons == ["release_days_out_of_band"]:
            # 🔴 严格相等，不是「不包含」：宽口径 = **只**因上架天数被拒。
            #    曾踩坑：写成 `"release_days_out_of_band" not in reasons` 会把
            #    「免费游戏（价格带外 + 品类不在白名单，恰好上架 ≤120）」整批放进
            #    宽口径池 → Games 成了头号集群（10 家）。排除原因是多条独立判定的
            #    并集，「没有 A 这条原因」≠「只有 A 这条原因」。
            wide.append(r)
        for k in reasons:
            funnel[k] = funnel.get(k, 0) + 1

    # 同一 App 可能同时是多条原因；funnel 用「原因计数」，另给 pool/appCount 对账
    devs = {r.get("developer") for r in hit if r.get("developer")}
    hit.sort(key=lambda r: (-(r.get("spreadNcc") or 0), -(r.get("liveNcc") or 0)))

    items = []
    for r in hit:
        v = r.get("verify") or {}
        items.append({
            "id": str(r.get("id")),
            "name": r.get("name"),
            "developer": r.get("developer"),
            "category": r.get("category"),
            "price": r.get("price"),
            "charts": r.get("charts"),
            "releaseDays": r.get("releaseDays"),
            "releaseDate": r.get("releaseDate"),
            "liveNcc": r.get("liveNcc"),
            "spreadNcc": r.get("spreadNcc"),
            "postExpansionAddedCcs": v.get("postExpansionAddedCcs"),
            "bigHits": r.get("bigHits") or [],
            "signalType": r.get("signalType"),
            "scoreTotal": (r.get("score") or {}).get("total"),
            "entrant": isinstance(r.get("releaseDays"), int)
                        and 0 <= r["releaseDays"] <= ENTRANT_MAX_RELEASE_DAYS,
        })
        entry, basis = band_entry_date(r, window)
        items[-1]["bandEntryDate"] = entry
        items[-1]["bandEntryBasis"] = basis

    clusters = detect_clusters(wide)
    for c in clusters:
        # 集群成员里区分「带内新进入者」与「老品验证者」，读者一眼看出带的成熟度构成
        c["entrantAppIds"] = sorted(str(r.get("id")) for r in hit
                                    if r.get("category") == c["category"]
                                    and str(r.get("id")) in set(c["appIds"]))
        c["veteranAppIds"] = sorted(set(c["appIds"]) - set(c["entrantAppIds"]))
        c["veteranExamples"] = sorted(
            ({"id": str(r.get("id")), "name": r.get("name"), "releaseDays": r.get("releaseDays")}
             for r in wide
             if r.get("category") == c["category"] and str(r.get("id")) in set(c["appIds"])
             and str(r.get("id")) not in set(c["entrantAppIds"])),
            key=lambda x: -(x["releaseDays"] or 0))[:3]
    spread_vals = sorted((r.get("spreadNcc") or 0) for r in hit)
    live_vals = sorted((r.get("liveNcc") or 0) for r in hit)

    median, claim_detail = claim_value(hit, data_date, window)
    # 🔴 复用 topic_tracker.judge()：同一函数、同一 z 阈值。median=None（无成熟样本）
    #    时不能调 judge（judge 把 0 当 misread）—— 无样本 ≠ 证伪，单独标 no_sample。
    # 🔴 成熟样本 < CLAIM_MIN_MATURE 个时裁决「不具统计意义」：仍给出 state 供连续
    #    观测，但 lowSample=True，页面显式提示，MCP 侧不得把它当结论透传。
    low_sample = (median is None) or (claim_detail.get("matureCount", 0) < CLAIM_MIN_MATURE)
    if median is None:
        verdict_state, z = "no_sample", None
    else:
        verdict_state = topic_tracker.judge(median, CLAIM_THRESHOLD, "gte")
        z = median / CLAIM_THRESHOLD if CLAIM_THRESHOLD else None

    return {
        "generator": GENERATOR,
        "dataDate": data_date,
        "window": window,
        "expansionDays": report.get("expansionDays") or [],
        "params": {
            "priceMin": PRICE_MIN, "priceMax": PRICE_MAX,
            "categoryWhitelist": list(CATEGORY_WHITELIST),
            "minLiveNcc": contract.MIN_LIVE_NCC,
            "bandMaxReleaseDays": BAND_MAX_RELEASE_DAYS,
            "clusterMinDevs": CLUSTER_MIN_DEVS,
            "clusterMinSpread": CLUSTER_MIN_SPREAD,
            "entrantMaxReleaseDays": ENTRANT_MAX_RELEASE_DAYS,
            "source": "emergence_report.json byLine（蓝海带 ⊆ 新涌现主池）",
        },
        "summary": {
            "appCount": len(hit),
            "devCount": len(devs),
            "spreadMedian": float(statistics.median(spread_vals)) if spread_vals else None,
            "liveMedian": float(statistics.median(live_vals)) if live_vals else None,
            "entrantCount": sum(1 for i in items if i["entrant"]),
            "clusterCount": len(clusters),
            "clusterAlert": any(c["strongDevs"] >= CLUSTER_MIN_DEVS for c in clusters),
            "poolCount": len(rows),
        },
        "funnel": {
            "pool": len(rows),
            **funnel,
            "inBand": len(hit),
            "widePool": len(wide),
            "note": "原因计数：一个 App 可同时命中多条原因，故各原因之和 ≥ pool - inBand；"
                    "widePool = 不卡上架天数的宽口径池（仅用于集群检测）",
        },
        "clusters": clusters,
        "claim": {
            "id": CLAIM_ID, "topic": CLAIM_TOPIC, "title": CLAIM_TITLE,
            "metric": CLAIM_METRIC, "direction": "gte",
            "threshold": CLAIM_THRESHOLD, "windowDays": CLAIM_WINDOW_DAYS,
            "value": median, "z": round(z, 3) if z is not None else None,
            "state": verdict_state,
            "stateLabel": ("无可计算样本" if verdict_state == "no_sample"
                           else topic_tracker.STATE_LABEL.get(verdict_state, verdict_state)),
            "lowSample": low_sample,
            "minMatureForVerdict": CLAIM_MIN_MATURE,
            "detail": claim_detail,
        },
        "items": items,
        # 宽口径池的 appid（集群成员的合法范围）。给 assert_band 对账用——
        # 集群可以含老品验证者，但必须来自「满足其余五条判据」的池，不能凭空出现。
        "clusterPoolIds": sorted(str(r.get("id")) for r in wide),
    }


# ── 自洽断言 ────────────────────────────────────────────────────────────
def assert_band(doc: dict, where: str = "blueocean_band.json"):
    """对已生成的蓝海带产物跑不变式。审计器（check_opportunity_contract）直接复用。"""
    if doc.get("generator") != GENERATOR:
        raise ContractViolation(f"{where}: generator 不是 {GENERATOR}")
    items = doc.get("items") or []
    p = doc.get("params") or {}
    s = doc.get("summary") or {}
    # ① 每条都满足判据（防上游手改/字段漂移）
    for i in items:
        if "paid" not in set(i.get("charts") or []):
            raise ContractViolation(f"{where}: {i.get('name')} 不含 paid 榜却入带")
        pr = i.get("price")
        if not (isinstance(pr, (int, float)) and p.get("priceMin", PRICE_MIN) <= pr <= p.get("priceMax", PRICE_MAX)):
            raise ContractViolation(f"{where}: {i.get('name')} 价格 {pr} 在带外")
        if (i.get("category") or "") not in set(p.get("categoryWhitelist") or CATEGORY_WHITELIST):
            raise ContractViolation(f"{where}: {i.get('name')} 品类 {i.get('category')} 不在白名单")
        if not isinstance(i.get("liveNcc"), int) or i["liveNcc"] < p.get("minLiveNcc", contract.MIN_LIVE_NCC):
            raise ContractViolation(f"{where}: {i.get('name')} liveNcc={i.get('liveNcc')} 低于门槛")
        rd = i.get("releaseDays")
        if not isinstance(rd, int) or isinstance(rd, bool) or not (0 <= rd <= p.get("bandMaxReleaseDays", BAND_MAX_RELEASE_DAYS)):
            raise ContractViolation(f"{where}: {i.get('name')} 上架天数 {rd} 超出进带范围")
        if not is_independent(i):
            raise ContractViolation(f"{where}: {i.get('name')} 开发者 {i.get('developer')} 是排除主体")
    # ② 计数一致
    if s.get("appCount") != len(items):
        raise ContractViolation(f"{where}: summary.appCount={s.get('appCount')} ≠ items={len(items)}")
    devs = {i.get("developer") for i in items if i.get("developer")}
    if s.get("devCount") != len(devs):
        raise ContractViolation(f"{where}: summary.devCount={s.get('devCount')} ≠ 实际 {len(devs)}")
    ids = [i.get("id") for i in items]
    if len(ids) != len(set(ids)):
        raise ContractViolation(f"{where}: items 存在重复 appid")
    # ③ 集群满足触发条件，且是宽口径池的子集；entrant/veteran 划分互斥且并集=appIds
    wide_ids = set(doc.get("clusterPoolIds") or [])
    item_ids = set(ids)
    if not item_ids <= wide_ids:
        raise ContractViolation(f"{where}: 带内 items 有 {len(item_ids - wide_ids)} 个不在宽口径池")
    for c in doc.get("clusters") or []:
        if c.get("strongDevs", 0) < p.get("clusterMinDevs", CLUSTER_MIN_DEVS):
            raise ContractViolation(f"{where}: 集群 {c.get('category')} strongDevs={c.get('strongDevs')} 未达门槛却告警")
        cids = set(c.get("appIds") or [])
        if not cids <= wide_ids:
            raise ContractViolation(f"{where}: 集群 {c.get('category')} 含宽口径池外的 App")
        ent, vet = set(c.get("entrantAppIds") or []), set(c.get("veteranAppIds") or [])
        if ent & vet or (ent | vet) != cids:
            raise ContractViolation(f"{where}: 集群 {c.get('category')} entrant/veteran 划分不互斥或不完整")
        if not ent <= item_ids:
            raise ContractViolation(f"{where}: 集群 {c.get('category')} 的 entrant 含带外 App")
    if bool(s.get("clusterAlert")) != any(c.get("strongDevs", 0) >= p.get("clusterMinDevs", CLUSTER_MIN_DEVS) for c in doc.get("clusters") or []):
        raise ContractViolation(f"{where}: summary.clusterAlert 与 clusters 不一致")
    # ④ 漏斗对账：pool - inBand ≤ 各原因计数之和（一个 App 可多原因）
    f = doc.get("funnel") or {}
    reason_sum = sum(v for k, v in f.items() if k not in ("pool", "inBand", "note"))
    if f.get("pool", 0) - f.get("inBand", 0) > reason_sum:
        raise ContractViolation(f"{where}: 漏斗原因计数之和 {reason_sum} < 被排除数 {f.get('pool', 0) - f.get('inBand', 0)}")
    # ⑤ 断言状态合法 + lowSample 与成熟样本数一致
    cl = doc.get("claim") or {}
    if cl.get("state") not in ("held", "strengthened", "refine", "misread", "no_sample"):
        raise ContractViolation(f"{where}: claim.state 非法：{cl.get('state')}")
    mature = (cl.get("detail") or {}).get("matureCount", 0)
    if bool(cl.get("lowSample")) != (mature < int(cl.get("minMatureForVerdict", CLAIM_MIN_MATURE))):
        raise ContractViolation(f"{where}: claim.lowSample={cl.get('lowSample')} 与 matureCount={mature} 不一致")
    if cl.get("state") == "no_sample" and mature != 0:
        raise ContractViolation(f"{where}: state=no_sample 但 matureCount={mature}")
    return True


# ── 渲染 ────────────────────────────────────────────────────────────────
def _esc(value):
    import html as _h
    return _h.escape(str(value if value is not None else ""), quote=True)


def _price(value):
    try:
        return f"${float(value):.2f}"
    except (TypeError, ValueError):
        return "—"


def _country_names(codes, limit=6):
    codes = [c for c in (codes or []) if c]
    if not codes:
        return "—"
    names = [feed.COUNTRY_NAME.get(c, c) for c in codes[:limit]]
    more = f" +{len(codes) - limit}" if len(codes) > limit else ""
    return "、".join(names) + more


def _chart_names(charts):
    return " / ".join(feed.TYPE_NAME.get(c, c) for c in (charts or [])) or "—"


def _qimai_url(i):
    """七麦链接：优先该 App 命中的大市场里等级最高的店面（与 emit_emergence 同策略）。"""
    aid = str(i.get("id") or "").strip()
    if not aid.isdigit():
        return ""
    for c in feed.QIMAI_PRIMARY:
        if c in set(i.get("bigHits") or []):
            return feed.qimai_url(aid, c)
    return feed.qimai_url(aid, "us")


_CLAIM_STYLE = {
    "strengthened": ("观点被加强", "#15803d", "#f0fdf4", "#bbf7d0"),
    "held": ("结论仍成立", "#3654c8", "#f4f7ff", "#c7d2fe"),
    "refine": ("需修正措辞", "#b45309", "#fffbeb", "#fde68a"),
    "misread": ("信号误读", "#b91c1c", "#fef2f2", "#fecaca"),
    "no_sample": ("无可计算样本", "#667085", "#f8f9fc", "#e6e9f0"),
}


def render_html(doc: dict) -> str:
    """纯函数：blueocean_band dict → 专题页 HTML。所有动态文本必须 _esc()。"""
    s = doc.get("summary") or {}
    p = doc.get("params") or {}
    cl = doc.get("claim") or {}
    items = doc.get("items") or []
    clusters = doc.get("clusters") or []
    f = doc.get("funnel") or {}
    label, fg, bg, border = _CLAIM_STYLE.get(cl.get("state"), _CLAIM_STYLE["no_sample"])
    generated = datetime.datetime.now().astimezone().isoformat(timespec="seconds")

    # 集群带
    cluster_html = ""
    if clusters:
        chips = ""
        for c in clusters:
            vets = c.get("veteranExamples") or []
            vet_txt = ("老品验证者：" + "、".join(
                f"{_esc(v.get('name'))}（{_esc(v.get('releaseDays'))} 天）" for v in vets)) if vets else "暂无老品验证者"
            chips += (f'<div class="band"><div class="bh"><b>{_esc(c["category"])}</b>'
                      f'<span class="alert">蓝海带告警</span></div>'
                      f'<div class="bm"><span>独立开发者 <b>{_esc(c["strongDevs"])}</b> 家</span>'
                      f'<span>扩散中位数 <b>{_esc(c["spreadMedian"])}</b> 国</span>'
                      f'<span>新进入者 <b>{_esc(len(c.get("entrantAppIds") or []))}</b> 个</span>'
                      f'<span>老品验证者 <b>{_esc(len(c.get("veteranAppIds") or []))}</b> 个</span></div>'
                      f'<div class="bv">{_esc(vet_txt)}</div></div>')
        cluster_html = f'<section><h2>品类集群 <small>{len(clusters)} 条带</small></h2><p class="note">集群口径 = 宽口径池（不卡上架天数）：「这个品类有没有多人独立验证」与「谁刚进来」是两个问题，老品是最强验证证据。</p>{chips}</section>'
    else:
        cluster_html = ('<section><h2>品类集群 <small>0</small></h2>'
                        '<p class="empty">本日无品类满足「≥3 家独立开发者且各自扩散 ≥5 国」。</p></section>')

    cards = ""
    for i in items:
        chips = [f'<span class="badge">{_esc(i.get("category"))}</span>',
                 f'<span class="badge">{_esc(_chart_names(i.get("charts")))}</span>']
        if i.get("entrant"):
            chips.append('<span class="badge new">新进入者</span>')
        in_cluster = any(str(i.get("id")) in set(c.get("appIds") or []) for c in clusters)
        if in_cluster:
            chips.append('<span class="badge cluster">集群成员</span>')
        entry = i.get("bandEntryDate")
        basis = i.get("bandEntryBasis")
        if entry:
            entry_txt = f"{_esc(entry)}（{'首登日' if basis == 'chartFirst' else '窗口内'}）"
        else:
            entry_txt = "早于窗口（未观测）"
        cards += f"""<article class="card">
  <div class="chead">
    <a class="cname" href="{_esc(_qimai_url(i))}" target="_blank" rel="noopener">{_esc(i.get("name") or "未命名")}</a>
    <div class="price">{_esc(_price(i.get("price")))}</div>
  </div>
  <div class="badges">{''.join(chips)}</div>
  <div class="dev">{_esc(i.get("developer") or "—")}</div>
  <div class="metrics">
    <span>当日在榜 <b>{_esc(i.get("liveNcc"))}</b> 国</span>
    <span>窗口扩散 <b>{_esc(i.get("spreadNcc"))}</b> 国</span>
    <span>扩容后净新增 <b>{_esc(i.get("postExpansionAddedCcs"))}</b> 国</span>
    <span>上架 <b>{_esc(i.get("releaseDays"))}</b> 天</span>
    <span>进入带内 <b>{entry_txt}</b></span>
    <span>信号分型 <b>{_esc(i.get("signalType") or "—")}</b></span>
  </div>
  <div class="foot">
    <span>大市场命中：{_esc(_country_names(i.get("bigHits")))}</span>
    <span>独立开发者验证：<b>{_esc(s.get("devCount"))}</b> 家（全带）</span>
  </div>
</article>"""

    wl = " / ".join(p.get("categoryWhitelist") or CATEGORY_WHITELIST)
    detail = cl.get("detail") or {}
    return f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>蓝海带 · 付费榜轻量专业工具 · App Store 多市场榜单</title>
<style>
:root{{--bg:#f6f7fb;--surface:#fff;--ink:#1f2733;--muted:#667085;--line:#e6e9f0;--accent:#3654c8}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:14px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif}}
a{{color:inherit;text-decoration:none}}.wrap{{max-width:1280px;margin:0 auto;padding:28px 22px 60px}}
header{{background:var(--surface);border:1px solid var(--line);border-radius:14px;padding:24px 26px;margin-bottom:18px}}
h1{{margin:0 0 6px;font-size:26px}}.sub{{color:var(--muted);font-size:13px}}
.tomap{{float:right;color:var(--accent);font-size:13px;margin-top:-30px}}
.kpis{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin-top:18px}}
.kpi{{background:#fafbff;border:1px solid var(--line);border-radius:10px;padding:10px 12px}}.kpi b{{display:block;font-size:20px}}.kpi span{{color:var(--muted);font-size:12px}}
.method{{background:#fffdf7;border:1px solid #f0e2bd;border-radius:12px;padding:14px 18px;margin-bottom:20px;color:#5b4a2b;font-size:13px}}
.method code{{background:#f5ecd4;padding:1px 5px;border-radius:4px}}
section{{margin:26px 0}}h2{{font-size:18px;margin:0 0 10px}}h2 small{{color:var(--muted);font-size:12px;margin-left:6px}}
.note{{color:var(--muted);font-size:12px;margin:0 0 12px}}.empty{{color:var(--muted);background:var(--surface);border:1px dashed var(--line);padding:18px;border-radius:10px}}
.verdict{{border:1px solid {border};background:{bg};border-radius:12px;padding:14px 18px;margin-bottom:20px}}
.verdict .vl{{display:inline-block;color:{fg};border:1px solid {border};background:{bg};border-radius:999px;padding:1px 10px;font-size:12px;font-weight:650}}
.verdict b{{color:{fg}}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(310px,1fr));gap:12px}}
.card{{background:var(--surface);border:1px solid var(--line);border-radius:12px;padding:14px 15px;display:flex;flex-direction:column;gap:9px}}
.chead{{display:flex;justify-content:space-between;gap:10px;align-items:flex-start}}.cname{{font-weight:650;font-size:15px;line-height:1.35;word-break:break-word}}.cname:hover{{color:var(--accent)}}
.price{{font-size:18px;font-weight:700;color:var(--accent);white-space:nowrap}}
.badges{{display:flex;gap:5px;flex-wrap:wrap}}.badge{{font-size:11px;border:1px solid var(--line);background:#f8f9fc;border-radius:999px;padding:1px 7px;color:var(--muted)}}
.badge.new{{background:#ecfdf5;border-color:#a7f3d0;color:#047857}}.badge.cluster{{background:#eef2ff;border-color:#c7d2fe;color:#4338ca}}
.dev{{color:var(--muted);font-size:12px;word-break:break-word}}
.metrics{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:3px 10px;font-size:12px;color:var(--muted)}}.metrics b{{color:var(--ink)}}
.foot{{border-top:1px dashed var(--line);padding-top:8px;color:var(--muted);font-size:11px;display:flex;flex-direction:column;gap:2px}}
.band{{background:var(--surface);border:1px solid var(--line);border-left:4px solid var(--accent);border-radius:10px;padding:12px 14px;margin-bottom:10px}}
.bh{{display:flex;justify-content:space-between;align-items:center;gap:10px}}.alert{{color:#b45309;background:#fff7ed;border:1px solid #fed7aa;border-radius:999px;padding:1px 9px;font-size:11px;font-weight:650}}
.bm{{display:flex;gap:18px;flex-wrap:wrap;color:var(--muted);font-size:12px;margin-top:6px}}.bm b{{color:var(--ink)}}
.bv{{color:var(--muted);font-size:12px;margin-top:4px}}
footer{{color:var(--muted);font-size:12px;margin-top:30px;border-top:1px solid var(--line);padding-top:14px}}
@media(max-width:640px){{.wrap{{padding:16px 12px 40px}}.tomap{{float:none;display:block;margin:8px 0 0}}.metrics{{grid-template-columns:1fr}}}}
</style></head><body><div class="wrap">
<header>
  <a class="tomap" href="index.html">返回首页 / 报告地图</a>
  <h1>蓝海带 · 付费榜轻量专业工具</h1>
  <div class="sub">数据日 {_esc(doc.get("dataDate"))} · 窗口 {_esc((doc.get("window") or ["—"])[0])} ~ {_esc((doc.get("window") or ["—"])[-1])} · 来源：新涌现主池的结构性切片</div>
  <div class="kpis">
    <div class="kpi"><b>{_esc(s.get("appCount"))}</b><span>带内 App</span></div>
    <div class="kpi"><b>{_esc(s.get("devCount"))}</b><span>独立开发者</span></div>
    <div class="kpi"><b>{_esc(s.get("spreadMedian"))}</b><span>扩散中位数（国）</span></div>
    <div class="kpi"><b>{_esc(s.get("liveMedian"))}</b><span>当日在榜中位数</span></div>
    <div class="kpi"><b>{_esc(s.get("entrantCount"))}</b><span>新进入者（≤{_esc(p.get("entrantMaxReleaseDays"))} 天）</span></div>
    <div class="kpi"><b>{_esc(s.get("clusterCount"))}</b><span>蓝海带告警</span></div>
  </div>
</header>
<div class="method">
  <b>判据</b>（六条全满足）：付费榜在 charts（不要求独占）× 价格带 <code>{_esc(_price(p.get("priceMin")))}–{_esc(_price(p.get("priceMax")))}</code> ×
  品类白名单 <code>{_esc(wl)}</code> × 当日在榜 ≥{_esc(p.get("minLiveNcc"))} 国 × 上架 ≤{_esc(p.get("bandMaxReleaseDays"))} 天 × 独立开发者（复用 true_opportunity 分类器）。<br>
  <b>边界</b>：本带 ⊆ <a href="emergence.html">新涌现主池</a>（{_esc(f.get("pool"))} 个计分候选），不另扫榜单；主池外的不计入。
  漏斗：主池 {_esc(f.get("pool"))} → 入带 {_esc(f.get("inBand"))}；被排除原因（可重叠）：
  无付费榜 {_esc(f.get("no_paid", 0))} · 价格带外 {_esc(f.get("price_out_of_band", 0))} · 非美区价 {_esc(f.get("price_not_usd", 0))} · 品类不在白名单 {_esc(f.get("category_not_whitelisted", 0))} · 覆盖不足 {_esc(f.get("live_below_min", 0))} · 上架超 {_esc(f.get("release_days_out_of_band", 0))} · 排除主体 {_esc(f.get("excluded_subject", 0))}。
</div>
<div class="verdict">
  <div class="vl">{_esc(label)}</div>
  <div><b>可证伪断言</b>：{_esc(cl.get("title"))}。
  实测中位数 <b>{_esc(cl.get("value"))}</b> 国（阈值 {_esc(cl.get("threshold"))}，z={_esc(cl.get("z"))}）；
  成熟样本 {_esc(detail.get("matureCount", 0))} 个（进入满 14 天）；未满 14 天 {_esc(detail.get("immatureCount", 0))} 个（不计入，还在铺）；进入日观测不到 {_esc(detail.get("unobservedCount", 0))} 个；非新进入者 {_esc(detail.get("notEntrantCount", 0))} 个（老品，不计入）。
  裁决规则与专题系统同源（倍数 z：≥1.5 加强 / &lt;0.67 需修正 / 归零 误读），每日重算。
  {_esc('⚠️ 成熟样本不足 ' + str(CLAIM_MIN_MATURE) + ' 个，当前裁决不具统计意义，仅供参考。') if (detail.get("matureCount", 0) < CLAIM_MIN_MATURE) else ""}</div>
</div>
{cluster_html}
<section><h2>带内 App <small>{len(items)} 个 · 按窗口扩散降序</small></h2>
<p class="note">「独立开发者验证 N 家」= 全带独立开发者数，不是该品类数；品类级数字看上方集群带。买断制付费工具无留存飞轮，与免费榜不同权，单独看。</p>
{cards if cards else '<p class="empty">本日主池内无 App 满足五条判据。</p>'}
</section>
<footer>生成器：{GENERATOR} · 数据同源 emergence_report.json · 本页由服务器 cron 日更，生成时间 {_esc(generated)}</footer>
</div>
<script src="app_hover.js?v=20261125d"></script>
</body></html>"""


# ── IO ──────────────────────────────────────────────────────────────────
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", default=DEFAULT_REPORT)
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--html", dest="html_out", default=DEFAULT_HTML)
    args = ap.parse_args()

    with open(args.report, encoding="utf-8") as f:
        report = json.load(f)
    doc = build(report)
    # 🔴 写盘前跑自洽断言；不自洽的页面绝不推线上。
    assert_band(doc, where=os.path.basename(args.out))
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    with open(args.html_out, "w", encoding="utf-8") as f:
        f.write(render_html(doc))

    s = doc["summary"]
    cl = doc["claim"]
    print(f"数据日 {doc['dataDate']}｜主池 {s['poolCount']} → 入带 {s['appCount']} App / {s['devCount']} 家独立开发者"
          f"｜扩散中位数 {s['spreadMedian']}｜集群告警 {s['clusterCount']}｜断言 {cl['state']}（值 {cl['value']}）")
    for c in doc["clusters"]:
        print(f"  集群 · {c['category']}: {c['strongDevs']} 家独立开发者 / 扩散中位数 {c['spreadMedian']}")
    print(f"→ {args.out}\n→ {args.html_out}")


if __name__ == "__main__":
    import mem_guard
    mem_guard.maybe_install()
    main()
