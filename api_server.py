#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
App Store 多市场原始数据 API（面向智能体 / Agent 调用）
====================================================
把每日采集的 63 国 × 免费/付费/畅销榜原始数据，以**机器可读的 JSON**
形式对外提供标准化访问。其他智能体（研究 / 机会发现 / 监控）可基于本接口
拉取原始数据，而不必解析 HTML。

零第三方依赖（仅 Python 标准库）。

------------------------------------------------------------------
端点（ENDPOINTS）
------------------------------------------------------------------
  GET  /api/health            健康检查（无需鉴权）
  GET  /api/meta              数据集元信息（需鉴权）
  GET  /api/segments          可查段列表：国家×榜单 + 计数（需鉴权）
  GET  /api/raw               按条件检索原始 App（需鉴权）
  GET  /api/raw/<app_id>      获取单个 App 全量信息（需鉴权）
  POST /api/reload            重新从快照加载内存缓存（需管理员 Key）

------------------------------------------------------------------
访问控制（ACCESS CONTROL）
------------------------------------------------------------------
  所有数据端点需携带 Key，二选一：
    · Header:  Authorization: Bearer <KEY>
    · Query :  ?api_key=<KEY>
  Key 来源（按优先级）：
    1. 环境变量 APPSTORE_API_KEY（逗号分隔可多个）
    2. 文件 api_keys.txt（每行一个）
    3. 若都未设置，启动时自动生成随机 Key 并写入 api_keys.txt + 打印
  管理员 Key（仅用于 /api/reload）：
    环境变量 APPSTORE_ADMIN_KEY，或 api_keys.txt 中标记 #admin 的行。

  频率限制：每 IP 每分钟最多 120 次（超出返回 429）。

------------------------------------------------------------------
统一返回结构（ENVELOPE）
------------------------------------------------------------------
  成功：
    { "ok": true, "data": <object|array>, "meta": {...}, "error": null }
  失败：
    { "ok": false, "data": null, "meta": null,
      "error": { "code": "<ERROR_CODE>", "message": "...", "param": "..." } }
  错误码：
    400 INVALID_PARAM      参数非法（message 说明，param 指出字段）
    401 UNAUTHORIZED       缺少 Key
    403 FORBIDDEN          Key 无效
    404 NOT_FOUND          资源不存在（如 app_id / data_date）
    405 METHOD_NOT_ALLOWED 方法不允许
    429 RATE_LIMITED       频率超限
    500 INTERNAL           服务器内部错误

------------------------------------------------------------------
/api/raw 查询参数（QUERY PARAMETERS）
------------------------------------------------------------------
  chart           榜单类型     all | free | paid | grossing      默认 all
  game            游戏筛选     all | game | nongame             默认 all
  countries       国家代码     逗号分隔 ISO-2，如 us,jp,br       默认全部
                              （仅返回出现在这些国家之一的 App）
  category        分类过滤     字符串，子串匹配标准化分类名      默认不过滤
  max_release_days 上架天数上限 非负整数（留空=不限）            默认不限
                              （上架 = App Store 商店上架至今）
  max_chart_days 上榜天数上限 非负整数（留空=不限）              默认不限
                              （上榜 = 进入我方榜单至今）
  new_today       当日新上榜   1/true/yes → 仅连续在榜天数=1    默认关
                              （🔴 11-21 语义修正：旧实现是 releaseDays≤1，
                                那是「刚上架」不是「新上榜」，实测只得 2 个 App，
                                真正的今日新进榜有 3783 个 → 现按上榜轨迹判定）
  new_week        本周新上榜   1/true/yes → 仅连续在榜≤7天      默认关
  new_recent      新上架≤180天 1/true/yes → 仅 releaseDays≤180  默认关
                              （🔴 11-21 改名：这是上架维度，不是上榜维度）
  new_kind        新进榜粒度   all|first|market|seg|reentry    默认 all
                              （🔴 11-22 新增。「新进榜」不是一个维度，而是四个
                                粒度的并列事实，语义精确版：
                                  first   = 全球首次上榜（从未在任何国家任何榜出现过）
                                  market  = 新市场首登（首次进入某个国家；要求该国段
                                            今天之前采过，否则 98% 是「我们今天才
                                            开始看这个国家」的伪信号）
                                  seg     = 段级首登（首次进入某国某榜型）
                                  reentry = 回归榜（此前进过，今天掉榜后重新进榜，
                                            **不是**首次 —— 旧的 new_today 会把它
                                            混进「新上榜」）
                                四者互斥，一次只能选一个）
  min_rank        最佳排名下限 1..100                            默认 1
  max_rank        最佳排名上限 1..100                            默认 100
  search          关键词       App 名/开发者 子串（不区分大小写）默认不过滤
  sort            排序字段     bestRank | releaseDays | name    默认 bestRank
  order           排序方向     asc | desc                       默认 asc
  limit           返回条数     1..2000                          默认 200
  offset          偏移量       非负整数                          默认 0
  data_date       数据日期     YYYY-MM-DD 或 latest             默认 latest

  返回 data 为 App 对象数组，每个 App：
    {
      "id": "6801322823",
      "name": "App 名称",
      "developer": "开发者",
      "category": "Games",
      "url": "https://www.qimai.cn/app/baseinfo/appid/.../country/us",
      "releaseDate": "2024-01-15",
      "releaseDays": 952,                 // null=未知（**上架**天数：商店上架至今）
      "chartDays": 23,                    // null=未知（**上榜**天数：进入我方榜单至今）
      "streakDays": 5,                    // 当前连续在榜天数
      "chartFirst": "2026-10-30",         // 首次进入我方榜单的日期
      "chartEnteredToday": false,         // 连续在榜段起点=今天（**旧**口径，含回归）
      "chartEnteredWeek": false,          // 近 7 天内新进榜
      "chartFirstToday": false,           // 🔴 全球首次上榜（从未在任何国家任何榜出现过）
      "chartReentryToday": false,         // 🔴 回归榜（此前进过，今天掉榜后回来）
      "marketFirstToday": ["jp"],         // 🔴 新市场首登的国家列表
      "marketFirstCount": 1,
      "segFirstToday": ["jp/free"],       // 🔴 段级首登列表
      "segFirstCount": 1,
      "chartTruncated": false,            // true=上榜天数只是下界（数据起始日截断）
      "isGame": true,
      "isWatch": true,
      "charts": ["free","paid"],          // 出现过的榜单类型
      "countries": ["us","jp"],           // 出现过的国家
      "bestRank": 3,                      // 跨段最佳排名
      "newToday": false,                  // 上架维度：刚上架（releaseDays≤1）
      "newWeek": false,                   // 上架维度：本周上架（releaseDays≤7）
      "recentRelease": true,              // 上架维度：新上架≤180天
      "appear": [                         // 逐段出现明细
        {"c":"us","t":"free","rank":3},
        {"c":"jp","t":"paid","rank":12}
      ]
    }

------------------------------------------------------------------
运行
------------------------------------------------------------------
  python3 api_server.py [--host 0.0.0.0] [--port 8080] [--key YOURKEY]
  默认监听 127.0.0.1:8080。生产可 --host 0.0.0.0 --port 8080。
  首次无 Key 时自动写入 api_keys.txt 并打印，请妥善保管。
