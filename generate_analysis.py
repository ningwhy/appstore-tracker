#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
趋势信号 + 蓝海候选 研判报告生成器（数据驱动版）
==========================================================================
输入：当日已采集的快照（复用 generate_report.build() 的聚合结果）
输出：
  - analysis_YYYY-MM-DD.html  （带日期归档）
  - analysis.html             （最新）
  - analysis_summary_YYYY-MM-DD.json （供 index 入口页展示「蓝海候选数」）
报告结构（研究官五段式）：
  📊 榜单快照 → 📈 趋势信号 → 🔍 赛道研判（蓝海/灰域/红海，数据驱动）→ 🔦 重点信号 → 🎯 行动建议
全自动化：分类密度、跨市场验证、稀疏信号、机会模式均由数据检测；赛道研判结论由
当日实际数据（新晋数/跨市场数/国家数/最佳排名均值/证据App）动态生成，不再写死。
"""
import os
import re
import sys
import json
import html as _html
import datetime
import time
import argparse
from collections import defaultdict
import generate_report as g
import generate_raw as rawmod

# 复用 api_server 里的初期机会算法（rising stars）—— 真正区分"刚被发现"
# vs"刚上架已爆"的蓝海候选。算法定义见 api_server._build_rising_stars。
import api_server as _srv

BASE = os.path.dirname(os.path.abspath(__file__))
ANALYSIS = os.path.join(BASE, "analysis.html")

# 🔴 11-22：静态资源 cache-bust 版本号（单一来源，与 generate_report 同源）。
#   20261122b = 修 genre_filter 的活锁 / 分组口径 / 作用域三处 bug。
#   🔴 改了 genre_filter.js 或 app_hover.js **必须** bump 它，否则线上浏览器吃旧缓存。
ASSET_VER = g.ASSET_VER

# ============================================================================
# L0 数据可信层 —— 跨日结论护栏（全链路共用，批次A 2026-09-28）
# ----------------------------------------------------------------------------
# 背景（33 天横向复盘实测）：2026-08-27 free 榜当日采集面从 322 款扩到 892 款
# （2.8 倍），"今日首次跨 ≥2 国"随之从十余款暴增到 257 款。那不是市场异动，
# 是**采集面扩张**。旧实现只在 _one_liner_highlight 里加了一道 1.8× 闸门，
# 而 spotlight() 与 body_html() 各自独立重算 cross_new，**完全没走护栏**，
# 于是同一份日报里 headline 被拦下、正文却仍在输出"257 款…差距明显"。
#
# 通用修法：把「昨日基线是否与今日量级可比」抽成本模块唯一入口
# cross_delta_guard()，所有跨日 delta 一律先过闸、过不了就不许输出对比结论。
# ============================================================================

# 昨日样本量至少要达到今日的 1/GATE 才能认为"今日 vs 昨日"成立。
# 1.8 的来历：正常日 yest ≈ total（比值≈1.0），留 1.8 倍余量吸收日常抖动；
# 实测采集跃迁日比值跌到 0.36（322/892），被稳稳拦下。
CROSS_DELTA_GATE = 1.8

# 采集完整度门禁：段数低于该比例时，整份日报降级为"仅供参考"。
# ⚠️ 批次A 修正：分母必须按**当前榜单类型**算，不能恒用全量段数。
# g.build("free") 只聚合 free 段 = N 国段；用「N 国 × 3 榜」当分母会算出 33% 覆盖率，
# 天天误报"采集严重缺失"。改为运行时传入期望段数。
# 🔴 11-21：国家数从 17 扩到 63，这里**必须动态派生**，写死数字会随扩国失效。
# 用 g.COUNTRY_NAME（= appstore_feed.COUNTRY_NAME，generate_report 顶层已导出），
# 不要在模块级 import feed —— 本模块的 feed 是函数内延迟导入。
EXPECTED_SEGMENTS_ALL = len(g.COUNTRY_NAME) * 3   # 63 国 × 3 榜（全量）
COVERAGE_MIN_RATIO = 0.80


def coverage_gate(n_segments, expected=None):
    """采集完整度门禁。返回 (ok, ratio, label)。

    expected 缺省为「当前国家数 × 1 榜」，因为本函数主要在单榜正文里调用；
    传 EXPECTED_SEGMENTS_ALL 可校验全量采集。
    """
    expected = expected or len(g.COUNTRY_NAME)
    ratio = (n_segments or 0) / float(expected)
    if ratio >= COVERAGE_MIN_RATIO:
        return True, ratio, "完整"
    if ratio >= 0.25:
        return False, ratio, "部分覆盖"
    return False, ratio, "严重缺失"


def cross_delta_guard(today_count, yesterday_apps):
    """判断「今日 vs 昨日」的跨日 delta 是否成立。

    返回 (ok: bool, reason: str, ratio: float)
      ratio = len(yesterday_apps) / today_count，用于诊断采集面是否跃迁。

    判定规则（任一不满足即拦截）：
      1. 没有昨日数据 → 不做跨日对比（首日/回填首日属正常）
      2. 昨日为空 → 无法建立基线
      3. len(yest) * CROSS_DELTA_GATE < today_count → 采集面扩张，今日的"新增"
         只是分母变大造成的假象，不是真实增量

    ⚠️ 调用方必须**真的据此改变行为**（跳过对比 / 渲染不可比说明），
    仅打印警告等于没修 —— 这正是旧实现失效的原因。
    """
    today_count = int(today_count or 0)
    if yesterday_apps is None:
        return False, "无昨日数据，不做跨日对比", 0.0
    n_y = len(yesterday_apps)
    if not n_y:
        return False, "昨日基线为空，无法比较", 0.0
    ratio = n_y / today_count if today_count else float("inf")
    if n_y * CROSS_DELTA_GATE < today_count:
        return (False,
                f"昨日基线 {n_y} 款仅为今日 {today_count} 款的 {ratio:.2f} 倍"
                f"（< 1/{CROSS_DELTA_GATE}），采集面扩张，今日 delta 为假象",
                ratio)
    return True, "基线可比", ratio


def _fmt_delta_with_guard(n_today, yesterday_apps, label="款"):
    """生成跨日 delta 文案；护栏不通过时返回 None，由调用方决定如何降级。

    单一事实源：所有"vs 昨日"的文案都必须经过这里，避免同一门禁散落多处
    各自实现、有的接上有的漏掉（8-27 假信号就是这么漏出来的）。
    """
    ok, reason, ratio = cross_delta_guard(n_today, yesterday_apps)
    if not ok:
        return None, reason, ratio
    n_y = len(yesterday_apps)
    d = n_today - n_y
    if d > 0:
        s = f"今日 {n_today} {label}（昨日 {n_y} {label}，+{d}）"
    elif d < 0:
        s = f"今日 {n_today} {label}（昨日 {n_y} {label}，−{abs(d)}）"
    else:
        s = f"今日 {n_today} {label}（与昨日持平）"
    return s, reason, ratio


# ----------------- 聚合 -----------------
def aggregate(apps, baseline_appids=None):
    """按分类聚合，并**同时给出存量与起量率**（批次B 2026-09-28）。

    为什么要加 base_n / rise_rate：
    旧实现只输出 n（该分类当日**全量**在榜数），于是「今日 Games 690 款」
    与「今日 Developer Tools 3 款」被直接比大小。实测 21 个分类里 13 个
    会因 n>=8 被判红海 —— 那是纯基数效应，不是拥挤度差异。

    33 天横向复盘的实测结论（discover_33d_v3）：
      Games   机会 451 / 存量 1275 = 0.35
      Productivity 机会 43 / 存量  120 = 0.36
      Utilities 机会 54 / 存量  210 = 0.26
    各分类**机会率离散度仅 0.10** —— 不存在"结构性更容易起量"的赛道。
    这个结论只有把机会数除以存量才看得见，旧指标永远得不出来。

    新增字段：
      base_n     该分类当日存量（在榜 App 数），即旧字段 n 的语义澄清
      new_n      相对基线日新增的 App 数（需传入 baseline_appids）
      rise_rate  new_n / base_n，起量率；无基线时为 None（不臆造）
    """
    cat = defaultdict(lambda: {"n": 0, "countries": set(), "paid": 0, "free": 0,
                               "ranks": [], "apps": [], "new_ids": set()})
    for a in apps:
        c = a["category"]
        d = cat[c]
        d["n"] += 1
        # 容错：countries / charts 在两条数据源里形态不同——
        #   generate_report.build 产出 set，_load_apps_for_date 产出 list。
        # 旧代码直接 |= 只吃 set，批次B 把 _load_apps_for_date 传进来后
        # 立刻 TypeError。这里统一 set(...) 归一，避免调用方踩坑。
        d["countries"] |= set(a["countries"])
        if "paid" in a["charts"]:
            d["paid"] += 1
        if "free" in a["charts"]:
            d["free"] += 1
        d["ranks"].append(a["best_rank"])
        d["apps"].append(a)            # 存完整 dict，证据可带国家
    cross = defaultdict(int)
    for a in apps:
        if len(a["countries"]) >= 2:
            cross[a["category"]] += 1

    # ---- 批次B：起量率（相对基线的新增占比）----
    # ⚠️ 基线不可信时必须置 None，不能拿一个被采集扩张污染的基数去除。
    if baseline_appids is None:
        cmp_ok = False
    else:
        cmp_ok, _reason, _ratio = cross_delta_guard(len(apps), baseline_appids and
                                                     list(baseline_appids))
    base_set = set(baseline_appids or ())
    today_ids = {a["app_id"] for a in apps}
    new_ids = today_ids - base_set if base_set else set()
    new_by_cat = defaultdict(int)
    for a in apps:
        if a["app_id"] in new_ids:
            new_by_cat[a["category"]] += 1

    for c, d in cat.items():
        d["cross"] = cross.get(c, 0)
        d["avg_rank"] = round(sum(d["ranks"]) / len(d["ranks"]), 1)
        d["base_n"] = d["n"]            # 存量（语义显式化，避免再被当成"新晋数"）
        d["new_n"] = new_by_cat.get(c, 0) if base_set else None
        # 基线不可信 → rise_rate 置 None，宁可缺指标也不给错指标
        d["rise_rate"] = (round(d["new_n"] / d["base_n"], 4)
                          if (base_set and cmp_ok and d["base_n"]) else None)
    return cat


def structure_shift(cat, base_cat, shift_threshold=0.05, min_base_n=15):
    """赛道结构变化检测（批次C）：区分「赛道结构变了」与「某产品突破了」。

    返回 (label, rows)，label ∈ {"稳定", "变化"}。
    rows = [(cat, base_n, now_n, rel_delta, abs_delta), ...] 按 |相对变化| 降序。

    为什么必须加这一层：33 天实测 Games 前 14 天 1275.2 → 后 14 天 1259.9，
    变化 −1.2%，全部 21 个分类相对变化 < 2%。真正的答案是「结构没变」，
    而旧指标体系只能把日间抖动呈现为"格局变化"。

    ⚠️ 基线口径陷阱（实测踩到）：存量 base_n 来自 `aggregate()`，而它的口径
    依赖 compute_seg_new 的 `week` 差集（该段跟踪窗口「最新 − 最早」）。
    跟踪窗口越长 → is_new 集合越稳定 → base_n 越小。所以
      · 跨不同长度的窗口比 base_n，得到的"结构变化"是假的（实测 Music
        21 → 3、Education 68 → 16，都是窗口长度差异而非市场变化）
      · 只有**相邻日**对比（同为 N 天窗口）才成立
    故此处加 max_relative_drift 守卫：任一分类相对差超阈值，判为"基线漂移"
    而不是"结构变化"，宁可不报也不报错。
    """
    rows = []
    for c, d in (cat or {}).items():
        b = (base_cat or {}).get(c)
        if not b or not b.get("base_n"):
            continue
        rel = (d["base_n"] - b["base_n"]) / float(b["base_n"])
        rows.append((c, b["base_n"], d["base_n"], rel, d["base_n"] - b["base_n"]))
    rows.sort(key=lambda x: -abs(x[3]))
    if not rows:
        return "稳定", []
    # 基线漂移守卫：只在**双方存量都够大**的分类上判定。
    # 小基数分类（存量 < min_base_n）一天掉几款就是巨大相对差，
    # 但那不是赛道变化。实测 Music 存量 3、Reference 存量 1 曾被判 -85%，
    # 纯属噪声。把它们从判定集里剔除，而不是整体判"基线漂移"。
    solid = [r for r in rows if r[1] >= min_base_n and r[2] >= min_base_n]
    if not solid:
        return "基线漂移", rows
    worst = abs(solid[0][3])
    return ("稳定" if worst < shift_threshold else "变化"), rows


def classify(cat):
    """启发式赛道分级：红海(拥挤) / 蓝海(低竞争+跨市场验证) / 灰域(其余)。

    ⚠️ 批次C 待改：此处仍用绝对 n 判红海，Games 因基数大必然每天判红。
    改判据前，这里保持原行为以便对照回填结果。
    """
    res = {}
    for c, d in cat.items():
        n, cross, countries = d["n"], d["cross"], len(d["countries"])
        rr = d.get("rise_rate")

        # ---- 批次C：判据改为「相对起量率」，不再用绝对存量 ----
        #
        # 旧判据 `n >= 8 → red` 的致命问题：n 是该分类**当日全量在榜数**，
        # 于是「存量大的分类必然被判红海」。实测 2026-09-27 free 榜 23 个分类里
        # 13 个被判红，Games 存量 690 起量率 6.80%（全场最低之一）也被判红——
        # 它不是拥挤，是**基数大**。这与 33 天结论直接冲突：
        # 各分类机会/存量比集中在 0.26~0.36，不存在"结构性更难起量"的赛道。
        #
        # 新判据（按证据强度降级）：
        #   1. 有起量率 → 用起量率横比：显著高于全场中位数 = 蓝海，显著低 = 红海
        #   2. 无起量率（基线不可信）→ 退回旧的绝对判据，并标记口径受限
        if rr is not None:
            tier = _tier_by_rate(cat, c, rr)
        else:
            if n >= 8 or (c == "Games" and n >= 15):
                tier = "red"
            elif cross >= 1:
                tier = "blue"
            elif n <= 2 and countries >= 3:
                tier = "blue"
            else:
                tier = "gray"
        res[c] = tier
    return res


def _tier_by_rate(cat, c, rr, min_n=8):
    """按起量率相对全场分布判红蓝灰（批次C）。

    判据用**相对分位**而非固定阈值，因为不同日期、不同榜单的起量率量级
    会漂移（实测 6.8%~54.6%），写死阈值必然某几天全部同色。
    只有存量 >= min_n 的分类参与判定——样本太小的分类起量率没有统计意义。
    """
    rates = [(k, v["rise_rate"]) for k, v in cat.items()
             if v.get("rise_rate") is not None and (v.get("base_n") or 0) >= min_n]
    if len(rates) < 4:
        return "gray"
    vals = sorted(x for _, x in rates)
    me = sorted(x for k, x in rates if k == c)
    if not me:
        return "gray"
    me = me[0]
    # 分位 0~1
    lo = sum(1 for x in vals if x <= me) / float(len(vals))
    if lo >= 0.75:
        return "blue"     # 起量率处于全场前 25%
    if lo <= 0.25:
        return "red"      # 起量率处于全场后 25%
    return "gray"


def track_desc(d, tier):
    """依据当日实际统计动态生成研判描述（不再写死）。

    批次C：措辞从"新晋 N 款"改为"存量 N / 起量率 R"，因为 d['n'] 实为**存量**
    而非新晋数，旧措辞把存量说成新晋数、进而支撑起"蓝海/红海"的误判。
    无起量率时明确说明口径受限，不用绝对数冒充。
    """
    rr = d.get("rise_rate")
    nn = d.get("new_n")
    base = d.get("base_n", d["n"])
    rate_txt = (f"起量率 {rr*100:.1f}%（较基线新增 {nn} 款 / 存量 {base} 款）"
                if rr is not None else f"存量 {base} 款（起量率不可得：基线不可比）")
    if tier == "blue":
        if d["cross"] >= 1:
            zh = (f"起量率处于全场前列 → 有 {d['cross']} 款跨市场同款新晋，需求被多市场验证；"
                  f"{rate_txt}，最佳排名均值 {d['avg_rank']}。")
            en = (f"Top-quartile rise rate with {d['cross']} cross-market app(s) → demand validated "
                  f"across markets; base {base}, avg best rank {d['avg_rank']}.")
        else:
            zh = (f"起量率处于全场前列但暂无跨市场同款 → {rate_txt}，"
                  f"最佳排名均值 {d['avg_rank']}，需再观察是否可复制。")
            en = (f"Top-quartile rise rate but no cross-market app yet; base {base}, "
                  f"avg best rank {d['avg_rank']}.")
    elif tier == "gray":
        zh = f"起量率居中 → {rate_txt}，覆盖 {len(d['countries'])} 国；最佳排名均值 {d['avg_rank']}。"
        en = f"Mid-range rise rate; base {base}, {len(d['countries'])} countries, avg best rank {d['avg_rank']}."
    else:
        zh = f"起量率处于全场后段 → {rate_txt}；本赛道相对其它赛道更难冒头。最佳排名均值 {d['avg_rank']}。"
        en = f"Bottom-quartile rise rate; base {base}, avg best rank {d['avg_rank']}."
    return zh, en

# ----------------- 重点信号检测（基于今日 vs 昨日 数据动态生成） -----------------
def spotlight(today_apps, yesterday_apps=None):
    """spotlight 描述绑定真实证据、跨日对比。

    today_apps: 当日聚合后的 App 列表（generate_report.build 返回的 schema）
    yesterday_apps: 昨日聚合（None 时只生成"今日绝对值"描述）

    每个信号返回 5 元组：(title, evidence_apps, dynamic_desc_zh, dynamic_desc_en)
    描述字符串根据今日 vs 昨日的数量变化生成，让每天信号都不一样。
    """
    spots = []
    today_ids = {a["app_id"] for a in today_apps}
    yesterday_ids = {a["app_id"] for a in (yesterday_apps or [])}
    new_ids = today_ids - yesterday_ids

    # ---- 批次A：跨日护栏在此**统一判定一次**，下面所有子信号继承 ----
    # 判据挂在「当日该榜单整体口径」而非单个信号上：采集面扩张是全局现象，
    # 任何子信号此时的"vs 昨日"都是假的。旧实现把门禁只放在 headline，
    # 导致 8-27 正文仍输出"257 款…差距明显"。
    cmp_ok, cmp_reason, cmp_ratio = cross_delta_guard(len(today_apps), yesterday_apps)
    if not cmp_ok and yesterday_apps is not None:
        print(f"  [guard] spotlight: 跨日对比已拦截 —— {cmp_reason}")

    def match(pat, apps=today_apps):
        return [a for a in apps if re.search(pat, a["name"] + " " + a.get("note_en", ""), re.I)]

    def new_in(category_match, apps):
        """返回 evidence 中是"昨日没、今日在榜"的 App。"""
        return [a for a in apps if a["app_id"] in new_ids]

    def fmt_change(n_today, n_yest):
        """生成 +N 或 -N 字符串。**护栏不通过时只给绝对值，不给对比。**

        旧实现无论基线是否可信都输出"（昨日 N 款，+M）"，这是 8-27 假信号
        在正文里漏网的直接原因。
        """
        if yesterday_apps is None:
            return f"今日 {n_today} 款"
        if not cmp_ok:
            return f"今日 {n_today} 款（昨日基线不可比：{cmp_reason}，故不给同比）"
        d = n_today - n_yest
        if d > 0:
            return f"今日 {n_today} 款（昨日 {n_yest} 款，+{d}）"
        elif d < 0:
            return f"今日 {n_today} 款（昨日 {n_yest} 款，−{abs(d)}）"
        else:
            return f"今日 {n_today} 款（与昨日持平）"

    # 1) AI 短剧 / 微短剧
    sd = match(r"drama|short|reel|剧|短剧")
    sd_y = match(r"drama|short|reel|剧|短剧", yesterday_apps or [])
    sd_cross = [a for a in sd if len(a["countries"]) >= 2]
    sd_cross_new = new_in(None, sd_cross)
    if sd_cross:
        new_apps_str = f"，其中 {len(sd_cross_new)} 款为昨日未上榜（首次冒头）" if sd_cross_new else ""
        desc_zh = f"{fmt_change(len(sd), len(sd_y))}上榜；其中 {len(sd_cross)} 款跨 ≥2 国{new_apps_str}。需求真实，门槛在内容资产（版权/制作/投放），适合有剧情/内容能力的团队。"
        desc_en = f"{len(sd)} today (vs {len(sd_y)} yesterday); {len(sd_cross)} cross-market. {f'{len(sd_cross_new)} new entries.' if sd_cross_new else ''}"
        spots.append(("AI 短剧 / 微短剧", sd_cross, desc_zh, desc_en))

    # 2) 反监控 / 隐私工具
    pv = match(r"privacy|surveillance|scanner|anti|监控|隐私|glasses")
    pv_y = match(r"privacy|surveillance|scanner|anti|监控|隐私|glasses", yesterday_apps or [])
    pv_new = new_in(None, pv)
    if pv:
        new_str = "本周首次冒头" if pv_new and yesterday_apps is not None else ""
        desc_zh = f"{fmt_change(len(pv), len(pv_y))}。{new_str or '蹭智能眼镜 / 反科技巨头监控时事热点'}。竞争极低、可快速复制；窗口期短 + App Store 政策风险。"
        desc_en = f"{len(pv)} today (vs {len(pv_y)} yesterday). Privacy/anit-surveillance trend; window short + policy risk."
        spots.append(("反监控 / 隐私工具", pv[:4], desc_zh, desc_en))

    # 3) 本地化垂直生产力（单国 Productivity）
    lp = [a for a in today_apps if a["category"] == "Productivity" and len(a["countries"]) == 1]
    lp_y = [a for a in (yesterday_apps or []) if a["category"] == "Productivity" and len(a["countries"]) == 1]
    lp_new = new_in(None, lp)
    if lp:
        desc_zh = f"{fmt_change(len(lp), len(lp_y))}单国 Productivity 工具{'，' + str(len(lp_new)) + ' 款今日首次冒头' if lp_new else ''}。暴露「每个市场都有未被满足的垂直空白」模式，但需本地市场知识。"
        desc_en = f"{len(lp)} today (vs {len(lp_y)} yesterday). Single-market Productivity tools = local vertical gaps."
        spots.append(("本地化垂直生产力", lp[:4], desc_zh, desc_en))

    # 4) 新冒头跨市场（今日首次上榜 且 跨 ≥2 国）—— 这是 B 改造的核心
    cross_new = [a for a in today_apps
                 if a["app_id"] in new_ids and len(a["countries"]) >= 2]
    cross_new_y = [a for a in (yesterday_apps or [])
                   if a["app_id"] not in today_ids - new_ids and len(a["countries"]) >= 2]
    if cross_new:
        # 批次A：这句曾直接手写 "（昨日仅 N 款，差距明显）"，是 8-27「257 款」
        # 假信号在正文漏网的直接原因。改为经 fmt_change 统一过护栏。
        cmp_txt = fmt_change(len(cross_new), len(cross_new_y))
        emph = "，差距明显" if (cmp_ok and len(cross_new) - len(cross_new_y) >= 3) else ""
        desc_zh = f"{cmp_txt}App 首次上榜即跨 ≥2 国市场{emph}。这些是「需求被多市场独立验证」的新兴 App。"
        if cmp_ok:
            desc_en = f"{len(cross_new)} new cross-market entries today (vs {len(cross_new_y)} yesterday). Real multi-market validated demand."
        else:
            desc_en = f"{len(cross_new)} new cross-market entries today. Day-over-day comparison suppressed: {cmp_reason}."
        spots.append(("新冒头跨市场验证", cross_new[:8], desc_zh, desc_en))

    # 5) 排名暴涨（今天 bestRank 比昨天大幅提升）—— 动态信号
    if yesterday_apps:
        # 建 yesterday best_rank map
        yb_map = {a["app_id"]: a["best_rank"] for a in yesterday_apps}
        surges = []
        for a in today_apps:
            r_then = yb_map.get(a["app_id"])
            if r_then is None:
                continue
            r_now = a["best_rank"]
            if r_then - r_now >= 30:  # 排名数字变小 30+ = 上升 30+
                surges.append((r_then - r_now, a))
        surges.sort(key=lambda x: -x[0])
        surges = [a for _, a in surges[:6]]
        if surges:
            max_surge = surges[0]
            t_rank = yb_map.get(max_surge["app_id"])
            # 批次K：领涨 App 名原来是裸文本，这里补超链接（desc 会进 HTML 文本）
            _top_link = app_link(max_surge)
            desc_zh = f"今日 {len(surges)} 款 App 排名暴涨 ≥30 位。领涨：{_top_link}（#{t_rank} → #{max_surge['best_rank']}）。算法：比昨日 rank 数字小 30+ 位 = 排名靠前 30+。可能是内容/营销/明星代言短期爆发信号。"
            desc_en = f"{len(surges)} rank surges >=30 today. Top: {max_surge['name']} #{t_rank}->#{max_surge['best_rank']}."
            spots.append(("今日排名暴涨信号", surges, desc_zh, desc_en))

    return spots


def _qimai_url(app_id, country=""):
    """快照缺 url 时按七麦规则回退拼接。

    格式与 api_server 保持一致：https://www.qimai.cn/app/baseinfo/appid/<id>/country/<cc>
    拿不到 app_id 或 country 时返回空串 —— app_link() 会自动降级成纯文本，
    绝不输出 href="#"，那种"可点但没去处"比不加链接更糟。
    """
    aid = str(app_id or "").strip()
    cc = str(country or "").strip().lower()
    if not aid or not aid.isdigit() or not cc:
        return ""
    return f"https://www.qimai.cn/app/baseinfo/appid/{aid}/country/{cc}"


def _load_apps_for_date(target_date, scope="full"):
    """聚合「≤ target_date 23:59:59 的每段最新一份快照」为一个 App 列表（用于跨日对比）。

    返回 [{"app_id", "name", "category", "countries": set, "charts": set, "best_rank", "releaseDays"}]

    ⚠️ 批次B 重要修正（2026-09-28）：**默认口径必须与 generate_report.build 对齐**。

    实测症状：旧的 _load_apps_for_date 不做任何"最全数据"过滤，2026-09-26
    返回 1783 款，而同日 g.build('free') 只有 969 款（1783 的真子集，
    「仅今日」为 0）。分子分母口径不一致 → 起量率恒为 0，所有分类的新增数
    都是 0，整个批次 B 的指标失效。

    现在默认走 scope='full'：180 天内上架 OR 跟踪窗口内真实新进榜，
    与 build_segment 第 375 行 `(dd <= 180) or is_new` 逐条一致。
    传入 scope='all' 可退回旧的全量口径（仅供诊断对照，不要在日报链路用）。
    """
    import appstore_feed as feed
    # 直接用 rawmod.DATA 路径（feed.DATA 不暴露）
    data_dir = rawmod.DATA
    cutoff = target_date + "T23:59:59"
    snaps = feed.iter_snapshots_latest(data_dir, cutoff_ts=cutoff)
    # 参考时刻固定为该日 23:59:59Z：releaseDays 必须反映「当时」，不能用今天倒推，
    # 否则历史日报里所有 App 的上市天数都偏小，与新晋/首发判断冲突
    ref = g.ref_dt_of(target_date) or datetime.datetime.now(datetime.timezone.utc)

    # 与 build_segment.compute_seg_new **同源**：is_new 取该段跟踪窗口的
    # 「最新 − 最早」差集（week），不是「今日 − 昨日」差集（today）。
    #
    # ⚠️ 这里踩过坑：第一版用两日法（今日段集合 − 昨日段集合）近似 is_new，
    # 结果 2026-09-26 基线膨胀到 1756 款 vs 今日 1024 款，分子分母差 1.7 倍，
    # 起量率依旧失真。原因：段内首进榜的 App 在"昨日"还不存在，两日法把它
    # 算成新增；compute_seg_new 的 week 用整段序列首尾差，语义是
    # 「跟踪窗口内首进榜」，与 build_segment 完全一致。
    week_new_by_seg = {}
    if scope == "full":
        try:
            # 🔴 2026-11-22：改走 slim_segments —— 全量 load_segments 会把目标日之前的
            # 全部历史快照读进内存（服务器 5441 份 → ~1.4GB），这是第二次整机停摆的元凶。
            # slim_segments 只保留每段「首/次末/末」3 份，下标等价（本地实测 0 差异）。
            grp = g.slim_segments(target_date)
            week_new_by_seg = g.compute_seg_new(grp)
        except Exception:
            week_new_by_seg = {}

    agg = {}
    for (cc, t), d in snaps.items():
        key = (cc, t)
        week_new = week_new_by_seg.get(key, {}).get("week", set())
        for r in d.get("charts", []):
            aid = str(r.get("app_id"))
            if not aid:
                continue
            # ---- 与 build_segment 同口径过滤 ----
            if scope == "full":
                rd0 = (r.get("releaseDate", "") or "")
                try:
                    dd = (ref - datetime.datetime.fromisoformat(
                        rd0.replace("Z", "+00:00"))).days if rd0 else None
                except Exception:
                    dd = None
                is_new = aid in week_new
                if not ((dd is not None and dd <= 180) or is_new):
                    continue
            e = agg.get(aid)
            if e is None:
                e = {"app_id": aid, "name": r.get("name", ""),
                     "category": feed.canon_category(r),
                     "countries": set(), "charts": set(),
                     "best_rank": 999, "releaseDate": (r.get("releaseDate", "") or "")[:10],
                     # 批次K：补 url，否则下游任何渲染 App 名的地方都只能输出裸文本。
                     # 快照里的 app_id 就是七麦的 appid，缺 url 时按同一规则回退拼接。
                     "url": r.get("url") or _qimai_url(aid, cc)}
                agg[aid] = e
            e["countries"].add(cc)
            e["charts"].add(t)
            e["best_rank"] = min(e["best_rank"], r.get("rank", 999))
    apps = list(agg.values())
    for e in apps:
        e["countries"] = sorted(e["countries"])
        e["charts"] = sorted(e["charts"])
        rd = e["releaseDate"]
        if rd:
            try:
                e["releaseDays"] = (ref - datetime.datetime.fromisoformat(
                    rd.replace("Z", "+00:00"))).days
            except Exception:
                e["releaseDays"] = None
        else:
            e["releaseDays"] = None
    return apps


def _top_new_categories(today_apps, yesterday_apps, top_n=3):
    """返回"今日新增数 Top N"分类（今日有、昨日为 0 的 App 数最多）。统一 3 元组 (cat, new_n, total)。"""
    today_cat = defaultdict(set)
    for a in today_apps:
        today_cat[a["category"]].add(a["app_id"])
    if not yesterday_apps:
        # 没昨日数据时退回"今日绝对数 Top"，补成 3 元组
        return [(c, len(ids), len(ids))
                for c, ids in sorted(today_cat.items(), key=lambda x: -len(x[1]))[:top_n]]
    yest_cat = defaultdict(set)
    for a in yesterday_apps:
        yest_cat[a["category"]].add(a["app_id"])
    delta = []
    for cat, ids in today_cat.items():
        new_n = len(ids - yest_cat.get(cat, set()))
        if new_n > 0:
            delta.append((cat, new_n, len(ids)))
    delta.sort(key=lambda x: -x[1])
    return delta[:top_n]


def _one_liner_highlight(today_apps, yesterday_apps, today_date):
    """顶部一句话亮点：**按当日最强信号择句式**。

    旧实现是固定模板「今日新增 N 款 App 到全数据；游戏占比 M%」——33 天回填后实测
    headline 唯一数仅 31/33，且 33 天**句式完全一致**，只换数字，读起来依旧"每天差不多"。

    现改为：先算 4 类候选信号，各自归一化成 0~1 的新闻强度，取最强的一条，
    用**与该信号匹配的句式**输出。信号不同 → 句子结构不同 → 真正的日间辨识度。
    today_date 仅作语义保留（调用方按位置传入）。
    """
    total = len(today_apps)
    if not total:
        return ""
    yest = yesterday_apps or []
    yest_map = {a["app_id"]: a for a in yest}
    today_ids = {a["app_id"] for a in today_apps}

    candidates = []   # [(strength, sentence), ...]

    # ---- A. 单款排名暴涨（昨日→今日 best_rank 提升最大者）----
    # 带具体 App 名的句子日间辨识度最高，故给最高权重
    best = None       # (gain, name, rank_from, rank_to)
    for a in today_apps:
        y = yest_map.get(a["app_id"])
        if not y:
            continue
        rf, rt = y.get("best_rank"), a.get("best_rank")
        if not rf or not rt:
            continue
        d = rf - rt
        if d > 0 and (best is None or d > best[0]):
            # 批次K：连同 url 一起带出，供下方渲染成超链接
            best = (d, a["name"], rf, rt, a.get("url"))
    if best:
        gain, jname, rf, rt, jurl = best
        if gain >= 15:
            # 批次K：App 名走超链接
            _jl = app_link({"name": jname, "url": jurl})
            # 同一信号按「终态 / 幅度」分档换措辞：避免 33 天都是同一句型只换 App 名
            if rt <= 10:
                sent = f"{_jl} 从 #{rf} 直取 #{rt}（+{gain} 位），今天最猛的一次头部冲刺。"
            elif gain >= 60:
                sent = f"{_jl} 一天暴涨 {gain} 位（#{rf} → #{rt}），是今天爬升最快的一款。"
            else:
                sent = f"{_jl} 今日上行 {gain} 位，从 #{rf} 来到 #{rt}。"
            candidates.append((min(gain / 60.0, 1.0) * 0.72, sent))

    # ---- B. 跨市场新冒头（昨日没有、今日已跨 ≥2 市场）----
    cross_new = [a for a in today_apps
                 if a["app_id"] not in yest_map and len(a.get("countries") or []) >= 2]
    # 批次A：改为调用全链路共用的 cross_delta_guard()，不再就地内联 1.8。
    # 原内联逻辑只护住了 headline 一处，spotlight / body_html 各自重算导致漏网；
    # 现在门禁只有一份实现，三处必然一致。
    baseline_ok, _baseline_reason, _baseline_ratio = cross_delta_guard(total, yest)
    if cross_new and baseline_ok:
        lead = max(cross_new, key=lambda a: len(a.get("countries") or []))
        lead_name = lead["name"]
        lead_url = lead.get("url")
        lead_cc = len(lead.get("countries") or [])
        n_cross = len(cross_new)
        if n_cross >= 5:
            # 批次K：跨市场领涨 App 名走超链接
            _ll = app_link({"name": lead_name, "url": lead_url})
            # 权重略高于 A：跨市场信号是"多款集体冒头"，与 A 的"单品爆发"是不同视角，
            # 两者此消彼长可让日间叙述视角自然轮转，而不是天天同一类
            candidates.append((min(n_cross / 15.0, 1.0) * 1.0,
                f"{n_cross} 款 App 今天首次跨 ≥2 个市场同时冒头，其中 {_ll} 已铺到 {lead_cc} 国。"))

    # ---- C. 分类异动（只取「非游戏」赛道）----
    # 【关键】Games 是结构性最大赛道（每天新进 40-90 款、在榜约 680 款），
    # 把它当"今日新闻"等于每天都报同一条 —— 这正是最初"研判每天差不多"的根因。
    # 故此处跳过 Games，只看非游戏分类；并整体降权（0.55），让带 App 名的 A/B 优先。
    if yest:
        for cat, new_n, cat_total in _top_new_categories(today_apps, yest, top_n=8):
            if cat == "Games":
                continue
            if new_n >= 4:
                cat_zh = g.CAT_ZH.get(cat, cat)
                candidates.append((min(new_n / 30.0, 1.0) * 0.55,
                    f"「{cat_zh}」今天新进 {new_n} 款，是今日扩增最快的非游戏赛道（该分类在榜 {cat_total} 款）。"))
            break

    # ---- D. 游戏占比偏离常态（基线约 66%）----
    # 早期数据分类字段缺失时 games 会为 0，那不是真信号，直接跳过
    games = sum(1 for a in today_apps if a["category"] == "Games")
    if games > 0 and total >= 300:
        pct = round(games * 100 / total)
        dev = abs(pct - 66)
        if dev >= 6:
            tone = "偏高" if pct > 66 else "偏低"
            tail = "今天榜单几乎被游戏包场" if pct > 66 else "非游戏 App 今天的存在感罕见地强"
            candidates.append((min(dev / 18.0, 1.0) * 0.6,
                f"游戏占了 {pct}%，比常态{tone}——{tail}。"))

    # ---- E. 兜底：总量变化 ----
    new_n = len(today_ids - set(yest_map.keys())) if yest else 0
    fallback = (f"今日全量数据在榜 {total} 款，其中新进 {new_n} 款。" if yest
                else f"今日全量数据在榜 {total} 款。")

    if not candidates:
        return fallback
    candidates.sort(key=lambda x: -x[0])
    return candidates[0][1]

def ev(evid):
    """把一批 App 渲染成「带超链接」的紧凑字符串：App 名 → 七麦详情 [国家列表]。"""
    parts = []
    for a in evid[:4]:
        url = (a.get("url") or "").strip()
        name = _html.escape(str(a.get("name") or ""), quote=True)
        cc = "".join(sorted(a.get("countries") or []))
        # 批次K：同 app_link —— 无 url 降级纯文本，不输出 href="#"
        if url and url != "#":
            parts.append(
                f'<a href="{_html.escape(url, quote=True)}" target="_blank" '
                f'rel="nofollow noopener" style="color:#1f2329;text-decoration:none">{name}</a>[{cc}]'
            )
        else:
            parts.append(f"{name}[{cc}]")
    return "、".join(parts)

def app_link(a, color="#1f2329"):
    """把单个 App 渲染为带超链接的 <b>App 名</b>。

    批次K 加固两点：
    1. 名称/URL 做 HTML 转义 —— App 名含 & < >（"Langauge & Voice"）会破坏整块表格。
    2. url 缺失时降级为纯文本，**不再输出 href="#"**。
       原来 `url or "#"` 会让无链接的 App 变成"可点但跳到页顶"，
       读者以为链接坏了，比不加链接更差。
    """
    name = _html.escape(str(a.get("name") or ""), quote=True)
    url = (a.get("url") or "").strip()
    if not url or url == "#":
        return f"<b>{name}</b>"
    url = _html.escape(url, quote=True)
    return (f'<a href="{url}" target="_blank" rel="nofollow noopener" '
            f'style="color:{color};text-decoration:none"><b>{name}</b></a>')

# ----------------- 机会归因：从证据推断「为什么」 -----------------
def infer_cause(c, d):
    """基于真实证据（分类/跨市场/定价/评分/名称关键词）推断机会成因，绝不写死。"""
    apps = d["apps"]
    names = " ".join(a["name"] + " " + a.get("note_en", "") for a in apps)
    paid_n = d["paid"]
    free_n = d["free"]
    hi_rating = sum(1 for a in apps if (a.get("ratingCount") or 0) >= 1000)
    # 🔴 11-29：premium 判据必须用**美区价**。price 的币种曾每天漂移
    #    （lookup 多国合并 first-wins）→ 本币 149.99 卢比（实际 ~$1.8）
    #    会被误判成「高定价」。现在 priceCurrency 记录了币种，
    #    只有 USD（或旧数据无币种字段时）才参与判定。
    def _is_premium(a):
        cur = (a.get("priceCurrency") or "").upper()
        if cur and cur != "USD":
            return False
        return (a.get("price") or 0) >= 19.99
    premium = sum(1 for a in apps if _is_premium(a))

    if c == "Games":
        if premium:
            return ("游戏机会主要来自「买断制主机/独立 IP 移植 + roguelike/解谜/模拟」集中首发："
                    f"样本中含 ${premium} 款高定价（$≥19.99）作品，靠口碑（{hi_rating} 款评价>1000）而非低价走量突围，"
                    "说明付费玩家愿为品质内容付费，是入场机会最集中的区间。")
        return ("游戏新晋以买断制小品与系列续作为主，靠口碑与工作室品牌红利驱动；"
                "付费榜换血快、长尾稳定，适合有研发能力的团队做差异化产品。")
    if re.search(r"drama|short|reel|剧|短剧", names, re.I):
        return ("AI 短剧 / 微短剧跨市场同步起势：需求由内容资产（版权/制作/投放）驱动，"
                "可与剧情 / 好感度系统复用，适合有内容或投放能力的团队。")
    if re.search(r"privacy|surveillance|scanner|anti|监控|隐私|glasses", names, re.I):
        return ("反监控 / 隐私工具蹭智能眼镜与「反科技巨头监控」时事热点：竞争极低、可快速复制，"
                "但窗口期短且受 App Store 政策风险约束。")
    if c == "Productivity":
        return ("本地化垂直生产力工具暴露「每个市场都有未被满足的垂直空白」模式：单市场信号多、跨市场少，"
                "机会真实但需本地市场知识与合规判断。")
    if c in ("Photo & Video", "Music"):
        return ("影像 / 音乐创作类随 UGC 与创作者经济升温：买断制长尾稳定，适合做轻量工具或特效/滤镜型产品。")
    if free_n > paid_n * 2:
        return ("该分类新晋集中在免费榜（免费 {free_n} / 付费 {paid_n}），说明需求走量但变现弱，"
                "机会更多在广告或内购型产品，而非买断。".format(free_n=free_n, paid_n=paid_n))
    if d["cross"] >= 1:
        return (f"有 {d['cross']} 款跨市场同款新晋，需求被多市场验证，机会确定性高于单市场信号；"
                "成因多为普适性需求或全球化内容/玩法。")
    return ("该分类新晋多为单市场信号、需求待验证；建议小步试水，先验证本地需求再扩展。")

# ----------------- 渲染 -----------------
CSS = """
* { box-sizing: border-box; }
body { font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif; margin:0; background:#f5f6f8; color:#1f2329; line-height:1.65; }
body.lang-en .zh { display:none; } body:not(.lang-en) .en { display:none; }
.wrap { max-width:1000px; margin:0 auto; padding:26px 18px 70px; }
h1 { font-size:22px; margin:0; }
.sub { color:#8a8f99; font-size:12px; margin:4px 0 16px; }
.toggle { float:right; background:#3b5bdb; color:#fff; border:0; border-radius:8px; padding:6px 14px; cursor:pointer; font-size:13px; }
.hero { background:linear-gradient(135deg,#3b5bdb,#5c7cfa); color:#fff; border-radius:14px; padding:20px 22px; margin-bottom:18px; }
.hero h2 { margin:0 0 8px; font-size:16px; color:#fff; }
.hero ul { margin:0; padding-left:18px; font-size:13px; } .hero li { margin:4px 0; } .hero b { color:#ffd43b; }
.sec { background:#fff; border-radius:12px; padding:16px 18px; margin:14px 0; box-shadow:0 1px 3px rgba(0,0,0,.05); }
.sec h3 { margin:0 0 10px; font-size:16px; display:flex; align-items:center; gap:8px; }
table { width:100%; border-collapse:collapse; font-size:13px; margin-top:6px; }
th,td { text-align:left; padding:8px 10px; border-bottom:1px solid #eef0f3; }
th { color:#8a8f99; font-weight:600; }
.tag { font-size:11px; padding:2px 8px; border-radius:6px; font-weight:600; }
.tag.blue { background:#e6fcf5; color:#0c8599; }
.tag.gray { background:#fff3bf; color:#e67700; }
.tag.red { background:#ffe3e3; color:#c92a2a; }
.card { border-left:4px solid #5c7cfa; background:#f8f9fb; border-radius:8px; padding:12px 14px; margin:10px 0; }
.card.blue { border-left-color:#0c8599; } .card.gray { border-left-color:#e67700; } .card.red { border-left-color:#c92a2a; }
.card h4 { margin:0 0 4px; font-size:14px; }
.card p { margin:4px 0; font-size:12.5px; color:#343a40; }
.ev { font-size:11px; color:#5b6b8a; }
.kpi { display:flex; gap:12px; flex-wrap:wrap; margin:8px 0; }
.kpi>div { flex:1; min-width:120px; background:#eef2ff; border-radius:10px; padding:10px 12px; }
.kpi b { font-size:18px; color:#3b5bdb; display:block; } .kpi span { font-size:11px; color:#5b6b8a; }
.note-box { background:#fff8e6; border-left:4px solid #ffd43b; padding:11px 15px; border-radius:8px; font-size:12px; color:#7a5b00; margin:16px 0; }
.foot { color:#8a8f99; font-size:11px; margin-top:24px; text-align:center; }
"""

def bi(zh, en):
    return f'<span class="zh">{zh}</span><span class="en">{en}</span>'

def bi_block(zh, en):
    return f'<div class="zh">{zh}</div><div class="en">{en}</div>'


def _daily_radar_block(apps, yesterday_apps, target_date=None, baseline_ok=True):
    """今日变化雷达（批次 L · 2026-11-20）——根治「研判每天差不多」。

    诊断：旧报告第一屏是存量分类表 + 长期跨市场头部（Bus Fever/Township…
    天天不变），真正的日间变化藏在下半部分。读者打开 5 天报告感觉雷同。

    本模块把 4 类**日间敏感**信号提取到置顶位置，每天必然不同：
      1) 涨幅榜：昨日→今日 best_rank 提升最大的 5 款（带 #from→#to）
      2) 新面孔：昨日没、今日直接跨 ≥2 国的 App
      3) 掉出榜：昨日在、今日不在的 App（按昨日 rank 最好的 5 款）
      4) 全景对比条：在榜总数 / 新进 / 掉出 / 中位排名的 vs 昨日

    🔴 基线护栏：跨日采集面不可比时（baseline_ok=False），只给绝对值、
       不输出"新进/掉出"的同比——否则扩增国家造成的假换手会污染雷达。
    """
    if not apps:
        return ""
    yest = yesterday_apps or []
    ymap = {a["app_id"]: a for a in yest}
    tids = {a["app_id"] for a in apps}
    yids = set(ymap)

    # ---- 1) 涨幅榜 ----
    surges = []
    if yest and baseline_ok:
        for a in apps:
            if not a:
                continue
            y = ymap.get(a["app_id"])
            if not y:
                continue
            rf, rt = y.get("best_rank"), a.get("best_rank")
            if rf and rt and rf - rt >= 10:
                surges.append((rf - rt, rf, rt, a))
    surges.sort(key=lambda x: -x[0])
    surges = surges[:5]

    # ---- 2) 新面孔（首日即跨市场）----
    cross_new = [a for a in apps if a["app_id"] not in yids and len(a.get("countries") or []) >= 2]
    cross_new.sort(key=lambda a: -len(a.get("countries") or []))
    cross_new = cross_new[:5]

    # ---- 3) 掉出榜（昨日在、今日不在；取昨日排名最靠前的）----
    dropped = []
    if yest and baseline_ok:
        for aid in yids - tids:
            y = ymap[aid]
            if y.get("best_rank"):
                dropped.append((y["best_rank"], y))
    dropped.sort(key=lambda x: x[0])
    dropped = dropped[:5]

    # ---- 4) 全景对比 ----
    def median_rank(arr):
        rs = sorted(a["best_rank"] for a in arr if a.get("best_rank"))
        if not rs:
            return None
        n = len(rs)
        return rs[n // 2] if n % 2 else (rs[n // 2 - 1] + rs[n // 2]) / 2

    t_med, y_med = median_rank(apps), median_rank(yest)
    n_new = len(tids - yids) if yest else 0
    n_drop = len(yids - tids) if yest else 0

    date_s = target_date or ""
    # 对比条
    if yest and baseline_ok:
        cmp_txt = (f"在榜 <b>{len(apps)}</b> 款（昨 {len(yest)}，"
                   f"<span style='color:#fa8c16'>{'+' if len(apps)>=len(yest) else ''}{len(apps)-len(yest)}</span>）"
                   f" · 新进 <b style='color:#2f9e44'>{n_new}</b> · 掉出 <b style='color:#e03131'>{n_drop}</b>"
                   + (f" · 中位排名 #{t_med:.0f}（昨 #{y_med:.0f}）" if t_med and y_med else ""))
    elif yest:
        cmp_txt = (f"在榜 <b>{len(apps)}</b> 款 · ⚠️ 昨日基线不可比，同比已隐藏"
                   "（采集面扩张时会把扩增国家误判成换手）")
    else:
        cmp_txt = f"在榜 <b>{len(apps)}</b> 款 · 无昨日基线"

    # 列渲染
    def surge_li(gain, rf, rt, a):
        return (f"<li>{app_link(a)} <span style='color:#2f9e44;font-weight:600'>#{rf}→#{rt} (+{gain})</span>"
                f" <span style='color:#868e96'>· {g.CAT_ZH.get(a.get('category',''), a.get('category',''))}</span></li>")

    def cross_li(a):
        cc = "/".join(sorted(a.get("countries") or []))
        return (f"<li>{app_link(a)} <span style='color:#1971c2'>[{cc}]</span>"
                f" <span style='color:#868e96'>最佳 #{a.get('best_rank')}</span></li>")

    def drop_li(rank, y):
        return (f"<li>{app_link(y)} <span style='color:#e03131'>昨 #{rank} → 今不在榜</span></li>")

    cols = []  # (中文标题, 英文标题, 内容, 颜色)
    cols.append(("🔺 今日涨幅榜", "Top Surges", surges and "".join(surge_li(*s) for s in surges)
                 or "<span style='color:#adb5bd'>今日无显著提升（≥10位）</span>", "#2f9e44"))
    cols.append(("🆕 首现即跨市场", "New Cross-market", cross_new and "".join(cross_li(a) for a in cross_new)
                 or "<span style='color:#adb5bd'>今日无新冒头跨市场 App</span>", "#1971c2"))
    cols.append(("🔻 掉出榜", "Dropped Off", dropped and "".join(drop_li(*d) for d in dropped)
                 or "<span style='color:#adb5bd'>今日无显著掉榜</span>", "#e03131"))

    cards = "".join(
        f"<div style='flex:1;min-width:210px;background:#fff;border:1px solid #e9ecef;border-top:3px solid {c};border-radius:9px;padding:11px 13px'>"
        f"<div style='font-size:12.5px;font-weight:700;color:{c};margin-bottom:7px'>{bi(title_zh, title_en)}</div>"
        f"<ul style='margin:0;padding-left:16px;font-size:12px;color:#343a40;line-height:1.85'>{body}</ul></div>"
        for title_zh, title_en, body, c in cols)

    return (
        f"<div class='sec' style='border-left:4px solid #f76707;background:linear-gradient(135deg,#fff9f5,#fff);margin:10px 0'>"
        f"<h3>⚡ {bi('今日变化雷达 · 只看今天与昨天的差异', 'Daily Change Radar · today vs yesterday only')}</h3>"
        f"<p style='font-size:12.5px;color:#495057;margin:0 0 10px'>{date_s} · {cmp_txt}</p>"
        f"<div style='display:flex;flex-wrap:wrap;gap:10px'>{cards}</div>"
        f"<p style='font-size:11px;color:#adb5bd;margin:9px 0 0'>"
        f"{bi('口径：涨幅=昨日最佳排名−今日最佳排名（数字变小=名次靠前）；首现=昨日在榜集合中不存在；掉榜=昨日在、今日全量榜中已无。跨日基线不可比时同比自动隐藏。', 'Method: surge = yesterday best rank − today best rank; new = absent in yesterday set; dropped = present yesterday but gone today. Day-over-day suppressed when baseline incomparable.')}</p>"
        f"</div>")


def _market_profile_block(apps, yesterday_apps, baseline_ok=True,
                          market_profile=None, target_date=None):
    """批次E：把市场二维画像渲染成 HTML 片段。

    口径说明（避免误读）：
      entry_rate  = 新进榜占比，**越高越好进**（榜单流动性高）
      rise_rate   = 排名上升≥5位的占比，**越高越容易起量**
      象限阈值取本次全部国家分布的中位数，不用硬编码绝对值。
    样本不足（confidence != high）时**不给象限结论**，只标"待观察"。

    ⚠️ market_profile 参数：市场是**全局属性**，不该按 free/paid/grossing
    算三遍。body_html 会被三个榜各调一次，若在里面自己算，同一个国家会
    出现"免费榜里好进、畅销榜里难进"两份矛盾结论。
    所以由 main 统一用**全量 apps** 算一次，三榜共用同一份结果。
    """
    try:
        import market_profile as mp
        import api_server as srv

        if market_profile is None:
            # 兜底路径（单测或直接调用 body_html 时）：自己算一次
            rise_map = {}
            for aid, d in getattr(srv, "_LAST_DELTA_CACHE", {}).items():
                rise_map[aid] = srv.rank_rise(d)
            market_profile = mp.compute_market_profile(
                apps, yesterday_apps,
                baseline_ok=baseline_ok,
                rank_rise=lambda aid, br: rise_map.get(aid),
                median_thresholds=True)
        prof = market_profile
    except Exception as e:
        return (f"<p style='font-size:12.5px;color:#868e96;margin:8px 0 4px'>"
                f"市场画像未生成（{e}）</p>")

    if not prof:
        return ""

    # 四象限配色：蓝=值得投、红=别碰、灰=观察、黄=试水
    Q_COLOR = {
        "蓝海放量区 · 好进且易起量": "#1971c2",
        "产品放大区 · 难进但起量猛": "#7048e8",
        "冷启动验证区 · 好进但需求存疑": "#f08c00",
        "红海锁死区 · 难进且不涨": "#c92a2a",
        "待观察（样本不足）": "#868e96",
    }
    CONF_TAG = {"high": "", "medium": " ⚠️", "low": " ⚠️⚠️"}

    rows = ""
    for m in prof:
        er = m["entry_rate"]
        rr = m["rise_event_rate"]
        er_txt = f"{er*100:.1f}%" if er is not None else "—"
        rr_txt = f"{rr*100:.1f}%" if rr is not None else "—"
        new_txt = str(m["new_n"]) if m["new_n"] is not None else "—"
        qcolor = Q_COLOR.get(m["quadrant"], "#495057")
        # 置信度不足时不显示象限名，只显示"待观察"——避免把
        # "3 个 App 恰好都在涨"呈现成"某国需求旺盛"
        qtxt = m["quadrant"].split(" · ")[0]
        rows += (
            f"<tr>"
            f"<td style='white-space:nowrap'><b>{m['flag']} {m['country_zh']}</b></td>"
            f"<td style='text-align:center'>{m['sample_size']}</td>"
            f"<td style='text-align:center'>{new_txt}</td>"
            f"<td style='text-align:center'>{er_txt}</td>"
            f"<td style='text-align:center'>{rr_txt}</td>"
            f"<td style='color:{qcolor};font-weight:600;white-space:nowrap'>"
            f"{qtxt}{CONF_TAG.get(m['confidence'], '')}</td>"
            f"</tr>")

    # 取两个值得说的象限做一句话结论
    def _names(label, k=3):
        return "、".join(m["country_zh"] for m in prof if m["quadrant"] == label)[:40]

    amp = _names("产品放大区 · 难进但起量猛")
    blue = _names("蓝海放量区 · 好进且易起量")
    red = _names("红海锁死区 · 难进且不涨")
    cold = _names("冷启动验证区 · 好进但需求存疑")
    bits = []
    if amp:
        bits.append(f"**已验证的赢家**（难进但起量猛）：{amp}——新 App 挤进去慢，但一旦站住量级大，适合重投。")
    if blue:
        bits.append(f"**性价比最高**（好进且易起量）：{blue}——适合首选投放。")
    if cold:
        bits.append(f"**适合低成本试水**（好进但需求存疑）：{cold}——先验证再决定要不要加码。")
    if red:
        bits.append(f"**不建议新手进入**（难进且不涨）：{red}。")
    summary = " ".join(bits)

    warn = ""
    lowc = [m["country_zh"] for m in prof if m["confidence"] != "high"]
    if lowc:
        warn = (f"<p style='font-size:12px;color:#f08c00;margin:4px 0 0'>"
                f"⚠️ 样本不足已降级为「待观察」：{'、'.join(lowc)}</p>")

    # ---- 职责互斥声明：与「分榜段日报」的市场汇总表分工 ----
    # 日报表 = 当日事实流水（在榜/新晋/谁最强）；本表 = 二维评价（好不好进/易不易起量）。
    _rp_href = f"report_{target_date}.html" if target_date else "report.html"

    return (
        "<div class='sec' style='border-left:4px solid #0c8599;background:#f0f9ff;margin:10px 0'>"
        "<h3>🌍 市场二维画像：进入难度 × 起量密度</h3>"
        "<p style='font-size:12.5px;color:#495057;margin:0 0 6px'>"
        "「进入难度」= 新进榜占比，越高说明榜单流动性高、<b>越好进</b>；"
        "「起量密度」= 排名上升≥5 位的 App 占比，越高说明<b>越容易起量</b>。"
        "两者正交——广而浅与窄而深是不同投放策略。"
        f"{warn}</p>"
        "<p style='font-size:12px;color:#5b636e;margin:0 0 8px;line-height:1.6'>"
        "本表是<b>二维评价</b>（好不好进 / 容不容易起量），对同一批市场做长期判断。"
        "只想看<b>今天每个市场在榜多少、新晋多少</b>的事实流水 → "
        f"<a href='{_rp_href}' target='_blank' style='color:#364fbd;font-weight:600'>分榜段日报</a>。"
        "</p>"
        "<table style='width:100%;font-size:12.5px;border-collapse:collapse'>"
        "<thead><tr style='background:#e3f2fd'>"
        "<th style='text-align:left'>市场</th><th>样本</th><th>新进</th>"
        "<th>进入难度</th><th>起量密度</th><th style='text-align:left'>分档</th>"
        "</tr></thead><tbody>" + rows + "</tbody></table>"
        f"<p style='font-size:12.5px;color:#343a40;margin:8px 0 0'>{summary}</p>"
        "</div>")


def body_html(gstats, apps, cat, tiers, cross_apps, spots, tlabel_zh="免费榜", tlabel_en="Free",
               yesterday_apps=None, target_date=None, base_cat=None,
               market_profile=None, rising_candidates=None):
    today = target_date or datetime.date.today().strftime("%Y-%m-%d")
    # ---- 时间口径卡片（11-20 用户反馈：全站更新频率标注混乱）----
    # 「每日更新」与「统计窗口」必须分开写。本页是日更 × 跨日差分（2 天窗口），
    # 与真机会周报（周更 × 30 天首现窗）、30 天资讯（日更 × 30 天滚动窗）都不同。
    try:
        # 🔴 yesterday_apps 是 **app 列表**（不是 dict），没有 .get()。
        # 原实现写成 yesterday_apps.get("data_date") → AttributeError
        # → 被外层 except 吞掉 → time_axis 静默变成空串（时间口径卡整块不渲染）。
        # 昨天日期直接由 today 减一天推算，与实际加载的基线日一致。
        _ydate = "—"
        try:
            _ydate = (datetime.date.fromisoformat(today) - datetime.timedelta(days=1)).isoformat()
        except Exception:
            pass
        time_axis = (
            '<div class="sec" style="border-left:4px solid #364fbd;background:#fbfcfe">'
            '<h3>🕒 本报告的时间口径</h3>'
            '<p style="font-size:12.5px;color:#495057;margin:0 0 8px;line-height:1.6">'
            '「多久发一次」和「统计多少天」是两件事，这里分开写清楚。</p>'
            '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:9px">'
            '<div style="background:#fff;border:1px solid #e6eaf0;border-radius:9px;padding:10px 12px">'
            '<div style="font-size:10.5px;font-weight:700;color:#3b5bdb;margin-bottom:3px">① 更新节奏</div>'
            '<div style="font-size:13px;font-weight:650;color:#1f2329">每日 09:00 自动重算</div>'
            '<div style="font-size:11.5px;color:#5b636e;margin-top:4px;line-height:1.55">'
            '本页内容<b>每天重做一遍</b>，昨天和今天的结论不同。</div></div>'
            '<div style="background:#fff;border:1px solid #e6eaf0;border-radius:9px;padding:10px 12px">'
            '<div style="font-size:10.5px;font-weight:700;color:#3b5bdb;margin-bottom:3px">② 统计窗口</div>'
            f'<div style="font-size:13px;font-weight:650;color:#1f2329">跨日差分（{today} vs {_ydate}）</div>'
            '<div style="font-size:11.5px;color:#5b636e;margin-top:4px;line-height:1.55">'
            '核心结论只回答<b>「今天和昨天相比变了什么」</b>，不是窗口内的累计量。</div></div>'
            '<div style="background:#fff;border:1px solid #e6eaf0;border-radius:9px;padding:10px 12px">'
            '<div style="font-size:10.5px;font-weight:700;color:#3b5bdb;margin-bottom:3px">③ 榜位性质</div>'
            '<div style="font-size:13px;font-weight:650;color:#1f2329">数据日快照（非实时）</div>'
            '<div style="font-size:11.5px;color:#5b636e;margin-top:4px;line-height:1.55">'
            '页面所有 #数字 是<b>采集那一刻</b>的榜位，与你此刻看到的实时名次可能不同。</div></div>'
            '</div></div>'
        )
    except Exception:
        time_axis = ""

    # ---- 今日一句话亮点（基于跨日 diff 动态生成） ----
    try:
        one_liner = _one_liner_highlight(apps, yesterday_apps, today)
    except Exception:
        one_liner = ""
    one_liner_block = (
        f'<div class="sec" style="border-left:4px solid #fa8c16;background:#fff8e1">'
        f'<h3>📌 {bi("今日亮点（基于跨日对比）","Today headline (cross-day diff)")}</h3>'
        f'<p style="font-size:14px;color:#1f2329;margin:0">{one_liner}</p></div>'
    ) if one_liner else ""

    # ---- 今日变化雷达（批次L）：置顶、每日必不同的跨日差异模块 ----
    try:
        _radar_ok, _radar_reason, _ = cross_delta_guard(len(apps), yesterday_apps)
        radar_block = _daily_radar_block(apps, yesterday_apps, today, _radar_ok)
    except Exception as _e:
        import traceback as _tb
        print(f"  [warn] daily radar failed: {_e}")
        _tb.print_exc()
        radar_block = ""

    # ---- 初期机会（Rising Stars）—— 真正区分"刚被发现"与"刚上架已爆" ----
    # 🔴 批次F 修复 1：**rising 由 main 传入，本函数不再自己算**。
    # 旧实现在 body_html 内部调 build_apps + _build_rising_stars，而 body_html
    # 会被 free/paid/grossing 各调一次 ⇒ 同一份「全量榜」结论被重复计算并
    # **重复渲染 3 遍**。这不只是浪费：读者会以为三个榜各有一套初期机会，
    # 而实际上三次结果完全相同。
    #
    # 🔴 批次F P0 修复 2（历史污染）：旧代码用 `build_apps(None)` 取「最新日」，
    # 且 _build_rising_stars 不传 today_date（它默认去扫 CACHE 第一个键猜今天）。
    # generate_analysis 按日期循环调 body_html（33 天回填 = 99 次调用），
    # 于是**每一天的日报里这一块显示的都是同一份"今天"的数据**，
    # 历史页与今天页长得一模一样，且不报错。
    # 现在由 main 统一用 (target_date) 计算一次，三榜共用。
    rising = rising_candidates or []
    rising_rows = ""
    for r in rising:
        sig = r.get("signals", {})
        # 评分明细：5 个分量
        sc = r.get("scores", {})
        sc_zh = (
            f"新 {sc.get('freshness', 0)} · "

            # 批次D：文案从「小国」改为「覆盖」——分值语义已从"铺得窄"翻转成"铺得开"，
            # 若还写「小国」会出现"小国得分高"的反向阅读，优先读 small_market 兼容键。
            f"覆盖 {sc.get('reach', sc.get('small_market', 0))} · "
            f"上升 {sc.get('rank_up', 0)} · "
            f"新冒头 {sc.get('first_seen', 0)}"
        )
        watch_badge = " ⌚" if r.get("isWatch") else ""
        first_badge = " <span style='background:#e7f5ff;color:#1971c2;padding:1px 6px;border-radius:4px;font-size:11px'>首次上榜</span>" if sig.get("is_first_seen") else ""
        # 🔴 批次I：分层标签。
        # 之前 api_server 已经产出 layer/layer_label，但表格里没渲染 ——
        # 于是页面上 10 条候选看起来是同一份可信度排序，实际高位观察位
        # （14 天存活 87%、升段 10%）和榜尾起量位（存活 66%、升段 29%）
        # 是两个目标互斥的群体，混排会让人误读成同一张可信度榜单。
        # 批次H 的常量注释里写的"87% / 7.7%"是分位实测值，
        # 这里用 layer_note 原样带出，避免文案与算法再次各说各话。
        _lay = r.get("layer")
        if _lay == "high":
            layer_badge = (
                " <span style='background:#e6f4ea;color:#0b7a3b;padding:1px 6px;"
                "border-radius:4px;font-size:11px'>高位观察位</span>"
            )
        elif _lay == "tail":
            layer_badge = (
                " <span style='background:#fff4e6;color:#d9480f;padding:1px 6px;"
                "border-radius:4px;font-size:11px'>榜尾起量位</span>"
            )
        else:
            layer_badge = ""
        layer_note = r.get("layer_note") or ""
        rc = sig.get("ratingCount")
        # 🔴 11-21：评分数取自 iTunes lookup 的**美国区**数据（LOOKUP_URL 写死
        # country=us），与该候选所在国家口径不一致 —— 只作参考，不参与筛选与打分。
        rc_txt = (f"<span title=\"评分数取自 iTunes lookup 的美国区数据，非该榜国家口径，仅供参考\">{rc}</span>"
                  if rc is not None else "—")
        # 批次D P0 修复：rank_delta = rank_now - rank_then，**负数=上升**。
        # 原写法把正数渲染成 ↑，等于把"排名下滑"显示成"上升"。
        # 优先读归一后的 rank_rise（正数=上升）；老数据无此字段时回退并取反。
        _rise = sig.get("rank_rise")
        if _rise is None:
            _rise = -(sig.get("rank_delta") or 0)
        delta_txt = (f"↑{abs(_rise)} 位" if _rise and _rise > 0 else
                     f"↓{abs(_rise)} 位" if _rise and _rise < 0 else
                     "新上榜" if sig.get("is_first_seen") else "—")
        in_big = sig.get("in_big_market")
        big_badge = " <span style='background:#fff5f5;color:#c92a2a;padding:1px 6px;border-radius:4px;font-size:11px'>已进入大市场</span>" if in_big else ""
        rising_rows += f"""<tr>
          <td>{app_link(r)} {watch_badge}{first_badge}{layer_badge}{big_badge}</td>
          <td style='font-size:12px'>{g.CAT_ZH.get(r.get('category',''), r.get('category','—'))}</td>
          <td style='text-align:center'>{sig.get('releaseDays','—')}天</td>
          <td style='text-align:center'>{rc_txt}</td>
          <td style='text-align:center'>{sig.get('countries_count','—')}</td>
          <td style='text-align:center'>{sig.get('rank_now','—')}</td>
          <td style='text-align:center;font-weight:600;color:#0c8599'>{delta_txt}</td>
          <td style='text-align:center'><b style='color:#0c8599;font-size:15px'>{r.get('score','—')}</b><br><span style='font-size:10.5px;color:#868e96'>{sc_zh}</span></td>
        </tr>"""
        if layer_note:
            rising_rows += (
                f"<tr><td colspan='8' style='font-size:11px;color:#868e96;"
                f"padding:0 0 8px 0'>{layer_note}</td></tr>"
            )
    if rising_rows:
        rising_block = f"""<div class="sec" style="border-left:4px solid #20c997">
  <h3>🌱 {bi('初期机会（分层输出 · 高位求存活 / 榜尾求升段）','Rising Stars · high-rank for survival, tail-rank for tier-up')}</h3>
  <p style="font-size:12px;color:#868e96;margin:0 0 10px">{bi(
      '入选标准：上架 14-180 天 + <b>排名改善 ≥20 位</b>。'
      '<b>🔴 11-21 口径变更</b>：<b>评论数已从入选标准中移除</b> —— 评分数取数写死美国区却套用到 63 国榜单，'
      '且存在 4900 万条评论的异常值、30% 的 App 根本没有该字段，'
      '用它当门槛等于用噪声筛真信号；评分维度同时退出打分（4 维权重归一化到 100）。<br>'
      '（门槛由 33 天真实回测分档扫描定出：真实改善候选的上升位数中位数只有 23 位，'
      '门槛定到 50 会让 90% 名额被弱信号补位，存活率反而掉到 74%。）<br>'
      '按入场名次分两层各取 5 条：<b>高位观察位</b>（rank≤40，14 天存活 95.7%、峰值升段 28.6%，求「稳」）与 <b>榜尾起量位</b>（rank&gt;40，存活 65.7%、峰值升段 50.0%，求「爆」）。'
      '两者目标互斥，请勿混读为同一张可信度榜单。<br>'
      '<b>口径提示</b>：「峰值升段」= 期间内到过的最好段位（中途冲过就算），'
      '榜尾层多的是「冲过又掉下来」的，因此终点升段率两层接近（17.1% vs 22.9%，p=0.53）。',
      'Filter: released 14-180 days + rank improved ≥20 (threshold chosen by scanning real 33-day backtests; median rise is only 23, so a 50 threshold would let weak signals backfill and drop survival to 74%). Two layers of 5: high-rank (survival-oriented, 95.7% survival) vs tail-rank (peak-tier-up-oriented, 50.0%); the two goals conflict, do not read them as one confidence ranking. Note: peak-tier-up counts transient peaks, so endpoint tier-up is similar across layers. Rating count was removed from the filter on 2026-11-21 (lookup was hardcoded to the US storefront while applied to 63 country charts, and contains a 49-million-review outlier); the rating dimension was also removed from scoring, with the remaining 4 weights renormalized to 100.'
  )}</p>
  <table><thead><tr>
    <th>{bi('App','App')}</th>
    <th>{bi('分类','Cat')}</th>
    <th>{bi('上架','Age')}</th>
    <th>{bi('评论数(美区参考)','Ratings (US ref)')}</th>
    <th>{bi('国数','Cntrys')}</th>
    <th>{bi('当前 rank','Now')}</th>
    <th>{bi('趋势','Trend')}</th>
    <th>{bi('评分','Score')}</th>
  </tr></thead>
  <tbody>{rising_rows}</tbody></table>
</div>"""
    else:
        rising_block = ""
    today = target_date or datetime.date.today().strftime("%Y-%m-%d")
    # 赛道研判：按新晋数降序，区分 tier
    ordered = sorted(cat.items(), key=lambda x: -x[1]["n"])
    blue = [(c, d) for c, d in ordered if tiers[c] == "blue"]
    gray = [(c, d) for c, d in ordered if tiers[c] == "gray"]
    red  = [(c, d) for c, d in ordered if tiers[c] == "red"]

    # ---- 批次A：采集完整度门禁 ----
    # 8-25 / 8-26 只有 8 段（正常 17 段/榜），日报却照常输出全部结论。
    # 段数不足时把整份日报显式降级为"仅供参考"，而不是让人误读成市场衰退。
    seg_n = gstats.get("seg_count") or 0
    # 期望段数按当前榜类型推：N 国 × 1 榜。g.build("free") 只聚合 free 段。
    # 🔴 11-21：国家数从 17 扩到 63，fallback 不能再写死 17。
    seg_expected = len(g.COUNTRY_NAME) or len(appstore_feed.COUNTRY_NAME)
    cov_ok, cov_ratio, cov_label = coverage_gate(seg_n, seg_expected)
    if not cov_ok:
        cover_banner = (f"<div class='card' style='border-left:3px solid #d9480f'>"
                        f"<h4 style='font-size:13px;color:#c92a2a'>⚠️ 采集{cov_label} · 本页仅供"
                        f"参考，不宜作为决策依据</h4>"
                        f"<p style='font-size:12px;color:#868e96'>当日{tlabel_zh}仅覆盖 {seg_n}/{seg_expected} 段"
                        f"（{cov_ratio*100:.0f}%）。缺失市场会让「新增数」「跨市场数」"
                        f"被系统性低估，看起来像市场衰退，实为采集不全。</p></div>")
    else:
        cover_banner = (f"<p style='font-size:11.5px;color:#868e96;margin:0 0 10px'>"
                        f"采集覆盖 {seg_n}/{seg_expected} 段（{cov_ratio*100:.0f}%）· 可比基线正常</p>")

    kpi = f"""<div class="kpi">
      <div><b>{gstats['total']}</b><span>{bi('最全数据 App 数','Full-data apps')}</span></div>
      <div><b>{gstats['games']}</b><span>{bi('游戏类','Games')}</span></div>
      <div><b>{gstats['non']}</b><span>{bi('非游戏 App','Non-game')}</span></div>
      <div><b>{len(blue)}</b><span>{bi('蓝海候选赛道','Blue-ocean tracks')}</span></div>
    </div>{cover_banner}"""

    # 榜单快照（批次B：新增「存量」与「起量率」两列）
    # 起量率 = 相对基线新增 ÷ 存量，是唯一能横向比较的指标。缺基线时显示 —，
    # 不用 0 或「新增 0 款」冒充，那会把"没有基线"说成"没有机会"。
    rows = ""
    for c, d in ordered[:8]:
        rr = d.get("rise_rate")
        rr_txt = f"{rr*100:.1f}%" if rr is not None else "—"
        nn = d.get("new_n")
        nn_txt = str(nn) if nn is not None else "—"
        rows += (f"<tr><td>{g.CAT_ZH.get(c,c)}</td><td>{d.get('base_n', d['n'])}</td>"
                 f"<td>{nn_txt}</td><td>{rr_txt}</td>"
                 f"<td>{d['cross']}</td><td>{len(d['countries'])}</td><td>{d['avg_rank']}</td>"
                 f"<td><span class='tag {tiers[c]}'>{ {'blue':'蓝海','gray':'灰域','red':'红海'}[tiers[c]] }</span></td></tr>")

    if any(d.get("rise_rate") is not None for d in cat.values()):
        rate_note = (f"<p style='font-size:11.5px;color:#868e96;margin:6px 0 0'>"
                     f"起量率 = 相对昨日基线的新增 App 数 ÷ 该分类存量。"
                     f"它比绝对数量更能横向比较——某分类机会多，往往只是它本身存量就大。</p>")
    else:
        rate_note = (f"<p style='font-size:11.5px;color:#c92a2a;margin:6px 0 0'>"
                     f"⚠️ 昨日基线不可比，起量率未计算（不做臆造）</p>")

    # ---- ① 从榜单发现机会（Opportunity discovery，先于归因）----
    # 改造：原"跨市场验证"是长期头部 App（Instagram 这类）每天不变；改为"今日新增且立即跨 ≥2 国"
    #      原"分类聚类"是"全量 Top"，永远是游戏；改为"今日新增数 Top（含 vs 昨日）"
    opp_items = []

    # 1a. 今日新冒头 + 跨 ≥2 国（动态：昨天不在榜 + 今天跨市场）
    # 批次A：与 spotlight / headline 共用同一护栏。旧实现此处独立重算，
    # 是 8-27「257 款」在正文漏网的第二个源头。
    today_ids = {a["app_id"] for a in apps}
    yesterday_ids = {a["app_id"] for a in (yesterday_apps or [])}
    new_ids = today_ids - yesterday_ids
    body_cmp_ok, body_cmp_reason, _ = cross_delta_guard(len(apps), yesterday_apps)
    cross_new = [a for a in apps
                 if a["app_id"] in new_ids and len(a["countries"]) >= 2]
    if cross_new:
        items = sorted(cross_new, key=lambda x: -len(x["countries"]))[:10]
        delta_vs_yest = ""
        if yesterday_apps and body_cmp_ok:
            yest_cross_new = sum(1 for a in yesterday_apps
                                 if a["app_id"] not in today_ids - new_ids
                                 and len(a["countries"]) >= 2)
            d = len(cross_new) - yest_cross_new
            arrow = "↑↑" if d >= 3 else ("↑" if d > 0 else ("—" if d == 0 else "↓"))
            delta_vs_yest = f"昨日 {yest_cross_new} 款 → 今日 {len(cross_new)} 款 {arrow}"
        elif yesterday_apps:
            delta_vs_yest = f"⚠️ 昨日基线不可比（{body_cmp_reason}），同比已隐藏"
        opp_items.append((f"🔭 今日新冒头跨市场验证（昨日没、今日直接跨 ≥2 国 · {delta_vs_yest}）",
                          "<ul style='font-size:12.5px;color:#343a40'>" + "".join(
                              f"<li>{app_link(a)} <span class='ev'>[{'/'.join(sorted(a['countries']))}]</span> · {g.CAT_ZH.get(a['category'],a['category'])} · 最佳 #{a['best_rank']}</li>"
                              for a in items) + "</ul>"))
    # 1b. 长期跨市场验证（稳定头部 App 池）
    # 批次L：这些头部（Bus Fever / Township / Block Blast…）天天不变，是
    # 「研判每天差不多」的元凶之一。改为 <details> 折叠，默认收起，
    # 让读者第一屏只看到当日真实变化；需要背景时再手动展开。
    if cross_apps:
        items = sorted(cross_apps, key=lambda x: -len(x["countries"]))[:5]
        _static_list = ("<ul style='font-size:12.5px;color:#868e96'>" + "".join(
            f"<li>{app_link(a)} <span class='ev'>[{'/'.join(sorted(a['countries']))}]</span> · {g.CAT_ZH.get(a['category'],a['category'])} · 最佳 #{a['best_rank']}</li>"
            for a in items) + "</ul>")
        _folded = (f"<details style='margin:8px 0'><summary style='cursor:pointer;font-size:12.5px;color:#868e96'>"
                   f"🔭 长期跨市场验证（稳定头部·背景参考，点击展开）· 这批 App 长期不变，不代表今日机会</summary>"
                   f"{_static_list}</details>")
        opp_items.append(("", _folded))

    # ---- 批次E：市场二维画像（进入难度 × 起量密度）----
    # 批次D 修好"铺得开是正分"之后，紧接着的问题是"铺到哪里的开值钱"。
    # 原来 reach 只数国家个数，把"在巴西起量"和"在德国起量"等价看待，
    # 而这两者的进入难度差一个数量级。这里给出可解释的四象限分档。
    market_block = _market_profile_block(apps, yesterday_apps, body_cmp_ok,
                                         market_profile=market_profile,
                                         target_date=target_date)

    # ---- 批次C：赛道结构稳定性（区分"结构变了"与"某产品突破了"）----
    # 33 天实测全部分类相对变化 < 2%，真实答案是"结构稳定"。旧指标体系没有能力
    # 表达这个答案，只能把日间抖动呈现为"格局变化"。这里显式给出结构判定。
    shift_label, shift_rows = structure_shift(cat, base_cat)
    if shift_label in ("稳定", "变化"):
        # 取"双方存量都够大"的分类里变化最大的那条，避免拿小基数噪声当结论
        solid = [r for r in shift_rows if r[1] >= 15 and r[2] >= 15]
        top = solid[0] if solid else None
        worst_txt = (f"（{g.CAT_ZH.get(top[0], top[0])} {top[1]}→{top[2]}，{top[3]*100:+.1f}%）"
                     if top else "")
    else:
        worst_txt = ""
    if shift_label == "稳定":
        shift_note = (f"📊 赛道结构判定：【稳定】{worst_txt}，未达 5% 阈值。"
                      f"榜单生态进入成熟期，不存在「某赛道正在爆发」这类信号——"
                      f"选品应基于长期结构性需求，不要追日间涨跌。")
    elif shift_label == "基线漂移":
        shift_note = ("📊 赛道结构判定：【基线漂移，本次不给结论】"
                      "没有任何分类的存量达到统计下限，同比不可比，故不报告结构变化。")
    else:
        shift_note = (f"📊 赛道结构判定：【变化】{worst_txt}——"
                      "但需先确认是真实赛道变化还是个别产品突破。")
    structure_block = f"<p style='font-size:12.5px;color:#343a40;margin:8px 0 4px'>{shift_note}</p>"

    # 2. 分类聚类机会：今日新增数 Top 3 分类（动态，含 vs 昨日）
    top_new_cats = _top_new_categories(apps, yesterday_apps, top_n=5)
    if top_new_cats:
        cat_li = ""
        for entry in top_new_cats:
            cat, new_n, total = entry
            if yesterday_apps and body_cmp_ok:
                yest_n = len({a["app_id"] for a in yesterday_apps if a["category"] == cat})
                delta = new_n
                arrow = "↑↑" if delta >= 3 else ("↑" if delta > 0 else ("—" if delta == 0 else "↓"))
                cat_li += (f"<li><b>{g.CAT_ZH.get(cat, cat)}</b>：今日新增 <b style='color:#0c8599'>{new_n}</b> 款 "
                           f"（昨日该分类有 {yest_n} 款，今日 {total} 款 {arrow}）</li>")
            elif yesterday_apps:
                cat_li += (f"<li><b>{g.CAT_ZH.get(cat, cat)}</b>：今日新增 <b style='color:#0c8599'>{new_n}</b> 款 "
                           f"（该分类当前共 {total} 款；昨日基线不可比，同比已隐藏）</li>")
            else:
                cat_li += f"<li><b>{g.CAT_ZH.get(cat, cat)}</b>：今日 {new_n} 款新冒头（当前分类共 {total} 款）</li>"
        opp_items.append(("🔭 今日新增数 Top 分类（动态：今日新增 vs 昨日基线）",
                          "<ul style='font-size:12.5px;color:#343a40'>" + cat_li + "</ul>"))

    opp_block = "".join(
        (f"<div class='card'>{b}</div>" if not t else f"<div class='card'><h4>{t}</h4>{b}</div>")
        for t, b in opp_items) or \
                '<p style="font-size:12.5px;color:#8a8f99">（最全数据中未检测到明显机会信号）</p>'

    # ---- ② 机会成因（Why）已合并进下方赛道研判卡（cards() 内调用 infer_cause）----
    # 原独立「机会归因」区块与研判卡数据/证据完全重复，已删除，避免同页两处相同内容。

    # 赛道研判卡片（数据驱动，作为「研判结论」）
    # 🔴 去重：原「第二步·机会归因」与本区块用同一份 blue/gray 数据、同样的 h4 格式
    #    和同样的证据链接（约 80 个重复链接）。现把成因解释合并进研判卡：
    #    主文案=赛道评级（蓝海/中性/红海），副文案=机会成因（原 infer_cause）。
    def cards(items):
        out = ""
        for c, d in items:
            zh, en = track_desc(d, tiers[c])
            name = g.CAT_ZH.get(c, c)
            cause = infer_cause(c, d)
            out += f"""<div class="card {tiers[c]}"><h4>{ {'blue':'🟢','gray':'🟡','red':'🔴'}[tiers[c]] } {name} <span class="ev">（存量 {d.get('base_n', d['n'])} 款 · {len(d['countries'])} 国 · 排名均值 {d['avg_rank']}）</span></h4>
          <p>{bi(zh, en)}</p><p class="ev"><b>成因：</b>{cause}</p><p class="ev">证据：{ev(d['apps'])}</p></div>"""
        return out or '<p style="font-size:12.5px;color:#8a8f99">（当日未检测到此类赛道）</p>'
    blue_cards = cards(blue)
    gray_cards = cards(gray)
    red_cards  = cards(red)

    # 重点信号（动态生成 —— desc 是基于跨日 diff 的当日描述，en 是英文回退）
    spot_block = ""
    if spots:
        for entry in spots:
            # 兼容 3 元组（老格式）和 4 元组（新格式：title, evid, desc_zh, desc_en）
            if len(entry) == 4:
                title, evid, desc_zh, desc_en = entry
                desc = bi(desc_zh, desc_en)
            else:
                title, evid, desc = entry
            spot_block += f"""<div class="card"><h4>🔦 {title}</h4>
          <p>{desc}</p><p class="ev">证据：{ev(evid)}</p></div>"""
    else:
        spot_block = '<p style="font-size:12.5px;color:#8a8f99">（当日未检测到命名重点信号）</p>'

    # 行动建议（数据驱动）
    # 批次C：改用起量率措辞。旧文案"X 款新晋"里那个数其实是**存量**，
    # 读起来像机会密度，会把大分类说成"值得优先验证"。
    acts = []
    for c, d in blue:
        name = g.CAT_ZH.get(c, c)
        scope = d["cross"] if d["cross"] >= 1 else len(d["countries"])
        rr = d.get("rise_rate")
        rr_txt = (f"起量率 {rr*100:.1f}%（全场前 25%）" if rr is not None
                  else "起量率不可得（基线不可比）")
        acts.append(f"优先验证 <b>{name}</b>：{rr_txt}、覆盖 {scope} 国、最佳排名均值 {d['avg_rank']}，建议做 MVP 试水。")
    for c, d in red:
        name = g.CAT_ZH.get(c, c)
        rr = d.get("rise_rate")
        rr_txt = (f"起量率 {rr*100:.1f}%（全场后 25%）" if rr is not None
                  else "起量率不可得（基线不可比）")
        acts.append(f"暂避 <b>{name}</b> 红海（{rr_txt}，相对其它赛道更难冒头）。")
    if tlabel_zh == "付费榜":
        if gstats["games"] and gstats["total"]:
            gpct = round(gstats["games"] / gstats["total"] * 100)
            acts.append(f"付费榜为增长主引擎（游戏占新晋 {gpct}%）；新 App 多在付费榜突围，是入场机会最集中区间。")
    elif tlabel_zh == "畅销榜":
        acts.append("畅销榜反映真实营收与留存：游戏与少数头部应用长期霸榜，是变现最确定的区间；新晋非游戏若登上畅销榜，往往意味着强订阅/内购模型已被市场验证，值得重点研究其变现结构（订阅/内购/广告）。")
    else:
        acts.append("免费榜 Top100 高度固化，纯免费新 App 突围难；建议以差异化买断/内购价值主张切入，或借榜单末段长尾卡位。")
    if not blue:
        acts.append("当日蓝海候选为空——市场整体偏红海/灰域，建议维持观察、不急于入场。")
    acts_li = "".join(f"<li>{a}</li>" for a in acts)

    meth_zh = "方法说明：采用「最全数据」口径——180 天内上架 或 跟踪窗口内真实新进榜（日环比新进，非扩增国家误判）的 App 全部纳入分析。研判逻辑反转：先由榜单数据发现机会信号（跨市场验证 / 分类聚类 / 当日新进），再依据真实证据推断机会成因。赛道分级由分类密度 / 跨市场验证 / 稀疏信号数据驱动，结论与证据均来自当日实际数据。本研判为研究结论，不构成投资建议。"
    meth_en = "Method: 'full-data' scope — apps released within 180 days OR genuinely newly charted within the tracking window (day-over-day, excluding expansion-only markets). Logic reversed: discover opportunity signals from chart data first (cross-market validation / category clustering / new entries), then infer causes from real evidence. Track tiering is data-driven; verdicts and evidence come from today's actual data. Research conclusion, not investment advice."

    _ncc = len(g.COUNTRY_NAME)
    body = f"""<div class="sub">{bi('数据日期 ' + today + ' · 覆盖 ' + str(_ncc) + ' 国 × 免费/付费/畅销榜 · 以 appID 去重 · 最全数据口径','Data ' + today + ' · ' + str(_ncc) + ' countries × Free/Paid/Top Grossing · de-duplicated by appID · full-data scope')}</div>
{kpi}

{time_axis}

{radar_block}

{one_liner_block}

<div class="sec">
  <h3>📊 {bi('榜单快照','Chart Snapshot')}</h3>
  <table><thead><tr><th>{bi('分类','Category')}</th><th>{bi('存量','Base')}</th><th>{bi('较基线新增','New')}</th><th>{bi('起量率','Rise rate')}</th><th>{bi('跨市场','Cross-mkt')}</th><th>{bi('国家数','Countries')}</th><th>{bi('最佳排名均值','Avg Rank')}</th><th>{bi('研判','Tier')}</th></tr></thead>
  <tbody>{rows}</tbody></table>{rate_note}
</div>

<div class="sec" style="border-left:4px solid #3b5bdb">
  <h3>🔭 {bi('第一步 · 从榜单发现机会','Step 1 · Discover Opportunities from the Chart')}</h3>
  {structure_block}{opp_block}
</div>

{market_block}

{rising_block}

<div class="sec">
  <h3>🟢🔴 {bi('机会成因 + 赛道研判结论（数据驱动）','Why + Track Verdict (data-driven)')}</h3>
  <p style="font-size:12.5px;color:#8a8f99;margin:0 0 10px">{bi('每张卡：先给赛道评级（蓝海/灰域/红海），再给成因解释（为什么会出现这类机会），最后是可核查的证据 App','Each card: track tier first, then the cause, then verifiable evidence apps')}</p>
  <p style="font-size:13px;font-weight:600;color:#0c8599">{bi('🟢 蓝海候选（可进入）','🟢 Blue-ocean candidates (entry-worthy)')}</p>
  {blue_cards}
  <p style="font-size:13px;font-weight:600;color:#e67700;margin-top:10px">{bi('🟡 灰域（取决于资源）','🟡 Gray zone (resource-dependent)')}</p>
  {gray_cards}
  <p style="font-size:13px;font-weight:600;color:#c92a2a;margin-top:10px">{bi('🔴 红海（慎入/不入）','🔴 Red ocean (avoid)')}</p>
  {red_cards}
</div>

<div class="sec">
  <h3>🔦 {bi('重点信号','Spotlight Signals')}</h3>
  {spot_block}
</div>

<div class="sec">
  <h3>🎯 {bi('行动建议','Action Plan')}</h3>
  <ul style="font-size:13px;color:#343a40">{acts_li}</ul>
</div>

<div class="note-box">{bi_block(meth_zh, meth_en)}</div>
<div class="foot">多市场榜单趋势研判 · 由 appstore-tracker 每日自动生成（机会优先 · 数据驱动）</div>

<div class="yanpub-icp" style="text-align:center;padding:12px 0 22px;font-size:12px;color:#8a8f99;line-height:1.6"><a href="https://beian.miit.gov.cn/" target="_blank" rel="noopener noreferrer" style="color:inherit;text-decoration:none">京ICP备2026057469号</a></div>"""
    return body, len(blue)

def _available_dates():
    """扫描磁盘上真实存在的报告日期，降序返回。

    判据用 analysis_fragments_<date>.json —— 它是报告内容本体，
    只有它存在页面才有东西可显示。只认 analysis_*.html 会漏判：
    壳页存在但 fragments 缺失时打开是空白页，不该出现在可选列表里。
    """
    ds = set()
    try:
        for f in os.listdir(BASE):
            if not (f.startswith("analysis_fragments_") and f.endswith(".json")):
                continue
            d = f[len("analysis_fragments_"):-len(".json")]
            if len(d) == 10 and d[4] == "-" and d[7] == "-":
                ds.add(d)
    except Exception:
        return []
    return sorted(ds, reverse=True)


def date_nav_html(cur_date, dates=None):
    """报告页顶部日期导航：上一日 / 下一日 + 按月份分组的下拉框。

    加这个的原因：analysis.html 原来只有「最新一天」，进页面后没有任何入口
    能回到历史日期（raw.html 早就有下拉框，报告页却一直没有）。
    用户在首页还能看到历史表，但一旦点进报告就"卡"在最新那天。

    相邻日按**可用日期列表**取，不是自然日加减 —— 缺数据的日子（如 10-05）
    不该被当成可跳转目标。
    """
    dates = dates or _available_dates()
    if not dates:
        return ""
    cur = cur_date if cur_date in dates else dates[0]
    idx = dates.index(cur)
    # dates 是降序，所以 idx-1 = 更新的一天，idx+1 = 更旧的一天
    newer = dates[idx - 1] if idx > 0 else None
    older = dates[idx + 1] if idx + 1 < len(dates) else None

    def _btn(target, label_zh, label_en, disabled=False):
        if disabled or not target:
            return (f'<span class="navbtn off" aria-disabled="true">'
                    f'<span class="zh">{label_zh}</span><span class="en">{label_en}</span></span>')
        return (f'<a class="navbtn" href="analysis_{target}.html">'
                f'<span class="zh">{label_zh}</span><span class="en">{label_en}</span></a>')

    # 按月份分组，让 60+ 天的长列表不至于一坨
    groups, order = {}, []
    for d in dates:
        m = d[:7]
        if m not in groups:
            groups[m] = []
            order.append(m)
        groups[m].append(d)
    opts = []
    for m in order:
        opts.append(f'<optgroup label="{m}">')
        for d in groups[m]:
            sel = " selected" if d == cur else ""
            tag = " · 最新" if d == dates[0] else ""
            opts.append(f'<option value="analysis_{d}.html"{sel}>{d}{tag}</option>')
        opts.append("</optgroup>")

    return f"""<div class="datenav" role="navigation" aria-label="按日期查看报告">
  {_btn(older, "← 更早", "← Older")}
  <select class="datesel" onchange="if(this.value)location.href=this.value" aria-label="选择日期">
    {''.join(opts)}
  </select>
  {_btn(newer, "更新 →", "Newer →")}
  <span class="datenav-meta"><span class="zh">当前：{cur}（共 {len(dates)} 天）</span><span class="en">Viewing {cur} ({len(dates)} days)</span></span>
</div>"""


def render_page(frag_url, cur_date=None):
    """主框架 + tabs；3 段研判通过 fetch 从外部 JSON 加载，避免大 inline JS 触发 CF 挑战。"""
    n = len(g.COUNTRY_NAME)
    sub_zh = f"覆盖 {n} 国 × 免费榜/付费榜/畅销榜 · 以 appID 去重 · 最全数据口径（新上架 / 新进榜）"
    sub_en = f"Coverage {n} countries × Free/Paid/Top Grossing · de-duplicated by appID · full-data scope (new releases / new entries)"
    NAV = date_nav_html(cur_date)
    html = f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>App Store 多市场 · 趋势信号与蓝海候选研判</title>
<style>{CSS}
.tabs {{ display:inline-flex; gap:0; margin:6px 0 14px; border:1px solid #c5d0f5; border-radius:10px; overflow:hidden; }}
.tabs button {{ flex:0 0 auto; background:#fff; color:#3b5bdb; border:0; padding:9px 22px; font-size:14px; font-weight:700; cursor:pointer; }}
.tabs button.active {{ background:#3b5bdb; color:#fff; }}
.loading {{ padding:60px 0; text-align:center; color:#8a8f99; font-size:13px; }}
.datenav {{ display:flex; align-items:center; gap:10px; flex-wrap:wrap; margin:0 0 16px; padding:10px 14px; background:#f3f6ff; border:1px solid #dde4f7; border-radius:10px; }}
.datenav .navbtn {{ display:inline-flex; align-items:center; padding:6px 14px; background:#fff; color:#3b5bdb; border:1px solid #c5d0f5; border-radius:8px; font-size:13px; font-weight:600; text-decoration:none; white-space:nowrap; }}
.datenav .navbtn:hover {{ background:#3b5bdb; color:#fff; border-color:#3b5bdb; }}
.datenav .navbtn.off {{ color:#b6bcc9; background:#f7f8fa; border-color:#e6e9ef; cursor:not-allowed; }}
.datenav .datesel {{ padding:6px 10px; font-size:13px; font-weight:600; color:#1f2329; background:#fff; border:1px solid #c5d0f5; border-radius:8px; cursor:pointer; max-width:210px; }}
.datenav .datenav-meta {{ font-size:11.5px; color:#7b8494; margin-left:auto; }}
/*opening-a11y*/table{{border-collapse:collapse;width:100%;table-layout:fixed;font-size:13px}}td,th{{padding:6px 8px;text-align:left;word-break:break-word;overflow-wrap:anywhere}}a:focus-visible,button:focus-visible,[tabindex]:focus-visible{{outline:2px solid #3b5bdb;outline-offset:2px;border-radius:6px}}@media (prefers-reduced-motion: reduce){{*,*::before,*::after{{animation-duration:.01ms!important;transition-duration:.01ms!important}}}}</style></head><body><div class="wrap">
<button class="toggle" onclick="var b=document.body;var on=b.classList.toggle('lang-en');this.textContent=on?'简体中文':'English';">English</button>
<h1>App Store 多市场 · 趋势信号与蓝海候选研判</h1>
<div class="sub">{bi(sub_zh, sub_en)}</div>
{NAV}
<div class="tabs" role="tablist" aria-label="榜单类型筛选">
  <button id="tab-free" class="active" onclick="setChart('free')">{bi('免费榜','Free')}</button>
  <button id="tab-paid" onclick="setChart('paid')">{bi('付费榜','Paid')}</button>
  <button id="tab-grossing" onclick="setChart('grossing')">{bi('畅销榜','Top Grossing')}</button>
</div>
<div id="gff-host"></div>
<div id="analysis-body"><div class="loading">{bi('研判加载中…','Loading analysis…')}</div></div>
<div class="foot">多市场榜单趋势研判 · 由 appstore-tracker 每日自动生成（机会优先 · 数据驱动）</div>
<script>
const FRAG_URL = {json.dumps(frag_url)};
let FRAG = null;
async function ensureFrag(){{
  if (FRAG) return FRAG;
  const r = await fetch(FRAG_URL, {{cache: 'no-store'}});
  if (!r.ok) throw new Error('HTTP ' + r.status);
  FRAG = await r.json();
  return FRAG;
}}
async function setChart(t){{
  try {{
    const f = await ensureFrag();
    document.getElementById('analysis-body').innerHTML = f[t];
  }} catch(e) {{
    document.getElementById('analysis-body').innerHTML =
      '<div class="loading">⚠ 加载失败：' + (e.message || e) + '。请<a href="' + FRAG_URL + '">点此查看原始数据</a></div>';
  }}
  document.getElementById('tab-free').classList.toggle('active', t==='free');
  document.getElementById('tab-paid').classList.toggle('active', t==='paid');
  document.getElementById('tab-grossing').classList.toggle('active', t==='grossing');
}}
setChart('free');
</script>
<!-- 🔴 11-22：全站二级分类筛选器（单一来源模块，各页共用） -->
<link rel="stylesheet" href="genre_filter.css?v={ASSET_VER}">
<script src="genre_filter.js?v={ASSET_VER}"></script>
<script src="app_hover.js?v={ASSET_VER}"></script>
</div></body></html>"""
    return html

def main(target_date=None, meta=None):
    """生成 target_date（默认今天）的 analysis 研判页。

    target_date 给定时走**与当日完全相同的构建路径**（load_segments / build / body_html
    全部按该日截断），保证历史日报与当日日报口径一致、可横向比较。

    meta 可由调用方预先预热后传入（批量回填时一次性补全 lookup 缓存，避免逐日重复联网）。
    """
    target_date = target_date or datetime.date.today().strftime("%Y-%m-%d")
    is_today = (target_date == datetime.date.today().strftime("%Y-%m-%d"))
    # 🔴 2026-11-22：单日路径也必须过内存闸门。
    # 旧实现只在 --all 回填路径（1865/1903/1911）调 _mem_guard()，而 **cron 每日 09:00
    # 走的是单日路径 main(date) —— 完全没有保护**。第二次整机停摆就是这么来的：
    # 09:22 cron.log 最后一行停在 generate_analysis.py，连「✅ 成功」都没打印出来。
    _mem_guard(f"单日生成开始前（{target_date}）")
    if meta is None:
        # 2026-11-02：传 id_countries，让补抓按该 App 真实上架市场走
        meta = g.load_meta(*g.collect_ids(target_date, with_countries=True))
    # 🔴 2026-11-22：三榜共享同一份 groups —— 旧代码对 free/paid/grossing 各调一次
    # build()，每次都重新全量扫 5441 份快照（内存乘数 3，这是打挂整机的直接原因）。
    # 现在只扫一次，且走 slim_segments（每段只留首/次末/末 3 份，内存与历史长度无关）。
    _groups = g.slim_segments(target_date)
    print(f"[build] slim_segments: {len(_groups)} 段 / "
          f"{sum(len(v) for v in _groups.values())} 份快照（共享给三榜）")
    gf = g.build("free", meta, target_date=target_date, groups=_groups)
    gp = g.build("paid", meta, target_date=target_date, groups=_groups)
    gg = g.build("grossing", meta, target_date=target_date, groups=_groups)
    _mem_guard(f"三榜聚合完成（{target_date}）")
    # 拿昨日聚合（用于 spotlight 跨日对比 + §1 §2 日变化 + 顶部一句话）
    today_d = datetime.date.fromisoformat(target_date)
    yesterday_d = (today_d - datetime.timedelta(days=1)).isoformat()
    try:
        yest_apps_all = _load_apps_for_date(yesterday_d)
        print(f"[yesterday] {yesterday_d}: {len(yest_apps_all)} apps loaded")
    except Exception as e:
        print(f"[warn] load yesterday failed: {e}")
        yest_apps_all = []

    def _by_chart(apps, t):
        return [a for a in apps if t in a.get("charts", [])]
    yest_free = _by_chart(yest_apps_all, "free")
    yest_paid = _by_chart(yest_apps_all, "paid")
    yest_grossing = _by_chart(yest_apps_all, "grossing")

    # 批次B：把昨日 app_id 集合作为基线传给 aggregate()，让每个分类能算出
    # 「起量率 = 相对基线新增数 ÷ 存量」。基线不可信时 aggregate 内部会自行置 None。
    yest_free_ids = {a["app_id"] for a in yest_free}
    yest_paid_ids = {a["app_id"] for a in yest_paid}
    yest_gross_ids = {a["app_id"] for a in yest_grossing}

    # 批次C：结构对比的基线是「前一日同口径聚合」，需要再往前取一天。
    # ⚠️ 必须走 _load_apps_for_date(scope="full") 与今日同口径，否则基线膨胀，
    # structure_shift 会把窗口长度差异误报成赛道变化。
    try:
        prev_day_d = (datetime.date.fromisoformat(target_date)
                      - datetime.timedelta(days=2)).isoformat()
        prev_apps_all = _load_apps_for_date(prev_day_d)
        base_cat_f = aggregate(_by_chart(prev_apps_all, "free"),
                               {a["app_id"] for a in _by_chart(prev_apps_all, "free")})
        base_cat_p = aggregate(_by_chart(prev_apps_all, "paid"),
                               {a["app_id"] for a in _by_chart(prev_apps_all, "paid")})
        base_cat_g = aggregate(_by_chart(prev_apps_all, "grossing"),
                               {a["app_id"] for a in _by_chart(prev_apps_all, "grossing")})
        print(f"[prev] {prev_day_d}: {len(prev_apps_all)} apps loaded (结构基线)")
    except Exception as e:
        print(f"[warn] load prev-day failed, structure_shift disabled: {e}")
        base_cat_f = base_cat_p = base_cat_g = None

    # ---- 初期机会（Rising Stars）—— 全局算一次，三榜共用 ----
    # 与 market_profile 同理：这是「全量榜」口径的结论（不限 free/paid/grossing），
    # 若在 body_html 内部按各榜分别渲染，同一份候选会重复出现 3 次，
    # 读者会误以为三个榜各有一套不同的初期机会。
    rising_candidates = []
    try:
        raw_apps, real_rdate, _ = rawmod.build_apps(target_date)
        # 🔴 批次F P0 修复：显式传 today_date。旧代码 build_apps(None) 取的是
        # 「最新日」，而 _build_rising_stars 默认扫 CACHE 第一个键猜今天 ——
        # 33 天回填时 CACHE 躺着几十个日期，两者都让**每一天的日报显示同一份数据**。
        rising_candidates = _srv._build_rising_stars(
            raw_apps, limit=15, today_date=real_rdate or target_date)
    except Exception as e:
        print(f"[warn] rising stars failed for {target_date}: {e}")
        rising_candidates = []

    # ---- 批次E：市场二维画像（全局算一次，三榜共用）----
    # 市场是全局属性：同一个国家在 free/paid/grossing 三个榜里的"进入难度"
    # 应该只给一个结论。若在 body_html 内部按各榜子集各算一次，会出现
    # "免费榜里好进、畅销榜里难进"的自相矛盾输出，且三个数字都不可信。
    market_profile = None
    try:
        import market_profile as _mp
        # 🔴 不要在这里写 `import api_server as _srv`。
        # 这行会把 _srv 变成 main() 的**局部变量**（Python 作用域规则：
        # 函数内任一处 import 同名变量，整个函数都看不到模块级的那个），
        # 于是上面 1316 行的 _srv._build_rising_stars 报
        # "cannot access local variable '_srv' where it is not associated with a value"，
        # 被 except 吞掉只打一行 warn —— **初期机会块静默变成空列表**，
        # 33 天回填会全部生成"没有初期机会"的日报，且不报错。
        # 模块顶部（第 27 行）已经 import 过了，这里直接用即可。
        today_apps_all = _load_apps_for_date(target_date)
        # 排名 delta：走 api_server 的信号计算，拿到的是**原始 delta**（负数=上升），
        # 统一过 rank_rise() 归一。绝不在这里自己再取反一次。
        rise_map = {}
        _ok = True
        for _lb in (7, 3, 5, 6, 4, 2, 1):
            try:
                _lb_d = (datetime.date.fromisoformat(target_date)
                         - datetime.timedelta(days=_lb)).isoformat()
                _sig = _srv._compute_rising_signals(target_date, _lb_d)
                if _sig[4]:          # baseline_ok
                    rise_map = {aid: _srv.rank_rise(d) for aid, d in _sig[3].items()}
                    break
            except Exception:
                continue
        else:
            _ok = False

        market_profile = _mp.compute_market_profile(
            today_apps_all, yest_apps_all,
            baseline_ok=bool(yest_apps_all) and _ok,
            rank_rise=lambda aid, br: rise_map.get(aid),
            median_thresholds=True)
        print("[market] %d 个市场画像（基线可信=%s）"
              % (len(market_profile), bool(yest_apps_all) and _ok))
    except Exception as e:
        print(f"[warn] market profile failed: {e}")
        market_profile = None

    cat_f = aggregate(gf[1], yest_free_ids); tiers_f = classify(cat_f)
    cross_f = [a for a in gf[1] if len(a["countries"]) >= 2]
    spots_f = spotlight(gf[1], yest_free)
    body_f, blue_f = body_html(gf[0], gf[1], cat_f, tiers_f, cross_f, spots_f, "免费榜", "Free",
                                yesterday_apps=yest_free, target_date=target_date,
                                base_cat=base_cat_f, market_profile=market_profile, rising_candidates=rising_candidates)
    cat_p = aggregate(gp[1], yest_paid_ids); tiers_p = classify(cat_p)
    cross_p = [a for a in gp[1] if len(a["countries"]) >= 2]
    spots_p = spotlight(gp[1], yest_paid)
    body_p, blue_p = body_html(gp[0], gp[1], cat_p, tiers_p, cross_p, spots_p, "付费榜", "Paid",
                                yesterday_apps=yest_paid, target_date=target_date,
                                base_cat=base_cat_p, market_profile=market_profile, rising_candidates=rising_candidates)
    cat_g = aggregate(gg[1], yest_gross_ids); tiers_g = classify(cat_g)
    cross_g = [a for a in gg[1] if len(a["countries"]) >= 2]
    spots_g = spotlight(gg[1], yest_grossing)
    body_g, blue_g = body_html(gg[0], gg[1], cat_g, tiers_g, cross_g, spots_g, "畅销榜", "Top Grossing",
                                yesterday_apps=yest_grossing, target_date=target_date,
                                base_cat=base_cat_g, market_profile=market_profile, rising_candidates=rising_candidates)
    today = target_date
    # 1. 写外部 FRAG JSON
    frag_path = os.path.join(BASE, "analysis_fragments_" + today + ".json")
    frag_data = {"free": body_f, "paid": body_p, "grossing": body_g}
    open(frag_path, "w", encoding="utf-8").write(json.dumps(frag_data, ensure_ascii=False))
    # 2. 主 HTML + 当日归档
    # 【重要】历史回填只写 analysis_<date>.html，**绝不覆盖常驻的 analysis.html**：
    # 后者指向「当天」的 fragments，被历史内容覆盖会让线上入口跳到旧日期。
    frag_url = "analysis_fragments_" + today + ".json"
    html = render_page(frag_url, cur_date=today)
    if is_today:
        open(ANALYSIS, "w", encoding="utf-8").write(html)
    open(os.path.join(BASE, "analysis_" + today + ".html"), "w", encoding="utf-8").write(html)
    # 3. 概要 JSON
    def _asumm(gstats, blue):
        return {"total": gstats["total"], "games": gstats["games"],
                "non_game": gstats["non"], "blue_candidates": blue}
    summary = {"date": today,
               "free": _asumm(gf[0], blue_f),
               "paid": _asumm(gp[0], blue_p),
               "grossing": _asumm(gg[0], blue_g)}
    open(os.path.join(BASE, "analysis_summary_" + today + ".json"), "w", encoding="utf-8").write(
        json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"analysis generated: {os.path.join(BASE, 'analysis_' + today + '.html')} (常驻 analysis.html {'已更新' if is_today else '保持不变'})  fragments: {frag_path}  size: {os.path.getsize(frag_path)/1024:.1f} KB  (free blue={blue_f}, paid blue={blue_p}, grossing blue={blue_g}; total free={gf[0]['total']}, paid={gp[0]['total']}, grossing={gg[0]['total']})")


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description="生成 analysis 研判页（支持历史回填）")
    ap.add_argument("--date", help="目标日期 YYYY-MM-DD；不给则跑今天")
    ap.add_argument("--all", action="store_true",
                    help="回填全部有快照的日期（一次性预热 lookup 缓存后逐日生成）")
    # 批次K：--all 会一次性预热全时期 app_id 并集（数千 id）再逐日重算，
    # 单进程无节流。2 核小机器实测会把 sshd/nginx 完全打挂
    # （ping 通、端口开，但 banner exchange 超时、HTTP 530）。
    # --throttle 在每日之间让出 CPU，并整体降优先级，避免再次压垮机器。
    # 🔴 2026-11-02 再加固：原来 --throttle 默认 0.0，也就是「什么都不加跑 --all」
    # 就是那条把 2 核机打挂 10 小时的命令。默认值本身就是陷阱，改掉：
    #   不给 --throttle  → 自动 5 秒/天 + nice 15（安全默认）
    #   显式 --throttle 0 → 才算真的关限流（需要自己写明，不能靠遗忘触发）
    ap.add_argument("--throttle", type=float, default=None,
                    help="每日之间的休眠秒数。不给则 --all 时默认 5；显式给 0 才关闭限流")
    ap.add_argument("--nice", type=int, default=None,
                    help="以该 nice 值运行。不给则 --all 时默认 15")
    ap.add_argument("--dry-run", action="store_true",
                    help="配合 --all：只统计日期数/并集大小与预估耗时，不生成任何页面")
    return ap.parse_args(argv)


# 安全默认值 —— 只有 --all（回填）才用得上，日常单日生成完全不受影响。
BACKFILL_DEFAULT_THROTTLE = 5.0
BACKFILL_DEFAULT_NICE = 15
# 预热 lookup 时分批，避免一次把近万个 id 塞进内存 + 同时打满网络
BACKFILL_WARM_CHUNK = 600
# 低于这个可用内存就中止回填（MB）。生产机总内存 1963MB，正常空闲约 1100MB；
# 留 350MB 是给 sshd/nginx/cloudflared 的生存空间，低于它已经离僵死不远。
BACKFILL_MEM_FLOOR_MB = 350


def _mem_available_mb():
    """读 /proc/meminfo 的 MemAvailable（MB）。取不到返回 None（不阻塞运行）。"""
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) // 1024
    except Exception:
        pass
    return None


def _mem_guard(where):
    """回填过程中的内存闸门：跌破地板值就抛异常中止，而不是把机器拖死。

    这条存在的唯一原因：2026-10-04 打挂那次，RSS 从 554MB 一路涨到 679MB、
    可用内存只剩 103MB，进程本身毫无察觉继续跑，直到 sshd 拿不到时间片。
    **进程自己必须知道「我已经快把机器压死了」。**
    """
    mb = _mem_available_mb()
    if mb is None:
        return
    if mb < BACKFILL_MEM_FLOOR_MB:
        raise RuntimeError(
            f"可用内存仅 {mb}MB（地板 {BACKFILL_MEM_FLOOR_MB}MB），在 {where} 处中止回填。\n"
            f"      建议：① 只补特定日期用 --date；② 只改页面样式用 rerender_shells.py（不重算数据）")
    print(f"[mem] {where}: 可用 {mb}MB")


def _snapshot_dates():
    """扫描 data/ 下所有快照的文件名日期，返回升序的 'YYYY-MM-DD' 列表。"""
    ds = set()
    for f in os.listdir(rawmod.DATA):
        if not (f.startswith("snapshot_") and f.endswith(".json")):
            continue
        fd = g._snap_name_date(f)
        if not fd:
            continue
        try:
            ds.add(datetime.date(int(fd[:4]), int(fd[4:6]), int(fd[6:8])).isoformat())
        except Exception:
            continue
    return sorted(ds)


if __name__ == "__main__":
    # 🔴 2026-11-22：进程内内存护栏（详见 mem_guard.py 顶部说明）。
    #    装在最前面 —— 第二次停摆的教训：外挂看门狗在整机僵死时可能不被调度，
    #    只有让危险进程自己先死才靠得住。
    import mem_guard
    mem_guard.install(limit_mb=1200)
    args = parse_args()
    if args.all:
        # 安全默认：不给参数也必须是「限流 + 低优先级」的那条命令。
        # 原来默认 0 / None，等于教人踩 2026-10-04 那个坑。
        if args.throttle is None:
            args.throttle = BACKFILL_DEFAULT_THROTTLE
        if args.nice is None:
            args.nice = BACKFILL_DEFAULT_NICE
    if args.all and args.nice is not None and args.nice > 0:
        # 降优先级必须在做任何重活之前生效，否则前几分钟仍会满速抢占。
        try:
            os.nice(args.nice)
            print(f"[backfill] 已降优先级 nice={os.nice(0)}")
        except Exception as e:
            print(f"[warn] 设置 nice 失败（继续）: {e}")
    if args.all:
        dates = _snapshot_dates()
        print(f"[backfill] 共 {len(dates)} 个日期：{dates[0]} → {dates[-1]}")
        print(f"[backfill] 限流：每日间隔 {args.throttle}s（显式传 --throttle 0 才关闭），"
              f"额外耗时 ≈ {int(args.throttle * len(dates))}s")
        _mem_guard("回填开始前")
        # dry-run 必须在**任何重活之前**退出。求并集要单遍读 4094 份快照，
        # 在 2 核机上实测 5 分钟以上（I/O 瓶颈）—— 一个"只看计划"的开关
        # 不该花掉五分钟。所以这里先退，并集留到真正回填时再算。
        if args.dry_run:
            n_snap = 0
            try:
                n_snap = len([f for f in os.listdir(rawmod.DATA)
                              if f.startswith("snapshot_") and f.endswith(".json")])
            except Exception:
                pass
            print(f"[backfill][dry-run] {len(dates)} 个日期 / {n_snap} 份快照待处理。")
            print(f"[backfill][dry-run] 实际回填流程：单遍求并集（实测 67 天 4094 份快照 "
                  f"4.9s / 39MB） → 分批预热 lookup → 逐日生成"
                  f"（每日间隔 {args.throttle}s，额外耗时 ≈ {int(args.throttle * len(dates))}s）")
            print("[backfill][dry-run] 内存闸门：可用内存低于 "
                  f"{BACKFILL_MEM_FLOOR_MB}MB 会立即中止。")
            print("[backfill][dry-run] ⚠ 只是要改页面样式/导航/链接，请改用：python3 rerender_shells.py")
            sys.exit(0)
        # 一次性预热 lookup 缓存（全时期 app_id 并集），避免逐日反复联网补抓。
        # 2026-11-02：原来对每个日期各调一次 collect_ids()，而 collect_ids 内部走
        # load_segments()，会把「该日之前的全部历史快照」读进内存 → 67 天要扫 67 遍
        # 全量文件（O(N²)），实测 312MB RSS / 2 分半还只跑到第 30 天。
        # 改用 collect_ids_range()：只扫一遍，收范围内的全部 app_id。
        union_ids, union_cc = g.collect_ids_range(dates, with_countries=True)
        print(f"[backfill] app_id 并集 {len(union_ids)} 个（单遍扫描）")
        # 分批预热：一次塞近万个 id 会让 load_meta 的网络子请求和内存同时冲顶。
        # 分批后每批之间既让出网络，也能插内存闸门。
        meta = {}
        ids_list = sorted(union_ids)
        total = len(ids_list)
        for s in range(0, total, BACKFILL_WARM_CHUNK):
            chunk = set(ids_list[s:s + BACKFILL_WARM_CHUNK])
            # 传国家映射：区域性 App 只在单一市场上架，不给国家就抓不到
            chunk_cc = {k: v for k, v in union_cc.items() if k in chunk}
            meta.update(g.load_meta(chunk, chunk_cc))
            print(f"[backfill] 预热 {min(s + BACKFILL_WARM_CHUNK, total)}/{total} "
                  f"（缓存 {len(meta)} 条）")
            _mem_guard(f"预热第 {s // BACKFILL_WARM_CHUNK + 1} 批后")
            if args.throttle > 0:
                time.sleep(args.throttle)
        print(f"[backfill] lookup 缓存就绪 {len(meta)} 条")
        today_str = datetime.date.today().strftime("%Y-%m-%d")
        ok = 0
        for i, d in enumerate(dates, 1):
            try:
                _mem_guard(f"第 {i}/{len(dates)} 天（{d}）生成前")
                print(f"\n===== [{i}/{len(dates)}] {d} =====")
                main(d, meta=meta)
                ok += 1
            except RuntimeError as e:
                # 内存闸门触发：继续跑只会把 sshd 也拖死，必须立刻停。
                print(f"\n[abort] {e}")
                print(f"[abort] 已安全中止：完成 {ok}/{len(dates)} 天，可稍后用 --date {d} 单独补。")
                sys.exit(2)
            except Exception as e:
                import traceback
                print(f"[error] {d} 生成失败: {e}")
                traceback.print_exc()
            # 关键：每日之间必须让出 CPU，否则 sshd 拿不到时间片会失去响应
            if args.throttle > 0 and i < len(dates):
                time.sleep(args.throttle)
        print(f"\n[backfill] 完成：{ok}/{len(dates)} 天成功（analysis.html 常驻入口只由 {today_str} 负责）")
    else:
        # 🔴 2026-11-22：单日路径也接内存闸门。闸门触发时必须**优雅退出（exit 2）**，
        # 而不是抛 traceback —— 后者会让 cron.log 看起来像「脚本崩了」而不是「主动避险」。
        try:
            main(args.date)
        except RuntimeError as e:
            print(f"\n[abort] {e}")
            print("[abort] 已安全中止（未生成半成品）。请用 --date 单独重跑，或先降低内存占用。")
            sys.exit(2)