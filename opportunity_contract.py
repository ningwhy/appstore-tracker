#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""机会口径唯一出处 + 生成后一致性断言（P1-2，11-25）。

🔴 为什么立这个模块
────────────────────────────────────────────────────────────────
完整审查（11-25 §D）发现「机会定义」有多套并存：
  · 真机会页：30 天内全球首现 / 首次进大市场 + 六重硬过滤
  · 新涌现页：10 天双口径首现 + 逐日差分 + 轨迹闸门
  · rising-stars：相对基线名次改善 ≥20 位
  · MCP / 前端：chartFirstToday / releaseDays≤1 / newToday 混用
并且 `nCc`（窗口累计覆盖）与 `liveNcc`（当日在榜）在不同页面混用，
`CHART_WEIGHT` 定义在 market_tiers 却在多个生成器里各自复制，
采集扩容日 `{"2026-11-21"}` 更是在 3 个模块里各写一份。

口径散落 → 同名指标两页不一致、改了一处忘了另一处、页面数字对不上
却仍然照常生成（静默降级）。本模块做两件事，**不改任何打分权重/算法**：
  ① 声明口径（文字 + 常量），供生成器 / MCP / 前端共同引用；
  ② 生成后断言：数字对不上直接 raise，绝不静默出页面。

🔴 边界
────────────────────────────────────────────────────────────────
· 权重、市场分档、加权名次的**数值**唯一出处仍是 `market_tiers.py`；
  本模块只转引，绝不复制一份数字。
· 各页「窗口长度 / 准入判据」本来就不同，这里不强行统一成一个数，
  而是把差异显式登记，避免被误当成同一个指标。
