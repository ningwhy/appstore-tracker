"""archive_blueocean.py —— 归档蓝海带每日产物（带数据日），供事后差分。

🔴 为什么需要（2026-11-29）
--------------------------------------------------------------------------------
11-29 发现蓝海带入带数从 6 掉到 2，追查发现是**口径漂移**（price 币种每天变）。
但当时**没有历史归档** → 只能靠服务器上的残留产物和 cron.log 反推，
11-27/11-28 的 scored 是 11-27 那次手动跑时顺手存的，11-28 完全没有。

→ 从此每天归档一份：
    data/blueocean_hist/scored_<数据日>.json     ← emergence_scored 副本
    data/blueocean_hist/band_<数据日>.json       ← blueocean_band 副本
    data/blueocean_hist/watch_<数据日>.json      ← device_watch 副本
这样任何时候都能做「两期差分」，且**归档带数据日**，不会张冠李戴。

🔴 归档必须与产物**同一轮**写入：不能在管线跑完后单独归档（会拿到别的日期的残留）。

用法：
    python3 archive_blueocean.py --date 2026-11-30
    python3 archive_blueocean.py --latest          # 用当前产物的 dataDate
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
HIST_DIR = os.path.join(BASE, "data", "blueocean_hist")

SOURCES = {
    "scored": "emergence_scored.json",
    "band": "blueocean_band.json",
    "watch": "device_watch.json",
}


def archive(data_date: str, base=BASE, hist_dir=None) -> list:
    """归档某数据日的产物，返回实际写入的文件列表。"""
    hist_dir = hist_dir or os.path.join(base, "data", "blueocean_hist")
    os.makedirs(hist_dir, exist_ok=True)
    written = []
    for kind, fname in SOURCES.items():
        src = os.path.join(base, fname)
        if not os.path.exists(src):
            print(f"  ! {fname} 不存在，跳过")
            continue
        try:
            with open(src, encoding="utf-8") as f:
                doc = json.load(f)
        except Exception as e:
            print(f"  ! {fname} 解析失败：{e}")
            continue
        # 🔴 校验数据日一致：归档文件名必须与内容的数据日一致，
        #    否则会出现「11-30 的文件里装着 11-29 的数据」这种张冠李戴。
        inner = doc.get("dataDate")
        if kind == "watch":
            # device_watch 是历史序列，取最后一条的数据日
            hist = doc.get("history") or []
            inner = (hist[-1].get("date") if hist else None)
        if inner and data_date and not str(inner).endswith(str(data_date)[-5:]):
            print(f"  ! {fname} 的数据日 {inner} ≠ 目标 {data_date} → 跳过（防张冠李戴）")
            continue
        dst = os.path.join(hist_dir, f"{kind}_{data_date}.json")
        with open(dst, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
        written.append(dst)
        print(f"  ✓ {os.path.basename(dst)}")
    return written


def latest_date(base=BASE) -> str:
    """当前 emergence_scored 的数据日。"""
    p = os.path.join(base, "emergence_scored.json")
    with open(p, encoding="utf-8") as f:
        return json.load(f).get("dataDate")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="数据日 YYYY-MM-DD（默认取当前产物的 dataDate）")
    ap.add_argument("--latest", action="store_true")
    args = ap.parse_args()

    d = args.date
    if not d or args.latest:
        d = latest_date()
    if not d:
        print("无法确定数据日")
        sys.exit(1)
    print(f"归档数据日 {d} → {os.path.join(BASE, 'data', 'blueocean_hist')}")
    w = archive(d)
    print(f"已归档 {len(w)} 个文件")


if __name__ == "__main__":
    main()
