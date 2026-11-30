#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""最近 7/10 天「新涌现机会」扫描（游戏 + 非游戏）。

🔴🔴 口径铁律（11-25 定案，写代码前先读）
─────────────────────────────────────────────────────────────
1. **不能用跨日 set diff** 判「新涌现」。
   11-18 快照只覆盖 17 国，11-25 覆盖 63 国 → set diff 会把 3044 个
   「老 App 只是这次被采到」误判成新涌现。采集扩容是伪信号源。
   → 唯一正确口径：按 `chartFirst`（首登日）落在窗口内来取。

2. **必须剔除采集扩容日**。
   2026-11-21 当天 chartFirst=1486 个，全是扩容伪首现（当天 63 国全量首次入档）。
   → 窗口内若有扩容日，剔除该日的整批 first 记录。

3. **四粒度互斥，不能混用**：
   first（全球首次）/ market（新市场首登）/ seg（段级首登）/ reentry（回归榜）。
   「新涌现的机会」= 在新市场/新榜段首登 + 站住了 + 扩散开，
   不是「今天第一次出现在榜上」。

4. **真机会的判定 = 生产口径**，不是本脚本自创：
   生产门槛在 true_opportunity.py：MIN_LIVE_NCC=3 / MIN_SEEN_DAYS=3
   / BIG_EFF_MAX=10 / BIG_SEEN_DAYS=7。本脚本复用同一批常量，避免两套口径。

5. **榜单类型权重**（11-25 回测定案）：free 1.00 / grossing 0.90 / paid 0.85。
   加权名次 = min( 各榜名次 / 该榜权重 )。
   → 付费榜不剔除（唯一「用户愿意掏钱」信号），但名次折算后不再顶格。

🔴🔴 6. R2（11-26 整改）：kinds 被新鲜度闸门清空 → 必须整行剔除。
   旧代码 `kinds.discard("market")` 后无条件 `rows.append(ev)`，
   于是 chartDays=93 的老品（market 命中被清掉、又无 first 命中）
   以空 kinds 身份留在候选池，绕过了整道闸门。
   实测 Blitzer.de PRO 正是这样入池并霸榜。现在 `if not kinds: continue`。
   剔除数写进产物 `skippedEmptyKinds`，漏斗可对账。

数据源：与 MCP 工具 `query_charts` 完全同源（同一 REST /api/raw、同一 Bearer、
同一参数语义）。MCP 工具受上下文窗口限制无法一次拉 10 天，本脚本等价替代。

用法:
  python3 scan_new_emergence.py --days 10
  # 默认输出站点根目录 emergence_scan.json，不再写 /tmp
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import market_tiers  # noqa: E402
import opportunity_contract as contract  # noqa: E402


def maybe_install_mem_guard(limit_mb=1200):
    """🔴 服务器侧常驻 cron 必须自带内存自尽护栏。

    10:15 的每日扫描要逐日拉 10 天 × 189 段快照；整机 2G 内存，
    外挂 watchdog 在「整机用户态僵死」时自己都拿不到时间片。
    只装进程内护栏（RLIMIT_AS + RSS 守护线程 + os._exit）。
    本机开发目录不是 /www/wwwroot/opening → 不装，避免 RLIMIT_AS 干扰调试。
    """
    if not os.path.isdir("/www/wwwroot/opening"):
        return False
    import mem_guard
    mem_guard.install(limit_mb=limit_mb)
    return True


maybe_install_mem_guard()

