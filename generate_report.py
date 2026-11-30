#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
多国家 × 多榜单 · 结论型日报生成器（appID 中心 + 中英双语）
==========================================================
- 按 appID 去重聚合：同款 App 跨国家/榜单只显示一张卡
- 国家 / 付费·免费榜 / 分类 作为标签贴在卡片上
- 全站 简体中文 / English 双语（右上角切换）
- 游戏 / App 分类保留

每日由 automation 调用：python3 generate_report.py
无第三方依赖（仅标准库）。
"""
import json
import os
import re
import html as _html
import datetime
import sys
import urllib.request
from collections import Counter
import appstore_feed as feed
import watch_support

BASE = os.path.dirname(os.path.abspath(__file__)
)
DATA = os.path.join(BASE, "data")
REPORT = os.path.join(BASE, "report.html")

# 🔴 11-22：静态资源 cache-bust 版本号。
#   genre_filter.js / genre_filter.css / app_hover.js 共用同一个版本号 ——
#   改任何一个都要 bump，否则浏览器继续吃旧缓存（改了不生效的经典原因）。
#   🔴 11-25 更正：**不是全局单一来源**。report.html / analysis.html 由本常量注入
#   （generate_analysis.py 转引 g.ASSET_VER）；但 generate_raw.py、build_index.py、
#   entry_age_trend.html 是脚本内字面量 → bump 必须**四处一起改**，
#   否则 raw / 首页 / 新进分布页仍吃旧缓存。
#   🔴 11-25 追加第五处：emit_emergence.py 的 HOVER_ASSET_VER（新涌现页自带模板）。
#   test_app_media_gap.py V 组锁前四处，test_emergence_hover.py E 组锁第五处。
#   版本史：20261122a 初版筛选器 / 20261122b 修三处真 bug（活锁、分组判定、作用域）
#           20261123b 专题三态 / 20261125b hover 卡片放大 + 横图自适应 + 无图兜底
#           20261125c 无媒体数据也弹详情卡 + 新涌现页接回 qimai/hover
#           20261125d 多张横图自适应高度，浮层不再裁掉下半段
ASSET_VER = "20261125d"

# 以下常量统一来自 appstore_feed（63 国 × free/paid/grossing），三处不再各写一份
SEG_ORDER = feed.SEG_ORDER
COUNTRY_NAME = feed.COUNTRY_NAME
COUNTRY_EN = feed.COUNTRY_EN
COUNTRY_FLAG = feed.COUNTRY_FLAG
CHART_ZH = {"free": "免费榜", "paid": "付费榜", "grossing": "畅销榜"}
CHART_EN = {"free": "Free", "paid": "Paid", "grossing": "Top Grossing"}
CAT_ZH = {"Games": "游戏", "Entertainment": "娱乐", "Utilities": "工具", "Graphics & Design": "图形与设计",
          "Sports": "体育", "Navigation": "导航", "Simulation": "模拟", "Strategy": "策略", "Adventure": "冒险",
          "Puzzle": "解谜", "Roleplaying": "角色扮演", "Action": "动作", "Board": "棋牌", "Casual": "休闲",
          "Education": "教育", "Productivity": "效率", "Lifestyle": "生活", "Music": "音乐",
          "Photo & Video": "摄影录像", "Social Networking": "社交", "Finance": "财务",
          "Health & Fitness": "健康健身", "Travel": "旅行", "Business": "商务", "Weather": "天气",
          "Food & Drink": "美食", "News": "新闻", "Reference": "参考", "Shopping": "购物",
          "Book": "图书", "Medical": "医疗", "Stickers": "贴纸"}

# ----------------- 分析师研究笔记（中文） -----------------
ANALYSIS = {
    "6764310415": "物理沙盒多人游戏，原为 Steam/Switch 热门独立作、由 Curve Digital 移植移动端。上架仅 4 天即冲入付费榜 #35——multiplayer 社交裂变 + 家庭友好定位使其首发势能极强。",
    "6760401505": "Level-5（雷顿教授、妖怪手表开发商）知名 RPG franchise 移动版，'i' 为 Switch/PS 增强版高保真移植。$24.99 是付费榜极少见的超高定价，走「忠实主机移植」路线而非低价走量。",
    "6762803589": "Future Friends Games 出品的 Roguelike 老虎机 RPG。上架 7 天已进 Top15、评分近 4.9，是本期上升最快的买断制小品之一。",
    "6757541297": "Portable Moose 的邪典恐怖解谜冒险，原为 2016 年 PC 神作移动端移植（17+）。口碑驱动（4.9），属「经典独立 IP 移植」型信号。",
    "6748751735": "Rusty Lake（Cube Escape 系列）全新点击解谜续作。1366 条评分、4.95 高分说明粉丝基本盘极厚，是本期最稳的「系列新作」信号。",
    "6797274503": "独立开发者 Tom Klimek 的大学橄榄球数据 app，季节性极强（新赛季开启即冲榜）。评分少但满分，属「赛事周期型」工具。",
    "6786316806": "LAIKA 联名公共艺术步道 companion app（找雕塑/打卡），非游戏。评分仅 3.5，属「活动配套工具」型，靠线下活动短期带量。",
    "6753077755": "Butterscotch Shenanigans（Crashlands 开发商）的 roguelike「Dude 收集」游戏。#16 且 4.68 分，是「工作室品牌红利」的典型案例。",
    "6785557805": "针对 Meta Ray-Ban 等智能眼镜的蓝牙信号扫描隐私工具，蹭「反科技巨头监控」热点。付费榜中罕见的「时事/隐私议题」型 Utility。",
    "6755858938": "iPhone 复古模拟器前端（支持 3DS/NDS/PSP 等多平台），处于模拟器法律灰色地带。$1.99 低价 + 手柄/外接大屏定位吸引硬核玩家。",
    "6748056918": "GIANTS Software 年货级 farm sim 手游版，系列常态在榜。3.83 分偏低（首发常伴随 bug），但 336 评分说明体量稳定，属「年度续作」型。",
    "6747752407": "Stray Fawn Studio（Niche、云中城开发商）的「国际象棋 roguelike」。2713 条评分、4.89 分，是本期新晋中口碑与体量最稳的长尾产品。",
    "6746919411": "网红/内容创作者（MogDogBlog）出品的 plinko 数值 roguelike，靠创作者粉丝导流。#96 偏低，属「创作者经济 + 买断小品」长尾。",
    "6758328352": "刮刮乐放置增量游戏，Funday Games 出品。2376 评分、4.88，是本期新晋中留存最久（159 天仍在榜）的长尾爆款。",
}
# ----------------- 分析师研究笔记（English） -----------------
ANALYSIS_EN = {
    "6764310415": "Physics-based open-world multiplayer sandbox; popular Steam/Switch indie hit ported by Curve Digital. #35 within 4 days—multiplayer virality + family-friendly positioning drive a strong debut.",
    "6760401505": "Level-5 (Professor Layton, Yo-kai Watch) RPG franchise on mobile; 'i' is the enhanced Switch/PS port. $24.99 is a rare premium price—faithful console-port strategy, not low-price volume.",
    "6762803589": "Roguelike slot-machine RPG by Future Friends Games. #15 within 7 days, ~4.9 rating—among the fastest-rising premium indies this period.",
    "6757541297": "Cult horror adventure by Portable Moose, originally a 2016 PC hit, now mobile port (17+). Rating-driven (4.9); a 'classic indie-IP port' signal.",
    "6748751735": "Rusty Lake (Cube Escape) new point-and-click sequel. 1,366 ratings, 4.95—thick fan base; the steadiest 'series new release' signal this period.",
    "6797274503": "Indie dev Tom Klimek college-football data app; highly seasonal (spikes at season open). Few but perfect ratings—'event-cycle' tool.",
    "6786316806": "LAIKA-collab public-art trail companion (find sculptures/check-in), not a game. 3.5 rating—'event-support' type, short-term lift from offline events.",
    "6753077755": "Butterscotch Shenanigans (Crashlands studio) roguelike 'dude collector'. #16, 4.68—mature studio's premium indie debuts steady upper-mid; textbook 'studio brand dividend'.",
    "6785557805": "Bluetooth scanner for smart glasses (Meta Ray-Ban etc.), riding 'anti-tech-giant surveillance' sentiment. Rare 'current-affairs/privacy' Utility on the paid chart.",
    "6755858938": "iPhone retro emulator frontend (3DS/NDS/PSP etc.), legal gray area. $1.99 + controller/big-screen targets hardcore players; 'policy-sensitive' type.",
    "6748056918": "GIANTS annual farm-sim mobile; series staple. 3.83 (low, typical launch bugs) but 336 ratings = stable volume; 'annual sequel' type.",
    "6747752407": "Stray Fawn Studio (Niche, Cloud Empire) 'chess roguelike'. 2,713 ratings, 4.89—most stable long-tail among new entrants.",
    "6746919411": "Plinko number roguelike by creator (MogDogBlog); creator-fan traffic. #96 low—'creator-economy + premium indie' long tail.",
    "6758328352": "Scratch-card idle incremental by Funday Games. 2,376 ratings, 4.88—longest-retained new entrant (159d still charting).",
}

# ----------------- 工具 -----------------
def now():
    return datetime.datetime.now(datetime.timezone.utc)

def days_ago(rd, ref=None):
    """rd 距参考时刻的天数；ref 为 None 时用当前时间。

    历史回填（target_date 指定）时必须传入「该日 23:59:59Z」作为 ref，否则会用
    今天倒推，把当时刚上架 2 天的 App 算成已上架 30 天 → 「🔥 强首发爬榜 / 🆕 新晋」
    标签与实际不符，且新旧日报不可比。
    """
    if not rd:
        return None
    try:
        base = ref or now()
        return (base - datetime.datetime.fromisoformat(rd.replace("Z", "+00:00"))).days
    except Exception:
        return None


def ref_dt_of(target_date):
    """把 'YYYY-MM-DD' 转成当日 23:59:59Z（UTC）；None 则返回 None（表示用当前时刻）。"""
    if not target_date:
        return None
    try:
        return datetime.datetime.fromisoformat(target_date + "T23:59:59+00:00")
    except Exception:
        return None


_SNAP_NAME_DATE_RE = re.compile(r"_(\d{8})_\d{6}\.json$")


def _snap_name_date(fname):
    """从快照文件名取 YYYYMMDD（取不到返回 None）。"""
    m = _SNAP_NAME_DATE_RE.search(fname)
    return m.group(1) if m else None

def load_segments(target_date=None):
    """加载各 (country, type) 段的历史快照（按 ts 升序）。

    target_date 给定时（'YYYY-MM-DD'），只保留 ts <= 该日 23:59:59 的快照，
    于是 groups[key][-1] 恰为该日最后一份 —— 这是历史回填的关键：它让
    build() / collect_ids() 复用**完全同一条构建路径**，新旧日报口径可比。

    同时按文件名内嵌的 YYYYMMDD 先剪枝（不 json.load 未来日期的文件）。
    实测回填早期日期时可少读上百份文件；不剪枝则每次都要读全量 2000+ 份。
    """
    groups = {}
    cutoff = (target_date + "T23:59:59") if target_date else None
    name_cut = target_date.replace("-", "") if target_date else None
    for f in os.listdir(DATA):
        if not (f.startswith("snapshot_") and f.endswith(".json") and f.count("_") >= 3):
            continue
        # 廉价前置剪枝：文件名日期晚于目标日 → 必然用不到，直接跳过不读盘
        if name_cut:
            fd = _snap_name_date(f)
            if fd and fd > name_cut:
                continue
        try:
            d = json.load(open(os.path.join(DATA, f), encoding="utf-8"))
        except Exception:
            continue
        if "charts" not in d or not d.get("country") or not d.get("type"):
            continue
        # 精确剪枝：文件名是本地时间（UTC+8），内部 ts 是 UTC，跨零点需用真实 ts 复核
        if cutoff and (d.get("ts") or "") > cutoff:
            continue
        groups.setdefault((d["country"], d["type"]), []).append(d)
    for k in groups:
        groups[k].sort(key=lambda x: x.get("ts", ""))
    return groups

def compute_seg_new(groups):
    """每段的新进榜 app_id 集合（仅当该段有 ≥2 份历史快照时计算，避免扩增国家误判）：
       today = 最新快照有、上一份快照无；week = 最新快照有、最早一份快照无（跟踪窗口内首进榜）。
    """
    out = {}
    for k, lst in groups.items():
        if len(lst) < 2:
            out[k] = {"today": set(), "week": set()}
            continue
        latest_ids = {str(r.get("app_id")) for r in lst[-1].get("charts", []) if r.get("app_id")}
        prev_ids = {str(r.get("app_id")) for r in lst[-2].get("charts", []) if r.get("app_id")}
        first_ids = {str(r.get("app_id")) for r in lst[0].get("charts", []) if r.get("app_id")}
        out[k] = {"today": latest_ids - prev_ids, "week": latest_ids - first_ids}
    return out

# 🔴 2026-11-22：lookup 缓存裁剪白名单（根治内存放大）
# ------------------------------------------------------------------
# 实测（本地 lookup_2026-09-28.json，2552 条）：
#   文件 25.6MB → 解析后 RSS 206MB（**放大 7.1×**）
#   字段体积占比：supportedDevices 40.2% · description 20.7% ·
#                  screenshotUrls 10.6% · ipadScreenshotUrls 7.6% ·
#                  description_cn 7.5% · releaseNotes 2.1% · artworkUrl* 4.8%
#   → **supportedDevices（设备型号列表）+ 三组截图 URL 合计占 ~60%，项目一个都不用。**
#
# 全仓库对 meta 的实际访问点（grep 全量确认）：
#   genres / price / averageUserRating / ratingCount / artistName / sellerName
#   / trackName / description / description_cn / version / trackContentRating
#   / trackViewUrl / isWatch
# 其余字段（设备列表、截图、features、advisories、releaseNotes…）一律丢弃。
#
# 裁剪后单条体积 10763B → 约 2500B（-77%），服务器 7442 ids 的 lookup
# 从「76MB json → 约 540MB RSS」降到「约 19MB json → 约 135MB RSS」。
#
# 🔴 字段名陷阱（实测确认）：Apple lookup 返回的是 **`userRatingCount`**，
#    而本模块的 `m.get("ratingCount")` **取不到值** → 报告页「N 条评价」恒为 0、
#    「口碑稳固」标签（rc>=1000）**从未触发过**。
#    这与 11-21「ratingCount 不得作为门槛」的裁定不冲突（该门槛已废止），
#    但**本次裁剪不得改变任何既有输出** → 保留 `ratingCount` 键名的同时
#    把 `userRatingCount` 一并留在白名单里，两个名字都在，行为完全不变。
LOOKUP_KEEP_FIELDS = (
    "trackName", "artistName", "sellerName", "genres", "genreIds", "primaryGenreName",
    "price", "formattedPrice", "currency",
    # 🔴 11-30：币种追溯字段**必须在白名单里**，否则 slim_lookup_entry 会裁掉
    #    → 下游拿不到「这个 price 是哪国货币」→ 蓝海带的美元带判据失效。
    "priceCurrency", "priceLocalPrice",
    "averageUserRating", "ratingCount", "userRatingCount",
    "version", "trackContentRating", "trackViewUrl", "bundleId",
    "description", "description_cn", "isWatch", "releaseDate", "currentVersionReleaseDate",
)


def slim_lookup_entry(entry):
    """把一条 Apple lookup 结果裁剪到白名单字段。"""
    if not isinstance(entry, dict):
        return entry
    out = {}
    for f in LOOKUP_KEEP_FIELDS:
        if f in entry:
            out[f] = entry[f]
    return out


def _lookup_chunk(ids, country, lang):
    out = {}
    for i in range(0, len(ids), 100):
        chunk = ",".join(ids[i:i + 100])
        url = "https://itunes.apple.com/lookup?id=" + chunk + "&country=" + country + "&lang=" + lang
        try:
            res = feed.http_get(url)
        except Exception as e:
            print("lookup failed:", e, file=sys.stderr)
            continue
        for x in res.get("results", []):
            out[str(x.get("trackId"))] = x
    return out

def raw_lookup(ids, countries=None):
    """向 Apple lookup 接口批量取元数据。

    🔴 2026-11-02 修复：原来固定只查 us + cn 两个市场，导致**区域性 App 永远抓不到**。
    实测 10-26 缺的 411 个 id 里有 Airtel Xstream（印尼）、majica（日本）这类
    只在单一市场上架的 App —— 它们在 us/cn 的 resultCount 恒为 0，
    于是每次回填都「补抓失败」，缓存里永远缺这批，报告里它们的分类/评分全空。

    🔴 第二个坑（更要命）：**不能把不同市场的 id 混在同一个请求里**。
    实测把 411 个多国 id 一次性发给 lookup 接口，即使带上正确的 country 参数，
    返回的也是 resultCount=0；改成「每个 id 单独查它自己的市场」就全部命中。
    所以这里按「id 属于哪些市场」分组，同市场的 id 批量查（每批 100 个），
    单个批次失败时再降级为逐个查。

    countries 传入 {id: [国家]} 形式的映射（由 collect_ids(with_countries=True) 提供）。
    """
    out = {}
    ids = [str(i) for i in ids]
    if not ids:
        return out

    # 建立 id → 市场集合 的映射
    id_cc = countries if isinstance(countries, dict) else {}
    # 分组：市场 → 该市场要查的 id 列表
    by_cc = {}
    no_cc = []
    for aid in ids:
        ccs = [c for c in (id_cc.get(aid) or []) if c]
        if not ccs:
            no_cc.append(aid)
            continue
        for c in ccs:
            by_cc.setdefault(c, []).append(aid)

    def _take(got):
        """合并 lookup 结果。

        🔴🔴 11-29 修复：原实现是纯 first-wins（`if k not in out`）→
           每个 App 的 **price 取决于它第一个被查到的国家区**（本币），
           而 by_cc 的遍历顺序每天随采集结果变化 →
           **同一个 App 的 price 每天在变**（实测 TypeDraw：11-27 CNY 15.0 /
           11-28 NGN 7900 / 11-29 EUR 5.99）。
           后果：蓝海带的美元价格带（$0.99-$9.99）把 25 个里的 21 个
           误判「价格出带」→ 入带数从 6 掉到 2（口径漂移，不是市场变化）。

        → 现在：**美区结果优先覆盖**（Apple 官方美区定价，与美元带口径一致），
          其余国家仅作兜底（保证只在单一市场上架的 App 仍能拿到元数据）。
        → 同时保留原币种到 priceCurrency / priceLocalPrice，便于事后按汇率换算。
        """
        n = 0
        for k, v in got.items():
            if not isinstance(v, dict):
                continue
            cur = v.get("currency")
            prev = out.get(k)
            if prev is None:
                # 首次：记录本币信息
                if cur and cur != "USD":
                    v = dict(v)
                    v["priceCurrency"] = cur
                    v["priceLocalPrice"] = v.get("price")
                out[k] = v
                n += 1
                continue
            prev_cur = prev.get("currency")
            # 🔴 美区覆盖：已有本币 + 新的是 USD → 用美区价替换（保留本币信息）
            if cur == "USD" and prev_cur != "USD":
                merged = dict(v)
                if prev_cur:
                    merged["priceCurrency"] = prev_cur
                    merged["priceLocalPrice"] = prev.get("price")
                out[k] = merged
            elif prev_cur == "USD" and cur != "USD":
                # 已有美区价 → 不被本币覆盖
                pass
            # 其余情况保持 first-wins（美区已在、或都是本币）
        return n

    # 1) 主路径：每个市场批量查（每批 100 个 id，与原实现同规格）
    #    🔴🔴 11-29：**美区必须先查**。原实现按 by_cc 的插入顺序遍历
    #    （= App 首次出现在哪个国家就哪个先来），顺序每天随采集结果变化 →
    #    price 的币种随机。改成显式把 us 提到最前，
    #    保证 price 恒为美区价（Apple 官方口径，与美元带一致）。
    _cc_order = sorted(by_cc.keys(), key=lambda c: (c != "us", c))
    for c in _cc_order:
        cids = by_cc[c]
        try:
            _take(_lookup_chunk(cids, c, "en_us"))
        except Exception as e:
            print("lookup failed country=%s: %s" % (c, e), file=sys.stderr)

    # 2) 兜底：批量没命中的 id，逐个查它自己的市场
    #    （批量接口对「混合市场 id」的批次会整批返回空，必须逐个确认）
    rest = [a for a in ids if a not in out]
    if rest:
        print("[lookup] 批量未命中 %d 个，逐个重查…" % len(rest), file=sys.stderr)
        for aid in rest:
            ccs = [c for c in (id_cc.get(aid) or []) if c] or ["us"]
            # 🔴 11-29：同样**美区优先**（与主路径一致）→ price 币种稳定
            ccs = sorted(ccs, key=lambda c: (c != "us", c))
            for c in ccs:
                try:
                    one = _lookup_chunk([aid], c, "en_us")
                except Exception:
                    continue
                if one:
                    _take(one)
                    break
            if aid in out:
                continue
        # 3) 最后兜底：没有任何市场信息的 id（历史调用路径），统一查 us/cn
        rest2 = [a for a in rest if a not in out]
        for c in ("us", "cn"):
            if not rest2:
                break
            try:
                _take(_lookup_chunk(rest2, c, "en_us"))
            except Exception:
                pass
            rest2 = [a for a in rest2 if a not in out]

    # 中文描述：只给已取到的补 cn 语言版本
    if out:
        try:
            cn = _lookup_chunk(list(out.keys()), "cn", "zh_cn")
        except Exception:
            cn = {}
        for k, v in cn.items():
            d = v.get("description")
            if d:
                out.setdefault(k, {})["description_cn"] = d
    # 计算并写入 isWatch；同时回填 watch_support 缓存（兼容新旧 dict/bool 格式）
    # 🔴 2026-11-22：**必须在裁剪之前**算完 isWatch —— 它依赖 supportedDevices，
    #    而 supportedDevices 正是我们要丢弃的最大字段（占缓存 40.2% 体积）。
    wc = watch_support.load_cache()
    wc_new = 0
    for k, v in out.items():
        sd = v.get("supportedDevices") or []
        is_w = watch_support.is_watch_app(sd)
        v["isWatch"] = is_w
        existing = wc.get(k)
        prev_watch = watch_support.is_watch(wc, k) if existing is not None else None
        if prev_watch != is_w:
            # 写新格式：完整 dict（其他字段从现有 record 继承；无记录则只写 watch）
            base = dict(existing) if isinstance(existing, dict) else {}
            base["watch"] = is_w
            wc[k] = base
            wc_new += 1
    if wc_new:
        watch_support.save_cache(wc, meta={"source": "report_raw_lookup"})

    # 🔴 2026-11-22：裁剪掉项目不用的字段再返回。
    #    supportedDevices(40%) + screenshotUrls/ipadScreenshotUrls(18%) +
    #    artworkUrl*(5%) + features/advisories/releaseNotes(3%) 全部丢弃。
    #    → 单条 10763B → 约 2500B，写盘体积和解析内存同步下降，**输出不变**。
    out = {k: slim_lookup_entry(v) for k, v in out.items()}
    return out

# ----------------- lookup 日期缓存 -----------------
# 同一天多次运行（report + analysis）共用同一份 lookup，避免国区 store 抖动导致
# is_game / games 计数在两份产物间自相矛盾。
def load_meta(all_ids, id_countries=None):
    """当天首次运行建立 lookup 缓存；之后只在缺失时补抓，不再整体重建（避免重复打 Apple）。

    关键修复：旧逻辑直接复用当天已存在的缓存，但当缓存由「采集不全的早期运行」建立时，
    会缺失大量 app_id 的元数据（分类/定价/评分），导致 report/analysis 归类错乱、
    与 raw.html 对不上。现改为「合并补抓」：保留已有有效条目，仅补抓缺失的 app_id。

    🔴 2026-11-02：id_countries 传入 {id: [国家]} 后，补抓会按**该 App 真实上架的市场**
    去查，而不是固定 us/cn。区域性 App（如印尼 Airtel Xstream、越南 ShopeePay）
    在 us/cn 的 resultCount 恒为 0，不传国家就永远抓不到。
    """
    today = datetime.date.today().strftime("%Y-%m-%d")
    cache = os.path.join(DATA, "lookup_" + today + ".json")
    cached = {}
    if os.path.exists(cache):
        try:
            cached = json.load(open(cache, encoding="utf-8"))
            # 🔴 2026-11-22：读缓存时也裁剪一次。
            #    旧缓存文件里存的是完整 Apple 对象（含 supportedDevices / 三组截图 URL），
            #    实测加载 25.6MB 文件 → RSS 206MB（放大 7.1×）。裁掉不用的字段后
            #    **内存占用立即下降，且不改变任何输出**（那些字段没人读）。
            n0 = len(cached)
            cached = {k: slim_lookup_entry(v) for k, v in cached.items()}
            if len(cached) != n0:
                print("[lookup] 缓存条目数异常", file=sys.stderr)
        except Exception as e:
            print("lookup cache read failed, refetch:", e, file=sys.stderr)
            cached = {}
    need = set(str(i) for i in all_ids)
    missing = need - set(cached.keys())
    if missing:
        print(f"[lookup] 缓存覆盖 {len(cached)}/{len(need)}，补抓缺失 {len(missing)} 个…", file=sys.stderr)
        fresh = raw_lookup(list(missing), countries=id_countries)
        cached.update(fresh)
        try:
            json.dump(cached, open(cache, "w", encoding="utf-8"), ensure_ascii=False)
        except Exception as e:
            print("lookup cache write failed:", e, file=sys.stderr)
    return cached

def summarize_desc(text, max_len=120):
    """清洗并截断官方描述：去项目符号、压缩空白、按字数截断，空则返回 None。"""
    if not text:
        return None
    s = re.sub(r"^\s*[\-\*\u2022\u25cf\u25aa]\s*", "", text.strip(), flags=re.M)
    s = re.sub(r"\s+", " ", s).strip()
    if not s:
        return None
    if len(s) <= max_len:
        return s
    cut = s[:max_len]
    sp = cut.rfind(" ")
    if sp > int(max_len * 0.6):
        cut = cut[:sp]
    return cut.rstrip(". ,;:") + "\u2026"

def _zh_cat(genres):
    """从 genres 列表取第一个可翻译的分类中文名。"""
    if not genres:
        return "应用"
    g = genres[0] if isinstance(genres, list) else genres
    return CAT_ZH.get(g, g)

def _price_label(price, currency=None, formatted=None):
    """价格标签。

    🔴🔴 11-29：price 的币种曾每天漂移（lookup 多国合并 first-wins）→
       页面写死 `$` 但值是本币（如 149.99 卢比被标成 $149.99）。
       → 现在用 currency 决定符号；非美元时用 formattedPrice（带原币种符号）。
    """
    if price is None or price == 0:
        return "免费"
    cur = (currency or "").upper()
    if cur and cur != "USD":
        # 非美元 → 用带原币种符号的 formattedPrice（若可用）
        if formatted:
            return f"{formatted}（{cur}）"
        return f"{price:g}（{cur}）"
    if price >= 19.99:
        return f"${price:.2f}（高定价）"
    return f"${price:.2f}（买断）"


def _price_text(a):
    """卡片上的价格文本（带币种感知）。"""
    p = a.get("price")
    if p is None:
        return "—"
    cur = (a.get("priceCurrency") or "").upper()
    if cur and cur != "USD":
        return a.get("formattedPrice") or f"{p:g} {cur}"
    return f"${p:g}"

def _rating_label(rating, count):
    """🔴 11-21：评分数取自 iTunes lookup 的**美国区**数据（LOOKUP_URL 写死
    country=us），却展示在各国榜单页上 —— 口径不一致。已在页面标注「美区参考」，
    且评分数已从「初期机会」的筛选与打分中移除（见 api_server.RISING_REQUIRE_RATING）。"""
    if rating is None or count is None or count == 0:
        return "暂无评分"
    return f"{rating:.1f} 分（{count} 条评价）"

def template_zh_note(m):
    """根据 App 元数据自动生成中文笔记（无官方中文描述时的兜底）。"""
    cat = _zh_cat(m.get("genres") or [])
    price = _price_label(m.get("price"), m.get("currency") or m.get("priceCurrency"),
                         m.get("formattedPrice"))
    rating = _rating_label(m.get("averageUserRating"), m.get("ratingCount"))
    dev = m.get("artistName") or m.get("sellerName", "") or "未知开发者"
    parts = [f"【{cat}类】{dev} 出品，{price}。"]
    if rating != "暂无评分":
        parts.append(f"{rating}。")
    name = (m.get("trackName") or "").strip()
    if name:
        parts.append(f"原名「{name}」。")
    return "".join(parts)

def note_for(aid, m):
    """返回 (zh_note, en_note)；优先级：分析师笔记 > 官方中文描述 > 元数据模板 > 英文摘要 > 占位符。"""
    if aid in ANALYSIS:
        return ANALYSIS[aid], ANALYSIS_EN.get(aid, ANALYSIS[aid])
    desc_en = summarize_desc(m.get("description", ""))
    desc_cn = summarize_desc(m.get("description_cn", ""))
    if desc_cn:
        return desc_cn, (desc_en or desc_cn)
    if desc_en:
        return template_zh_note(m), desc_en
    return "\uff08\u6682\u65e0\u5b98\u65b9\u63cf\u8ff0\uff09", "(No official description)"

_GENRE_MAP = None
def genre_map():
    global _GENRE_MAP
    if _GENRE_MAP is not None:
        return _GENRE_MAP
    m = {}
    try:
        url = "https://itunes.apple.com/WebObjects/MZStoreServices.woa/ws/genres?cc=us"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        data = json.loads(urllib.request.urlopen(req, timeout=30).read())
        def walk(t):
            if isinstance(t, dict):
                for v in t.values():
                    if isinstance(v, dict):
                        gid = v.get("id"); name = v.get("name")
                        if gid and name and str(gid).isdigit() and 6000 <= int(gid) < 7000:
                            m[int(gid)] = name
                        walk(v)
        walk(data)
    except Exception as e:
        print("genre map failed:", e, file=__import__("sys").stderr)
    _GENRE_MAP = m
    return m

def canon_cat(m, r):
    # 统一用语言无关的 category_id 标准化（与 raw.html 口径一致，避免 Games 被本地化拆散）
    cat = feed.canon_category(r)
    if cat and cat != "—":
        return cat
    g = m.get("genres") or []
    return g[0] if g else (r.get("category") or "—")

def signal_tag(r, m, is_paid):
    d = r["_days"]
    tags = []
    if d is not None and d <= 14 and r["rank"] <= 50:
        tags.append(("🔥 强首发爬榜", "🔥 Strong debut climb"))
    elif d is not None and d <= 45:
        tags.append(("🆕 新晋", "🆕 New entry"))
    else:
        tags.append(("📈 长尾在榜", "📈 Long-tail"))
    price = m.get("price")
    if is_paid and price is not None and price >= 19.99:
        tags.append(("高定价移植", "Premium port"))
    rc = m.get("ratingCount") or 0
    if rc >= 1000:
        tags.append(("口碑稳固", "Solid reputation"))
    return tags

def bi(zh, en):
    return f'<span class="zh">{zh}</span><span class="en">{en}</span>'

def bi_block(zh, en):
    return f'<div class="zh">{zh}</div><div class="en">{en}</div>'

# ----------------- 段构建 -----------------
def build_segment(key, snaps, meta, seg_new, ref_date=None):
    country, type_ = key
    latest = snaps[-1]
    is_paid = (type_ == "paid")
    charts = latest["charts"]
    new_week = seg_new.get(key, {}).get("week", set())
    ref = ref_dt_of(ref_date)          # 回填时为该日 23:59:59Z；None 时为当前时刻
    recent = []
    for r in charts:
        rd = r.get("releaseDate", "")
        dd = days_ago(rd, ref)
        r["_days"] = dd
        aid = str(r.get("app_id"))
        is_new = aid in new_week
        # 「最全数据」口径：180 天内上架 或 跟踪窗口内新进榜（真实新进榜，非扩增误判）
        if (dd is not None and dd <= 180) or is_new:
            recent.append(r)
    recent.sort(key=lambda x: x["rank"])
    apps = []
    for r in recent:
        aid = str(r["app_id"])
        m = meta.get(aid, {})
        note, note_en = note_for(aid, m)
        cat = canon_cat(m, r)
        apps.append({
            "rank": r["rank"], "name": r["name"], "app_id": r["app_id"],
            "developer": r["developer"], "category": cat,
            "releaseDate": (r.get("releaseDate", "") or "")[:10], "_days": r["_days"],
            "price": m.get("price"), "rating": m.get("averageUserRating"),
            "ratingCount": m.get("ratingCount"), "genres": m.get("genres") or [cat],
            "version": m.get("version"), "contentRating": m.get("trackContentRating"),
            "note": note, "note_en": note_en, "tags": signal_tag(r, m, is_paid),
            "url": m.get("trackViewUrl"), "is_game": (cat == "Games"),
            "is_watch": bool(m.get("isWatch")),
        })
    # 段内每个新晋 App 的 url 一律替换为该段国家市场的七麦详情链接（与聚合层口径一致）
    seg_country = latest.get("country") or "us"
    for a in apps:
        a["url"] = feed.qimai_url(a["app_id"], seg_country)
    # 段内「支持手表」的款数（基于 m.isWatch；同时兜底读 watch_support 缓存）
    # 注意：用全量 charts 算 watch_n，与段卡片 count(总在榜数)同口径，%才有意义
    wc = watch_support.load_cache()
    watch_n = 0
    for r in charts:
        aid = str(r.get("app_id"))
        if not aid:
            continue
        m_one = meta.get(aid) or {}
        if m_one.get("isWatch") or watch_support.is_watch(wc, aid):
            watch_n += 1
    return {"country": country, "type": type_, "ts": latest.get("ts"),
            "count": len(charts), "apps": apps,
            "top_cat": Counter(a["category"] for a in apps).most_common(1)[0][0] if apps else "—",
            "top3": sorted(apps, key=lambda a: a["rank"])[:3],
            "watch_n": watch_n}

# ----------------- 聚合（appID 中心） -----------------
def slim_segments(target_date=None):
    """按段只保留「首 / 次末 / 末」三份快照的轻量版 load_segments。

    与 load_segments 的区别：不在内存里堆「该日之前的全部历史快照」（一个段最多
    67 份），而是逐文件流式扫描、每个 (country, type) 只留 3 份。

    🔴 为什么是 3 份而不是 1 份（这一点很关键）：
    全仓库只有三个地方读这个结构，都是按下标取：
        build_segment()   → snaps[-1]            最后一份
        compute_seg_new() → lst[-1] / lst[-2] / lst[0]
        build()           → groups[key][-1]
    如果只留 1 份，列表长度恒为 1，compute_seg_new 会走 `len(lst) < 2` 分支，
    **静默返回空的 today/week 集合** —— 「本周新晋」整块消失且不报错。
    保留「首/次末/末」后，三个下标在所有快照数量下都与 load_segments 完全等价
    （1 份 → [x]；2 份 → [a,b]；≥3 份 → [首,次末,末]）。

    为什么要它（2026-11-02 实测）：collect_ids() 只需要「该日最后一份榜单的
    app_id」，但原来走 load_segments() 会把 2000+ 份快照全部 json.load 进内存。
    求 67 天并集时旧实现 312MB RSS / 2 分半还只跑到第 30 天；改成流式后
    单遍 4.9s / 39MB。
    """
    cutoff = (target_date + "T23:59:59") if target_date else None
    name_cut = target_date.replace("-", "") if target_date else None
    # k -> [首, 次末, 末]，按 ts 维护
    buckets = {}
    for f in os.listdir(DATA):
        if not (f.startswith("snapshot_") and f.endswith(".json") and f.count("_") >= 3):
            continue
        if name_cut:
            fd = _snap_name_date(f)
            if fd and fd > name_cut:
                continue
        try:
            d = json.load(open(os.path.join(DATA, f), encoding="utf-8"))
        except Exception:
            continue
        if "charts" not in d or not d.get("country") or not d.get("type"):
            continue
        ts = d.get("ts") or ""
        if cutoff and ts > cutoff:
            continue
        k = (d["country"], d["type"])
        b = buckets.get(k)
        if b is None:
            buckets[k] = [d, None, d]         # 首 = 末 = d，还没有次末
            continue
        first, prev, last = b
        ts_last = last.get("ts") or ""
        if ts > ts_last:
            b[1] = last                       # 旧的末降级为次末
            b[2] = d                          # 新的末
        elif ts != ts_last and (prev is None or ts > (prev.get("ts") or "")):
            # 乱序到达的「中间那份」：只可能顶替次末，不能碰末
            # （os.listdir 不保证按 ts 顺序，早期版本漏了这一步，
            #   会让 [-2] 停在错误的那一份上 → compute_seg_new 的 today 集合错位）
            b[1] = d
        if ts < (first.get("ts") or ""):
            b[0] = d                          # 新的首
    out = {}
    for k, (first, prev, last) in buckets.items():
        seq = []
        for s in (first, prev, last):          # 同一份快照可能同时占多个位置
            if s is None:
                continue
            if any(s is x for x in seq):
                continue
            seq.append(s)
        out[k] = seq
    return out


def collect_ids(target_date=None, with_countries=False):
    """全量 appID 集合（free+paid 并集），用于一次性预热 lookup 缓存，供 free/paid 两份报告共享。

    target_date 给定时按该日快照取集合（历史回填用同一路径）。

    2026-11-02：改走 slim_segments（流式，每段只留首/次末/末三份），不再把该日
    之前的历史快照全量读进内存。返回值与旧实现完全一致（已验证 3 个日期逐段等价）。

    with_countries=True 时额外返回 {id: [该 id 出现过的国家]}，
    供 raw_lookup 按真实市场抓取（区域性 App 只在单一市场上架）。
    """
    groups = slim_segments(target_date)
    ids = set()
    id_cc = {}
    for key in SEG_ORDER:
        if key in groups:
            cc = key[0]
            for r in groups[key][-1]["charts"]:
                aid = r.get("app_id")
                if aid:
                    aid = str(aid)
                    ids.add(aid)
                    id_cc.setdefault(aid, [])
                    if cc not in id_cc[aid]:
                        id_cc[aid].append(cc)
    if with_countries:
        return ids, id_cc
    return ids


def collect_ids_range(dates, with_countries=False):
    """给定一批日期，返回它们所有快照里出现过的 app_id 集合（单遍扫描）。

    用途：`generate_analysis.py --all` 的回填预热。原来是对每个日期各调一次
    collect_ids()，每天都要重扫一遍全量文件 → 67 天 = 67 遍，O(N²)。

    这里只扫**一遍**，把范围内所有快照的 app_id 全部收进来。严格说这是
    「逐日并集」的**超集**（同一天的多份快照里，非最后一份独有的 id 也会被收进来）。
    对预热来说超集无害：多预热几个 id 只是缓存里多几条，不会产生错误结论；
    换来的是 2 分半 → 十余秒，且内存只有 id 集合本身。

    dates 为空时返回空集合。
    with_countries=True 时额外返回 {id: [国家]}，供 raw_lookup 按真实市场抓取。
    """
    want = set()
    for d in dates:
        want.add(str(d).replace("-", ""))
    if not want:
        return (set(), {}) if with_countries else set()
    ids = set()
    id_cc = {}
    for f in os.listdir(DATA):
        if not (f.startswith("snapshot_") and f.endswith(".json") and f.count("_") >= 3):
            continue
        fd = _snap_name_date(f)
        if not fd or fd not in want:
            continue
        try:
            d = json.load(open(os.path.join(DATA, f), encoding="utf-8"))
        except Exception:
            continue
        cc = d.get("country")
        for r in d.get("charts") or []:
            if r.get("app_id"):
                aid = str(r["app_id"])
                ids.add(aid)
                if cc:
                    lst = id_cc.setdefault(aid, [])
                    if cc not in lst:
                        lst.append(cc)
    if with_countries:
        return ids, id_cc
    return ids

def build(type_filter=None, meta=None, target_date=None, groups=None):
    """type_filter 为 'free'/'paid' 时只聚合该榜单；meta 为预热的 lookup 缓存（共享）。

    target_date 给定时按该日快照构建（历史回填），为 None 时用最新快照（当日流程）。

    🔴 2026-11-22（第二次整机停摆的根因修复）：
    1) 内部改走 slim_segments() 而非全量 load_segments() —— 全量版会把「目标日之前的
       全部历史快照」json.load 进内存（服务器实测 5441 份 ≈ 345MB 磁盘 → Python 解析后
       ~1.4GB），而物理内存只有 1963MB。slim_segments 只保留每段「首/次末/末」3 份，
       **内存占用与历史长度无关（恒定 ~53 段 × 3 份）**，且与全量版逐段下标完全等价
       （本地 591 份实测：[-1]/[-2]/[0] 全部一致，compute_seg_new 结果 0 差异）。
    2) 新增 groups 入参 —— 调用方（generate_analysis / generate_report）本来就要对
       free/paid/grossing 调三次 build()，旧代码每次都重新全量扫一遍磁盘+重建 groups，
       **乘数 3**。现在可传入共享的 groups，只扫一遍。
    """
    if groups is None:
        groups = slim_segments(target_date)
    seg_new = compute_seg_new(groups)
    seg_keys = [k for k in SEG_ORDER if k in groups and (type_filter is None or k[1] == type_filter)]
    if meta is None:
        all_ids = set()
        id_cc = {}
        for key in seg_keys:
            cc = key[0]
            for r in groups[key][-1]["charts"]:
                aid = r.get("app_id")
                if aid:
                    aid = str(aid)
                    all_ids.add(aid)
                    id_cc.setdefault(aid, [])
                    if cc not in id_cc[aid]:
                        id_cc[aid].append(cc)
        # 2026-11-02：传 id_cc，让补抓按真实市场走（区域性 App 只在单一市场上架）
        meta = load_meta(all_ids, id_cc)
    seg_objs = []
    for key in seg_keys:
        seg = build_segment(key, groups[key], meta, seg_new, ref_date=target_date)
        seg["_charts"] = groups[key][-1]["charts"]
        seg_objs.append(seg)

    agg = {}
    for s in seg_objs:
        c, t = s["country"], s["type"]
        for a in s["apps"]:
            aid = a["app_id"]
            e = agg.get(aid)
            if e is None:
                e = {"app_id": aid, "name": a["name"], "developer": a["developer"],
                     "price": a["price"], "rating": a["rating"], "ratingCount": a["ratingCount"],
                     "genres": a["genres"], "category": a["category"], "releaseDate": a["releaseDate"], "_days": a["_days"],
                     "note": a["note"], "note_en": a["note_en"], "url": a["url"], "is_game": a["is_game"], "tags": a["tags"],
                     "countries": set(), "charts": set(), "ranks": {}, "best_rank": 999}
                agg[aid] = e
            e["countries"].add(c); e["charts"].add(t)
            e["ranks"][f"{c}_{t}"] = a["rank"]
            e["best_rank"] = min(e["best_rank"], a["rank"])

    # 统一替换为七麦数据链接（PC 端可正常打开，替代 Apple trackViewUrl）
    for aid, e in agg.items():
        e["url"] = feed.qimai_url(aid, feed.pick_country(e["countries"]))

    apps = list(agg.values())
    games = [a for a in apps if a["is_game"]]
    non = [a for a in apps if not a["is_game"]]
    # 最强信号 = 该段新晋排名最高的 App；为表格列加超链接预备 (url, name)
    seg_summary = [(s["country"], s["type"], s["count"], len(s["apps"]), s["top_cat"],
                   (s["top3"][0].get("url") or "#", s["top3"][0].get("name") or "—"),
                   s.get("watch_n", 0)) if s["top3"] else (s["country"], s["type"], s["count"], len(s["apps"]), s["top_cat"], ("#", "—"), s.get("watch_n", 0)) for s in seg_objs]
    gstats = {
        "seg_count": len(seg_objs), "total": len(apps),
        "games": len(games), "non": len(non),
        "ts_max": max([s["ts"] for s in seg_objs if s["ts"]] or [""]),
    }
    games.sort(key=lambda a: a["best_rank"])
    non.sort(key=lambda a: a["best_rank"])
    return gstats, apps, games, non, seg_summary

# ----------------- 渲染 -----------------
CSS = """
* { box-sizing: border-box; }
body { font-family: -apple-system,"PingFang SC","Microsoft YaHei",sans-serif; margin:0; background:#f5f6f8; color:#1f2329; line-height:1.65; }
body.lang-en .zh { display:none; }
body:not(.lang-en) .en { display:none; }
.wrap { max-width:1040px; margin:0 auto; padding:26px 18px 70px; }
h1 { font-size:22px; margin:0; }
.sub { color:#8a8f99; font-size:12px; margin:4px 0 16px; }
.toggle { float:right; background:#3b5bdb; color:#fff; border:0; border-radius:8px; padding:6px 14px; cursor:pointer; font-size:13px; }
.summary { background:linear-gradient(135deg,#364fbd,#5673e0); color:#fff; border-radius:14px; padding:20px 22px; margin-bottom:18px; }
.summary h2 { margin:0 0 10px; font-size:16px; color:#fff; }
.summary ul { margin:0; padding-left:18px; font-size:14px; }
.summary li { margin:5px 0; } .summary>p b, .summary ul b, .summary h2 b { color:#ffe066; }
/* 蓝底区内的数据表改成白底卡片：深色字，避免蓝底白字 + 淡紫标签看不清 */
.segtbl { width:100%; border-collapse:separate; border-spacing:0; font-size:13px; margin-top:12px; background:#fff; border-radius:9px; overflow:hidden; }
.segtbl th, .segtbl td { text-align:left; padding:8px 10px; border-bottom:1px solid #edf0f4; color:#1f2329; }
.segtbl tr:last-child th, .segtbl tr:last-child td { border-bottom:0; }
.segtbl th { color:#364fbd; font-weight:700; background:#f4f6fd; }
.segtbl b { color:#364fbd; }
.segtbl a { color:#1f2329 !important; }
.sec { background:#fff; border-radius:12px; padding:16px 18px; margin:14px 0; box-shadow:0 1px 3px rgba(0,0,0,.05); }
.sec h3 { margin:0 0 10px; font-size:17px; display:flex; align-items:center; gap:8px; }
.sec .concl { font-size:13px; color:#343a40; background:#f8f9fb; border-radius:8px; padding:10px 12px; margin:8px 0; }
.kpi { display:flex; gap:12px; flex-wrap:wrap; }
.kpi>div { flex:1; min-width:130px; background:#eef2ff; border-radius:10px; padding:10px 12px; }
.kpi b { font-size:18px; color:#3b5bdb; display:block; } .kpi span { font-size:11px; color:#5b6b8a; }
.cards { display:grid; grid-template-columns:repeat(auto-fill,minmax(300px,1fr)); gap:12px; margin-top:10px; }
.card { background:#fff; border:1px solid #eef0f3; border-radius:10px; padding:12px 14px; border-top:3px solid #5c7cfa; display:flex; flex-direction:column; min-height:250px; }
.card h4 { margin:0 0 2px; font-size:14px; }
.card .dev { font-size:11px; color:#8a8f99; margin-bottom:6px; }
.tags { margin:6px 0; }
.tag { font-size:10px; padding:2px 6px; border-radius:5px; background:#fff0f6; color:#c2255c; margin-right:4px; }
.tag.c { background:#e6fcf5; color:#0c8599; }
.tag.t { background:#eef2ff; color:#3b5bdb; }
.note { font-size:12px; color:#343a40; background:#f8f9fb; border-radius:7px; padding:7px 9px; margin-top:6px; flex:1 1 auto; display:-webkit-box; -webkit-box-orient:vertical; -webkit-line-clamp:6; overflow:hidden; }
.metrics { font-size:11px; color:#495057; margin:6px 0 0; display:flex; flex-wrap:wrap; gap:8px; }
.metrics span b { color:#1f2329; }
.note-box { background:#fff8e6; border-left:4px solid #ffd43b; padding:11px 15px; border-radius:8px; font-size:12px; color:#7a5b00; margin:16px 0; }
.foot { color:#8a8f99; font-size:11px; margin-top:24px; text-align:center; }
"""

def market_badges(a):
    """国家榜位徽章：统一按 '#排名 国旗国家' 显示，不写榜型（减少噪音）。
    同一国家上多个榜只出一条，取最好名次。
    付费/畅销产品的标识与价格由全站 app_hover.js 在 App 名后统一标注。
    """
    per_cc = {}  # cc -> {best: rank, types: set()}
    for k, rank in sorted(a["ranks"].items(), key=lambda x: x[1]):
        c, t = k.split("_", 1)
        e = per_cc.setdefault(c, {"best": rank, "types": set()})
        e["types"].add(t)
        if rank < e["best"]:
            e["best"] = rank
    out = []
    for c, e in sorted(per_cc.items(), key=lambda x: x[1]["best"]):
        flag = COUNTRY_FLAG.get(c, "")
        name = bi(COUNTRY_NAME.get(c, c.upper()), COUNTRY_EN.get(c, c.upper()))
        # 统一格式 "#排名 国旗国家"，不写榜型。付费/价格由 app_hover.js 在 App 名后标注。
        out.append(f'<span class="tag c">{flag} <b>#{e["best"]}</b> {name}</span>')
    return " ".join(out)

def cat_tag(a):
    return bi(CAT_ZH.get(a["category"], a["category"]), a["category"])

def card_html(a, sec=""):
    tags = "".join(f'<span class="tag">{bi(zh, en)}</span>' for zh, en in a["tags"])
    price = _price_text(a)
    rating = f'{a["rating"]:.2f}' if a["rating"] is not None else "—"
    genres = " / ".join(a["genres"][:3])
    note_en = a.get("note_en") or a["note"]
    # 批次K：App 名做 HTML 转义（"Langauge & Voice" 这类含 & 的名会破坏卡片块），
    # url 缺失时降级纯文本而不是 href="#" —— "可点但跳页顶"比不可点更糟。
    _nm = _html.escape(str(a.get("name") or ""), quote=True)
    _u = (a.get("url") or "").strip()
    _hd = (f'<a href="{_html.escape(_u, quote=True)}" target="_blank" '
           f'rel="nofollow noopener" style="color:#1f2329;text-decoration:none">{_nm}</a>'
           if _u and _u != "#" else _nm)
    # 🔴 11-22：data-gff-sec 供全站二级分类筛选器（genre_filter.js）判断
    #    「这个 App 属于游戏段还是非游戏段」—— 选一个细分类后，
    #    另一段的标题（🎮 游戏类 / 📱 非游戏 App 类）也要跟着隐藏，
    #    否则会出现「标题说 12 款，下面一张卡都没有」的割裂。
    _sec = f' data-gff-sec="{sec}"' if sec else ""
    return f"""<div class="card"{_sec}><h4>{_hd}</h4>
      <div class="dev">{a['developer']}</div>
      <div class="tags">{tags} <span class="tag t">{cat_tag(a)}</span></div>
      <div class="metrics"><span>{market_badges(a)}</span></div>
      <div class="metrics"><span>最佳排名 <b>#{a['best_rank']}</b></span><span>{price}</span><span>{rating}（{a['ratingCount'] or 0} 条 · <span title="评分数取自 iTunes lookup 的美国区数据，非该榜国家口径，仅供参考">美区参考</span>）</span><span>{a['releaseDate']}（{a['_days']}天前）</span><span>{genres}</span></div>
      <div class="note">{bi_block(a['note'], note_en)}</div></div>"""

def concl_text(tlabel_zh, g):
    """按榜单类型生成核心结论（免费榜 vs 付费榜口径不同）。"""
    pct = round(g["games"] / g["total"] * 100) if g["total"] else 0
    if tlabel_zh == "免费榜":
        zh = (f"共去重聚合 <b>{g['total']}</b> 款免费榜新晋 App（横跨 {g['seg_count']} 个市场免费榜段）。"
              f"其中 🎮 游戏 <b>{g['games']}</b> 款（{pct}%）、📱 非游戏 App <b>{g['non']}</b> 款。"
              f"免费榜 Top100 高度固化，新 App 突围难，多见于买断制游戏首发与本地化工具的零星上榜。")
        en = (f"After de-duplication, <b>{g['total']}</b> unique free-chart new apps across {g['seg_count']} market segments. "
              f"🎮 Games: <b>{g['games']}</b> ({pct}%); 📱 Non-game: <b>{g['non']}</b>. "
              f"The free Top100 is highly entrenched; breakouts are rare, mostly premium-game launches and sporadic local tools.")
    elif tlabel_zh == "付费榜":
        zh = (f"共去重聚合 <b>{g['total']}</b> 款付费榜新晋 App（横跨 {g['seg_count']} 个市场付费榜段）。"
              f"其中 🎮 游戏 <b>{g['games']}</b> 款（{pct}%）、📱 非游戏 App <b>{g['non']}</b> 款。"
              f"付费榜以买断制游戏（roguelike/解谜/模拟/主机移植）上升最活跃，是入场机会最集中的区间；非游戏付费信号稀少。")
        en = (f"After de-duplication, <b>{g['total']}</b> unique paid-chart new apps across {g['seg_count']} market segments. "
              f"🎮 Games: <b>{g['games']}</b> ({pct}%); 📱 Non-game: <b>{g['non']}</b>. "
              f"The paid chart is the most active breakout zone — premium games (roguelike / puzzle / simulation / console ports); non-game paid signals are sparse.")
    else:  # 畅销榜 Top Grossing
        zh = (f"共去重聚合 <b>{g['total']}</b> 款畅销榜 App（横跨 {g['seg_count']} 个市场畅销榜段）。"
              f"其中 🎮 游戏 <b>{g['games']}</b> 款（{pct}%）、📱 非游戏 App <b>{g['non']}</b> 款。"
              f"畅销榜反映真实营收与留存——游戏与少数头部应用长期霸榜，是变现最确定的区间；新晋非游戏若进入畅销榜，往往意味着强订阅/内购模型已被市场验证。")
        en = (f"After de-duplication, <b>{g['total']}</b> unique top-grossing apps across {g['seg_count']} market segments. "
              f"🎮 Games: <b>{g['games']}</b> ({pct}%); 📱 Non-game: <b>{g['non']}</b>. "
              f"The grossing chart reflects real revenue & retention — games and a few leaders dominate; the most monetization-certain zone. A non-game breaking in usually means a proven subscription/IAP model.")
    return zh, en


def body_html(g, apps, games, non, seg_summary, tlabel_zh, tlabel_en, target_date=None):
    """单个榜单类型的报告主体（不含外层 html/body，由 render_page 包裹成 Tab）。"""
    ts = g["ts_max"]
    try:
        ts_disp = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")).strftime("%Y-%m-%d %H:%M UTC")
    except Exception:
        ts_disp = ts
    rows = ""
    for c, t, cnt, nnew, top_cat, (top_url, top_name), wn in seg_summary:
        # 批次K：App 名转义（含 & 的名字会破坏整行表格）
        _tn = _html.escape(str(top_name or "—"), quote=True)
        top_html = (f'<a href="{_html.escape(str(top_url), quote=True)}" target="_blank" '
                    f'rel="nofollow noopener" style="color:#1f2329;text-decoration:none">{_tn}</a>'
                    if top_url and top_url != "#" else _tn)
        # 手表列：数字 + 段内占比；>15% 用紫色高亮（潜在手表生态成熟段），<5% 用浅灰（机会窗口段）
        if cnt and wn:
            wpct = round(wn * 100 / cnt)
        else:
            wpct = 0
        if wpct >= 15:
            watch_html = f'<span style="display:inline-block;background:#f3f0ff;color:#6741d9;font-weight:600;padding:2px 8px;border-radius:6px">⌚ {wn}/{cnt} ({wpct}%)</span>'
        elif wpct > 0:
            watch_html = f'<span style="color:#6741d9">⌚ {wn}/{cnt} ({wpct}%)</span>'
        else:
            watch_html = '<span style="color:#adb5bd">—</span>'
        rows += f"<tr><td>{COUNTRY_FLAG.get(c,'')} {bi(COUNTRY_NAME[c],COUNTRY_EN[c])}</td><td>{bi(CHART_ZH[t],CHART_EN[t])}</td><td>{cnt}</td><td><b>{nnew}</b></td><td>{bi(CAT_ZH.get(top_cat,top_cat),top_cat)}</td><td>{top_html}</td><td>{watch_html}</td></tr>"
    gpct = round(g["games"] / g["total"] * 100) if g["total"] else 0
    concl_zh, concl_en = concl_text(tlabel_zh, g)
    cls_zh = f"🎮 游戏类（{g['games']} 款）。📱 非游戏 App（{g['non']} 款）。"
    cls_en = f"🎮 Games ({g['games']}). 📱 Non-game Apps ({g['non']})."
    game_cards = "".join(card_html(a, "game") for a in games)
    non_cards = "".join(card_html(a, "nongame") for a in non)
    # ---- 市场表职责声明（消除与「每日研判」市场画像表的重合感）----
    # 本表 = 当日事实流水（在榜多少 / 新晋多少 / 谁最强）；
    # 每日研判的市场画像 = 二维评价（好不好进 / 容不容易起量）。同一批市场，两种问法。
    _an_href = f"analysis_{target_date}.html" if target_date else "analysis.html"
    mkt_note_zh = (
        "本表是<b>当日事实</b>：每个市场今天在榜多少、新晋多少、谁最强。"
        "想看「这个市场好不好进、容不容易起量」的二维评价 → "
        f'<a href="{_an_href}" target="_blank" style="color:#364fbd;font-weight:600">每日研判 · 市场画像</a>。')
    mkt_note_en = (
        "Facts for the day: how many on chart, how many new, who leads. "
        "For entry difficulty &amp; breakout density see "
        f'<a href="{_an_href}" target="_blank" style="color:#364fbd;font-weight:600">Daily Analysis</a>.')
    meth_zh = "方法说明：以「首发日期 + 当前排名 + 跟踪窗口内新进榜」识别机会 App（数据来自 Apple 公开 RSS，仅含排名，不含下载量/营收）。采用「最全数据」口径：180 天内上架 或 跟踪窗口内真实新进榜（日环比新进，非扩增国家误判）均纳入。同款 App 跨国家/榜单已按 appID 去重，国家/榜单/分类以标签呈现。分析师笔记基于对每款 App 官方描述、定价、评分与工作室背景的研究，结论仅供参考，不构成投资建议。"
    meth_en = "Method: opportunity apps identified by release date + current rank + genuine new-chart entries within the tracking window (Apple public RSS; rankings only). 'Full-data' scope: released within 180 days OR genuinely newly charted (day-over-day, excluding expansion-only markets). Same app across countries/charts de-duplicated by appID; country/chart/category shown as tags. Analyst notes from official descriptions, pricing, ratings and studio background. For reference only, not investment advice."
    sub_zh = f"数据时间 {ts_disp} · 仅{tlabel_zh} · 覆盖 {len(COUNTRY_NAME)} 国"
    sub_en = f"Data {ts_disp} · {tlabel_en} only · {len(COUNTRY_NAME)} countries"
    # ---- 时间口径卡片（11-20 用户反馈：全站更新频率标注混乱）----
    # 本页 = 每日 09:00 重算 × 当日快照（跨日差分判「新晋」）。
    # 与真机会周报（周更 × 30 天首现窗）、30 天资讯（日更 × 30 天滚动窗）区分开。
    time_axis = (
        '<div class="sec" style="border-left:4px solid #364fbd;background:#fbfcfe">'
        '<h3>🕒 本报告的时间口径</h3>'
        '<p style="font-size:12.5px;color:#495057;margin:0 0 8px;line-height:1.6">'
        '「多久发一次」和「统计多少天」是两件事，这里分开写清楚。</p>'
        '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:9px">'
        '<div style="background:#fff;border:1px solid #e6eaf0;border-radius:9px;padding:10px 12px">'
        '<div style="font-size:10.5px;font-weight:700;color:#364fbd;margin-bottom:3px">① 更新节奏</div>'
        '<div style="font-size:13px;font-weight:650;color:#1f2329">每日 09:00 自动重算</div>'
        '<div style="font-size:11.5px;color:#5b636e;margin-top:4px;line-height:1.55">'
        '每个榜段<b>每天重做一遍</b>，昨天和今天的卡片墙不同。</div></div>'
        '<div style="background:#fff;border:1px solid #e6eaf0;border-radius:9px;padding:10px 12px">'
        '<div style="font-size:10.5px;font-weight:700;color:#364fbd;margin-bottom:3px">② 统计窗口</div>'
        '<div style="font-size:13px;font-weight:650;color:#1f2329">当日快照 · 跨日差分判「新晋」</div>'
        '<div style="font-size:11.5px;color:#5b636e;margin-top:4px;line-height:1.55">'
        '卡片是<b>今天在榜</b>的 App；「新晋」= 上架≤180天 或 <b>今日 vs 昨日</b>真实新进榜。</div></div>'
        '<div style="background:#fff;border:1px solid #e6eaf0;border-radius:9px;padding:10px 12px">'
        '<div style="font-size:10.5px;font-weight:700;color:#364fbd;margin-bottom:3px">③ 榜位性质</div>'
        '<div style="font-size:13px;font-weight:650;color:#1f2329">数据日快照（非实时）</div>'
        '<div style="font-size:11.5px;color:#5b636e;margin-top:4px;line-height:1.55">'
        '所有 #数字 是<b>采集那一刻</b>的榜位，与你此刻看到的实时名次可能不同。</div></div>'
        '</div></div>'
    )

    return f"""
<div class="sub">{bi(sub_zh, sub_en)}</div>
{time_axis}
<div class="summary">
  <h2>📌 {bi(tlabel_zh + '核心结论', tlabel_en + ' Key Conclusions')}</h2>
  {bi_block(concl_zh, concl_en)}
  <p style="font-size:12px;color:#5b636e;margin:10px 0 0;line-height:1.6">{bi(mkt_note_zh, mkt_note_en)}</p>
  <table class="segtbl"><thead><tr><th>{bi('市场','Market')}</th><th>{bi('榜单','Chart')}</th><th>{bi('在榜','On chart')}</th><th>{bi('新晋','New')}</th><th>{bi('主导分类','Top cat')}</th><th>{bi('最强信号','Top signal')}</th><th>{bi('⌚ 手表','⌚ Watch')}</th></tr></thead>
  <tbody>{rows}</tbody></table>
</div>
<div class="sec">
  <h3>🎮 {bi('游戏 vs 📱 App 分类总览','Games vs Apps Overview')}</h3>
  <div class="kpi">
    <div><b>{g['games']}</b><span>{bi('游戏类','Games')}</span></div>
    <div><b>{g['non']}</b><span>{bi('非游戏 App','Non-game Apps')}</span></div>
    <div><b>{gpct}%</b><span>{bi('游戏占比','Games %')}</span></div>
  </div>
  <div class="concl">{bi_block(cls_zh, cls_en)}</div>
</div>
<div class="sec">
  <h3 data-gff-head="game">🎮 {bi('游戏类（按最佳排名）','Games (by best rank)')} <span class="tag t">{g['games']}</span></h3>
  <div class="cards">{game_cards}</div>
</div>
<div class="sec">
  <h3 data-gff-head="nongame">📱 {bi('非游戏 App 类（按最佳排名）','Non-game Apps (by best rank)')} <span class="tag t">{g['non']}</span></h3>
  <div class="cards">{non_cards}</div>
</div>
<div class="note-box">{bi_block(meth_zh, meth_en)}</div>
"""


def _available_report_dates():
    """磁盘上真实存在的数据页日期，降序。以 report_fragments_*.json 为准
    （壳页在但 fragments 缺失时打开是空白，不该出现在可选列表）。"""
    ds = set()
    try:
        for f in os.listdir(BASE):
            if not (f.startswith("report_fragments_") and f.endswith(".json")):
                continue
            d = f[len("report_fragments_"):-len(".json")]
            if len(d) == 10 and d[4] == "-" and d[7] == "-":
                ds.add(d)
    except Exception:
        return []
    return sorted(ds, reverse=True)


def report_date_nav_html(cur_date, dates=None):
    """数据页顶部日期导航（上一日 / 下一日 / 按月份分组下拉）。

    与 generate_analysis.date_nav_html 同构，只是链接前缀换成 report_。
    单独实现是为了避免循环导入（generate_analysis 会 import generate_report）。
    """
    dates = dates or _available_report_dates()
    if not dates:
        return ""
    cur = cur_date if cur_date in dates else dates[0]
    idx = dates.index(cur)
    newer = dates[idx - 1] if idx > 0 else None   # 降序：前一个是更新的一天
    older = dates[idx + 1] if idx + 1 < len(dates) else None

    def _btn(t, zh, en):
        if not t:
            return f'<span class="navbtn off"><span class="zh">{zh}</span><span class="en">{en}</span></span>'
        return f'<a class="navbtn" href="report_{t}.html"><span class="zh">{zh}</span><span class="en">{en}</span></a>'

    groups, order = {}, []
    for d in dates:
        m = d[:7]
        if m not in groups:
            groups[m] = []
            order.append(m)
        groups[m].append(d)
    opts = []
    for m in order:
        opts.append(f'<optgroup label="{m}">')
        for d in groups[m]:
            sel = " selected" if d == cur else ""
            tag = " · 最新" if d == dates[0] else ""
            opts.append(f'<option value="report_{d}.html"{sel}>{d}{tag}</option>')
        opts.append("</optgroup>")

    return f"""<div class="datenav" role="navigation" aria-label="按日期查看数据">
  {_btn(older, "← 更早", "← Older")}
  <select class="datesel" onchange="if(this.value)location.href=this.value" aria-label="选择日期">
    {''.join(opts)}
  </select>
  {_btn(newer, "更新 →", "Newer →")}
  <span class="datenav-meta"><span class="zh">当前：{cur}（共 {len(dates)} 天）</span><span class="en">Viewing {cur} ({len(dates)} days)</span></span>
</div>"""


def render_page(free, paid, grossing, frag_url, cur_date=None):
    """只渲染主框架 + tabs；3 个 fragment 通过 fetch 从外部 JSON 加载，避免大 inline JS 触发 CF 挑战。
    frag_url 为相对路径（如 'report_fragments_2026-08-27.json'）。
    """
    n = len(COUNTRY_NAME)
    sub_zh = f"覆盖 {n} 国 × 免费榜/付费榜/畅销榜 · 以 appID 去重 · 最全数据口径（新上架 / 新进榜）"
    sub_en = f"Coverage {n} countries × Free/Paid/Top Grossing · de-duplicated by appID · full-data scope (new releases / new entries)"
    NAV = report_date_nav_html(cur_date)
    html = f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>App Store 多市场榜单 · 结论日报</title>
<style>{CSS}
.tabs {{ display:inline-flex; gap:0; margin:6px 0 14px; border:1px solid #c5d0f5; border-radius:10px; overflow:hidden; }}
.tabs button {{ flex:0 0 auto; background:#fff; color:#3b5bdb; border:0; padding:9px 22px; font-size:14px; font-weight:700; cursor:pointer; }}
.tabs button.active {{ background:#3b5bdb; color:#fff; }}
.loading {{ padding:60px 0; text-align:center; color:#8a8f99; font-size:13px; }}
.datenav {{ display:flex; align-items:center; gap:10px; flex-wrap:wrap; margin:0 0 16px; padding:10px 14px; background:#f3f6ff; border:1px solid #dde4f7; border-radius:10px; }}
.datenav .navbtn {{ display:inline-flex; align-items:center; padding:6px 14px; background:#fff; color:#3b5bdb; border:1px solid #c5d0f5; border-radius:8px; font-size:13px; font-weight:600; text-decoration:none; white-space:nowrap; }}
.datenav .navbtn:hover {{ background:#3b5bdb; color:#fff; border-color:#3b5bdb; }}
.datenav .navbtn.off {{ color:#b6bcc9; background:#f7f8fa; border-color:#e6e9ef; cursor:not-allowed; }}
.datenav .datesel {{ padding:6px 10px; font-size:13px; font-weight:600; color:#1f2329; background:#fff; border:1px solid #c5d0f5; border-radius:8px; cursor:pointer; max-width:210px; }}
.datenav .datenav-meta {{ font-size:11.5px; color:#7b8494; margin-left:auto; }}
/*opening-a11y*/table{{border-collapse:collapse;width:100%;table-layout:fixed;font-size:13px}}td,th{{padding:6px 8px;text-align:left;word-break:break-word;overflow-wrap:anywhere}}a:focus-visible,button:focus-visible,[tabindex]:focus-visible{{outline:2px solid #3b5bdb;outline-offset:2px;border-radius:6px}}@media (prefers-reduced-motion: reduce){{*,*::before,*::after{{animation-duration:.01ms!important;transition-duration:.01ms!important}}}}</style></head><body><div class="wrap">
<button class="toggle" onclick="var b=document.body;var on=b.classList.toggle('lang-en');this.textContent=on?'简体中文':'English';">English</button>
<h1>App Store 多市场榜单 · 结论日报</h1>
<div class="sub">{bi(sub_zh, sub_en)}</div>
{NAV}
<div class="tabs" role="tablist" aria-label="榜单类型筛选">
  <button id="tab-free" class="active" onclick="setChart('free')">{bi('免费榜','Free')}</button>
  <button id="tab-paid" onclick="setChart('paid')">{bi('付费榜','Paid')}</button>
  <button id="tab-grossing" onclick="setChart('grossing')">{bi('畅销榜','Top Grossing')}</button>
</div>
<div id="gff-host"></div>
<div id="report-body"><div class="loading">{bi('数据加载中…','Loading…')}</div></div>
<div class="foot">多市场榜单结论日报 · 由 appstore-tracker 每日自动生成</div>

<div class="yanpub-icp" style="text-align:center;padding:12px 0 22px;font-size:12px;color:#8a8f99;line-height:1.6"><a href="https://beian.miit.gov.cn/" target="_blank" rel="noopener noreferrer" style="color:inherit;text-decoration:none">京ICP备2026057469号</a></div>
<script>
const FRAG_URL = {json.dumps(frag_url)};
let FRAG = null;
async function ensureFrag(){{
  if (FRAG) return FRAG;
  const r = await fetch(FRAG_URL, {{cache: 'no-store'}});
  if (!r.ok) throw new Error('HTTP ' + r.status);
  FRAG = await r.json();
  return FRAG;
}}
async function setChart(t){{
  try {{
    const f = await ensureFrag();
    document.getElementById('report-body').innerHTML = f[t];
  }} catch(e) {{
    document.getElementById('report-body').innerHTML =
      '<div class="loading">⚠ 加载失败：' + (e.message || e) + '。请<a href="' + FRAG_URL + '">点此查看原始数据</a></div>';
  }}
  document.getElementById('tab-free').classList.toggle('active', t==='free');
  document.getElementById('tab-paid').classList.toggle('active', t==='paid');
  document.getElementById('tab-grossing').classList.toggle('active', t==='grossing');
}}
setChart('free');
</script>
<!-- 🔴 11-22：全站二级分类筛选器（单一来源模块，各页共用） -->
<link rel="stylesheet" href="genre_filter.css?v={ASSET_VER}">
<script src="genre_filter.js?v={ASSET_VER}"></script>
<script src="app_hover.js?v={ASSET_VER}"></script>
</div></body></html>"""
    return html

def _ids_and_cc(target_date=None):
    """返回 (ids, id_countries) —— 供 load_meta 按真实市场补抓。"""
    return collect_ids(target_date, with_countries=True)


def main_report(target_date=None):
    """生成 target_date（默认今天）的数据日报。

    🔴 2026-11-02 新增：原来 `__main__` 里写死「今天」，没有 --date 参数，
    于是「某天流水线被强杀、产物缺失」时只能手写一次性脚本补。
    10-26 就正是这种情况（服务器 10-26 10:22 重启，report 生成到一半被杀）。
    现在与 generate_analysis.py 保持同一套约定：
      - target_date 走与当日完全相同的构建路径（load_segments 按该日截断）
      - 历史日期**只写归档文件，绝不覆盖常驻的 report.html**
        （后者指向「当天」的 fragments，被历史内容覆盖会让线上入口跳到旧日期）
    """
    target_date = target_date or datetime.date.today().strftime("%Y-%m-%d")
    is_today = (target_date == datetime.date.today().strftime("%Y-%m-%d"))
    meta = load_meta(*_ids_and_cc(target_date))
    # 🔴 2026-11-22：三榜共享同一份 groups（只扫一次盘），且走 slim_segments
    # —— 旧代码对 free/paid/grossing 各调一次 build()，每次都全量扫 5441 份快照。
    _groups = slim_segments(target_date)
    free = build("free", meta, target_date=target_date, groups=_groups)
    paid = build("paid", meta, target_date=target_date, groups=_groups)
    grossing = build("grossing", meta, target_date=target_date, groups=_groups)
    today = target_date
    # 1. 先写出当日 3 段 FRAG 为外部 JSON（fetch 加载）
    frag_path = os.path.join(BASE, "report_fragments_" + today + ".json")
    frag_data = {
        "free": body_html(*free[:4], free[4], "免费榜", "Free", target_date=target_date),
        "paid": body_html(*paid[:4], paid[4], "付费榜", "Paid", target_date=target_date),
        "grossing": body_html(*grossing[:4], grossing[4], "畅销榜", "Top Grossing", target_date=target_date),
    }
    open(frag_path, "w", encoding="utf-8").write(json.dumps(frag_data, ensure_ascii=False))
    # 2. 写常驻最新 HTML（指向当日 JSON）+ 当日归档
    frag_url = "report_fragments_" + today + ".json"
    html = render_page(free, paid, grossing, frag_url, cur_date=today)
    if is_today:
        open(REPORT, "w", encoding="utf-8").write(html)
    open(os.path.join(BASE, "report_" + today + ".html"), "w", encoding="utf-8").write(html)
    # 3. 概要 JSON（供 index 入口页）：三榜分别记录
    def _summ(gstats):
        return {"seg_count": gstats["seg_count"], "total": gstats["total"],
                "games": gstats["games"], "non_game": gstats["non"]}
    summary = {"date": today,
               "free": _summ(free[0]), "paid": _summ(paid[0]), "grossing": _summ(grossing[0])}
    open(os.path.join(BASE, "summary_" + today + ".json"), "w", encoding="utf-8").write(
        json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"report generated: {frag_path}  size: {os.path.getsize(frag_path)/1024:.1f} KB  "
          f"(常驻 report.html {'已更新' if is_today else '保持不变'})")
    for name, r in (("免费榜", free), ("付费榜", paid), ("畅销榜", grossing)):
        g = r[0]
        print(f"  [{name}] segments={g['seg_count']} apps={g['total']} games={g['games']} non_game={g['non']}")
    return frag_path


if __name__ == "__main__":
    import argparse
    # 🔴 2026-11-22：进程内内存护栏。装在**任何业务逻辑之前**——
    #    第二次整机停摆的教训是「外挂看门狗在整机僵死时可能不被调度」，
    #    只有让危险进程自己先死才靠得住。
    import mem_guard
    mem_guard.install(limit_mb=1200)
    ap = argparse.ArgumentParser(description="生成数据日报（支持历史补日）")
    ap.add_argument("--date", help="目标日期 YYYY-MM-DD；不给则跑今天")
    _a = ap.parse_args()
    main_report(_a.date)
