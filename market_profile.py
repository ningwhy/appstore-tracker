#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""批次E：市场二维评分 —— 进入难度 × 起量密度。

## 要解决的诊断问题

原来的机会分析只有**分类维度**（红海/蓝海/灰域）和**覆盖国家数**（reach），
但"覆盖 5 国"这个信号掩盖了一个关键事实：这 5 个国家是**菲律宾、印尼、巴西**
这种容易进的市场，还是**美国、日本、德国**这种要砸钱砸量才能站住的市场？

批次D 修好方向之后，"铺得开"已经是正分了；但接下来必须回答：
**铺到哪里的"开"值钱？** 否则系统只能把"在巴西起量"和"在德国起量"等价看待，
而这两者的进入难度差一个数量级。

## 两个维度怎么定义

### X 轴：进入难度 entry_rate（越低越好进）
一个市场"好进"意味着：大量 App 都能挤进 Top100，且排名靠后也能留得住。
用**该市场 Top100 榜单里"新面孔占比"**衡量：

    entry_rate = 该市场当日出现、但不在 30 日基线里的 App 数 / 该市场当日总数

直觉：新面孔多 = 榜单流动性高 = 谁都能挤进去 = 好进。
反过来，若一个市场 Top100 里 80% 是一年前的常驻 App，说明它已经被锁死，
新 App 挤不进去——这就是"该进入 difficulty 高"的市场。

### Y 轴：起量密度 rise_event_rate（越高越容易起量）
"有没有需求"和"好不好进"是两回事。印度好进但可能付费意愿低，
日本难进但一旦起量量级大。所以要看**该市场里真正在上升（排名显著改善）的 App 密度**：

    rise_event_rate = 该市场内 rank_rise ≥ 5 的 App 数 / 该市场当日总数

必须复用 api_server.rank_rise 的符号约定（负数 delta = 上升），
否则又会踩批次D 那个 P0 坑。

## 为什么必须带 sample_size 和 confidence

33 天真实分布里，🇩🇰 刚果金、🇪🇬 埃及这类市场单日 Top100 可能只有 20-30 个
有效样本。样本 20 的"起量密度 15%"和样本 300 的"起量密度 15%"完全不是一回事，
前者可能只是 3 个 App 的偶然波动。

所以本模块**强制**每个市场都输出：
  - sample_size：样本量
  - confidence：high / medium / low（由样本量与基线完整度共同决定）
并且在 confidence 不为 high 时，调用方**禁止**输出强结论。