"""
import gc
import json
import os
import re
import sys
import time
import random
import string
import datetime
import threading
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

import appstore_feed as feed
import generate_raw as rawmod

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")
KEYS_FILE = os.path.join(BASE, "api_keys.txt")

# 采集矩阵里**当前生效**的店面集合（由 feed.COUNTRIES 动态派生，11-21 起 63 国）。历史快照可能残留已移出的代码
# （如 `gb`），凡是对外报「国家数」都应先与这个集合求交，别直接数原始记录。
_OFFICIAL_CCS = frozenset(c[0] for c in feed.COUNTRIES)

# ----------------------------- 配置 / 鉴权 -----------------------------
def _load_keys():
    keys = set()
    admin = set()
    env = os.environ.get("APPSTORE_API_KEY", "")
    for k in env.split(","):
        k = k.strip()
        if k:
            keys.add(k)
    if os.path.exists(KEYS_FILE):
        with open(KEYS_FILE, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.lower().startswith("admin:"):
                    admin.add(line.split(":", 1)[1].strip())
                else:
                    keys.add(line)
    if not keys:
        # 自动生成并落盘，保证重启后仍可用
        gen = "".join(random.choices(string.ascii_letters + string.digits, k=32))
        with open(KEYS_FILE, "w", encoding="utf-8") as f:
            f.write("# 自动生成的 API Key，可在此追加多行；admin: 前缀表示管理员\n")
            f.write(gen + "\n")
        keys.add(gen)
        print(f"[api] 未检测到 Key，已自动生成并写入 {KEYS_FILE}")
        print(f"[api] 默认 API Key = {gen}")
    admin_env = os.environ.get("APPSTORE_ADMIN_KEY", "").strip()
    if admin_env:
        admin.add(admin_env)
    return keys, admin


API_KEYS, ADMIN_KEYS = _load_keys()
KEYS_LOCK = threading.Lock()

# ----------------------------- 频率限制 -----------------------------
class RateLimiter:
    """每 IP 滑动窗口：WINDOW 秒内最多 MAX 次。"""
    WINDOW = 60
    MAX = 120

    def __init__(self):
        self.hits = {}  # ip -> [ts, ts, ...]
        self.lock = threading.Lock()

    def allow(self, ip):
        now = time.time()
        with self.lock:
            arr = self.hits.get(ip)
            if arr is None:
                arr = []
                self.hits[ip] = arr
            # 修剪窗口外
            arr[:] = [t for t in arr if now - t < self.WINDOW]
            if len(arr) >= self.MAX:
                return False
            arr.append(now)
            return True


RATE = RateLimiter()

# ----------------------------- 数据缓存 -----------------------------
CACHE_LOCK = threading.Lock()
CACHE = {}        # data_date(str|'latest') -> (apps_list, meta_dict, segments_list)
# 每个日期条目在内存里是**整份聚合结果**（约 3000 个 app dict，含 appear/countries/
# charts 嵌套列表，实测约 40MB）。原本不设上限，于是 /api/*?...&data_date=<历史日期>
# 每被翻看一天就多驻留 40MB 且永不释放 —— 这是进程 RSS 爬到 369MB 的成因之一。
# 现在按「最近使用」保留最近 CACHE_MAX 个日期；默认 4 够覆盖 diff(from,to)、
# 今日+回看日这类组合请求，可用环境变量 OPENING_CACHE_MAX 调整。
#
# 🔴🔴 11-29 调整：默认 4 → **1**。
#   实测：MemoryHigh=360M，而 API 进程 RSS 爬到 376MB → 被 memcg OOM killer 杀掉
#   → systemd 重启 → 冷启动 17 秒 → 10:15 的 emergence scan 撞 nginx 504 →
#   整条 emergence 链路失败（11-29 实际发生）。
#   4 × 40MB = 160MB 常驻 + 碎片 = 376MB。降到 1 → 约 160MB，给碎片和
#   单次构建峰值留出余量。
#   🔴 实测一个缓存条目 ≈ 160MB（build_apps 98MB + segments + meta + 碎片），
#      不是注释里说的 40MB —— 63 国 189 段的聚合结果比早期 17 国口径大得多。
#   🔴 CACHE_MAX=1 对 diff(from,to) 无影响：调用方已持有 from 的引用，
#      淘汰只是不再缓存它，值仍在调用方手里。
try:
    CACHE_MAX = max(1, int(os.environ.get("OPENING_CACHE_MAX", "1")))
except ValueError:
    CACHE_MAX = 1
AVAILABLE_DATES = None

# 🔴🔴 11-29：内存压力自适应 —— 加载新数据前先看系统可用内存，
#   紧张就先清 CACHE 再加载，**而不是硬扛到被 OOM killer 杀掉**。
#   背景：API 被 OOM kill 的代价极高 —— systemd 重启 + 冷启动 17 秒 +
#   所有在途请求失败（nginx 504）。宁可慢一点重新加载，也不要被杀。
#   🔴 这里刻意**不用 mem_guard 的自杀机制**：API 自杀 = 整服务不可用。
CACHE_PRESSURE_MB = int(os.environ.get("OPENING_CACHE_PRESSURE_MB", "180"))
CACHE_PRESSURE_RESERVE_MB = int(os.environ.get("OPENING_CACHE_RESERVE_MB", "420"))

# 🔴🔴 11-29：systemd 的 MemoryHigh（= 360M）才是真正的死线。
#   超过它 memcg 进入同步回收 → 线程钉在 D 状态（不可中断）→ API 假死。
#   MemoryMax（450M）是最终 OOM 线，但进程往往在到达之前就假死了。
#   🔴 这个值必须与 /etc/systemd/system/appstore-api.service.d/limits.conf 保持一致。
#   （11-29 事故：原 MemoryHigh=300M < 单次构建峰值 350MB → 必假死）
MEMORY_HIGH_MB = int(os.environ.get("OPENING_MEMORY_HIGH_MB", "360"))

# 🔴 11-29 21:50：单次构建的**净增**峰值余量（实测 build_history 68MB +
#    build_apps 净增 ~60MB ≈ 130MB）。之前用 190MB 估算过于保守 → 误拒。
BUILD_PEAK_RESERVE_MB = int(os.environ.get("OPENING_BUILD_PEAK_MB", "130"))

# 🔴🔴 11-29 单飞锁表：key → 该 key 的构建锁。
#   作用：同一 key 只允许一个线程在执行「构建」（build_apps + build_history，
#   约 100MB / 20 秒）。并发请求共用一个结果，而不是各建一份。
#   🔴 必须 per-key 而不是全局一把锁：不同 key（如 latest 与 latest|nochartstats）
#      本来就可以并行，全局锁会把所有请求串成一条线。
_BUILD_LOCKS = {}
_BUILD_LOCKS_GUARD = threading.Lock()

# 🔴🔴 11-29 全局构建信号量：**同一时刻只允许 1 个线程在构建数据**。
#   为什么 per-key 单飞还不够：scan/verify 会请求 10 个不同日期，
#   每个日期一个独立缓存 key → per-key 锁放行 10 个并发构建 →
#   每个 build_apps 约 100MB → 峰值 1GB >> MemoryMax 400M →
#   线程卡死在 mem_cgroup_handle_over_high（D 状态）→ API 整体假死。
#   实测 36 并发请求：全部 300 秒超时，2 线程 D 状态。
#   → 全局信号量把构建串行化：峰值 = 1 × 100MB（构建中）+ CACHE_MAX × 100MB。
#   代价：不同日期的首次请求要排队（每个约 20 秒）。
#   🔴 命中缓存的快路径不受此信号量影响（见 load_data 的快速检查）。
_BUILD_SEMAPHORE = threading.Semaphore(1)


def _mem_available_mb():
    """系统可用内存（MB）。读不到返回 None。"""
    try:
        with open("/proc/meminfo", encoding="utf-8") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) / 1024.0
    except Exception:
        pass
    return None


def _rss_mb():
    """本进程 RSS（MB）。读不到返回 None。"""
    try:
        with open("/proc/self/status", encoding="utf-8") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) / 1024.0
    except Exception:
        pass
    return None


def _trim_cache_if_pressured():
    """内存吃紧时清掉缓存，返回被清掉的条目数。

    🔴 判据（两个都满足才清）：
       ① 系统可用内存 < CACHE_PRESSURE_RESERVE_MB（默认 420MB）
       ② 本进程 RSS > CACHE_PRESSURE_MB（默认 180MB）
    只看①会在别的服务吃内存时误清；只看②会在本进程正常工作时误清。
    """
    avail = _mem_available_mb()
    rss = _rss_mb()
    if avail is None or rss is None:
        return 0
    if avail >= CACHE_PRESSURE_RESERVE_MB or rss <= CACHE_PRESSURE_MB:
        return 0
    with CACHE_LOCK:
        n = len(CACHE)
        if n <= 1:
            return 0   # 🔴 至少留一个（latest），否则每次请求都要全量重建
        CACHE.clear()
    print(f"[mem_guard] 内存吃紧（avail {avail:.0f}MB / RSS {rss:.0f}MB）→ "
          f"清空 CACHE（{n} 条）", flush=True)
    return n


def _memory_headroom_ok(need_mb=260):
    """构建前判断内存余量够不够。

    🔴 11-29 事故复盘（关键）：真正的杀手不是 MemoryMax=400M，而是
       **MemoryHigh=300M**。超过 MemoryHigh 后 memcg 进入「同步回收」模式 →
       所有内存分配都要等回收完成 → 线程被钉在 **D 状态**
       （wchan=mem_cgroup_handle_over_high，**不可中断**）→
       API 整体假死，连 /api/meta 都要 200 秒超时。
       实测：36 并发请求 → 1 个线程 D 状态 → 其余 35 个在等锁 → 全部超时。
       🔴 所以判据必须看 **本进程 RSS vs MemoryHigh**，而不是只看系统可用内存。

    返回 (ok, 说明)。
    """
    avail = _mem_available_mb()
    rss = _rss_mb()
    if avail is None or rss is None:
        return True, "读不到内存信息，放行"
    # 🔴 本进程 RSS 必须留在 MemoryHigh 之下，留出一次构建的峰值空间。
    #    🔴 11-29 21:50 修正：原来的估算 `rss + 190MB` **过于保守**，实测
    #       RSS 175MB（已含缓存的 apps）时被判 365MB > 360MB → 误拒 → /api/meta 500。
    #    真实峰值构成：build_history ≈ 68MB（实测）+ build_apps 净增 ≈ 60MB
    #    ≈ 130MB。留 130MB 余量即可。
    if rss + BUILD_PEAK_RESERVE_MB > MEMORY_HIGH_MB:
        return False, (f"本进程 RSS {rss:.0f}MB + 构建峰值余量 "
                       f"{BUILD_PEAK_RESERVE_MB}MB > MemoryHigh {MEMORY_HIGH_MB}MB")
    if avail < need_mb:
        return False, f"可用内存 {avail:.0f}MB < 构建所需 {need_mb}MB"
    return True, "ok"

# 🔴 P0-1（11-25 审查后补齐）：跨日 diff 的采集面护栏阈值。
# 线上实测扩容日 2026-11-20→11-21：segments 51→189、total_apps 3101→6513、
# new_count=3737；正常日 11-24→11-25：segments 189→189、total 6519→6694、
# new_count=1100。段数或总量骤变时，set diff 里的「新增」是补采伪信号，
# 不能作为新机会发现输入。
DIFF_SEGMENT_GROWTH_MAX = 1.20
DIFF_TOTAL_GROWTH_MAX = 1.50


def available_dates():
    """扫描快照文件名，返回可用数据日期集合（YYYY-MM-DD）。

    快照命名形如 snapshot_<country>_<type>_<YYYYMMDD>_<HHMMSS>.json
    （早期单格式为 snapshot_<YYYYMMDD>_<HHMMSS>.json），日期位置不固定，
    故用正则提取 8 位连续数字。
    """
    dates = set()
    pat = re.compile(r"(\d{8})")
    for fn in os.listdir(DATA):
        if fn.startswith("snapshot_") and fn.endswith(".json"):
            m = pat.search(fn)
            if m:
                d = m.group(1)
                dates.add(f"{d[0:4]}-{d[4:6]}-{d[6:8]}")
    return sorted(dates, reverse=True)


def _normalize(app):
    """把 generate_raw 产出的 set 字段转成 JSON 友好的 list。"""
    out = dict(app)
    out["charts"] = sorted(out.get("charts", []), key=lambda t: 0 if t == "free" else 1)
    out["countries"] = sorted(out.get("countries", []))
    out["appear"] = sorted(out.get("appear", []), key=lambda x: x.get("rank", 999))
    out["isWatch"] = bool(out.get("isWatch", False))
    return out


def _build_segments(apps):
    """从 apps.appear 聚合出 国家×榜单 段信息。"""
    from collections import Counter, defaultdict
    seg = defaultdict(lambda: {"count": 0, "cats": Counter()})
    for a in apps:
        for ap in a.get("appear", []):
            c, t = ap.get("c"), ap.get("t")
            key = f"{c}|{t}"
            seg[key]["count"] += 1
            seg[key]["cats"][a.get("category", "—")] += 1
    result = []
    for key, info in seg.items():
        c, t = key.split("|")
        top_cat = info["cats"].most_common(1)[0][0] if info["cats"] else "—"
        result.append({
            "country": c,
            "country_name": dict((x[0], x[1]) for x in feed.COUNTRIES).get(c, c),
            "chart": t,
            "app_count": info["count"],
            "top_category": top_cat,
        })
    result.sort(key=lambda x: (x["country"], x["chart"]))
    return result


def _build_categories(apps, *, min_total=3, min_watch_pct=None, max_watch_pct=None,
                       sort="watch_pct"):
    """分类 × watch 渗透率（agent 用 watch 维度做机会评估的核心数据）。

    返回每个分类的:
      - total: 总 App 数
      - watch_total: 支持手表的 App 数
      - watch_pct: 渗透率百分比
      - avg_rank: 该分类平均 bestRank（数字越小越热门）
      - new_recent: releaseDays ≤ 180 的款数（信号活跃度）
      - sample: 该分类支持手表的前 3 款 App（id+name+bestRank）
    按 sort 排序（默认 watch_pct 倒序——蓝海/成熟生态排前）。
    sort 可选：watch_pct（默认）/ total（按分类规模）/ new_recent_count（按近期活跃度）
    """
    from collections import defaultdict
    bucket = defaultdict(lambda: {"apps": [], "watch_apps": []})
    for a in apps:
        cat = a.get("category") or "—"
        bucket[cat]["apps"].append(a)
        if a.get("isWatch"):
            bucket[cat]["watch_apps"].append(a)
    out = []
    for cat, info in bucket.items():
        n_total = len(info["apps"])
        if n_total < min_total:
            continue
        n_watch = len(info["watch_apps"])
        pct = round(n_watch * 100 / n_total, 1)
        if min_watch_pct is not None and pct < min_watch_pct:
            continue
        if max_watch_pct is not None and pct > max_watch_pct:
            continue
        ranks = [a["bestRank"] for a in info["apps"] if a["bestRank"] < 999]
        avg_rank = round(sum(ranks) / len(ranks), 1) if ranks else None
        new_recent = sum(1 for a in info["apps"] if a.get("recentRelease"))
        sample = sorted(info["watch_apps"], key=lambda a: a["bestRank"])[:3]
        out.append({
            "category": cat,
            "total": n_total,
            "watch_total": n_watch,
            "watch_pct": pct,
            "avg_best_rank": avg_rank,
            "new_recent_count": new_recent,
            "sample_watch_apps": [
                {"id": a["id"], "name": a["name"], "bestRank": a["bestRank"]}
                for a in sample
            ],
        })
    keyfn = {
        "watch_pct": lambda x: -x["watch_pct"],
        "total": lambda x: -x["total"],
        "new_recent_count": lambda x: -x["new_recent_count"],
    }.get(sort)
    if keyfn is None:
        keyfn = lambda x: -x["watch_pct"]
    out.sort(key=keyfn)
    return out


def _build_countries(apps, *, min_total=5):
    """国家 × watch 渗透率（与 /api/categories 对称的地理维度）。

    每个国家：
      - total: 该国总在榜数（跨 free/paid/grossing 去重）
      - watch_total: 支持手表的 App 数
      - watch_pct: 渗透率
      - avg_best_rank: 该国在榜 App 的平均最佳排名
      - segment_count: 该国覆盖多少个榜单（1~3）
      - new_recent_count: releaseDays ≤ 180 的款数（信号活跃度）
      - top_categories: 该国出现频次 Top3 分类
    按 watch_pct 倒序——手表生态最成熟的国家排前。
    """
    from collections import Counter, defaultdict
    bucket = defaultdict(lambda: {"apps": [], "watch_apps": [], "charts": set(),
                                    "cats": Counter()})
    for a in apps:
        for ap in a.get("appear", []):
            c = ap.get("c")
            if not c or c not in _OFFICIAL_CCS:
                # 跳过已移出采集矩阵的历史残留店面（gb），否则 /api/countries
                # 会多出第 18 个国家，和 /api/meta 的 17 自相矛盾。
                continue
            bucket[c]["apps"].append(a)
            bucket[c]["charts"].add(ap.get("t"))
            bucket[c]["cats"][a.get("category", "—")] += 1
        if a.get("isWatch"):
            for ap in a.get("appear", []):
                c = ap.get("c")
                if c and c in _OFFICIAL_CCS:
                    bucket[c]["watch_apps"].append(a)
    # 去重（同一 App 在同一国多榜出现按 1 次计）
    country_apps = {}
    for c, info in bucket.items():
        seen = set()
        uniq = []
        for a in info["apps"]:
            aid = a["id"]
            if aid not in seen:
                seen.add(aid)
                uniq.append(a)
        country_apps[c] = uniq
    country_watch = {}
    for c, info in bucket.items():
        seen = set()
        uniq = []
        for a in info["watch_apps"]:
            aid = a["id"]
            if aid not in seen:
                seen.add(aid)
                uniq.append(a)
        country_watch[c] = uniq
    out = []
    cn_name = dict((x[0], x[1]) for x in feed.COUNTRIES)
    cn_flag = dict((x[0], x[2]) for x in feed.COUNTRIES)
    for c, info in bucket.items():
        uniq = country_apps[c]
        if len(uniq) < min_total:
            continue
        n_total = len(uniq)
        n_watch = len(country_watch[c])
        pct = round(n_watch * 100 / n_total, 1)
        ranks = [a["bestRank"] for a in uniq if a["bestRank"] < 999]
        avg_rank = round(sum(ranks) / len(ranks), 1) if ranks else None
        new_recent = sum(1 for a in uniq if a.get("recentRelease"))
        top_cats = [{"category": k, "count": v} for k, v in info["cats"].most_common(3)]
        out.append({
            "country": c,
            "country_name": cn_name.get(c, c),
            "flag": cn_flag.get(c, ""),
            "total": n_total,
            "watch_total": n_watch,
            "watch_pct": pct,
            "avg_best_rank": avg_rank,
            "segment_count": len(info["charts"]),
            "new_recent_count": new_recent,
            "top_categories": top_cats,
        })
    out.sort(key=lambda x: -x["watch_pct"])
    return out


def _build_diff(apps_from, apps_to, *, max_rank_change=999, limit=50):
    """跨日 diff：今日新增 / 今日掉榜 / 排名变化 / watch 新增。

    给 agent 一个跟踪趋势变化的能力：昨天 Top100 上的某 App 今天还在不在、
    排名是涨是跌、哪些新 App 携 watch 进入 Top100。
    """
    aid_to_from = {a["id"]: a for a in apps_from}
    aid_to_to = {a["id"]: a for a in apps_to}
    from_set = set(aid_to_from)
    to_set = set(aid_to_to)

    # 1. 新增：今日在榜，昨日不在
    new_apps = []
    for aid in sorted(to_set - from_set, key=lambda x: aid_to_to[x].get("bestRank", 999)):
        a = aid_to_to[aid]
        new_apps.append({
            "id": aid, "name": a["name"], "category": a["category"],
            "bestRank": a["bestRank"], "releaseDays": a.get("releaseDays"),
            "isWatch": a.get("isWatch", False),
            "charts": a.get("charts", []), "countries_count": len(a.get("countries", [])),
        })
    new_apps.sort(key=lambda x: x["bestRank"])
    new_apps = new_apps[:limit]

    # 2. 掉榜：昨日在榜，今日不在
    dropped_apps = []
    for aid in sorted(from_set - to_set, key=lambda x: aid_to_from[x].get("bestRank", 999)):
        a = aid_to_from[aid]
        dropped_apps.append({
            "id": aid, "name": a["name"], "category": a["category"],
            "bestRank_yesterday": a["bestRank"], "releaseDays": a.get("releaseDays"),
            "isWatch": a.get("isWatch", False),
        })
    dropped_apps = dropped_apps[:limit]

    # 3. 排名变化：两边都在，计算 rank 差（to_rank - from_rank，负=涨）
    rank_changes = []
    for aid in from_set & to_set:
        f, t = aid_to_from[aid], aid_to_to[aid]
        df = f["bestRank"]
        dt = t["bestRank"]
        if df == dt:
            continue
        delta = dt - df  # 负=上升（rank 数字变小）
        if abs(delta) > max_rank_change:
            continue
        rank_changes.append({
            "id": aid, "name": t["name"], "category": t["category"],
            "rank_yesterday": df, "rank_today": dt, "rank_delta": delta,
            "isWatch": t.get("isWatch", False),
            # 批次K：涨跌榜项原来没有 url，渲染层只能输出裸文本，读者点不进去。
            # 在数据源补齐，index / report / API 三处共用同一个链接。
            "url": t.get("url") or f.get("url"),
        })
    # 上升榜（rank_delta 负数）排前
    rank_changes.sort(key=lambda x: (x["rank_delta"], x["rank_today"]))
    # 分别截取 risers / fallers 各 limit 条再合并：
    # 若先 sort 再整体 [:limit]，top-N 会全是 risers，fallers 被截断丢失。
    _risers = [x for x in rank_changes if x["rank_delta"] < 0][:limit]
    _fallers = sorted([x for x in rank_changes if x["rank_delta"] > 0],
                      key=lambda x: (-x["rank_delta"], x["rank_today"]))[:limit]
    rank_changes = _risers + _fallers

    # 4. watch 新增：今日新增中支持手表的
    watch_new = [a for a in new_apps if a["isWatch"]]

    # 5. 大盘统计
    summary = {
        "from_total": len(apps_from),
        "to_total": len(apps_to),
        "new_count": len(to_set - from_set),
        "dropped_count": len(from_set - to_set),
        "rank_changed_count": len(rank_changes),
        "risers_count": len(_risers),
        "fallers_count": len(_fallers),
        "watch_new_count": len(watch_new),
        "watch_total_from": sum(1 for a in apps_from if a.get("isWatch")),
        "watch_total_to": sum(1 for a in apps_to if a.get("isWatch")),
    }
    return {
        "summary": summary,
        "new_apps": new_apps,
        "dropped_apps": dropped_apps,
        "rank_changes": rank_changes,
        "watch_new": watch_new,
    }


# ── #86：按 App 分桶的轻量逐日轨迹索引 ────────────────────────────────
# 🔴 唯一出处放这里，build_history_index.py 直接引用，禁止两边各写一份 256。
#    只落盘「六字段 × 单日」，API 侧只读一个桶；**不缓存全量 apps / 快照**
#    （五次整机停摆铁律）。索引缺失或漏跑时自动回源补扫，绝不返回残缺数据。
HISTORY_INDEX_DIR = os.path.join(DATA, "history_index")
HISTORY_INDEX_META = os.path.join(HISTORY_INDEX_DIR, "meta.json")
HISTORY_INDEX_BUCKETS = 256
HISTORY_INDEX_SCHEMA = 1
_HIST_META_CACHE = {"mtime": None, "data": {}}
_SKIP = object()          # 与「当天不在榜(None)」严格区分：原实现是 continue


def history_index_bucket(app_id):
    """返回该 App 的桶文件路径。与构建器共用同一分桶规则。"""
    try:
        n = int(app_id) % HISTORY_INDEX_BUCKETS
    except (TypeError, ValueError):
        n = sum(ord(c) for c in str(app_id)) % HISTORY_INDEX_BUCKETS
    return os.path.join(HISTORY_INDEX_DIR, "bucket_%03d.jsonl" % n)


def _history_index_meta():
    """读索引 meta，按 mtime 失效；文件不存在返回空 dict（走回源）。"""
    try:
        m = os.path.getmtime(HISTORY_INDEX_META)
    except OSError:
        return {}
    if _HIST_META_CACHE["mtime"] != m:
        try:
            with open(HISTORY_INDEX_META, encoding="utf-8") as f:
                d = json.load(f)
            _HIST_META_CACHE["data"] = d if isinstance(d, dict) else {}
        except Exception:
            _HIST_META_CACHE["data"] = {}
        _HIST_META_CACHE["mtime"] = m
    return _HIST_META_CACHE["data"]


def _records_from_snapshots(app_id, dates_asc):
    """原取数路径（等价性基线）：逐日 load_data + 线性找 App。"""
    out = {}
    for d in dates_asc:
        try:
            apps, _meta, _seg = load_data(d, with_chart_stats=False)
        except Exception:
            out[d] = _SKIP          # 原实现是 continue（该日不进 timeline）
            continue
        out[d] = next((a for a in apps if a["id"] == app_id), None)
    return out


def _records_from_index(app_id, dates_asc):
    """索引优先；未覆盖日期（通常是当天新增）回源补扫，只补缺失的那几天。"""
    meta = _history_index_meta()
    covered = set(meta.get("dates") or [])
    if not covered:
        return _records_from_snapshots(app_id, dates_asc)
    by_date = {}
    path = history_index_bucket(app_id)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if str(r.get("id")) == str(app_id):
                    by_date[r["d"]] = r      # 后者覆盖 → append 重跑也幂等
    out = {}
    missing = []
    for d in dates_asc:
        if d in covered:
            out[d] = by_date.get(d)         # None = 该日不在榜
        else:
            missing.append(d)
    if missing:
        # 🔴 只补未覆盖日期。索引漏跑 1 天 ≈ 0.8s，仍在秒级；不会静默丢数据。
        out.update(_records_from_snapshots(app_id, missing))
    return out


def _build_app_history_slow(app_id, dates_asc=None):
    """强制走原始快照路径 —— #86 逐 App 等价性验证的基线，不对外暴露。"""
    if dates_asc is None:
        dates_asc = sorted(available_dates())
    return _build_app_history(app_id, dates_asc=dates_asc,
                              _records=_records_from_snapshots(app_id, dates_asc))