API_BASE = os.environ.get("APPSTORE_API_BASE", "https://opening.yan.pub").rstrip("/")
API_KEY = os.environ.get("APPSTORE_API_KEY", "")
# 🔴 P0-3：服务器回环访问时用 APPSTORE_API_HOST 指定 nginx 虚拟主机，
# 并显式禁用代理，避免公网 Cloudflare / 环境 HTTP_PROXY 干扰 cron。
API_HOST = os.environ.get("APPSTORE_API_HOST", "").strip()
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
HTTP_TIMEOUT = 180
# 🔴 11-29：API 重试参数。
#    冷启动（API 刚被 OOM kill 重启）实测首次请求 17.46 秒 → 单次 180s 超时够用，
#    但若 API 正在重启窗口内则可能直接连接失败 → 需要重试 + 退避。
#    退避 20/40/60 秒，覆盖 systemd RestartSec=5 + 冷启动 17s 的窗口。
API_RETRY = 4
API_RETRY_WAIT = 20
DEFAULT_OUT = os.path.join(BASE, "emergence_scan.json")

# 🔴 P1-2：生产门槛与扩容日改从「口径唯一出处」转引，不再在本文件另写一份。
#    真机会页 / 新涌现扫描 / 轨迹模块三处曾经各写一遍，改一处忘另一处会
#    直接造成同名指标两页不一致。
MIN_LIVE_NCC = contract.MIN_LIVE_NCC      # 当日在榜国家数
MIN_SEEN_DAYS = contract.MIN_SEEN_DAYS   # 在榜天数
BIG_EFF_MAX = contract.BIG_EFF_MAX       # 大市场直通：等效名次上限
BIG_SEEN_DAYS = contract.BIG_SEEN_DAYS   # 大市场直通：在榜天数
COLLECTION_EXPANSION_DAYS = set(contract.EXPANSION_DAYS)
NEW_RELEASE_DAYS = contract.NEW_RELEASE_DAYS

# 🔴🔴 「新市场首登」的可信度门槛（11-25 实测发现）
#   问题：11-22 起 63 国全量采集生效后，`marketFirstToday`（该国此前没采到过
#        → 视为新市场首登）会把**所有历史老品一次性触发**。
#        实测 2026-11-25 单日 market 命中 883 个非游戏，其中含
#        WhatsApp / GTA / Duolingo / Fortnite / Suno 等全球级产品，
#        它们的 chartDays 高达 91-93 天（= 采集历史全量）。
#        → 判据：**chartDays（累计在榜天数）必须接近 0**，才可能是真首登。
#        chartDays 远大于窗口长度 = 这个「首登」是补采造成的，不是真扩散。
#   口径：见 market_kind_trusted() —— chartDays ≤ MARKET_FRESH_MAX（窗口内新进），
#         或 chartDays ≥ MARKET_FRESH_RATIO × releaseDays（上架后一直在榜的新品）。
MARKET_FRESH_MAX = contract.MARKET_FRESH_MAX   # ≈ 窗口长度（10 天）——超过就是老品补采
# 🔴 market 粒度的第二条可信路径：上架后一直在榜的新品（chartDays ≈ releaseDays）。
#    判据与数据依据见 opportunity_contract.MARKET_FRESH_RATIO 上方注释。
MARKET_FRESH_RATIO = contract.MARKET_FRESH_RATIO
MARKET_FRESH_REL_MAX = contract.MARKET_FRESH_REL_MAX


def market_kind_trusted(chart_days, release_days) -> bool:
    """market 粒度是否可信（纯函数，可单测）。

    两条路径任一成立即可：
      ① chartDays ≤ MARKET_FRESH_MAX            窗口内新进（原规则）
      ② chartDays ≥ RATIO × releaseDays         上架以来至少一半时间在榜
         且 releaseDays ≤ REL_MAX                （安全阀：只对一年内的产品生效）

    🔴 ② 救的是「上架后一直在榜的新品」：它们的 chartDays 随上架天数增长，
       会被 ① 误杀。老品的 chartDays 被采集历史长度封顶，ratio 天然 <0.5，
       所以 ② 在结构上放不进补采老品。
    🔴 releaseDays 未知/非正数 → 只能走 ①（不凭空认定可信）。
    """
    if chart_days <= MARKET_FRESH_MAX:
        return True
    if not isinstance(release_days, (int, float)) or release_days <= 0:
        return False
    if release_days > MARKET_FRESH_REL_MAX:
        return False
    return chart_days >= MARKET_FRESH_RATIO * release_days


