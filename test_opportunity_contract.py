#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P1-2 回归测试：机会口径唯一出处 + 生成后一致性断言。

锁死四件事：
  C1 口径字典完整、权重转引 market_tiers（不复制数字）、大市场是 T0+T1 十国。
  C2 四个生成器/模块的门槛与扩容日全部指向同一份常量。
  C3 合法 emergence_report / true_opportunity payload 能通过断言。
  C4 破坏验证：任何一处数字对不上都必须抛 ContractViolation，绝不静默放行。
"""
import copy
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import emergence_trajectory as ET  # noqa: E402
import market_tiers  # noqa: E402
import opportunity_contract as c  # noqa: E402
import scan_new_emergence as scan  # noqa: E402
import true_opportunity as top  # noqa: E402
import verify_diffusion as verify  # noqa: E402

FAILED = []
PASSED = []


def check(name, cond, detail=""):
    if cond:
        PASSED.append(name)
        print("  ok   %s" % name)
    else:
        FAILED.append((name, detail))
        print("  FAIL %s %s" % (name, detail))


def must_violate(name, fn):
    """真调用断言：被破坏后必须抛 ContractViolation。"""
    try:
        fn()
        check(name, False, "未抛异常（静默放行）")
    except c.ContractViolation:
        check(name, True)
    except Exception as e:
        check(name, False, "抛了别的异常 %s: %s" % (type(e).__name__, e))


# ── C1 口径字典 ──────────────────────────────────────────────────────
print("[C1] 口径字典与唯一出处")
g = c.glossary()
check("C1.1 四粒度齐全",
      set(g["newSignalKinds"]) == {"chartFirstToday", "marketFirstToday",
                                   "segFirstToday", "chartReentryToday"})
check("C1.2 四类「天」齐全",
      set(g["dayMetrics"]) == {"releaseDays", "chartDays", "streakDays", "chartFirst"})
check("C1.3 覆盖口径含 liveNcc / nCc",
      "liveNcc" in g["coverageMetrics"] and "nCc" in g["coverageMetrics"])
check("C1.4 窗口差异显式登记",
      set(g["differentWindows"]) == {"true_opportunity.html", "emergence.html",
                                     "social_breakout.html"})
check("C1.5 权重转引 market_tiers", c.chart_weights() == market_tiers.CHART_WEIGHT)
check("C1.6 付费榜确实降权", c.chart_weights()["paid"] < c.chart_weights()["free"])
check("C1.7 大市场 = T0+T1 十国", len(c.big_markets()) == 10)
check("C1.8 未误用 BIG_CCS 32 国", len(market_tiers.BIG_CCS) != len(c.big_markets()))
check("C1.9 扩容日登记", sorted(c.EXPANSION_DAYS) == ["2026-11-21"])
check("C1.10 shape / trajectoryShape 口径分歧已登记",
      "derivedShapeCaveat" in g
      and g["derivedShapeCaveat"]["comparable"] is False
      and "get_app_history.derived.shape" in g["derivedShapeCaveat"]
      and "emergence_report.trajectoryShape" in g["derivedShapeCaveat"])
check("C1.11 分歧登记给出可执行对齐规则",
      "get_emerging_opportunities" in g["derivedShapeCaveat"]["rule"])

# ── C2 单一来源（真 import 比对，不读源码文本） ───────────────────────
print()
print("[C2] 四个模块共享同一份常量")
for name, mod in (("scan", scan), ("true_opportunity", top)):
    for attr in ("MIN_LIVE_NCC", "MIN_SEEN_DAYS", "BIG_EFF_MAX", "BIG_SEEN_DAYS"):
        check("C2 %s.%s 与唯一出处一致" % (name, attr),
              getattr(mod, attr) == getattr(c, attr),
              "%s vs %s" % (getattr(mod, attr), getattr(c, attr)))
check("C2 scan 窗口常量", scan.NEW_RELEASE_DAYS == c.NEW_RELEASE_DAYS
      and scan.MARKET_FRESH_MAX == c.MARKET_FRESH_MAX)
check("C2 true_opportunity 窗口常量",
      top.WINDOW == c.TRUE_OPP_WINDOW_DAYS and top.FRESH == c.TRUE_OPP_FRESH_DAYS)
for name, val in (("scan", scan.COLLECTION_EXPANSION_DAYS),
                  ("verify", verify.COLLECTION_EXPANSION_DAYS),
                  ("trajectory", ET.DEFAULT_EXPANSION_DAYS)):
    check("C2 %s 扩容日一致" % name, set(val) == set(c.EXPANSION_DAYS), str(val))
check("C2 verify 无硬编码扩容日字符串",
      verify.EXPANSION_LAST == max(c.EXPANSION_DAYS))


# ── C3 合法产物 ──────────────────────────────────────────────────────
def valid_emergence():
    row = {
        "id": "1000000001", "name": "Demo", "isGame": True,
        "signalType": "A_新品首发", "charts": ["free"],
        "liveNcc": 8, "spreadNcc": 12,
        "verify": {"liveNcc": 8},
    }
    return {
        "dataDate": "2026-11-25",
        "window": ["2026-11-16", "2026-11-25"],
        "expansionDays": sorted(c.EXPANSION_DAYS),
        "chartWeight": c.chart_weights(),
        "funnel": {
            "firstHits": 100, "candidates": 90, "passedGate": 10,
            "verified": 10, "realDiffusion": 4, "scaledOut": 1,
            "trajectoryRejected": 1, "subjectRejected": 1, "scored": 1,
        },
        "total": 1,
        "byLine": {"game": [copy.deepcopy(row)], "nongame": []},
        "signalTypes": {"A_新品首发": [copy.deepcopy(row)], "B_老品出海": []},
        "paidOnly": [],
    }


def valid_true():
    return {
        "meta": {
            "window": c.TRUE_OPP_WINDOW_DAYS,
            "fresh": c.TRUE_OPP_FRESH_DAYS,
            "gate": {
                "live_ncc_required": c.MIN_LIVE_NCC,
                "seen_days_required": c.MIN_SEEN_DAYS,
                "big_eff_max": c.BIG_EFF_MAX,
                "big_seen_days": c.BIG_SEEN_DAYS,
            },
            "chart_weight": {"weights": c.chart_weights()},
            "market_tiers": {"tiers": [0]},
            "funnel": [{"left": 100}, {"left": 40}, {"left": 2}, {"left": 2}],
        },
        "game": [{"id": "a"}],
        "nongame": [{"id": "b"}],
        "all_ids": ["a", "b"],
    }


print()
print("[C3] 合法产物通过断言")
check("C3.1 emergence 合法", c.assert_emergence_report(valid_emergence()) is True)
check("C3.2 true_opportunity 合法", c.assert_true_opportunity(valid_true()) is True)

# ── C4 破坏验证 ──────────────────────────────────────────────────────
print()
print("[C4] 破坏验证：数字对不上必须失败")


def broken_em(mutate):
    d = valid_emergence()
    mutate(d)
    return c.assert_emergence_report(d)


def broken_top(mutate):
    d = valid_true()
    mutate(d)
    return c.assert_true_opportunity(d)


must_violate("C4.1 funnel 算术不自洽",
             lambda: broken_em(lambda d: d["funnel"].update(scored=2)))
must_violate("C4.2 funnel.scored != total",
             lambda: broken_em(lambda d: d.update(total=2)))
must_violate("C4.3 分组求和 != total",
             lambda: broken_em(lambda d: d["byLine"]["nongame"].append(
                 copy.deepcopy(d["byLine"]["game"][0]))))
must_violate("C4.4 isGame 与分组不符",
             lambda: broken_em(lambda d: d["byLine"]["game"][0].update(isGame=False)))
must_violate("C4.5 signalType 与分组不符",
             lambda: broken_em(lambda d: d["byLine"]["game"][0].update(signalType="C_未知")))
must_violate("C4.6 行级 liveNcc != verify.liveNcc",
             lambda: broken_em(lambda d: d["byLine"]["game"][0]["verify"].update(liveNcc=3)))
must_violate("C4.7 spreadNcc < liveNcc",
             lambda: broken_em(lambda d: d["byLine"]["game"][0].update(spreadNcc=2)))
must_violate("C4.8 chartWeight 被改",
             lambda: broken_em(lambda d: d["chartWeight"].update(paid=1.0)))
must_violate("C4.9 expansionDays 漂移",
             lambda: broken_em(lambda d: d.update(expansionDays=["2026-11-22"])))
must_violate("C4.10 paidOnly 混入免费榜",
             lambda: broken_em(lambda d: d.update(paidOnly=[{"id": "x", "charts": ["free"]}])))
must_violate("C4.11 漏斗上游非单调",
             lambda: broken_em(lambda d: d["funnel"].update(passedGate=200)))

must_violate("C4.12 门槛常量漂移",
             lambda: broken_top(lambda d: d["meta"]["gate"].update(live_ncc_required=5)))
must_violate("C4.13 窗口漂移",
             lambda: broken_top(lambda d: d["meta"].update(window=45)))
must_violate("C4.14 权重漂移",
             lambda: broken_top(lambda d: d["meta"]["chart_weight"].update(weights={"free": 1.0})))
must_violate("C4.15 缺 market_tiers",
             lambda: broken_top(lambda d: d["meta"].update(market_tiers=None)))
must_violate("C4.16 分组与 all_ids 对不上",
             lambda: broken_top(lambda d: d.update(all_ids=["a"])))
must_violate("C4.17 all_ids 重复",
             lambda: broken_top(lambda d: d.update(all_ids=["a", "a"])))
must_violate("C4.18 漏斗末段与最终池对不上",
             lambda: broken_top(lambda d: d["meta"]["funnel"][-1].update(left=3)))
must_violate("C4.19 漏斗 left 非单调",
             lambda: broken_top(lambda d: d["meta"]["funnel"][1].update(left=200)))

# 真实产物：本地 11-23 旧文件缺 chart_weight，必须被抓出来（回归甄别）
stale = os.path.join(HERE, "true_opportunity_data.json")
if os.path.exists(stale):
    import json
    with open(stale, encoding="utf-8") as f:
        doc = json.load(f)
    if not (doc.get("meta") or {}).get("chart_weight"):
        must_violate("C4.20 旧产物缺 chart_weight 被识别",
                     lambda: c.assert_true_opportunity(doc))
    else:
        check("C4.20 本地真机会产物通过断言",
              c.assert_true_opportunity(doc) is True)

print()
print("通过 %d / 失败 %d" % (len(PASSED), len(FAILED)))
if FAILED:
    for name, detail in FAILED:
        print("  - %s: %s" % (name, detail))
    sys.exit(1)
print("✅ P1-2 口径唯一出处与生成后断言测试通过")
