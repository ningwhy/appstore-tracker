#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按 App 分桶的**轻量逐日轨迹索引**（#86：history 端点秒级化）。

问题
────
`/api/app/<id>/history` 原来对每个采集日都调 `load_data(d, False)`：
90 天 × (glob 全库文件名 + 189 段倒选 + 72MB lookup 全量解析 + 40MB apps
构造 + CACHE LRU 淘汰) → 线上实测 **71.7s**。P1-1 的 `?days=N` 只是把窗口
下推，属于缓解；本脚本把结果落盘，让全历史也进秒级。

设计（🔴 三条硬约束）
────────────────────
1. **不缓存全量 apps / 全量快照**：只落盘「六字段 × 单日」的轻量记录，
   按 `app_id % 256` 分桶成 `.jsonl`，每行一天。API 侧只读**一个桶**
   （线上约几百 KB），不常驻任何历史数据 —— 五次整机停摆铁律。
2. **等价性靠同源**：构建时直接复用 `api_server.load_data(d, False)` 的
   apps（也就是 `_build_app_history` 原来读的同一份数据），只裁出它真正
   依赖的六字段 `name/category/isWatch/bestRank/appear/countries`。
   🔴 绝不用 `build_history()` 的路径表：那是按内容 ts 的 UTC 日分组，
   而 `build_apps` 按文件名本地日分组，两者跨零点会选错文件。
3. **增量 append + 幂等**：每日只追加当天的行；`meta.json` 记录已写日期。
   API 侧对未覆盖的尾部日期自动回源补扫（通常 0~1 天，仍秒级）。

用法
────
  python3 build_history_index.py --daily            # 补最新一天（cron 用）
  python3 build_history_index.py --backfill         # 一次性全量补建（低峰串行跑）
  python3 build_history_index.py --status           # 打印索引覆盖情况
  python3 build_history_index.py --verify <app_id>  # 索引 vs 原路径逐字段比对

🔴 服务器纪律：`--backfill` 会读约 90 天快照，必须用
   `ionice -c 3 nice -n 15` 串行跑，且先 `ps` 确认无残留重任务。
   脚本自带 mem_guard + 每天间 throttle。日常 `--daily` 只读 1 天，很轻。