· 断言只校验不变式，不参与打分、不改写数据。
"""
from __future__ import annotations

import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import market_tiers  # noqa: E402

# ══════════════════════════════════════════════════════════════════════
# ① 共享常量（原本散落 3~4 处，改这里即全站生效）
# ══════════════════════════════════════════════════════════════════════
# 🔴 采集扩容日：当天 63 国全量首次入档，chartFirst 全是伪首现，整日剔除。
#    任何「跨日 / 首现 / 轨迹」判据都必须用这同一份集合。
EXPANSION_DAYS = frozenset({"2026-11-21"})

# 生产准入门槛：真机会页与 10 天新涌现扫描共用（MEMORY 铁律：两处必须一致）
MIN_LIVE_NCC = 3       # 当日在榜国家数下限
MIN_SEEN_DAYS = 3      # 在榜天数下限（与采集规模无关）
BIG_EFF_MAX = 10       # 大市场直通：等效名次上限
BIG_SEEN_DAYS = 7      # 大市场直通：在榜天数下限

# 窗口 / 新鲜度
EMERGENCE_WINDOW_DAYS = 10     # 新涌现页：10 天滚动窗
TRUE_OPP_WINDOW_DAYS = 30      # 真机会页：30 天首现窗
TRUE_OPP_FRESH_DAYS = 7        # 真机会页：本周新增 = 近 7 天
# 🔴 12-17 早期页「新冒头」轨：首次上榜距今 ≤14 天。
#    这是一条**展示分轨**，不是改回测定稿的早期分公式（30-90 天满分不动）：
#    回测证明 0-30 天假阳性 48.4%，但用户要「尽早发现」，所以把刚首现的
#    标的单独成轨、按新鲜度加权排前面，风险由页面文案明示。
NEWLY_FRESH_DAYS = 14
NEWLY_BONUS_PER_DAY = 1.5      # 新鲜度加成：首现每近 1 天 +1.5 分（14 天 = 0，今天 = 21）
# 🔴 12-17 社媒取证层新鲜度上限：超过即不许标「已取证」。
SOCIAL_EVIDENCE_MAX_AGE_DAYS = 7
NEW_RELEASE_DAYS = 30          # 上架 ≤30 天算「新品」（与上榜新鲜度是两个轴）
MARKET_FRESH_MAX = 10          # market 粒度可信度：chartDays ≤10 才可能是真首登
# 🔴 market 粒度的第二条可信路径（11-26 线上重跑发现 R2 误杀）
#   MARKET_FRESH_MAX 想挡的是「补采老品冒充首登」（11-22 扩容后 WhatsApp/GTA 等
#   91 天在榜的老品一次性触发 market）。但它用「chartDays 小」代理「不是补采」，
#   会误杀「上架后一直在榜的新品」——它们的 chartDays 随上架天数自然增长。
#   实测被误杀的 TypeDraw chartDays=35/releaseDays=36、Pocket Mac Lab 22/24：
#   chartDays ≈ releaseDays = 上架以来基本一直在榜，首登是真实扩散而非补采。
#   → 判据：chartDays ≥ MARKET_FRESH_RATIO × releaseDays 时同样承认 market。
#   数据分离度（11-25 旧主池 220 个被剔对象）：ratio≥0.5 的 13 个全是 15~152 天
#   的新品/准新品；>365 天且 ratio≥0.5 的老品 = 0（老品 chartDays 被采集历史
#   长度封顶，ratio 天然低）。取 0.5 = 「上架以来至少一半时间在榜」。
#   🔴 没有这条，R2 会清空全部「付费独占 + 上架 11~120 天」的 App —— 正是
#      R5 蓝海带的定义域：R2 在它们到达 R5 之前就把整个目标人群删光了。
MARKET_FRESH_RATIO = 0.5
MARKET_FRESH_REL_MAX = 365     # 安全阀：ratio 路径只对上架 ≤365 天的产品生效（防采集历史变长后老品 ratio 抬升）
WATCHLIST_MAX = 30             # R6 观察名单上限（人工复核入口，不是第二个主池）
# 🔴 R6 观察名单的准入判据（11-26 线上重跑发现 watchlist 恒为 0）
#   实现曾借用 scan 的 `pass` 开关筛观察候选 —— 但 pass = pass_breadth ∨ pass_big，
#   liveNcc<3 时只能走 pass_big，而 pass_big 要求「大市场等效名次 ≤10 **且** 在榜 ≥7 天」。
#   于是观察层的实际条件变成四重叠加，线上一个样本都没有（「观察候选 0 个」）。
#   🔴 观察层是人工复核入口，不是主池的影子：**不借用 pass**，用自己的判据。
#   计划文档 §R6 的原意就是「2 国在榜 + 其中 1 国是大市场 Top20」：
WATCH_BIG_RANK_MAX = 20        # 观察名单：大市场名次上限（主池直通是 10）
WATCH_MIN_SEEN_DAYS = 3        # 观察名单：在榜天数下限（主池直通是 7）

# ══════════════════════════════════════════════════════════════════════
# ② 口径字典（MCP 工具直接下发，Agent 不用猜字段名）
# ══════════════════════════════════════════════════════════════════════
NEW_SIGNAL_KINDS = {
    "chartFirstToday": {
        "label": "全球首次进榜",
        "definition": "该 App 在全部采集历史里第一次出现在任意国家任意榜单。",
        "note": "与 releaseDays 无关；老品换榜出海也可以是「首次进榜」。",
    },
    "marketFirstToday": {
        "label": "新市场首登",
        "definition": "该 App 今天第一次出现在某个国家，但此前已在别国上榜。",
        "note": "🔴 采集扩容会让所有老品一次性触发，必须叠加 chartDays 新鲜度门槛。",
    },
    "segFirstToday": {
        "label": "段级首登",
        "definition": "该 App 今天第一次出现在某个 (国家, 榜型) 分段。",
        "note": "粒度最细，噪声最大，不能单独当机会。",
    },
    "chartReentryToday": {
        "label": "回归榜",
        "definition": "此前上过榜、断档后今天重新出现。",
        "note": "🔴 不是新 App，绝不能与「当日新上榜」混为一谈。",
    },
}

DAY_METRICS = {
    "releaseDays": "上架天数（自 App Store 上架日起算）；≠ 上榜天数。",
    "chartDays": "上榜天数（含断档，按段采集日历累计）。",
    "streakDays": "在榜天数（当前连续段，掉榜即归零）。",
    "chartFirst": "首次登榜日期，不是日期间隔。",
}

COVERAGE_METRICS = {
    "nCc": "窗口内累计覆盖过的国家数（去重并集），会随时间单调不减。",
    "liveNcc": "数据日当天实际在榜的国家数。🔴 打分与门槛只用这个。",
    "spreadNcc": "窗口内新增覆盖国家数；≥ liveNcc 才自洽。",
    "wBest": "分榜型加权后的最佳等效名次 min(rank / chartWeight)。",
    "wLive": "数据日当天的分榜型加权等效名次。",
    "rawBest": "未加权的原始最佳名次（跨榜取 min）。",
}

DIFFERENT_WINDOWS = {
    "true_opportunity.html": {
        "windowDays": TRUE_OPP_WINDOW_DAYS,
        "definition": "30 天内全球首现 / 首次进大市场 + 六重硬过滤，每周一更新。",
    },
    "emergence.html": {
        "windowDays": EMERGENCE_WINDOW_DAYS,
        "definition": "10 天双口径首现 + 逐日差分真扩散 + 轨迹闸门，每日更新。",
    },
    "social_breakout.html": {
        "windowDays": 21,
        "definition": "21 天首现窗 + 速度回看 7 天，与真机会页是平行关系不是子集。",
    },
}


# 🔴 P1-1 线上真调用发现的口径分歧（2026-11-25）：
#    get_app_history(days=14) 的 derived.shape 与 emergence_report.json 的
#    trajectoryShape 对同一个 App 给出不同结论（排名爬升 vs 先铺量再提排名）。
#    根因不是数据错，是**窗口起点不同**：14 天日历窗口含 10 天未上榜空白，
#    而涌现轨迹只数 10 天涌现窗口里的在榜段。登记进 glossary，避免 Agent
#    把「同名概念不同窗口」误读成数据矛盾。
DERIVED_SHAPE_CAVEAT = {
    "get_app_history.derived.shape": "按调用方传入的 days 窗口计算（window-only），"
                                     "窗口含未上榜空白日会改变结论。",
    "emergence_report.trajectoryShape": "固定 10 天涌现窗口，只数在榜段。",
    "comparable": False,
    "rule": "两者不可直接比较；需要对齐时统一用 get_emerging_opportunities 的 "
            "trajectoryShape，或把 get_app_history 的 days 设为同一窗口。",
}


def chart_weights() -> dict:
    """榜单类型权重：转引 market_tiers，不复制数字。"""
    return dict(market_tiers.CHART_WEIGHT)


def big_markets() -> list:
    """大市场 = T0 + T1（10 国）。🔴 不是 BIG_CCS（32 国，会让 60% 事件来自 T2）。"""
    return sorted(market_tiers.T0_CCS | set(market_tiers.TIERS[1]["ccs"]))


def glossary() -> dict:
    """给 MCP 下发的完整口径字典。"""
    return {
        "newSignalKinds": NEW_SIGNAL_KINDS,
        "dayMetrics": DAY_METRICS,
        "coverageMetrics": COVERAGE_METRICS,
        "differentWindows": DIFFERENT_WINDOWS,
        "derivedShapeCaveat": DERIVED_SHAPE_CAVEAT,
        "chartWeight": chart_weights(),
        "chartWeightNote": market_tiers.CHART_WEIGHT_NOTE,
        "bigMarkets": big_markets(),
        "expansionDays": sorted(EXPANSION_DAYS),
        "gates": {
            "MIN_LIVE_NCC": MIN_LIVE_NCC,
            "MIN_SEEN_DAYS": MIN_SEEN_DAYS,
            "BIG_EFF_MAX": BIG_EFF_MAX,
            "BIG_SEEN_DAYS": BIG_SEEN_DAYS,
        },
    }


# ══════════════════════════════════════════════════════════════════════
# ③ 生成后一致性断言（数字对不上直接失败）
# ══════════════════════════════════════════════════════════════════════
class ContractViolation(RuntimeError):
    """产物违反口径不变式。绝不允许被 try/except 吞掉后照常出页面。"""


def _require(cond, msg):
    if not cond:
        raise ContractViolation(msg)


def assert_chart_weights(weights, where="payload"):
    """权重必须与 market_tiers 完全一致，且付费榜确实被降权。"""
    expect = chart_weights()
    _require(weights == expect,
             f"{where} 的 chartWeight 与 market_tiers 不一致：{weights} != {expect}")
    _require(expect["paid"] < expect["free"],
             f"{where} 付费榜权重未低于免费榜：{expect}")


def assert_funnel(funnel, where="funnel"):
    """P0 引入的逐段漏斗：四项去向之和必须精确等于真扩散输入。"""
    _require(isinstance(funnel, dict) and funnel, f"{where} 缺失或为空")
    need = ("realDiffusion", "scaledOut", "trajectoryRejected",
            "subjectRejected", "scored")
    missing = [k for k in need if not isinstance(funnel.get(k), int)]
    _require(not missing, f"{where} 缺字段或字段非整数：{missing}")
    consumed = (funnel["scaledOut"] + funnel["trajectoryRejected"]
                + funnel["subjectRejected"] + funnel["scored"])
    _require(consumed == funnel["realDiffusion"],
             f"{where} 算术不自洽：真扩散 {funnel['realDiffusion']} "
             f"≠ 各去向合计 {consumed}")
    chain = [funnel.get(k) for k in ("firstHits", "candidates", "passedGate",
                                     "verified", "realDiffusion", "scored")]
    present = [x for x in chain if isinstance(x, int)]
    _require(all(a >= b for a, b in zip(present, present[1:])),
             f"{where} 上游阶段数非单调递减：{present}")
    return True


def assert_emergence_report(report, where="emergence_report.json"):
    """新涌现报告：分组、信号类型、覆盖口径、漏斗、权重全部自洽。"""
    _require(isinstance(report, dict) and report, f"{where} 为空")
    total = report.get("total")
    _require(isinstance(total, int) and total >= 0, f"{where} 缺合法 total")

    funnel = report.get("funnel") or {}
    if funnel:
        assert_funnel(funnel, where + ".funnel")
        _require(funnel["scored"] == total,
                 f"{where} funnel.scored={funnel['scored']} != total={total}")

    by = report.get("byLine") or {}
    sig = report.get("signalTypes") or {}
    _require(sum(len(v) for v in by.values()) == total,
             f"{where} byLine 分组求和 {sum(len(v) for v in by.values())} != total {total}")
    _require(sum(len(v) for v in sig.values()) == total,
             f"{where} signalTypes 求和 {sum(len(v) for v in sig.values())} != total {total}")

    rows = {r["id"]: r for group in by.values() for r in group if r.get("id")}
    _require(len(rows) == total,
             f"{where} byLine 去重后 {len(rows)} 条 != total {total}（分组有重复）")

    for group, items in by.items():
        want_game = group == "game"
        for r in items:
            _require(bool(r.get("isGame")) == want_game,
                     f"{where} row {r.get('id')} 的 isGame 与分组 {group} 不符")
            st = r.get("signalType")
            _require(st in sig and any(x.get("id") == r.get("id") for x in sig[st]),
                     f"{where} row {r.get('id')} 的 signalType={st} 与 signalTypes 分组不符")

    for r in rows.values():
        v = r.get("verify") or {}
        if "liveNcc" in r and "liveNcc" in v:
            _require(r["liveNcc"] == v["liveNcc"],
                     f"{where} row {r.get('id')} 行级 liveNcc={r['liveNcc']} "
                     f"与 verify.liveNcc={v['liveNcc']} 不一致")
        if isinstance(r.get("spreadNcc"), (int, float)) and isinstance(r.get("liveNcc"), (int, float)):
            _require(r["spreadNcc"] >= r["liveNcc"],
                     f"{where} row {r.get('id')} spreadNcc < liveNcc")

    for r in report.get("paidOnly") or []:
        _require(set(r.get("charts") or []) == {"paid"},
                 f"{where} paidOnly 含非付费榜独占：{r.get('id')} charts={r.get('charts')}")

    # 🔴 R6：观察名单是独立层，四条不变式全部锁死。
    #    ① 与主池互斥（重叠 = 有样本既打分又被当「待确认」，统计污染）
    #    ② 每条 liveNcc < MIN_LIVE_NCC（≥3 的是主池样本，不是观察样本）
    #    ③ 条数 ≤ WATCHLIST_MAX（观察名单是人工复核入口，不是第二个主池）
    #    ④ 每条命中大市场（未命中的边缘样本没有「值得看」的理由）
    watch = report.get("watchlist")
    if watch is not None:
        _require(isinstance(watch, list), f"{where} watchlist 非数组")
        _require(len(watch) <= WATCHLIST_MAX,
                 f"{where} watchlist {len(watch)} 条 > 上限 {WATCHLIST_MAX}")
        w_ids = {str(r.get("id")) for r in watch if r.get("id")}
        _require(len(w_ids) == len(watch),
                 f"{where} watchlist 有重复 id")
        overlap = w_ids & set(rows.keys())
        _require(not overlap,
                 f"{where} watchlist 与主池重叠 {len(overlap)} 条：{sorted(overlap)[:5]}")
        for r in watch:
            live = r.get("liveNcc")
            if not isinstance(live, int):
                live = (r.get("verify") or {}).get("liveNcc")
            _require(isinstance(live, int) and live < MIN_LIVE_NCC,
                     f"{where} watchlist row {r.get('id')} liveNcc={live} ≥ {MIN_LIVE_NCC}"
                     "（≥门槛的是主池样本，不该进观察层）")
            _require(bool(r.get("bigHits")),
                     f"{where} watchlist row {r.get('id')} 未命中大市场，无观察价值")
            v = r.get("verify") or {}
            post = v.get("postExpansionAddedCcs")
            _require(isinstance(post, int) and post > 0,
                     f"{where} watchlist row {r.get('id')} postExpansionAddedCcs={post} "
                     "≤0（无净新增就不是「有扩散迹象」）")

    assert_chart_weights(report.get("chartWeight"), where + ".chartWeight")
    if report.get("expansionDays") is not None:
        _require(sorted(report["expansionDays"]) == sorted(EXPANSION_DAYS),
                 f"{where} expansionDays 与唯一出处不一致：{report['expansionDays']}")
    _require(bool(report.get("dataDate")) and bool(report.get("window")),
             f"{where} 缺 dataDate 或 window")
    return True


def assert_true_opportunity(payload, where="true_opportunity_data.json"):
    """真机会页：门槛常量、漏斗、分组、权重与唯一出处对齐。"""
    _require(isinstance(payload, dict) and payload, f"{where} 为空")
    meta = payload.get("meta") or {}
    _require(bool(meta), f"{where} 缺 meta")

    gate = meta.get("gate") or {}
    for key, want in (("live_ncc_required", MIN_LIVE_NCC),
                      ("seen_days_required", MIN_SEEN_DAYS),
                      ("big_eff_max", BIG_EFF_MAX),
                      ("big_seen_days", BIG_SEEN_DAYS)):
        _require(gate.get(key) == want,
                 f"{where} meta.gate.{key}={gate.get(key)} != 唯一出处 {want}")
    _require(meta.get("window") == TRUE_OPP_WINDOW_DAYS,
             f"{where} meta.window={meta.get('window')} != {TRUE_OPP_WINDOW_DAYS}")
    _require(meta.get("fresh") == TRUE_OPP_FRESH_DAYS,
             f"{where} meta.fresh={meta.get('fresh')} != {TRUE_OPP_FRESH_DAYS}")

    weights = (meta.get("chart_weight") or {}).get("weights")
    assert_chart_weights(weights, where + ".meta.chart_weight.weights")
    _require(bool(meta.get("market_tiers")),
             f"{where} 缺 meta.market_tiers（前端不许硬编码国家权重）")

    game, nongame = payload.get("game") or [], payload.get("nongame") or []
    all_ids = payload.get("all_ids") or []
    _require(len(game) + len(nongame) == len(all_ids),
             f"{where} 分组 {len(game)}+{len(nongame)} != all_ids {len(all_ids)}")
    _require(len(set(all_ids)) == len(all_ids),
             f"{where} all_ids 有重复")

    funnel = meta.get("funnel") or []
    _require(len(funnel) >= 2, f"{where} meta.funnel 步骤不足")
    lefts = [s.get("left") for s in funnel]
    _require(all(isinstance(x, int) for x in lefts),
             f"{where} meta.funnel 的 left 非整数：{lefts}")
    _require(all(a >= b for a, b in zip(lefts, lefts[1:])),
             f"{where} meta.funnel 的 left 非单调递减：{lefts}")
    _require(funnel[-1]["left"] == len(all_ids) == funnel[-2]["left"],
             f"{where} 漏斗末段与最终池对不上："
             f"{funnel[-2]['left']} / {funnel[-1]['left']} / {len(all_ids)}")    # ── 🔴🔴 12-04：early 池断言（新增池必须同步加断言，否则口径会静默漂移）──
    early_meta = meta.get("early")
    _require(isinstance(early_meta, dict) and early_meta, f"{where} 缺 meta.early")
    max_age = early_meta.get("max_age")
    _require(isinstance(max_age, int) and max_age > 0,
             f"{where} meta.early.max_age={max_age} 非法")

    eg, en = payload.get("early_game") or [], payload.get("early_nongame") or []
    _require(len(eg) == early_meta.get("count_game"),
             f"{where} early_game {len(eg)} != meta.count_game {early_meta.get('count_game')}")
    _require(len(en) == early_meta.get("count_nongame"),
             f"{where} early_nongame {len(en)} != meta.count_nongame {early_meta.get('count_nongame')}")
    _require(len(eg) + len(en) == early_meta.get("count"),
             f"{where} early 分组和 {len(eg)+len(en)} != meta.count {early_meta.get('count')}")

    main_ids = {c.get("id") for c in game} | {c.get("id") for c in nongame}
    early_rows = eg + en
    early_ids = [c.get("id") for c in early_rows]
    _require(len(set(early_ids)) == len(early_ids), f"{where} early 池 id 有重复")
    _require(set(early_ids) <= main_ids,
             f"{where} early 池不是主池子集（多出 {sorted(set(early_ids) - main_ids)[:5]}）")

    for c in early_rows:
        cid = c.get("id")
        rd = c.get("releaseDays")
        _require(rd is not None and rd <= max_age,
                 f"{where} early 池 {cid} releaseDays={rd} 超过硬门槛 {max_age}")
        se = c.get("scoreEarly")
        _require(isinstance(se, dict) and isinstance(se.get("total"), (int, float)),
                 f"{where} early 池 {cid} 缺 scoreEarly.total")
        dims = se.get("dims") or {}
        _require(len(dims) == len(early_meta.get("weights") or {}),
                 f"{where} early 池 {cid} dims 维度数 {len(dims)} != 权重数")
        _require(abs(sum(dims.values()) - se["total"]) <= 0.2,
                 f"{where} early 池 {cid} dims 之和 {sum(dims.values()):.1f} != total {se['total']}")
        fd = c.get("firstAgeDays")
        _require(fd is not None,
                 f"{where} early 池 {cid} 缺 firstAgeDays（延迟口径算不出）")
        want = (rd - fd)
        _require(c.get("detectDelay") == want,
                 f"{where} early 池 {cid} detectDelay={c.get('detectDelay')} != "
                 f"releaseDays-firstAgeDays={want}")

    ds = early_meta.get("delay_stats") or {}
    _require(isinstance(ds, dict) and ds, f"{where} meta.early 缺 delay_stats")
    _require(ds.get("n") == sum(1 for c in early_rows if c.get("detectDelay") is not None),
             f"{where} delay_stats.n={ds.get('n')} 与逐条非 None 数不一致")
    _require(sum(b.get("n", 0) for b in (ds.get("bands") or [])) == ds["n"] - ds.get("n_neg", 0),
             f"{where} delay_stats 分档和 != n - n_neg")
    if ds.get("n"):
        _require(ds.get("within3") == sum(1 for c in early_rows
                                          if isinstance(c.get("detectDelay"), int)
                                          and 0 <= c["detectDelay"] <= 3),
                 f"{where} delay_stats.within3 与逐条统计不一致")

    # ── 🔴🔴 12-17 新冒头轨（修 Top10 固化；绝不改回测定稿的 early 排序）──
    newly_meta = early_meta.get("newly")
    _require(isinstance(newly_meta, dict) and newly_meta,
             f"{where} 缺 meta.early.newly（新冒头轨没生成）")
    _require(newly_meta.get("fresh_days") == NEWLY_FRESH_DAYS,
             f"{where} meta.early.newly.fresh_days={newly_meta.get('fresh_days')} "
             f"!= 唯一出处 {NEWLY_FRESH_DAYS}")
    _require(newly_meta.get("bonus_per_day") == NEWLY_BONUS_PER_DAY,
             f"{where} meta.early.newly.bonus_per_day 漂移")

    ng = payload.get("newly_game") or []
    nn = payload.get("newly_nongame") or []
    _require(len(ng) == newly_meta.get("count_game"),
             f"{where} newly_game {len(ng)} != meta.newly.count_game")
    _require(len(nn) == newly_meta.get("count_nongame"),
             f"{where} newly_nongame {len(nn)} != meta.newly.count_nongame")
    _require(len(ng) + len(nn) == newly_meta.get("count"),
             f"{where} newly 分组和 {len(ng)+len(nn)} != meta.newly.count")

    early_by_id = {c.get("id"): c for c in early_rows}
    newly_rows = ng + nn
    newly_ids = [c.get("id") for c in newly_rows]
    _require(len(set(newly_ids)) == len(newly_ids), f"{where} 新冒头轨 id 有重复")
    _require(set(newly_ids) <= set(early_by_id),
             f"{where} 新冒头轨不是 early 池子集（多出 {sorted(set(newly_ids)-set(early_by_id))[:5]}）")

    # 分类必须与所属 early 分组一致（游戏轨不能混进非游戏）
    for rows, want_game in ((ng, True), (nn, False)):
        _require(all(bool(c.get("isGame")) == want_game for c in rows),
                 f"{where} 新冒头轨分类混入（want_game={want_game}）")

    for c in newly_rows:
        cid, fd = c.get("id"), c.get("firstAgeDays")
        _require(isinstance(fd, int) and 0 <= fd <= NEWLY_FRESH_DAYS,
                 f"{where} 新冒头轨 {cid} firstAgeDays={fd} 超出 ≤{NEWLY_FRESH_DAYS} 天")
        _require(c.get("earlyId") == cid, f"{where} 新冒头轨 {cid} 缺 earlyId 溯源")
        sn = c.get("scoreNewly")
        _require(isinstance(sn, dict), f"{where} 新冒头轨 {cid} 缺 scoreNewly")
        want_bonus = round(max(0, NEWLY_FRESH_DAYS - fd) * NEWLY_BONUS_PER_DAY, 1)
        _require(abs((sn.get("freshBonus") or 0) - want_bonus) <= 0.11,
                 f"{where} 新冒头轨 {cid} freshBonus={sn.get('freshBonus')} != {want_bonus}")
        _require(abs((sn.get("base") or 0) - early_by_id[cid]["scoreEarly"]["total"]) <= 0.11,
                 f"{where} 新冒头轨 {cid} base 与 early 池早期分不一致")
        _require(abs((sn.get("total") or 0) - (sn["base"] + sn["freshBonus"])) <= 0.15,
                 f"{where} 新冒头轨 {cid} total != base + freshBonus")
        # 分轨必须按新分数降序，否则前端前排又会被老品占住
    for rows in (ng, nn):
        tot = [c["scoreNewly"]["total"] for c in rows]
        _require(all(a >= b for a, b in zip(tot, tot[1:])),
                 f"{where} 新冒头轨未按 scoreNewly.total 降序：{tot[:8]}")

    # 双轨并集必须等于原 early 池：新轨只是重排 + 截断，不是第二个池子
    _require(set(newly_ids) <= set(early_ids),
             f"{where} 新冒头轨越出 early 池")
    return True

def assert_actionable(payload, where="actionable_opportunity.json"):
    """🔴🔴 12-05：「今天就能动手」池断言（新增池必须同步加断言）。

    为什么需要：早期池口径曾静默漂移成「真机会主池的子集」，导致 622 个早期
    App 被卡成 6 条非洲小国 App，且**没有任何断言报错**。
    这里守住的底线：
      ① 硬门槛逐条成立（上架≤90 / 付费榜大市场≤50 / 大市场≥3 国 / 非游戏）
      ② 门槛常量与 meta.gate 一致（改常量忘改 meta 会被抓）
      ③ 「大市场维度不得全 0」—— 旧池 6 条全 0 就是这么暴露的
      ④ 每条付费条目必须有 firstStep（首屏要能直接回答「第一步做什么」）\n      ⑤ 三榜视图字段完整；免费/畅销条目必须带 barrier 且**不得带 firstStep**\n    """
    meta = payload.get("meta") or {}
    gate = meta.get("gate") or {}
    rows = payload.get("rows") or []
    _require(isinstance(gate, dict) and gate, f"{where} 缺 meta.gate")

    max_age = gate.get("max_age_days")
    max_rank = gate.get("max_paid_rank")
    min_big = gate.get("min_big_markets")
    _require(max_age is not None and max_rank is not None and min_big is not None,
             f"{where} meta.gate 缺门槛常量")

    # ② 常量与生成器对齐（防止改了生成器忘改 meta，或反之）
    try:
        import generate_actionable as GA
    except Exception as e:
        raise ContractViolation(f"{where} 无法 import generate_actionable：{e}")
    _require(max_age == GA.MAX_AGE_DAYS,
             f"{where} meta.gate.max_age_days={max_age} != 生成器 {GA.MAX_AGE_DAYS}")
    _require(max_rank == GA.MAX_PAID_RANK,
             f"{where} meta.gate.max_paid_rank={max_rank} != 生成器 {GA.MAX_PAID_RANK}")
    _require(min_big == GA.MIN_BIG_MARKETS,
             f"{where} meta.gate.min_big_markets={min_big} != 生成器 {GA.MIN_BIG_MARKETS}")

    big = set(gate.get("big_markets") or [])
    _require(big == GA.BIG,
             f"{where} meta.gate.big_markets 与生成器 BIG 不一致")

    _require(isinstance(rows, list) and rows,
             f"{where} rows 为空（口径可能漂移回「主池子集」）")

    for c in rows:
        cid = c.get("id")
        rd = c.get("releaseDays")
        _require(rd is not None and 0 <= rd <= max_age,
                 f"{where} {cid} releaseDays={rd} 超出 0..{max_age}")
        _require(c.get("isGame") is not True,
                 f"{where} {cid} 是游戏，不该进非游戏能动手池")
        pr = c.get("bigPaidRank")
        _require(pr is not None and 0 < pr <= max_rank,
                 f"{where} {cid} bigPaidRank={pr} 超出 1..{max_rank}")
        bn = c.get("bigNcc")
        _require(bn is not None and bn >= min_big,
                 f"{where} {cid} bigNcc={bn} < {min_big}")
        ccs = set(c.get("bigCcs") or [])
        _require(ccs and ccs <= big,
                 f"{where} {cid} bigCcs={sorted(ccs)} 不是大市场子集")
        _require(len(ccs) == bn,
                 f"{where} {cid} bigNcc={bn} != len(bigCcs)={len(ccs)}")
        _require(bool((c.get("firstStep") or "").strip()),
                 f"{where} {cid} 缺 firstStep（首屏无法回答第一步做什么）")

    # ③ 大市场维度不得全 0（旧池 6 条全 0 的病态）
    _require(any(c.get("bigNcc", 0) > 0 for c in rows),
             f"{where} 所有候选 bigNcc=0（大市场维度失效）")
    _require(any((c.get("bigPaidRank") or 999) <= 20 for c in rows),
             f"{where} 没有任何候选付费榜 ≤20（池子质量过低，不足以支撑行动台）")

    # ④ meta.count 与实际条数一致
    _require(meta.get("count") == len(rows),
             f"{where} meta.count={meta.get('count')} != len(rows)={len(rows)}")

    # ── ⑤ 三榜视图（12-07 用户要求加榜型切换）──────────────────
    # 🔴 真实踩坑预期：免费/畅销条目一旦误带 firstStep，前端就会把它
    #    渲染成「可动手」标的 —— 而它们其实是 Meta/银行/版权方，做不了。
    by_chart = payload.get("rowsByChart")
    _require(isinstance(by_chart, dict), f"{where} 缺 rowsByChart（榜型切换无数据）")
    for t in GA.CHART_TYPES:
        _require(t in by_chart, f"{where} rowsByChart 缺榜型 {t}")
        _require(isinstance(by_chart[t], list), f"{where} rowsByChart.{t} 不是列表")

    views = meta.get("chartViews") or {}
    for t in GA.CHART_TYPES:
        _require(views.get(t) == len(by_chart[t]),
                 f"{where} meta.chartViews.{t}={views.get(t)} "
                 f"!= len(rowsByChart.{t})={len(by_chart[t])}")

    # paid 视图必须与 rows 完全同源（不能各算一套）
    _require({r.get("id") for r in by_chart["paid"]} == {r.get("id") for r in rows},
             f"{where} rowsByChart.paid 与 rows 不是同一批 App")

    gate_other = meta.get("chartGate") or {}
    _require(gate_other.get("max_other_rank") == GA.MAX_OTHER_RANK,
             f"{where} meta.chartGate.max_other_rank={gate_other.get('max_other_rank')} "
             f"!= 生成器 {GA.MAX_OTHER_RANK}")

    for t in ("free", "grossing"):
        for c in by_chart[t]:
            cid = c.get("id")
            _require(c.get("chartType") == t,
                     f"{where} {t} 条目 {cid} chartType={c.get('chartType')} 不匹配")
            br = c.get("bigRank")
            _require(br is not None and 0 < br <= GA.MAX_OTHER_RANK,
                     f"{where} {cid} bigRank={br} 超出 1..{GA.MAX_OTHER_RANK}")
            bn = c.get("bigNcc")
            _require(bn is not None and bn >= min_big,
                     f"{where} {cid} bigNcc={bn} < {min_big}")
            _require(bool((c.get("barrier") or "").strip()),
                     f"{where} {cid} 免费/畅销条目缺 barrier（壁垒来源未标注）")
            _require(bool((c.get("barrierNote") or "").strip()),
                     f"{where} {cid} 免费/畅销条目缺 barrierNote")
            _require(not (c.get("firstStep") or "").strip(),
                     f"{where} {cid} 免费/畅销条目带 firstStep → 会被误当可动手标的")
    return True


def assert_social_breakout(payload, where="social_breakout_data.json"):
    """社媒爆发雷达：取证层新鲜度 / 命中数自检（P0 口径造假护栏，12-17）。

    🔴 背景：证据文件停在 11-20（27 天），4 条证据命中 0 个当期候选，
       但 meta.evidence_count=4 且页面写「可能滞后 1 天」→ 静默误导。
       本断言只校验不变式，不替生成器算分。
    """
    _require(isinstance(payload, dict) and payload, f"{where} 为空")
    meta = payload.get("meta") or {}
    em = meta.get("evidenceMeta")
    _require(isinstance(em, dict) and em, f"{where} 缺 meta.evidenceMeta")

    age = em.get("age_days")
    _require(isinstance(age, int) and age >= 0,
             f"{where} evidenceMeta.age_days={age} 非法")
    _require(em.get("max_age_days") == SOCIAL_EVIDENCE_MAX_AGE_DAYS,
             f"{where} evidenceMeta.max_age_days 与唯一出处不一致")
    _require(bool(em.get("stale")) == (age > SOCIAL_EVIDENCE_MAX_AGE_DAYS),
             f"{where} evidenceMeta.stale 与 age_days 不自洽")

    rows = (payload.get("game") or []) + (payload.get("nongame") or [])
    matched = sum(1 for c in rows if c.get("social"))
    fresh = sum(1 for c in rows
                if c.get("social") and not c["social"].get("_stale"))
    _require(em.get("matched") == matched,
             f"{where} evidenceMeta.matched={em.get('matched')} != 逐条命中 {matched}")
    _require(em.get("matched_fresh") == fresh,
             f"{where} evidenceMeta.matched_fresh 与逐条不一致")
    _require(meta.get("evidence_count") == fresh,
             f"{where} meta.evidence_count={meta.get('evidence_count')} "
             f"!= 当期可用取证 {fresh}（不许用文件条数冒充）")

    for c in rows:
        ev = c.get("social") or {}
        if not ev:
            continue
        if em.get("stale"):
            _require(ev.get("_stale") is True,
                     f"{where} {c.get('id')} 证据陈旧但未标 _stale")
            _require(not ev.get("verified"),
                     f"{where} {c.get('id')} 陈旧证据仍标 verified=true")
            _require(isinstance(ev.get("staleDays"), int),
                     f"{where} {c.get('id')} 陈旧证据缺 staleDays")
        else:
            _require(not ev.get("_stale"),
                     f"{where} {c.get('id')} 新鲜证据误标 _stale")
    return True
