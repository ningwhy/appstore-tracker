#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""社媒爆发雷达 · 榜单侧候选生成（服务器端每日自动跑）
=========================================================================
交付「agent 尽早找出新品+多国爆发标的」的**客观榜单层**。社媒取证层由
WorkBuddy agent 联网完成，写入 social_evidence.json（本脚本不覆盖）。

三条件同时满足才算候选（对应用户需求）：
  1) 新产品      : 首现窗口内（first_seen <= 21 天）或 上架 <= 120 天
  2) 迅速占领多国: 覆盖国家 >= 3，且榜位进入 bestRank <= 60
  3) 爆发加速    : 评论增速 或 榜位爬升 命中阈值（至少一个）

爆发指标（相对 7 天前，数据来自 82 天 lookup 历史）：
  - rating_vel  : 评论增速 = 今日评论 − 7天前评论；>= 20 视为加速
  - rank_rise   : 榜位爬升 = 7天前 bestRank − 今日 bestRank；>= 15 视为爬升
  - mkt_surge   : 首现后 N 天内覆盖国家数增速（多国占领速度）

评分（0-100，四因子）：
  新度 20 / 多国占领 25 / 榜位 20 / 爆发速度 35（评论增速20 + 榜位爬升15）

输出 social_breakout_data.json 放站点根目录。分 game / nongame 两榜。
🔴 不剔除大厂：名人背书型（如 Rian Johnson 的 Chromagraph）本身就是爆发
   标的，但打 big_publisher 标记——复制可行性留给社媒取证层判断。