def _api_key() -> str:
    """取 API Key：环境变量优先，其次 api_keys.txt 第一行有效 key。

    🔴 必须逐行读并跳过 ``#`` 注释/空行（与 api_server._load_keys、
    mcp_server._load_key 口径一致）。整文件 .strip() 会把中文说明行拼进
    Authorization header，urllib 在 latin-1 编码时直接抛
    UnicodeEncodeError，且错误点离真正原因很远。
    """
    global API_KEY
    if API_KEY:
        return API_KEY
    p = os.path.join(BASE, "api_keys.txt")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.lower().startswith("admin:"):
                    line = line.split(":", 1)[1].strip()
                if line:
                    API_KEY = line
                    break
    if not API_KEY:
        raise SystemExit("未配置 API Key：设 APPSTORE_API_KEY 或放 api_keys.txt")
    bad = [c for c in API_KEY if ord(c) > 127 or ord(c) < 32]
    if bad:
        raise SystemExit(
            "API Key 含非 ASCII/控制字符，疑似读进了注释行；"
            "检查 api_keys.txt 首行是否为 '#' 注释")
    return API_KEY


def api(path: str, params: dict | None = None) -> list:
    """请求 API，带重试。

    🔴🔴 11-29 加重试：API 可能因为刚被 OOM kill 重启而处于冷启动状态
       （实测首次请求 17.46 秒），或撞上 nginx 504 / 连接重置。
       一次失败就让整条 emergence 链路挂掉 → 11-29 实际发生（10:15 撞 504）。
    🔴 只重试**瞬时错误**（超时 / 5xx / 连接错误），不重试 4xx（参数错重试也没用）。
    🔴 退避要够长：冷启动要 17 秒 → 每次重试等 20/40/60 秒，共 3 次。
    """
    url = API_BASE + path
    if params:
        clean = {k: v for k, v in params.items() if v not in (None, "", [], 0)}
        if clean:
            url += "?" + urllib.parse.urlencode(clean, doseq=True)
    headers = {
        "Authorization": f"Bearer {_api_key()}",
        "Accept": "application/json",
        "User-Agent": "appstore-tracker-scan/1.0",
    }
    if API_HOST:
        headers["Host"] = API_HOST
    last_err = None
    for attempt in range(API_RETRY):
        req = urllib.request.Request(url, headers=headers)
        try:
            with _OPENER.open(req, timeout=HTTP_TIMEOUT) as r:
                payload = json.loads(r.read().decode("utf-8"))
            if isinstance(payload, dict):
                if not payload.get("ok", True):
                    raise RuntimeError(f"API 错误：{payload.get('error')}")
                return payload.get("data")
            return payload
        except urllib.error.HTTPError as e:
            last_err = e
            # 🔴 4xx 是请求本身有问题，重试无意义 → 直接抛
            if 400 <= e.code < 500:
                raise
        except Exception as e:
            last_err = e
        if attempt < API_RETRY - 1:
            wait = API_RETRY_WAIT * (attempt + 1)
            print(f"    ! API 请求失败（{type(last_err).__name__}: {last_err}）"
                  f"→ {wait}s 后重试 [{attempt+1}/{API_RETRY-1}]", flush=True)
            time.sleep(wait)
    raise RuntimeError(f"API 请求 {path} 连续 {API_RETRY} 次失败：{last_err}")


def fetch_meta() -> dict:
    return api("/api/meta")


