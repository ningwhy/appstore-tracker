#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P0-1 回归测试：变化类 API 不再静默降级 / 不再被缓存状态污染。

锁死三件事：
  G1 日期推导来自真实 data_date，不从 CACHE 猜。
  G2 /api/diff 采集扩容护栏能识别 17→63 国扩容日。
  G3 污染 CACHE（含 `|nochartstats` 后缀键）时，_build_rising_stars 仍确定性；
     早退必须写 baseline_ok=false，不能复用上一次成功的 meta。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import api_server as srv  # noqa: E402

FAILED = []
PASSED = []


def check(name, cond, detail=""):
    if cond:
        PASSED.append(name)
        print("  ok   %s" % name)
    else:
        FAILED.append((name, detail))
        print("  FAIL %s %s" % (name, detail))


# ── G1：日期推导 ───────────────────────────────────────────────────────
print("[G1] rising_window_dates 必须从 data_date 推导，不接受 CACHE 键")
today, lookback = srv.rising_window_dates("2026-11-25", 7)
check("G1.1 today 等于输入 data_date", today == "2026-11-25", today)
check("G1.2 lookback = today - 7 天", lookback == "2026-11-18", lookback)
today_s, lookback_s = srv.rising_window_dates("2026-11-25|nochartstats", 7)
check("G1.3 `|nochartstats` 后缀被剥离，不会被误当非法日期",
      today_s == "2026-11-25" and lookback_s == "2026-11-18",
      "%s / %s" % (today_s, lookback_s))

# ── G2：diff 采集面护栏 ────────────────────────────────────────────────
print()
print("[G2] diff_comparability 必须挡住扩容日，放过正常日")
normal = srv.diff_comparability(
    {"segments": 189, "total_apps": 6519},
    {"segments": 189, "total_apps": 6694},
)
expansion = srv.diff_comparability(
    {"segments": 51, "total_apps": 3101},
    {"segments": 189, "total_apps": 6513},
)
missing = srv.diff_comparability({"total_apps": 10}, {"total_apps": 10})
check("G2.1 正常日 comparable=true", normal["comparable"] is True, str(normal))
check("G2.2 扩容日 comparable=false", expansion["comparable"] is False, str(expansion))
check("G2.3 扩容日段数倍率 > 3", expansion["segment_growth_ratio"] > 3,
      str(expansion["segment_growth_ratio"]))
check("G2.4 扩容日给出明确原因", bool(expansion["reason"]), str(expansion["reason"]))
check("G2.5 segments 元数据缺失也判不可比", missing["comparable"] is False, str(missing))

# ── G3：CACHE 污染 + 早退 meta ─────────────────────────────────────────
print()
print("[G3] rising-stars 不受 CACHE 污染；早退必须刷新 baseline meta")

APPS = [{
    "id": "1000000001",
    "name": "Synth Rising App",
    "category": "Games",
    "bestRank": 10,
    "releaseDays": 30,
    "ratingCount": 0,
    "countries": ["us"],
    "charts": ["free"],
    "isWatch": False,
    "url": "https://apps.apple.com/app/id1000000001",
}]


def fake_signals(today_date, lookback_date):
    return (
        {"1000000001": 10},
        {"1000000001": 30},
        set(),
        {"1000000001": -20},
        True,
        None,
    )


def boom_signals(today_date, lookback_date):
    raise RuntimeError("synthetic baseline failure")


real_signals = srv._compute_rising_signals
real_cache = dict(srv.CACHE)
try:
    srv.CACHE.clear()
    # 模拟线上进程：latest + 历史 diff 日期 + 带后缀的 nochartstats 键
    srv.CACHE["latest"] = ([], {}, [])
    srv.CACHE["2026-11-21"] = ([], {}, [])
    srv.CACHE["2026-11-18|nochartstats"] = ([], {}, [])
    srv._compute_rising_signals = fake_signals

    out_explicit = srv._build_rising_stars(
        APPS, today_date="2026-11-25", lookback_date="2026-11-18",
        limit=20, per_layer=None,
    )
    out_explicit_2 = srv._build_rising_stars(
        APPS, today_date="2026-11-25", lookback_date="2026-11-18",
        limit=20, per_layer=None,
    )
    check("G3.1 显式日期时结果非空", len(out_explicit) == 1, str(len(out_explicit)))
    check("G3.2 同一查询两次结果一致", out_explicit == out_explicit_2)
    check("G3.3 meta.today_date == 显式 data_date",
          srv.LAST_RISING_META.get("today_date") == "2026-11-25",
          str(srv.LAST_RISING_META))

    # 缺省兜底也必须忽略 CACHE，取 available_dates() 最新日
    local_latest = srv.available_dates()[0]
    out_default = srv._build_rising_stars(APPS, limit=20, per_layer=None)
    check("G3.4 CACHE 被污染时缺省调用仍出结果", len(out_default) == 1,
          str(len(out_default)))
    check("G3.5 缺省 today_date 取真实最新数据日，不是 CACHE 历史日",
          srv.LAST_RISING_META.get("today_date") == local_latest,
          "%s vs %s" % (srv.LAST_RISING_META.get("today_date"), local_latest))

    # 早退：必须把 meta 刷成失败态，不能复用上一次成功的 baseline
    srv._compute_rising_signals = boom_signals
    out_boom = srv._build_rising_stars(
        APPS, today_date="2026-11-25", lookback_date="2026-11-18",
        limit=20, per_layer=None,
    )
    meta = dict(srv.LAST_RISING_META)
    check("G3.6 信号计算异常时返回空列表", out_boom == [], str(out_boom))
    check("G3.7 早退后 baseline_ok=false", meta.get("baseline_ok") is False, str(meta))
    check("G3.8 早退后记录异常原因",
          "synthetic baseline failure" in str(meta.get("baseline_error") or ""), str(meta))
    check("G3.9 早退后 today_date 仍是本次请求日期",
          meta.get("today_date") == "2026-11-25", str(meta))
finally:
    srv._compute_rising_signals = real_signals
    srv.CACHE.clear()
    srv.CACHE.update(real_cache)

print()
print("通过 %d / 失败 %d" % (len(PASSED), len(FAILED)))
if FAILED:
    for name, detail in FAILED:
        print("  - %s: %s" % (name, detail))
    sys.exit(1)
print("✅ P0-1 变化链路护栏测试通过")
