#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""第二阶段：对新涌现候选做**逐日核验**，识别真扩散 vs 补采伪扩散。

🔴🔴 为什么必须有第二阶段（11-25 实测踩坑）
─────────────────────────────────────────────────────────────
第一阶段（scan_new_emergence.py）用 API 的 new_kind 粒度筛，结果里混着两类：
  A. 真扩散 —— App 这几天真的在**新增国家**上榜（如 Tidy Room! 4 天从 1 国到 37 国）
  B. 补采伪扩散 —— 11-22 采集扩到 63 国后，**所有老品**一次性在所有国家
                  「首次入档」，marketFirstToday 全部误报为「新市场首登」。
     实测证据：Sled Surfers / Coin Master / Angry Birds 2 等
     chartDays=91（= 采集历史全量），却被标成 market 首登。

🔴 唯一可靠的判据 = **逐日差分**：
   今天在榜的国家集合 ⊃ 昨天在榜的国家集合 → 新增的国家 = 真扩散。
   采集扩容不会让老品「昨天不在、今天在」，因为它昨天也在（只是当时没采到那个国）。

⚠️ 但逐日差分有反向陷阱：扩容日当天，老品在**新采的国家**上「昨天没数据」。
   → 判据必须是：**该国在扩容前有采集历史**（老国）才能算真扩散。
   → 实操：用「昨天的 appear」做差集；若昨天该 App 在该国**有数据但不在榜**，
      才是真掉榜/真新进。

运行：python3 verify_diffusion.py --candidates /tmp/emergence_10d_v3.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import market_tiers  # noqa: E402

API_BASE = os.environ.get("APPSTORE_API_BASE", "https://opening.yan.pub").rstrip("/")
API_KEY = os.environ.get("APPSTORE_API_KEY", "")
HTTP_TIMEOUT = 180

# 🔴 采集扩容日：这一天的「新增国家」不可信（当天全量首次入档）
COLLECTION_EXPANSION_DAYS = {"2026-11-21"}


def _api_key() -> str:
    global API_KEY
    if API_KEY:
        return API_KEY
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "api_keys.txt")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            API_KEY = f.read().strip()
    if not API_KEY:
        raise SystemExit("未配置 API Key")
    return API_KEY


def api(path: str, params: dict | None = None):
    url = API_BASE + path
    if params:
        clean = {k: v for k, v in params.items() if v not in (None, "", [], 0)}
        if clean:
            url += "?" + urllib.parse.urlencode(clean, doseq=True)
    req = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {_api_key()}",
        "Accept": "application/json",
        "User-Agent": "appstore-tracker-verify/1.0",
    })
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as r:
        payload = json.loads(r.read().decode("utf-8"))
    if isinstance(payload, dict):
        if not payload.get("ok", True):
            raise RuntimeError(f"API 错误：{payload.get('error')}")
        return payload.get("data")
    return payload