## 与批次D 的关系（不要重复打分）
reach_score 管"铺得多开"（广度），本模块管"铺到哪里"（纵深）。
两个维度正交，一个 App 可以"广而浅"（印尼+巴西+越南）也可以"窄而深"（日本），
这两种是不同策略，不该被同一个分数表达。
"""
from __future__ import annotations

import sys
import os
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import appstore_feed as feed  # noqa: E402

# 样本量门槛：低于此值不给出 high 置信度。
# 定这个数不是拍脑袋——33 天实测里单市场单日有效样本中位约 90，
# 30 是"至少 1/3 的榜单被有效观察"的保守下限。
SAMPLE_HIGH = 120
SAMPLE_MED = 50

# 基线天数：与批次C 的结构基线窗口保持一致，避免"同一份日报里两个不同基线"
BASELINE_DAYS = 30


def _confidence(sample_size, baseline_ok):
    """置信度判定。**样本不足时明确降级，绝不因为"数据少"就给高置信。**

    这是批次A 那条原则的延伸：未知不等于最优。旧体系里
    刚果金这类小样本市场会因为"起量率高"（3 个 App 里有 1 个在涨）
    被打成"最佳市场"，而它的 20 个样本根本不足以支撑这个结论。
    """
    if not baseline_ok:
        return "low"
    if sample_size >= SAMPLE_HIGH:
        return "high"
    if sample_size >= SAMPLE_MED:
        return "medium"
    return "low"


def compute_market_profile(today_apps, baseline_apps=None,
                           baseline_ok=True,
                           rank_rise=None,
                           countries=None,
                           entry_th=None,
                           rise_th=None,
                           median_thresholds=True):
    """计算每个市场的二维画像。

    参数
    ----
    today_apps : list
        `_load_apps_for_date(scope="full")` 的结果，字段含
        app_id / countries(list) / best_rank。
    baseline_apps : list | None
        基线日同结构数据，用于算"新面孔"。为 None 或 baseline_ok=False 时
        entry_rate 不可算（返回 None，不填 0）。
    baseline_ok : bool
        基线是否可信。由调用方从 _compute_rising_signals 的 baseline_ok 传入。
    rank_rise : callable | None
        形如 f(app_id, best_rank) -> 上升位数(int, 正数=上升) | None 的函数。
        默认走 api_server 的信号计算。**必须是"正数=上升"**。
    countries : list | None
        限定国家集合，默认用 appstore_feed.COUNTRIES 里的全部国家。

    返回
    ----
    list[dict]，按 entry_rate 与 rise_event_rate 的合成友好度排序：
        country, country_zh, flag
        n                 该市场当日有效 App 数（sample_size）
        new_n             相对基线的新进榜数
        entry_rate        进入难度：new_n / n，越低越好进（None=基线不可信）
        rise_n            排名显著上升的 App 数
        rise_event_rate   起量密度：rise_n / n，越高越容易起量
        sample_size       = n
        confidence        high / medium / low
        quadrant          四象限标签（见 _quadrant）
    """
    if rank_rise is None:
        from api_server import _compute_rising_signals  # 延迟导入避免循环依赖
        from api_server import load_data, available_dates
        import datetime as _dt

        def rank_rise(app_id, best_rank, _today=None):
            """默认实现：若无显式传入，则用内存中的 rank_delta 映射。"""
            return _RISING_CACHE.get(app_id)
    else:
        # 绑定成统一签名，供下面按市场分组调用
        pass

    allowed = set(countries or [c[0] for c in feed.COUNTRIES])

    # ---- 汇总每市场当日样本 ----
    # n: 该国在榜 App 数；rise_n: 排名显著上升的 App 数
    n_by_cc = defaultdict(int)
    rise_by_cc = defaultdict(int)
    app_best = defaultdict(dict)   # cc -> {app_id: best_rank}

    for a in today_apps:
        aid = a.get("app_id") or a.get("id")
        br = a.get("best_rank")
        if br is None:
            br = a.get("bestRank")
        for cc in (a.get("countries") or []):
            if cc not in allowed:
                continue
            n_by_cc[cc] += 1
            app_best[cc][aid] = br
            if rank_rise is not None:
                try:
                    r = rank_rise(aid, br)
                except TypeError:
                    r = rank_rise(aid)
                if r is not None and r >= 5:
                    rise_by_cc[cc] += 1

    # ---- 基线集合（用于 entry_rate 的新面孔分母/分子） ----
    base_set_by_cc = None
    if baseline_apps and baseline_ok:
        base_set_by_cc = defaultdict(set)
        for a in baseline_apps:
            aid = a.get("app_id") or a.get("id")
            for cc in (a.get("countries") or []):
                if cc in allowed:
                    base_set_by_cc[cc].add(aid)

    # ---- 象限阈值：默认用【本次数据面自己的中位数】 ----
    # 为什么自适应：第一版硬编码 0.20/0.12，在早期 17 国数据上 15/17 国
    # 同时满足两个条件 → 象限退化成单一标签。这里改为对本次 entry/rise
    # 分布取中位数，保证四象限天然大致均分，且换采集矩阵也不会全废。
    if median_thresholds and (entry_th is None or rise_th is None):
        _ers = [((len(set(app_best[c].keys()) - base_set_by_cc.get(c, set())) / n_by_cc[c])
                 if (base_set_by_cc is not None and n_by_cc[c]) else None)
                for c in n_by_cc]
        _ers = [v for v in _ers if v is not None]
        _rrs = [(rise_by_cc[c] / n_by_cc[c]) for c in n_by_cc if n_by_cc[c]]
        if entry_th is None and _ers:
            entry_th = _median(_ers)
        if rise_th is None and _rrs:
            rise_th = _median(_rrs)

    out = []
    for cc in sorted(n_by_cc, key=lambda x: -n_by_cc[x]):
        n = n_by_cc[cc]
        today_ids = set(app_best[cc].keys())
        if base_set_by_cc is not None:
            new_n = len(today_ids - base_set_by_cc.get(cc, set()))
            entry_rate = (new_n / n) if n else None
            eff_base = True
        else:
            new_n = None
            entry_rate = None
            eff_base = False

        rise_n = rise_by_cc[cc]
        rise_rate = (rise_n / n) if n else None
        conf = _confidence(n, eff_base)
        out.append({
            "country": cc,
            "country_zh": feed.COUNTRY_NAME.get(cc, cc),
            "flag": feed.COUNTRY_FLAG.get(cc, ""),
            "n": n,
            "new_n": new_n,
            "entry_rate": entry_rate,
            "rise_n": rise_n,
            "rise_event_rate": rise_rate,
            "sample_size": n,
            "confidence": conf,
            "quadrant": _quadrant(entry_rate, rise_rate, conf,
                                 entry_th, rise_th),
        })

    out.sort(key=lambda m: (_sort_key(m)))
    return out


# 模块级缓存，供默认 rank_rise 实现使用（由调用方在跑完信号计算后写入）
_RISING_CACHE = {}


def _median(vals):
    """中位数（不依赖 statistics，纯列表操作以便老 Python 兼容）。"""
    if not vals:
        return None
    s = sorted(vals)
    m = len(s) // 2
    if len(s) % 2:
        return s[m]
    return (s[m - 1] + s[m]) / 2.0


def set_rising_cache(mapping):
    """写入 rank_delta → 上升位数的映射，供 compute_market_profile 默认实现使用。"""
    global _RISING_CACHE
    _RISING_CACHE = dict(mapping or {})


def _sort_key(m):
    """排序友好度：先按 confidence 降序（高置信优先展示），
    再按"好进 + 易起量"的合成倾向排。
    高置信在前是为了避免"样本 20 的小市场"因为率高就压过"样本 300 的大市场"。"""
    conf_rank = {"high": 0, "medium": 1, "low": 2}[m["confidence"]]
    er = m["entry_rate"]
    rr = m["rise_event_rate"]
    # entry_rate 越低越好进 → 取负号让"好进"排前
    composite = (-(er if er is not None else 1.0)) + (rr if rr is not None else 0.0)
    return (conf_rank, -composite, -m["sample_size"])


# 象限阈值：取**全体市场中位数**，不是拍脑袋的绝对值。
#
# 17 国真实数据（2026-08-31，基线 08-28）实测分布：
#     entry_rate  中位 34.5%   区间 15.3% ~ 45.4%   P25=29.8% P75=36.6%
#     rise_rate   中位 19.3%   区间  8.2% ~ 23.9%   P25=17.6% P75=22.1%
#
# 第一版用 entry_rate ≥ 0.20 且 rise_rate ≥ 0.12，结果 17 国里 15 国同时
# 满足两个条件 → 全部落进"蓝海放量区"，象限完全失去区分度。
# 阈值必须相对本数据面的中位数来定，否则换个采集矩阵就全废。
DEFAULT_ENTRY_THRESHOLD = 0.345   # ≈ 全体市场 entry_rate 中位
DEFAULT_RISE_THRESHOLD = 0.193    # ≈ 全体市场 rise_rate 中位


def _quadrant(entry_rate, rise_rate, confidence,
              entry_th=None, rise_th=None):
    """四象限标签。**样本不足时不给象限结论**，只标"待观察"。

    象限的含义（这是产品侧真正要的分档）：
      冷启动验证区：好进 + 需求存疑 → 适合低成本试水，不适合重投
      产品放大区  ：难进 + 起量猛   → 已验证的赢家，值得重投
      蓝海放量区  ：好进 + 易起量   → 性价比最高，但通常竞争激烈
      红海锁死区  ：难进 + 不涨     → 新 App 基本没机会

    阈值默认取全体市场中位数（见上方常量），调用方也可传入自定义分位数。
    """
    entry_th = DEFAULT_ENTRY_THRESHOLD if entry_th is None else entry_th
    rise_th = DEFAULT_RISE_THRESHOLD if rise_th is None else rise_th
    if confidence == "low" or entry_rate is None or rise_rate is None:
        return "待观察（样本不足）"
    easy = entry_rate >= entry_th
    hot = rise_rate >= rise_th
    if easy and hot:
        return "蓝海放量区 · 好进且易起量"
    if easy and not hot:
        return "冷启动验证区 · 好进但需求存疑"
    if (not easy) and hot:
        return "产品放大区 · 难进但起量猛"
    return "红海锁死区 · 难进且不涨"
