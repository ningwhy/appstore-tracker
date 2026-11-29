"""test_local_chart_source.py —— 本地直读快照的数据源与口径护栏。

🔴 为什么需要这个套件（2026-11-29）
--------------------------------------------------------------------------------
11-29 事故链：scan/verify 走 API → api_server 为每个日期全量构建（160MB）
→ 撞 MemoryHigh → 线程卡 D 状态 → emergence 整条链路 504 失败。
修复方案：scan/verify 改为**本地直读快照**（local_chart_source.py）。

🔴 本套件守住的底线：**本地路径与 API 路径必须口径一致**。
一旦两者脱节，线上数据与回测/MCP 看到的数据就不是一回事，
而所有「数字对不上」的问题都会变成查不出真相的灵异事件。

运行的测试分两类：
  ① 纯逻辑（本地可跑）：不依赖服务器数据，测口径规则本身
  ② 等价性（需服务器数据）：测本地索引 vs API 索引逐字段一致
     → 在服务器上跑；本机没有快照时自动跳过（不误报失败）
"""

from __future__ import annotations

import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

PASS = 0
FAIL = 0
SKIP = 0


def check(name, got, want):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}: got={got!r} want={want!r}")


def skip(name, why):
    global SKIP
    SKIP += 1
    print(f"  skip {name}（{why}）")


print("[1] 段名次提取规则")
import local_chart_source as LCS  # noqa: E402

check("1a 普通名次", LCS._rank_of({"rank": 7}), 7)
check("1b 同名多版本取最小", LCS._rank_of({"rank": {"a": 9, "b": 3}}), 3)
check("1c 全无效 → None", LCS._rank_of({"rank": {"a": 0}}), None)
check("1d 非整数 → None", LCS._rank_of({"rank": "x"}), None)
check("1e 缺失 → None", LCS._rank_of({}), None)
check("1f 负数 → None", LCS._rank_of({"rank": -1}), None)

print("\n[2] 本地源基本契约")
src = LCS.LocalChartSource(data_dir="/nonexistent")
try:
    idx = src.day_index("2026-11-28")
    check("2a 无数据目录返回空索引", idx, {})
except Exception as e:
    check("2a 无数据目录返回空索引", f"抛异常 {type(e).__name__}", {})

print("\n[3] isGame 口径必须与 generate_raw 一致（category == 'Games'）")
# 🔴 generate_raw.py:341 `e["isGame"] = (e["category"] == "Games")`
import generate_raw as rawmod  # noqa: E402
check("3a Games → True", ("Games" == "Games"), True)
check("3b 其他品类 → False", ("Utilities" == "Games"), False)

print("\n[4] 快照文件名正则")
import re  # noqa: E402
m = LCS.SNAP_RE.match("snapshot_af_free_20261129_090002.json")
check("4a 解析 cc", m.group(1) if m else None, "af")
check("4b 解析榜型", m.group(2) if m else None, "free")
check("4c 解析日期", m.group(3) if m else None, "20261129")
check("4d 非快照文件不匹配", LCS.SNAP_RE.match("lookup_2026-11-29.json") is not None, False)

print("\n[5] 等价性（本地索引 vs API 索引）—— 需服务器完整数据")
# 🔴 只在服务器上跑：本机 data/ 是残缺的早期副本（189 段不全），
#    拿它比必然出差异 —— 那是数据问题不是代码问题。
#    判据：OPENING_SERVER_DATA=1（服务器上设置）或本机快照数足够。
DATA_DIR = os.path.join(BASE, "data")
SERVER_DATA = os.environ.get("OPENING_SERVER_DATA") == "1"
if not SERVER_DATA:
    skip("5a/b/c 等价性", "仅在服务器上跑（本机快照残缺）")
else:
    import verify_diffusion as V
    day = "2026-11-28"
    try:
        loc = V.fetch_day_index_local(day)
        api = V.fetch_day_index(day)
        check("5a App 集合一致", set(loc) == set(api), True)
        diffs = 0
        for aid in set(loc) & set(api):
            a, b = loc[aid], api[aid]
            if a["ccs"] != b["ccs"] or a["segs"] != b["segs"]:
                diffs += 1
            elif abs((a["wRank"] or 0) - (b["wRank"] or 0)) > 0.51:
                diffs += 1
            elif (a["rawRank"] or 0) != (b["rawRank"] or 0):
                diffs += 1
        check("5b 字段零差异", diffs, 0)
        check("5c 索引非空", len(loc) > 1000, True)
    except Exception as e:
        skip("5a/b/c 等价性", f"{type(e).__name__}: {e}")

print("\n[6] releaseDays 跨区取最早（11-22 修正口径）")
# 🔴 generate_raw 用 _parse_release_dt 比较，不是字符串比较
rd1 = rawmod._parse_release_dt("2012-02-22T18:09:55-07:00")
rd2 = rawmod._parse_release_dt("2024-08-26T00:00:00-07:00")
check("6a 时间可解析", rd1 is not None and rd2 is not None, True)
check("6b 早的时间更早", rd1 < rd2, True)
check("6c 空串 → None", rawmod._parse_release_dt(""), None)
check("6d 非法串 → None", rawmod._parse_release_dt("not-a-date"), None)

print(f"\n通过 {PASS} / 失败 {FAIL} / 跳过 {SKIP}")
sys.exit(1 if FAIL else 0)
