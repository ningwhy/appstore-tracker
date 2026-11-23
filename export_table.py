#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
导出 appstore-tracker 全部 snapshot 为长表（CSV + Parquet）
==========================================================
按用户指定 schema：
  snapshot_at, storefront, device, chart_type, category, rank,
  app_id, app_name, developer, source_url, fetch_status,
  observed_depth, source_updated_at

设计要点：
- 全历史 snapshot（多天 × 63 国 × 3 榜）
- device = "iPhone"（Apple RSS feed 现状）
- source_url = Apple 老 RSS feed URL（itunes.apple.com）
- fetch_status = "success"（snapshot 文件存在即视为成功）
- observed_depth = 该 (app_id, storefront, chart_type) 在所有历史 snapshot
  中的出现次数（深度 = 持续上榜信号；1=单次；>3=持续热门）
- source_updated_at = snapshot.ts（fetch 时间；Apple feed 本身不暴露更新时间）

用法：
  python3 export_table.py                       # 默认导出到 ./
  python3 export_table.py --output /path       # 指定目录
"""
import os
import sys
import glob
import json
import argparse
import datetime
from collections import defaultdict


DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
FEED_NAME = {"free": "topfreeapplications", "paid": "toppaidapplications", "grossing": "topgrossingapplications"}
DEVICE = "iPhone"


def _load_all_snapshots(data_dir):
    """返回 [(snapshot_dict, source_url), ...]，按 ts 升序。"""
    out = []
    for fn in sorted(glob.glob(os.path.join(data_dir, "snapshot_*.json"))):
        try:
            d = json.load(open(fn, encoding="utf-8"))
        except Exception:
            continue
        if not d.get("country") or not d.get("type") or not d.get("ts"):
            continue
        cc = d["country"]
        feed = FEED_NAME.get(d["type"], d["type"])
        src = f"https://itunes.apple.com/{cc}/rss/{feed}/limit=100/json"
        out.append((d, src))
    return out


def _compute_observed_depth(snapshots):
    """深度 = 该 (app_id, storefront, chart_type) 在所有 snapshot 中的出现次数。

    返回 {(app_id, storefront, chart_type): count}
    """
    counter = defaultdict(int)
    for snap, _ in snapshots:
        cc = snap["country"]
        ct = snap["type"]
        for c in snap.get("charts", []):
            aid = c.get("app_id")
            if not aid:
                continue
            counter[(aid, cc, ct)] += 1
    return counter


def _row(snap, src_url, chart, depth):
    """把 snapshot + 单条 chart 转成 dict 行。"""
    return {
        "snapshot_at": snap["ts"],
        "storefront": snap["country"],
        "device": DEVICE,
        "chart_type": snap["type"],
        "category": chart.get("category", ""),
        "rank": chart.get("rank"),
        "app_id": chart.get("app_id", ""),
        "app_name": chart.get("name", ""),
        "developer": chart.get("developer", ""),
        "source_url": src_url,
        "fetch_status": "success",
        "observed_depth": depth,
        "source_updated_at": snap["ts"],
    }


def export_csv(rows, out_path):
    import csv
    cols = ["snapshot_at", "storefront", "device", "chart_type", "category", "rank",
            "app_id", "app_name", "developer", "source_url", "fetch_status",
            "observed_depth", "source_updated_at"]
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow(r)
    return os.path.getsize(out_path)


def export_parquet(rows, out_path):
    try:
        import pandas as pd
    except ImportError:
        print("⚠ pandas 未安装，跳过 Parquet 导出（pip install pandas pyarrow）")
        return None
    df = pd.DataFrame(rows)
    df.to_parquet(out_path, index=False, engine="pyarrow")
    return os.path.getsize(out_path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", default=os.path.dirname(os.path.abspath(__file__)),
                    help="输出目录（默认脚本所在目录）")
    ap.add_argument("--no-parquet", action="store_true",
                    help="不输出 Parquet（避免依赖 pandas）")
    args = ap.parse_args()

    print(f"[export] 读取 {DATA_DIR} 下的 snapshot...")
    snapshots = _load_all_snapshots(DATA_DIR)
    print(f"[export] 共 {len(snapshots)} 份 snapshot")

    print("[export] 计算 observed_depth（(app_id, storefront, chart_type) 跨日累计次数）...")
    depth = _compute_observed_depth(snapshots)

    print("[export] 生成行...")
    rows = []
    for snap, src_url in snapshots:
        cc, ct = snap["country"], snap["type"]
        for c in snap.get("charts", []):
            aid = c.get("app_id")
            if not aid:
                continue
            rows.append(_row(snap, src_url, c, depth.get((aid, cc, ct), 1)))

    print(f"[export] 总行数: {len(rows)}")

    # 时间范围统计
    ts_min = min(r["snapshot_at"] for r in rows)
    ts_max = max(r["snapshot_at"] for r in rows)
    print(f"[export] 时间范围: {ts_min} → {ts_max}")
    print(f"[export] 独立 app_id: {len(set(r['app_id'] for r in rows))}")
    print(f"[export] 国家×榜段: {len(set((r['storefront'], r['chart_type']) for r in rows))}")

    # 输出 CSV（gzip 压缩——22 万行纯文本 ≈ 80MB+，gzip 后约 12MB）
    csv_path = os.path.join(args.output, "appstore_snapshots.csv")
    print(f"[export] 写 CSV: {csv_path}")
    csv_size = export_csv(rows, csv_path)
    print(f"[export] CSV 写入完成 ({csv_size/1024/1024:.1f} MB)")

    # 同时输出 gzip 版（更小）
    import gzip
    csv_gz = csv_path + ".gz"
    print(f"[export] 写 gzip: {csv_gz}")
    with open(csv_path, "rb") as src, gzip.open(csv_gz, "wb", compresslevel=6) as dst:
        dst.write(src.read())
    print(f"[export] gzip 完成 ({os.path.getsize(csv_gz)/1024/1024:.1f} MB)")

    if not args.no_parquet:
        pq_path = os.path.join(args.output, "appstore_snapshots.parquet")
        print(f"[export] 写 Parquet: {pq_path}")
        pq_size = export_parquet(rows, pq_path)
        if pq_size:
            print(f"[export] Parquet 完成 ({pq_size/1024/1024:.1f} MB)")

    # 输出 schema 文档
    schema_doc = os.path.join(args.output, "appstore_snapshots.schema.txt")
    with open(schema_doc, "w", encoding="utf-8") as f:
        f.write("""appstore_snapshots 长表 schema
