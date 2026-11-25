#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""榜单新进产品的上架天数分布（每日 / 每周）数据源。

回答：每天免费榜、畅销榜里「新出现」的产品，上架多久了？这个分布随时间怎么变？

🔴 口径（本脚本最关键的裁定，改之前先读）
  - 首现法（first）：今日在榜 − 此前全程见过的 app_id。语义 = 真正的「新面孔」，
    才反映新品机会。seen 从数据首日累积。
  - 换手法（churn）：今日在榜 − 昨日在榜。语义 = 榜单换手活跃度，
    但 80–90% 是 365 天以上老品回榜，不能拿来解读「新品机会」。
  - 🔴 左截断：数据首周的 seen 是空的，会把全部在榜 App 算成首现
    （实测美国 free 首周 263 个 vs 之后 15–37），必须从输出中剔除。
    CUT_DAYS = 7：只输出第 8 天起的数据。
  - 🔴🔴 11-25 扩容后：63 国里 45 个新市场只有 6 天快照（11-21 起采），
    固定切 7 天会把它们的序列**整段切空** → 分布矩阵全 0，看起来像「没采到数据」。
    改为自适应：长序列仍切 7 天，短序列只切首个采集日（seen 为空的那天），
    至少保留 1 天。短历史市场的「首现」是它自己 5 天窗口内的相对首现，
    与 80 天历史市场不可比 → meta.short_history 下发，页面必须标注。

上架天数 = 快照当日日期 − releaseDate（日期粒度，不用精确秒）。
负数（预告上架）归入 0-1 档。

🔴 类别（v2 新增）：category_id == 6014（或 category == "Games"）= 游戏。
  每行同时产出 all / game / nongame 三套计数，前端按下拉切换，无需重算。
🔴 全球（v2 新增）：cc="gl"，跨全部国家按 app_id 去重——同一 App 在多国
  同时首现只算 1 个（全球视角的「新进产品数」）。seen 也是全球累积。