def _build_app_history(app_id, dates_asc=None, _records=None):
    """单个 App 的多日排名轨迹（涨/跌趋势）。

    遍历所有可用日期，找出该 App 每天的 bestRank、逐段排名、覆盖国家数，
    并汇总：首次/末次在榜、峰值排名、当前排名、rank_delta（正=上升）、trend。

    🔴 2026-11-22 第五次停摆后加修：`load_data(d)` 原本走默认
    `with_chart_stats=True` → **每个日期都触发一次全量 build_history 扫描**
    （服务器 5630 份快照）→ 87 天累计 ≈ 61s → `/api/app/<id>/history`
    实测连续 3 次 60s 超时（curl code=000）。

    修法：改走 `with_chart_stats=False`。**等价性依据**：本函数只读
    name / category / isWatch / bestRank / appear / countries 六个字段，
    **全都不来自 build_history**（那是算 chartDays/streakDays 等「上榜维度」
    用的）→ 关闭它对输出没有任何影响。

    ⚠️ 缓存键：关闭时 key 加 `|nochartstats` 后缀，与开/关两种字段集隔离。

    🔴 2026-11-25 #86：取数改走 ``_records_from_index()`` —— 落盘的按 App
       分桶轻量轨迹（六字段 × 单日），只读一个桶（几百 KB）；索引未覆盖的
       尾部日期自动回源补扫。**组装逻辑一行未改**，且索引记录直接由同一份
       ``load_data(..., False)`` 的 apps 裁出 → 逐 App 等价。
       验证基线：``_build_app_history_slow()`` 强制走原快照路径逐字段比对。
    """
    if dates_asc is None:
        dates_asc = sorted(available_dates())
    # 🔴 #86：默认走落盘索引（只读一个桶）；`_records` 由等价性验证注入，
    #    强制走原快照路径。组装逻辑两种取数**完全共用**，杜绝两套实现漂移。
    records = _records if _records is not None else _records_from_index(app_id, dates_asc)
    timeline = []
    first_seen = last_seen = None
    peak_rank = None
    name = category = None
    watch = False
    countries_seen = set()
    for d in dates_asc:
        match = records.get(d, _SKIP)
        if match is _SKIP:
            continue                    # 原实现：load_data 异常 → 该日跳过
        if match is None:
            timeline.append({"date": d, "in_chart": False, "best_rank": None,
                             "charts": {}, "countries_count": 0})
            continue
        if name is None:
            name = match.get("name")
            category = match.get("category")
            watch = match.get("isWatch", False)
        rank = match.get("bestRank")
        rank_v = rank if (rank is not None and rank < 999) else None
        charts = {}
        for ap in match.get("appear", []):
            charts["%s_%s" % (ap.get("c"), ap.get("t"))] = ap.get("rank")
        timeline.append({
            "date": d,
            "in_chart": True,
            "best_rank": rank_v,
            "charts": charts,
            "countries_count": len(match.get("countries", [])),
        })
        countries_seen.update(match.get("countries", []))
        if first_seen is None:
            first_seen = d
        last_seen = d
        if rank_v is not None and (peak_rank is None or rank_v < peak_rank):
            peak_rank = rank_v
    if name is None:
        return None  # 该 AppID 在所有日期都不在榜
    in_chart = [t for t in timeline if t["in_chart"] and t["best_rank"]]
    current_rank = in_chart[-1]["best_rank"] if in_chart else None
    first_rank = in_chart[0]["best_rank"] if in_chart else None
    if current_rank is not None and first_rank is not None:
        delta = first_rank - current_rank  # 正=排名数字变小=上升
        if delta > 2:
            trend = "up"
        elif delta < -2:
            trend = "down"
        else:
            trend = "flat"
    else:
        delta = None
        trend = "unknown"
    return {
        "app": {"id": app_id, "name": name, "category": category, "isWatch": watch},
        "summary": {
            "first_seen": first_seen,
            "last_seen": last_seen,
            "days_observed": len(dates_asc),
            "days_in_chart": len(in_chart),
            "peak_rank": peak_rank,
            "first_rank": first_rank,
            "current_rank": current_rank,
            "rank_delta": delta,
            "trend": trend,
            "countries": sorted(countries_seen),
        },
        "timeline": timeline,
    }


def _build_similar(apps, target_id, limit=10):
    """基于 分类 + watch + 国家重合 + 排名接近度 推荐相似 App。

    评分：同分类 +5 / 双方都支持 watch +3 / 每重合一个国家 +1（封顶5）/
          排名接近度 +max(0, 5 - |Δrank|/20)
    """
    target = next((a for a in apps if a["id"] == target_id), None)
    if target is None:
        return None
    t_cat = target.get("category")
    t_watch = target.get("isWatch", False)
    t_countries = set(target.get("countries", []))
    t_rank = target.get("bestRank") or 999
    scored = []
    for a in apps:
        if a["id"] == target_id:
            continue
        score = 0.0
        reasons = []
        if a.get("category") == t_cat:
            score += 5
            reasons.append("same_category")
        if t_watch and a.get("isWatch", False):
            score += 3
            reasons.append("both_watch")
        overlap = t_countries & set(a.get("countries", []))
        if overlap:
            score += min(len(overlap), 5)
            reasons.append("shared_%d_countries" % len(overlap))
        r2 = a.get("bestRank") or 999
        prox = max(0.0, 5.0 - abs(t_rank - r2) / 20.0)
        if prox > 0:
            score += prox
            reasons.append("similar_rank")
        if score <= 0:
            continue
        scored.append({
            "id": a["id"], "name": a["name"], "category": a.get("category"),
            "isWatch": a.get("isWatch", False), "bestRank": r2,
            "countries_count": len(a.get("countries", [])),
            "releaseDays": a.get("releaseDays"),
            "score": round(score, 2), "reasons": reasons,
            "url": a.get("url"),
        })
    scored.sort(key=lambda x: -x["score"])
    return {
        "target": {"id": target_id, "name": target.get("name"),
                   "category": t_cat, "isWatch": t_watch, "bestRank": t_rank},
        "similar": scored[:limit],
    }


def _build_trends(window_days=7, to_date=None):
    """全网周度趋势摘要：窗口期内新进榜/掉榜/watch 变化/分类动能/涨跌榜。

    to_date：窗口的**结束日**。给 None 时用最新可用日期（原来的行为）。
    批次L 新增该参数的原因：报告页要能回看历史周，原来 `to_date = dates_asc[-1]`
    写死在函数里，外部无法算「上周」「上上周」。

    传入的 to_date 若当天无数据（或早于最早数据）不会报错：
    自动向前对齐到「≤ to_date 的最近一个可用日」，避免调用方还要自己判数据存不存在。
    """
    dates_asc = sorted(available_dates())
    if not dates_asc:
        return None
    if to_date:
        # 只看 <= to_date 的日期，实现历史周
        avail = [d for d in dates_asc if d <= str(to_date)]
        if not avail:
            return None
        dates_asc = avail
    to_date = dates_asc[-1]
    try:
        to_d = datetime.datetime.strptime(to_date, "%Y-%m-%d").date()
    except Exception:
        return None
    cutoff = (to_d - datetime.timedelta(days=window_days)).strftime("%Y-%m-%d")
    candidates = [d for d in dates_asc if d >= cutoff]
    from_date = candidates[0] if candidates else dates_asc[0]
    if from_date == to_date and len(dates_asc) > 1:
        from_date = dates_asc[0]

    # 保护：跳过"采集不全"的残缺日期做基准。
    # 采集器某段 SKIP 会导致当天快照只有几百款（正常应 3000+），
    # 用它做基准会让 new_apps 虚高到几千，趋势完全失真。
    MIN_SAMPLE = 2000
    skipped_incomplete = []
    for cand in [d for d in dates_asc if d <= to_date and d >= from_date]:
        try:
            _apps, _m, _s = load_data(cand)
        except Exception:
            continue
        if len(_apps) >= MIN_SAMPLE:
            from_date = cand
            break
        skipped_incomplete.append({"date": cand, "apps": len(_apps)})

    apps_from, _m1, _s1 = load_data(from_date)
    apps_to, _m2, _s2 = load_data(to_date)
    diff = _build_diff(apps_from, apps_to, limit=200)

    # 分类动能：新进榜数 + 其中 watch 数
    from collections import defaultdict
    cat_new = defaultdict(int)
    for a in diff["new_apps"]:
        cat_new[a["category"]] += 1
    cat_watch_new = defaultdict(int)
    for a in diff["watch_new"]:
        cat_watch_new[a["category"]] += 1
    category_momentum = []
    for cat, n in sorted(cat_new.items(), key=lambda x: -x[1])[:15]:
        category_momentum.append({
            "category": cat,
            "new_apps": n,
            "new_watch_apps": cat_watch_new.get(cat, 0),
        })

    # 涨跌榜（rank_changes 已含 risers + fallers 两类，按 delta 拆分）
    rc = diff["rank_changes"]
    risers = [x for x in rc if x["rank_delta"] < 0][:10]
    fallers = [x for x in rc if x["rank_delta"] > 0][:10]

    watch_from = sum(1 for a in apps_from if a.get("isWatch"))
    watch_to = sum(1 for a in apps_to if a.get("isWatch"))
    return {
        "window": {"from": from_date, "to": to_date, "days": window_days,
                   "dates_used": len([d for d in dates_asc if from_date <= d <= to_date]),
                   "skipped_incomplete_dates": skipped_incomplete},
        "summary": {
            "total_from": len(apps_from),
            "total_to": len(apps_to),
            "new_apps": diff["summary"]["new_count"],
            "dropped_apps": diff["summary"]["dropped_count"],
            "watch_apps_from": watch_from,
            "watch_apps_to": watch_to,
            "watch_delta": watch_to - watch_from,
            "penetration_from_pct": round(watch_from * 100 / len(apps_from), 1) if apps_from else 0,
            "penetration_to_pct": round(watch_to * 100 / len(apps_to), 1) if apps_to else 0,
            "new_watch_apps": diff["summary"]["watch_new_count"],
        },
        "category_momentum": category_momentum,
        "top_risers": risers,
        "top_fallers": fallers,
        "watch_new_apps": diff["watch_new"][:10],
    }


def _compute_rising_signals(today_date, lookback_date):
    """跨日对比 today vs lookback，构造 {(app_id, chart_type): bestRank 序列}。

    返回：
      today_map = {app_id: bestRank}
      lookback_map = {app_id: bestRank}    (不在榜则 None)
      first_seen   = {app_id}              (lookback 不在榜、today 在榜)
      rank_delta   = {app_id: rank_now - rank_then}  (正=排名数字变小=排名靠前)
                     rank_then=None 时不入此 dict
      baseline_ok  = bool                 ← **批次D 修复：基线是否真的可用**

    用 load_data 复用已有聚合 + 缓存，比逐 App 跑 _build_app_history 快一个数量级。

    🔴 为什么新增 baseline_ok（这是个会静默毁掉全部分数的缺陷）：

    旧实现 `except Exception: apps_lb = []`，然后
        `rank_then = lookback_map.get(aid)`  → 全部 None
        → 全部进 first_seen

    也就是说：**只要 lookback 那天的数据缺失，整张榜单的每一款 App
    都会被标成"首次上榜"，并因此白拿 +10 分和 15×0.5 的 rank_up 中性分。**
    这不是边缘情况——本地数据只有 2026-08-25 ~ 08-31 五天，
    而默认 lookback_days=7 会回溯到 8-18（不存在），实测 368/368 款
    全被判成"首次上榜"。整个"初期机会"算法在这个数据面上完全失效，
    而且失效方式是"看起来一切正常、只是排名微微偏高"，极难察觉。

    现在：基线缺失时 baseline_ok=False，first_seen 一律为空，
    rank_delta 也为空——没有基线就没有上升信号，不猜。
    调用方据此把"首次上榜"维度降级为不可用，而不是发高分。
    """
    apps_today, _, _ = load_data(today_date, with_chart_stats=False)
    today_map = {a["id"]: a["bestRank"] for a in apps_today}
    apps_lb = None
    load_err = None
    try:
        apps_lb, _, _ = load_data(lookback_date, with_chart_stats=False)
    except Exception as e:
        load_err = repr(e)
    baseline_ok = bool(apps_lb)
    if not baseline_ok:
        # 基线不可用 → 不产出任何"上升/首次"信号，而不是把它们当首次上榜
        return today_map, {}, set(), {}, False, load_err

    lookback_map = {a["id"]: a["bestRank"] for a in apps_lb}

    first_seen = set()
    rank_delta = {}
    for aid, rank_now in today_map.items():
        rank_then = lookback_map.get(aid)
        if rank_then is None:
            # lookback 那天不在榜 → today 是首次上榜候选
            first_seen.add(aid)
        else:
            # 都在榜 → 排名数字差：负=数值变小=上升
            rank_delta[aid] = rank_now - rank_then
    return today_map, lookback_map, first_seen, rank_delta, True, None


# 大市场集合（"已被发现"信号 —— 已在这些市场上榜的 App 通常不再是初期机会）
BIG_MARKETS = {"us", "cn", "jp", "gb", "de", "kr"}

# ── 批次H：真实回测反推出来的三个准入/分层常量 ──────────────────
# 这三个数不是拍脑袋定的，全部来自 33 天真实 outcome 回测（D+14, n=280）。

# 🔴 评分数据不作为筛选条件（11-21 用户裁定，废止批次H 的 RISING_REQUIRE_RATING）
#
#   历史：批次B 把 ratingCount=None 从 1.0（满分）改成 0.5（中性）；
#   批次H 又据「None 组存活 20% vs 非 None 组 75%，p=1.05e-06」直接排除。
#   用户裁定废止该门槛，理由是**评分数这个数据源本身就不可信**：
#     1. 取数口径错位 —— watch_support.LOOKUP_URL 写死 country=us，
#        拿到的永远是**美国区**评论数，却被套用到 63 个国家的榜单上；
#        美国区评论数 ≠ 该 App 在该国的评论数（差 1~2 个数量级）。
#     2. 数值异常 —— 服务器 lookup_cache 里 userRatingCount 最大值
#        达 49,082,925（4900 万条评论），明显不是真实评论数。
#     3. 覆盖不全 —— 11507 个 id 里 3428 个（30%）根本没有该字段。
#   在一个数据源不可信的前提下，用「有无评分」当准入门槛，等于用噪声筛真信号。
#
#   现在：**评分维度完全不参与筛选，也不参与打分**（不是改成中性分）。
#   保留 rating_score 函数与 signals.ratingCount 字段仅供展示/调试。
RISING_REQUIRE_RATING = False   # 保留常量名与默认值，仅作向后兼容；恒为 False

