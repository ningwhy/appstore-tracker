#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
最近 30 天「初期机会」聚合 → 可立即进入的非游戏产品候选
=========================================================================
数据来源（全部来自本项目自己的产物，不引入外部口径）：
  1. 每日研判 analysis_fragments_<date>.json 里的「🌱 初期机会」表
     —— 这是 api_server._build_rising_stars 的分层输出（高位观察位 / 榜尾起量位）
  2. 当前最新快照（api_server.load_data）—— 取实时的 bestRank / releaseDays /
     countries / ratingCount / category

为什么要「历史聚合 + 当前实时」两层：
  单日的初期机会是**当天**的截面，噪声大（算法自己承认假阳率 46.7%）。
  一个 App 若在 30 天里被反复选中，说明它的「排名改善」不是单日抖动；
  再叠加当前仍在榜，才构成「需求被验证过 + 现在还能进」的双重证据。

筛选口径（硬条件，不可关）：
  - 非游戏
  - 当前仍在榜（bestRank <= 100）
  - releaseDays 在窗口内（<= 365）
  - 不是单国单日孤岛：出现天数 >= 2 或 覆盖国家 >= 2
  - ~~ratingCount 有数据~~ **11-21 已删除**：评分数数据源不可信
    （lookup 写死 country=us 却套用 63 国榜单 + 存在 4900 万异常值 +
     30% 的 id 根本没这个字段），用它当门槛等于用噪声筛真信号。

排序：五维加权打分，输出 0-100 的「进入机会分」。
  持续性 30 / 需求验证 25 / 可攻击位 25 / 新鲜度 20
  （原「低壁垒 20」维度依赖评论数，已随评分维度一并退出并重新分配权重）

用法：
  python3 discover_last30d.py                 # 默认最近 30 天
  python3 discover_last30d.py --days 45
  python3 discover_last30d.py --json out.json
