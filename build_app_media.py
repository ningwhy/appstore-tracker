#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""App 媒体资源库 · 全站图标 + 截图 + 二级分类 + 上榜国家的数据源
=========================================================================
合并多源数据 → app_id → {icon, shots, price, genre, countries}，供公共组件
app_hover.js 使用：所有页面的 App 名都从 qimai appid 链接解析出 id，查本库
拿到苹果官方图片 + 二级分类 + 上榜国家，在名字前插图标、hover 弹截图浮层
并展示分类/国家/价格。图片资源全部直连苹果 CDN，本站不存图、不代理。

数据源：
  - data/lookup_<date>.json（genres / price / 评分 / 描述）
    🔴 11-22 起该缓存被瘦身裁掉了 artworkUrl* / screenshotUrls（内存铁律：
       25.6MB → RSS 206MB，放大 7.1×）—— **11-23 起不再含任何图片**。
       图片改由本脚本的「缺口补抓」直接向 Apple lookup 取，增量存
       data/media_gap.json。不要再把 lookup 文件当作图片来源。
    lookup_cache.json 是精简版（无图片/分类），不用它。
    同一 app 多日期出现时取**最后一次有图片**的记录（截图可能更新）。
  - data/snapshot_<cc>_<type>_<ts>.json 聚合 app_id → 上榜国家集合（全部历史）。

输出：app_media.json（站点根目录）
  {
    "_meta": {...},
    "apps": {
      "<app_id>": {
        "i": icon_url,
        "s": [shot1, shot2, shot3],
        "p": { "USD": [price, formatted], "EUR": [...], ... },  # 各市场标价
        "g": "Puzzle",              # genres[1] 二级分类（Games 后第一项）
        "c": ["br","de","us",...],  # 上榜国家两位码（有序，来自 snapshot，全部历史）
        "r": { "de": {"free": 3, "grossing": 12}, ... },  # 各市场最新榜位（见下）
        "h": { "de": 3, "us": 7, ... },  # 各市场历史最好名次（含已掉榜国家）
        "paid": 1                   # 上过付费榜（独立于价格，补全价格缺失的漏标）
      }
    }
  }

🔴 名次（r 字段）口径说明：
  - 名次取**每个 (国家, 榜型) 组合的最新一份快照** → 即「当前榜位」，非实时（采集有滞后）。
  - 同一 App 在同一国家可能同时上多个榜（free/paid/grossing），名次不同 → 全部保留，
    由前端取最佳名次显示，tooltip 里给各榜明细。
  - c 与 r 的差集 = 「历史上榜过但最新快照已无榜位」的国家 → 前端降级为显示「已不在榜（历史最好 #N）」，
    历史最好名次来自 h 字段（扫描全部快照取每个国家的最小 rank）。

付费判定说明：
  - 🔴 不能只靠 price>0 判断付费：部分上过付费榜的 App 在 lookup 里被抓成 Free
    或价格缺失（实测 170 个）。用 snapshot 文件名含 _paid_ 独立判定，覆盖更全。
  - 前端付费徽章以此为准，价格徽章另计（有价格才显示当地价+美元）。

价格说明：
  - 同一 App 在不同市场的 lookup 里货币不同（抓取时按市场抓，一个文件里混 16 种货币），
    因此按 (app_id, currency) 收集所有见过的标价，前端按链接国家→货币映射选；
    取不到该国货币时用 USD 兜底。
  - "付费榜"判定：p 里存在 price>0 的记录（免费 app 全市场 price=0）。

分类说明：
  - genres 形如 ["Games","Puzzle","Casual"]，g 取第一项非主类（通常 genres[1]）。