# RISING_ENTRY_SPLIT：把候选按入场名次切成"高位观察位"与"榜尾起量位"。
#   判据：rank_d0 对升段率 AUC=0.793（p<0.001，名次越大越易升段），
#         对存活率 AUC=0.354（名次越小越易存活）——方向相反。
#   分割点取 40 的实测对比（分层后每层内部仍按 score 排序）：
#       rank<=30：存活 88.2% 升段  5.5% | rank>30：存活 63.2% 升段 23.3%
#       rank<=40：存活 87.1% 升段  7.7% | rank>40：存活 58.1% 升段 24.8%
#       rank<=50：存活 83.6% 升段  7.9% | rank>50：存活 57.8% 升段 28.9%
#   取 40：两层的升段率差距拉到 3.2 倍，且高位层仍保留 11.1 条/天的样本量。
#
# 🔴 批次I 复核（33 天 D+14，n=140，已移除 first_seen 加分后）：
#   两层的**存活**与**假阳**差异变得高度显著，证明分层本身是真的：
#       存活   高位 95.7% vs 榜尾 65.7%   OR=11.65  p<0.0001
#       峰值升段 高位 28.6% vs 榜尾 50.0%  OR=0.40   p=0.0150
#       假阳   高位 37.1% vs 榜尾 55.7%   OR=0.47   p=0.0416
#   但**终点升段**（只看 D+H）两层无差异：17.1% vs 22.9%，OR=0.70，p=0.53。
#   解读：榜尾那批"冲过段位但没保住"的更多，所以只有峰值口径能看出差别。
#   这也说明前端文案必须写"峰值升段"而不是"升段"，否则会高估榜尾层。
RISING_ENTRY_SPLIT = 40

# RISING_PER_LAYER：每层最多取几条。
#   逐日 AUC 证明 score 有排序能力但只在头部生效，所以必须截断：
#       top3/天  存活 83.3%  升段 26.2%  假阳 35.7%
#       top5/天  存活 81.4%  升段 18.6%  假阳 40.0%
#       top10/天 存活 75.7%  升段 14.3%  假阳 45.0%
#       top20/天 存活 71.4%  升段 13.6%  假阳 50.7%
#   取 5：两层共 10 条/天，假阳 43.2%、升段率 19.4%，
#         且 14 天仍能抓到 27 条真升段（现状 top20 是 38 条，只少 11 条）。
RISING_PER_LAYER = 5

# RISING_FIRST_SEEN_WEIGHT：首次上榜的加分权重。
# 🔴 批次I：这是**已被真实数据证伪**的维度，33 天回测 n=280 的证据：
#       is_first_seen=True   n=242  存活 66.9%  终点升段 13.6%  假阳 53.3%
#       is_first_seen=False  n= 38  存活 100.0% 终点升段 13.2%  假阳 34.2%
#       存活  Fisher OR=0.00  p=1.18e-06      ← 方向完全相反
#       假阳  Fisher OR=2.20  p=3.58e-02
#   也就是说"今天第一次看见"不是加分项，而是**最强负向信号之一**：
#   候选池里 242/280（86%）都是 first_seen，而它们把仅有 38 条的
#   「真实排名改善」候选挤出了 top20 —— 被挤掉的那 38 条恰好 100% 存活。
#   旧实现给 +10，等于用最强坏信号给正分。
RISING_FIRST_SEEN_WEIGHT = 0

# RISING_FIRST_SEEN_RANK_NEUTRAL：first_seen 候选在「排名改善」维度拿多少。
# 它们的 rank_then 天然为 None（不在基线榜上），拿 0.5 中性 = 7.5 分，
# 而真实改善候选是 0.5~1.0 → 7.5~15 分。**中性分让"没有数据"和
# "刚好开始上升"同分**，等于白送 7.5 分。改为可配，用实验决定取值。
RISING_FIRST_SEEN_RANK_NEUTRAL = 0.0

# RISING_MIN_RISE：准入门槛 —— 排名改善至少要提升多少位才算"上升信号"。
#
# 旧实现硬编码 `rise >= 5`，从批次D 起就没被验证过。批次J 用 33 天真实
# outcome 回测做了 10 档扫描（experiment_min_rise.py），结论分两层：
#
# ① 门槛确实该提高，但**不是越高越好**，因为存在硬约束：
#    真实改善候选的 rank_rise 分布（n=99）——
#        min=5  p25=11  中位=23  p75=34  max=70
#        rise>=20 剩 53%   rise>=30 剩 39%   rise>=50 只剩 10%
#    门槛一旦定到 50，真实改善候选每天凑不够两层各 5 条，
#    空位只能由 is_first_seen 候选 backfill —— 而 first_seen 已被批次I
#    证明是弱信号（存活 66.9% vs 真实改善 100%，p=1.18e-06）。
#    **提高门槛反而把更多弱信号放进来。**
#
# ② 各档实测（n=150/档，15 天，D+14）：
#     min_rise  首上占比  真实改善存活  终点升段  峰值升段  存活   假阳
#        5        34%        85%       18.7%    38.7%   80.7%  46.7%
#       20        53%        91%       20.7%    40.0%   80.0%  46.7%   ← 取这档
#       30        63%        89%       22.7%    45.3%   79.3%  46.0%
#       50        90%       100%(n=10) 19.3%    43.3%   74.0%  46.7%
#       70        97%       100%(n=4)  18.0%    43.3%   73.3%  46.7%
#    20 是"真实改善存活率到达峰值(91%)且升段两项开始上涨"的拐点；
#    ≥40 之后存活率掉到 73~74%（按日配对检验 min_rise=50 存活 −6.7pp，
#    p=0.124），方向明确变差。
#
# ⚠️ 统计诚实性：各档对四项核心指标的 Fisher 检验**全部不显著**
#    （存活 p=0.70~1.00、假阳 p=0.56~1.00）。20 档的优势是
#    **方向一致 + 真实改善存活率提升最明显**，属"点估计最优"而非
#    "统计显著最优"。要给出统计结论需要 ≥60 天数据。
#    改这个值前请先跑 python3 experiment_min_rise.py 看当前数据。
RISING_MIN_RISE = 20

# 批次D：最近一次 _build_rising_stars 的基线健康度（由该函数写入，API 端读取）。
# 存在意义：lookback 日期无数据时，算法会正确地"不产出上升信号"，
# 但调用方需要知道**为什么结果为空 / 为什么没有上升维度**，否则无法区分
# "今天真的没有初期机会" 和 "基线数据没采到"。这两个结论对用户意义完全相反。
LAST_RISING_META = {
    "baseline_ok": None,
    "baseline_date": None,
    "baseline_error": None,
    "today_date": None,
    "lookback_days": None,
}


def _set_rising_meta(today_date, lookback_date, lookback_days,
                     baseline_ok, baseline_error=None):
    """🔴 P0-1：每次调用都先写 baseline 状态，禁止复用上一次成功请求的 meta。

    线上实测过「结果已静默返回空，但 meta 还显示上次成功的 11-21 基线」；
    早退路径若只 `return []` 而不写 meta，前端和 agent 会把失败读成正常。
    """
    global LAST_RISING_META
    LAST_RISING_META = {
        "baseline_ok": bool(baseline_ok),
        "baseline_date": lookback_date,
        "baseline_error": baseline_error,
        "today_date": today_date,
        "lookback_days": lookback_days,
    }


def rising_window_dates(data_date, lookback_days):
    """🔴 P0-1：从真实 data_date 推导基线日，绝不再从 CACHE.keys() 猜「今天」。"""
    t = datetime.date.fromisoformat(str(data_date).split("|", 1)[0])
    lookback = (t - datetime.timedelta(days=int(lookback_days))).isoformat()
    return t.isoformat(), lookback


def diff_comparability(meta_from, meta_to):
    """🔴 P0-1：判断两天的采集面是否可比，给 /api/diff 挡住扩容伪信号。

    段数变化 >20% 或总量变化 >50% 时返回 comparable=False。
    只依赖 load_data 的 meta，不读快照内容，毫秒级。
    """
    fs = int((meta_from or {}).get("segments") or 0)
    ts = int((meta_to or {}).get("segments") or 0)
    ft = int((meta_from or {}).get("total_apps") or 0)
    tt = int((meta_to or {}).get("total_apps") or 0)
    seg_ratio = ts / max(1, fs)
    tot_ratio = tt / max(1, ft)
    reasons = []
    if fs <= 0 or ts <= 0:
        reasons.append("segments 元数据缺失")
    if seg_ratio >= DIFF_SEGMENT_GROWTH_MAX:
        reasons.append(f"采集段数扩大 {seg_ratio:.2f}×（{fs}→{ts}）")
    elif seg_ratio <= 1.0 / DIFF_SEGMENT_GROWTH_MAX:
        reasons.append(f"采集段数收缩 {seg_ratio:.2f}×（{fs}→{ts}）")
    if tot_ratio >= DIFF_TOTAL_GROWTH_MAX:
        reasons.append(f"App 总量扩大 {tot_ratio:.2f}×（{ft}→{tt}）")
    elif tot_ratio <= 1.0 / DIFF_TOTAL_GROWTH_MAX:
        reasons.append(f"App 总量收缩 {tot_ratio:.2f}×（{ft}→{tt}）")
    return {
        "comparable": not reasons,
        "reason": "；".join(reasons) or None,
        "from_segments": fs,
        "to_segments": ts,
        "segment_growth_ratio": round(seg_ratio, 4),
        "from_total": ft,
        "to_total": tt,
        "total_growth_ratio": round(tot_ratio, 4),
        "hint": "采集面变化时请剔除扩容日或改用逐日差分，不要把 new_count 当新机会",
    }

# 批次E：最近一次 _compute_rising_signals 的原始 rank_delta 映射（app_id → delta）。
# 供 generate_analysis 的市场画像复用，避免它在渲染时重复 load_data 两次。
# 只缓存原始 delta，**不做符号归一**——归一统一走 rank_rise()，
# 免得又多一处"记得取反"的地方（批次D 的 P0 就是这么来的）。
_LAST_DELTA_CACHE = {}


# ─────────────────────────────────────────────────────────────────────
# 批次D：初期机会评分的三个子函数提到模块级
#
# 提取理由不只是"为了测试"：原先它们是 _build_rising_stars 里的**嵌套函数**，
# 意味着每调用一次 _build_rising_stars 就重建三份函数对象，且 backtest / 未来
# 的二维市场评分想复用 reach_score 时只能复制粘贴。提到模块级后：
#   1. 只有一份实现，改分位只改一处；
#   2. 可以直接单测（嵌套函数无法从外部调用，pyflakes 也查不到重复定义）；
#   3. 批次E 的市场难度评分可以复用同一套分位口径。
# ─────────────────────────────────────────────────────────────────────
def reach_score(n):
    """覆盖市场数 → 单调递增（铺得开 = 更强的验证信号）。

    旧 small_market_score 单调递减，把「已在 11 国同步起量」判成 0 分，
    与真实信号方向完全相反。新曲线取自 33 天实测分布的关键分位：
        1 国 0.30 / 2 国 0.40 / 3 国 0.50 / 5 国 0.65 / 8 国 0.82 / 11+ 国 1.00
    单市场仍给 0.30 而非 0：单市场起量是真实信号，只是不及多市场，
    不该被清零——旧实现对 1-3 国给满分，那才是把「铺得窄」当最优。
    """
    if n <= 0:
        return 0.0
    if n == 1:
        return 0.30
    if n == 2:
        return 0.40
    if n == 3:
        return 0.50
    if n <= 5:
        return 0.50 + (n - 3) / 2.0 * 0.15      # 3→0.50, 5→0.65
    if n <= 8:
        return 0.65 + (n - 5) / 3.0 * 0.17      # 5→0.65, 8→0.82
    return min(1.0, 0.82 + (n - 8) / 3.0 * 0.18)  # 8→0.82, 11→1.00


def rating_score(n, max_rating_count=2000):
    """评论样本分 —— 🔴 11-21 起**已退出打分与筛选**，仅保留供展示/调试。

    历史演变：
      批次B：`None` 从 1.0（满分）改成 0.5（中性）——方向对，但 0.5 仍太宽容。
      批次H：据「None 组存活 20% vs 非 None 组 75%，p=1.05e-06」直接排除候选。
      11-21 ：**用户裁定废止**。理由是评分数这个数据源本身不可信：
        1. watch_support.LOOKUP_URL 写死 `country=us` —— 拿到的永远是美国区
           评论数，却被套用到 63 个国家的榜单上，跨国口径完全错位；
        2. 服务器 lookup_cache 里 userRatingCount 最大值 49,082,925（4900 万条
           评论），明显不是真实评论数；
        3. 11507 个 id 中 3428 个（30%）根本没有该字段。
      在数据源不可信的前提下，用「有无评分」当准入门槛 = 用噪声筛真信号。

    现在本函数**不再参与 _build_rising_stars 的总分**（rating 维度已移除，
    4 维权重归一化到 100），也不再作为入选门槛。保留函数仅为兼容既有调用方
    与调试查看，调用点已明确标注。
    """
    if n is None:
        return 0.5
    if n >= max_rating_count:
        return 0.0
    return 1.0 - n / max_rating_count


def rank_rise(delta):
    """把 rank_delta 归一成"上升了多少位"——**正数=排名上升**。

    🔴 批次D 修掉的 P0 缺陷：符号约定前后不一致。

    全代码库的 rank_delta 定义是 `delta = rank_now - rank_then`，
    rank 是排名数字（1 最好、100 最差），所以：
        83 → 12  ⇒ delta = -71  ⇒ **排名上升 71 位**
    即 **负数=上升**，这是 risers/fallers、/api/compare 等所有其他消费点的共识
    （`risers = [x for x in rc if x["rank_delta"] < 0]`）。

    但 _build_rising_stars 内部原先把 delta 当"正数=上升"用：
        rank_improving = delta >= 5
        rank_up_score: delta >= 50 → 1.0
    两者叠加的后果是：**整个"上升"维度实际在挑跌幅最大的 App 并给满分。**
    实测 2026-08-31（基线 08-28）真实数据：
        Streamo IPTV   10 → 95  delta=+85  → rank_up_score=1.0 拿满分 15/15
        SpeakApp AI    13 → 99  delta=+86  → 满分
        My SoftBank    83 → 12  delta=-71  → 0 分，还要被 `delta >= 5` 判为"没在升"而淘汰

    也就是说"初期机会"榜单推给用户的，一直是**正在跌的 App**，
    而真正爆发上位的 App 被算法主动过滤掉。这是比批次D 原计划（覆盖市场数
    方向反了）严重得多的问题，且已在线上生效。

    修法：不在调用点各自记得取反（那等于把同一个错误复制 N 份），
    而是统一走这个转换函数。**调用 rank_rise() 拿到的永远是"上升位数"，
    正数就是上升**，与 delta 的原始符号解耦。
    """
    if delta is None:
        return None
    return -delta


def rank_up_score(delta, first_seen_neutral=RISING_FIRST_SEEN_RANK_NEUTRAL):
    """排名改善分 0-1。传入**上升位数**（正数=上升），见 rank_rise()。

    曲线（上升位数 u = -delta）：
        u ≥ 50        → 1.0
        u ≤ -20       → 0.0（跌 20 位以上）
        -20 < u < 0   → 0.0 ~ 0.4（线性，小幅下滑）
        0 ≤ u < 50    → 0.5 ~ 1.0
        u is None     → first_seen_neutral（无基线可比时的取值）

    🔴 批次I：`u is None` 有两种完全不同的成因，原实现一律给 0.5：
        1. **first_seen** —— App 不在 D-7 的基线榜上，**根本没有"排名改善"可言**
        2. 真的查不到基线数据（数据缺口）
      33 天回测证明第 1 类不该拿中性分：first_seen 组存活 66.9%，
      真实改善组 100%（Fisher p=1.18e-06）。给 0.5 等于白送 7.5/15 分。
      改成可配参数，由 experiment_first_seen.py 用真实数据决定取值。
    """
    u = rank_rise(delta)
    if u is None:
        return first_seen_neutral
    if u >= 50:
        return 1.0
    if u <= -20:
        return 0.0
    if u < 0:
        # 微跌 -20 ~ 0 → 线性 0.0-0.4
        return max(0.0, 0.4 * (1 + u / 20))
    # 0-50 → 0.5-1.0
    return 0.5 + 0.5 * (u / 50)


def freshness_score(days, min_release_days=14, max_release_days=180):
    """上架新鲜度分：越接近 min_release_days 越接近 1.0，≥ max_release_days 归 0。"""
    if days is None or days < min_release_days:
        return 0
    if days >= max_release_days:
        return 0
    return 1.0 - (days - min_release_days) / max(1, (max_release_days - min_release_days))


