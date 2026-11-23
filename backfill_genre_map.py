#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""补齐 genre_map.json —— 把「站点页面在用、但 lookup 从未抓过」的 App 纳入映射
================================================================================
🔴 11-22 为什么需要这个（实测数据）：
   全站二级分类筛选器靠 genre_map.json（appid → 细分类）。
   但 genre_map 只覆盖 build_app_media.py 扫到的 lookup 缓存里的 App：

       report_fragments      命中 1597/1612  = 99.1%
       true_opportunity_data 命中   2/243    =  0.8%   ← 几乎全缺
       social_breakout_data  命中   0/4      =  0.0%   ← 全缺

   原因：true_opportunity / social_breakout 的候选来自**回测/信号池**，
   它们的 appid 从未进过 lookup 缓存 → 筛选器在这些页面上形同虚设
   （用户点「财务」筛不出东西，且页面分类列也全空）。

🔴 本脚本做什么：
   1. 扫描全站页面产物（fragments + data json），抽出所有出现的 appid
   2. 减去 genre_map 已有的 → 得到缺失清单
   3. 对缺失清单批量调 iTunes lookup，**只取 genres 字段**
   4. 按 genre_taxonomy.secondary_genre 的唯一口径算出细分类
   5. 合并回 genre_map.json（**只增不改**，已有条目不动 → 输出向后兼容）

🔴 为什么只取 genres、不取其他字段：
   MEMORY 已定：lookup 的 userRatingCount 不可信（写死 country=us，
   数千万量级错误）。但 **genres 字段是可靠的**（分类树与国区无关）。
   本脚本**只写 genres 派生的分类**，绝不碰 rating/pricing 相关字段。

🔴 为什么不用 appstore_feed.lookup()：
   它写死 country="us"，且返回整条 meta（体积大）。这里自己发请求，
   只留 genres，避免把不可信字段带进产物。

用法：
    python3 backfill_genre_map.py            # 补齐并写回 genre_map.json
    python3 backfill_genre_map.py --dry-run  # 只报告不写