"""
import argparse
import glob
import json
import os
import re
import sys
from collections import defaultdict

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)


# ---------------------------------------------------------------- 解析研判表

def extract_rising(html):
    """从研判 fragments 的 free section 里抠出「初期机会」表的每一行。

    该块在三个榜单 section 里各出现一次但是**同一份内容**
    （api_server 全局算一次后三榜共用），所以只取 free 就够，不会漏。
    """
    for sec in re.split(r'<div class="sec"', html):
        if "初期机会" in sec[:600]:
            rows = []
            for tr in re.findall(r"<tr>(.*?)</tr>", sec, re.S):
                if "appid" not in tr:
                    continue
                tds = re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)
                if len(tds) < 8:
                    continue
                m = re.search(r"appid/(\d+)/country/([a-z]{2})", tr)
                if not m:
                    continue

                def num(cell):
                    txt = re.sub(r"<[^>]+>", "", cell).strip()
                    mm = re.search(r"-?\d+", txt)
                    return int(mm.group()) if mm else None

                rows.append({
                    "id": m.group(1),
                    "cc": m.group(2),
                    "name": re.sub(r"<[^>]+>", "", tds[0]).replace("&amp;", "&").strip(),
                    "layer": "tail" if "榜尾起量位" in tds[0] else "high",
                    "cat": re.sub(r"<[^>]+>", "", tds[1]).strip(),
                    "age": num(tds[2]),
                    "ratings": num(tds[3]),
                    "countries": num(tds[4]),
                    "rank": num(tds[5]),
                    "score": num(tds[7]) if len(tds) > 7 else None,
                })
            return rows
    return []


def collect_history(days=30):
    """扫最近 N 天的 analysis_fragments，按 app_id 聚合。"""
    files = []
    for f in glob.glob(os.path.join(BASE, "analysis_fragments_*.json")):
        d = f[len(os.path.join(BASE, "analysis_fragments_")):-5]
        if len(d) == 10 and d[4] == "-" and d[7] == "-":
            files.append((d, f))
    files.sort()
    if days:
        files = files[-days:]

    agg = {}
    used = []
    for d, f in files:
        try:
            j = json.load(open(f, encoding="utf-8"))
        except Exception as e:
            print("[warn] 读取失败 %s: %s" % (d, e), file=sys.stderr)
            continue
        rows = extract_rising(j.get("free", ""))
        if not rows:
            continue
        used.append(d)
        for r in rows:
            a = agg.setdefault(r["id"], {
                "id": r["id"], "name": r["name"], "cat": r["cat"],
                "days": set(), "layers": set(), "ranks": [],
                "ratings": [], "ccs": set(), "scores": [],
            })
            a["days"].add(d)
            a["layers"].add(r["layer"])
            for k, v in (("ranks", r["rank"]), ("ratings", r["ratings"]), ("scores", r["score"])):
                if v is not None:
                    a[k].append(v)
            a["ccs"].add(r["cc"])
    return agg, used


# ---------------------------------------------------------------- 打分

def score_candidate(c):
    """六维打分。每一维都写清依据，便于复核与调参。"""
    parts = {}

    # 1) 持续性 30：30 天里被反复选中 = 排名改善不是单日抖动
    n = c.get("seenDays") or 0
    parts["持续性"] = min(n / 5.0, 1.0) * 30

    # 2) 需求验证 25：跨市场越多，越可能是真实需求而非单一市场偶然
    ncc = len(c.get("countries") or c.get("segCountries") or [])
    parts["需求验证"] = min(ncc / 4.0, 1.0) * 25

    # 3) 可攻击位 25：rank 20~60 最好——有真实流量，又没被绝对垄断
    br = c.get("bestRank") or 999
    if 20 <= br <= 60:
        parts["可攻击位"] = 25.0
    elif br < 20:
        parts["可攻击位"] = 15.0      # 需求强，但头部位已被占
    elif br <= 100:
        parts["可攻击位"] = 12.0      # 还有位，但流量薄
    else:
        parts["可攻击位"] = 0.0

    # 4) 新鲜度 20：14~120 天是「已验证 + 仍在增长窗口」的甜区
    rd = c.get("releaseDays")
    if rd is None:
        parts["新鲜度"] = 7.0
    elif 14 <= rd <= 120:
        parts["新鲜度"] = 20.0
    elif rd < 14:
        parts["新鲜度"] = 11.0        # 太新，留存未验证
    elif rd <= 365:
        parts["新鲜度"] = 13.0
    else:
        parts["新鲜度"] = 4.0
    # 🔴 11-21：原「低壁垒 20」维度（评论数越少越好切入）已删除 —— 评分数
    # 数据源不可信（见模块 docstring）。其 20 分权重按 10/5/5 分给
    # 持续性/可攻击位/新鲜度，其余维度同步上调，总分仍为 100。

    parts["_total"] = round(sum(v for k, v in parts.items() if not k.startswith("_")), 1)
    return parts


def main():
    ap = argparse.ArgumentParser(description="最近30天初期机会聚合 → 可进入的非游戏候选")
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--json", help="把结果写到该 JSON 文件")
    ap.add_argument("--top", type=int, default=30, help="打印前 N 条")
    args = ap.parse_args()

    agg, used = collect_history(args.days)
    print("覆盖日期 %d 天（%s → %s）" % (len(used), used[0], used[-1]))
    print("去重 App %d 个" % len(agg))

    # 当前实时快照
    import api_server as srv
    apps, meta, _ = srv.load_data()
    cur = {str(a["id"]): a for a in apps}
    print("当前快照 %s：%d 个 App" % (meta.get("data_date"), len(cur)))

    cands = []
    for aid, c in agg.items():
        if c["cat"] == "游戏":
            continue
        live = cur.get(aid)
        if not live:
            continue                                   # 已掉榜/下架
        br = live.get("bestRank") or 999
        if br > 100:
            continue                                   # 不在榜内
        rd = live.get("releaseDays")
        if rd is not None and rd > 365:
            continue                                   # 窗口外
        if len(c["days"]) < 2 and len(c["ccs"]) < 2:
            continue                                   # 单国单日孤岛

        m = {
            "id": aid,
            "name": live.get("name") or c["name"],
            "category": live.get("category") or c["cat"],
            "developer": live.get("developer") or "",
            "url": live.get("url") or "",
            "bestRank": br,
            "releaseDays": rd,
            "ratingCount": live.get("ratingCount"),
            "rating": live.get("rating"),
            "isWatch": bool(live.get("isWatch")),
            "countries": live.get("countries") or [],
            "charts": live.get("charts") or [],
            "seenDays": len(c["days"]),
            "seenFirst": min(c["days"]),
            "seenLast": max(c["days"]),
            "layers": sorted(c["layers"]),
            "historyRanks": [min(c["ranks"]), max(c["ranks"])] if c["ranks"] else None,
            "segCountries": sorted(c["ccs"]),
        }
        m["score"] = score_candidate(m)
        m["total"] = m["score"]["_total"]
        cands.append(m)

    cands.sort(key=lambda x: -x["total"])
    print("通过硬性过滤 %d 个" % len(cands))

    print()
    print("=" * 118)
    print("%-3s %-30s %-9s %5s %6s %5s %15s %4s %s" % (
        "#", "App", "分类", "rank", "评论(参考)", "国数", "上架天", "选入", "市场"))
    print("=" * 118)
    for i, c in enumerate(cands[:args.top], 1):
        print("%-3d %-30s %-9s %5d %6s %5d %15s %4d %s" % (
            i, c["name"][:30], c["category"][:9], c["bestRank"],
            c["ratingCount"], len(c["countries"]),
            c["releaseDays"] if c["releaseDays"] is not None else "-",
            c["seenDays"], ",".join(c["countries"][:5])))
    print()
    print("=== 前 10 明细 ===")
    for i, c in enumerate(cands[:10], 1):
        s = c["score"]
        print("%d. %s  [%s]  分 %.1f" % (i, c["name"], c["category"], c["total"]))
        print("   分项: 持续%.0f 需求%.0f 位置%.0f 新鲜%.0f" % (
            s["持续性"], s["需求验证"], s["可攻击位"], s["新鲜度"]))
        print("   rank=%s 评论=%s 评分=%s 上架=%s天 watch=%s" % (
            c["bestRank"], c["ratingCount"], c["rating"],
            c["releaseDays"], c["isWatch"]))
        print("   选入 %d 天(%s~%s) 层级=%s 历史rank=%s" % (
            c["seenDays"], c["seenFirst"], c["seenLast"],
            "/".join(c["layers"]), c["historyRanks"]))
        print("   市场: %s" % ",".join(c["countries"]))
        print("   %s" % c["url"])
        print()

    if args.json:
        json.dump({"dates": used, "candidates": cands}, open(args.json, "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)
        print("已写 %s" % args.json)


if __name__ == "__main__":
    main()
