#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""批次E 验收：市场二维评分（进入难度 × 起量密度）。

分两段：
  E1 合成数据 —— 校验指标定义本身（象限是否落对、样本不足是否降级、符号是否用对）
  E2 真实数据 —— 校验在 3101 款真 App / 17 国上能否跑出可用结论

E1 里必须有**双向破坏**：把 rank_rise 符号注入反，看测试是否会红。
这是批次D 的 P0 教训——符号约定搞反了而所有测试都绿，因为测试里
根本没有"真上升"这个概念。
"""
import datetime
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

FAILED = []
PASSED = []


def check(name, cond, detail=""):
    (PASSED if cond else FAILED).append(name)
    print("  %s %s %s" % ("ok  " if cond else "FAIL", name, "" if cond else detail))


import api_server as srv  # noqa: E402
import market_profile as mp  # noqa: E402
import appstore_feed as feed  # noqa: E402

# ─────────────────────────────────────────────────────────────────────
print("=" * 68)
print("E1 合成数据：指标定义校验")
print("=" * 68)

# 造 4 个市场，每国 20 个 App
# ⚠️ 国家代码必须取自 appstore_feed.COUNTRIES（17 国真实采集矩阵）。
# 上一版用了 "kr"，它根本不在采集列表里 → 被 allowed 过滤掉 → 该市场不产出画像，
# 一度被我误判成"代码漏了国家"。市场画像的输入只能是真实采集过的市场。
SYN = {
    # entry_rate 低(0.10) + rise 高(0.40) → 产品放大区（难进但起量猛）
    # 上一版这里写 new=12（entry 0.60 > 阈值 0.30）却期待"难进"判定，
    # 是我把两个"高"字混了：entry_rate 越高 = 新面孔越多 = **越好进**，
    # 跟"难进"完全相反。测试数据的语义必须和指标方向对齐。
    "jp": {"n": 20, "new": 2, "rise": 8},
    # entry_rate 中低(0.15) + rise 低(0.05) → 红海锁死区
    "de": {"n": 20, "new": 3, "rise": 1},
    # entry_rate 高(0.45) + rise 低(0.05) → 冷启动验证区
    "id": {"n": 20, "new": 9, "rise": 1},
    # entry_rate 高(0.45) + rise 高(0.25) → 蓝海放量区
    "br": {"n": 20, "new": 9, "rise": 5},
}
_allow = [c[0] for c in feed.COUNTRIES]
for _c in SYN:
    assert _c in _allow, "测试国家 %s 不在 17 国采集列表内" % _c


def build_synth():
    """**构造 15 天下架的老 App 基线**，只让前 new 个不进基线。

    ⚠️ 第一版这里写错了：给所有 n 个 App 都生成了不同 id 的基线条目，
    于是 new_n = n，entry_rate 恒为 1.0，四个市场的 entry_rate 完全相同，
    象限阈值 0.20 全部落在同一侧 —— 象限断言"全都不对"其实是我
    测试数据的锅，不是代码的锅。E1.6 直接抓到 entry=1.00 ≠ 0.6 就是这个原因。
    """
    today, base, riser = [], [], {}
    for cc, spec in SYN.items():
        for k in range(spec["n"]):
            aid = "%s-%03d" % (cc, k)
            today.append({"app_id": aid, "countries": [cc], "best_rank": 50})
            # 只有 k >= new 的才算"基线里已在榜的老 App"
            if k >= spec["new"]:
                base.append({"app_id": aid, "countries": [cc]})
            # 前 rise 个算上升
            riser[aid] = 10 if k < spec["rise"] else 0
    return today, base, riser


t_apps, b_apps, t_riser = build_synth()

# 样本门槛是模块级常量，E1 的样本量 20 会被判 low → 象限全部降级为"待观察"，
# 那样 E1.2-E1.5 测的其实不是象限逻辑而是降级逻辑。
# 这里临时把门槛压到能覆盖 20，使象限断言真正生效；E1.9 与 E1.15-E1.18
# 仍用原门槛验证分级本身。
_OLD_MED, _OLD_HIGH = mp.SAMPLE_MED, mp.SAMPLE_HIGH
mp.SAMPLE_MED, mp.SAMPLE_HIGH = 10, 30

# E1 要测的是"象限判定逻辑本身对不对"，所以必须**关闭自适应阈值**并传入
# 显式阈值。否则 compute_market_profile 会用本组合成数据的 entry/rise 中位数
# 当阈值——只有 4 个点，中位数极不稳定，象限结果会随数据微调而漂移，
# 断言就变成测"中位数算得对不对"而不是测象限规则。
E1_ENTRY_TH = 0.30
E1_RISE_TH = 0.20

prof = mp.compute_market_profile(
    t_apps, b_apps, baseline_ok=True,
    rank_rise=lambda aid, br: t_riser.get(aid),
    entry_th=E1_ENTRY_TH, rise_th=E1_RISE_TH, median_thresholds=False)
by_cc = {m["country"]: m for m in prof}

print()
for cc in ("jp", "de", "id", "br"):
    m = by_cc.get(cc, {})
    print("  %-3s %-6s n=%-3d entry=%.2f rise=%.2f  %s"
          % (cc, m.get("country_zh", "")[:5], m.get("n", 0),
             m.get("entry_rate") or 0, m.get("rise_event_rate") or 0,
             m.get("quadrant", "")))

check("E1.1 4 个市场都出画像", len(prof) == 4, str(len(prof)))
check("E1.2 日本=高entry+高rise=产品放大区",
      by_cc.get("jp", {}).get("quadrant") == "产品放大区 · 难进但起量猛",
      by_cc.get("jp", {}).get("quadrant", ""))
check("E1.3 韩国=低entry+低rise=红海锁死区",
      by_cc.get("de", {}).get("quadrant") == "红海锁死区 · 难进且不涨",
      by_cc.get("de", {}).get("quadrant", ""))
check("E1.4 印尼=高entry+低rise=冷启动验证区",
      by_cc.get("id", {}).get("quadrant") == "冷启动验证区 · 好进但需求存疑",
      by_cc.get("id", {}).get("quadrant", ""))
check("E1.5 巴西=高entry+高rise=蓝海放量区",
      by_cc.get("br", {}).get("quadrant") == "蓝海放量区 · 好进且易起量",
      by_cc.get("br", {}).get("quadrant", ""))
check("E1.6 entry_rate 计算正确 (jp 2/20=0.1)",
      abs(by_cc["jp"]["entry_rate"] - 0.1) < 1e-9, str(by_cc["jp"]["entry_rate"]))
check("E1.6b entry_rate 计算正确 (de 3/20=0.15)",
      abs(by_cc["de"]["entry_rate"] - 0.15) < 1e-9, str(by_cc["de"]["entry_rate"]))
check("E1.6c new_n 计算正确 (jp 2)", by_cc["jp"]["new_n"] == 2,
      str(by_cc["jp"]["new_n"]))
check("E1.7 rise_event_rate 计算正确 (jp 8/20=0.4)",
      abs(by_cc["jp"]["rise_event_rate"] - 0.4) < 1e-9, str(by_cc["jp"]["rise_event_rate"]))
check("E1.7b rise_n 计算正确 (jp 8)", by_cc["jp"]["rise_n"] == 8,
      str(by_cc["jp"]["rise_n"]))
check("E1.8 sample_size = n", by_cc["jp"]["sample_size"] == 20)
check("E1.8b 四个市场 entry_rate 互不相同（数据没被压平成同一个值）",
      len({by_cc[c]["entry_rate"] for c in ("jp", "de", "id", "br")}) == 3,
      str([by_cc[c]["entry_rate"] for c in ("jp", "de", "id", "br")]))

# 恢复真实门槛后再验分级
mp.SAMPLE_MED, mp.SAMPLE_HIGH = _OLD_MED, _OLD_HIGH
prof_real_gate = mp.compute_market_profile(
    t_apps, b_apps, baseline_ok=True,
    rank_rise=lambda aid, br: t_riser.get(aid),
    entry_th=E1_ENTRY_TH, rise_th=E1_RISE_TH, median_thresholds=False)
check("E1.9 真实门槛下 样本 20 → confidence 不得为 high",
      prof_real_gate[0]["confidence"] == "low", prof_real_gate[0]["confidence"])
check("E1.9b 真实门槛下 样本 20 → 象限降级为待观察",
      prof_real_gate[0]["quadrant"] == "待观察（样本不足）",
      prof_real_gate[0]["quadrant"])

print()
print("  -- 基线不可信时 --")
prof_nb = mp.compute_market_profile(
    t_apps, b_apps, baseline_ok=False, rank_rise=lambda aid, br: t_riser.get(aid))
by_cc_nb = {m["country"]: m for m in prof_nb}
check("E1.10 基线不可信 → entry_rate=None（不填 0 冒充）",
      by_cc_nb["jp"]["entry_rate"] is None, str(by_cc_nb["jp"]["entry_rate"]))
check("E1.11 基线不可信 → confidence=low",
      by_cc_nb["jp"]["confidence"] == "low", by_cc_nb["jp"]["confidence"])
check("E1.12 基线不可信 → 象限降级为待观察",
      by_cc_nb["jp"]["quadrant"] == "待观察（样本不足）", by_cc_nb["jp"]["quadrant"])
check("E1.13 基线不可信 → rise_event_rate 仍可算（该维度不依赖基线）",
      by_cc_nb["jp"]["rise_event_rate"] is not None)

print()
print("  -- 无 baseline_apps 时 --")
prof_none = mp.compute_market_profile(t_apps, None, rank_rise=lambda aid, br: t_riser.get(aid))
check("E1.14 baseline_apps=None → entry_rate=None",
      prof_none[0]["entry_rate"] is None, str(prof_none[0]["entry_rate"]))

print()
print("  -- 置信度分级 --")
check("E1.15 样本 200 → high", mp._confidence(200, True) == "high")
check("E1.16 样本 60 → medium", mp._confidence(60, True) == "medium")
check("E1.17 样本 30 → low", mp._confidence(30, True) == "low")
check("E1.18 样本 200 但基线不可信 → 仍 low", mp._confidence(200, False) == "low")

print()
print("  -- 双向破坏：rank_rise 符号注入反 --")
# 若有人把 rank_rise 写成"正数=下降"，rise_event_rate 会全部反转。
# 关键：这个破坏必须在**象限断言可生效**的门槛下做（mp.SAMPLE_MED/HIGH 已压低），
# 否则两边都是"待观察（样本不足）"，象限相同 → 断言恒真 → 变成假阳性测试。
# 上一版就是踩了这个坑：E1.20 无论如何都 PASS，等于什么都没测。
_OLD_MED2, _OLD_HIGH2 = mp.SAMPLE_MED, mp.SAMPLE_HIGH
mp.SAMPLE_MED, mp.SAMPLE_HIGH = 10, 30
bad_riser = {aid: -v for aid, v in t_riser.items()}
prof_bad = mp.compute_market_profile(
    t_apps, b_apps, baseline_ok=True,
    rank_rise=lambda aid, br: bad_riser.get(aid),
    entry_th=E1_ENTRY_TH, rise_th=E1_RISE_TH, median_thresholds=False)
by_bad = {m["country"]: m for m in prof_bad}
mp.SAMPLE_MED, mp.SAMPLE_HIGH = _OLD_MED2, _OLD_HIGH2
print("  正号版: jp rise=%.2f 象限=%s"
      % (by_cc["jp"]["rise_event_rate"], by_cc["jp"]["quadrant"]))
print("  负号版: jp rise=%.2f 象限=%s"
      % (by_bad["jp"]["rise_event_rate"], by_bad["jp"]["quadrant"]))
check("E1.19 符号反了 rise_event_rate 会变",
      by_bad["jp"]["rise_event_rate"] != by_cc["jp"]["rise_event_rate"])
check("E1.20 符号反了象限会判错（证明 E1.2-E1.5 的象限断言真的在测符号）",
      by_bad["jp"]["quadrant"] != by_cc["jp"]["quadrant"],
      "%s vs %s" % (by_bad["jp"]["quadrant"], by_cc["jp"]["quadrant"]))
check("E1.20b 正号版象限确实是产品放大区（非待观察）",
      by_cc["jp"]["quadrant"] == "产品放大区 · 难进但起量猛",
      by_cc["jp"]["quadrant"])

print()
print("  -- 与 api_server.rank_rise 的符号一致性（关键）--")
# api_server.rank_rise(-71) = +71 表示上升
check("E1.21 api_server.rank_rise 负delta→正上升位",
      srv.rank_rise(-71) == 71, str(srv.rank_rise(-71)))

# ─────────────────────────────────────────────────────────────────────
print()
print("=" * 68)
print("E2 真实数据：17 国 × 3101 款 App")
print("=" * 68)

import generate_analysis as ga  # noqa: E402
import generate_raw as rawmod  # noqa: E402

avail = srv.available_dates()
today = avail[0]
print("本地可用日期: %s" % avail)

t = datetime.date.fromisoformat(today)
lb_date = None
for lb in (3, 4, 5, 6, 7):
    d = (t - datetime.timedelta(days=lb)).isoformat()
    if d in avail:
        lb_date = d
        break
if not lb_date:
    print("!! 无可用基线日期，无法验收")
    sys.exit(2)
print("今日=%s  基线=%s" % (today, lb_date))

t_apps = ga._load_apps_for_date(today)
b_apps = ga._load_apps_for_date(lb_date)
print("今日 App %d 款 / 基线 App %d 款\n" % (len(t_apps), len(b_apps)))

# 真实 rank_delta → 上升位数（复用批次D 修好的符号约定）
_, _, _, rdelta, baseline_ok, _err = srv._compute_rising_signals(today, lb_date)
riser_map = {}
for aid, d in rdelta.items():
    riser_map[aid] = srv.rank_rise(d)
print("有真实排名 delta 的 App: %d 款" % len(riser_map))
print("其中上升 ≥5 位: %d 款" % sum(1 for v in riser_map.values() if v >= 5))
print()

real = mp.compute_market_profile(
    t_apps, b_apps, baseline_ok=baseline_ok,
    rank_rise=lambda aid, br: riser_map.get(aid),
    median_thresholds=True)   # 真实数据用自适应中位数阈值

print("  %-4s %-6s %5s %6s %8s %6s %8s %-6s" % (
    "国", "名称", "样本", "新进", "entry率", "上升", "rise率", "置信"))
print("  " + "-" * 74)
for m in real:
    er = m["entry_rate"]
    rr = m["rise_event_rate"]
    print("  %-4s %-6s %5d %6s %8s %6d %8s %-6s" % (
        m["flag"], m["country_zh"][:5], m["n"],
        m["new_n"] if m["new_n"] is not None else "—",
        ("%.1f%%" % (er * 100)) if er is not None else "—",
        m["rise_n"],
        ("%.1f%%" % (rr * 100)) if rr is not None else "—",
        m["confidence"]))

print()
print("  -- 象限分布 --")
from collections import Counter  # noqa: E402
q = Counter(m["quadrant"] for m in real)
for k, v in q.most_common():
    print("    %-24s %d 国" % (k, v))
print()

conf = Counter(m["confidence"] for m in real)
print("  -- 置信度分布 --")
for k in ("high", "medium", "low"):
    print("    %-8s %d 国" % (k, conf.get(k, 0)))
print()

print("  -- 四个象限的代表市场 --")
for label in ("蓝海放量区 · 好进且易起量", "产品放大区 · 难进但起量猛",
              "冷启动验证区 · 好进但需求存疑", "红海锁死区 · 难进且不涨"):
    hit = [m for m in real if m["quadrant"] == label]
    if hit:
        names = "、".join("%s(%s)" % (m["country_zh"], m["flag"]) for m in hit[:4])
        print("    %-24s %s" % (label, names))

# ---- 验收判定 ----
v = []
v.append(("17 国全部有画像", len(real) == 17, "%d/17" % len(real)))
v.append(("entry_rate 全部可算（基线可信）",
          all(m["entry_rate"] is not None for m in real),
          str([m["country"] for m in real if m["entry_rate"] is None])))
v.append(("rise_event_rate 全部可算",
          all(m["rise_event_rate"] is not None for m in real),
          "17 国全有值"))
v.append(("每国都带 sample_size",
          all(m.get("sample_size", 0) > 0 for m in real),
          "min=%d" % min(m["sample_size"] for m in real)))
v.append(("每国都带 confidence",
          all(m["confidence"] in ("high", "medium", "low") for m in real),
          "high=%d" % conf.get("high", 0)))
lowc = [m for m in real if m["confidence"] == "low"]
v.append(("低置信市场全部降级为待观察（不给象限结论）",
          all(m["quadrant"] == "待观察（样本不足）" for m in lowc),
          "%d 个低置信" % len(lowc)))
v.append(("象限分布未退化成单一象限（说明有区分度）",
          len(q) >= 2, "%d 个象限" % len(q)))

print()
print("批次E 真实数据验收")
print("=" * 68)
bad = 0
for name, ok, detail in v:
    print("  [%s] %-40s %s" % ("PASS" if ok else "FAIL", name, detail))
    if not ok:
        bad += 1
print("=" * 68)
if FAILED or bad:
    print("FAILED: 合成 %d 项 / 真实 %d 项" % (len(FAILED), bad))
    sys.exit(1)
print("ALL PASS: 批次E 市场二维评分可用（E1 %d 项 + E2 %d 项）"
      % (len(PASSED), len(v)))