"""
import os
import json
import glob
import sys
import datetime
import collections

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

from entry_age_distribution import COUNTRIES, TYPES, load_series
import api_server as srv
import opportunity_contract as contract

OUT = os.path.join(BASE, "social_breakout_data.json")
EVIDENCE = os.path.join(BASE, "social_evidence.json")  # agent 写入，只读合并
APP_MEDIA = os.path.join(BASE, "app_media.json")      # 细分类来源（g 字段）

WINDOW = 21          # 首现窗口
MAX_AGE = 120        # 新品上架天数上限
MIN_COUNTRIES = 3    # 多国占领门槛
MAX_RANK = 60        # 榜位门槛
LOOKBACK = 7         # 爆发速度回看天数
RATING_VEL_MIN = 20  # 评论增速阈值
RANK_RISE_MIN = 15   # 榜位爬升阈值

BIG = ["tencent", "level infinite", "netease", "supercell", " Activision", " EA ",
       "ubisoft", "google", "apple", "microsoft", "anthropic", "krafton", "pubg",
       "nintendo", "sony", "sega", "capcom", "mihoyo", "hoyoverse", "roblox",
       "netflix", "spotify", "bytedance", "字节", "腾讯", "网易", "ryohei"]


def compute_first_seen():
    """全球首现日期 + 覆盖国家数（复用 entry_age 口径）。"""
    seq = {}
    for cc in COUNTRIES:
        seq[cc] = {}
        for typ in TYPES:
            seq[cc][typ] = load_series(cc, typ)
    dates = set()
    for cc in COUNTRIES:
        for typ in TYPES:
            dates |= set(seq[cc][typ].keys())
    seen = set()
    info = {}
    for d in sorted(dates):
        today = set()
        meta = {}
        for cc in COUNTRIES:
            for typ in TYPES:
                for aid, (rel, game) in seq[cc][typ].get(d, {}).items():
                    today.add(aid)
                    m = meta.setdefault(aid, {"ccs": set(), "game": game})
                    m["ccs"].add(cc)
        for aid in today - seen:
            info[aid] = {"first": d, "days": 0, "ccs": set(), "game": meta[aid]["game"]}
        for aid in today:
            if aid in info:
                info[aid]["days"] += 1
                info[aid]["ccs"] |= meta[aid]["ccs"]
        seen |= today
    return info


def load_rating_history(data_date):
    """读今日与 7 天前的 lookup，返回 {aid: (today_rc, ago_rc)}。"""
    def load(day):
        p = os.path.join(BASE, "data", "lookup_%s.json" % day)
        if not os.path.exists(p):
            return {}
        try:
            return json.load(open(p, encoding="utf-8"))
        except Exception:
            return {}
    end = datetime.date.fromisoformat(data_date)
    ago = (end - datetime.timedelta(days=LOOKBACK)).isoformat()
    today_lk = load(data_date) or load((end - datetime.timedelta(days=1)).isoformat())
    ago_lk = load(ago)
    out = {}
    for aid, v in today_lk.items():
        if not isinstance(v, dict) or not aid.isdigit():
            continue
        rc = v.get("userRatingCount")
        rc_ago = (ago_lk.get(aid) or {}).get("userRatingCount") if ago_lk else None
        out[aid] = (rc, rc_ago if isinstance(rc_ago, int) else None)
    return out


def score(c):
    p = {}
    fd = c["firstAgeDays"]
    p["新度"] = max(0.0, 20.0 - fd / WINDOW * 20.0)

    ncc = len(c["countries"])
    p["多国占领"] = min(ncc / 10.0, 1.0) * 25

    br = c["bestRank"]
    if br <= 5:
        p["榜位"] = 20.0
    elif br <= 20:
        p["榜位"] = 16.0
    elif br <= 40:
        p["榜位"] = 11.0
    else:
        p["榜位"] = 6.0

    rv = c["ratingVel"] or 0
    p["评论增速"] = min(rv / 300.0, 1.0) * 20
    rr = c["rankRise"] or 0
    p["榜位爬升"] = min(rr / 60.0, 1.0) * 15

    p["total"] = round(sum(p.values()), 1)
    return p


# 🔴 12-17：取证层陈旧护栏。
#   线上实测：social_evidence.json 自 11-20 后未更新（27 天），4 条证据没有一个
#   命中 12-17 的 29 个候选，而 meta 仍显示「社媒取证 4 条」、文案写「可能滞后 1 天」。
#   这不是数据陈旧而是**口径造假**：必须把证据新鲜度与命中数显式下发并标注。
MAX_EVIDENCE_AGE_DAYS = contract.SOCIAL_EVIDENCE_MAX_AGE_DAYS


def load_evidence():
    """返回 (apps, updated_at)。updated_at 缺失时视为极旧，绝不静默当新数据用。"""
    if not os.path.exists(EVIDENCE):
        return {}, None
    try:
        obj = json.load(open(EVIDENCE, encoding="utf-8"))
        return obj.get("apps", {}), (obj.get("_meta") or {}).get("updated_at")
    except Exception:
        return {}, None


def load_genre_map():
    """🔴 11-23：从 app_media.json 取细分类（g 字段）。

    与 report/analysis/true_opportunity 统一为「内联 genre」路径：
    静态 genre_map.json 是**某一天的快照**，追不上每日新数据
    （实测 nongame 命中率一度只有 10.2%）。
    app_media.json 的 g 字段由 build_app_media.py 用 genre_taxonomy.secondary_genre
    从 lookup 的 genres 现算，覆盖率 99.6%（15084 个 App 中 15017 个有分类）。
    """
    if not os.path.exists(APP_MEDIA):
        return {}
    try:
        with open(APP_MEDIA, encoding="utf-8") as f:
            apps = json.load(f).get("apps", {})
        return {str(k): v.get("g") for k, v in apps.items() if v.get("g")}
    except Exception as e:
        print("  [warn] app_media.json 读取失败: %s" % e, file=sys.stderr)
        return {}


def main():
    apps, meta, _ = srv.load_data()
    data_date = meta.get("data_date")
    today = datetime.date.fromisoformat(data_date)
    cur = {str(a["id"]): a for a in apps}

    first = compute_first_seen()
    ratings = load_rating_history(data_date)
    evidence, evidence_at = load_evidence()
    try:
        ev_date = datetime.date.fromisoformat(str(evidence_at)[:10])
        evidence_age = max(0, (today - ev_date).days)
    except Exception:
        ev_date, evidence_age = None, 10 ** 6   # 无日期 = 视为极旧
    evidence_stale = evidence_age > MAX_EVIDENCE_AGE_DAYS
    gmap = load_genre_map()

    stats = collections.Counter()
    stats["历史App"] = len(first)
    stats["当前在榜"] = len(cur)

    cands = []
    for aid, fs in first.items():
        fd = (today - datetime.date.fromisoformat(fs["first"])).days
        live = cur.get(aid)
        if not live:
            continue
        rd = live.get("releaseDays")

        # 🔴 剔除大厂/官方：这些不是"可发现的新机会"，是别人的存量爆发。
        # 名人背书型新品（如 Chromagraph 由导演个人开发）开发者是人不是公司，保留。
        dev = (" " + str(live.get("developer") or "") + " ").lower()
        if any(k.lower() in dev for k in BIG):
            stats["淘汰_大厂官方"] += 1
            continue

        # 条件1：新产品（🔴 收紧为 AND 主口径）
        # 社媒爆发雷达的使命是"尽早"，首现必须在窗口内 —— 老品持续爆发
        # （firstAgeDays=85 却评论涨）属于另一类，不占"新品雷达"名额。
        if fd > WINDOW:
            stats["淘汰_非新首现"] += 1
            continue
        if rd is not None and rd > MAX_AGE:
            stats["淘汰_上架过久"] += 1
            continue
        countries = live.get("countries") or []
        ncc = len(set(countries) | fs["ccs"])
        br = live.get("bestRank") or 999
        # 条件2：多国占领 + 榜位
        if ncc < MIN_COUNTRIES or br > MAX_RANK:
            stats["淘汰_未占领多国高位"] += 1
            continue

        rc_today, rc_ago = ratings.get(aid, (live.get("ratingCount"), None))
        if rc_today is None:
            rc_today = live.get("ratingCount")
        rv = (rc_today - rc_ago) if (rc_today is not None and rc_ago is not None) else None

        # 7 天前榜位：从快照序列反推（用 first 里没存的 days 曲线太重，简化：
        # 用 api_server 的 rising signals 拿原始 delta）
        rank_rise = None
        try:
            sig_date = (today - datetime.timedelta(days=LOOKBACK)).isoformat()
            sig = srv._compute_rising_signals(data_date, sig_date)
            if sig and len(sig) > 4 and sig[4] and aid in (sig[3] or {}):
                raw_delta = sig[3][aid]
                # raw delta 负数=上升；rank_rise = 正数幅度
                d = srv.rank_rise(raw_delta) if isinstance(raw_delta, dict) else None
                if d is None:
                    # 兜底：raw_delta 可能是 dict 带 rank 差，或数字
                    if isinstance(raw_delta, (int, float)):
                        d = -raw_delta if raw_delta < 0 else raw_delta
                rank_rise = abs(d) if isinstance(d, (int, float)) else None
        except Exception:
            pass

        # 条件3：爆发加速。🔴 "尽早"的核心——新品在短时间内覆盖多国+冲高位
        # 本身就是爆发（评论还没涨起来是正常的，等评论涨就晚了）。
        hit_rating = rv is not None and rv >= RATING_VEL_MIN
        hit_rank = rank_rise is not None and rank_rise >= RANK_RISE_MIN
        # 新品快速占领（两档，覆盖"评论还没涨起来"的早期爆发）：
        #   强档：首现<=WINDOW 且 >=6国 且 榜位<=10（如 Chromagraph 11国#4）
        #   普档：首现<=14天 且 >=4国 且 榜位<=30
        hit_newmulti = ((ncc >= 6 and br <= 10) or (fd <= 14 and ncc >= 4 and br <= 30))
        if not (hit_rating or hit_rank or hit_newmulti):
            stats["淘汰_无爆发加速"] += 1
            continue

        c = {
            "id": aid,
            "name": live.get("name") or "",
            "category": live.get("category") or "",
            "developer": live.get("developer") or "",
            "url": live.get("url") or "",
            "isGame": bool(live.get("isGame") or fs["game"]),
            "bestRank": br,
            "releaseDays": rd,
            "ratingCount": rc_today,
            "ratingCountAgo": rc_ago,
            "ratingVel": rv,
            "rankRise": rank_rise,
            "countries": sorted(set(countries) | fs["ccs"]),
            "firstSeen": fs["first"],
            "firstAgeDays": fd,
            "appearDays": fs["days"],
            "bigPublisher": any(k.lower() in (" " + str(live.get("developer") or "") + " ").lower()
                                for k in BIG),
            "signals": [s for s, ok in [("评论增速", hit_rating), ("榜位爬升", hit_rank),
                                        ("新品多国", hit_newmulti)] if ok],
            # 🔴 11-23：内联细分类（与 report/analysis/true_opportunity 同一数据源）
            "genre": gmap.get(str(aid), ""),
        }
        c["score"] = score(c)
        # 合并 agent 社媒取证
        ev = dict(evidence.get(aid, {}))
        # 陈旧证据即使恰好 id 命中也不许当「已取证」用（防止旧证据冒充新证据）
        if ev and evidence_stale:
            ev["_stale"] = True
            ev["verified"] = False
            ev["staleDays"] = evidence_age
        c["social"] = ev
        cands.append(c)

    game = sorted([c for c in cands if c["isGame"]], key=lambda x: -x["score"]["total"])
    nongame = sorted([c for c in cands if not c["isGame"]], key=lambda x: -x["score"]["total"])
    matched = sum(1 for c in cands if c["social"])
    matched_fresh = sum(1 for c in cands if c["social"] and not c["social"].get("_stale"))

    payload = {
        "meta": {
            "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "data_date": data_date,
            "lookback": LOOKBACK,
            "thresholds": {"rating_vel": RATING_VEL_MIN, "rank_rise": RANK_RISE_MIN,
                           "min_countries": MIN_COUNTRIES, "max_rank": MAX_RANK,
                           "window": WINDOW},
            "stats": dict(stats),
            # 🔴 12-17：evidence_count 语义从「文件里有多少条」改成
            #    「本期候选实际命中且新鲜的有多少条」——旧口径会显示 4 条而实际 0 命中。
            "evidence_count": matched_fresh,
            "evidenceMeta": {
                "updated_at": evidence_at,
                "age_days": evidence_age,
                "max_age_days": MAX_EVIDENCE_AGE_DAYS,
                "stale": evidence_stale,
                "file_count": len(evidence),
                "matched": matched,
                "matched_fresh": matched_fresh,
                "note": ("取证文件最后更新 %s（%s 天前），阈值 %d 天。"
                         "陈旧时即使 id 命中也不标已取证；本期候选中命中 %d 条、可用 %d 条。"
                         % (str(evidence_at)[:10] if evidence_at else "无日期",
                            evidence_age if evidence_age < 10 ** 6 else "未知",
                            MAX_EVIDENCE_AGE_DAYS, matched, matched_fresh)),
            },
            "note": "三条件:新品+多国占领+爆发加速(评论增速/榜位爬升/新品多国)。社媒取证由 agent 另写 social_evidence.json；超过 %d 天未更新即标陈旧、不参与已取证判定。" % MAX_EVIDENCE_AGE_DAYS,
        },
        "game": game,
        "nongame": nongame,
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))

    print("→ %s (%d B)" % (OUT, os.path.getsize(OUT)))
    print("数据日 %s | 爆发回看 %d 天 | 取证文件 %d 条（%s 天前）| 本期命中 %d / 可用 %d" % (
        data_date, LOOKBACK, len(evidence),
        evidence_age if evidence_age < 10 ** 6 else "未知", matched, matched_fresh))
    if evidence_stale:
        print("  ⚠ 社媒取证层已陈旧（>%d 天），本期所有 social.verified 强制置 false" % MAX_EVIDENCE_AGE_DAYS)
    print("\n=== 过滤漏斗 ===")
    for k, v in stats.items():
        print("  %-20s %d" % (k, v))
    print("  最终候选          %d（游戏 %d / 非游戏 %d）" % (len(cands), len(game), len(nongame)))

    for label, arr in (("非游戏", nongame), ("游戏", game)):
        print("\n=== %s 爆发榜 TOP 15（★=社媒已取证）===" % label)
        print("%-3s %-32s %4s %5s %6s %6s %6s %5s %s" % (
            "#", "App", "国", "榜位", "评论", "7d增", "首现", "分", "信号"))
        for i, c in enumerate(arr[:15], 1):
            star = "★" if c.get("social", {}).get("verified") else " "
            print("%-3d %s%-30s %4d %5d %6s %6s %6d %5.1f %s" % (
                i, star, c["name"][:30], len(c["countries"]), c["bestRank"],
                c["ratingCount"] if c["ratingCount"] is not None else "-",
                (("+" if c["ratingVel"] >= 0 else "") + str(c["ratingVel"])) if c["ratingVel"] is not None else "-",
                c["firstAgeDays"], c["score"]["total"], "/".join(c["signals"])))


if __name__ == "__main__":
    main()