def _build_rising_stars(apps, *, lookback_days=7,
                         min_release_days=14,
                         max_release_days=180,
                         max_rating_count=2000,
                         max_countries=None,
                         big_market_block=False,
                         require_watch=False,
                         today_date=None,
                         lookback_date=None,
                         limit=20,
                         require_rating_data=RISING_REQUIRE_RATING,
                         split_rank=RISING_ENTRY_SPLIT,
                         per_layer=RISING_PER_LAYER,
                         first_seen_weight=RISING_FIRST_SEEN_WEIGHT,
                         first_seen_rank_neutral=RISING_FIRST_SEEN_RANK_NEUTRAL,
                         min_rise=RISING_MIN_RISE):
    """真正的"初期机会"算法 —— 把"刚被发现"vs"刚上架已爆"区分开。

    入选条件（AND）：
      - 在 today 榜单上 bestRank ≤ 100
      - releaseDays ∈ [min_release_days, max_release_days]  (默认 14-180 天，已沉淀但未铺开)
      - ~~评论样本少：ratingCount ≤ max_rating_count~~ **11-21 已删除该过滤**
      - ~~跨国不广~~ **批次D 已删除该硬过滤**，见下
      - 若 big_market_block=True：不能同时出现在 US/CN/JP/GB/DE/KR 任意一个大市场
      - 若 require_watch=True：必须支持 Apple Watch
      - 必须有"上升信号"：today 在榜且 lookback_days 天前 不在榜 (首次上榜)
                            或 rank 改善 ≥ 5 位（持续上升）

    评分（0-100，越高越"初期"）：
      freshness   38  × (1 - clip((releaseDays - 14) / (180 - 14)))
                          越接近 14 天 = 1.0，越接近 180 天 = 0
      rating       0  × —— **11-21 已退出打分**（评分数据源不可信，见常量注释）
      reach       28  × reach_score(countries_count)   ← **批次D 改名，原 small_market**
                          覆盖市场越多分越高：1 国 0.3 / 3 国 0.5 / 6 国 0.75 / 11 国 1.0
      rank_up     34  × rank_up_score(delta)
                          delta ≥ 50 = 1.0，= 0 = 0.5，< 0 (下滑) = 0
      first_seen   0  × (1 if 首次上榜 else 0)
                          批次I 已证伪并归零，字段保留供前端读取

    🔴 批次D（2026-09-28）：**覆盖市场数从惩罚项改为加分项**。

    旧实现：`if countries_n > max_countries: continue`（max_countries=5 硬过滤）
    且 small_market_score 单调递减（1-3 国=1.0，≥5 国=0）。
    意图是"小国先跑信号"，但方向完全反了：

    33 天实测 145 款跨市场榜尾起量 App 的市场数分布：
        2 国 74 / 3 国 40 / 4 国 17 / 5 国 2 / 6 国 6 / 7 国 1 / 8 国 3 / 9 国 1 / 11 国 1
    → 114 款（79%）挤在 1-3 国拿满分，12 款覆盖 6 国以上被 `continue` 直接丢弃。
    被丢弃的里面有**全场最强信号**：
        Food Hunt: Pixel Puzzle  11 国，印尼 free #84 → #3
        Colony Flow!              8 国，泰国 free #76 → #17
        Royal Match                8 国，埃及 free #77 → #9
    也就是说：**评分越高的信号，被现行算法丢得越彻底。**
    产品一旦真跑通，起量最快的恰恰就是它——市场数不是"没成"的标志，是"成了"的标志。

    现在：max_countries 传 None 时**不做任何过滤**（默认）；显式传整数时才启用上限，
    以保留 `/api/rising-stars?max_countries=N` 的向后兼容。

    ── 批次F 新增 today_date / lookback_date 显式入参 ──
    旧实现靠「扫 CACHE 里第一个非 'latest' 的键」推断今天是哪天。
    Web 服务里进程长期常驻，前序 /api/diff 会把历史日期塞进 CACHE，
    而 load_data(with_chart_stats=False) 的键还带 `|nochartstats` 后缀 ——
    猜到历史日会让 data_date 与 baseline 错位，猜到后缀键会让
    fromisoformat 抛错并被 except 吞成空列表（11-25 线上实测）。
    🔴 P0-1：不再从 CACHE 猜日期；线上请求由 _get_rising_stars 传 meta 的
    data_date，缺省兜底取 available_dates() 最新日。
    """
    # 显式传 None = 不限制；传整数 = 沿用旧上限语义（向后兼容）
    if max_countries is not None:
        _mc = max(1, int(max_countries))
    else:
        _mc = None

    # ── 批次F：today_date / lookback_date 改为可显式传入 ──────────────
    # 🔴 P0-1：线上请求必须传 meta["data_date"]；回测脚本本来就已显式传。
    # 只保留确定性兜底，绝不从 CACHE 猜日期。
    if today_date is None:
        dates = available_dates()
        if not dates:
            _set_rising_meta(None, None, lookback_days, False, "no_available_dates")
            return []
        today_date = str(dates[0]).split("|", 1)[0]
    else:
        today_date = str(today_date).split("|", 1)[0]

    # 计算 lookback 日期（显式传入优先）
    if lookback_date is None:
        try:
            today_date, lookback_date = rising_window_dates(today_date, lookback_days)
        except Exception as e:
            _set_rising_meta(today_date, None, lookback_days, False, repr(e))
            return []
    else:
        lookback_date = str(lookback_date).split("|", 1)[0]

    # 🔴 先写「未计算」状态：后面任何早退都不会复用上一次成功的 meta。
    _set_rising_meta(today_date, lookback_date, lookback_days, False,
                     "signals_not_computed")
    try:
        today_map, lookback_map, first_seen, rank_delta, baseline_ok, baseline_err = \
            _compute_rising_signals(today_date, lookback_date)
    except Exception as e:
        _set_rising_meta(today_date, lookback_date, lookback_days, False, repr(e))
        return []

    # 批次D：基线不可用时（lookback 日期无数据），**不产出任何上升信号**。
    # 这里不是"降级打分"而是"不出分"：没有基线就无法判断"首次上榜"或"排名改善"，
    # 硬凑会把每一款都变成 +10 的首次上榜，等于全榜加分、次序失去区分度。
    # 调用方 /api/rising-stars 会把 baseline_ok 一并返回，前端可提示"基线缺失"。

    out = []
    # 批次D：把本次基线健康度记到模块级，供 /api/rising-stars 回给前端。
    # 不改成返回值是有意的：已有 3 处调用方按 list 消费，改返回类型会连带改调用方，
    # 而"基线是否可用"是元信息、不属于候选列表本身。
    # 🔴 P0-1：成功路径也统一走 _set_rising_meta，保证每次调用都刷新。
    _set_rising_meta(today_date, lookback_date, lookback_days,
                     baseline_ok, baseline_err)
    # 批次E：把原始 delta 映射留给市场画像复用（符号未归一，调用方必须过 rank_rise）
    global _LAST_DELTA_CACHE
    _LAST_DELTA_CACHE = dict(rank_delta or {})
    for a in apps:
        aid = a["id"]
        rd = a.get("releaseDays")
        if rd is None or rd < min_release_days or rd > max_release_days:
            continue
        if a.get("bestRank", 999) >= 100:
            continue
        rc = a.get("ratingCount")
        # 🔴 11-21：评分数**不再作为准入门槛**（数据源不可信，见 RISING_REQUIRE_RATING）。
        # 保留 require_rating_data 参数仅作向后兼容，恒不生效（默认 False）。
        if require_rating_data and rc is None:
            continue
        countries_n = len(a.get("countries", []))
        # 批次D：仅当调用方**显式传入** max_countries 时才做上限过滤；
        # 默认 None = 不过滤（旧实现无条件 `> max_countries: continue`，把
        # Food Hunt(11国) / Colony Flow!(8国) / Royal Match(8国) 全部丢弃）。
        if _mc is not None and countries_n > _mc:
            continue
        if require_watch and not a.get("isWatch"):
            continue
        # 上升信号（首次上榜 或 排名改善 ≥ min_rise）
        # baseline_ok=False 时 first_seen / rank_delta 都已被清空，
        # 这里再显式挡一道：即使上游将来改了返回结构，也不会退化成"全员首次上榜"。
        is_first = bool(baseline_ok) and (aid in first_seen)
        delta = rank_delta.get(aid)
        # 批次D P0 修复：delta 原始符号是「负数=上升」（rank_now - rank_then），
        # 必须经 rank_rise() 归一后再比较。原写法 `delta >= 5` 挑的是跌得最狠的。
        rise = rank_rise(delta)
        rank_improving = rise is not None and rise >= min_rise
        if not (is_first or rank_improving):
            continue
        # 大市场过滤
        in_big = bool(set(a.get("countries", [])) & BIG_MARKETS)
        if big_market_block and in_big:
            continue

        score = 0
        f = freshness_score(rd, min_release_days, max_release_days)
        score += 38 * f
        # 🔴 11-21：rating 维度退出打分（原先 25 分）。评分数据不可信
        # （lookup 写死 country=us + 存在 4900 万异常值 + 30% 无该字段），
        # 留在分数里等于让噪声占 1/4 权重。剩余 4 维按 38/28/34 重新分配，
        # 总分仍是 100，与旧口径可直接横向比较。
        r = rating_score(rc, max_rating_count)
        sm = reach_score(countries_n)
        score += 28 * sm
        ru = rank_up_score(delta if not is_first else None,
                           first_seen_neutral=first_seen_rank_neutral)
        score += 34 * ru
        # 🔴 批次I：fs 权重由模块常量决定，默认 0（数据已证伪）。
        # 保留字段名与出分逻辑不删——前端"新冒头 X"那一栏仍在读它，
        # 设为 0 后显示 0，正好如实告诉读者"这个维度不再加分"。
        fs = first_seen_weight if is_first else 0
        score += fs

        chart_types = set(a.get("charts", []))
        # 暴露给前端的明细
        a_out = dict(a)
        # 批次H：分层标签。前端据此把"高位观察位"和"榜尾起量位"分开渲染，
        # 两者目标互斥（一个求存活、一个求升段），混在一列里会让用户
        # 以为是同一个可信度排序，实际不是。
        _rk0 = a.get("bestRank", 999)
        a_out["layer"] = "high" if _rk0 <= split_rank else "tail"
        a_out["layer_label"] = ("高位观察位" if _rk0 <= split_rank
                                else "榜尾起量位")
        a_out["layer_note"] = (
            "已在高位（rank≤40）：14 天存活 95.7%，但升段空间小（峰值升段 28.6%）"
            if _rk0 <= split_rank else
            "从榜尾起量（rank>40）：峰值升段 50.0%，但只有 65.7% 能撑过 14 天")
        a_out["score"] = round(score, 1)
        a_out["scores"] = {
            "freshness": round(38 * f, 1),
            # 🔴 11-21：rating 恒为 0（已退出打分），键保留供前端读取不报错。
            "rating": 0.0,
            # 批次D：键名 small_market → reach（语义从"小市场"变为"覆盖广度"）。
            # 保留 small_market 旧键做别名，避免既有前端/脚本取不到值。
            "reach": round(28 * sm, 1),
            "small_market": round(28 * sm, 1),
            "rank_up": round(34 * ru, 1),
            "first_seen": fs,
        }
        a_out["signals"] = {
            "releaseDays": rd,
            "ratingCount": rc,
            "countries_count": countries_n,
            "in_big_market": in_big,
            "is_first_seen": is_first,
            "rank_then": (lookback_map or {}).get(aid),
            "rank_now": a.get("bestRank"),
            # rank_delta 保持原始符号（= rank_now - rank_then，**负数=上升**），
            # 与全代码库其它端点一致，前端 delta_txt 也按这个符号渲染。
            "rank_delta": delta,
            # rank_rise 是**新增的显式正向字段**：正数=上升多少位。
            # 前端优先读这个，就不必再各自记得"delta 要取反"——
            # 历史上正是在 3 个前端各自取反时，其中一处写反了。
            "rank_rise": rise,
            "chart_diversity": len(chart_types),
        }
        # 批次B：数据不完整标记。ratingCount 为 None 时评论维度不可信
        # （可能是 lookup 失败而非真的没评论），下游据此决定是否采信评分。
        incomplete = []
        if rc is None:
            incomplete.append("ratingCount")
        if rd is None:
            incomplete.append("releaseDays")
        if incomplete:
            a_out["data_incomplete"] = incomplete
        out.append(a_out)

    # 排序：score 降序，同分时按**上升位数**大者排前。
    # 批次D P0 修复：原写法用 rank_delta 取负排序，而 rank_delta 负数=上升，
    # 等于把"跌得最多"的排在前面。改用归一后的 rank_rise。
    out.sort(key=lambda a: (-a["score"], -(a["signals"].get("rank_rise") or 0)))

    # ── 批次H：分层产出 ──────────────────────────────────────────
    # 33 天真实回测（n=280）证明的两件事：
    #   1. score 对「存活/假阳」的逐日 AUC = 0.596 / 0.609（置换检验 p=0.020/0.002）
    #      → 分数**有**排序能力，但只在头部生效：top20/天 假阳 50.7%，
    #        top5/天 假阳 41.4%。展示 20 条等于把排序能力稀释在尾部。
    #   2. rank_d0 对「升段率」AUC=0.793（p<0.001，榜尾更易升段），
    #      对「存活率」AUC=0.354（高位更易存活）—— 两者方向相反，
    #      单一列表无法同时优化，必须分层，否则高分永远被其中一层霸占。
    #
    # 分层后同候选量的实测对比（14 天 / 每天 10 条）：
    #     不分层 top10 ：存活 75.7%  升段 14.3%(绝对20)  假阳 45.0%
    #     分层 5+5     ：存活 76.3%  升段 19.4%(绝对27)  假阳 43.2%
    #   → 同量下升段捕获 +35%，假阳还降 1.8pp，是 Pareto 改进。
    if per_layer is not None:
        high = [a for a in out if a.get("bestRank", 999) <= split_rank]
        tail = [a for a in out if a.get("bestRank", 999) > split_rank]
        picked = high[:per_layer] + tail[:per_layer]
        # 层间仍按 score 排序，保证 API 的"越靠前越值得看"语义不破
        picked.sort(key=lambda a: (-a["score"], -(a["signals"].get("rank_rise") or 0)))
        out = picked
    return out[:limit]


def _build_blue_ocean(apps, *, max_release_days=None, require_watch=False,
                       min_watch_pct_in_cat=None, limit=20):
    """综合多维度的"机会候选"：上架新 + 可选 watch + 跨段高活跃。

    给 agent 一个一键查询「值得深入看的 App 列表」的入口，无需自己写复杂过滤。
    入选条件（AND）：
      - releaseDays ∈ [0, max_release_days]（默认 180）
      - bestRank ≤ 100（在榜内）
      - 若 require_watch=True 则必须支持手表
      - 跨段活跃：countries 数量 ≥ 2（说明不是单国小众）
    输出：按 bestRank 升序（最热门排前）。
    """
    if max_release_days is None:
        max_release_days = 180
    out = []
    for a in apps:
        if a.get("releaseDays") is None or not (0 <= a["releaseDays"] <= max_release_days):
            continue
        if a["bestRank"] >= 100:
            continue
        if require_watch and not a.get("isWatch"):
            continue
        if len(a.get("countries", [])) < 2:
            continue
        out.append(a)
    out.sort(key=lambda a: (a["bestRank"], -len(a.get("charts", []))))
    return out[:limit]