def fetch_day(data_date: str, game: str, new_kind: str = "first", limit: int = 2000) -> list:
    """拉某天某类的新进榜 App（原始完整字段，含 appear）。

    🔴 new_kind 语义：
       first   = 全球首次上榜（chartFirstToday）
       market  = 新市场首登（marketFirstToday）
       seg     = 段级首登（segFirstToday）
       reentry = 回归榜（chartReentryToday）
    四者互斥。「新涌现」必须双口径扫 first + market：
       只扫 first 会漏掉「先在小国上榜、这周才进美国榜」的老品；
       只扫 market 会漏掉「这周才第一次出现在任何榜上」的新品。

    🔴🔴 11-29：默认走**本地快照**（不再打 API）。
       事故背景：走 API 时，窗口内 10 天各自要在 api_server 进程里全量构建
       （build_apps 100MB + build_history 68MB）→ 撞 MemoryHigh → 线程卡 D 状态
       → API 整体假死 → emergence 整条链路 504 失败（11-29 实际发生）。
       本地直读：0.3s / 63MB，且不受 /api/raw limit=2000 截断影响。
       需要打 API 时用 --api 开关（回退路径）。
    """
    if USE_LOCAL:
        return _fetch_day_local(data_date, game, new_kind)
    return api("/api/raw", {
        "game": game,
        "new_kind": new_kind,
        "data_date": data_date,
        "limit": limit,
    }) or []


# 🔴 11-29：本地模式开关（默认本地；--api 走旧路径）。
USE_LOCAL = os.environ.get("SCAN_USE_LOCAL", "1") not in ("0", "false", "no")
_LOCAL_SRC = None
_LOCAL_HIST = None
# 🔴 11-30：元数据 lookup 的日期（= 窗口末日 = 最新数据日）。
#    整个窗口共用同一份 lookup → price/评分的口径在窗口内一致。
_META_DATE = None


def _local_source():
    """惰性创建本地数据源（进程内复用）。"""
    global _LOCAL_SRC
    if _LOCAL_SRC is None:
        import local_chart_source as LCS
        _LOCAL_SRC = LCS.LocalChartSource()
    return _LOCAL_SRC


def _local_history():
    """🔴 build_history 只算一次，窗口内所有天复用（20s → 20s，不是 10×20s）。

    返回 (hist, segs, mfirst, sfirst, cdays)。
    """
    global _LOCAL_HIST
    if _LOCAL_HIST is None:
        import generate_raw as rawmod
        hist, segs, mfirst, sfirst = rawmod.build_history(with_segs=True,
                                                          with_market=True)
        cdays = rawmod.collect_calendar(rawmod.DATA)
        _LOCAL_HIST = (hist, segs, mfirst, sfirst, cdays)
    return _LOCAL_HIST


def _fetch_day_local(data_date: str, game: str, new_kind: str) -> list:
    """本地版 fetch_day：读快照 → 补 metadata → 补上榜维度 → 按 new_kind 过滤。"""
    import generate_raw as rawmod
    src = _local_source()
    # 🔴 11-30：元数据统一取**最新**一份 lookup（_META_DATE），
    #    不按在榜日期取 —— price/评分是 App 属性，不是时序数据。
    #    否则窗口内「老」App 会拿到它首次进榜那天的 lookup → 旧（漂移）币种。
    by_app = src.day_apps(data_date, meta_date=_META_DATE)
    if not by_app:
        return []
    # 补「上榜」维度（chartFirstToday / marketFirstCount / chartDays …）
    hist, segs, mfirst, sfirst, cdays = _local_history()
    rawmod.compute_chart_stats(hist, list(by_app.values()), data_date,
                               cdays, segs, mfirst, sfirst)
    # 按 game + new_kind 过滤（与 API 路径同判据）
    out = []
    for a in by_app.values():
        if game == "game" and not a.get("isGame"):
            continue
        if game == "nongame" and a.get("isGame"):
            continue
        if new_kind == "first" and not a.get("chartFirstToday"):
            continue
        if new_kind == "market" and not a.get("marketFirstCount"):
            continue
        if new_kind == "seg" and not a.get("segFirstCount"):
            continue
        if new_kind == "reentry" and not a.get("chartReentryToday"):
            continue
        out.append(a)
    return out


