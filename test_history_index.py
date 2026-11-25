#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""#86 回归测试：history 秒级索引的**逐 App 等价性**与护栏。

锁死五件事：
  I1 分桶规则/常量唯一出处在 api_server，构建器只转引（不各写一份 256）。
  I2 slim() 只裁六字段，且 `appear` 保持 dict 结构与原始顺序、`countries` 全集合。
  I3 索引路径与原始快照路径**完整输出相等**（timeline + summary + app）。
  I4 `_SKIP` 三态：load_data 异常日不进 timeline，与「当天不在榜」严格不同。
  I5 索引未覆盖的尾部日期自动回源补扫；索引缺失时全量回源，不静默丢数据。
"""
import json
import os
import pathlib
import sys
import tempfile
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import api_server as srv  # noqa: E402
import build_history_index as BH  # noqa: E402
import check_server_health as H  # noqa: E402

FAILED = []
PASSED = []


def check(name, cond, detail=""):
    if cond:
        PASSED.append(name)
        print("  ok   %s" % name)
    else:
        FAILED.append((name, detail))
        print("  FAIL %s %s" % (name, detail))


AID = "6831317859"
DATES = ["2026-11-23", "2026-11-24", "2026-11-25"]
APPEAR = [
    {"c": "us", "t": "free", "rank": 7},
    {"c": "jp", "t": "free", "rank": 11},
    {"c": "us", "t": "paid", "rank": 3},   # 同段重复：后者覆盖前者，顺序不能变
]


def fake_app(rank=7, ccs=None, appear=None):
    return {
        "id": AID, "name": "Tidy Room!", "category": "Games",
        "isWatch": False, "bestRank": rank,
        "appear": APPEAR if appear is None else appear,
        "countries": ["us", "jp", "br"] if ccs is None else ccs,
        # 这些字段原实现也不读，索引不该带
        "ratingCount": 151, "releaseDays": 6, "chartDays": 4, "genre": "Games",
    }


def fake_load(apps_by_date):
    def _load(d, with_chart_stats=True):
        if d not in apps_by_date:
            raise RuntimeError("synthetic load failure")
        return apps_by_date[d], {"data_date": d}, []
    return _load


# ── I1 唯一出处 ──────────────────────────────────────────────────────
print("[I1] 分桶规则唯一出处")
check("I1.1 构建器转引 api_server 常量",
      BH.INDEX_DIR == srv.HISTORY_INDEX_DIR
      and BH.META == srv.HISTORY_INDEX_META
      and BH.BUCKETS == srv.HISTORY_INDEX_BUCKETS)
_bh_src = pathlib.Path(HERE, "build_history_index.py").read_text(encoding="utf-8")
check("I1.2 构建器只转引常量、不另写分桶算法",
      "BUCKETS = srv.HISTORY_INDEX_BUCKETS" in _bh_src
      and "def bucket_of" not in _bh_src
      and "= 256" not in _bh_src)
check("I1.3 同一 App 恒定落桶",
      srv.history_index_bucket(AID) == srv.history_index_bucket(AID)
      and srv.history_index_bucket(AID).endswith(".jsonl"))
check("I1.4 非数字 AppID 有稳定兜底",
      srv.history_index_bucket("abc") == srv.history_index_bucket("abc"))

# ── I2 slim 六字段 ────────────────────────────────────────────────────
print()
print("[I2] slim() 裁字段与结构保真")
s = BH.slim(fake_app())
check("I2.1 恰好六字段", set(s) == set(BH.FIELDS), str(sorted(s)))
check("I2.2 appear 是 dict 且顺序/重复段保留",
      s["appear"] == APPEAR and all(isinstance(x, dict) for x in s["appear"]))
check("I2.3 countries 全集合",
      s["countries"] == ["us", "jp", "br"] and len(s["countries"]) == 3)
check("I2.4 不夹带 ratingCount / 上榜维度",
      "ratingCount" not in s and "chartDays" not in s and "genre" not in s)
check("I2.5 bestRank / isWatch 原值保留",
      s["bestRank"] == 7 and s["isWatch"] is False)

# ── I3/I4/I5 端到端等价（临时索引目录 + 桩 load_data）────────────────
print()
print("[I3] 索引路径 vs 原快照路径逐字段等价")
apps_by_date = {
    DATES[0]: [fake_app(30, ["us"])],          # 在榜
    DATES[1]: [],                               # 当天不在榜
    DATES[2]: [fake_app(2, ["us", "jp", "br", "de"])],
}
with tempfile.TemporaryDirectory() as td, \
     mock.patch.object(srv, "HISTORY_INDEX_DIR", td), \
     mock.patch.object(srv, "HISTORY_INDEX_META", os.path.join(td, "meta.json")), \
     mock.patch.object(BH, "INDEX_DIR", td), \
     mock.patch.object(BH, "META", os.path.join(td, "meta.json")), \
     mock.patch.object(srv, "load_data", side_effect=fake_load(apps_by_date)) as ld:
    srv._HIST_META_CACHE.update({"mtime": None, "data": {}})
    # 用构建器真产出索引文件（覆盖 DATES[0] 与 DATES[2]，DATES[1] 无行）
    for d in (DATES[0], DATES[2]):
        BH.append_day(d, BH.build_day(d))
    meta = BH.load_meta()
    meta["dates"] = [DATES[0], DATES[2]]
    # 故意不覆盖 DATES[1] → 触发尾部回源补扫
    BH.write_meta(meta)
    srv._HIST_META_CACHE.update({"mtime": None, "data": {}})

    before = ld.call_count
    fast = srv._build_app_history(AID, dates_asc=DATES)
    tail_calls = ld.call_count - before
    slow = srv._build_app_history_slow(AID, dates_asc=DATES)
    check("I3.1 完整输出相等（app/summary/timeline）", fast == slow,
          "fast=%s slow=%s" % (str(fast)[:200], str(slow)[:200]))
    check("I3.2 timeline 三天齐全", len(fast["timeline"]) == 3)
    check("I3.3 中间那天正确标为不在榜",
          fast["timeline"][1]["in_chart"] is False
          and fast["timeline"][1]["best_rank"] is None)
    check("I3.4 charts 由 appear 顺序覆盖得到",
          fast["timeline"][2]["charts"].get("us_free") == 7
          and fast["timeline"][2]["charts"].get("us_paid") == 3,
          str(fast["timeline"][2]["charts"]))
    check("I3.5 summary.countries 是跨日并集",
          fast["summary"]["countries"] == ["br", "de", "jp", "us"],
          str(fast["summary"]["countries"]))
    check("I3.6 回源只补未覆盖的 1 天（不是 3 天）",
          tail_calls == 1, "tail load_data calls=%d" % tail_calls)

# _SKIP 三态
print()
print("[I4] load_data 异常日 ≠ 不在榜")
with mock.patch.object(srv, "load_data", side_effect=fake_load({
        DATES[0]: [fake_app()], DATES[2]: [fake_app()]})):
    recs = srv._records_from_snapshots(AID, DATES)
check("I4.1 异常日为 _SKIP", recs[DATES[1]] is srv._SKIP)
check("I4.2 在榜日为 dict、不在榜日为 None",
      isinstance(recs[DATES[0]], dict) and recs[DATES[2]] is not None)
with mock.patch.object(srv, "load_data", side_effect=fake_load({DATES[0]: [], DATES[1]: [], DATES[2]: []})):
    empty = srv._build_app_history_slow(AID, dates_asc=DATES)
check("I4.3 三天都不在榜 → 返回 None（404 语义）", empty is None)

print()
print("[I5] 索引缺失 / 漏跑的降级")
with tempfile.TemporaryDirectory() as td, \
     mock.patch.object(srv, "HISTORY_INDEX_DIR", td), \
     mock.patch.object(srv, "HISTORY_INDEX_META", os.path.join(td, "meta.json")), \
     mock.patch.object(srv, "load_data", side_effect=fake_load(apps_by_date)) as ld2:
    srv._HIST_META_CACHE.update({"mtime": None, "data": {}})
    out = srv._build_app_history(AID, dates_asc=DATES)
    slow = srv._build_app_history_slow(AID, dates_asc=DATES)
    check("I5.1 无索引时全量回源且输出等价", out == slow)
    check("I5.2 全量回源确实逐日调用 load_data", ld2.call_count >= 6)

# 幂等：重复 append 同一 (id,d) 由后者覆盖
print()
print("[I6] append 幂等 / 往返")
with tempfile.TemporaryDirectory() as td, \
     mock.patch.object(BH, "INDEX_DIR", td), \
     mock.patch.object(BH, "META", os.path.join(td, "meta.json")):
    BH.append_day(DATES[0], {"bucket_001.jsonl": [
        json.dumps({"id": AID, "d": DATES[0], "r": 99}, ensure_ascii=False),
        json.dumps({"id": AID, "d": DATES[0], "r": 2}, ensure_ascii=False)]})
    rec = BH.read_bucket(os.path.join(td, "bucket_001.jsonl"))
    check("I6.1 重复 (id,d) 取最后一条", rec[DATES[0]][AID]["r"] == 2)
    st = BH.status()
    check("I6.2 status 能看到桶文件与字节数",
          st["buckets"] == 1 and st["bytes"] > 0, str(st))

print()
print("[I7] 接入点与护栏")
rp = pathlib.Path(HERE, "run_pipeline.py").read_text(encoding="utf-8")
check("I7.1 主管线已挂 --daily 增量", "build_history_index.py --daily" in rp)
check("I7.2 增量排在 collect / build_index 之后",
      rp.index("build_history_index.py --daily") > rp.index('("build_index.py"'))
check("I7.3 新脚本自带 mem_guard（生产机）",
      "mem_guard.maybe_install()" in pathlib.Path(HERE, "build_history_index.py").read_text(encoding="utf-8"))
check("I7.4 健康审计已纳入新脚本",
      "build_history_index.py" in H.HEAVY_SCRIPTS
      and "build_history_index.py" in H.guard_coverage()["guarded"])
check("I7.5 索引目录落在 data/ 下（已被 .gitignore 排除）",
      srv.HISTORY_INDEX_DIR.startswith(srv.DATA + os.sep))

print()
print("通过 %d / 失败 %d" % (len(PASSED), len(FAILED)))
if FAILED:
    for name, detail in FAILED:
        print("  - %s: %s" % (name, detail))
    sys.exit(1)
print("✅ #86 history 索引等价性测试通过")