def load_data(data_date=None, with_chart_stats=False):
    """加载并缓存某日（或最新）的聚合数据。

    🔴🔴 11-29 21:50 修正：默认值 `with_chart_stats` **True → False**。
       事故：11-29 下午我把预热改成轻量版（with_chart_stats=False），
       但 load_data 的默认值仍是 True → `/api/meta`（不需要上榜维度）
       走了「命中缓存但缺 chart stats → 原地补算」路径 → 补算时内存检查
       误判（RSS 175MB + 估算峰值 190MB > MemoryHigh 360MB）→ **500**。
       → cron 路径的 scan 在 fetch_meta() 就挂掉，整条 emergence 链路失败。
       🔴 教训：**改了预热/缓存的一侧，必须同步检查所有读缓存的一侧的默认值**。
       只有 `/api/raw` 的 new_kind / new_today / new_week / max_chart_days
       过滤真正依赖上榜维度（见 _get_raw 的 _needs_cs 判定），其余端点都不需要。

    🔴 2026-11-22 第四次整机停摆后新增 `with_chart_stats` 开关（第四次停摆真因）

    背景：`load_data` 里有一段 `build_history(with_segs=True, with_market=True)`，
    它会**全量扫描 data/ 下所有快照**（服务器 5441 份）来算「上榜维度」
    （chartDays / streakDays / chartFirstToday / marketFirstToday / segFirstToday）。

    而 `generate_analysis.py` 通过 `_srv._build_rising_stars()` 间接调用
    `load_data`（today + lookback 各一次 = **两次全量扫描同时在内存里**），
    这就是 analysis 路径打爆 1963MB 内存、而 report 路径（462MB）安然无恙的
    全部差异 —— report 路径根本不碰 api_server。

    实证：`_build_rising_stars` 只读 releaseDays / bestRank / countries /
    charts / ratingCount / isWatch 六个字段，**没有一个来自 build_history**。
    所以当调用方不需要「上榜维度」时（analysis 的上升信号计算），
    直接传 with_chart_stats=False 跳过这次全量扫描即可，**输出完全不变**。

    ⚠️ 缓存键：🔴🔴 11-29 重构 —— **不再用 "date|nochartstats" 分裂成两份缓存**。
       原设计里开/关 chart stats 是两个 key → 同一日期存两份 apps（各 160MB）
       → 320MB 直接撞 MemoryHigh=360M。
       现在：**每个日期只存一份 apps**，另带一个 has_chart_stats 标记。
       需要上榜维度时**原地补算**（mutate 同一份 list），不新建缓存条目。
       内存：一份 apps ≈ 160MB（build_apps）+ chart stats ≈ 25MB。
    """
    key = data_date if data_date else "latest"
    # 🔴🔴 11-29 单飞（single-flight）：**同 key 只允许一个线程在构建**。
    #   事故链：ThreadingHTTPServer 是多线程的；scan/verify 会并发发 40+ 个请求。
    #   旧实现只用一个 CACHE_LOCK 保护「查 dict」，但**构建过程在锁外** →
    #   N 个并发请求同时未命中 → 同时构建 6679 apps（每个 ~100MB）→
    #   内存 ×N → 撞 MemoryMax=400M → 线程卡在 mem_cgroup_handle_over_high
    #   （D 状态，不可中断）→ API 整体假死，连 /api/meta 都要 200 秒超时。
    #   实测：并发压测后 /api/raw?limit=200 连续 3 次 200s 超时。
    #   → 修法：构建用独立大锁（串行化），构建完再放行其他线程（它们命中缓存）。
    build_lock = _BUILD_LOCKS.get(key)
    if build_lock is None:
        with _BUILD_LOCKS_GUARD:
            build_lock = _BUILD_LOCKS.get(key)
            if build_lock is None:
                build_lock = _BUILD_LOCKS[key] = threading.Lock()
    # 🔴 只有「构建」需要串行；命中缓存的快路径不能被大锁拖住 →
    #    先在 CACHE_LOCK 下做一次快速命中检查，命中直接返回。
    with CACHE_LOCK:
        if key in CACHE:
            if key == "latest":
                try:
                    _newest = feed.latest_snapshot_date(rawmod.DATA)
                    if _newest and _newest > CACHE[key][1]["data_date"]:
                        CACHE.pop(key)
                except Exception:
                    pass
            if key in CACHE:
                CACHE[key] = CACHE.pop(key)
                # 🔴 命中但**缺上榜维度**且本次需要 → 不在这里补算
                #    （build_history 要 20 秒，不能持锁）→ 落到下面的补算分支。
                if not with_chart_stats or CACHE[key][3]:
                    return CACHE[key][:3]
    # 🔴 构建期：持 per-key 大锁 → 同一时刻只有一个线程在构建这个 key；
    #    再持全局信号量 → **所有 key 的构建也互斥**（内存峰值的真正约束）。
    with build_lock:
        # 双重检查：等锁期间可能已被别的线程构建好了
        with CACHE_LOCK:
            if key in CACHE:
                CACHE[key] = CACHE.pop(key)
                if not with_chart_stats or CACHE[key][3]:
                    return CACHE[key][:3]
        with _BUILD_SEMAPHORE:
            # 🔴 信号量内再查一次：等信号量期间可能已被别的线程构建好了
            with CACHE_LOCK:
                if key in CACHE:
                    CACHE[key] = CACHE.pop(key)
                    if not with_chart_stats or CACHE[key][3]:
                        return CACHE[key][:3]
                    # 🔴 命中了但缺上榜维度 → **原地补算**（不新建缓存条目）
                    apps, meta, segments = CACHE[key][:3]
                    try:
                        _attach_chart_stats(apps, meta)
                        CACHE[key] = (apps, meta, segments, True)
                    except Exception as e:
                        # 🔴 11-29 21:50：补算失败**不能抛 500**。
                        #   轻量请求（/api/meta 等）不该被上榜维度拖累；
                        #   真正需要 new_kind 的请求会在过滤时拿不到字段 →
                        #   那边已有独立报错路径。
                        print(f"[api] 上榜维度补算失败（{e}）→ 降级为无上榜维度",
                              flush=True)
                    return CACHE[key][:3]
            # 🔴 走到这里 = 需要新建
            #    内存余量不足 → 快速失败（别硬扛到线程卡 D 状态）。
            _trim_cache_if_pressured()
            _ok, _why = _memory_headroom_ok()
            if not _ok:
                _trim_cache_if_pressured()
                _ok, _why = _memory_headroom_ok()
                if not _ok:
                    # 🔴 11-29 21:50：内存不足时，**不抛 500**，改为：
                    #    先清空缓存再试一次；仍不行则**降级**（不带 chart stats
                    #    继续构建）。轻量请求（/api/meta）必须能拿到数据 ——
                    #    宁可少几个字段，也不能让整个端点 500。
                    print(f"[api] 内存余量不足（{_why}）→ 清缓存后重试", flush=True)
                    with CACHE_LOCK:
                        CACHE.clear()
                    _ok, _why = _memory_headroom_ok()
                    if not _ok:
                        print(f"[api] 内存仍不足（{_why}）→ 降级为无上榜维度",
                              flush=True)
                        with_chart_stats = False
            return _load_data_uncached(key, data_date, with_chart_stats)


def _attach_chart_stats(apps, meta):
    """🔴 11-29：给已有的 apps 列表**原地补算**上榜维度。

    为什么需要：缓存只存一份 apps（160MB），两份（开/关 chart stats）
    会到 320MB 撞 MemoryHigh。缺维度时原地补算，比新建条目省一半内存。
    🔴 与 load_data 内的构建路径用同一套函数 → 口径一致。
    """
    _hist, _segs, _mfirst, _sfirst = rawmod.build_history(with_segs=True,
                                                         with_market=True)
    _cdays = rawmod.collect_calendar(rawmod.DATA)
    rawmod.compute_chart_stats(_hist, apps, meta.get("data_date"),
                               _cdays, _segs, _mfirst, _sfirst)
    _hist = _segs = _mfirst = _sfirst = None
    return apps


def _load_data_uncached(key, data_date, with_chart_stats):
    """真正执行加载（调用方已持有该 key 的构建锁）。

    🔴 构建过程**不持 CACHE_LOCK** —— 那把锁只保护 dict 结构，
       持锁 20 秒会让所有并发请求排队等它（等于把单飞做成了全局串行）。
       单飞的互斥由调用方的 per-key build_lock 保证。
    """
    # 🔴🔴 11-29：缓存未命中 → 要全量重建（这一步是内存峰值来源）。
    #    重建前先看内存压力：紧张就先清旧缓存，别硬扛到被 OOM killer 杀掉。
    #    （被杀 = systemd 重启 + 冷启动 17s + 在途请求全 504）
    #
    # 🔴🔴 12-04：**无条件先清空 CACHE 再构建**（原来只在「内存紧张」时清）。
    #    为什么必须无条件清：
    #      CACHE_MAX=1 的淘汰发生在**写入之后**，且旧条目仍被其他线程的
    #      `result` 局部变量持有 → 淘汰了也回收不了。于是并发 N 个日期时
    #      内存里会并存 N 份 apps（各约 160MB）。
    #      实测：串行 4 日期 RSS 稳定 276MB（健康）；
    #            并发 4 日期 → 391MB > MemoryHigh 360M → memcg 同步回收
    #            → 线程钉死 D 状态（wchan=mem_cgroup_handle_over_high）
    #            → 请求全部超时（这正是 11-29 事故的同一个死法）。
    #    调用方已持 _BUILD_SEMAPHORE(1)，同一时刻只有一个线程在构建 → 清空安全。
    #    🔴 必须紧跟 gc.collect()：CPython 引用计数会立刻释放，但循环引用
    #      和大对象要靠 gc 才回收，不 gc 则 RSS 不会下降（实测清缓存后
    #      RSS 仍停在 235MB → 内存判据恒负 → 永久 500）。
    with CACHE_LOCK:
        if CACHE:
            CACHE.clear()
    gc.collect()
    _trim_cache_if_pressured()
    # 🔴 内存余量不足 → **快速失败**（让客户端重试），不要硬扛到线程卡 D 状态。
    #    硬扛的后果：memcg 回收把线程钉在 D 状态 → API 整体假死，
    #    连 /api/meta 都要 200 秒超时，比直接报错难查得多。
    _ok, _why = _memory_headroom_ok()
    if not _ok:
        _trim_cache_if_pressured()
        _ok, _why = _memory_headroom_ok()
        if not _ok:
            # 🔴🔴 12-04：这里**不能**再 raise MemoryError —— 那是永久 500 活锁。
            #   根因（12-04 36 并发压测实测）：CACHE_MAX=1 时 RSS 常驻 ~235MB，
            #   而判据是 `RSS + 构建峰值 130MB > MemoryHigh 360MB` → 恒为负。
            #   且清空 CACHE 后 **CPython 不把内存归还 OS**，RSS 立刻重测仍是
            #   235MB → 判据永远失败 → 每一个新日期的请求都 500（实测 27/36 失败，
            #   但服务本身没死、health 仍 200 → 属于「假死式拒绝」而非过载保护）。
            #   🔴 11-29 那轮只在 load_data 里加了「清缓存→重测→降级」三级兜底，
            #   而这条 raise 绕过了全部兜底 —— 兜底链断在这里。
            #   → 改为与 load_data 一致的降级：不算 chart stats 继续构建。
            #     降级峰值可控（省掉 build_history 的 68MB），且 /api/raw 的
            #     new_kind 过滤已有独立报错路径，不会静默给出错数据。
            print(f"[api] 内存余量不足（{_why}）→ 降级为无上榜维度构建 {key}",
                  flush=True)
            with_chart_stats = False
    apps_raw, real_date, n_seg = rawmod.build_apps(data_date)
    # 🔴 11-21：补上「上榜」维度指标（chartDays 上榜天数 / streakDays 连续在榜 /
    #    chartEnteredToday 今日新进榜）—— 与「上架」维度（releaseDays）严格分开。
    #    collect_days：**按段**采集日历 —— 采集断档 ≠ App 掉榜，必须区分。
    # 🔴 11-22：采集日历按段 + App→段归属表 —— 「是否掉榜」必须按段判
    #    （各段采集覆盖差异巨大：gb 只采 4 天 vs us 采 86 天，
    #     用全局并集会把 gb 的 App 误判成「今日新进榜」）。
    # 🔴🔴 11-29：chart stats 现在**不在这里算** —— 统一由 _attach_chart_stats
    #    原地补算（命中缓存时也要用），口径与此处一致（同一套函数）。
    apps = [_normalize(a) for a in apps_raw]
    # watch 总览统计（agent 只需 1 次 /api/meta 就能拿到大盘渗透率）
    watch_apps = [a for a in apps if a.get("isWatch")]
    meta = {
        "data_date": real_date,
        "total_apps": len(apps),
        "segments": n_seg,
        # 🔴 必须与 SEG_ORDER 对齐，不能直接数 app 记录里出现过的国家码。
        # 早期待采期 `gb`（英国）曾进过采集矩阵（08-25~08-27 共 11 份快照），
        # 之后已移出 COUNTRIES。但历史 app 记录里仍残留 `gb` 字段，
        # 直接 `len({c for a in apps for c in a["countries"]})` 会数出 **18**，
        # 而实际采集矩阵只有 **17** 国 —— agent 按 18 去核对矩阵会一直对不上。
        "countries": len({c for a in apps for c in a["countries"]} & _OFFICIAL_CCS),
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        # watch 维度总览（agent 一眼判断大盘竞争度）
        "watch": {
            "total": len(watch_apps),
            "penetration_pct": round(len(watch_apps) * 100 / len(apps), 1) if apps else 0,
        },
    }
    segments = _build_segments(apps)
    # 🔴 11-29：缓存值加第 4 位 has_chart_stats（第 3 位起）。
    #    缺上榜维度时由 _attach_chart_stats 原地补算并置 True。
    has_cs = False
    if with_chart_stats:
        try:
            _attach_chart_stats(apps, meta)
            has_cs = True
        except Exception:
            # 上榜维度算不出来不影响主流程（App 记录仍可用，只是没有上榜维度字段）
            has_cs = False
    with CACHE_LOCK:
        CACHE[key] = (apps, meta, segments, has_cs)
        while len(CACHE) > CACHE_MAX:
            # 淘汰最久未使用的日期条目（dict 迭代顺序 = 插入/最近使用顺序）
            CACHE.pop(next(iter(CACHE)))
        # 🔴 11-29：原来写的是 `return CACHE[key]`（在锁外）→ 并发下可能
        #   刚被 LRU 淘汰 → KeyError。改为把值取到局部变量再返回。
        result = CACHE[key]
    return result[:3]


def reload_cache():
    with CACHE_LOCK:
        CACHE.clear()
    load_data(None)


# ----------------------------- 错误处理 -----------------------------
def err(code, message, param=None):
    return {"ok": False, "data": None, "meta": None,
            "error": {"code": code, "message": message, "param": param}}


HTTP_ERR = {
    400: "Bad Request",
    401: "Unauthorized",
    403: "Forbidden",
    404: "Not Found",
    405: "Method Not Allowed",
    429: "Too Many Requests",
    500: "Internal Server Error",
}

