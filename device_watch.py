"""device_watch.py —— 全市场「设备形态原生 App」潮汐监控。

🔴 为什么需要它（2026-11-29，D3 落地）
--------------------------------------------------------------------------------
11-27 的一次性探针发现：iPhone Duo（2026-09-10 发布）原生 App 潮已经成型 ——
6713 个 App 中 37 个明确写 "iPhone Duo"，头部 5 个全部在大市场付费榜前列。

但那是一次性动作。本脚本把这件事变成**每日自动产出**：
  · 扫**全量在榜 App**（不是只扫 emergence 主池 —— 主池只有 40 个，看不到潮的规模）
  · 用 device_tags.extract() 从描述原文提标签
  · 输出 data/device_watch.json：按数据日的标签计数 + 明细
  · 与前一日对比，输出新增/退潮，**每天能看出潮在扩还是在缩**

🔴 与 emergence 主池的关系
--------------------------------------------------------------------------------
emergence 主池 = 「新涌现机会」= 每天 40 个左右的新进榜 App。
device_watch = 「设备形态潮」= 全量在榜 App 里的某一类，可能是老品（TypeDraw
上架 40 天了，但它仍是 Duo 潮的头部）。
→ 两个口径不能混用，也不能互相推导。

🔴 内存铁律（MEMORY：内存是头号杀手）
--------------------------------------------------------------------------------
扫描 63 国 × 3 榜 = 189 个快照文件。绝不能一次 json.load 全部。
做法：逐文件流式处理，每读一个文件就把它从内存里丢掉，只保留
{app_id: {tags, 段数, 大市场名次}} 的紧凑记录。

用法：
  python3 device_watch.py --date 2026-11-27 --out data/device_watch.json
  python3 device_watch.py --date latest --append   # 追加进历史序列
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys
from collections import Counter

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import device_tags as DT  # noqa: E402
import market_tiers  # noqa: E402

DATA = os.path.join(BASE, "data")
BIG = set(market_tiers.TIERS[0]["ccs"].keys()) | set(market_tiers.TIERS[1]["ccs"].keys())
SNAP_RE = re.compile(r"snapshot_(.+?)_(free|paid|grossing)_(\d{8})_(\d{6})\.json$")


def find_snapshots(date_compact: str) -> list:
    return sorted(glob.glob(os.path.join(DATA, f"snapshot_*_{date_compact}_*.json")))


def load_lookup_descriptions(data_date: str) -> dict:
    """读 lookup，只留 {app_id: (description, trackName)}。"""
    path = os.path.join(DATA, f"lookup_{data_date}.json")
    if not os.path.exists(path):
        cands = sorted(glob.glob(os.path.join(DATA, "lookup_*.json")))
        cands = [c for c in cands
                 if len(os.path.basename(c)) == len("lookup_2026-09-20.json")
                 and os.path.basename(c)[7:17] <= (data_date or "")]
        path = cands[-1] if cands else None
    if not path or not os.path.exists(path):
        return {}
    try:
        raw = json.load(open(path, encoding="utf-8"))
    except Exception:
        return {}
    out = {}
    if isinstance(raw, dict):
        for aid, v in raw.items():
            if isinstance(v, dict):
                out[str(aid)] = (v.get("description") or "", v.get("trackName") or "")
    return out


def scan_day(date_compact: str, lookup_desc: dict) -> dict:
    """扫某天全量快照 → 设备形态标签统计 + 明细。

    🔴 内存：逐文件处理，只保留紧凑记录。
    """
    files = find_snapshots(date_compact)
    if not files:
        raise SystemExit(f"没有找到 {date_compact} 的快照文件")

    # {app_id: {"tags": set, "segs": int, "big": {cc: rank}, "best": int, "name": str}}
    info = {}
    n_files = 0
    for f in files:
        try:
            d = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        rows = d.get("charts") if isinstance(d, dict) else d
        m = SNAP_RE.match(os.path.basename(f))
        cc = m.group(1) if m else ""
        for row in rows or []:
            aid = str(row.get("app_id") or row.get("id") or "")
            if not aid:
                continue
            rk = row.get("rank")
            if isinstance(rk, dict):
                rk = min((v for v in rk.values() if isinstance(v, int)), default=None)
            rec = info.get(aid)
            if rec is None:
                rec = info[aid] = {"segs": 0, "big": {}, "best": 999, "name": row.get("name") or ""}
            rec["segs"] += 1
            if isinstance(rk, int) and rk > 0:
                if rk < rec["best"]:
                    rec["best"] = rk
                if cc in BIG:
                    cur = rec["big"].get(cc)
                    if cur is None or rk < cur:
                        rec["big"][cc] = rk
        del d, rows
        n_files += 1

    # 打标
    tag_counts = Counter()
    tagged = {}
    for aid, rec in info.items():
        pair = lookup_desc.get(aid)
        if not pair:
            continue
        tags = DT.tag_list(pair[0], pair[1])
        if not tags:
            continue
        for t in tags:
            tag_counts[t] += 1
        tagged[aid] = {
            "name": rec["name"],
            "tags": tags,
            "segs": rec["segs"],
            "bigNcc": len(rec["big"]),
            "best": rec["best"] if rec["best"] < 999 else None,
            "bigRanks": dict(sorted(rec["big"].items(), key=lambda x: x[1])),
        }

    native = {a: v for a, v in tagged.items()
              if any(t in ("duo", "foldable", "hinge", "inner_display", "cover_display")
                     for t in v["tags"])}
    devs = set()
    for aid, v in native.items():
        pair = lookup_desc.get(aid)
        if pair:
            devs.add(pair[1])
    return {
        "date": f"{date_compact[4:6]}-{date_compact[6:8]}",
        "dateCompact": date_compact,
        "filesScanned": n_files,
        "appsOnChart": len(info),
        "tagCounts": dict(tag_counts),
        "deviceNative": len(native),
        "deviceNativeDevs": len(devs),
        "deviceNativeBig": sum(1 for v in native.values() if v["bigNcc"] > 0),
        "items": sorted(native.values(), key=lambda x: (-x["bigNcc"], -x["segs"])),
    }


def load_history(path: str) -> dict:
    try:
        return json.load(open(path, encoding="utf-8"))
    except Exception:
        return {"history": []}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="latest", help="YYYY-MM-DD / YYYYMMDD / latest")
    ap.add_argument("--out", default=os.path.join(DATA, "device_watch.json"))
    ap.add_argument("--append", action="store_true", help="追加到历史序列")
    args = ap.parse_args()

    if args.date == "latest":
        cands = sorted(glob.glob(os.path.join(DATA, "snapshot_*.json")),
                       key=os.path.getmtime)
        compact = ""
        for f in reversed(cands):
            m = SNAP_RE.match(os.path.basename(f))
            if m:
                compact = m.group(3)
                break
        if not compact:
            raise SystemExit("找不到任何快照")
    else:
        compact = args.date.replace("-", "")
    # 🔴 日期格式：lookup 文件名是 lookup_YYYY-MM-DD.json（10 位）。
    #    compact 是 YYYYMMDD（8 位）→ 必须补全年份，不能只取 MM-DD。
    if len(compact) != 8:
        raise SystemExit(f"日期格式错：{args.date}")
    data_date = f"{compact[0:4]}-{compact[4:6]}-{compact[6:8]}"

    lookup_desc = load_lookup_descriptions(data_date)
    if not lookup_desc:
        print(f"⚠ 没有 lookup_{data_date}.json，标签会全部为空", flush=True)

    result = scan_day(compact, lookup_desc)
    result["lookupAvailable"] = bool(lookup_desc)

    # 🔴 与前一日对比 → 潮在扩还是在缩
    hist = load_history(args.out)
    series = hist.get("history") or []
    prev = None
    for h in series:
        if h.get("dateCompact") < result["dateCompact"]:
            prev = h
    if prev:
        result["delta"] = {
            "deviceNative": result["deviceNative"] - prev.get("deviceNative", 0),
            "deviceNativeBig": result["deviceNativeBig"] - prev.get("deviceNativeBig", 0),
            "prevDate": prev.get("date"),
            "prevNative": prev.get("deviceNative"),
        }

    if args.append:
        series = [h for h in series if h.get("dateCompact") != result["dateCompact"]]
        series.append(result)
        series.sort(key=lambda x: x["dateCompact"])
        hist = {"generator": "device_watch.py",
                "tags": list(DT.TAGS),
                "history": series[-90:]}
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(hist, f, ensure_ascii=False, indent=1)
    else:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=1)

    d = result.get("delta") or {}
    print(f"数据日 {result['date']}｜扫描 {result['filesScanned']} 段 / "
          f"在榜 {result['appsOnChart']} App")
    print(f"设备形态原生 App: {result['deviceNative']}（开发者 {result['deviceNativeDevs']}）"
          f"｜其中命中大市场 {result['deviceNativeBig']}")
    print(f"标签分布: {result['tagCounts']}")
    if d:
        print(f"较 {d.get('prevDate')}：原生 {d.get('prevNative')} → {result['deviceNative']} "
              f"（{d.get('deviceNative'):+d}）｜大市场命中 "
              f"{d.get('deviceNativeBig'):+d}")
    print("→ " + args.out)


if __name__ == "__main__":
    main()