def big_countries() -> set:
    """T0 + T1 = 大市场集合（market_tiers 唯一出处）。

    🔴 TIERS[i]["ccs"] 是 dict（cc → 权重），不是 set → 必须取 .keys()。
    """
    t = market_tiers.TIERS
    big = set(t[0]["ccs"].keys()) | set(t[1]["ccs"].keys())
    return big


def weighted_best(appear: list) -> tuple:
    """从 appear 算加权名次 wBest + 原始 bestRank + 各榜名次。

    🔴 正确口径：分榜型取该榜内最小名次 → 各自除以该榜权重 → 再取 min。
    🔴 错误口径（已否决）：先 min(所有名次) 再乘权重 → 「小池塘第一名」伪装头部。
    """
    cc_rank_by_chart: dict = {}
    raw_best = 999
    for ap in appear or []:
        cc = ap.get("c")
        rk = ap.get("rank")
        typ = ap.get("t")
        if not cc or not isinstance(rk, int) or rk <= 0:
            continue
        if rk < raw_best:
            raw_best = rk
        if typ:
            d = cc_rank_by_chart.setdefault(typ, {})
            if cc not in d or rk < d[cc]:
                d[cc] = rk
    w_best = market_tiers.weighted_best_rank(cc_rank_by_chart)
    return w_best, (raw_best if raw_best < 999 else 999), cc_rank_by_chart