"""
import json
import os
import re
import sys
import glob
import time
import urllib.request
import urllib.error

BASE = os.path.dirname(os.path.abspath(__file__))
GENRE_MAP = os.path.join(BASE, "genre_map.json")
LOOKUP_URL = "https://itunes.apple.com/lookup"

# 🔴 需要扫描的页面产物（这些文件里出现的 appid 都要能分类）
SCAN_GLOBS = [
    "report_fragments_*.json",
    "analysis_fragments_*.json",
    "true_opportunity_data.json",
    "social_breakout_data.json",
    "momentum_data.json",
    "last30days_data.json",
    "true_opportunity_*.json",
]

# 🔴 标记「本页判定为游戏」的数据源（is_game 决定取 genres[1] 还是 genres[0]）
#   true_opportunity / social_breakout 的数据里已有明确的 game / nongame 分组，
#   这是**页面口径**，必须用它 —— 不能让 genres[0]=='Games' 单独说了算
#   （MEMORY: genre_taxonomy 明确要求调用方显式传 is_game）。
GAME_SPLIT_SOURCES = {
    "true_opportunity_data.json": (("game",), ("nongame",)),
    "social_breakout_data.json": (("game",), ("nongame",)),
}


def _iter_ids(obj, out):
    if isinstance(obj, dict):
        u = obj.get("url")
        if isinstance(u, str):
            m = re.search(r"appid/(\d+)", u)
            if m:
                out.add(m.group(1))
        for v in obj.values():
            _iter_ids(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _iter_ids(v, out)
    elif isinstance(obj, str):
        for m in re.finditer(r"appid/(\d+)", obj):
            out.add(m.group(1))


def collect_needed_ids():
    """返回 (all_ids:set, game_ids:set) —— all_ids 是全站出现的 appid，
       game_ids 是**页面明确判定为游戏**的那部分。"""
    all_ids = set()
    game_ids = set()

    # ---- 1. 泛扫所有产物 ----
    for pat in SCAN_GLOBS:
        for f in sorted(glob.glob(os.path.join(BASE, pat))):
            if "cache" in os.path.basename(f):
                continue
            try:
                d = json.load(open(f, encoding="utf-8"))
            except Exception:
                continue
            _iter_ids(d, all_ids)

    # ---- 2. 带明确 game/nongame 分组的源 → 抽 is_game=True 的 appid ----
    for fname, (gkeys, _) in GAME_SPLIT_SOURCES.items():
        f = os.path.join(BASE, fname)
        if not os.path.exists(f):
            continue
        try:
            d = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        for gk in gkeys:
            sub = d.get(gk)
            if not sub:
                continue
            sub_ids = set()
            _iter_ids(sub, sub_ids)
            game_ids |= sub_ids

    return all_ids, game_ids


def lookup_genres(ids, country="us", lang="en_us"):
    """批量查 genres。返回 {appid: genres(list)}。只保留这个字段。"""
    out = {}
    ids = list(ids)
    for i in range(0, len(ids), 100):
        chunk = ",".join(ids[i:i + 100])
        url = f"{LOOKUP_URL}?id={chunk}&country={country}&lang={lang}"
        for attempt in range(3):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=30) as r:
                    data = json.loads(r.read().decode("utf-8"))
                for x in data.get("results", []):
                    aid = str(x.get("trackId"))
                    g = x.get("genres")
                    if aid.isdigit() and isinstance(g, list) and g:
                        out[aid] = g
                break
            except Exception as e:
                if attempt == 2:
                    print("  [WARN] lookup 失败(%d): %s" % (i // 100, e), file=sys.stderr)
                time.sleep(1.5 * (attempt + 1))
        time.sleep(0.4)  # 轻限速，别打爆 Apple
    return out


def main():
    dry = "--dry-run" in sys.argv
    import genre_taxonomy

    try:
        gm = json.load(open(GENRE_MAP, encoding="utf-8"))
        gm_map = gm.get("g", {})
    except Exception as e:
        print("读取 genre_map.json 失败:", e)
        return 1

    all_ids, game_ids = collect_needed_ids()
    missing = sorted(all_ids - set(gm_map.keys()))
    print("全站需要的 appid: %d | genre_map 已有: %d | 缺失: %d"
          % (len(all_ids), len(all_ids) - len(missing), len(missing)))
    print("其中页面明确判定为游戏的缺失项: %d" % len(missing and [i for i in missing if i in game_ids]))

    if not missing:
        print("✅ 无需补齐")
        return 0

    if dry:
        print("(dry-run) 将要补抓 %d 个 appid" % len(missing))
        return 0

    print("→ 补抓 lookup（只取 genres）…")
    got = lookup_genres(missing)

    added = 0
    for aid, genres in got.items():
        # is_game 用页面口径（game_ids）；无页面口径时由 taxonomy 自判
        is_game = True if aid in game_ids else None
        g = genre_taxonomy.secondary_genre(genres, is_game)
        if g and aid not in gm_map:
            gm_map[aid] = g
            added += 1

    gm["g"] = gm_map
    gm["_meta"] = gm.get("_meta", {})
    gm["_meta"]["count"] = len(gm_map)
    gm["_meta"]["backfilled_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    gm["_meta"]["backfill_note"] = (
        "11-22 补齐：把全站页面（report/analysis/true_opportunity/social_breakout）"
        "用到但 lookup 缓存从未覆盖的 appid 纳入，口径同 genre_taxonomy.secondary_genre。"
    )

    tmp = GENRE_MAP + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fo:
        json.dump(gm, fo, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, GENRE_MAP)

    still = len([i for i in missing if i not in gm_map])
    print("→ %s (%d B)" % (GENRE_MAP, os.path.getsize(GENRE_MAP)))
    print("新增 %d 条 | genre_map 总数 %d | 仍缺失 %d" % (added, len(gm_map), still))
    return 0


if __name__ == "__main__":
    sys.exit(main())
