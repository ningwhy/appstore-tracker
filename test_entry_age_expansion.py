#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""11-25 扩国后「上架天数分布」两个缺陷的专项回归。

缺陷 A：entry_age_trend.html 硬编码 17 国中文名 → 新增 46 国显示 tz/gb/fr。
缺陷 B：entry_age_distribution.py 固定切 7 天 → 只有 6 天快照的新市场序列被
        整段切空，分布矩阵全 0，看起来像「这些数据没采集入库」。

本测试不依赖服务器数据：mock load_series 造 17 个长历史市场（80 天）+
46 个短历史市场（6 天），真跑一次 main() 校验产物结构与非零样本。
"""
import os
import sys
import json
import datetime
import tempfile
import subprocess
from unittest import mock

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import entry_age_distribution as E  # noqa: E402
import appstore_feed as feed  # noqa: E402

PASSED, FAILED = [], []


def check(name, cond, detail=""):
    (PASSED if cond else FAILED).append(name)
    print(("✅ " if cond else "❌ ") + name + ("  " + str(detail) if detail else ""))


def read(fn):
    with open(os.path.join(BASE, fn), encoding="utf-8") as f:
        return f.read()


E_SRC = read("entry_age_distribution.py")
HTML = read("entry_age_trend.html")
RP = read("run_pipeline.py")
CH = read("check_server_health.py")

print("=== [E1] 自适应左截断边界 ===")
for n, want in ((0, 0), (1, 0), (2, 1), (6, 1), (7, 1), (8, 7), (80, 7)):
    check("E1.%d 序列 %d 天 → cut=%d" % (n, n, want),
          E.adaptive_cut(list(range(n))) == want)
rows6 = list(range(6))
after6 = rows6[E.adaptive_cut(rows6):]
check("E1.8 6 天新市场切完仍留 5 天（不再整段切空）",
      len(after6) == 5 and after6[0] == 1, "remain=%d" % len(after6))
check("E1.9 旧固定口径确实会把 6 天切空（回归对照，坐实根因）",
      len(rows6[E.CUT_DAYS:]) == 0)

print("\n=== [E2] 长历史市场结果一字不变 ===")
rows80 = list(range(80))
check("E2.1 80 天市场新口径 == 旧 rows[7:]",
      rows80[E.adaptive_cut(rows80):] == rows80[7:])
check("E2.2 只剔首个采集日不适用于长序列",
      E.adaptive_cut(rows80) == E.CUT_DAYS)

print("\n=== [E3] 国家中文名唯一来源 ===")
check("E3.1 COUNTRIES 由 feed 动态派生 63 国",
      len(E.COUNTRIES) == 63 and E.COUNTRIES == [c[0] for c in feed.COUNTRIES],
      "n=%d" % len(E.COUNTRIES))
check("E3.2 生成器转引 feed.COUNTRY_NAME，不另写名表",
      "_feed.COUNTRY_NAME.get(cc, cc)" in E_SRC and "COUNTRY_NAME = {" not in E_SRC)
for cc, zh in (("tz", "坦桑尼亚"), ("gb", "英国"), ("fr", "法国"),
               ("za", "南非"), ("kr", "韩国"), ("ca", "加拿大"), ("au", "澳大利亚")):
    check("E3.%s %s → %s" % (cc, cc, zh), feed.COUNTRY_NAME.get(cc) == zh)

print("\n=== [E4] 真跑一次 main()：产物结构与非零样本 ===")
OLD17 = set(c[0] for c in feed.COUNTRIES[:17])


def fake_load_series(cc, typ):
    n = 80 if cc in OLD17 else 6
    base = datetime.date(2026, 9, 1)
    out = {}
    for i in range(n):
        d = (base + datetime.timedelta(days=i)).isoformat()
        # 每天 1 个新 app_id → 每天首现 1 个，releaseDate 固定便于落同一档
        out[d] = {"app_%s_%s_%d" % (cc, typ, i): ("2026-01-01", False)}
    return out


with tempfile.TemporaryDirectory() as tmp:
    out_path = os.path.join(tmp, "entry_age_data.json")
    with mock.patch.object(E, "load_series", side_effect=fake_load_series), \
         mock.patch.object(E, "OUT", out_path), \
         mock.patch("builtins.print"):
        E.main()
    d = json.load(open(out_path, encoding="utf-8"))
    m = d["meta"]
    check("E4.1 meta.country_names 下发 63 国且 tz 是中文",
          len(m["country_names"]) == 63 and m["country_names"]["tz"] == "坦桑尼亚")
    check("E4.2 短历史市场 tz 有效天数 = 5（6 天切 1 天）",
          m["observed_days"]["tz"]["free"] == 5,
          "free=%d" % m["observed_days"]["tz"]["free"])
    check("E4.3 长历史市场 in 有效天数 = 73（80 天切 7 天）",
          m["observed_days"]["in"]["free"] == 73,
          "free=%d" % m["observed_days"]["in"]["free"])
    check("E4.4 cut_applied 短 1 / 长 7",
          m["cut_applied"]["tz"]["free"] == 1 and m["cut_applied"]["in"]["free"] == 7)
    check("E4.5 新市场 matrix.total > 0（不再全 0）",
          d["matrix"]["free"]["tz"]["all"]["total"] > 0,
          "tz.total=%d" % d["matrix"]["free"]["tz"]["all"]["total"])
    zero = [(t, cc) for t in m["types"] for cc in m["countries"]
            if d["matrix"][t][cc]["all"]["total"] == 0]
    check("E4.6 全 64 个市场 × 2 榜零样本数 = 0",
          len(zero) == 0, "zero=%s" % zero[:5])
    check("E4.7 short_history 含 tz、不含 in，共 46 个",
          "tz" in m["short_history"] and "in" not in m["short_history"]
          and len(m["short_history"]) == 46,
          "n=%d" % len(m["short_history"]))
    check("E4.8 全球 gl 仍按长序列切 7 天",
          m["cut_applied"]["gl"]["free"] == E.CUT_DAYS)
    check("E4.9 百分比合计约 100%（短历史也有真实分布）",
          abs(sum(d["matrix"]["free"]["tz"]["all"]["pct"].values()) - 100.0) < 0.5)

print("\n=== [E5] 静态页：国家名动态化与短历史标注 ===")
check("E5.1 删掉硬编码 17 国 CC_NAMES", "const CC_NAMES={" not in HTML)
check("E5.2 nameOf 走 payload.meta.country_names",
      "function nameOf(cc)" in HTML and "DATA.meta.country_names" in HTML)
check("E5.3 gl 文案按 regions.length 动态",
      "DATA.meta.regions||[]).length" in HTML
      and "gl:'全球" not in HTML and "全球（17国去重）" not in HTML)
check("E5.4 分布矩阵新增「观察」列", "<th>观察</th>" in HTML)
check("E5.5 观察天数取自 meta.observed_days",
      "DATA.meta.observed_days" in HTML and "days+'天'" in HTML)
check("E5.6 短历史标记与样式齐备",
      "short_history" in HTML and "shortmark" in HTML and "mx td.short" in HTML)
check("E5.7 caveat 明说短历史不可与 80 天市场横比",
      "不能与 80 天历史市场直接横比" in HTML)
check("E5.8 下拉与矩阵都调用 nameOf",
      HTML.count("nameOf(") >= 3, "calls=%d" % HTML.count("nameOf("))
check("E5.9 空序列 KPI 不抛异常",
      "const lt=latest?" in HTML)

print("\n=== [E6] 部署链路与护栏 ===")
check("E6.1 run_pipeline.STEPS 已接回生成器",
      '("entry_age_distribution.py"' in RP)
check("E6.2 check_server_health.HEAVY_SCRIPTS 已纳入",
      '"entry_age_distribution.py"' in CH)
check("E6.3 生成器入口装 mem_guard",
      "mem_guard.maybe_install()" in E_SRC)
# 🔴 不能靠 `git check-ignore`：服务器不是 git 工作区，退出码会变成 128。
#    直接读规则行（滤掉 # 注释），本地 / 服务器两边都能真断言。
GI_RULES = [l.strip() for l in read(".gitignore").splitlines()
            if l.strip() and not l.strip().startswith("#")]
check("E6.4 .gitignore 不再排除手写静态页源码",
      "entry_age_trend.html" not in GI_RULES)
check("E6.5 数据产物仍被排除", "entry_age_data.json" in GI_RULES)

print("\n通过 %d / 失败 %d" % (len(PASSED), len(FAILED)))
sys.exit(1 if FAILED else 0)