"""
import argparse
import datetime
import json
import os
import sys
import time
from collections import defaultdict

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import mem_guard  # noqa: E402

mem_guard.maybe_install()

import api_server as srv  # noqa: E402  （mem_guard 必须在重模块加载前装好）

# 🔴 分桶常量/规则的唯一出处在 api_server（构建器与 API 必须完全一致）。
#    这里只做转引，禁止再写一份 256 或另写分桶算法。
INDEX_DIR = srv.HISTORY_INDEX_DIR
META = srv.HISTORY_INDEX_META
BUCKETS = srv.HISTORY_INDEX_BUCKETS
SCHEMA = srv.HISTORY_INDEX_SCHEMA
THROTTLE_SEC = 0.3          # backfill 每天之间的呼吸，避免把云盘 IO 队列塞满
FIELDS = ("name", "category", "isWatch", "bestRank", "appear", "countries")


def bucket_name(app_id):
    return os.path.basename(srv.history_index_bucket(app_id))


def load_meta():
    try:
        with open(META, encoding="utf-8") as f:
            m = json.load(f)
        if isinstance(m, dict) and isinstance(m.get("dates"), list):
            return m
    except Exception:
        pass
    return {"schema": SCHEMA, "buckets": BUCKETS, "dates": [], "builtAt": None}


def write_meta(meta):
    os.makedirs(INDEX_DIR, exist_ok=True)
    meta["builtAt"] = datetime.datetime.now().isoformat(timespec="seconds")
    tmp = META + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    os.replace(tmp, META)


def slim(app):
    """裁出 `_build_app_history` 真正读的六字段，字段名保持不变。

    🔴 `appear` 必须保留**全部**三元组与原始顺序：`_build_app_history` 里
       `charts["c_t"] = rank` 是「后者覆盖前者」，`_normalize` 已按 rank
       升序排好，去重或重排都会改变 charts 的值。
    🔴 `countries` 必须是完整集合：summary.countries 是所有日期的并集。
    """
    return {
        "name": app.get("name"),
        "category": app.get("category"),
        "isWatch": bool(app.get("isWatch", False)),
        "bestRank": app.get("bestRank"),
        # 🔴 必须保持 dict 结构与 `_normalize` 后的 apps 完全一致：
        #    `_build_app_history` 里是 `ap.get("c")/ap.get("t")/ap.get("rank")`，
        #    存成 [c,t,rank] 三元组会直接 AttributeError。组装逻辑一字不改。
        "appear": [{"c": x.get("c"), "t": x.get("t"), "rank": x.get("rank")}
                   for x in (app.get("appear") or [])],
        "countries": list(app.get("countries") or []),
    }


def build_day(date):
    """取某日的六字段记录，按桶分组。异常直接抛出（该日不写 meta）。"""
    apps, _meta, _seg = srv.load_data(date, with_chart_stats=False)
    by_bucket = defaultdict(list)
    for a in apps:
        rec = {"id": a["id"], "d": date}
        rec.update(slim(a))
        by_bucket[bucket_name(a["id"])].append(
            json.dumps(rec, ensure_ascii=False, separators=(",", ":")))
    return by_bucket


def append_day(date, by_bucket):
    os.makedirs(INDEX_DIR, exist_ok=True)
    for fname, lines in by_bucket.items():
        with open(os.path.join(INDEX_DIR, fname), "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    return sum(len(v) for v in by_bucket.values())


def read_bucket(path):
    """读单个桶 → {date: {app_id: rec}}。重复 (id,d) 由后者覆盖（幂等）。"""
    out = defaultdict(dict)
    p = path
    if not os.path.exists(p):
        return out
    with open(p, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            out[r["d"]][str(r["id"])] = r
    return out


def status():
    meta = load_meta()
    dates = sorted(set(srv.available_dates()))
    covered = set(meta.get("dates") or [])
    size = 0
    if os.path.isdir(INDEX_DIR):
        for fn in os.listdir(INDEX_DIR):
            if fn.startswith("bucket_") and fn.endswith(".jsonl"):
                size += os.path.getsize(os.path.join(INDEX_DIR, fn))
    return {
        "availableDates": len(dates),
        "indexedDates": len(covered),
        "missingDates": [d for d in dates if d not in covered][:8],
        "buckets": len([f for f in os.listdir(INDEX_DIR)
                        if f.startswith("bucket_")]) if os.path.isdir(INDEX_DIR) else 0,
        "bytes": size,
        "meta": META,
    }


def run(dates, label):
    meta = load_meta()
    done = set(meta.get("dates") or [])
    todo = [d for d in dates if d not in done]
    if not todo:
        print("[%s] 索引已是最新，无需写入（%d 天已覆盖）" % (label, len(done)))
        return 0
    try:
        import io_guard
        est = io_guard.estimate(reads_per_iter=189, iterations=len(todo))
        print("[%s] IO 预估：%d 次段读 ≈ %.1f MB（%d 天）"
              % (label, est["total_reads"], est["total_bytes"] / 1048576, len(todo)))
    except Exception:
        pass
    total = 0
    for i, d in enumerate(todo, 1):
        t0 = time.time()
        by_bucket = build_day(d)
        n = append_day(d, by_bucket)
        done.add(d)
        meta["dates"] = sorted(done)
        write_meta(meta)                       # 先落盘再记账，中途失败可续跑
        total += n
        print("  [%d/%d] %s  apps=%d  %.1fs" % (i, len(todo), d, n, time.time() - t0),
              flush=True)
        if len(todo) > 1 and i < len(todo):
            time.sleep(THROTTLE_SEC)
    print("[%s] 完成：新增 %d 天 / %d 条记录，累计 %d 天" % (label, len(todo), total, len(done)))
    return 0


def verify(app_id):
    """索引路径 vs 原快照路径逐字段比对（服务器上的硬证据）。"""
    dates = sorted(set(srv.available_dates()))
    fast = srv._build_app_history(app_id, dates_asc=dates)
    slow = srv._build_app_history_slow(app_id, dates_asc=dates)
    if fast == slow:
        print("EQUIVALENT  app=%s  dates=%d  timeline=%d"
              % (app_id, len(dates), len((fast or {}).get("timeline") or [])))
        return 0
    print("MISMATCH  app=%s" % app_id)
    f, s = fast or {}, slow or {}
    for k in ("app", "summary", "timeline"):
        if f.get(k) != s.get(k):
            print("  diff in", k)
            if k == "timeline":
                ft, stt = f.get(k) or [], s.get(k) or []
                for i, (x, y) in enumerate(zip(ft, stt)):
                    if x != y:
                        print("    first diff at", i, "fast=", x, "slow=", y)
                        break
                print("    len fast/slow =", len(ft), len(stt))
            else:
                print("    fast=", str(f.get(k))[:300])
                print("    slow=", str(s.get(k))[:300])
    return 1


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--daily", action="store_true", help="补最新一个采集日（cron 用）")
    g.add_argument("--backfill", action="store_true", help="一次性全量补建（低峰串行跑）")
    g.add_argument("--status", action="store_true", help="只读：打印索引覆盖情况")
    g.add_argument("--verify", metavar="APP_ID", help="索引 vs 原路径逐字段等价性验证")
    ap.add_argument("--date", help="配合 --daily 指定日期（YYYY-MM-DD）")
    args = ap.parse_args()

    if args.status:
        print(json.dumps(status(), ensure_ascii=False, indent=1))
        return 0
    if args.verify:
        return verify(args.verify)

    dates = sorted(set(srv.available_dates()))
    if not dates:
        print("无可用采集日，索引未构建", file=sys.stderr)
        return 1
    if args.daily:
        d = args.date or dates[-1]
        if d not in dates:
            print("指定日期不在采集日历中：%s" % d, file=sys.stderr)
            return 1
        return run([d], "daily")
    # backfill：一次性受控任务，外层必须 ionice -c3 nice -n15
    print("🔴 --backfill 是一次性重任务：确认已用 ionice -c 3 nice -n 15 "
          "且 ps 无残留重进程。", flush=True)
    return run(dates, "backfill")


if __name__ == "__main__":
    sys.exit(main())
