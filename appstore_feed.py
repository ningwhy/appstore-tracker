#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
App Store 公开榜单取数（项目内联版，去除对 WorkBuddy 插件的依赖）
========================================================================
调用 Apple 官方公开接口（无需 API Key）：
  - 榜单 RSS    : /{cc}/rss/{topfree|toppaid|topgrossing}applications/limit=N/json
  - 分类树      : /WebObjects/MZStoreServices.woa/ws/genres?cc=CC
  - App 详情    : /lookup?id=ID1,ID2&country=CC&lang=xx

纯标准库实现，供 collect.py（每日采集）与 server.py（实时看板）复用。
移植到任意装有 Python 3.8+ 的机器即可运行，无需安装第三方包。
"""
import json
import os
import re
import glob
import time
import datetime
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError

BASE = "https://itunes.apple.com"
UA = "Mozilla/5.0 (compatible; appstore-tracker/1.0)"
TIMEOUT = 20

# 榜单类型 -> RSS feed 名
FEED = {
    "free": "topfreeapplications",
    "paid": "toppaidapplications",
    "grossing": "topgrossingapplications",
}

# ----------------- 采集国家（全球人口 > 2000 万的全部国家，按人口降序） -----------------
# 口径（11-21 用户裁定）：不是「top20 子集」，而是**全球人口超 2000 万的每一个国家**。
#   原始 17 国漏掉了英国/法国/加拿大/韩国等一大片市场，海外选品判断因此系统性偏科。
#
# 每条取舍都经过 `probe_countries.py` 实测三榜 RSS 条目数（不是凭印象）：
#   ✅ 有真实数据（条目数 ≈ 100）→ 收录
#   ❌ HTTP 400：无 App Store 店面 → 排除
#        ir 伊朗 / kp 朝鲜 / sd 苏丹 / sy 叙利亚 / bi 布隆迪
#   ❌ HTTP 404：店面代码错 → 排除（哥伦比亚是 co 不是 col）
#   ❌ 条目 0：店面在但 RSS 榜单无数据 → 排除
#        bd 孟加拉国 / et 埃塞俄比亚 / gn 几内亚
#   实测工具见 probe_countries.py（⚠️ RSS 条目在 feed.entry，不是 feed.results）
#
# 每个元组：(storefront 代码, 中文名, 英文名, 旗帜 emoji)。顺序即人口降序。
COUNTRIES = [
    ("in", "印度",       "India",        "🇮🇳"),
    ("cn", "中国",       "China",        "🇨🇳"),
    ("us", "美国",       "United States", "🇺🇸"),
    ("id", "印度尼西亚", "Indonesia",    "🇮🇩"),
    ("pk", "巴基斯坦",   "Pakistan",     "🇵🇰"),
    ("ng", "尼日利亚",   "Nigeria",      "🇳🇬"),
    ("br", "巴西",       "Brazil",       "🇧🇷"),
    ("ru", "俄罗斯",     "Russia",       "🇷🇺"),
    ("mx", "墨西哥",     "Mexico",       "🇲🇽"),
    ("jp", "日本",       "Japan",        "🇯🇵"),
    ("ph", "菲律宾",     "Philippines",  "🇵🇭"),
    ("eg", "埃及",       "Egypt",        "🇪🇬"),
    ("cd", "刚果金",     "DR Congo",     "🇨🇩"),
    ("vn", "越南",       "Vietnam",      "🇻🇳"),
    ("tr", "土耳其",     "Turkey",       "🇹🇷"),
    ("de", "德国",       "Germany",      "🇩🇪"),
    ("th", "泰国",       "Thailand",     "🇹🇭"),
    ("tz", "坦桑尼亚",   "Tanzania",     "🇹🇿"),
    ("gb", "英国",       "United Kingdom", "🇬🇧"),
    ("fr", "法国",       "France",       "🇫🇷"),
    ("za", "南非",       "South Africa", "🇿🇦"),
    ("it", "意大利",     "Italy",        "🇮🇹"),
    ("ke", "肯尼亚",     "Kenya",        "🇰🇪"),
    ("mm", "缅甸",       "Myanmar",      "🇲🇲"),
    ("co", "哥伦比亚",   "Colombia",     "🇨🇴"),
    ("kr", "韩国",       "South Korea",  "🇰🇷"),
    ("es", "西班牙",     "Spain",        "🇪🇸"),
    ("dz", "阿尔及利亚", "Algeria",      "🇩🇿"),
    ("ar", "阿根廷",     "Argentina",    "🇦🇷"),
    ("af", "阿富汗",     "Afghanistan",  "🇦🇫"),
    ("ye", "也门",       "Yemen",        "🇾🇪"),
    ("ca", "加拿大",     "Canada",       "🇨🇦"),
    ("ma", "摩洛哥",     "Morocco",      "🇲🇦"),
    ("pe", "秘鲁",       "Peru",         "🇵🇪"),
    ("ua", "乌克兰",     "Ukraine",      "🇺🇦"),
    ("uz", "乌兹别克斯坦", "Uzbekistan", "🇺🇿"),
    ("iq", "伊拉克",     "Iraq",         "🇮🇶"),
    ("my", "马来西亚",   "Malaysia",     "🇲🇾"),
    ("gh", "加纳",       "Ghana",        "🇬🇭"),
    ("sa", "沙特阿拉伯", "Saudi Arabia", "🇸🇦"),
    ("np", "尼泊尔",     "Nepal",        "🇳🇵"),
    ("ve", "委内瑞拉",   "Venezuela",    "🇻🇪"),
    ("kz", "哈萨克斯坦", "Kazakhstan",  "🇰🇿"),
    ("lk", "斯里兰卡",   "Sri Lanka",    "🇱🇰"),
    ("td", "乍得",       "Chad",         "🇹🇩"),
    ("zm", "赞比亚",     "Zambia",       "🇿🇲"),
    ("mg", "马达加斯加", "Madagascar",   "🇲🇬"),
    ("ci", "科特迪瓦",   "Côte d'Ivoire", "🇨🇮"),
    ("cm", "喀麦隆",     "Cameroon",     "🇨🇲"),
    ("bw", "博茨瓦纳",   "Botswana",     "🇧🇼"),
    ("sn", "塞内加尔",   "Senegal",      "🇸🇳"),
    ("ug", "乌干达",     "Uganda",       "🇺🇬"),
    ("mz", "莫桑比克",   "Mozambique",   "🇲🇿"),
    ("ne", "尼日尔",     "Niger",        "🇳🇪"),
    ("ml", "马里",       "Mali",         "🇲🇱"),
    ("bf", "布基纳法索", "Burkina Faso", "🇧🇫"),
    ("mw", "马拉维",     "Malawi",       "🇲🇼"),
    ("zw", "津巴布韦",   "Zimbabwe",     "🇿🇼"),
    ("rw", "卢旺达",     "Rwanda",       "🇷🇼"),
    ("tw", "中国台湾",   "Taiwan",       "🇨🇳"),
    ("mn", "蒙古",       "Mongolia",     "🇲🇳"),
    ("pl", "波兰",       "Poland",       "🇵🇱"),
    ("au", "澳大利亚",   "Australia",    "🇦🇺"),
]
COUNTRY_NAME = {c[0]: c[1] for c in COUNTRIES}
COUNTRY_EN = {c[0]: c[2] for c in COUNTRIES}
COUNTRY_FLAG = {c[0]: c[3] for c in COUNTRIES}
TYPES = ["free", "paid", "grossing"]
TYPE_NAME = {"free": "免费榜", "paid": "付费榜", "grossing": "畅销榜"}
SEG_ORDER = [(c[0], t) for c in COUNTRIES for t in TYPES]

# ----------------- 七麦数据（qimai.cn）App 详情链接 -----------------
# Apple 的 itunes.apple.com trackViewUrl 在 PC 端常打不开；改用国内可正常访问
# 的七麦数据链接，按 appid + 店面代码查看 App 详情。
# 链接模式：https://www.qimai.cn/app/baseinfo/appid/{APPID}/country/{COUNTRY}
QIMAI_PRIMARY = ["us", "cn", "jp", "de", "br", "in"]  # 优先店面：取 app 实际出现市场的首个优先市场


def qimai_url(app_id, country):
    """返回七麦数据 App 详情链接（国内可访问，PC 端可正常打开）。"""
    return f"https://www.qimai.cn/app/baseinfo/appid/{app_id}/country/{country}"


def pick_country(countries):
    """从 app 实际出现的市场集合中，挑一个最适合做 qimai 详情链接的代表性店面。"""
    for c in QIMAI_PRIMARY:
        if c in countries:
            return c
    return sorted(countries)[0] if countries else "us"

# Apple 应用一级分类 id 落在 6000~6999
GENRE_MIN, GENRE_MAX = 6000, 7000

# ----------------- 分类标准化（消除各店面本地化分类名） -----------------
# 不同店面 RSS 返回的 category 是本地化文本：Games / ゲーム / 游戏 / Juegos /
# Игры / Jogos / Spiele 实际都是「游戏」。category_id 是语言无关的，统一按它映射
# 成英文标准名，raw / report / analysis 三处分类口径才能一致、 Games 不再被拆散。
CANON_GENRES = {
    6000: "Business", 6001: "Weather", 6002: "Utilities", 6003: "Travel",
    6004: "Sports", 6005: "Social Networking", 6006: "Reference",
    6007: "Productivity", 6008: "Photo & Video", 6009: "News",
    6010: "Navigation", 6011: "Music", 6012: "Lifestyle", 6013: "Health & Fitness",
    6014: "Games", 6015: "Finance", 6016: "Entertainment", 6017: "Education",
    6018: "Books", 6020: "Medical", 6021: "Magazines & Newspapers", 6022: "Catalogs",
    6023: "Food & Drink", 6024: "Shopping", 6025: "Stickers", 6026: "Developer Tools",
    6027: "Graphics & Design",
}


def canon_category(r):
    """用语言无关的 category_id 把各店面本地化分类名统一成英文标准名。

    r 为 parse_chart 产出的 dict（含 category / category_id）。优先用 category_id
    映射；缺失/未知时回退到快照里的原始（可能是本地化）分类标签。
    """
    cid = r.get("category_id")
    try:
        cid = int(cid)
    except (TypeError, ValueError):
        cid = None
    if cid is not None and cid in CANON_GENRES:
        return CANON_GENRES[cid]
    return r.get("category") or "—"


def http_get(url, retries=2, timeout=TIMEOUT):
    """GET 并解析 JSON，带简单重试；全部失败抛 RuntimeError。"""
    last = None
    for _ in range(retries + 1):
        try:
            req = Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except (URLError, HTTPError, ValueError) as e:
            last = e
            time.sleep(1.5)
    raise RuntimeError(f"fetch failed: {url} -> {last}")


def parse_chart(data):
    """把 Apple RSS feed 的 entry 列表解析为统一字段。"""
    out = []
    entries = (data.get("feed") or {}).get("entry") or []
    if isinstance(entries, dict):
        entries = [entries]
    for rank, e in enumerate(entries, 1):
        cat = e.get("category") or {}
        cat_attr = cat.get("attributes") or {}
        # im:releaseDate.label 才是 ISO 日期；attributes.label 是本地化文本，不可解析
        rd = (e.get("im:releaseDate") or {}).get("label", "")
        out.append({
            "rank": rank,
            "name": (e.get("im:name") or {}).get("label", ""),
            "app_id": (e.get("id") or {}).get("attributes", {}).get("im:id", ""),
            "developer": (e.get("im:artist") or {}).get("label", ""),
            "category": cat_attr.get("label", ""),
            "category_id": cat_attr.get("im:id", ""),
            "category_term": cat_attr.get("term", ""),
            "releaseDate": rd,
            "icon": (e.get("im:image") or [{}])[0].get("label", "") if e.get("im:image") else "",
            "url": (e.get("id") or {}).get("label", ""),
        })
    return out


def fetch_charts(country, type_, limit=100):
    """采集某国家某榜单 Top{limit}，返回 parse_chart 后的列表。

    重要：Apple RSS 的 topfreeapplications 默认**不包含游戏**（游戏有独立排名）。
    当 type_='free' 时，本函数会额外请求 genre=6014（Games）的免费榜并合并，
    使免费榜数据与付费/畅销榜一致（均含游戏+非游戏）。
    """
    feed = FEED[type_]
    url = f"{BASE}/{country}/rss/{feed}/limit={limit}/json"
    rows = parse_chart(http_get(url))

    # 免费榜补充游戏（Apple 把免费游戏从主 feed 中分离了）
    if type_ == "free":
        try:
            game_url = f"{BASE}/{country}/rss/{feed}/limit={limit}/genre=6014/json"
            game_rows = parse_chart(http_get(game_url))
            # 标记为「免费游戏」来源，排名保持游戏内原始排名（1~100）
            for r in game_rows:
                r["_free_game"] = True
            rows.extend(game_rows)
        except Exception as e:
            print(f"[WARN] 免费({country}) 游戏补抓失败: {e}", file=__import__("sys").stderr)

    return rows


def genre_map(country="us"):
    """返回 {genre_id(int): name} 的应用分类树（用于 lookup 元数据映射）。"""
    out = {}
    try:
        data = http_get(f"{BASE}/WebObjects/MZStoreServices.woa/ws/genres?cc={country}")
    except Exception:
        return out

    def walk(t):
        if isinstance(t, dict):
            for v in t.values():
                if isinstance(v, dict):
                    gid = v.get("id")
                    name = v.get("name")
                    if gid and name and str(gid).isdigit() and GENRE_MIN <= int(gid) < GENRE_MAX:
                        out[int(gid)] = name
                    walk(v)

    walk(data)
    return out


def lookup(ids, country="us", lang="en_us"):
    """批量 lookup 详情；ids 为 list[str]。返回 {app_id(str): meta}。"""
    out = {}
    if not ids:
        return out
    for i in range(0, len(ids), 100):
        chunk = ",".join(ids[i:i + 100])
        try:
            data = http_get(f"{BASE}/lookup?id={chunk}&country={country}&lang={lang}")
        except Exception:
            continue
        for x in data.get("results", []):
            out[str(x.get("trackId"))] = x
    return out


# ----------------- 历史快照扫描 / 新晋判定（供 raw / report / analysis 共用） -----------------
def iter_snapshots(data_dir):
    """扫描 data_dir 下所有 snapshot_*.json，返回：
       groups: {(country, type): [snapshot_dict, ...]}（按 ts 升序）
       flat  : [snapshot_dict, ...]（全部）
    """
    groups, flat = {}, []
    for f in sorted(glob.glob(os.path.join(data_dir, "snapshot_*.json"))):
        try:
            d = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        if "charts" not in d or not d.get("country") or not d.get("type"):
            continue
        key = (d["country"], d["type"])
        groups.setdefault(key, []).append(d)
        flat.append(d)
    for k in groups:
        groups[k].sort(key=lambda x: x.get("ts", ""))
    return groups, flat


# ----------------- 「每段最新一份」快路径（只解析需要的文件） -----------------
# 背景（2026-09-22 实测）：iter_snapshots() 会把 data/ 下**每一个** snapshot_*.json
# 都 json.load 并挂进 groups/flat 常驻内存。数据量涨到 2054 份 / 792MB 之后，单单
# build_apps() 一次调用的峰值 RSS 就达到 358MB，把 api_server 进程顶到 369MB。
# 而 build_apps 真正需要的只是「每个 (country, type) 段里最新的一份」≈ 51 份。
#
# 关键性质：采集端命名 snapshot_<cc>_<type>_<YYYYMMDD>_<HHMMSS>.json 里的时间是
# **采集机本地时间（UTC+8）**，快照内部的 ts 是 UTC —— 实测
#   snapshot_br_free_20260827_142308.json → ts = 2026-08-27T06:23:08Z（恒差 +8h）
# 因所有文件由同一台机器、同一套代码写出，偏移恒定 → **按文件名时间排序 ≡ 按 ts 排序**。
# 于是「最新一份」可以直接从文件名选出来，不必先解析全部。
_SNAP_NAME_RE = re.compile(
    r"^snapshot_(?:(?P<cc>[a-z]{2})_(?P<type>[a-z]+)_)?(?P<date>\d{8})_(?P<time>\d{6})\.json$"
)


def parse_snapshot_filename(path):
    """只解析文件名（不读内容），返回 ((country, type) | None, (date, time) | None)。

    - 头部没有国家/榜单段（历史遗留命名 snapshot_20260825_130537.json）时第一项为
      None，但时间键依然可解析 —— 这类文件无法按名归段，仍需按内容兜底。
    - 文件名不符合约定时返回 (None, None)。
    """
    m = _SNAP_NAME_RE.match(os.path.basename(path))
    if not m:
        return None, None
    cc, ty = m.group("cc"), m.group("type")
    return ((cc, ty) if (cc and ty) else None), (m.group("date"), m.group("time"))


def iter_snapshots_latest(data_dir, cutoff_ts=None):
    """快路径版「每段最新一份」：返回 {(country, type): snapshot_dict}。

    语义等价于 ``{k: v[-1] for k, v in iter_snapshots(data_dir)[0].items()}``
    （cutoff_ts 给定时等价于先按 ts 过滤再取最后一份），但**内存与 IO 从
    O(全部快照) 降到 O(段数)**：

      1) 只 glob 文件名并解析出 (段, 时间键) —— 完全不 json.load；
      2) 每段按时间键排序，从最新端逐个解析，取第一个 ts 满足条件的；
         不满足的立即丢弃，不累积。

    为什么还要「逐个解析」而不是只解析 1 份：文件名时间是本地时间、内部 ts 是
    UTC，跨零点时边界那一两份的先后需要用真实 ts 复核。实测每段只多解析个位数份。

    cutoff_ts: ISO 字符串（如 '2026-09-20T23:59:59'）。只取 ts <= cutoff_ts 的最新
               一份；None 表示不限（即每段全局最新）。
    """
    segs = {}  # {(cc, type): [((date, time), path, preloaded|None), ...]}
    # 必须 sorted()：调用方 build_apps 是按 snaps 的**插入顺序**聚合的，而
    # apps 最后只按 bestRank 做稳定排序，同分项的先后、以及同一 App 在多个段
    # 出现时「哪个段提供 name/category」都由这个顺序决定。旧实现扫的是
    # sorted(glob(...))，这里必须一致，否则输出会整体重排（实测指纹会变）。
    for p in sorted(glob.glob(os.path.join(data_dir, "snapshot_*.json"))):
        key, sk = parse_snapshot_filename(p)
        if key is not None:
            if sk is None:      # 理论上不会同时出现，防御
                continue
            segs.setdefault(key, []).append((sk, p, None))
            continue
        # 罕见：历史遗留命名 snapshot_<YYYYMMDD>_<HHMMSS>.json（无 cc/type 段，
        # 全库仅 1 份）。只能读内容拿段名；为了不改变上面的**键插入顺序**，
        # 这里也要在扫描到它的位置把 key 建出来。时间键给一个"最早"值，
        # 保证它只在该段没有任何规范命名文件时才会被当成「最新一份」。
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        if "charts" not in d or not d.get("country") or not d.get("type"):
            continue
        k2 = (d["country"], d["type"])
        segs.setdefault(k2, []).append((("00000000", "000000"), p, d))

    # 先用「文件名日期」剪枝：ts <= cutoff 的文件，其本地文件名日期必然
    # <= cutoff 日期 + 1（本地时间比 UTC 最多早一天）。不做这步会退化成
    # 从 2000+ 份里倒着逐个解析，白读上百个文件。
    latest_name_date = None
    if cutoff_ts:
        d = cutoff_ts[:10]
        if len(d) == 10 and d[4:5] == "-" and d[7:8] == "-":
            try:
                latest_name_date = (
                    datetime.date.fromisoformat(d) + datetime.timedelta(days=1)
                ).strftime("%Y%m%d")
            except Exception:
                latest_name_date = None

    snaps = {}
    for k, items in segs.items():
        items.sort(key=lambda x: x[0])
        for sk, p, pre in reversed(items):
            if latest_name_date is not None and sk[0] > latest_name_date:
                continue
            if pre is not None:
                d = pre
            else:
                try:
                    d = json.load(open(p, encoding="utf-8"))
                except Exception:
                    continue
                # 与 iter_snapshots 完全相同的有效性判据（保证两版结果一致）
                if "charts" not in d or not d.get("country") or not d.get("type"):
                    continue
            if cutoff_ts and d.get("ts", "") > cutoff_ts:
                continue
            snaps[k] = d
            break
    return snaps


def latest_snapshot_date(data_dir):
    """全局最新一份有效快照的日期 'YYYY-MM-DD'（等价 data_date_str(flat)）。

    按文件名时间从新到旧找第一份「有效」快照（与 iter_snapshots 的有效性判据一致），
    只解析这一份 —— 不需要把全部快照读进内存。
    """
    cands = []
    for p in glob.glob(os.path.join(data_dir, "snapshot_*.json")):
        _key, sk = parse_snapshot_filename(p)
        if sk is not None:
            cands.append((sk, p))
    if not cands:
        # 文件名全部不可解析（极端情况）：退回全量，保证行为不退化
        _groups, flat = iter_snapshots(data_dir)
        return data_date_str(flat)
    cands.sort(key=lambda x: x[0], reverse=True)
    for _sk, p in cands:
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        if "charts" not in d or not d.get("country") or not d.get("type"):
            continue
        return data_date_str([d])
    return ""


def first_charted_map(flat):
    """返回 {app_id(str): 最早出现的时间戳}（跨全部历史快照）。"""
    m = {}
    for d in flat:
        ts = d.get("ts", "")
        for r in d.get("charts", []):
            aid = str(r.get("app_id"))
            if aid and (aid not in m or ts < m[aid]):
                m[aid] = ts
    return m


def data_date_str(flat):
    """返回全部快照中最新时间戳对应的日期（YYYY-MM-DD），作为「数据当日」。"""
    ts = max((d.get("ts", "") for d in flat), default="")
    if not ts:
        return ""
    try:
        return datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")).strftime("%Y-%m-%d")
    except Exception:
        return ""


def days_between(d1, d2):
    """两个 'YYYY-MM-DD' 相差天数（d1 - d2）；任一为空返回 None。"""
    if not d1 or not d2:
        return None
    try:
        a = datetime.date.fromisoformat(d1)
        b = datetime.date.fromisoformat(d2)
        return (a - b).days
    except Exception:
        return None


def qualifies_full(release_date, first_ts, data_date, window=180):
    """「最全数据」判定：新出现在榜单（首次上榜落在数据当日 / 本周内）或 180 天内上架。
       返回 dict: {ok, release_days, first_date, new_today, new_week, recent_release}
    """
    release_days = None
    if release_date:
        try:
            rd = datetime.datetime.fromisoformat(release_date.replace("Z", "+00:00"))
            release_days = (datetime.datetime.now(datetime.timezone.utc) - rd).days
        except Exception:
            release_days = None
    first_date = first_ts[:10] if first_ts else None
    new_today = bool(first_date and data_date and first_date == data_date)
    gap = days_between(data_date, first_date)
    new_week = bool(gap is not None and 0 <= gap <= 6)
    recent_release = bool(release_days is not None and release_days <= window)
    ok = recent_release or new_today or new_week
    return {
        "ok": ok,
        "release_days": release_days,
        "first_date": first_date,
        "new_today": new_today,
        "new_week": new_week,
        "recent_release": recent_release,
    }


if __name__ == "__main__":
    # 简单自测：打印 us/free Top5
    rows = fetch_charts("us", "free", 5)
    print(json.dumps(rows, ensure_ascii=False, indent=2))