挂每日管线：在 run_pipeline 之后跑（依赖最新 lookup + snapshot），或独立 crontab。
"""
import os
import re
import sys
import json
import glob
import time

# 🔴 11-22：细分类口径的**唯一来源**（与 generate_raw.py 共用，禁止各写一份）
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import genre_taxonomy
# canon_category：把快照里的本地化分类名统一成英文标准名（与页面同源）
import appstore_feed as feed

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")
OUT = os.path.join(BASE, "app_media.json")
# 🔴 12-04：截图拆出独立文件（实测 s 字段占 app_media.json 60.7% = 8.00MB，
#    而截图只在 hover 浮层用 → 首屏白白为它付 8MB 带宽）。
#    app_media.json 保留 i/p/g/c/r/h/paid（首屏必需），s 移到 app_shots.json，
#    hover 时由 app_hover.js 按需 fetch。
SHOTS_OUT = os.path.join(BASE, "app_shots.json")
# 🔴 11-22：轻量细分类映射（appid → 英文细分类），供全站二级分类筛选器加载
GENRE_MAP_OUT = os.path.join(BASE, "genre_map.json")
MAX_SHOTS = 3
# 标准 snapshot 文件名：snapshot_<cc>_<free|paid|grossing>_<YYYYMMDD_HHMMSS>.json
SNAP_RE = re.compile(r"^snapshot_([a-z]{2})_(free|paid|grossing)_(\d{8}_\d{6})\.json$")

# 🔴🔴 11-25 缺口补抓：generate_report.py 从 11-22 起把 lookup 缓存里的
#    artworkUrl* / screenshotUrls **裁掉**了（实测 25.6MB → RSS 206MB，放大 7.1×，
#    为守住内存铁律必须裁）。但本脚本的文档/代码仍指望从 lookup_<date>.json
#    读图片 → 11-23 起每天新抓的缓存 icon=0 / shots=0，之后新进榜的 App
#    永远没有图标和截图（线上实测 16018 个里 1499 个两者皆缺）。
#    口径冲突的正确解法：**不改主链路**，改由本脚本按 App 真实上架市场向
#    Apple lookup 补抓图片，结果落增量缓存，每天随 9:55 cron 自动补新缺口。
GAP_CACHE = os.path.join(DATA, "media_gap.json")
GAP_BATCH = 100          # Apple lookup 单批 id 上限（与主链路同规格）
# 🔴🔴 12-02：600 → 4000。
#   实测缺口 3137 个（media 里缺 icon 或缺截图），而每轮只补前 600 个
#   → **后进榜的 App 永远排在字典尾部，永远轮不上**。
#   现场案例：TTStickers (6835599257) 在 need 队列里排 #934 →
#   页面显示首字母占位符 + 「该 App 暂无苹果官方截图」。
#   🔴 但实测 Apple 侧**几乎都能查到**（596/600 命中 = 99.3%），
#   说明不是 Apple 的问题，是**补采速度追不上缺口增长**（每天新进榜 App 数百个）。
#   → 一次提到 4000（覆盖当前全部缺口），之后已补的进 ok 缓存不再重复请求，
#     每天实际请求数 = 真正没补过的数量（逐日递减）。
GAP_MAX_PER_RUN = int(os.environ.get("MEDIA_GAP_MAX_PER_RUN", "4000"))
GAP_FAIL_MAX = 3         # 连续 3 次查不到就不再重试（Apple 侧确实无图）
GAP_THROTTLE = 0.12      # 批次间节流（秒）


def _collect_countries():
    """扫描全部 snapshot，聚合 app_id → 上榜国家两位码（有序，全部历史）。

    🔴 口径：c 是「历史上榜过的国家集合」，与 r（当前榜位）不是同一口径。
    两者差集 = 曾上榜但最新快照已掉榜的国家。
    """
    from collections import defaultdict
    app_cc = defaultdict(set)
    for f in glob.glob(os.path.join(DATA, "snapshot_*.json")):
        try:
            d = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        cc = d.get("country")
        if not cc:
            continue
        for r in d.get("charts", []):
            aid = r.get("app_id")
            if aid:
                app_cc[aid].add(cc)
    return {aid: sorted(ccs) for aid, ccs in app_cc.items()}


def _collect_hist_best():
    """扫描全部 snapshot，聚合 app_id → 国家 → 历史最好名次（全部历史）。

    🔴 口径：h = 该 App 在该国**历史上达到过的最好名次**（含已掉榜的国家）。
    与 r（当前榜位）的区别：r 只看每组最新一份快照，掉榜后就没有名次了；
    h 保留历史成绩，用来回答「这个 App 在该国曾经有多强」。
    """
    from collections import defaultdict
    best = defaultdict(dict)
    for f in glob.glob(os.path.join(DATA, "snapshot_*.json")):
        try:
            d = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        cc = d.get("country")
        if not cc:
            continue
        for r in d.get("charts", []):
            aid = r.get("app_id")
            rk = r.get("rank")
            if not aid or not isinstance(rk, int) or rk <= 0:
                continue
            aid = str(aid)
            cur = best[aid].get(cc)
            if cur is None or rk < cur:
                best[aid][cc] = rk
    return dict(best)


def _collect_ranks():
    """按 (国家, 榜型) 取最新一份快照，聚合 app_id → 国家 → {榜型: 名次}。

    🔴 口径：名次 = 当前榜位（非实时，采集有滞后），不是历史最好成绩。
    同一国可能同时上多个榜 → 各榜名次全部保留，由前端取最佳名次。
    只读每组最新的一份（53 个文件），比全量扫描快得多。
    """
    from collections import defaultdict
    groups = defaultdict(list)
    for f in glob.glob(os.path.join(DATA, "snapshot_*.json")):
        m = SNAP_RE.match(os.path.basename(f))
        if m:
            groups[(m.group(1), m.group(2))].append(f)
    ranks = defaultdict(dict)
    for (cc, ctype), files in groups.items():
        # 文件名内嵌时间戳 %Y%m%d_%H%M%S，字典序 == 时间序
        latest = max(files, key=os.path.basename)
        try:
            d = json.load(open(latest, encoding="utf-8"))
        except Exception:
            continue
        for r in d.get("charts", []):
            aid = r.get("app_id")
            rk = r.get("rank")
            if not aid or not isinstance(rk, int) or rk <= 0:
                continue
            ranks[str(aid)].setdefault(cc, {})[ctype] = rk
    return dict(ranks)


def _collect_categories():
    """按 (国家, 榜型) 取最新一份快照，聚合 app_id → 标准分类名。

    🔴 11-22 新增：**游戏判定必须与页面口径一致**。
    页面的 isGame 来自榜单快照的 category（feed.canon_category），不是来自
    lookup 的 genres[0]。两者偶有分歧（实测 3009 个 App 里 1 个，0.03%）。
    若 media 的 g 用 lookup 自行判定、页面用快照判定，就会出现
    「分类列写『财务』但它被归在游戏组」→ 筛选器选「财务」却搜不到。
    → media 的分类也用快照 category 判定，与页面严格一致。

    只读每组最新的一份（53 个文件），与 _collect_ranks 同款快路径。
    """
    from collections import defaultdict
    groups = defaultdict(list)
    for f in glob.glob(os.path.join(DATA, "snapshot_*.json")):
        m = SNAP_RE.match(os.path.basename(f))
        if m:
            groups[(m.group(1), m.group(2))].append(f)
    cats = {}
    for (cc, ctype), files in groups.items():
        latest = max(files, key=os.path.basename)
        try:
            d = json.load(open(latest, encoding="utf-8"))
        except Exception:
            continue
        for r in d.get("charts", []):
            aid = r.get("app_id")
            if not aid:
                continue
            c = feed.canon_category(r)
            if c and c != "—":
                cats[str(aid)] = c
    return cats


def _collect_paid():
    """扫描全部 snapshot 文件名含 _paid_ 的，聚合 app_id 集合（上过付费榜即付费）。"""
    paid = set()
    for f in glob.glob(os.path.join(DATA, "snapshot_*_paid_*.json")):
        try:
            d = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        for r in d.get("charts", []):
            aid = r.get("app_id")
            if aid:
                paid.add(str(aid))
    return paid


def _secondary_genre(genres, is_game=None):
    """细分类取值的**唯一口径**在 genre_taxonomy.py（与 generate_raw.py 共用）。

    🔴 11-22 修正：旧实现统一取 genres[1]。但实测 3009 个 App 后发现——
      · 游戏侧 genres[1] 确实是真二级分类（解谜/模拟/策略/冒险…）✅
      · 非游戏侧 genres[1] 只是「相关标签」，不是分类：
            ['Food & Drink','Shopping'] McDonald's
            ['Music','Entertainment']    票务类
        统一取 index 1 会让**非游戏 App 的分类列显示成随机标签**
        （「美食 · 购物」「音乐 · 娱乐」），而筛选器选「财务」时分类列
        根本对不上 → 用户看到的和筛出来的不一致。
      → 非游戏侧改取 genres[0]（一级分类：财务/效率/社交…）。

    详见 genre_taxonomy.py 的完整裁定与实测数据。
    """
    return genre_taxonomy.secondary_genre(genres, is_game)


# ----------------- 缺口补抓（11-25） -----------------
def _load_gap_cache():
    """读增量缓存：{aid: {i, s}} 成功表 + {aid: 连续失败次数}。"""
    try:
        with open(GAP_CACHE, encoding="utf-8") as f:
            d = json.load(f)
        return d.get("ok", {}), d.get("fail", {})
    except Exception:
        return {}, {}


def _save_gap_cache(ok, fail):
    """原子写盘，避免半截 JSON 让第二天全部重查。"""
    tmp = GAP_CACHE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"ok": ok, "fail": fail}, f, ensure_ascii=False,
                  separators=(",", ":"))
    os.replace(tmp, GAP_CACHE)


def _gap_lookup(ids, cc, fetch=None):
    """同一个市场一批 100 个 id 查一次 Apple lookup → {aid: {i, s}}。

    🔴 不能把不同市场的 id 混进同一个请求（generate_report.py 实测：
       即使带正确 country 参数，混合批次也会整批返回 resultCount=0）。
    """
    fetch = fetch or feed.http_get
    out = {}
    for i in range(0, len(ids), GAP_BATCH):
        chunk = ids[i:i + GAP_BATCH]
        url = "https://itunes.apple.com/lookup?id=" + ",".join(chunk) + "&country=" + cc
        try:
            res = fetch(url) or {}
        except Exception as e:
            print("[gap] lookup failed cc=%s n=%d: %s" % (cc, len(chunk), e),
                  file=sys.stderr)
            continue
        for x in (res.get("results") or []):
            aid = str(x.get("trackId") or "")
            icon = x.get("artworkUrl512") or x.get("artworkUrl100") or ""
            shots = (x.get("screenshotUrls") or [])[:MAX_SHOTS]
            if aid and (icon or shots):
                out[aid] = {"i": icon, "s": shots}
        if GAP_THROTTLE:
            time.sleep(GAP_THROTTLE)
    return out


def fill_media_gaps(media, ok=None, fail=None, limit=GAP_MAX_PER_RUN, fetch=None):
    """给缺图标/缺截图的 App 补抓；只补缺失、不覆盖已有图。

    返回 (ok, fail, stat)。成功进 ok 缓存，未命中累加失败次数；超过
    GAP_FAIL_MAX 的不再请求（Apple 侧确实没图的 App，天天打也没用）。
    """
    ok = dict(ok or {})
    fail = dict(fail or {})
    # 🔴🔴 12-02：排序改为「最新进榜优先」。
    #   旧实现按 media 的插入顺序（≈ 首次进榜日期，从旧到新）取前 limit 个
    #   → **后进榜的 App 永远排在尾部**，缺口永远追不上。
    #   media 的插入顺序来自 lookup_<date>.json 的文件名升序（每个 App 只在
    #   它首次进榜那天被 setdefault 插入），所以**倒序 = 最新进榜优先**。
    #   这符合实际需求：用户最常看的正是新进榜的 App，
    #   它们最该当天就拿到图标和截图。
    need = [aid for aid, v in reversed(list(media.items()))
            if (not v.get("i") or not v.get("s"))
            and aid not in ok and fail.get(aid, 0) < GAP_FAIL_MAX][:limit]
    if not need:
        return ok, fail, {"needed": 0, "hit": 0, "missing": 0}

    # 第一轮：按该 App 第一个上榜市场分组（c 已按字母序排好）
    by_cc = {}
    for aid in need:
        ccs = media[aid].get("c") or []
        by_cc.setdefault(ccs[0] if ccs else "us", []).append(aid)
    hit = {}
    for cc, aids in by_cc.items():
        hit.update(_gap_lookup(aids, cc, fetch=fetch))

    # 第二轮：首市场没命中的，换其余市场再试（仍按市场分组，不混批）
    rest = [a for a in need if a not in hit]
    if rest:
        by_cc2 = {}
        for aid in rest:
            for c in (media[aid].get("c") or [])[1:4]:
                by_cc2.setdefault(c, []).append(aid)
        for cc, aids in by_cc2.items():
            for k, v in _gap_lookup(aids, cc, fetch=fetch).items():
                hit.setdefault(k, v)

    for aid in need:
        if aid in hit:
            ok[aid] = hit[aid]
            fail.pop(aid, None)
        else:
            fail[aid] = fail.get(aid, 0) + 1
    return ok, fail, {"needed": len(need), "hit": len(hit),
                      "missing": len(need) - len(hit)}


def apply_gap_cache(media, ok):
    """把补抓结果合并进媒体库：**只补缺失**，绝不覆盖已有的官方图。"""
    n_icon = n_shot = 0
    for aid, g in ok.items():
        v = media.get(aid)
        if not v:
            continue
        if g.get("i") and not v.get("i"):
            v["i"] = g["i"]
            n_icon += 1
        if g.get("s") and not v.get("s"):
            v["s"] = (g["s"] or [])[:MAX_SHOTS]
            n_shot += 1
    return {"icon": n_icon, "shots": n_shot}


def main(gap_limit=GAP_MAX_PER_RUN):
    files = sorted(f for f in glob.glob(os.path.join(DATA, "lookup_*.json"))
                   if "cache" not in os.path.basename(f))
    media = {}
    # 🔴 11-22：先收集快照 category（页面口径的 isGame 来源），再算细分类。
    #    顺序不能反 —— 细分类口径依赖 isGame（游戏取 genres[1]，非游戏取 genres[0]）。
    app_cats = _collect_categories()
    for f in files:
        try:
            d = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        for aid, v in d.items():
            if not (aid and aid.isdigit()) or not isinstance(v, dict):
                continue
            icon = v.get("artworkUrl512") or v.get("artworkUrl100")
            shots = v.get("screenshotUrls") or []
            cur = v.get("currency")
            price = v.get("price")
            fmt = v.get("formattedPrice")
            # isGame 与页面严格一致：有快照 category 用快照的；没有则退回 lookup 自判
            cat = app_cats.get(aid)
            is_game = (cat == "Games") if cat else None
            genre = _secondary_genre(v.get("genres"), is_game)
            if not icon and not shots and not genre and not (cur and price is not None):
                continue
            entry = media.setdefault(aid, {"i": "", "s": [], "p": {}, "g": "", "c": [], "r": {}, "h": {}, "paid": 0})
            if icon and not entry["i"]:
                entry["i"] = icon
            if shots and len(shots) > len(entry["s"]):
                entry["s"] = shots[:MAX_SHOTS]
            if genre and not entry["g"]:
                entry["g"] = genre
            # 价格：按货币存，USD 优先保留（后者覆盖前者，取最新抓取）
            if cur and price is not None:
                entry["p"][cur] = [price, fmt or ""]

    # 上榜国家：从 snapshot 聚合，覆盖进已有/新增条目（只有榜单数据的 App 也纳入）
    app_cc = _collect_countries()
    for aid, ccs in app_cc.items():
        media.setdefault(aid, {"i": "", "s": [], "p": {}, "g": "", "c": [], "r": {}, "h": {}, "paid": 0})["c"] = ccs

    # 各市场最新榜位：app_id → 国家 → {榜型: 名次}（只有榜单数据的 App 也纳入）
    app_ranks = _collect_ranks()
    for aid, rr in app_ranks.items():
        media.setdefault(aid, {"i": "", "s": [], "p": {}, "g": "", "c": [], "r": {}, "h": {}, "paid": 0})["r"] = rr

    # 各市场历史最好名次：app_id → 国家 → 最好名次（覆盖已掉榜国家）
    app_hist = _collect_hist_best()
    for aid, hh in app_hist.items():
        media.setdefault(aid, {"i": "", "s": [], "p": {}, "g": "", "c": [], "r": {}, "h": {}, "paid": 0})["h"] = hh

    # 付费标记：上过付费榜即付费（独立于 price，补全价格缺失的漏标）
    paid_ids = _collect_paid()
    for aid in paid_ids:
        media.setdefault(aid, {"i": "", "s": [], "p": {}, "g": "", "c": [], "r": {}, "h": {}, "paid": 0})["paid"] = 1

    # ---- 🔴 11-25：补回被 11-22 lookup 瘦身裁掉的图片 ----
    #    lookup_<date>.json 从 11-23 起不再含 artworkUrl*/screenshotUrls，
    #    只靠它建库会让新进榜 App 永远没图。补抓结果落 media_gap.json 增量缓存。
    ok_gap, fail_gap, gap_stat = fill_media_gaps(media, limit=gap_limit)
    _save_gap_cache(ok_gap, fail_gap)
    gap_apply = apply_gap_cache(media, ok_gap)
    print("[gap] 待补 %d | 命中 %d | 未命中 %d | 本次补图标 %d / 补截图 %d | 缓存成功 %d / 连续失败 %d" % (
        gap_stat["needed"], gap_stat["hit"], gap_stat["missing"],
        gap_apply["icon"], gap_apply["shots"], len(ok_gap), len(fail_gap)))

    payload = {
        "_meta": {
            "generated_at": __import__("datetime").datetime.now(
                __import__("datetime").timezone.utc).isoformat(),
            "app_count": len(media),
            "source": "data/lookup_<date>.json + snapshot_<cc>_<type>_<ts>.json + Apple lookup 缺口补抓(media_gap.json)",
            "gap": {"needed": gap_stat["needed"], "hit": gap_stat["hit"],
                    "missing": gap_stat["missing"], "applied": gap_apply,
                    "cached_ok": len(ok_gap), "failed": len(fail_gap)},
            "note": "i=图标 p={货币:[数值价,商店原文]} g=二级分类 c=上榜国家码(全部历史) r={国家:{榜型:名次}}(最新榜位,非实时) h={国家:历史最好名次}(含已掉榜) paid=上过付费榜。图片直连苹果CDN,本站不存图。🔴 12-04：截图字段 s 已拆到 app_shots.json（hover 时按需加载）。",
        },
        "apps": media,
    }
    # 🔴 12-04：先把截图从 media 里摘出来，再写主文件。
    #    注意是「摘」不是「删」—— shots 单独成文件，两份都要落盘。
    #    🔴 顺序铁律：必须先摘后写，否则主文件仍带 s（等于没拆）。
    shots_map = {}
    for _aid, _v in media.items():
        _sh = _v.pop("s", None)
        if _sh:
            shots_map[_aid] = _sh

    with open(OUT, "w", encoding="utf-8") as fo:
        json.dump(payload, fo, ensure_ascii=False, separators=(",", ":"))

    shots_payload = {
        "_meta": {
            "generated_at": payload["_meta"]["generated_at"],
            "app_count": len(shots_map),
            "note": ("appid → 前3张苹果官方截图 URL 数组。12-04 从 app_media.json 拆出："
                     "截图占原文件 60.7%（8.00MB/13.93MB）且仅 hover 浮层使用，"
                     "拆出后首屏只需加载 app_media.json（图标+徽章）。"
                     "由 app_hover.js 在 hover 时按需 fetch。"),
        },
        "s": shots_map,
    }
    with open(SHOTS_OUT, "w", encoding="utf-8") as fo:
        json.dump(shots_payload, fo, ensure_ascii=False, separators=(",", ":"))
    print("→ %s (%d B, %d 个 App 有截图)" % (
        SHOTS_OUT, os.path.getsize(SHOTS_OUT), len(shots_map)))

    with_icon = sum(1 for v in media.values() if v["i"])
    with_shots = len(shots_map)   # 🔴 12-04：s 已摘到 shots_map，不能再读 media
    with_price = sum(1 for v in media.values() if any(
        isinstance(p, list) and p[0] and p[0] > 0 for p in v["p"].values()))
    with_genre = sum(1 for v in media.values() if v["g"])
    with_cc = sum(1 for v in media.values() if v["c"])
    with_rank = sum(1 for v in media.values() if v.get("r"))
    cc_rank_pairs = sum(len(v.get("r") or {}) for v in media.values())
    with_paid = sum(1 for v in media.values() if v.get("paid"))
    paid_noprice = sum(1 for v in media.values()
                       if v.get("paid") and not any(
                           isinstance(p, list) and p[0] and p[0] > 0
                           for p in v["p"].values()))
    print("→ %s (%d B)" % (OUT, os.path.getsize(OUT)))
    print("App %d | 图标 %d | 截图 %d | 付费(价格) %d | 付费(榜单) %d | 付费缺价 %d | 二级分类 %d | 有国家 %d | 有榜位 %d(%d 国对) | 源文件 %d" % (
        len(media), with_icon, with_shots, with_price, with_paid, paid_noprice,
        with_genre, with_cc, with_rank, cc_rank_pairs, len(files)))

    # ---- 🔴 11-22：派生轻量 genre_map.json（供全站二级分类筛选器用）----
    # app_media.json 有 11.5MB（加载要 9s+），而筛选器只需要「appid → 细分类」。
    # 单独输出一个 ~150KB 的映射，各页面加载它即可获得筛选能力，
    # **无需改动任何页面的生成器**（按 App 名链接里的 appid 匹配即可）。
    # 口径与 app_media.json 的 g 字段**同源**（同一个 secondary_genre）。
    gm = {}
    for aid, v in media.items():
        g = v.get("g")
        if g:
            gm[aid] = g
    gpayload = {
        "_meta": {
            "generated_at": payload["_meta"]["generated_at"],
            "count": len(gm),
            "note": "appid → 细分类（英文）。口径见 genre_taxonomy.py：游戏取 genres[1]（真二级分类），非游戏取 genres[0]（一级分类，因 App Store 非游戏无第二层）。",
        },
        "g": gm,
    }
    with open(GENRE_MAP_OUT, "w", encoding="utf-8") as fo:
        json.dump(gpayload, fo, ensure_ascii=False, separators=(",", ":"))
    print("→ %s (%d B, %d 个 App)" % (GENRE_MAP_OUT, os.path.getsize(GENRE_MAP_OUT), len(gm)))


if __name__ == "__main__":
    # 🔴 #87 护栏纪律：本脚本全量读 87 份 lookup（约 2.6GB 磁盘），属重脚本。
    #    只在生产机装 RLIMIT_AS 护栏，本地开发目录不受影响。
    import mem_guard
    mem_guard.maybe_install()
    # 首次部署用 --gap-full 一次补齐全部历史缺口；日常 9:55 cron 保持默认限量。
    lim = 10 ** 9 if "--gap-full" in sys.argv else GAP_MAX_PER_RUN
    main(gap_limit=lim)