def fetch_day_index(data_date: str) -> dict:
    """拉某天全量在榜 App 的 (国家集合) 索引。

    🔴 /api/raw 的 limit 上限是 2000（超过会 400）→ 必须按
       game × chart 拆成 6 次请求才能覆盖全量 6694 个 App。
    🔴 内存：只留 app_id → {ccs:set}，不保留完整 app 对象。
    """
    idx: dict = {}
    for game in ("game", "nongame"):
        for chart in ("free", "paid", "grossing"):
            try:
                apps = api("/api/raw", {
                    "game": game, "chart": chart, "data_date": data_date, "limit": 2000,
                }) or []
            except Exception as e:
                print(f"    ! {data_date} {game}/{chart} 失败：{e}", flush=True)
                continue
            for a in apps:
                aid = str(a.get("id"))
                ccs = {ap.get("c") for ap in (a.get("appear") or []) if ap.get("c")}
                segs = {(ap.get("c"), ap.get("t")) for ap in (a.get("appear") or [])
                        if ap.get("c") and ap.get("t")}
                rec = idx.get(aid)
                if rec is None:
                    idx[aid] = {"ccs": set(ccs), "segs": len(segs)}
                else:
                    rec["ccs"] |= ccs
                    rec["segs"] = max(rec["segs"], len(segs))
            del apps
    return idx


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidates", default="/tmp/emergence_10d_v3.json")
    ap.add_argument("--out", default="/tmp/emergence_verified.json")
    ap.add_argument("--min-live", type=int, default=3,
                    help="当日在榜国家数下限（生产门槛）")
    ap.add_argument("--days", type=int, default=10)
    args = ap.parse_args()

    src = json.load(open(args.candidates, encoding="utf-8"))
    meta = api("/api/meta")
    latest = meta["data_date"]
    all_dates = set(meta.get("available_dates") or [])
    end = date.fromisoformat(latest)

    # 🔴 只核验第一阶段过门槛的候选
    cands = [c for c in src["candidates"]
             if c.get("pass") and c.get("liveNcc", 0) >= args.min_live]
    print(f"待核验候选 {len(cands)} 个（数据日 {latest}）")

    # 🔴 逐日建全量索引（每天 6 次请求）
    window = []
    for k in range(args.days):
        d = (end - timedelta(days=k)).isoformat()
        if d in all_dates:
            window.append(d)
    window = sorted(window)
    day_index: dict = {}
    for d in window:
        day_index[d] = fetch_day_index(d)
        print(f"  索引 {d}: {len(day_index[d])} 个 App", flush=True)

    big = set(market_tiers.TIERS[0]["ccs"].keys()) | set(market_tiers.TIERS[1]["ccs"].keys())
    results = []
    for c in cands:
        aid = str(c["id"])
        daily = {}
        for d in window:
            rec = day_index[d].get(aid)
            daily[d] = {
                "ccs": sorted(rec["ccs"]) if rec else [],
                "segs": rec["segs"] if rec else 0,
                "present": rec is not None,
            }
        today = daily.get(latest) or {"ccs": [], "segs": 0, "present": False}
        prev_days = sorted(d for d in daily if d < latest)

        # 🔴 真扩散：逐日新增的国家（排除扩容日当天）
        new_cc_events = []
        prev = None
        for d in window:
            cur = set(daily[d]["ccs"])
            if prev is not None:
                added = sorted(cur - prev)
                if added and d not in COLLECTION_EXPANSION_DAYS:
                    new_cc_events.append({"date": d, "added": added, "n": len(added)})
            prev = cur
        total_added = sum(e["n"] for e in new_cc_events)

        yest = prev_days[-1] if prev_days else None
        y_added_ccs = sorted(set(today["ccs"]) - set(daily[yest]["ccs"])) if yest else []
        y_added = len(y_added_ccs)

        # 🔴 基线日选择：采集扩容前的最后一天（实测 11-21 从 ~3100 跳到 5979）。
        #    用「窗口首日」当基线是错的 —— 首日覆盖最小，growth 会虚高。
        #    基线必须是扩容前最后一个完整采集日，才能量出「扩容后新增了什么」。
        pre_expansion = [d for d in window if d not in COLLECTION_EXPANSION_DAYS
                         and d < min(COLLECTION_EXPANSION_DAYS)]
        base_day = pre_expansion[-1] if pre_expansion else window[0]
        base_n = len(daily[base_day]["ccs"])
        growth_after_base = len(today["ccs"]) - base_n
        first_day = window[0]
        first_n = len(daily[first_day]["ccs"])
        # 扩容日当天新增的国家 = 伪扩散（一次性补采）
        expansion_added = []
        if "2026-11-21" in daily:
            expansion_added = sorted(set(daily["2026-11-21"]["ccs"]) - set(daily[base_day]["ccs"]))

        # 🔴🔴 关键：真扩散必须发生在**采集面稳定之后**。
        #    实测采集面：11-16~11-20 每天 ~3100 个 App（17 国口径）
        #                11-21 起 ~6000 个 App（63 国口径）
        #    → 11-21 当天的新增全是「补采」，不是「扩散」。
        #    → 11-21 之后（11-22~11-25）的新增才可能是真扩散。
        #    判据 = 扩容后窗口内累计新增国家数 ≥ 3。
        post = [d for d in window if d > "2026-11-21"]
        post_events = [e for e in new_cc_events if e["date"] > "2026-11-21"]
        post_added = sum(e["n"] for e in post_events)
        post_added_ccs = sorted({c for e in post_events for c in e["added"]})

        r = dict(c)
        r["verify"] = {
            "daily": daily,
            "liveNcc": len(today["ccs"]),
            "liveSegs": today["segs"],
            "newCcEvents": new_cc_events,
            "totalAddedCcs": total_added,
            "postExpansionAddedCcs": post_added,
            "postExpansionAddedList": post_added_ccs,
            "postExpansionEvents": post_events,
            "yesterdayAddedCcs": y_added_ccs,
            "yesterdayAddedN": y_added,
            "baseDay": base_day,
            "baseDayNcc": base_n,
            "firstDay": first_day,
            "firstDayNcc": first_n,
            "growthAfterBase": growth_after_base,
            "expansionAddedCcs": expansion_added,
            # 🔴 真扩散 = 采集面稳定后（11-21 之后）新增国家数 ≥ 3
            "isRealDiffusion": post_added >= 3,
            # 🔴 补采特征：扩容日一次性补齐，之后零增长
            "looksBackfill": (growth_after_base <= 1 and base_n >= 10
                              and (c.get("chartDays") or 0) >= 60),
        }
        results.append(r)
    # 🔴 内存：索引用完即释放
    day_index.clear()

    out = {
        "dataDate": latest,
        "window": window,
        "total": len(results),
        "realDiffusion": [r for r in results if r["verify"]["isRealDiffusion"]],
        "backfillLookalike": [r for r in results if r["verify"]["looksBackfill"]],
        "all": results,
    }
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"\n真扩散 {len(out['realDiffusion'])}｜补采疑似 {len(out['backfillLookalike'])}"
          f"｜总核验 {len(results)}\n→ {args.out}")


if __name__ == "__main__":
    main()
