#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
原始榜单数据页（AppID 中心 · 可筛选）
=====================================
把当日采集到的全部快照（63 国 × 免费榜/付费榜/畅销榜 × Top100）整理成
「以 App 为中心」的可筛选页面 raw.html：
  - 每一行 = 一个 AppID（跨国家 / 跨免费·付费榜去重合并）
  - 列：App（商店链接）· 开发者 · 分类
        · **上架**（App Store 商店上架至今：日期 + 天数 + 刚上架标记）
        · **上榜**（进入我方榜单至今：上榜天数 + 当前连续在榜天数 + 新上榜标记）
        · 榜单类型标签（免费/付费/畅销）· 国家标签（🌍N 国摘要 + Top2 名次 + 展开）
        · 最佳排名
  - 🔴 11-21 排版铁律：**同一事实在一行里只出现一次**。
    App 名后不再挂重复徽章（游戏/非游戏、付费、💰价格、📱二级分类、🌍N国）——
    它们分别与分类列、榜单类型列、国家标签列重复。密集表格内只保留图标 + hover，
    明细下沉到 hover 卡片。
  - 🔴 11-21 语义铁律：**「上架天数」≠「上榜天数」**，是两个独立维度，各自成列各自成筛选器。
      · 上架天数 releaseDays = App Store **商店上架**至今（Apple 官方 releaseDate）
      · 上榜天数 chartDays  = **首次进入我方榜单**→最新日（含中间断档）
      · 在榜天数 streakDays = 当前**连续在榜**时长（断档后重置）
      · 「当日新上榜」= streakDays == 1（连续在榜段起点是数据日）
    实测：releaseDays≤1 只有 2 个 App，而 streakDays==1 有 2585 个（差 1000 倍）。
    → 旧代码把 releaseDays 派生标记叫「新上榜」，名不副实，已修正。
  - 顶部真实筛选器（纯前端，无后端）：
      · 榜单类型：全部 / 免费榜 / 付费榜 / 畅销榜
      · 游戏筛选：全部 / 仅游戏 / 仅非游戏
      · Apple Watch：支持 / 不支持
      · **上架天数 ≤**（商店上架至今，留空=不限）
      · **上榜天数 ≤**（进入榜单至今，留空=不限）
      · 国家标签（可点击多选，OR 关系，空=全部；默认折叠 + 可搜索）
      · 名称 / 开发者 关键词搜索