产出：entry_age_data.json（放站点根目录，不放 data/ —— nginx 对 /data/ 返回 404）
"""
import os
import json
import glob
import datetime
import collections

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")
OUT = os.path.join(BASE, "entry_age_data.json")
CUT_DAYS = 7  # 左截断：剔除数据首周

# 当前采集国家：🔴 11-21 从 appstore_feed.COUNTRIES **动态派生**（63 国），
# 原来这里硬编码 17 国 —— 扩国后本脚本与数据源脱钩，会静默漏掉 46 个新国家。
# （历史快照可能残留已移出的代码，各 cc 段读不到就自动跳过，不影响其它国家。）
import appstore_feed as _feed
COUNTRIES = [c[0] for c in _feed.COUNTRIES]
ALL_CC = ["gl"] + COUNTRIES  # gl = 全球聚合（跨国务实）
TYPES = ["free", "grossing"]
CATS = ["all", "game", "nongame"]

# 上架天数 7 档（对齐产品生命周期）
BINS = [
    (0, 1, "0-1"),
    (2, 7, "2-7"),
    (8, 30, "8-30"),
    (31, 90, "31-90"),
    (91, 180, "91-180"),
    (181, 365, "181-365"),
    (366, 10 ** 9, "365+"),
]
BIN_NAMES = [b[2] for b in BINS]


def is_game(r):
    """与 appstore_feed.py 一致：category_id 6014 或 category=Games。"""
    cid = str(r.get("category_id") or "")
    cat = str(r.get("category") or r.get("category_term") or "")
    return cid == "6014" or cat.strip().lower() == "games"


def bucket(days):
    if days is None:
        return None
    if days < 0:
        days = 0  # 预告上架 → 0-1 档
    for lo, hi, name in BINS:
        if lo <= days <= hi:
            return name
    return "365+"


def age_days(snap_date, release_date):
    rd = (release_date or "")[:10]
    if not rd:
        return None
    try:
        return (snap_date - datetime.date.fromisoformat(rd)).days
    except Exception:
        return None


def load_series(cc, typ):
    """读某国某榜的快照序列 → {date_str: {app_id: (releaseDate, is_game)}}。"""
    out = {}
    pattern = os.path.join(DATA, "snapshot_%s_%s_*.json" % (cc, typ))
    for p in sorted(glob.glob(pattern)):
        fname = os.path.basename(p)
        parts = fname.split("_")
        if len(parts) < 4:
            continue
        ds = parts[3][:8]
        if len(ds) != 8 or not ds.isdigit():
            continue
        d = "%s-%s-%s" % (ds[:4], ds[4:6], ds[6:])
        try:
            with open(p, encoding="utf-8") as f:
                charts = json.load(f).get("charts", [])
        except Exception:
            continue
        apps = {}
        for r in charts:
            aid = str(r.get("app_id") or "")
            if aid:
                apps[aid] = (r.get("releaseDate") or "", is_game(r))
        out[d] = apps
    return out


def build_global(series_by_cc, typ):
    """全球聚合：每日跨国务实 app_id，同 app 多国只留一份元数据。

    用各国该日快照合并；releaseDate / is_game 取首次遇到的值
    （同一 App 的元数据在不同国家应一致，实测如此）。
    """
    all_dates = set()
    for cc in COUNTRIES:
        all_dates |= set(series_by_cc[cc][typ])
    out = {}
    for d in sorted(all_dates):
        merged = {}
        for cc in COUNTRIES:
            for aid, meta in series_by_cc[cc][typ].get(d, {}).items():
                if aid not in merged:
                    merged[aid] = meta
        if merged:
            out[d] = merged
    return out


def compute_series(series):
    """算每日首现/换手的分箱计数（all/game/nongame 三套）。"""
    days = sorted(series)
    if not days:
        return []
    seen = set()
    rows = []
    for i, d in enumerate(days):
        today = series[d]
        today_ids = set(today)
        first_ids = today_ids - seen
        yest_ids = set(series[days[i - 1]]) if i > 0 else set()
        churn_ids = today_ids - yest_ids
        ref = datetime.date.fromisoformat(d)

        # first/churn × all/game/nongame × bins
        counts = {}
        for mode in ("first", "churn"):
            for cat in CATS:
                counts[(mode, cat)] = collections.Counter()

        def add(mode, cat, name):
            counts[(mode, cat)][name] += 1
            counts[(mode, "all")][name] += 1

        for aid in first_ids:
            rel, game = today[aid]
            b = bucket(age_days(ref, rel))
            if b:
                add("first", "game" if game else "nongame", b)
        for aid in churn_ids:
            rel, game = today[aid]
            b = bucket(age_days(ref, rel))
            if b:
                add("churn", "game" if game else "nongame", b)
        seen |= today_ids

        row = {"date": d, "n": len(today_ids)}
        for mode in ("first", "churn"):
            for cat in CATS:
                row[mode + "_" + cat] = {b: counts[(mode, cat)].get(b, 0) for b in BIN_NAMES}
                # 兼容 v1 前端键（first / churn 默认 all）
                if cat == "all":
                    row[mode] = row[mode + "_" + cat]
        rows.append(row)
    return rows


def adaptive_cut(rows):
    """按「该市场自己的序列长度」决定左截断天数，不能全局固定 7 天。

    🔴 为什么必须自适应（11-25 实测）：扩容后 45 个新市场只有 6 天快照，
       固定 rows[7:] 得到空序列 → matrix.total=0 → 页面整列 0.0%，
       但服务器上这 45 国每天 3 榜都在采，纯属口径把数据吃掉了。

    三档：
      len > CUT_DAYS : 沿用既有 7 天经验值，历史 17 国 + 全球结果一字不变；
      1 < len <= 7   : 只切首个采集日（那天 seen 为空，会把全部在榜算成首现）；
      len <= 1       : 不切，保留唯一一天（宁可标注「不可比」也不要伪装成 0）。
    """
    n = len(rows)
    if n > CUT_DAYS:
        return CUT_DAYS
    if n > 1:
        return 1
    return 0


def main():
    # 先读全部国家原始序列（保留给全球聚合用）
    raw = {}
    for cc in COUNTRIES:
        raw[cc] = {}
        for typ in TYPES:
            raw[cc][typ] = load_series(cc, typ)

    series_data = {}
    cut_applied = {}
    n_days_min, n_days_max = 10 ** 9, 0
    for cc in ALL_CC:
        series_data[cc] = {}
        cut_applied[cc] = {}
        for typ in TYPES:
            s = raw[cc][typ] if cc in raw else build_global(raw, typ)
            rows = compute_series(s)
            # 🔴 11-25：左截断按每国自身序列自适应，固定 7 天会把新市场切空。
            cut = adaptive_cut(rows)
            cut_applied[cc][typ] = cut
            rows = rows[cut:]
            series_data[cc][typ] = rows
            if rows:
                n_days_min = min(n_days_min, len(rows))
                n_days_max = max(n_days_max, len(rows))

    # 矩阵：各国 × 类别 × 榜 的首现生命周期占比（全窗口累计）
    matrix = {}
    for typ in TYPES:
        matrix[typ] = {}
        for cc in ALL_CC:
            matrix[typ][cc] = {}
            for cat in CATS:
                tot = collections.Counter()
                for r in series_data[cc][typ]:
                    for b in BIN_NAMES:
                        tot[b] += r["first_" + cat][b]
                s = sum(tot.values())
                matrix[typ][cc][cat] = {
                    "total": s,
                    "pct": {b: round(tot[b] * 100.0 / s, 1) if s else 0.0 for b in BIN_NAMES},
                }

    # 🔴 11-25：前端不许硬编码国家名（原来只写死 17 国 → 新增 46 国显示 tz/gb/fr）。
    #    唯一出处 = appstore_feed.COUNTRY_NAME，随 payload 下发。
    observed_days = {
        cc: {typ: len(series_data[cc][typ]) for typ in TYPES} for cc in ALL_CC
    }
    short_history = [
        cc for cc in COUNTRIES
        if max(observed_days[cc].values()) < CUT_DAYS
    ]

    payload = {
        "meta": {
            "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "cut_days": CUT_DAYS,
            "countries": ALL_CC,
            "regions": COUNTRIES,
            "country_names": {cc: _feed.COUNTRY_NAME.get(cc, cc) for cc in COUNTRIES},
            "observed_days": observed_days,
            "cut_applied": cut_applied,
            "short_history": short_history,
            "types": TYPES,
            "cats": CATS,
            "bins": BIN_NAMES,
            "n_days_min": n_days_min,
            "n_days_max": n_days_max,
            "note": "首现法为主（今日−此前全程见过），换手法为辅（今日−昨日）。左截断按每国序列自适应：长序列剔除首 %d 天，短序列只剔除首个采集日。短历史市场的首现是其自身短窗口内的相对首现，与长历史市场不可比。类别按 category_id=6014 判游戏。全球 gl 跨国务实。" % CUT_DAYS,
        },
        "series": series_data,
        "matrix": matrix,
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))

    print("→ %s (%d B)" % (OUT, os.path.getsize(OUT)))
    print("国家 %d+全球 × 榜 %d × 类别 %d，有效天数 %d–%d（左截断自适应，上限 %d 天）" % (
        len(COUNTRIES), len(TYPES), len(CATS), n_days_min, n_days_max, CUT_DAYS))
    print("短历史市场 %d 个（有效天数 < %d）：%s" % (
        len(short_history), CUT_DAYS, " ".join(short_history[:12]) + (" …" if len(short_history) > 12 else "")))
    print("矩阵零样本市场 %d 个" % sum(
        1 for cc in ALL_CC for typ in TYPES if matrix[typ][cc]["all"]["total"] == 0))
    for typ in TYPES:
        print("\n[%s] 全球首现生命周期占比（全窗口累计）" % typ)
        print("%-10s %8s %s" % ("类别", "样本", " ".join("%8s" % b for b in BIN_NAMES)))
        for cat in CATS:
            m = matrix[typ]["gl"][cat]
            print("%-10s %8d %s" % (
                cat, m["total"],
                " ".join("%7.1f%%" % m["pct"][b] for b in BIN_NAMES)))


if __name__ == "__main__":
    # 🔴 #87 护栏纪律：本脚本全量读 63 国 × 多榜历史快照，属重脚本。
    #    只在生产机装 RLIMIT_AS 护栏，本地开发目录不受影响。
    import mem_guard
    mem_guard.maybe_install()
    main()