# ----------------------------- 请求处理 -----------------------------
class Handler(BaseHTTPRequestHandler):
    server_version = "AppStoreRawAPI/1.0"

    def log_message(self, *args):
        pass  # 静默；可改为写入日志

    def _send(self, code, payload, ctype="application/json; charset=utf-8"):
        if isinstance(payload, (dict, list)):
            body = json.dumps(payload, ensure_ascii=False)
        elif isinstance(payload, str):
            body = payload
        else:
            body = json.dumps(payload, ensure_ascii=False)
        body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
        self.end_headers()
        self.wfile.write(body)

    def _auth_ok(self):
        """返回 (ok, is_admin)。"""
        # Header
        auth = self.headers.get("Authorization", "")
        key = None
        if auth.lower().startswith("bearer "):
            key = auth[7:].strip()
        if not key:
            # Query
            q = parse_qs(urlparse(self.path).query)
            vals = q.get("api_key") or q.get("key")
            if vals:
                key = vals[0]
        if not key:
            return (False, False)
        is_admin = key in ADMIN_KEYS
        return (key in API_KEYS or is_admin, is_admin)

    def _check_rate(self):
        ip = self.client_address[0]
        return RATE.allow(ip)

    def _require_auth(self):
        """返回 (code, error_payload) 或 None 表示通过。"""
        if not self._check_rate():
            return (429, err("RATE_LIMITED", "请求过于频繁，请稍后重试（每分钟上限 120 次）"))
        ok, _ = self._auth_ok()
        if not ok:
            # 区分未带 Key / Key 无效
            auth = self.headers.get("Authorization", "")
            q = parse_qs(urlparse(self.path).query)
            has_key = bool(auth.lower().startswith("bearer ")) or bool(q.get("api_key") or q.get("key"))
            if has_key:
                return (403, err("FORBIDDEN", "API Key 无效"))
            return (401, err("UNAUTHORIZED", "缺少 API Key（Header: Authorization: Bearer <KEY> 或 ?api_key=<KEY>）"))
        return None

    def do_OPTIONS(self):
        self._send(204, "", ctype="text/plain")

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")
        if path == "" or path == "/":
            path = "/api/health"
        q = parse_qs(parsed.query)

        # 健康检查：免鉴权
        if path == "/api/health":
            self._send(200, {"ok": True,
                             "data": {"status": "up", "service": "appstore-raw-api",
                                       "time": datetime.datetime.now(datetime.timezone.utc).isoformat()},
                             "meta": None, "error": None})
            return

        # 其余需鉴权
        blocked = self._require_auth()
        if blocked:
            self._send(*blocked)
            return

        try:
            if path == "/api/meta":
                self._get_meta(q)
            elif path == "/api/segments":
                self._get_segments(q)
            elif path == "/api/categories":
                self._get_categories(q)
            elif path == "/api/countries":
                self._get_countries(q)
            elif path == "/api/diff":
                self._get_diff(q)
            elif path == "/api/trends":
                self._get_trends(q)
            elif path == "/api/similar":
                self._get_similar(q)
            elif path.startswith("/api/app/") and path.endswith("/history"):
                app_id = path[len("/api/app/"):-len("/history")]
                self._get_app_history(app_id, q)
            elif path == "/api/blue-ocean":
                self._get_blue_ocean(q)
            elif path == "/api/rising-stars":
                self._get_rising_stars(q)
            elif path == "/api/raw":
                self._get_raw(q)
            elif path.startswith("/api/raw/"):
                app_id = path[len("/api/raw/"):]
                self._get_raw_one(q, app_id)
            else:
                self._send(404, err("NOT_FOUND", f"未知端点: {path}"))
        except Exception as e:  # 兜底
            self._send(500, err("INTERNAL", f"服务器内部错误: {e}"))

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")
        q = parse_qs(parsed.query)
        if path == "/api/reload":
            if not self._check_rate():
                self._send(429, err("RATE_LIMITED", "请求过于频繁"))
                return
            ok, is_admin = self._auth_ok()
            if not ok:
                self._send(401, err("UNAUTHORIZED", "缺少 API Key"))
                return
            if not is_admin:
                self._send(403, err("FORBIDDEN", "需要管理员 Key 才能重载缓存"))
                return
            try:
                reload_cache()
                self._send(200, {"ok": True,
                                 "data": {"reloaded": True,
                                           "available_dates": available_dates()},
                                 "meta": None, "error": None})
            except Exception as e:
                self._send(500, err("INTERNAL", f"重载失败: {e}"))
            return
        self._send(405, err("METHOD_NOT_ALLOWED", f"端点不支持 POST: {path}"))

    # ---------------- 端点实现 ----------------
    def _resolve_date(self, q):
        """解析 data_date 参数，返回 (data_date_or_None, error_or_None)。"""
        dv = (q.get("data_date") or ["latest"])[0]
        if dv in ("latest", ""):
            return (None, None)
        if not _is_valid_date(dv):
            return (None, err("INVALID_PARAM", "data_date 格式应为 YYYY-MM-DD", "data_date"))
        if dv not in available_dates():
            return (None, err("NOT_FOUND", f"该日期无数据: {dv}", "data_date"))
        return (dv, None)

    def _get_meta(self, q):
        dv, e = self._resolve_date(q)
        if e:
            self._send(404 if e["error"]["code"] == "NOT_FOUND" else 400, e)
            return
        apps, meta, _ = load_data(dv)
        meta_out = dict(meta)
        meta_out["available_dates"] = available_dates()
        meta_out["query_data_date"] = dv or "latest"
        self._send(200, {"ok": True, "data": meta_out, "meta": None, "error": None})

    def _get_segments(self, q):
        dv, e = self._resolve_date(q)
        if e:
            self._send(404 if e["error"]["code"] == "NOT_FOUND" else 400, e)
            return
        apps, meta, segments = load_data(dv)
        self._send(200, {"ok": True, "data": segments,
                         "meta": {"data_date": meta["data_date"],
                                   "segment_count": len(segments),
                                   "query_data_date": dv or "latest"},
                         "error": None})

    def _get_categories(self, q):
        """分类 × watch 渗透率：直接回答"哪些分类里做手表是标配，哪些是空白"."""
        dv, e = self._resolve_date(q)
        if e:
            self._send(404 if e["error"]["code"] == "NOT_FOUND" else 400, e)
            return

        min_total = 3
        mt = (q.get("min_total") or [""])[0]
        if mt not in ("",):
            try:
                min_total = int(mt)
                if min_total < 1 or min_total > 10000:
                    raise ValueError()
            except ValueError:
                self._send(400, err("INVALID_PARAM", "min_total 必须是 1..10000 的整数", "min_total"))
                return

        min_pct = None
        mp = (q.get("min_watch_pct") or [""])[0]
        if mp not in ("",):
            try:
                min_pct = float(mp)
                if min_pct < 0 or min_pct > 100:
                    raise ValueError()
            except ValueError:
                self._send(400, err("INVALID_PARAM", "min_watch_pct 必须是 0..100 的数字", "min_watch_pct"))
                return

        max_pct = None
        xp = (q.get("max_watch_pct") or [""])[0]
        if xp not in ("",):
            try:
                max_pct = float(xp)
                if max_pct < 0 or max_pct > 100:
                    raise ValueError()
            except ValueError:
                self._send(400, err("INVALID_PARAM", "max_watch_pct 必须是 0..100 的数字", "max_watch_pct"))
                return

        sort = (q.get("sort") or ["watch_pct"])[0]
        if sort not in ("watch_pct", "total", "new_recent_count"):
            self._send(400, err("INVALID_PARAM", "sort 必须是 watch_pct|total|new_recent_count", "sort"))
            return

        apps, meta, _ = load_data(dv)
        cats = _build_categories(apps, min_total=min_total, min_watch_pct=min_pct,
                                   max_watch_pct=max_pct, sort=sort)
        self._send(200, {
            "ok": True,
            "data": cats,
            "meta": {
                "data_date": meta["data_date"],
                "query_data_date": dv or "latest",
                "query": {"min_total": min_total, "min_watch_pct": min_pct,
                          "max_watch_pct": max_pct, "sort": sort},
                "category_count": len(cats),
                "high_penetration_count": sum(1 for c in cats if c["watch_pct"] >= 30),
                "low_penetration_count": sum(1 for c in cats if c["watch_pct"] < 10),
            },
            "error": None,
        })

    def _get_countries(self, q):
        """国家 × watch 渗透率（与 /api/categories 对称的地理维度）。"""
        dv, e = self._resolve_date(q)
        if e:
            self._send(404 if e["error"]["code"] == "NOT_FOUND" else 400, e)
            return

        min_total = 5
        mt = (q.get("min_total") or [""])[0]
        if mt not in ("",):
            try:
                min_total = int(mt)
                if min_total < 1 or min_total > 10000:
                    raise ValueError()
            except ValueError:
                self._send(400, err("INVALID_PARAM", "min_total 必须是 1..10000 的整数", "min_total"))
                return

        apps, meta, _ = load_data(dv)
        countries = _build_countries(apps, min_total=min_total)
        self._send(200, {
            "ok": True,
            "data": countries,
            "meta": {
                "data_date": meta["data_date"],
                "query_data_date": dv or "latest",
                "country_count": len(countries),
                "high_watch_countries": sum(1 for c in countries if c["watch_pct"] >= 15),
                "low_watch_countries": sum(1 for c in countries if c["watch_pct"] < 5),
            },
            "error": None,
        })

    def _get_diff(self, q):
        """跨日 diff：今日新增 / 掉榜 / 排名变化 / watch 新增。"""
        from_dv = (q.get("from") or [""])[0]
        to_dv = (q.get("to") or [""])[0]
        if from_dv in ("", "latest"):
            # 默认 from = to 之前一天
            dates = available_dates()
            if not dates:
                self._send(500, err("INTERNAL", "无可用数据日期"))
                return
            to_dv = to_dv if to_dv not in ("",) else dates[0]
            try:
                idx = dates.index(to_dv)
                from_dv = dates[idx + 1] if idx + 1 < len(dates) else to_dv
            except ValueError:
                from_dv = dates[1] if len(dates) > 1 else to_dv

        if not _is_valid_date(from_dv):
            self._send(400, err("INVALID_PARAM", "from 格式应为 YYYY-MM-DD", "from"))
            return
        if not _is_valid_date(to_dv):
            self._send(400, err("INVALID_PARAM", "to 格式应为 YYYY-MM-DD", "to"))
            return
        if from_dv not in available_dates():
            self._send(404, err("NOT_FOUND", f"from 日期无数据: {from_dv}", "from"))
            return
        if to_dv not in available_dates():
            self._send(404, err("NOT_FOUND", f"to 日期无数据: {to_dv}", "to"))
            return

        limit = 50
        lv = (q.get("limit") or [""])[0]
        if lv not in ("",):
            try:
                limit = int(lv)
                if limit < 1 or limit > 500:
                    raise ValueError()
            except ValueError:
                self._send(400, err("INVALID_PARAM", "limit 必须是 1..500 的整数", "limit"))
                return

        apps_from, meta_from, _ = load_data(from_dv)
        apps_to, meta_to, _ = load_data(to_dv)
        guard = diff_comparability(meta_from, meta_to)
        result = _build_diff(apps_from, apps_to, limit=limit)
        result["meta"] = {
            "from": from_dv, "to": to_dv,
            "from_data_date": meta_from["data_date"],
            "to_data_date": meta_to["data_date"],
            "limit": limit,
            "guard": guard,
        }
        result["guard"] = guard
        # 🔴 P0-1：采集面骤变时 set diff 的 new/dropped/rank_changes 全是伪信号。
        # 不能继续用 ok:true 把 3737 个「补采新增」交给调用方当机会。
        if not guard["comparable"]:
            e = err("NON_COMPARABLE_SNAPSHOTS",
                    f"两日采集面不可比：{guard['reason']}；请用逐日差分或剔除扩容日",
                    "from/to")
            e["data"] = {"guard": guard, "raw_summary": result["summary"]}
            e["meta"] = result["meta"]
            self._send(409, e)
            return
        self._send(200, {"ok": True, "data": result, "meta": None, "error": None})

    def _get_blue_ocean(self, q):
        """一键机会候选：上架新 + 高活跃 + 可选 watch 维度."""
        dv, e = self._resolve_date(q)
        if e:
            self._send(404 if e["error"]["code"] == "NOT_FOUND" else 400, e)
            return

        max_days = 180
        md = (q.get("max_release_days") or [""])[0]
        if md not in ("",):
            try:
                max_days = int(md)
                if max_days < 0 or max_days > 3650:
                    raise ValueError()
            except ValueError:
                self._send(400, err("INVALID_PARAM", "max_release_days 必须是 0..3650 的整数", "max_release_days"))
                return

        require_watch = (q.get("watch", [""])[0].lower() in ("1", "true", "yes", "on"))

        limit = 20
        lv = (q.get("limit") or [""])[0]
        if lv not in ("",):
            try:
                limit = int(lv)
                if limit < 1 or limit > 200:
                    raise ValueError()
            except ValueError:
                self._send(400, err("INVALID_PARAM", "limit 必须是 1..200 的整数", "limit"))
                return

        apps, meta, _ = load_data(dv)
        cands = _build_blue_ocean(apps, max_release_days=max_days,
                                    require_watch=require_watch, limit=limit)
        self._send(200, {
            "ok": True,
            "data": [_normalize(a) for a in cands],
            "meta": {
                "data_date": meta["data_date"],
                "query_data_date": dv or "latest",
                "query": {"max_release_days": max_days, "require_watch": require_watch, "limit": limit},
                "returned": len(cands),
            },
            "error": None,
        })

    def _get_blue_ocean(self, q):
        """一键机会候选：上架新 + 高活跃 + 可选 watch 维度."""
        dv, e = self._resolve_date(q)
        if e:
            self._send(404 if e["error"]["code"] == "NOT_FOUND" else 400, e)
            return

        max_days = 180
        md = (q.get("max_release_days") or [""])[0]
        if md not in ("",):
            try:
                max_days = int(md)
                if max_days < 0 or max_days > 3650:
                    raise ValueError()
            except ValueError:
                self._send(400, err("INVALID_PARAM", "max_release_days 必须是 0..3650 的整数", "max_release_days"))
                return

        require_watch = (q.get("watch", [""])[0].lower() in ("1", "true", "yes", "on"))

        limit = 20
        lv = (q.get("limit") or [""])[0]
        if lv not in ("",):
            try:
                limit = int(lv)
                if limit < 1 or limit > 200:
                    raise ValueError()
            except ValueError:
                self._send(400, err("INVALID_PARAM", "limit 必须是 1..200 的整数", "limit"))
                return

        apps, meta, _ = load_data(dv)
        cands = _build_blue_ocean(apps, max_release_days=max_days,
                                    require_watch=require_watch, limit=limit)
        self._send(200, {
            "ok": True,
            "data": [_normalize(a) for a in cands],
            "meta": {
                "data_date": meta["data_date"],
                "query_data_date": dv or "latest",
                "query": {"max_release_days": max_days, "require_watch": require_watch, "limit": limit},
                "returned": len(cands),
            },
            "error": None,
        })

    def _get_rising_stars(self, q):
        """初期机会：刚被发现 + 评论少 + 覆盖广且持续上升 / 首次上榜.

        与 /api/blue-ocean 的关键区别：
          - 排除刚上架 7 天内的"已爆新贵"（releaseDays 必须 ≥ min_release_days）
          - 排除评论样本 ≥ max_rating_count 的"已铺开" App
          - 覆盖市场数**不再作为惩罚**（批次D）：默认不设上限，
            传 max_countries=N 才启用上限。覆盖多国是**强验证信号**，不是缺点。
          - 必须有"上升信号"：今日首次上榜 OR 排名改善 ≥ 5 位
        入选的 App 在网页/Agent 看来都是"刚被发现、正在起量"的初期机会。
        """
        dv, e = self._resolve_date(q)
        if e:
            self._send(404 if e["error"]["code"] == "NOT_FOUND" else 400, e)
            return

        # 参数解析（统一 _int helper）
        def _int(k, lo, hi, default):
            v = (q.get(k) or [""])[0]
            if v == "":
                return default, None
            try:
                n = int(v)
                if n < lo or n > hi:
                    raise ValueError()
                return n, None
            except ValueError:
                return None, err("INVALID_PARAM", f"{k} 必须是 {lo}..{hi} 的整数", k)

        lookback_days, e = _int("lookback_days", 1, 60, 7)
        if e: self._send(400, e); return
        min_days, e = _int("min_release_days", 0, 3650, 14)
        if e: self._send(400, e); return
        max_days, e = _int("max_release_days", 0, 3650, 180)
        if e: self._send(400, e); return
        if max_days < min_days:
            self._send(400, err("INVALID_PARAM", "max_release_days 必须 ≥ min_release_days"))
            return
        max_rating, e = _int("max_rating_count", 0, 1000000, 2000)
        if e: self._send(400, e); return
        # 批次D：默认 **不过滤**（max_countries 缺省 = 不限）。
        # 旧默认 5 会把覆盖 6 国以上的最强信号全部丢弃（实测 12 款，含 11 国的
        # Food Hunt: Pixel Puzzle）。仍接受显式 max_countries=N 以启用上限。
        max_countries, e = _int("max_countries", 1, 50, None)
        if e: self._send(400, e); return
        limit, e = _int("limit", 1, 100, 20)
        if e: self._send(400, e); return

        def _bool(k, default=False):
            return (q.get(k, [str(default)])[0].lower() in ("1", "true", "yes", "on"))

        require_watch = _bool("watch", False)
        big_market_block = _bool("big_market_block", False)

        apps, meta, _ = load_data(dv)
        # 🔴 P0-1：显式把「今天」钉在本次 load_data 的真实 data_date 上，
        # 基线也由同一日期推导。不再让 _build_rising_stars 扫 CACHE 猜日期。
        today_date = meta["data_date"]
        try:
            today_date, lookback_date = rising_window_dates(today_date, lookback_days)
        except Exception as e:
            self._send(400, err("INVALID_PARAM",
                                f"data_date 无法推导基线日期: {e!r}", "data_date"))
            return
        cands = _build_rising_stars(apps,
                                     lookback_days=lookback_days,
                                     min_release_days=min_days,
                                     max_release_days=max_days,
                                     max_rating_count=max_rating,
                                     max_countries=max_countries,
                                     big_market_block=big_market_block,
                                     require_watch=require_watch,
                                     today_date=today_date,
                                     lookback_date=lookback_date,
                                     limit=limit)
        self._send(200, {
            "ok": True,
            "data": [_normalize(a) for a in cands],
            "meta": {
                "data_date": meta["data_date"],
                "query_data_date": dv or "latest",
                "query": {
                    "lookback_days": lookback_days,
                    "min_release_days": min_days,
                    "max_release_days": max_days,
                    "max_rating_count": max_rating,
                    "max_countries": max_countries,
                    "big_market_block": big_market_block,
                    "require_watch": require_watch,
                    "limit": limit,
                },
                "returned": len(cands),
                # 批次D：基线健康度。前端据此显示"基线日期缺失"提示，
                # 避免把"采不到历史数据"误读成"今天没有机会"。
                "baseline": dict(LAST_RISING_META),
            },
            "error": None,
        })

    def _get_app_history(self, app_id, q):
        """单个 App 的多日排名轨迹。

        🔴 2026-11-25 P1-1 线上验收发现：缺省无窗口时逐日扫**全部**采集日
           （服务器 87 天）→ 回环实测 73s，超过 MCP 默认 60s 超时，工具
           真调用直接 TimeoutError。

           支持 `?days=N` 只扫最近 N 个采集日：扫描天数与内存**同时下降**，
           不引入任何「全量历史常驻缓存」（第五次整机停摆铁律）。
           days=0 / 缺省保持原语义 = 全历史，`summary.days_observed` 仍是
           实际扫描天数，调用方可据此判断窗口是否被截断。
        """
        if not app_id.isdigit():
            self._send(400, err("INVALID_PARAM", "app_id 必须是纯数字", "app_id"))
            return
        dv = (q.get("days") or [""])[0]
        try:
            days = int(dv) if dv else 0
        except ValueError:
            self._send(400, err("INVALID_PARAM", "days 必须是整数", "days"))
            return
        if days < 0 or days > 366:
            self._send(400, err("INVALID_PARAM", "days 必须在 0..366", "days"))
            return
        all_dates = sorted(available_dates())
        dates_asc = all_dates[-days:] if days > 0 else all_dates
        window = None
        if days > 0:
            window = {"days": days,
                      "from": dates_asc[0] if dates_asc else None,
                      "to": dates_asc[-1] if dates_asc else None,
                      "available_days": len(all_dates)}
        hist = _build_app_history(app_id, dates_asc=dates_asc)
        if hist is None:
            self._send(404, err("NOT_FOUND", f"未找到该 AppID 的历史数据: {app_id}", "app_id"))
            return
        self._send(200, {
            "ok": True,
            "data": hist,
            "meta": {"available_dates": all_dates, "window": window},
            "error": None,
        })

    def _get_similar(self, q):
        """相似 App 推荐（分类 + watch + 国家重合 + 排名接近度）。"""
        app_id = (q.get("app_id") or [""])[0]
        if not app_id:
            self._send(400, err("INVALID_PARAM", "缺少 app_id 参数", "app_id"))
            return
        if not app_id.isdigit():
            self._send(400, err("INVALID_PARAM", "app_id 必须是纯数字", "app_id"))
            return

        limit = 10
        lv = (q.get("limit") or [""])[0]
        if lv not in ("",):
            try:
                limit = int(lv)
                if limit < 1 or limit > 100:
                    raise ValueError()
            except ValueError:
                self._send(400, err("INVALID_PARAM", "limit 必须是 1..100 的整数", "limit"))
                return

        dv, e = self._resolve_date(q)
        if e:
            self._send(404 if e["error"]["code"] == "NOT_FOUND" else 400, e)
            return
        apps, meta, _ = load_data(dv)
        result = _build_similar(apps, app_id, limit=limit)
        if result is None:
            self._send(404, err("NOT_FOUND", f"未找到该 AppID: {app_id}", "app_id"))
            return
        result["meta"] = {"data_date": meta["data_date"],
                           "query_data_date": dv or "latest",
                           "returned": len(result["similar"])}
        self._send(200, {"ok": True, "data": result, "meta": None, "error": None})

    def _get_trends(self, q):
        """全网周度趋势摘要。"""
        window = 7
        wv = (q.get("window") or [""])[0]
        if wv not in ("",):
            try:
                window = int(wv)
                if window < 1 or window > 365:
                    raise ValueError()
            except ValueError:
                self._send(400, err("INVALID_PARAM", "window 必须是 1..365 的整数", "window"))
                return
        trends = _build_trends(window_days=window)
        if trends is None:
            self._send(500, err("INTERNAL", "无可用数据日期"))
            return
        self._send(200, {
            "ok": True,
            "data": trends,
            "meta": {"available_dates": available_dates(), "window_days": window},
            "error": None,
        })

    def _get_raw(self, q):
        dv, e = self._resolve_date(q)
        if e:
            self._send(404 if e["error"]["code"] == "NOT_FOUND" else 400, e)
            return
        # 🔴🔴 11-29：只有**需要上榜维度**的过滤才带 chart stats。
        #   chart stats 的构建（build_history 全量扫 6764 快照）额外吃 68MB
        #   且耗时 20 秒；不带它的普通 /api/raw 查询完全不需要。
        #   new_kind（first/market/seg/reentry）与 new_today/new_week 等过滤
        #   都依赖上榜维度 → 只有这些参数存在时才要 chart stats。
        _needs_cs = any(k in q for k in ("new_kind", "new_today", "new_week",
                                         "new_recent", "max_chart_days"))
        apps, meta, _ = load_data(dv, with_chart_stats=_needs_cs)

        # ---- 参数解析 + 校验 ----
        p = {}
        def get(name, default=None):
            v = q.get(name)
            return v[0] if v else default

        chart = get("chart", "all")
        if chart not in ("all", "free", "paid", "grossing"):
            self._send(400, err("INVALID_PARAM", "chart 必须是 all|free|paid|grossing", "chart"))
            return
        game = get("game", "all")
        if game not in ("all", "game", "nongame"):
            self._send(400, err("INVALID_PARAM", "game 必须是 all|game|nongame", "game"))
            return

        countries = []
        cval = get("countries")
        if cval:
            valid = {c[0] for c in feed.COUNTRIES}
            for c in cval.split(","):
                c = c.strip().lower()
                if c and c not in valid:
                    self._send(400, err("INVALID_PARAM", f"未知国家代码: {c}", "countries"))
                    return
                if c:
                    countries.append(c)

        category = (get("category") or "").strip().lower()

        max_days = None
        md = get("max_release_days")
        if md not in (None, ""):
            try:
                max_days = int(md)
                if max_days < 0:
                    raise ValueError()
            except ValueError:
                self._send(400, err("INVALID_PARAM", "max_release_days 必须是非负整数", "max_release_days"))
                return

        # 🔴 11-21：上榜天数上限（进入我方榜单至今）—— 与上架天数是两个独立维度
        max_chart_days = None
        mcd = get("max_chart_days")
        if mcd not in (None, ""):
            try:
                max_chart_days = int(mcd)
                if max_chart_days < 0:
                    raise ValueError()
            except ValueError:
                self._send(400, err("INVALID_PARAM", "max_chart_days 必须是非负整数", "max_chart_days"))
                return

        def as_bool(name):
            v = (get(name) or "").lower()
            return v in ("1", "true", "yes", "on")
        new_today = as_bool("new_today")
        new_week = as_bool("new_week")
        new_recent = as_bool("new_recent")
        # 🔴 11-22：四粒度「新进榜」筛选参数（互斥，一次只能选一个）
        #   first   = 全球首次上榜（从未在任何国家任何榜出现过）
        #   market  = 新市场首登（首次进入某个国家，该国段此前采过 → 可信）
        #   seg     = 段级首登（首次进入某国某榜型）
        #   reentry = 回归榜（此前进过，今天掉榜后重新进榜）
        # 🔴 为什么需要它：旧的 new_today 判据是「连续在榜段起点=今天」，
        #   它把「掉榜后回归」也算成新进 —— 语义与用户的「新进」理解不符。
        new_kind = (get("new_kind") or "all").lower()
        if new_kind not in ("all", "first", "market", "seg", "reentry"):
            self._send(400, err("INVALID_PARAM",
                                "new_kind 必须是 all|first|market|seg|reentry", "new_kind"))
            return

        # watch 支持筛选：all(默认) | yes(支持) | no(不支持)
        watch = (get("watch") or "all").lower()
        if watch not in ("all", "yes", "no", "1", "0"):
            self._send(400, err("INVALID_PARAM", "watch 必须是 all|yes|no", "watch"))
            return
        # 归一化 yes/no
        if watch == "1": watch = "yes"
        if watch == "0": watch = "no"

        min_rank, max_rank = 1, 100
        for name, tgt in (("min_rank", "min_rank"), ("max_rank", "max_rank")):
            v = get(name)
            if v not in (None, ""):
                try:
                    val = int(v)
                    if val < 1 or val > 100:
                        raise ValueError()
                except ValueError:
                    self._send(400, err("INVALID_PARAM", f"{name} 必须是 1..100 的整数", name))
                    return
                if name == "min_rank":
                    min_rank = val
                else:
                    max_rank = val
        if min_rank > max_rank:
            self._send(400, err("INVALID_PARAM", "min_rank 不能大于 max_rank", "min_rank"))
            return

        search = (get("search") or "").strip().lower()

        sort = get("sort", "bestRank")
        if sort not in ("bestRank", "releaseDays", "chartDays", "name", "rank"):
            self._send(400, err("INVALID_PARAM", "sort 必须是 bestRank|releaseDays|chartDays|name", "sort"))
            return
        order = get("order", "asc")
        if order not in ("asc", "desc"):
            self._send(400, err("INVALID_PARAM", "order 必须是 asc|desc", "order"))
            return

        limit = 200
        lv = get("limit")
        if lv not in (None, ""):
            try:
                limit = int(lv)
                if limit < 1 or limit > 2000:
                    raise ValueError()
            except ValueError:
                self._send(400, err("INVALID_PARAM", "limit 必须是 1..2000 的整数", "limit"))
                return
        offset = 0
        ov = get("offset")
        if ov not in (None, ""):
            try:
                offset = int(ov)
                if offset < 0:
                    raise ValueError()
            except ValueError:
                self._send(400, err("INVALID_PARAM", "offset 必须是非负整数", "offset"))
                return

        # ---- 过滤 ----
        rows = []
        for a in apps:
            if chart != "all" and chart not in a["charts"]:
                continue
            if game == "game" and not a["isGame"]:
                continue
            if game == "nongame" and a["isGame"]:
                continue
            if max_days is not None and not (a["releaseDays"] is not None and a["releaseDays"] <= max_days):
                continue
            # 🔴 11-21：上榜天数上限（进入我方榜单至今）—— 与上架天数是两个维度
            if max_chart_days is not None:
                _cd = a.get("chartDays")
                if _cd is None or _cd > max_chart_days:
                    continue
            # 🔴 11-21 语义修正：new_today / new_week 原本筛的是 releaseDays≤1/≤7
            #    （那是「刚上架」不是「新上榜」）。现改为按上榜轨迹的连续在榜天数判定。
            if new_today and not a.get("chartEnteredToday"):
                continue
            if new_week and not a.get("chartEnteredWeek"):
                continue
            if new_recent and not a["recentRelease"]:
                continue
            # 🔴 11-22：四粒度新进榜（语义精确版）
            if new_kind == "first" and not a.get("chartFirstToday"):
                continue
            if new_kind == "market" and not a.get("marketFirstCount"):
                continue
            if new_kind == "seg" and not a.get("segFirstCount"):
                continue
            if new_kind == "reentry" and not a.get("chartReentryToday"):
                continue
            if countries and not any(c in a["countries"] for c in countries):
                continue
            if watch == "yes" and not a.get("isWatch"):
                continue
            if watch == "no" and a.get("isWatch"):
                continue
            if category and category not in (a["category"] or "").lower():
                continue
            if a["bestRank"] < min_rank or a["bestRank"] > max_rank:
                continue
            if search:
                hay = ((a["name"] or "") + " " + (a["developer"] or "")).lower()
                if search not in hay:
                    continue
            rows.append(a)

        # ---- 排序 ----
        def sortkey(a):
            if sort == "releaseDays":
                return (a["releaseDays"] if a["releaseDays"] is not None else 10**9)
            if sort == "chartDays":
                # 🔴 11-21：按上榜天数排序（进入我方榜单至今）—— 选品视角的排序
                return (a.get("chartDays") if a.get("chartDays") is not None else 10**9)
            if sort == "name":
                return a["name"] or ""
            return a["bestRank"]
        rows.sort(key=sortkey, reverse=(order == "desc"))

        total = len(rows)
        page = rows[offset:offset + limit]
        meta = {
            "data_date": meta["data_date"],
            "query_data_date": dv or "latest",
            "query": {
                "chart": chart, "game": game,
                "countries": countries or "all", "category": category or None,
                "max_release_days": max_days, "new_today": new_today,
                "new_week": new_week, "new_recent": new_recent,
                "new_kind": new_kind,
                "max_chart_days": max_chart_days,
                "watch": watch,
                "min_rank": min_rank, "max_rank": max_rank, "search": search or None,
                "sort": sort, "order": order,
            },
            "total_matched": total,
            "returned": len(page),
            "offset": offset,
            "limit": limit,
        }
        self._send(200, {"ok": True, "data": page, "meta": meta, "error": None})

    def _get_raw_one(self, q, app_id):
        dv, e = self._resolve_date(q)
        if e:
            self._send(404 if e["error"]["code"] == "NOT_FOUND" else 400, e)
            return
        apps, meta, _ = load_data(dv)
        found = next((a for a in apps if a["id"] == app_id), None)
        if not found:
            self._send(404, err("NOT_FOUND", f"未找到 App: {app_id}", "app_id"))
            return
        self._send(200, {"ok": True, "data": found,
                         "meta": {"data_date": meta["data_date"], "query_data_date": dv or "latest"},
                         "error": None})