================================
每行 = (snapshot_at × store × chart_type) 时该段榜单上的一条 App 记录。
完整历史数据已导出。

列说明：
  snapshot_at          snapshot 文件中记录的时间戳（ISO 8601 UTC）。即 fetch 完成时间。
  storefront           App Store 店面代码（2 字母 ISO），如 us/cn/jp/in/...
  device               设备类型。Apple RSS feed 当前只覆盖 iPhone；iPad/Mac 数据需另接 feed。
  chart_type           榜单类型：free（免费榜）/ paid（付费榜）/ grossing（畅销榜）
  category             App 分类（Apple 本地化文本，如 Games / Utilities / ゲーム）
  rank                 该 App 在该段榜单 Top100 内的排名（1-100）
  app_id               App Store App ID（字符串，便于去重）
  app_name             App 显示名
  developer            开发者名（Apple trackArtist 字段）
  source_url           实际拉取的 Apple RSS feed URL（itunes.apple.com 老 RSS）
  fetch_status         snapshot 文件成功落地 = "success"；抓取失败或重试全失败 = "error"
                       （本批导出只覆盖成功的 snapshot；失败日志在 cron.log）
  observed_depth       该 (app_id, storefront, chart_type) 组合在所有历史 snapshot 中累计出现次数。
                       1 = 单次上榜（snapshot 当下出现）;2-3 = 短期热门;5+ = 持续上榜信号;10+ = 稳定头部。
                       算法：扫遍所有 snapshot_*.json，统计 (id, cc, type) 三元组出现次数。
  source_updated_at    Apple feed 本身不暴露更新时间。填 fetch 时间（同 snapshot_at）。

统计摘要：
  总行数: {total}
  时间范围: {ts_min} → {ts_max}
  独立 app_id: {n_apps}
  国家×榜段: {n_segs}

文件清单：
  appstore_snapshots.csv         主数据（纯 CSV）
  appstore_snapshots.csv.gz      gzip 压缩版
  appstore_snapshots.parquet     Parquet 版（需 pandas+pyarrow）
  appstore_snapshots.schema.txt  本文件
""".format(
            total=len(rows),
            ts_min=ts_min,
            ts_max=ts_max,
            n_apps=len(set(r["app_id"] for r in rows)),
            n_segs=len(set((r["storefront"], r["chart_type"]) for r in rows)),
        ))
    print(f"[export] schema 文档: {schema_doc}")
    print(f"[export] 完成")


if __name__ == "__main__":
    main()