零第三方依赖（仅标准库）。每日由 run_pipeline.py 调用。
"""
import os
import sys
import json
import glob
import re
import datetime
import html as _html
import appstore_feed as feed
import watch_support
# 🔴 11-22：细分类口径的**唯一来源**（与 build_app_media.py 共用，禁止各写一份）
import genre_taxonomy

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")
RAW = os.path.join(BASE, "raw.html")


def parse_genre_zh():
    """从 app_hover.js 的 GENRE_ZH 解析「主分类英→中」映射。

    🔴 为什么从 JS 源码解析而不是在 Python 里再写一份：
    同一份映射（分类中英文）在本项目里出现两次就会分叉 —— 分类列显示「游戏」
    而 hover 卡片显示「Games」，用户看到的是两个不一致的名字。
    app_hover.js 是这套映射的单一来源，Python 侧只做读取。

    GENRE_ZH 里既有主分类（Games/Utilities/...）也有二级分类（Puzzle/Simulation/...），
    这里只取主分类 —— 二级分类由 app_hover.js 的 writeCat() 在运行时写进分类列。
    """
    src = os.path.join(BASE, "app_hover.js")
    try:
        txt = open(src, encoding="utf-8").read()
    except OSError:
        return {}
    m = re.search(r"var\s+GENRE_ZH\s*=\s*\{(.*?)\}\s*;", txt, re.S)
    if not m:
        return {}
    out = {}
    # key 可能带引号（'Photo & Video'）也可能不带（Games）—— 两种都要匹配。
    # 非贪婪 + 允许引号，避免把相邻条目吞进同一个 key。
    for key, val in re.findall(r"'?([A-Za-z][A-Za-z &'&\-]*?)'?\s*:\s*'([^']*)'", m.group(1)):
        out[key.strip()] = val
    # 🔴 补齐 GENRE_ZH 里缺失的主分类 —— 分类列必须显示中文，
    # 否则会出现「分类列写 Games、上架列/hover 写游戏」的中英混排不一致。
    for k, v in (("Catalogs", "目录"), ("Stickers", "贴纸")):
        out.setdefault(k, v)
    return out


def _secondary_genre(genres, is_game=None):
    """细分类取值的**唯一口径**在 genre_taxonomy.py（两个生成器共用，禁止各写一份）。

    简述：游戏侧取 genres[1]（App Store 真二级分类：解谜/模拟/策略/冒险…）；
    非游戏侧取 genres[0]（一级分类：财务/效率/社交…）—— 因为 App Store 官方
    分类树里非游戏本来就没有第二层，genres[1] 只是「相关标签」。
    详见 genre_taxonomy.py 的完整裁定与实测数据。
    """
    return genre_taxonomy.secondary_genre(genres, is_game)


def now():
    return datetime.datetime.now(datetime.timezone.utc)


def _parse_release_dt(rd):
    """把 RSS/lookup 的 releaseDate 字符串解析成 datetime（带时区）。

    🔴 11-22 坑：不能用 `[:19]` 截断 —— 那会把末尾的时区偏移（`-07:00`）
    切掉，`fromisoformat` 随即抛错 → 全部解析失败 → 跨区差异被误报为 0。
    必须保留完整 ISO 串。
    """
    if not rd:
        return None
    try:
        return datetime.datetime.fromisoformat(str(rd).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def _rel_days(rd, ref=None):
    """releaseDate → 上架天数（int）。无法解析返回 None。

    负值（未来日期）返回负数而不钳成 0 —— 上层据此判定「数据异常」，
    与「刚上架 0 天」区分开。Apple 时区错位确实会产生未来日期。
    """
    dt = _parse_release_dt(rd)
    if dt is None:
        return None
    ref = ref or now()
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return (ref - dt).days


def latest_snapshots():
    """返回 {(country, type): latest_snapshot_dict}，每个段取时间戳最新的一份。

    走 appstore_feed.iter_snapshots_latest 的文件名快路径：只解析每段最新的一份
    （≈51 份），不再 json.load 全部 2000+ 份快照。原实现虽然只保留了每段最新，
    但**每个文件都要读一遍**，内存峰值因此高达 358MB（见 appstore_feed 注释）。
    """
    return feed.iter_snapshots_latest(DATA)


def _load_lookup_for(data_date):
    """读取 data_date 当天的 lookup_YYYY-MM-DD.json；若不存在回退到 ≤ 该日期 的最近一份。

    返回 {app_id: lookup_dict}。失败时返回 {}（merge 阶段所有字段都会是 None，不影响主流程）。
    """
    target = os.path.join(DATA, f"lookup_{data_date}.json")
    path = target if os.path.exists(target) else None
    if path is None:
        # 回退：选 ≤ data_date 的最近一份
        cands = sorted(glob.glob(os.path.join(DATA, "lookup_*.json")))
        # 文件名格式 lookup_YYYY-MM-DD.json
        cands = [c for c in cands if os.path.basename(c).startswith("lookup_")
                 and len(os.path.basename(c)) == len("lookup_2026-09-20.json")]
        cands = [c for c in cands if os.path.basename(c)[7:17] <= data_date]
        path = cands[-1] if cands else None
    if path is None or not os.path.exists(path):
        return {}
    try:
        raw = json.load(open(path, encoding="utf-8"))
    except Exception:
        return {}
    # lookup 文件结构：{"<app_id>": {trackId, trackName, ...}}
    if isinstance(raw, dict):
        # 如果顶层是 list，转成 dict
        if raw and isinstance(next(iter(raw.values())), list):
            # 防御：极少数格式
            return {str(item.get("trackId")): item for item in next(iter(raw.values())) if item.get("trackId")}
        return {str(k): v for k, v in raw.items()}
    return {}


def build_apps(target_date=None):
    """聚合为 AppID 中心的记录列表（含筛选所需全部字段）。

    🔴 11-21 语义裁定：这里产出的三个标记是「**上架**」维度（App Store 商店上架），
    **不是**「上榜」维度（进入我方榜单）：
      - newToday：releaseDays ≤ 1（昨天/今天上架，且当前在该段榜单）。
      - newWeek ：releaseDays ≤ 7（近 7 天内上架，且当前在该段榜单）。
      - recentRelease：releaseDays ≤ 180。
    （旧实现用"快照差集"对比，被 collect 中某段 SKIP 导致 prev snapshot 跨
    多天时会误判：老 App 重新进榜会被标成"当日新上榜"。改用 releaseDays 后
    与 Apple 上架时间严格对应，不再依赖每日采集完整性。）

    「上榜」维度由 compute_chart_stats() 从快照轨迹单独推导（chartDays /
    streakDays / chartEnteredToday），两个维度互不代替。

    target_date=None 表示用最新一份 snapshot per (cc,type)；
    target_date='YYYY-MM-DD' 表示取该日期 23:59:59 之前每段最新一份 snapshot，
    用于补跑历史归档（要求该日期有采集）。
    """
    # 快路径：只解析「每段最新一份」≈51 份，而不是全部 2054 份。
    # 结果与旧的 groups/flat → v[-1] 写法逐字节等价（见 iter_snapshots_latest 的注释），
    # 但单次调用的峰值 RSS 从 358MB 降到约 20MB 量级。
    # 注意：build_history() 需要全量历史，仍走 iter_snapshots()，本函数不碰它。
    if target_date is None:
        snaps = feed.iter_snapshots_latest(DATA)
        data_date = feed.latest_snapshot_date(DATA)
    else:
        # 选 <= target_date 23:59:59 的最新 snapshot
        snaps = feed.iter_snapshots_latest(DATA, cutoff_ts=target_date + "T23:59:59")
        data_date = target_date

    agg = {}
    # 读取 lookup 缓存（含 watch + 元数据，由 collect.py 阶段持久化）—— 缺失项
    # 在 collect.py 走 iTunes lookup API 自动填充。本文件不再单独做 lookup。
    lookup = watch_support.load_cache()
    # 🔴 11-22 新增：二级分类需要**完整** lookup（含 genres 数组）。
    #    watch_support.load_cache() 读的是 lookup_cache.json —— 那是**精简版**
    #    （MEMORY 已记：lookup_cache.json 无图片/分类），里面**没有 genres 字段**
    #    → 用它取二级分类永远返回空串。
    #    所以额外读一份当天的 lookup_<date>.json（完整版）。
    #    ⚠️ 内存注意：服务器上 lookup_<date>.json 可达 72MB → 只取需要的字段，
    #    立刻丢弃原 dict，避免常驻。
    full_lookup = _load_lookup_for(data_date)
    genres_map = {}
    for _aid, _v in full_lookup.items():
        _g = _v.get("genres")
        if isinstance(_g, list) and _g:
            genres_map[_aid] = _g
    full_lookup = None   # 立即释放
    # 🔴 11-22 上架天数修正（第一现场）：
    #   Apple RSS 的 `im:releaseDate` 是**该国家区的本地上架日**，不是全球统一首发日。
    #   旧实现 `agg.get(aid) is None` 时才写日期 → **first-wins**，
    #   取到的是「遍历时第一个遇到的国家区」的值 → 同一个 App 的上架天数
    #   取决于 snaps 的遍历顺序（实质随机）。
    #   服务器实测（2026-11-21，189 段 / 6513 个有日期的 App）：
    #     跨区 releaseDate 不一致 = 796 个（12.2%），最大差 4813 天。
    #     例 500003565：ca/us = 2012-02-22（真首发），au/mx/gb/es = 2024~2025（分区上架）。
    #   修法：**先收集每个 App 在所有国家区的日期，再取最早已知值**；
    #   并保留来源（国家区）与冲突信息，让口径可追溯。
    rel_candidates = {}   # app_id -> {country: (iso_str, days)}
    for (country, type_), d in snaps.items():
        for r in d.get("charts", []):
            aid = str(r.get("app_id"))
            if not aid:
                continue
            rd = r.get("releaseDate", "")
            if rd:
                slot = rel_candidates.setdefault(aid, {})
                # 同一国家区可能出现多次（free/paid/grossing 三榜），取该区最早
                prev = slot.get(country)
                if prev is None or str(rd) < str(prev[0]):
                    slot[country] = (str(rd), _rel_days(rd))
            e = agg.get(aid)
            if e is None:
                lk = lookup.get(aid) or {}
                e = {
                    "id": aid,
                    "name": r.get("name", ""),
                    "developer": r.get("developer", ""),
                    "category": feed.canon_category(r),
                    "url": "#",  # 在聚合完成后统一替换为 qimai 链接
                    "releaseDate": "",
                    "releaseDays": None,
                    "charts": set(),
                    "countries": set(),
                    "appear": [],
                    "bestRank": 999,
                    "isWatch": bool(lk.get("watch", False)),
                    # ↓ 来自 iTunes lookup（用于初期机会评分 + 详情页展示）
                    "ratingCount": lk.get("userRatingCount"),
                    "rating": lk.get("averageUserRating"),
                    "price": lk.get("price"),
                    # 🔴 11-29：币种与本币价（price 的币种曾随国家遍历顺序漂移，
                    #    见 generate_report.raw_lookup 的修复）。priceUsd 优先给
                    #    美区价（currency=USD）；查不到美区的 App 才有 priceLocal。
                    "priceCurrency": lk.get("currency") or lk.get("priceCurrency"),
                    "priceLocalPrice": lk.get("priceLocalPrice"),
                    "formattedPrice": lk.get("formattedPrice", ""),
                    "lastUpdate": (lk.get("currentVersionReleaseDate") or "")[:10],
                    "version": lk.get("version", ""),
                    "size": lk.get("fileSizeBytes"),
                    "appleGenre": lk.get("primaryGenreName", ""),
                    # 🔴 11-22 新增：**细分类**（供二级分类筛选器用）。
                    #    口径见 _secondary_genre()：游戏侧取 genres[1]（真二级分类，
                    #    如解谜/模拟/策略/冒险）；非游戏侧取 genres[0]（一级分类，
                    #    如财务/效率/社交 —— App Store 非游戏本来就没有第二层）。
                    #    为什么放这里而不是依赖 app_media.json 的 g 字段：
                    #    media 是**异步加载**的 8MB 文件，加载完成前筛选器不可用；
                    #    放进 APPS 数据 → 与 category 列同样是纯前端字段，开箱即用。
                    #    ⚠️ 值在聚合完成后统一回填（见下方 isGame 派生处），
                    #    因为它依赖 isGame，必须与页面游戏判定严格一致。
                    "genre": "",
                }
                agg[aid] = e
            e["charts"].add(type_)
            e["countries"].add(country)
            e["appear"].append({"c": country, "t": type_, "rank": r.get("rank", 999)})
            e["bestRank"] = min(e["bestRank"], r.get("rank", 999))

    # 🔴 11-22：统一确定每个 App 的上架日（跨区取最早），并派生三个标记。
    #    口径说明（写进页面文案，避免用户误读）：
    #      releaseDate = **已知最早上架日**（跨国家区取 min），
    #                   它是「该 App 最早进入过我们观测到的任一国家区商店」的日期。
    #                   ⚠️ 不等于 Apple 官方的「全球首发日」—— 我们只能观测到
    #                   采集覆盖到的国家区，未覆盖的更早上架无从得知。
    #      releaseDays = 距今天数。
    #    三个标记（上架维度，与「上榜」维度严格分开）：
    #      newToday      = releaseDays ∈ [0,1]   刚上架
    #      newWeek       = releaseDays ∈ [0,7]   本周上架
    #      recentRelease = releaseDays ∈ [0,180] 新上架
    #    ⚠️ 必须**在聚合完成后**统一计算：旧实现按各区 OR 合并，
    #       等于「只要任一区是刚上架就算刚上架」→ 与统一口径不一致。
    for aid, e in agg.items():
        slot = rel_candidates.get(aid) or {}
        # 取各区最早（按解析出的日期比较，不是字符串比较 —— 字符串比较在
        # 不同时区偏移下可能与真实时间序不一致）
        best_cc = None
        best_dt = None
        best_days = None
        for cc, (rd, days) in slot.items():
            dt = _parse_release_dt(rd)
            if dt is None:
                continue
            if best_dt is None or dt < best_dt:
                best_dt, best_cc, best_days = dt, cc, days
        # 全部国家区都没有日期 → 回退到 lookup（美区口径，作为下界参考）
        lk = lookup.get(aid) or {}
        lk_rd = lk.get("releaseDate") or ""
        if best_dt is None and lk_rd:
            best_days = _rel_days(lk_rd)
            if best_days is not None:
                best_cc = "us(lookup)"
        e["releaseDate"] = (best_dt.strftime("%Y-%m-%d") if best_dt else "")
        e["releaseDays"] = best_days
        e["releaseDateSource"] = best_cc or ""
        # 跨区冲突留痕：知道「存在分区上架日差异」，页面才能诚实标注口径
        e["releaseDateSpread"] = (max(d for _, d in slot.values() if d is not None)
                                  - min(d for _, d in slot.values() if d is not None)) if len(slot) > 1 else 0
        e["releaseDateCountries"] = len(slot)
        e["newToday"] = (best_days is not None and 0 <= best_days <= 1)
        e["newWeek"] = (best_days is not None and 0 <= best_days <= 7)
        e["recentRelease"] = (best_days is not None and 0 <= best_days <= 180)

    apps = []
    for e in agg.values():
        e["charts"] = sorted(e["charts"], key=lambda t: 0 if t == "free" else 1)
        e["countries"] = sorted(e["countries"], key=lambda c: [x[0] for x in feed.COUNTRIES].index(c) if c in [x[0] for x in feed.COUNTRIES] else 99)
        e["appear"].sort(key=lambda x: (x["rank"]))
        # 🔴 11-21：每国最佳名次（同一 App 在同一国可能同时在 3 个榜上，取最好名次）。
        # 直接编进国家标签文本，省掉一整列，也避免撑开表格。
        _bbc = {}
        for _x in e["appear"]:
            _cur = _bbc.get(_x["c"])
            if _cur is None or _x["rank"] < _cur:
                _bbc[_x["c"]] = _x["rank"]
        e["bestByCountry"] = _bbc
        # 游戏 / 非游戏 判定（基于标准化后的分类名，语言无关）
        e["isGame"] = (e["category"] == "Games")
        # 🔴 11-22：细分类在 isGame 定案后**统一回填**。
        #    为什么要延后：细分类的口径依赖 isGame（游戏取 genres[1]，
        #    非游戏取 genres[0]）。若在聚合阶段就按 lookup 的 genres[0]=='Games'
        #    自行判定，会出现「筛选器里归在游戏组，但细分类是『财务』」的
        #    自相矛盾（榜单 category 与 lookup genres 偶尔不一致）。
        #    这里以**页面唯一口径**（榜单快照的 category）为准。
        e["genre"] = _secondary_genre(genres_map.get(e["id"]), e["isGame"])
        # 统一替换为七麦数据链接（PC 端可正常打开，替代 Apple trackViewUrl）
        e["url"] = feed.qimai_url(e["id"], feed.pick_country(e["countries"]))
        apps.append(e)
    apps.sort(key=lambda a: a["bestRank"])
    return apps, data_date, len(snaps)


CSS = """
* { box-sizing: border-box; }
body { font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif; margin:0; background:#f5f6f8; color:#1f2329; line-height:1.55; }
.wrap { max-width:1180px; margin:0 auto; padding:24px 18px 60px; }
h1 { font-size:22px; margin:0; }
.sub { color:#8a8f99; font-size:12px; margin:3px 0 6px; }
/* 🔴 11-21 排版整改：筛选面板曾占 186px（首屏只剩 8-9 行数据）。
   压缩：padding 14→10、row gap 14/22→8/16、控件 padding 5px→3px、
   chips 与标题行并排（原本独立一行）。目标面板 ≤120px。 */
.panel { background:#fff; border:1px solid #e6e9ef; border-radius:12px; padding:10px 14px; margin:10px 0; box-shadow:0 1px 3px rgba(0,0,0,.04); }
.panel .row { display:flex; flex-wrap:wrap; gap:8px 10px; align-items:center; }
/* 🔴 11-22 排版：gap 从 16px 收到 10px。
   7 个 fgroup 之间的横向 gap 是 6×16=96px —— **算总宽时漏掉它**，
   于是「fgroup 宽度合计 1111 < row 1114」看起来够，实际所需是
   1111 + 96 = 1207px，仍差 93px → 「搜索」掉到第二行。
   gap 收到 10px 后总需 1111 + 60 = 1171px，仍差 57px，
   所以还要压缩「Apple Watch」组（184px，最宽）。 */
.fgroup { display:flex; align-items:center; gap:7px; font-size:13px; color:#343a40; }
.fgroup > b { font-size:12px; color:#8a8f99; font-weight:600; }
select, input[type=text], input[type=number] { font-size:13px; padding:3px 7px; border:1px solid #dde2ea; border-radius:8px; background:#fff; color:#1f2329; }
input[type=text] { width:170px; }
.toggle { display:inline-flex; align-items:center; gap:5px; cursor:pointer; user-select:none; }
.toggle input { width:15px; height:15px; }
/* chips 现在与「国家标签」标题同行（flex 容器内）—— inline-flex 才不会另起一行 */
.chips { display:inline-flex; flex-wrap:wrap; gap:4px; vertical-align:middle; flex:1 1 auto; min-width:0; }
.chip-more { border-style:dashed; color:#868e96; cursor:pointer; }
.cc-fold { font-size:11px; color:#1c7ed6; cursor:pointer; user-select:none; }
.cc-fold:hover { text-decoration:underline; }
.chip { cursor:pointer; border:1px solid #dde2ea; background:#fff; border-radius:20px; padding:1px 7px; font-size:11px; color:#495057; white-space:nowrap; line-height:1.7; }
.chip.on { background:#3b5bdb; border-color:#3b5bdb; color:#fff; }
.count { font-size:12px; color:#8a8f99; margin:10px 0 4px; }
table { width:100%; border-collapse:collapse; font-size:12.5px; margin-top:6px; }
th,td { text-align:left; padding:6px 8px; border-bottom:1px solid #eef0f3; vertical-align:middle; }
/* 🔴 11-21 排版整改：表头曾高达 53px（单行文字却占 53px），
   白白吃掉首屏 1/3 空间。根因：th 的 padding 上下各 6px + 行高，
   在 table-layout:fixed 下 sticky 表头行盒被撑到 53px。
   修法：表头用更紧的 padding + 固定 line-height，显式压到 ~28px。 */
th { padding:5px 8px; line-height:1.35; font-size:12px; height:28px; }
thead th { vertical-align:middle; }
/* 🔴 11-21：a11y 样式里的 word-break:break-word + overflow-wrap:anywhere 会让中文
   逐字断行（"印度尼西亚"拆成 4 行）。中文本身没有词边界，逐字断行毫无意义 ——
   正确做法是 word-break:normal，让换行只在标签/空格处发生。 */
th,td { word-break:normal; overflow-wrap:break-word; }
th { color:#8a8f99; font-weight:600; background:#f8f9fb; position:sticky; top:0; }
.name a { color:#1f2329; text-decoration:none; }
.name a:hover { color:#3b5bdb; text-decoration:underline; }
/* 🔴 11-21 排版整改：App 名单行截断。
   最长 App 名 93 字符，不截断必然折行 → 行高暴涨（实测 94px → 首屏仅 9 行）。
   做法：**flex 布局** —— 图标固定宽、名字 flex:1 自动省略、徽章 flex:none 不被压。
   🔴 不要用 `calc(100% - Npx)` 预留徽章空间：徽章是 inline 兄弟节点，
   百分比是相对包含块算的，预留多了名字被白截短（「Terr...」「Chat...」）。
   用 flex 让浏览器自己分配，名字拿到「图标 + 徽章之外的全部空间」。 */
.name a { display:inline-flex; align-items:center; max-width:100%; vertical-align:middle; }
.name a .app-mini-icon { flex:none; }
.nm { flex:1 1 auto; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; vertical-align:middle; }
.name a .badge-watch { flex:none; }
.name a:hover .nm { text-decoration:underline; }
/* 上架列：绝对日期 + 天数 同一格内紧凑排布
   🔴 分隔符「·」放在 up-d 之后（up-d 带 padding-right），不要放在 up-t 前面 ——
      否则读作「2011-11-17· 5483 天」，分隔号贴着日期反而更难读。 */
.up { color:#868e96; white-space:nowrap; }
.up-d { display:inline; font-variant-numeric:tabular-nums; padding-right:10px; position:relative; }
.up-d::after { content:"·"; position:absolute; right:1px; color:#c8ccd2; font-weight:400; }
.up-t { display:inline; color:#adb5bd; font-variant-numeric:tabular-nums; }
/* 🔴 11-21 语义修正：「上架」和「上榜」是两列两个事实，样式上也必须分开，
   否则用户看到两个相似的时间列会以为是重复信息（正是排版整改要消灭的东西）。
   上架列 = 商店上架（灰，弱）；上榜列 = 榜单出现（青，强 —— 这才是选品要看的）。 */
.ch { color:#0c8599; white-space:nowrap; font-variant-numeric:tabular-nums;
      /* 🔴 11-22 CDP 验收发现：上榜列 342/6542 格视觉溢出（scrollWidth 123 > clientWidth 116）。
         内容是「天数 + 连续天数后缀 + 最多 4 个徽章」，最宽组合放不下 116px。
         修法分三层：① 文本紧凑化（≥90 天 → 90+天、徽章间距 5→3px）；
         ② 3 徽章时省略 streak 后缀（streak=1 是弱信息，语义在 title 里）；
         ③ 本列横向 padding 8→5px（内容可用宽 100 → 106px）+ overflow:hidden 兜底。
            **不会溢到相邻列**（那才是真视觉污染）。完整语义在 .ch-d 的 title 里。 */
      overflow:hidden; }
td.ch { padding-left:5px; padding-right:5px; }
.ch-d { display:inline; font-weight:600; }
/* 🔴 11-22：在榜天数改为「·Nd」紧凑后缀（完整含义进 title）——
   原「在榜 86 天」占 49px，与主数值挤在一起读不出来，
   且带「新上榜」标记时列宽 116px 溢出换行 → 行高 35px 撑到 53px。 */
.ch-streak { display:inline-block; margin-left:4px; font-size:10px; color:#adb5bd; font-weight:400; }
/* 🔴 11-22：上架列与上榜列的标记**统一改成小圆标**（文字「今 / 近7 / 新」，
   完整语义进 title）。原因：文字徽章宽 42px，上架列要同时装「日期+天数+标记」
   最宽需 186px，上榜列 116px 根本装不下 → 内容换行 → 同行所有 td 等高
   → 行高 35px 撑到 73px（实测 6410/6513 行都是 73px）。 */
.up-tag { display:inline-block; margin-left:3px; width:18px; height:16px; padding:0;
          text-align:center; border-radius:8px; font-size:9px; line-height:16px;
          font-weight:600; vertical-align:1px; }
.up-today { background:#ffe3e3; color:#c92a2a; }
.up-week  { background:#fff3bf; color:#e67700; }
.up-new   { background:#e6fcf5; color:#0c8599; }
/* 🔴 11-22 四粒度「新进榜」标签：
   首=全球首次上榜 · 市=新市场首登 · 榜=段级首登 · 回=回归榜
   颜色刻意区分：首（绿，最强信号）/ 市（蓝）/ 榜（灰蓝）/ 回（橙，回来了但不是首次） */
.up-first { background:#d3f9d8; color:#2b8a3e; }
.up-mkt   { background:#e7f5ff; color:#1971c2; }
.up-seg   { background:#eef2ff; color:#3b5bdb; }
.up-re    { background:#fff4e6; color:#e8590c; }
tr.hl-mkt  { background:#f8fbff; }
tr.hl-re   { background:#fffaf3; }
/* 🔴 11-22：cell 的 max-width 必须与 <th> 的 width 完全一致。
   table-layout:fixed 下单元格内容宽度由 th 决定，若 max-width 与 th 不符
   （原 .dev 是 126px 而 th 是 112px），overflow:hidden 仍会失效 → scrollWidth 647px
   → 内容换行 → 同行所有 td 等高 → 行高从 35px 撑到 73px。 */
/* 🔴 11-22 更关键：a11y 注入的 `overflow-wrap:break-word` 会让长单词**在字符间断行**，
   于是内容是「换行」而不是「溢出」→ text-overflow:ellipsis 永远不触发 → 行高暴涨。
   开发者名常是 647px 的无空格长单词（如 "GLOBILE BILISIM BILGISAYAR HIZMETLERI IL"），
   实测 4629/6513 行因此被撑到 73px。
   解法：这两列显式 `overflow-wrap:normal` → 超长部分横向溢出被 overflow:hidden 裁掉
   → ellipsis 生效 → 单行。 */
.dev { color:#495057; overflow:hidden; }
.cats { color:#868e96; overflow:hidden; }
/* 🔴 11-22：序号列「▸ 12」里的空格是断行点 → 34px 列装不下就换行成 2 个行盒
   → 同行所有 td 等高 → 行高 35px 撑到 53px（实测 6410/6513 行）。
   white-space:nowrap 断掉这个断行点。 */
.idx { white-space:nowrap; }
/* 🔴 11-22：td 是 display:table-cell，text-overflow:ellipsis 在它身上**不可靠**
   （计算样式全对，但 scrollWidth 仍是 647px）。
   正确做法跟 App 名一样：文本包一层元素，由内层负责截断。
   🔴 但内层必须 display:inline-block —— display:block 的块级元素在 overflow:hidden
   截断后，td 仍会产生「匿名行盒」承载溢出内容（实测 td2 有 3 个行盒）。
   inline-block + max-width:100% → 只占 1 个行盒。 */
.dv, .ct { display:inline-block; max-width:100%; vertical-align:middle;
           overflow:hidden; text-overflow:ellipsis; white-space:nowrap;
           overflow-wrap:normal; word-break:normal; }
/* 🔴 11-22：细分类（.cg）必须**在 .ct 内部**作为行内片段。
   若做成 .ct 的兄弟节点 → 两个 inline-block 在 96px 分类列里放不下就换行
   → 同行所有 td 等高 → 行高暴涨（MEMORY 已记的典型踩坑）。
   放进 .ct 内 → .ct 整体负责单行截断，ellipsis 生效。 */
.cg { color:#a5adb8; }
/* 🔴 11-21：badge-today / badge-week / badge-new / badge-game / badge-nongame
   已全部删除 —— 它们都是重复信息（可由上架天数、分类列推出）。
   badge-watch 保留（唯一信号：支持 Apple Watch），压缩为单个 ⌚ 图标。 */
.badge-watch   { background:#f3f0ff; color:#6741d9; font-size:11px; padding:0 4px; border-radius:4px; margin-left:4px; font-weight:700; display:inline-block; }
tr.hl-watch    { background:#faf5ff; }
tbody tr:not(.detail):hover { background:#f8f9fb; }
tbody tr:not(.detail) { cursor:pointer; }
tr.detail > td { border-bottom:1px solid #e6e9ef; }
svg circle:hover { r:4; }
.tag-t { background:#eef2ff; color:#3b5bdb; font-size:10px; padding:1px 6px; border-radius:4px; margin:1px 3px 1px 0; display:inline-block; white-space:nowrap; }
/* 🔴 11-21：榜单类型列的 tag 曾换行（「付费」一行、「畅销」下一行），
   撑高整行到 56px。裁定：榜单类型是**一组枚举**，应该在同一行内排开。
   用 inline-flex + flex-wrap:nowrap 保证整组不折行。 */
td.charts-cell { white-space:nowrap; }
td.charts-cell .tag-t { margin-right:2px; }
/* 🔴 11-21：国家标签列曾用 display:inline-block + 多国标签全量展开，
   把表格列撑得极宽、整页没法读。改为紧凑行内流式 + 固定最大宽度，
   超出部分横向滚动（列本身不再无限变宽）。 */
/* 🔴 11-21：a11y 注入的 word-break:break-word + overflow-wrap:anywhere 会把中文
   逐字断行（"印度尼西亚"被拆成 4 行，单元格高达 236px）。
   .tag-c 必须 display:inline-block —— inline 元素的 white-space:nowrap
   挡不住父级的断行规则，只有 inline-block 本身才成为不可拆的原子。 */
.tag-c { background:#f1f3f5; color:#495057; font-size:10px; padding:1px 5px; border-radius:4px; margin:1px 3px 1px 0; display:inline-block; text-decoration:none; white-space:nowrap; }
.tag-c:hover { background:#e7f5ff; color:#1c7ed6; }
.tag-c-more { background:#e7f5ff; color:#1c7ed6; font-size:10px; padding:1px 5px; border-radius:4px; margin:1px 2px 1px 0; display:inline-block; cursor:pointer; white-space:nowrap; font-weight:600; }
.tag-c-more:hover { background:#d0ebff; }
/* 🔴 11-21：覆盖广度摘要 —— 一眼看清「这个 App 铺到几个市场」，不用数标签 */
.cc-sum { font-size:10px; color:#5f5e5a; background:#f1efe8; border-radius:4px; padding:1px 5px; margin:1px 4px 1px 0; white-space:nowrap; font-weight:500; }
/* 国家标签格：word-break:normal 让换行只发生在标签之间（标签本身 inline-block 不拆） */
.cc-th, td.cc-cell { word-break:normal; overflow-wrap:normal; }
/* 🔴 11-21：国家标签列曾 2 行（摘要+tag 一行、Top3 换行）→ 行高 56px。
   290px 列宽下「🌍N 国 + 3 个国名 + #名次 + +N」应能挤进一行；
   若某 App 的国名过长（如「印度尼西亚」），允许这一格换行但不影响其它格。 */
td.cc-cell { line-height:1.35; }
tr.hl-today { background:#fff5f5; }
tr.hl-week  { background:#fffaf0; }
.foot { color:#8a8f99; font-size:11px; margin-top:22px; text-align:center; }
.reset { cursor:pointer; color:#3b5bdb; font-size:12px; border:1px solid #c5d0f5; background:#f5f8ff; border-radius:8px; padding:5px 12px; }
.reset:hover { background:#eef2ff; }
.loading { position:fixed; inset:0; background:rgba(245,246,248,.94); display:flex; flex-direction:column; align-items:center; justify-content:center; gap:16px; z-index:999; font-size:14px; color:#495057; }
.loading .spinner { width:40px; height:40px; border:4px solid #dbe2ef; border-top-color:#3b5bdb; border-radius:50%; animation:spin .8s linear infinite; }
@keyframes spin { to { transform:rotate(360deg); } }
.datebar { display:flex; align-items:center; gap:8px; flex-wrap:wrap; margin:4px 0 8px; font-size:12px; color:#495057; }
.datebar b { color:#8a8f99; font-weight:600; font-size:11px; }
.datebar select { font-size:12px; padding:3px 8px; border:1px solid #dde2ea; border-radius:8px; background:#fff; color:#1f2329; min-width:140px; }
.datebar .datehint { font-size:11px; color:#adb5bd; }
"""


def build_history(with_segs=False, with_market=False):
    """扫描所有可用日期的快照，产出 {app_id: [[YYYYMMDD, bestRank], ...]} 紧凑轨迹。

    与 /api/app/<id>/history 同源逻辑，但在生成期算好嵌入静态页——
    这样网页无需 API 服务在线也能展示历史轨迹（静态页自包含）。

    🔴 11-22 新增 `with_segs=True` → 额外返回 (hist, app_segs)，
    app_segs = {app_id: {(cc, type), ...}}，记录该 App 出现过哪些段。
    「是否掉榜」必须按段判（各段采集覆盖差异巨大：gb 只采 4 天 vs us 采 86 天），
    所以这个归属表是 compute_chart_stats 的必需输入。

    🔴 11-22 新增 `with_market=True` → 额外返回 market_first，
    market_first = {(app_id, cc): 首次出现的 YYYYMMDD}。
    这是「新市场首登」判据的必需输入（见 compute_chart_stats）。
    """
    from collections import defaultdict
    # 🔴 2026-11-22 第五次整机停摆后**彻底重写**为真正的两趟流式扫描。
    #
    # 【旧实现的病根】注释自称「流式扫描」，但代码是：
    #     by_date[ts][key] = d        # ← 把**整份快照 dict** 存进 by_date
    # 这意味着 by_date 仍然**同时持有全部快照的完整内容**（服务器 5441 份 ×
    # 约 64.9KB ≈ 353MB 原始 JSON，解析成 Python dict 后膨胀 3~5 倍 ≈ 1.2GB）。
    # `del d` 只删掉了局部变量名，**by_date 里那份引用依然在** → 毫无作用。
    # 这就是 raw 路径（generate_raw.py）在第五次停摆打挂整机的直接原因。
    #
    # 【新实现：两趟流式，峰值内存与快照份数无关】
    #   第 1 趟：逐份 json.load，但**只提取 3 个标量**
    #           (utc_date, country, type, ts) → 立刻 del。
    #           用它们为每个 (utc_date, cc, type) 选出 ts 最大的那一份，
    #           记录其**文件路径**（不保留内容）。
    #   第 2 趟：只对第 1 趟选出的那一份再 json.load 一次，
    #           提取 (App, 段, 名次) 写入聚合表 → **立刻 del 释放**。
    #   峰值内存 = 单份快照（≈65KB）+ 聚合表，
    #             **不再随快照份数线性增长**。
    #
    # 【🔴 为什么第 1 趟不能纯靠文件名去重】—— 这是第一版实现的真实缺陷，
    #   被 tools/verify_build_history_equiv.py 抓出来（market_first 少 1 项）：
    #     · 文件名时间戳 = **本地时间**（collect.py: `datetime.now()`，UTC+8）
    #     · 文件内容 ts  = **UTC**（collect.py: `datetime.now(timezone.utc)`）
    #   → 两者在**跨日边界差 8 小时**！实测 400 份里有 11 份的文件名日期
    #     与内容 ts 日期不同（如 snapshot_cn_free_20260826_000257 的内容 ts
    #     是 2026-08-25T16:02:57Z）。
    #   → 同一天同一段本地确实有多份快照（本地实测 420 组），其中 8 组
    #     跨了本地日界；纯按文件名日期去重会选到**错误的那一份**，
    #     进而算错 market_first / seg_first（首登日）。
    #   → 所以第 1 趟必须用**内容 ts（UTC）**分组，不能用文件名。
    #
    # 【等价性】第 1 趟的选择规则与旧实现完全一致：
    #   旧：按内容 ts 的 UTC 日期分组，组内每段取 ts 最大者
    #   新：同上（只是第 1 趟只留路径，第 2 趟再读一次）
    #   验证见 tools/verify_build_history_equiv.py（本地逐项全等比对）。
    #
    # 【兼容遗留命名】`snapshot_<YYYYMMDD>_<HHMMSS>.json`（无 cc/type）
    #   第 1 趟照常读内容取 country/type（内容里有），无需特殊处理。

    # ---------- 第 1 趟：逐份读，只取标量，选出每个 (UTC日, 段) 的最新一份 ----------
    # best[(utc_date, cc, tt)] = (ts_str, file_path)
    best = {}
    for p in glob.glob(os.path.join(DATA, "snapshot_*.json")):
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        charts = d.get("charts")
        cc = d.get("country")
        tt = d.get("type")
        ts = d.get("ts") or ""
        if not charts or not cc or not tt or len(ts) < 19:
            del d
            continue
        utc_date = ts[:10]                      # '2026-08-25'
        key = (utc_date, cc, tt)
        cur = best.get(key)
        if cur is None or ts > cur[0]:
            best[key] = (ts, p)
        # 🔴 关键：立刻释放 —— best 里只留路径字符串，不留内容
        del d, charts

    if not best:
        return ({}, {}, {}, {}) if (with_segs and with_market) else \
               (({}, {}) if with_segs else {})

    # ---------- 第 2 趟：按 UTC 日期升序，逐份读内容，提取后立刻释放 ----------
    hist = defaultdict(list)
    app_segs = defaultdict(set)
    market_first = {}          # (app_id, cc) -> YYYYMMDD：该 App 首次进入该国
    seg_first = {}             # (app_id, cc, tt) -> YYYYMMDD：该 App 首次进入该段
    for (utc_date, cc, tt), (_ts, p) in sorted(best.items(),
                                                key=lambda kv: kv[0][0]):
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        charts = d.get("charts")
        if not charts:
            del d
            continue
        day_key = utc_date.replace("-", "")
        for r in charts:
            aid = str(r.get("app_id"))
            if not aid:
                continue
            rank = r.get("rank", 999)
            hist[aid].append([day_key, rank])
            app_segs[aid].add((cc, tt))
            # 🔴 国家级首登日：同一 App 同一国家区的最早出现日
            mk = (aid, cc)
            if mk not in market_first:
                market_first[mk] = day_key
            # 🔴 段级首登日：同一 App 同一 (国家,榜型) 的最早出现日
            sg = (aid, cc, tt)
            if sg not in seg_first:
                seg_first[sg] = day_key
        # 🔴 关键：释放这份快照 —— 它不再被任何结构持有
        del d, charts
    # 每个 App 每天只保留最佳排名，按日期升序
    out = {}
    for aid, pairs in hist.items():
        best = {}
        for d, rk in pairs:
            if d not in best or rk < best[d]:
                best[d] = rk
        out[aid] = sorted([[d, v] for d, v in best.items()])
    if with_segs:
        if with_market:
            return out, {k: frozenset(v) for k, v in app_segs.items()}, market_first, seg_first
        return out, {k: frozenset(v) for k, v in app_segs.items()}
    return out


def collect_calendar(data_dir):
    """扫描快照文件名，得出「哪些天确实采集过」。

    🔴 11-22 修正：必须**按段**（country × 榜型）返回，不能用全局并集。

    为什么：不同段的采集覆盖完全不同。
      · `us/free` 采了 86 天（只缺 2 处小断档）
      · `gb/free` 只采了 4 天 —— 8/27 之后直接断到 11/21，**中间 85 天完全没采**
      · 11-21 扩的 63 国多数段**只采了 1 天**

    若用全局并集日历，那 85 天里 `us/free` 采过 → 全局日历认为「采过」→
    gb 的 App 在那 85 天没出现 → 被判成「**真掉榜**」→ streakDays 重置为 1
    → **被误判成「今日新进榜」**。实测 28 个 App 受此影响（占 14000 的 0.2%）。

    正确口径：判断某 App 在某段是否掉榜，只能用**该 App 所属段的并集日历**。

    返回：{(cc, type): {YYYYMMDD, ...}}，另附特殊键 "__all__" 存全局并集。
    只读文件名，不 json.load（5441 份快照全部解析会打爆内存）。
    """
    segs = {}
    all_days = set()
    for p in glob.glob(os.path.join(data_dir, "snapshot_*.json")):
        b = os.path.basename(p)
        parts = b.split("_")
        # snapshot_<cc>_<type>_<YYYYMMDD>_<HHMMSS>.json → 取倒数第 2 段
        # 兼容历史遗留命名 snapshot_<YYYYMMDD>_<HHMMSS>.json（无 cc/type 段）
        if len(parts) >= 3 and len(parts[-2]) == 8 and parts[-2].isdigit():
            day = parts[-2]
            all_days.add(day)
            # parts 形如 ['snapshot','cc','type','YYYYMMDD','HHMMSS.json'] → 5 段
            if len(parts) == 5 and len(parts[1]) == 2 and parts[2].isalpha():
                segs.setdefault((parts[1], parts[2]), set()).add(day)
            else:
                segs.setdefault(("", ""), set()).add(day)
    out = {k: v for k, v in segs.items()}
    out["__all__"] = all_days
    return out


def _empty_chart_stats():
    """「上榜」维度字段的空值兜底。

    🔴 11-22：集中定义，避免三处重复字面量漏改一个字段
    （历史上就是这么出过一列显示「—」另一列显示数字的不一致）。
    """
    return {
        "chartDays": None, "streakDays": None, "chartFirst": None,
        "chartEnteredToday": False, "chartEnteredWeek": False,
        "chartTruncated": False, "chartSpan": None,
        # 🔴 11-22 四粒度「新进榜」
        "chartFirstToday": False,    # 全球首次上榜
        "chartReentryToday": False,  # 回归榜
        "marketFirstToday": [],      # 新市场首登国家列表
        "marketFirstCount": 0,
        "segFirstToday": [],         # 段级首登列表
        "segFirstCount": 0,
    }


def compute_chart_stats(hist_map, apps, data_date, collect_days=None, app_segs=None,
                        market_first=None, seg_first=None):
    """从排名轨迹推导「上榜」维度的指标，写进每个 app 条目。

    🔴 11-21 语义裁定：**上架天数 ≠ 上榜天数**，这是本项目反复踩的坑。

    | 指标 | 字段 | 含义 |
    |---|---|---|
    | 上架天数 | `releaseDays` | App Store **商店上架**至今（Apple 官方 releaseDate） |
    | 上榜天数 | `chartDays` | **首次进入我方榜单** → 最新日（含中间断档） |
    | 在榜天数 | `streakDays` | 当前**连续在榜**时长（真掉榜才重置） |
    | 首登日 | `chartFirst` | 轨迹首日（YYYY-MM-DD） |

    🔴🔴 11-22「新进榜」重新定义（本项目最重要的一次语义澄清）

    用户的原问：
      > 什么叫新进榜，什么算新进，进了哪个国家算新进。
      > 今天进了，明天没进，后天又进了，还叫不叫新进。
      > 还有今天进了日本，明天进了韩国，叫不叫新进？

    答案：「新进榜」不是一个维度，而是**四个不同粒度**的并列事实，
    必须拆成四个字段，任何一个都不能冒充另一个：

    | 字段 | 名称 | 判据 | 用户问题里的对应 |
    |---|---|---|---|
    | `chartFirstToday` | 首次上榜 | 该 App **从未**在任何国家任何榜出现过，今天是第一次 | 「什么叫新进」→ 全球首次 |
    | `marketFirstToday` | 新市场首登 | 首次进入**某个国家**（该国今天之前采过，可信） | 「进了哪个国家算新进」 |
    | `segFirstToday` | 段级首登 | 首次进入**某国某榜型** | 更细粒度 |
    | `chartReentryToday` | 回归榜 | 此前进过，今天**重新**进榜（掉榜后回来） | 「今天进、明天没进、后天又进」 |

    🔴 **掉榜后回来还算不算「新进」？** —— **不算「首次」，但算「回归」**。
    旧字段 `chartEnteredToday`（= streakDays==1）把两者混为一谈：
    它对「80 天前上榜、中间消失 3 天、今天回来」的 App 也返回 True，
    于是「今日新进榜」这个标签实际含义是「连续在榜段起点是今天」，
    与用户理解的「新进」不符。

    🔴 **今天进日本、明天进韩国，算不算新进？** —— **两个都算「新市场首登」**，
    但都不算「首次上榜」。日本首登记在今天，韩国首登记在明天，
    各自对应「该 App 首次进入该国」。这是两条独立的事实，不该合并。

    🔴🔴 **「新市场首登」必须带可信度门槛**（11-22 实测发现的关键陷阱）：
    11-21 刚扩展到 63 国，绝大多数新国家段**只采了 1 天**（就是今天）。
    如果不设门槛，「今天在榜且该国之前没出现过」会把
    **18325 个 (app,国家) 组合**判成新市场首登，其中只有 **310 个**是真的
    （该国段在今天之前就采过 → 我们确实观测过该 App 不在这个国家）。
    其余 18015 个是「我们今天才开始看这个国家」的伪信号。
    → 门槛：该国家段在 data_date 之前**至少采过 1 天**，
      否则该国今天的首次出现只算「首次观测」，不算「新市场首登」。

    参数：
      collect_days : {(cc, type): {YYYYMMDD}}，或 {"__all__": {...}}（旧版全局集合）
      app_segs     : {app_id: {(cc, type), ...}} —— 该 App 出现过的所有段
      market_first : {(app_id, cc): YYYYMMDD} —— 该 App 首次进入该国的日期
    """
    data_d = data_date.replace("-", "")
    # 归一化 collect_days：
    #   None          → 无日历 → 严格模式（gap>1 视为真掉榜）
    #   旧版 set      → 全局集合（向后兼容，但精度不足）
    #   dict          → 按段日历，键为 (cc,type)，另有 "__all__"
    seg_cal = {}
    global_cal = None
    if isinstance(collect_days, dict):
        global_cal = collect_days.get("__all__")
        for k, v in collect_days.items():
            if k != "__all__":
                seg_cal[k] = v
    elif isinstance(collect_days, (set, frozenset)):
        global_cal = set(collect_days)
    elif isinstance(collect_days, list):
        global_cal = set(collect_days)
    app_segs = app_segs or {}
    market_first = market_first or {}
    seg_first = seg_first or {}
    # 🔴 每段的最早采集日 —— 用于判定「该国今天之前是否采过」
    seg_first_day = {}
    for k, v in seg_cal.items():
        if v:
            seg_first_day[k] = min(v)
    out = {}
    for a in apps:
        h = hist_map.get(a["id"])
        if not h:
            a.update(_empty_chart_stats())
            continue
        dates = [x[0] for x in h]           # 已按日期升序（build_history 里排过）
        first, last = dates[0], dates[-1]
        # 上榜天数：首日 → 末日（含断档）。用「日历天差 +1」而不是「轨迹点数」——
        # 点数会漏掉中间断档的日子，两者对「上榜时长」的回答不同。
        span = (_ymd_to_int(last) - _ymd_to_int(first)) + 1
        # 该 App 所属段的并集日历 —— 判定「掉榜」的唯一合法依据
        cal = None
        if seg_cal:
            u = set()
            got = False
            for s in app_segs.get(a["id"], ()):  # 该 App 出现过的所有段
                got = True
                u |= seg_cal.get(s, set())
            if got:
                cal = u
            else:
                cal = global_cal
        else:
            cal = global_cal
        # 当前连续在榜天数：从末日往回数**连续在榜**的日子。
        # 🔴 判据不能只看日期差，必须问「中间那些日子**是否采到过**」。
        #    采集缺失 ≠ App 掉榜。
        streak = 1
        for i in range(len(dates) - 1, 0, -1):
            d_hi, d_lo = dates[i], dates[i - 1]
            gap = _ymd_to_int(d_hi) - _ymd_to_int(d_lo)
            if gap == 1:
                streak += 1
                continue
            # gap > 1：中间的日子若**采过**而 App 不在 → 真掉榜 → 断开；
            #           若没采过 → 只是采集缺失 → 仍算连续在榜。
            # ⚠️ cal 为 None（未提供采集日历）时按**严格**处理：
            #    gap>1 一律视为真掉榜。默认若宽松，会把「间隔 2 天以上」
            #    全连成一段 → streakDays 虚高 → 「当日新上榜」几乎绝迹。
            if cal is None:
                break
            missing = _dstr_between(d_lo, d_hi)
            if any(d in cal for d in missing):
                break
            streak += 1
        # 连续段的起点（= 本次上榜首日）
        streak_start = dates[len(dates) - streak]
        entered_today = (streak_start == data_d)
        # 近 7 天内新进榜（含今日）
        entered_week = (_ymd_to_int(data_d) - _ymd_to_int(streak_start)) < 7
        # 🔴 11-22：四粒度「新进榜」判定
        #   ① chartFirstToday  —— 全球首次上榜（今天之前从未在任何国家任何榜出现过）
        #      判据：轨迹首日 == 数据日。注意这里用的是**全量轨迹首日**，
        #      而不是「连续段起点」—— 后者会把掉榜回归的 App 也算成首次。
        first_is_today = (first == data_d)
        #   ② chartReentryToday —— 回归榜（历史有过，今天重新进榜）
        #      判据：轨迹首日 < 数据日 **且** 连续段起点 == 数据日
        #      （即：今天确实是新的一段，但这一段之前有过）
        reentry_today = (not first_is_today) and entered_today
        #   ③ marketFirstToday —— 新市场首登（首次进入某个国家）
        #   ④ segFirstToday    —— 段级首登（首次进入某国某榜型）
        #    两者都要求**该段今天之前采过**（可信度门槛）——
        #    否则「今天第一次在这个国家出现」只是「我们今天才开始看这个国家」
        #    （11-21 扩国当天 18325 个组合里只有 310 个是真首登）。
        mk_new = []
        sg_new = []
        if market_first:
            seen_cc = set()
            for (cc, tt) in sorted(app_segs.get(a["id"], ())):
                # 该段今天之前采过吗？—— 决定这次「出现」是否可作为可信首登
                if seg_first_day.get((cc, tt), "99999999") >= data_d:
                    continue
                mf = market_first.get((a["id"], cc))
                if mf is not None and mf == data_d and cc not in seen_cc:
                    seen_cc.add(cc)
                    mk_new.append(cc)
                sf = seg_first.get((a["id"], cc, tt))
                if sf is not None and sf == data_d:
                    sg_new.append("%s/%s" % (cc, tt))
        out[a["id"]] = {
            "chartDays": span,
            "streakDays": streak,
            "chartFirst": "%s-%s-%s" % (first[:4], first[4:6], first[6:]),
            "chartEnteredToday": entered_today,
            "chartEnteredWeek": entered_week,
            "chartTruncated": False,   # 由调用方按数据起始日统一标记
            "chartSpan": len(h),
            # 🔴 11-22 新增四粒度字段
            "chartFirstToday": first_is_today,   # 全球首次上榜
            "chartReentryToday": reentry_today,  # 回归榜（掉榜后回来）
            "marketFirstToday": mk_new,          # 新市场首登的国家列表
            "marketFirstCount": len(mk_new),
            "segFirstToday": sg_new,             # 段级首登列表
            "segFirstCount": len(sg_new),
        }
    # 🔴 数据下界统一标记：轨迹首日 == 全局最早采集日 → chartDays 只是下界
    earliest = None
    for a in apps:
        st = out.get(a["id"])
        if st and st.get("chartFirst"):
            d = st["chartFirst"].replace("-", "")
            if earliest is None or d < earliest:
                earliest = d
    for a in apps:
        st = out.get(a["id"])
        if st and st.get("chartFirst") and earliest and st["chartFirst"].replace("-", "") == earliest:
            st["chartTruncated"] = True
        a.update(st or _empty_chart_stats())
    return out


def _dstr_between(d_lo, d_hi):
    """返回 (d_lo, d_hi) 之间的**所有**日期字符串（YYYYMMDD），不含两端。

    用于判断「这段间隔里有没有采集」—— 中间缺失的日子里，
    若某天采过而 App 不在榜 → 真掉榜；否则只是没采集。
    """
    out = []
    try:
        lo = datetime.date(int(d_lo[:4]), int(d_lo[4:6]), int(d_lo[6:8]))
        hi = datetime.date(int(d_hi[:4]), int(d_hi[4:6]), int(d_hi[6:8]))
    except (TypeError, ValueError):
        return out
    cur = lo + datetime.timedelta(days=1)
    while cur < hi:
        out.append(cur.strftime("%Y%m%d"))
        cur += datetime.timedelta(days=1)
    return out


def _ymd_to_int(s):
    """'20261121' → 距 1970-01-01 的真实天数（可直接相减）。

    🔴 不能直接 `int(s)` 再相减：20261121 - 20260825 = 297，
    但 8/25 → 11/21 实际只有 88 天 —— YYYYMMDD 的整数差在跨月时是错的。
    统一转成「日序号」再相减。
    """
    try:
        return datetime.date(int(s[:4]), int(s[4:6]), int(s[6:8])).toordinal()
    except (TypeError, ValueError):
        return 0


def compute_similar(apps, limit=8):
    """为每个 App 预计算相似 App（分类 + watch + 国家重合 + 排名接近度）。

    与 /api/similar 同源评分，生成期算好嵌入静态页。
    返回 {app_id: [{id, name, score, ...}, ...]}
    """
    out = {}
    # 🔴 2026-11-22 第五次停摆后优化：内层循环原本每次都重新构造
    #    `set(a.get("countries", []))` —— O(N²) 次 set 构造，纯浪费。
    #    改成**一次预计算** countries set + category + watch + rank，
    #    内层只做字典取值。**输出完全等价**（同一批候选、同一排序、
    #    同一 limit 截断），只是 CPU 与内存 churn 大幅下降。
    #    本地实测（3101 App）：compute_similar 9.71s → 见 tools/bench_raw_path.py
    _meta = []
    for a in apps:
        _meta.append((
            a["id"],
            a.get("category"),
            bool(a.get("isWatch", False)),
            frozenset(a.get("countries", []) or ()),
            a.get("bestRank") or 999,
            a.get("name"),
        ))
    for t in apps:
        t_cat = t.get("category")
        t_watch = t.get("isWatch", False)
        t_countries = set(t.get("countries", []))
        t_rank = t.get("bestRank") or 999
        scored = []
        for (a_id, a_cat, a_watch, a_countries, a_rank, a_name) in _meta:
            if a_id == t["id"]:
                continue
            score = 0.0
            if a_cat == t_cat:
                score += 5
            if t_watch and a_watch:
                score += 3
            overlap = t_countries & a_countries
            if overlap:
                score += min(len(overlap), 5)
            prox = max(0.0, 5.0 - abs(t_rank - a_rank) / 20.0)
            if prox > 0:
                score += prox
            if score <= 0:
                continue
            scored.append({
                "id": a_id, "name": a_name, "cat": a_cat,
                "w": a_watch, "r": a_rank, "s": round(score, 2),
            })
        scored.sort(key=lambda x: -x["s"])
        out[t["id"]] = scored[:limit]
    return out


def main():
    # 可选 --date 2026-08-27 用于补跑历史归档
    target_date = None
    for i, arg in enumerate(sys.argv):
        if arg == "--date" and i + 1 < len(sys.argv):
            target_date = sys.argv[i + 1]
            break
    apps, data_date, n_seg = build_apps(target_date)
    n_country = len({c for a in apps for c in a["countries"]})
    # 历史轨迹（多日排名）+ 相似 App（分类+watch+国家+排名）
    # 🔴 11-22：with_segs=True 额外取「App→段」归属表，
    #    「是否掉榜」必须按段判（各段采集覆盖差异巨大）。
    # 🔴 11-22：with_market=True 额外取「App→国家」与「App→段」的首登日表，
    #    用于四粒度「新进榜」判定（首次上榜 / 新市场首登 / 段级首登 / 回归榜）。
    hist_map, app_segs, market_first, seg_first = build_history(with_segs=True,
                                                                with_market=True)
    # 🔴 11-21：从轨迹推导「上榜」维度指标（chartDays 上榜天数 / streakDays 连续在榜 /
    #    chartFirst 首登日）—— 与「上架」维度（releaseDays）严格分开。
    #    collect_days：**按段**采集日历 —— 采集断档 ≠ App 掉榜，必须区分。
    _collect_days = collect_calendar(DATA)
    compute_chart_stats(hist_map, apps, data_date, _collect_days, app_segs,
                        market_first, seg_first)
    sim_map = compute_similar(apps, limit=8)
    # 只保留当前页 App 的轨迹，控制体积
    hist_out = {}
    for a in apps:
        h = hist_map.get(a["id"])
        if h:
            hist_out[a["id"]] = h
    # 注入前端的常量
    country_meta = [{"c": c[0], "zh": c[1], "flag": c[3]} for c in feed.COUNTRIES]
    payload = {
        "apps": apps,
        "countryMeta": country_meta,
        "dataDate": data_date,
        "nSeg": n_seg,
        "hist": hist_out,
        "sim": sim_map,
        # 🔴 11-21：主分类英→中映射。分类列要显示中文「游戏/工具/教育」，
        # 才可以删掉 App 名后的「游戏/非游戏」徽章（否则同一个事实出现两次）。
        # 单一来源 = app_hover.js 的 GENRE_ZH（同一套映射在 hover 卡片里用），
        # 从源码解析而非复制粘贴 —— 复制就会分叉（同名两份映射表是历史踩坑点）。
        "catZh": parse_genre_zh(),
    }
    js = json.dumps(payload, ensure_ascii=False)

    # 历史归档 → 日期选择器：扫描所有 raw_YYYY-MM-DD.html，生成可切换的日期下拉
    today = datetime.date.today().strftime("%Y-%m-%d")
    _archives = []
    _seen = set()
    for fn in sorted(glob.glob(os.path.join(BASE, "raw_*.html")), reverse=True):
        m = re.match(r"raw_(\d{4}-\d{2}-\d{2})\.html$", os.path.basename(fn))
        if m and m.group(1) not in _seen:
            _seen.add(m.group(1))
            _archives.append(m.group(1))
    # 最新视图下，今天自身的归档与 raw.html 等价，不重复列出
    if target_date is None:
        _archives = [d for d in _archives if d != today]
    date_options = [("最新", "raw.html")] + [(d, "raw_" + d + ".html") for d in _archives]
    current_href = ("raw_" + target_date + ".html") if target_date else "raw.html"
    date_opts_html = "".join(
        f'<option value="{fn}"{" selected" if fn == current_href else ""}>{label}</option>'
        for label, fn in date_options
    )

    # 标题：历史归档时标 [历史] 提示；当前最新视图时正常显示
    archive_marker = " <span style='color:#e67700;font-size:12px'>[历史归档 · {d}]</span>".format(d=data_date) \
        if target_date else ""

    html = f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>App Store 多市场 · 原始榜单数据（App 中心）</title>
<style>{CSS}
/* 历史归档改为日期选择器（见 .datebar） */
.archive-banner {{ background:#e7f5ff; border:1px solid #74c0; border-radius:8px; padding:8px 14px; margin:0 0 14px; font-size:13px; color:#1971c2; }}
/*opening-a11y*/table{{border-collapse:collapse;width:100%;table-layout:fixed;font-size:13px}}td,th{{padding:6px 8px;text-align:left;word-break:normal;overflow-wrap:break-word}}a:focus-visible,button:focus-visible,[tabindex]:focus-visible{{outline:2px solid #3b5bdb;outline-offset:2px;border-radius:6px}}@media (prefers-reduced-motion: reduce){{*,*::before,*::after{{animation-duration:.01ms!important;transition-duration:.01ms!important}}}}</style></head><body><div class="wrap">
<div id="loading" class="loading"><div class="spinner"></div><div>正在加载榜单数据…（约 {len(apps)} 款 App，首次打开稍候）</div></div>
<button class="reset" style="float:right" onclick="resetFilters()">重置筛选</button>
<h1>App Store 多市场 · 原始榜单数据{archive_marker}</h1>
{('<div class="archive-banner">📅 这是 <b>' + data_date + '</b> 的历史归档（基于当天 23:59:59 之前每段最新一份 snapshot）。点击<a href="raw.html">raw.html</a>返回最新数据。</div>') if target_date else ''}
<div class="sub">覆盖 {len(feed.COUNTRY_NAME)} 国 × 免费榜/付费榜/畅销榜 · 以 AppID 去重 · 共 <b>{len(apps)}</b> 款 App · 纯前端筛选，无研判</div>
<!-- 🔴 11-21 排版整改：日期下拉原本独占一行（.datebar 31px），
     而「数据日期」在 .sub 里已写过一次 → 同一事实两处展示。
     现在：下拉与标题同行，「数据日期」只由下拉承担（值即日期，不需再写一遍）。 -->
<div class="datebar">
  <b>数据日期</b>
  <select id="fDate" onchange="gotoDate(this.value)">{date_opts_html}</select>
  <span class="datehint">切换历史归档 / 最新数据</span>
</div>

<div class="panel">
  <div class="row">
    <div class="fgroup"><b>榜型</b>
      <select id="fType" onchange="apply()" title="按榜单类型筛选（免费 / 付费 / 畅销）">
        <option value="all">全部</option>
        <option value="free">免费榜</option>
        <option value="paid">付费榜</option>
        <option value="grossing">畅销榜</option>
      </select>
    </div>
    <div class="fgroup"><b>游戏</b>
      <select id="fGame" onchange="apply(); syncGenreOptions();" title="按是否游戏筛选">
        <option value="all">全部</option>
        <option value="game">仅游戏</option>
        <option value="nongame">仅非游戏</option>
      </select>
    </div>
    <!-- 🔴 11-22 新增：二级分类筛选器。
         用户需求：「除了游戏和非游戏，再增加一个二级分类的筛选。
         比如游戏，可以筛选冒险、模拟等；非游戏，可以筛选财务、效率、社交等。」
         设计要点：
           ① 用 optgroup 分成「游戏二级分类」「非游戏二级分类」两组，
              选 fGame 时只显示对应组 → 天然联动，不用写额外逻辑。
           ② 选项从 APPS 数据的 genre 字段动态汇总（数据驱动，不硬编码）。
           ③ 值用**中文**（与分类列显示一致），中文由 GENRE_ZH 单一来源映射。
         排版约束（MEMORY 铁律：筛选面板必须 1 行）：
           加这一组后 8 个 fgroup 的实测总需 = 1278px > 可用 1114px
           → 溢出 164px，「搜索」掉到第二行 → 面板 2 行 → 首屏少 1 行数据。
           修法：压缩各组标签与控件（实测值见下）：
             榜单类型→「榜型」 · 游戏筛选→「游戏」 · 二级分类→「分类」(ctl 132→117)
             Apple Watch→「Watch」 · 上架天数 ≤→「上架天」 · 上榜天数 ≤→「上榜天」
             搜索 input 134→109px
           **语义没丢**：完整语义全部保留在各控件的 title 里。 -->
    <div class="fgroup"><b>分类</b>
      <select id="fGenre" onchange="apply()" title="按 App Store 二级分类筛选（游戏：冒险/模拟/策略…；非游戏：财务/效率/社交…）" style="max-width:117px"></select>
    </div>
    <div class="fgroup"><b>Watch</b>
      <!-- 🔴 11-22 排版：选项文案压缩（「⌚ 支持手表」→「⌚ 支持」）。
           这是筛选面板最宽的一组 → 压到 ~120px。
           完整语义在 option 的 title 里。 -->
      <select id="fWatch" onchange="apply()" title="按是否支持 Apple Watch 筛选">
        <option value="all">全部</option>
        <option value="yes" title="支持 Apple Watch">⌚ 支持</option>
        <option value="no" title="不支持 Apple Watch">不支持</option>
      </select>
    </div>
    <div class="fgroup"><b>上架天</b>
      <input type="number" id="fDays" placeholder="不限" min="0" step="10" oninput="apply()" style="width:52px">
      <span style="font-size:11px;color:#adb5bd" title="App Store 商店上架至今（Apple 官方 releaseDate）">天·商店</span>
    </div>
    <div class="fgroup"><b>上榜天</b>
      <input type="number" id="fChartDays" placeholder="不限" min="0" step="1" oninput="apply()" style="width:52px">
      <span style="font-size:11px;color:#adb5bd" title="进入我方榜单至今（快照轨迹首日→最新日）">天·榜单</span>
    </div>
    <!-- 🔴 11-22：「新进榜」四粒度筛选器。
         用户的三个反问要求这四类能被**分别**筛出来：
           · 今天进了、明天没进、后天又进了 → 「回归榜」（回），不是「首」
           · 今天进日本、明天进韩国 → 两个都是「新市场首登」（市），都不是「首」
         用一个下拉而不是四个 checkbox：四选一 + 全部 = 5 个选项，
         一个 select 就够，checkbox 占 4 行垂直空间（首屏行数是硬指标）。 -->
    <div class="fgroup"><b>新进榜</b>
      <!-- 🔴 11-22 排版：选项文案从「首 · 全球首次上榜」（9 汉字）压到单字。
           原写法把 select 撑到 178px → 筛选面板 7 组总宽 1163px > 面板 720px
           → 「新进榜」整组被挤到第二行（top=164）→ 面板从 1 行变 2 行
           → 首屏可见数据少 1 行（首屏行数是硬指标）。
           压成单字后 select 回到 ~90px，7 组总宽 ≈ 1075px，仍超 720px，
           所以**另外把「上架天数 ≤」「上榜天数 ≤」两组合并**（见下方说明）。 -->
      <select id="fNew" onchange="apply()" title="首=全球首次上榜 · 市=首次进入某国 · 榜=首次进入某国某榜型 · 回=掉榜后回归">
        <option value="all">全部</option>
        <option value="first" title="全球首次上榜：此前从未在任何国家任何榜单出现过，今天第一次">首</option>
        <option value="market" title="新市场首登：首次进入某个国家（该国段今天之前采过，可信）">市</option>
        <option value="seg" title="段级首登：首次进入某国某榜型">榜</option>
        <option value="reentry" title="回归榜：此前进过，今天掉榜后重新进榜（非首次）">回</option>
      </select>
    </div>
    <div class="fgroup"><b>搜索</b>
      <!-- 🔴 11-22 排版：输入框 140→134px。
           7 个 fgroup 总宽 1117px vs row 1114px（1440 视口）→ 差 3px，
           「搜索」整组被挤到第二行 → 筛选面板 2 行 → 首屏少 1 行数据。
           缩 6px 后总宽 1111px，留 3px 余量。 -->
      <input type="text" id="fSearch" placeholder="App 名 / 开发者" oninput="apply()" style="width:109px">
    </div>
    <!-- 🔴 11-21 语义修正：上一版把「当日新上榜 / 本周新上榜 / 新晋≤180天」三个 checkbox
         当作「上架天数 ≤」的同义写法删掉了 —— **这是错的**。
         上架天数（App Store 商店上架）与上榜天数（进入我方榜单）是**两个不同的事实**：
         实测 releaseDays≤1 只有 2 个 App，而真正的今日新进榜（连续在榜段起点=今日）有 2585 个，
         相差 1000 倍 —— 旧 checkbox 名为「新上榜」实际算的是「新上架」，名不副实。
         裁定：**两个维度各自独立成筛选器**，并列在上方（「上架天数 ≤」+「上榜天数 ≤」），
         不再用 checkbox 表达（checkbox 占垂直空间且只能表达 3 个固定档位）。 -->
  </div>
  <div class="fgroup" style="margin-top:6px;display:flex;align-items:center;gap:10px;flex-wrap:wrap">
    <b>国家标签</b>（点击多选，空=全部）
    <input type="text" id="ccSearch" placeholder="搜国家…" oninput="renderChips()"
           style="width:110px;font-size:12px;padding:2px 7px;border:1px solid #dde2ea;border-radius:6px">
    <span id="ccCount" style="font-size:11px;color:#adb5bd"></span>
    <span class="cc-fold" id="ccFoldBtn" onclick="toggleChips()">收起 ▴</span>
    <!-- 🔴 11-21：chips 与标题行并排（原来独立一行 = 白占一行垂直空间）。
         折叠态只有 12 个 chip ≈ 一行，展开时才换行撑开。 -->
    <div class="chips" id="countryChips"></div>
  </div>
</div>

<div class="count" id="countLine"></div>
<table id="tbl"><thead><tr>
  <th style="width:52px">#</th>
  <th style="width:268px">App</th>
  <th style="width:96px">开发者</th>
  <th style="width:96px">分类</th>
  <th style="width:192px" title="App Store 商店上架至今（Apple 官方 releaseDate）">上架</th>
  <th style="width:116px" title="进入我方榜单至今（含中间断档）；「在榜」= 当前连续在榜天数">上榜</th>
  <th style="width:88px">榜单类型</th>
  <th style="width:216px" class="cc-th">国家标签</th>
  <th style="width:56px">最佳排名</th>
</tr></thead><tbody id="tbody"></tbody></table>

<div class="foot">原始榜单数据 · 由 appstore-tracker 每日自动生成（collect → generate_raw）。<br>
<b>「上架」= App Store 商店上架至今</b>（已知最早上架日，跨国家区取最早）· <b>「上榜」= 进入我方榜单至今</b>（快照轨迹首日→最新日，「在榜」= 当前连续在榜天数）。两者是不同的事实，不要混用。<br>
🔴 <b>「新进榜」是四个粒度，不是</b>一个：<b>首</b>=全球首次上榜（此前从未出现在任何国家任何榜）· <b>市</b>=新市场首登（首次进入某个国家）· <b>榜</b>=段级首登（首次进入某国某榜型）· <b>回</b>=回归榜（此前进过，掉榜后今天回来，<u>不是</u>首次）。</div>

<div class="yanpub-icp" style="text-align:center;padding:12px 0 22px;font-size:12px;color:#8a8f99;line-height:1.6"><a href="https://beian.miit.gov.cn/" target="_blank" rel="noopener noreferrer" style="color:inherit;text-decoration:none">京ICP备2026057469号</a></div>
</div>

<script>
const PAYLOAD = {js};
const APPS = PAYLOAD.apps;
const CM = PAYLOAD.countryMeta;
const HIST = PAYLOAD.hist || {{}};
const SIM  = PAYLOAD.sim  || {{}};
const FLAG = {{}}; CM.forEach(c=>FLAG[c.c]=c.flag);
const NAME = {{}}; CM.forEach(c=>NAME[c.c]=c.zh);
// 🔴 11-21：主分类英→中（单一来源 = app_hover.js 的 GENRE_ZH，Python 侧解析注入）
const CAT_ZH = PAYLOAD.catZh || {{}};
let selCountries = new Set();
let expanded = new Set();

/* ---- 历史轨迹 sparkline（纯 SVG，无依赖） ---- */
function sparkline(hist){{
  if(!hist || hist.length < 1) return '<span style="color:#adb5bd;font-size:11px">无历史数据</span>';
  const W=190, H=34, PAD=3;
  const ranks = hist.map(h=>h[1]);
  const mn = Math.min(...ranks), mx = Math.max(...ranks);
  const span = (mx - mn) || 1;
  const pts = hist.map((h,i)=>{{
    const x = PAD + (hist.length===1 ? (W-2*PAD)/2 : i*(W-2*PAD)/(hist.length-1));
    // rank 越小越靠上（y 越小）
    const y = PAD + (H-2*PAD) * ((h[1]-mn)/span);
    return [x,y,h];
  }});
  const poly = pts.map(p=>p[0].toFixed(1)+','+p[1].toFixed(1)).join(' ');
  const dots = pts.map(p=>{{
    const col = p[2][1] <= 10 ? '#e03131' : (p[2][1] <= 50 ? '#f59f00' : '#868e96');
    return `<circle cx="${{p[0].toFixed(1)}}" cy="${{p[1].toFixed(1)}}" r="2.6" fill="${{col}}"><title>${{p[2][0]}} · #${{p[2][1]}}</title></circle>`;
  }}).join('');
  const first = hist[0], last = hist[hist.length-1];
  const delta = first[1] - last[1];   // 正=上升
  let arrow='—', col='#868e96';
  if(delta > 2){{ arrow='↑'+delta; col='#e03131'; }}
  else if(delta < -2){{ arrow='↓'+Math.abs(delta); col='#2f9e44'; }}
  else arrow='— 平稳';
  const label = hist.map(h=>h[0].slice(5)).join(' → ');
  return `<div style="display:flex;align-items:center;gap:10px">
    <svg width="${{W}}" height="${{H}}" style="flex:none">
      <polyline points="${{poly}}" fill="none" stroke="#adb5bd" stroke-width="1.5"/>
      ${{dots}}
    </svg>
    <div style="font-size:11px;color:#868e96;line-height:1.5">
      <div><b style="font-size:13px;color:${{col}}">${{arrow}}</b></div>
      <div>峰值 #${{mn}} · 当前 #${{last[1]}}</div>
      <div style="color:#adb5bd">${{label}}</div>
    </div>
  </div>`;
}}

/* ---- 行展开：历史轨迹 + 相似 App ---- */
function toggleRow(id){{
  if(expanded.has(id)) expanded.delete(id); else expanded.add(id);
  apply();
}}

/* 国家标签折叠：点「+N」展开该行全部上榜国家（再点收起） */
let ccAllOpen = new Set();
function toggleCCAll(id){{
  if (ccAllOpen.has(id)) ccAllOpen.delete(id); else ccAllOpen.add(id);
  apply();
}}

function detailRow(a){{
  const hist = HIST[a.id];
  const sim = SIM[a.id] || [];
  let simHtml = '<span style="color:#adb5bd;font-size:11px">无相似项</span>';
  if(sim.length){{
    simHtml = '<div style="display:flex;flex-wrap:wrap;gap:5px">' + sim.map(s=>
      `<a href="https://www.qimai.cn/app/baseinfo/appid/${{esc(s.id)}}/country/us" target="_blank" rel="nofollow noopener"
         style="display:inline-flex;align-items:center;gap:4px;background:#fff;border:1px solid #dde2ea;border-radius:14px;padding:2px 9px;font-size:11px;color:#495057;text-decoration:none">
         ${{s.w?'⌚ ':''}}${{esc(s.name)}} <span style="color:#adb5bd">#${{s.r}}</span>
       </a>`).join('') + '</div>';
  }}
  return `<tr class="detail"><td colspan="9" style="background:#fbfcfd;padding:10px 12px">
    <div style="display:grid;grid-template-columns:minmax(220px,300px) 1fr;gap:16px;align-items:start">
      <div>
        <div style="font-size:11px;color:#8a8f99;font-weight:600;margin-bottom:3px">📈 排名轨迹（${{hist? hist.length : 0}} 天）</div>
        ${{sparkline(hist)}}
      </div>
      <div>
        <div style="font-size:11px;color:#8a8f99;font-weight:600;margin-bottom:5px">🔗 相似 App（同分类/同手表/同国家/排名接近）</div>
        ${{simHtml}}
      </div>
    </div>
  </td></tr>`;
}}

// 🔴 11-21 排版整改：63 个国家 chips 全量平铺会占 5 行，把筛选区撑成一大块。
// 现在：默认只显示「有 App 上榜的国家」的前若干个 + 已选国家，其余折叠；
// 提供搜索框直接定位；顶部实时显示「已选 N 国」。
let chipsFolded = true;      // 默认折叠
const CHIPS_MAX = 12;        // 折叠时最多显示多少个 chip（12 个 ≈ 2 行）
function renderChips(){{
  const box = document.getElementById('countryChips');
  const kw = (document.getElementById('ccSearch').value||'').trim().toLowerCase();
  let list = CM.filter(c => !kw || c.zh.toLowerCase().includes(kw) || c.c.toLowerCase()===kw);
  // 有搜索词时全部展开（用户明确在找）
  if (!kw && chipsFolded) {{
    const picked = list.filter(c => selCountries.has(c.c));
    const rest = list.filter(c => !selCountries.has(c.c));
    list = picked.concat(rest).slice(0, CHIPS_MAX);
  }}
  box.innerHTML = list.map(c=>
    `<span class="chip ${{selCountries.has(c.c)?'on':''}}" onclick="toggleCountry('${{c.c}}')">${{c.flag}} ${{c.zh}}</span>`
  ).join('') + (kw ? '' : (list.length < CM.length
      ? `<span class="chip chip-more" onclick="toggleChips()">… 共 ${{CM.length}} 国</span>`
      : ''));
  document.getElementById('ccCount').textContent =
    selCountries.size ? ('已选 ' + selCountries.size + ' 国') : ('共 ' + CM.length + ' 国');
  const btn = document.getElementById('ccFoldBtn');
  if (btn) btn.textContent = chipsFolded ? '展开 ▾' : '收起 ▴';
}}
function toggleChips(){{ chipsFolded = !chipsFolded; renderChips(); }}
function toggleCountry(c){{
  if(selCountries.has(c)) selCountries.delete(c); else selCountries.add(c);
  renderChips(); apply();
}}
function resetFilters(){{
  document.getElementById('fType').value='all';
  document.getElementById('fGame').value='all';
  document.getElementById('fWatch').value='all';
  document.getElementById('fDays').value='';
  document.getElementById('fChartDays').value='';
  document.getElementById('fNew').value='all';
  document.getElementById('fSearch').value='';
  // 🔴 11-22：二级分类也要重置，并重建选项（fGame 回到 all → 两组都要显示）
  const _gsel = document.getElementById('fGenre'); if (_gsel) _gsel.value='all';
  syncGenreOptions();
  selCountries.clear(); renderChips(); apply();
}}
function esc(s){{ return (s||'').replace(/[&<>]/g, m=>({{'&':'&amp;','<':'&lt;','>':'&gt;'}}[m])); }}
function qimai(id, c){{ return 'https://www.qimai.cn/app/baseinfo/appid/'+id+'/country/'+c; }}

// 🔴 11-22：二级分类筛选器 —— 选项从 APPS 的 genre 字段动态汇总（数据驱动）。
//   与 fGame 联动：选「仅游戏/仅非游戏」时，只列出对应组的二级分类。
//   分组用 optgroup（游戏 / 非游戏），用户一眼能看到「冒险、模拟」属于游戏，
//   「财务、效率、社交」属于非游戏。
function syncGenreOptions(){{
  const sel = document.getElementById('fGenre');
  if (!sel) return;
  const keep = sel.value || 'all';
  const gameMode = document.getElementById('fGame').value;
  const wantGame = gameMode === 'game' ? true : (gameMode === 'nongame' ? false : null);
  const cntG = {{}}, cntN = {{}};
  APPS.forEach(a=>{{
    if (!a.genre) return;
    const isG = !!a.isGame;
    if (wantGame === true && !isG) return;
    if (wantGame === false && isG) return;
    // 值与显示都用**中文**（与分类列同一套 GENRE_ZH 映射 → 一致，不会中英混排）
    const gzh = CAT_ZH[a.genre] || a.genre;
    const m = isG ? cntG : cntN;
    m[gzh] = (m[gzh]||0)+1;
  }});
  const gnames = Object.keys(cntG).sort((x,y)=>cntG[y]-cntG[x]);
  const nnames = Object.keys(cntN).sort((x,y)=>cntN[y]-cntN[x]);
  let html = '<option value="all">全部</option>';
  if (gnames.length) {{
    html += '<optgroup label="游戏">';
    gnames.forEach(n=>{{ html += `<option value="${{esc(n)}}">${{esc(n)}} · ${{cntG[n]}}</option>`; }});
    html += '</optgroup>';
  }}
  if (nnames.length) {{
    html += '<optgroup label="非游戏">';
    nnames.forEach(n=>{{ html += `<option value="${{esc(n)}}">${{esc(n)}} · ${{cntN[n]}}</option>`; }});
    html += '</optgroup>';
  }}
  sel.innerHTML = html;
  // 保留原选择；若该分类在新分组里不存在 → 回落「全部」
  const all = Array.from(sel.options).map(o=>o.value);
  sel.value = (keep !== 'all' && all.indexOf(keep) >= 0) ? keep : 'all';
}}

function apply(){{
  const type = document.getElementById('fType').value;
  const daysRaw = document.getElementById('fDays').value;
  const maxDays = daysRaw==='' ? Infinity : Number(daysRaw);
  // 🔴 11-21：上榜天数筛选（与上架天数是两个独立维度，不能互相代替）
  const chartRaw = document.getElementById('fChartDays').value;
  const maxChartDays = chartRaw==='' ? Infinity : Number(chartRaw);
  const q = document.getElementById('fSearch').value.trim().toLowerCase();
  const gameMode = document.getElementById('fGame').value;
  const watchMode = document.getElementById('fWatch').value;
  // 🔴 11-22：「新进榜」四粒度筛选（首/市/榜/回）
  const newMode = document.getElementById('fNew').value;
  // 🔴 11-22：二级分类筛选（值 = 中文分类名，与分类列显示一致）
  const genreMode = (document.getElementById('fGenre')||{{}}).value || 'all';

  const rows = APPS.filter(a=>{{
    if(type!=='all' && !a.charts.includes(type)) return false;
    if(gameMode==='game' && !a.isGame) return false;
    if(gameMode==='nongame' && a.isGame) return false;
    // 🔴 11-22：二级分类。无 genre 数据的 App 在选了具体分类时被排除
    //    （选了「全部」时保留，否则「无分类」的信息就被悄悄隐藏了）。
    //    比较用中文（与选项值一致）→ CAT_ZH[a.genre] || a.genre
    if(genreMode!=='all' && (CAT_ZH[a.genre] || a.genre || '') !== genreMode) return false;
    if(watchMode==='yes' && !a.isWatch) return false;
    if(watchMode==='no' && a.isWatch) return false;
    // 上架天数（App Store 商店上架至今）
    if(a.releaseDays!==null && a.releaseDays>maxDays) return false;
    // 上榜天数（进入我方榜单至今）—— null 表示无轨迹数据，不参与该筛选
    if(a.chartDays!==null && a.chartDays!==undefined && a.chartDays>maxChartDays) return false;
    // 🔴 11-22 四粒度新进榜筛选（四个判据互斥，且都不是「连续在榜段起点」）
    if(newMode==='first'   && !a.chartFirstToday) return false;
    if(newMode==='market'  && !a.marketFirstCount) return false;
    if(newMode==='seg'     && !a.segFirstCount) return false;
    if(newMode==='reentry' && !a.chartReentryToday) return false;
    if(selCountries.size>0 && ![...a.countries].some(c=>selCountries.has(c))) return false;
    if(q){{
      const hay = (a.name+' '+a.developer).toLowerCase();
      if(!hay.includes(q)) return false;
    }}
    return true;
  }});

  document.getElementById('countLine').textContent = `显示 ${{rows.length}} / ${{APPS.length}} 款 App`;
  const tb = document.getElementById('tbody');
  tb.innerHTML = rows.map((a,i)=>{{
    const tLabels = {{free:'免费', paid:'付费', grossing:'畅销'}};
    const tTags = a.charts.map(t=>`<span class="tag-t">${{tLabels[t]||t}}</span>`).join('');
    // 🔴 11-21：国家标签列不再注入 App 徽章（否则每个国家标签都会挂上
    // 图标+付费+价格+分类+🌍N国 一整套，列被撑开没法读）。
    // 名次直接编进链接文本里，链接本身的 title 给出明细；data-nodecor
    // 告诉 app_hover.js 不要装饰这个链接。
    // 国家标签：默认只显示前 6 国，其余折叠为「+N」；点开看全部。
    // 名次直接编进标签文本（紧凑），明细放 title；data-nodecor 让
    // app_hover.js 不要往这个链接注入 App 徽章（否则列会被撑开）。
    const CHART_ZH2 = {{free:'免费榜',paid:'付费榜',grossing:'畅销榜'}};
    // 🔴 11-21 排版整改：国家标签列曾「每国一个标签 + 名次 + 榜型明细」全量平铺，
    // 一格能撑到 6 行 × 3 个国家 = 巨量重复（名次、榜型在别处已有），
    // 把真正的有效信息（App 名 / 开发者 / 上架天数 / 最佳排名）挤没了。
    // 新设计：**两层结构**
    //   第 1 层 = 覆盖广度（🌍N 国）+ Top 3 名次市场（国旗 + #名次）
    //   第 2 层（点「+N」展开）= 全部上榜国家，每个只留「国名 + 名次」
    // 榜型明细不再逐国重复 —— 移到 title 与 hover 卡片里。
    const ccList = a.countries.map(c=>{{
      const rk = a.bestByCountry && a.bestByCountry[c] ? a.bestByCountry[c] : null;
      const ccTypes = a.appear ? a.appear.filter(x=>x.c===c) : [];
      const title = ccTypes.length
        ? (FLAG[c]||'') + ' ' + (NAME[c]||c) + ' · ' + ccTypes.map(x=>(CHART_ZH2[x.t] || x.t) + ' #' + (x.rank !== undefined ? x.rank : '?')).join(' / ')
        : '';
      return {{c:c, rk:rk, types:ccTypes, title:title}};
    }});
    // 按最佳名次升序（名次小 = 表现好），无名次的排最后
    ccList.sort((x,y)=>{{
      const rx = x.rk===null?Infinity:x.rk, ry = y.rk===null?Infinity:y.rk;
      return rx - ry;
    }});
    const TOP_C = 2;                       // 常驻显示的关键市场数
    const isOpenC = ccAllOpen.has(a.id);
    const shownC = isOpenC ? ccList : ccList.slice(0, TOP_C);
    const restC = ccList.length - shownC.length;
    // 🔴 11-21 排版整改：折叠态标签文本压缩为「🇮🇳 #1」—— 国名省略
    //    （国名在 title、在 hover 卡片里都有），只留国旗 + 名次。
    //    一行能塞下 4-5 个市场而不换行。展开态仍显示国名（用户要看清是哪个国家）。
    const cTagOne = (it, withName) => {{
      const rkTxt = it.rk !== null ? ('<b style="color:#0c8599">#' + it.rk + '</b>') : '';
      const nm = withName ? (' ' + (NAME[it.c]||it.c)) : '';
      return `<a class="tag-c" data-nodecor="1" href="${{qimai(a.id, it.c)}}" target="_blank" rel="nofollow noopener"`
        + (it.title ? ` title="${{it.title}}"` : '')
        + `>${{FLAG[it.c]||''}}${{nm}} ${{rkTxt}}</a>`;
    }};
    const cTags = `<span class="cc-sum">🌍 ${{a.countries.length}} 国</span>`
      + shownC.map(it => cTagOne(it, isOpenC)).join('')
      + (restC > 0
        ? `<span class="tag-c-more" data-ccall="${{a.id}}" title="点击展开全部 ${{a.countries.length}} 个上榜国家">+` + restC + `</span>`
        : '');
    // 🔴 11-21 排版整改：App 名后只保留「**不能从其它列推出**」的信号。
    // 删除的（均在同行其它列已有，重复占空间）：
    //   游戏/非游戏 ↔ 分类列（Games 已由 CAT_ZH 转中文「游戏」）
    //   💰价格 / 📱二级分类 / 🌍N国 / 付费 → 由 app_hover.js 统一处理：
    //     密集表格内只注入图标 + hover，明细在 hover 卡片里
    // 保留的（唯一信号，别处没有）：支持手表
    const watchBadge = a.isWatch ? '<span class="badge-watch">⌚</span>' : '';
    const badges = watchBadge;

    // ─────────────────────────────────────────────────────────────
    // 🔴 11-21 语义修正：把「上架」和「上榜」拆成两列，各说各的事实。
    //   上架列 = App Store 商店上架至今（Apple 官方 releaseDate）
    //   上榜列 = 进入我方榜单至今（快照轨迹），「在榜」= 当前连续在榜天数
    // 上一版把两者混为一谈：上架列挂的「新上榜」标记算的其实是 releaseDays（新上架），
    // 导致「当日新上榜」只能筛出 2 个 App，而真正的今日新进榜有 2585 个。
    // ─────────────────────────────────────────────────────────────
    // 「上架」列：绝对日期 + 天数（同一事实的两种表达，合成一格）
    const rd = a.releaseDate||'—';
    // 🔴 11-22：天数去掉「天」后的空格（1641 天 → 1641天）——
    //   上架列要同时容纳「日期 + 天数 + 标记」三段，最宽样本实测 186px。
    const dd = a.releaseDays===null?'':(a.releaseDays+'天');
    // 标记语义改口：这是**上架**维度，不是上榜维度 → 「刚上架 / 本周上架 / 新上架」
    // 🔴 11-22：与上榜列一致改成小圆标（文字徽章 42px 会把列撑爆）
    const upTag = a.newToday ? '<span class="up-tag up-today" title="今天刚上架 App Store">今</span>'
                  : (a.newWeek ? '<span class="up-tag up-week" title="本周新上架 App Store">近7</span>'
                  : (a.recentRelease ? '<span class="up-tag up-new" title="上架 ≤180 天">新</span>' : ''));
    // 🔴 「日期 · 天数」用 · 分隔 —— 两个独立事实挤在一起会读成 "2011-11-175483"。
    //    分隔符挂在 .up-d 的 ::after 上（而非文本节点），padding-right 才真正生效，
    //    且文本层顺序是「日期 · 天数」可读。
    const upCell = `<span class="up-d">${{rd}}</span><span class="up-t">${{dd}}</span>${{upTag}}`;

    // 「上榜」列：上榜天数（主）+ 当前连续在榜天数
    //   上榜天数 = 轨迹首日→最新日（含断档）；chartTruncated 时是**下界** → 显示 ≥N 天
    const cd = a.chartDays===null || a.chartDays===undefined ? null : a.chartDays;
    const cdTxt = cd===null ? '—' : (a.chartTruncated ? (cd + '+天') : (cd + ' 天'));
    const sd = a.streakDays===null || a.streakDays===undefined ? null : a.streakDays;
    // 🔴 11-22 排版：在榜天数只在与上榜天数不同时才有信息量（等于=一直连续在榜）。
    //    但「≥89 天在榜 86 天」两个数字挤在一起读不出来，且带标记时列宽 116px
    //    会溢出换行（实测 scrollW 144 > clientW 116 → 行高 35px 撑到 53px，
    //    且同行所有 td 等高）。
    //    按「密集表格内只保留主信息 + 其余下沉」的排版铁律：
    //    在榜天数 → title（hover 可见）；标记 → 图标徽章，不再撑列宽。
    const sdTxt = (sd===null || cd===null || sd>=cd) ? '' :
      ('<span class="ch-streak" title="当前连续在榜 ' + sd + ' 天（真掉榜才重置）">·' + sd + 'd</span>');
    // 🔴 11-22 CDP 验收第二轮（精确到像素）：可用内容宽 = 116 - 8 - 8 = **100px**
    //    实测各部分：.ch-d 32.9~36.5px · .ch-streak 14.9px(+4px margin) ·
    //             每个 .up-tag 18px(+3px margin)
    //    → 2 徽章 + streak = 97.4px ✅ ；3 徽章 + streak = **118.4px ❌ 超 18px**
    //    而「3 徽章 + streak」的格子有 107 个（首/市/榜、市/榜/回）。
    //    修法：**3 个及以上徽章时省略 streak 后缀** —— streak=1 是弱信息
    //    （「连续在榜 1 天」），完整语义在 .ch-d 的 title 里 → 不丢信息。
    //    （徽章数必须在 sdTxt 之前算出，所以放到 chTags 构造之后覆写 sdTxt。）
    let sdTxtFinal = sdTxt;
    // 🔴 11-22：「新进榜」拆成四粒度标签。
    //   首 = 全球首次上榜（从未在任何国家任何榜出现过，今天第一次）
    //   市 = 新市场首登（首次进入某个国家，且该国段今天之前采过 → 可信）
    //   榜 = 段级首登（首次进入某国某榜型）
    //   回 = 回归榜（此前进过，今天掉榜后回来 —— 不是"首次"）
    // 🔴 排版铁律：密集表格内只保留**图标**，文字进 title。
    //   旧做法是「今 / 近7」文字徽章 → 18px 宽小圆标，四个标签最多占 72px，
    //   会把上榜列（116px）撑爆换行 → 同行所有 td 等高 → 行高暴涨。
    //   → 用 1 个汉字 + tooltip，最宽 4 个 = 4×23 = 92px < 116px。
    const chTags = [];
    if (a.chartFirstToday)   chTags.push('<span class="up-tag up-first" title="全球首次上榜：此前从未出现在任何国家的任何榜单，今天第一次">首</span>');
    if (a.marketFirstCount)  chTags.push('<span class="up-tag up-mkt" title="新市场首登：首次进入 ' + (a.marketFirstToday||[]).map(c=>(FLAG[c]||'')+' '+(NAME[c]||c)).join('、') + '（该市场此前采过，可信）">市</span>');
    if (a.segFirstCount)     chTags.push('<span class="up-tag up-seg" title="段级首登：首次进入 ' + (a.segFirstToday||[]).join('、') + '">榜</span>');
    if (a.chartReentryToday) chTags.push('<span class="up-tag up-re" title="回归榜：此前进过，今天掉榜后重新进榜（非首次）">回</span>');
    const chTag = chTags.join('');
    // 🔴 3 个及以上徽章时省略 streak 后缀（宽度不够，streak=1 是弱信息，
    //    完整语义在 title 里）。见上方 sdTxt 处的像素级说明。
    if (chTags.length >= 3) sdTxtFinal = '';
    const chTitle = (sd===null || cd===null) ? '' :
      ('上榜 ' + cd + ' 天（' + (a.chartFirst || '?') + ' 起）· 当前连续在榜 ' + sd + ' 天'
       + (a.chartFirstToday ? ' · 全球首次上榜' : '')
       + (a.marketFirstCount ? ' · 新市场首登 ' + (a.marketFirstToday||[]).map(c=>(NAME[c]||c)).join('、') : '')
       + (a.segFirstCount ? ' · 段级首登 ' + (a.segFirstToday||[]).join('、') : '')
       + (a.chartReentryToday ? ' · 回归榜（掉榜后重新进榜）' : ''));
    const chCell = `<span class="ch-d" title="${{chTitle}}">${{cdTxt}}</span>${{sdTxtFinal}}${{chTag}}`;

    // 行高亮：优先突出「全球首次上榜」（最强信号），其次新市场首登
    const cls = a.chartFirstToday ? 'hl-today' : (a.marketFirstCount ? 'hl-mkt' : (a.chartReentryToday ? 'hl-re' : ''));
    const isOpen = expanded.has(a.id);
    const caret = isOpen ? '▾' : '▸';
    // 🔴 App 名单行截断：最长 93 字符，290px 列必然折行 → 行高暴涨。
    // 单行 + ellipsis，完整名进 title（hover 仍能看全）。
    const main = `<tr class="${{cls}}" style="cursor:pointer" onclick="toggleRow('${{a.id}}')"><td class="idx">${{caret}} ${{i+1}}</td>`
      + `<td class="name"><a href="${{esc(a.url)}}" target="_blank" rel="nofollow noopener" title="${{esc(a.name)}}" onclick="event.stopPropagation()"><span class="nm">${{esc(a.name)}}</span>${{badges}}</a></td>`
      + `<td class="dev"><span class="dv">${{esc(a.developer)}}</span></td>`
      + `<td class="cats"><span class="ct">${{esc(CAT_ZH[a.category] || a.category)}}${{a.genre && a.genre !== a.category ? '<span class="cg"> · ' + esc(CAT_ZH[a.genre] || a.genre) + '</span>' : ''}}</span></td>`
      + `<td class="up">${{upCell}}</td>`
      + `<td class="ch">${{chCell}}</td>`
      + `<td class="charts-cell">${{tTags}}</td><td class="cc-cell">${{cTags}}</td>`
      + `<td>#${{a.bestRank}}</td></tr>`;
    return main + (isOpen ? detailRow(a) : '');
  }}).join('');
}}
function gotoDate(href){{ if(href) window.location.href = href; }}
document.addEventListener('click', function(ev){{
  const t = ev.target.closest && ev.target.closest('[data-ccall]');
  if (t) {{ ev.stopPropagation(); toggleCCAll(t.getAttribute('data-ccall')); }}
}});
renderChips();
syncGenreOptions();   // 🔴 11-22：先建好二级分类选项，再首次 apply
apply();
document.getElementById('loading').style.display = 'none';
</script>
<script src="app_hover.js?v=20261125d"></script>
</body></html>"""

    # 当日归档（与 report/analysis 一致）；文件名 raw_YYYY-MM-DD.html
    archive_path = os.path.join(BASE, f"raw_{data_date}.html")
    open(archive_path, "w", encoding="utf-8").write(html)

    if target_date is None:
        # 默认模式：写 raw.html（最新视图）；归档文件已覆盖 raw_<today>.html
        open(RAW, "w", encoding="utf-8").write(html)
        print(f"raw generated: {RAW}  (apps={len(apps)}, segments={n_seg}, data_date={data_date})")
        print(f"  archive: {archive_path}")
    else:
        # 历史归档模式：只写 raw_<date>.html，不动 raw.html（保持最新视图）
        print(f"raw archive backfilled: {archive_path}  (apps={len(apps)}, segments={n_seg}, data_date={data_date})")
        print(f"  raw.html 保持最新视图，未被覆盖。")


if __name__ == "__main__":
    # 🔴 2026-11-22：进程内内存护栏（详见 mem_guard.py 顶部说明）。
    import mem_guard
    mem_guard.install(limit_mb=1200)
    main()