def _is_valid_date(s):
    try:
        datetime.datetime.strptime(s, "%Y-%m-%d")
        return True
    except Exception:
        return False


def main():
    ap = argparse.ArgumentParser(description="App Store 多市场原始数据 API")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--key", default=None, help="覆盖默认 API Key（也可设环境变量 APPSTORE_API_KEY）")
    args = ap.parse_args()

    if args.key:
        global API_KEYS
        API_KEYS = {args.key}
        print(f"[api] 使用命令行指定的 Key（仅本次进程有效）")

    # 先绑定端口：端口争夺属于致命错误，必须立刻暴露。
    # 【重要】旧顺序是先做全量缓存预热（读入全部快照并聚合）再 bind，
    # 导致 8080 被占用时 systemd 每 5 秒白跑一遍全量聚合后才失败退出，
    # 单核 CPU 被反复打满（2026-09-28 实测累计 95006 轮）。
    try:
        srv = ThreadingHTTPServer((args.host, args.port), Handler)
    except OSError as e:
        print("[api] 致命错误：无法监听 {}:{} -> {}".format(args.host, args.port, e), file=sys.stderr)
        sys.exit(2)
    print(f"[api] 监听 http://{args.host}:{args.port}")

    # 预热缓存（latest）
    # 🔴🔴 11-29：预热**不带 chart stats**。
    #   实测：带 chart stats 的预热把进程推到 351MB（MemoryHigh=360M 只剩 9MB）
    #   → 之后任何一次真实构建都会被 _memory_headroom_ok 拒绝（500）
    #   → API 变成「一直拒绝服务」。
    #   不带 chart stats 的预热约 160MB（build_apps 不含 build_history）
    #   → 留出 200MB 给后续的 chart stats 构建。
    #   🔴 /api/raw 的 new_kind 过滤依赖 chart stats → 那时才按需补算
    #   （用 "latest|nochartstats" 之外的独立键，不污染主缓存）。
    try:
        load_data(None, with_chart_stats=False)
        print(f"[api] 内存缓存预热完成（轻量，无 chart stats），可用数据日期：{available_dates()}")
    except Exception as e:
        print(f"[api] 预热警告：{e}")
    print(f"[api] 端点：/api/health /api/meta /api/segments /api/categories /api/countries /api/blue-ocean /api/diff /api/trends /api/similar /api/app/<id>/history /api/raw /api/raw/<id>  (POST /api/reload 需管理员 Key)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[api] 已停止")


if __name__ == "__main__":
    main()