def evaluate(rec: dict, big: set) -> dict:
    """对单个 App 打分 + 判定是否过生产门槛。

    🔴 输入是精简记录（含累积的 _seg 段名次表），不依赖原始 appear。
    """
    seg = rec.get("_seg") or {}
    live = rec.get("_live") or {}      # 🔴 当日在榜（窗口最后一天）
    cc_rank_by_chart: dict = {}
    raw_best = 999
    for key, rk in seg.items():
        typ, cc = key.split("|", 1)
        if rk < raw_best:
            raw_best = rk
        d = cc_rank_by_chart.setdefault(typ, {})
        if cc not in d or rk < d[cc]:
            d[cc] = rk
    # 🔴 加权名次（榜单类型权重：free 1.00 / grossing 0.90 / paid 0.85）
    w_best = market_tiers.weighted_best_rank(cc_rank_by_chart)
    # 当日等效名次（只用当日在榜数据）
    live_by_chart: dict = {}
    for key, rk in live.items():
        typ, cc = key.split("|", 1)
        d = live_by_chart.setdefault(typ, {})
        if cc not in d or rk < d[cc]:
            d[cc] = rk
    w_live = market_tiers.weighted_best_rank(live_by_chart)

    # 🔴 当日在榜国家数（生产口径，MEMORY 铁律：必须用当日，不能用窗口累计）
    live_ccs = {k.split("|", 1)[1] for k in live}
    live_ncc = len(live_ccs)
    # 窗口内累计覆盖国家数（扩散面参考，≠ 当日在榜）
    spread_ncc = len({k.split("|", 1)[1] for k in seg})

    seen_days = rec.get("chartDays") or 0
    streak = rec.get("streakDays") or 0

    big_hits = sorted(live_ccs & big)
    # 🔴 大市场等效名次：只看**当日在榜**的大市场国家名次（生产口径）
    big_rank = 999
    for typ, ranks in live_by_chart.items():
        w = market_tiers.chart_weight(typ)
        for cc, rk in ranks.items():
            if cc in big and rk / w < big_rank:
                big_rank = rk / w

    pass_breadth = live_ncc >= MIN_LIVE_NCC and seen_days >= MIN_SEEN_DAYS
    pass_big = bool(big_hits) and big_rank <= BIG_EFF_MAX and seen_days >= BIG_SEEN_DAYS
    return {
        "id": rec.get("id"),
        "name": rec.get("name"),
        "developer": rec.get("developer"),
        "category": rec.get("category"),
        "isGame": rec.get("isGame"),
        "isWatch": rec.get("isWatch"),
        "releaseDate": rec.get("releaseDate"),
        "releaseDays": rec.get("releaseDays"),
        "charts": rec.get("charts"),
        "chartFirst": rec.get("chartFirst"),
        "chartDays": seen_days,
        "streakDays": streak,
        "rawBest": raw_best,
        "wBest": round(w_best, 2),
        "wLive": round(w_live, 2),
        "liveNcc": live_ncc,
        "spreadNcc": spread_ncc,
        "bigHits": big_hits,
        "bigRank": round(big_rank, 2) if big_rank < 999 else None,
        "ccRankByChart": cc_rank_by_chart,
        "rating": rec.get("rating"),
        "ratingCount": rec.get("ratingCount"),
        "price": rec.get("price"),
        # 🔴🔴 11-30：币种必须一起传下去！下游蓝海带要用它判断
        #    「这是美元价还是本币价」——只有 price 数值时无法区分。
        #    （11-30 实测：只传 price → 主池 33 行全部没有币种 → 判据失效）
        "priceCurrency": rec.get("priceCurrency"),
        "priceLocalPrice": rec.get("priceLocalPrice"),
        "formattedPrice": rec.get("formattedPrice"),
        "passBreadth": pass_breadth,
        "passBig": pass_big,
        "pass": pass_breadth or pass_big,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=10)
    ap.add_argument("--kinds", default="first,market")
    ap.add_argument("--out", default=DEFAULT_OUT)
    args = ap.parse_args()

    meta = fetch_meta()
    dates = meta.get("available_dates") or []
    if not dates:
        raise SystemExit("meta 无 available_dates")
    latest = meta.get("data_date")
    all_dates = sorted(dates)
    # 窗口 = 以最新数据日为终点往前 days 天
    end = date.fromisoformat(latest)
    window = [(end - timedelta(days=i)).isoformat() for i in range(args.days)]
    window = sorted(d for d in window if d in all_dates)
    kinds = [k.strip() for k in args.kinds.split(",") if k.strip()]

    # 🔴 11-30：元数据 lookup 统一用最新数据日的那一份（整个窗口共用）。
    #    price/评分是 App 属性，不该随在榜日期变；旧实现按日取 lookup →
    #    窗口内老 App 拿到的是「它首次进榜那天」的旧（币种漂移）数据。
    global _META_DATE
    _META_DATE = latest

    big = big_countries()
    print(f"数据日 {latest}｜窗口 {window[0]} ~ {window[-1]}（{len(window)} 天）｜"
          f"大市场 {len(big)} 国｜粒度 {kinds}")

    raw: dict = {}          # app_id -> 精简判定记录（🔴 不驻留原始 app 对象）
    day_stats: list = []
    for d in window:
        for kind in kinds:
            for game in ("game", "nongame"):
                apps = fetch_day(d, game, kind)
                expanded = d in COLLECTION_EXPANSION_DAYS
                n_exp = 0
                for a in apps:
                    if expanded:
                        n_exp += 1
                        continue
                    aid = a.get("id")
                    if not aid:
                        continue
                    # 🔴 内存铁律：只保留判定必需字段，立刻丢弃原始对象。
                    #    10 天窗口原始对象累积会达 GB 级 → 被 OOM killer 秒杀。
                    rec = raw.get(aid)
                    if rec is None:
                        rec = raw[aid] = {
                            "name": a.get("name"),
                            "developer": a.get("developer"),
                            "category": a.get("category"),
                            "isGame": bool(a.get("isGame")),
                            "isWatch": bool(a.get("isWatch")),
                            "releaseDate": a.get("releaseDate"),
                            "releaseDays": a.get("releaseDays"),
                            "charts": a.get("charts"),
                            "chartFirst": a.get("chartFirst"),
                            "chartDays": a.get("chartDays") or 0,
                            "streakDays": a.get("streakDays") or 0,
                            "rating": a.get("rating"),
                            "ratingCount": a.get("ratingCount"),
                            "price": a.get("price"),
                            # 🔴 11-30：币种跟着 price 一起传（下游蓝海带判据要用）
                            "priceCurrency": a.get("priceCurrency"),
                            "priceLocalPrice": a.get("priceLocalPrice"),
                            "formattedPrice": a.get("formattedPrice"),
                            # appear 逐段累计（同名段取更小名次）
                            "_seg": {},
                            "dates": [],
                            "kinds": set(),
                        }
                    else:
                        # 后续天数若数据更全，向上补齐
                        for k in ("chartDays", "streakDays"):
                            v = a.get(k) or 0
                            if v > rec[k]:
                                rec[k] = v
                        if not rec.get("chartFirst"):
                            rec["chartFirst"] = a.get("chartFirst")
                        if not rec.get("isWatch"):
                            rec["isWatch"] = bool(a.get("isWatch"))
                    rec["dates"].append(d)
                    rec["kinds"].add(kind)
                    # 🔴🔴 累计各段名次（跨天取每段最小名次）——用于「历史最佳表现」
                    #    ⚠️ 这个累计值**不能**当当日在榜国家数用（MEMORY 铁律：
                    #    真机会页口径 = 当日在榜）。当日在榜数用 _live 单独维护。
                    seg = rec["_seg"]
                    for ap in (a.get("appear") or []):
                        cc = ap.get("c")
                        rk = ap.get("rank")
                        typ = ap.get("t")
                        if not cc or not isinstance(rk, int) or rk <= 0:
                            continue
                        key = f"{typ}|{cc}"
                        cur = seg.get(key)
                        if cur is None or rk < cur:
                            seg[key] = rk
                    # 🔴 当日在榜：只取**最新一天**（data_date = 窗口末日）的 appear
                    #    每天覆盖 _live，最终留下窗口最后一天的当日真实在榜。
                    if d == window[-1]:
                        live: dict = {}
                        for ap in (a.get("appear") or []):
                            cc = ap.get("c")
                            rk = ap.get("rank")
                            typ = ap.get("t")
                            if not cc or not isinstance(rk, int) or rk <= 0:
                                continue
                            key = f"{typ}|{cc}"
                            cur = live.get(key)
                            if cur is None or rk < cur:
                                live[key] = rk
                        rec["_live"] = live
                day_stats.append({
                    "date": d, "kind": kind, "game": game, "raw": len(apps),
                    "excluded": n_exp if expanded else 0,
                })
                print(f"  {d} {kind:7s} {game:8s} n={len(apps):5d}"
                      + (f"  （扩容日整批剔除 {n_exp}）" if expanded else ""))
                del apps  # 🔴 立刻释放当日列表
    rows = []
    skipped_empty_kinds = 0   # 🔴 R2：kinds 被新鲜度闸门清空后剔除的数量
    for aid, rec in raw.items():
        rec["id"] = aid
        ev = evaluate(rec, big)
        ev["firstDates"] = sorted(set(rec["dates"]))
        ev["nFirstDays"] = len(set(rec["dates"]))
        kinds = set(rec["kinds"])
        # 🔴 market 粒度必须过「新鲜度」门槛，否则老品补采会伪装成新涌现。
        #    first 粒度天然干净（chartFirstToday 要求从未在任何国上榜），
        #    但仍记录 chartDays 供人工复核。
        # 🔴 11-26：判据抽成 market_kind_trusted()——原「chartDays > 10 一刀切」
        #    会把「上架后一直在榜的新品」一并清掉（见该函数 docstring）。
        if "market" in kinds and not market_kind_trusted(ev.get("chartDays"), ev.get("releaseDays")):
            kinds.discard("market")
        # 🔴🔴 R2（11-26 整改）：kinds 被清空 = 没有任何可信的首登口径 → 直接跳过。
        #    旧代码只 discard 不删行 → 空 kinds 的老品仍然 append 进 rows/passed，
        #    绕过了新鲜度闸门的全部意图。实测 Blitzer.de PRO（chartDays=93，
        #    仅 market 命中）正走这条路径入池，叠加 R1 环比口径后霸榜头名。
        #    🔴 判据：kinds 为空就 continue，不 append、不进 rows、不进 passed。
        #       注意这必须放在 freshMarket/kinds 赋值之前，否则会写出空列表字段。
        if not kinds:
            skipped_empty_kinds += 1
            continue
        ev["kinds"] = sorted(kinds)
        ev["freshMarket"] = "market" in kinds
        # 🔴 新品 vs 老品：releaseDays 是上架天数，与「上榜新鲜度」是两个轴。
        #    老品新进榜（如 Baldur's Gate II 在新市场首登）是真实机会来源，
        #    新品上榜是另一类信号 —— 两者都要出，但不能混为一谈。
        rd = ev.get("releaseDays")
        if isinstance(rd, int) and rd < 0:
            ev["ageType"] = "待上架"
        elif isinstance(rd, int) and rd <= NEW_RELEASE_DAYS:
            ev["ageType"] = f"新品(≤{NEW_RELEASE_DAYS}天)"
        else:
            ev["ageType"] = "老品"
        rows.append(ev)
    # 🔴 内存：raw 里的 _seg 已无用途 → 立刻释放
    raw.clear()

    # 排除不可复制主体（大厂/银行/VPN）——复用生产分类器
    # 🔴 classify_exclude(name, dev) 需要两个参数；真机会页传的是 (name, dev)。
    from true_opportunity import classify_exclude
    kept, dropped = [], []
    for r in rows:
        why = classify_exclude(r["name"] or "", r["developer"] or "")
        if why:
            r["excludeReason"] = why
            dropped.append(r)
        else:
            kept.append(r)

    kept.sort(key=lambda r: (-r["liveNcc"], r["wBest"], -r["streakDays"]))

    result = {
        "dataDate": latest,
        "window": [window[0], window[-1]],
        "days": len(window),
        "bigCountries": sorted(big),
        "thresholds": {
            "MIN_LIVE_NCC": MIN_LIVE_NCC,
            "MIN_SEEN_DAYS": MIN_SEEN_DAYS,
            "BIG_EFF_MAX": BIG_EFF_MAX,
            "BIG_SEEN_DAYS": BIG_SEEN_DAYS,
            "MARKET_FRESH_MAX": MARKET_FRESH_MAX,
            "MARKET_FRESH_RATIO": MARKET_FRESH_RATIO,
            "MARKET_FRESH_REL_MAX": MARKET_FRESH_REL_MAX,
            "CHART_WEIGHT": market_tiers.CHART_WEIGHT,
        },
        "dayStats": day_stats,
        "totalFirst": len(rows),
        # 🔴 R2：新鲜度闸门清空 kinds 后剔除的数量（不进 rows/passed）。
        #    与 totalFirst 相加 = 原始去重命中数，漏斗可逐段对账。
        "skippedEmptyKinds": skipped_empty_kinds,
        "excludedCount": len(dropped),
        "excluded": [{"id": r["id"], "name": r["name"], "developer": r["developer"],
                       "reason": r["excludeReason"]} for r in dropped],
        "candidates": kept,
        "passed": [r for r in kept if r["pass"]],
    }
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)

    print(f"\n合计 first（剔除扩容后）{len(rows)} 个｜新鲜度闸门剔除 {skipped_empty_kinds} 个｜"
          f"排除主体 {len(dropped)} 个｜"
          f"剩余 {len(kept)}｜过生产门槛 {len(result['passed'])}")
    print(f"→ {args.out}")


if __name__ == "__main__":
    main()
