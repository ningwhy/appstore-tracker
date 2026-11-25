#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
App Store 榜单追踪 · MCP Server（给 AI Agent 直接查询用）
==========================================================================
背景
----
本项目原本只提供两套对外接口：
  ① REST API（api_server.py + API.md，Bearer 鉴权，走 nginx /api/ 反代）
  ② 静态 JSON / HTML 产物
两者都不是 MCP 协议 → AI Agent 只能自己拼 HTTP 请求、猜参数名、解析信封。
本 server 把这些能力包成标准 MCP tool，让 Agent「一次调用拿结构化数据」。

🔴 架构决策（第七轮实测后定）
----------------------------
**本机跑 stdio server，数据从服务器 HTTP API 取。**
- 为什么不把 server 放服务器：服务器是 2 核 1963MB 的机器，常驻一个进程
  会挤压每日 cron 流水线（已因内存停摆过 5 次，见 MEMORY.md 内存铁律）。
- 为什么不直读本地 data/：本地快照只有 8 月的，不完整。
- 为什么走 HTTP 而非 SSH 拉文件：HTTP 有 nginx 缓存头与 Bearer 鉴权，
  且专题产物本来就落站点根目录（data/ 被 nginx 屏蔽 → 404）。

🔴🔴 慢端点必须缓存（本轮实测）
-------------------------------
实测各端点响应（公网 2026-11-23）：
  /api/meta       11.38s  ← 全量加载 189 段
  /api/segments   11.08s  ← 同上
  /api/countries   0.18s
  /api/categories  0.10s
  /api/raw         0.16s
→ meta/segments 走 **TTL 缓存**（默认 300s），其余端点直连。
→ 这是 pending #86（api_server 高 CPU / 响应慢）的正解方向之一：
   把「反复全量重载」收敛成「缓存 + 显式 reload」。

🔴 密钥处理
------------
**不硬编码在源码里。** 按优先级读：
  1. 环境变量 APPSTORE_API_KEY
  2. 同目录 api_keys.txt 的第一行有效 key
  3. 环境变量 APPSTORE_API_BASE（默认 https://opening.yan.pub）
未取到 key 时：raw/segments 类工具返回明确错误，而不是静默失败。

🔴 P1-1 跨日变化工具（11-25 审查整改）
-------------------------------
原先 9 个工具全是单日/静态查询，Agent 问「最近有什么变化」只能自己拼 HTTP。
新增 5 个工具，共 14 个：

  工具                          数据源                          回答什么
  get_chart_diff               GET /api/diff                两天间新进/掉榜/排名跃升
  get_trends                   GET /api/trends             周度趋势、品类动能、涨跌榜
  get_app_history              GET /api/app/<id>/history   单 App 逐日轨迹 + 爬升摘要
  get_emerging_opportunities   /emergence_report.json      最近 10 天真涌现机会
  get_metric_glossary          opportunity_contract        全站口径唯一字典

  🔴 get_chart_diff 对 409 NON_COMPARABLE_SNAPSHOTS 不再裸抛异常：
     返回 usable=false + guard 倍率/原因/hint + rawSummary，且**不给 newApps**，
     避免 Agent 把采集扩容的 3737 个补采伪新增当新机会。

用法
----
  python3 mcp_server.py                    # stdio（WorkBuddy 走这个）
  APPSTORE_API_KEY=xxx python3 mcp_server.py
"""
import os
import sys
import json
import time
import urllib.request
import urllib.error
import urllib.parse

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

import opportunity_contract as contract  # noqa: E402  （P1-2 口径唯一出处）
# R5：蓝海带产物的自洽断言（纯函数，与生成器/审计器同一份，不复制）
import blueocean_band  # noqa: E402

# ── 配置 ────────────────────────────────────────────────────────────────
API_BASE = os.environ.get("APPSTORE_API_BASE", "https://opening.yan.pub").rstrip("/")
# 慢端点缓存 TTL（秒）。实测 meta/segments 各 11s，不缓存的话
# Agent 连续问 3 个问题 = 33 秒等待。
SLOW_CACHE_TTL = int(os.environ.get("APPSTORE_SLOW_CACHE_TTL", "300"))
HTTP_TIMEOUT = int(os.environ.get("APPSTORE_HTTP_TIMEOUT", "60"))
# 🔴 P1-1 线上实测：/api/app/<id>/history 在服务器上全历史扫描需 ~73s，
#    超过默认 60s → MCP 真调用 TimeoutError。仅对「按需深读」的慢端点
#    单独放宽上限；**不全局放宽**（否则一个挂掉的端点会拖死所有工具），
#    也**不把全量历史常驻内存**（第五次整机停摆铁律）。
SLOW_TIMEOUT = int(os.environ.get("APPSTORE_SLOW_TIMEOUT", "180"))


def _load_key():
    """取 API Key：环境变量优先，其次 api_keys.txt。"""
    k = os.environ.get("APPSTORE_API_KEY", "").strip()
    if k:
        return k
    kf = os.path.join(BASE_DIR, "api_keys.txt")
    if os.path.exists(kf):
        with open(kf, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                # 去掉可能的 "admin: " 前缀
                if line.lower().startswith("admin:"):
                    line = line[6:].strip()
                if line:
                    return line
    return ""


API_KEY = _load_key()

# ── HTTP 客户端（零第三方依赖） ─────────────────────────────────────────
_cache = {}          # url → (timestamp, parsed_json)
_stats = {"http": 0, "cache_hit": 0, "error": 0}


def _request_json(url, use_cache=False, allow_http=(), timeout=None):
    """GET JSON，返回 ``(payload, http_status)``。

    🔴 P1-1：``allow_http`` 里的状态码不抛错，返回**完整** body。
       /api/diff 在采集面不可比时返回 409 + 结构化 guard；若统一裸抛
       ``HTTP 409: {...}``，Agent 只会拿到一段被截断 300 字的 JSON 字符串，
       guard 里的倍率与原因全丢 → 等于把 P0-1 的护栏白装了。

    🔴 ``timeout`` 是**按调用**的上限，不改动全局 HTTP_TIMEOUT。
       缺省 None → 走 HTTP_TIMEOUT；慢端点传 SLOW_TIMEOUT。
    """
    now = time.time()
    if use_cache and url in _cache:
        ts, val = _cache[url]
        if now - ts < SLOW_CACHE_TTL:
            _stats["cache_hit"] += 1
            return val, 200
    if not API_KEY:
        raise RuntimeError(
            "未配置 API Key：设环境变量 APPSTORE_API_KEY，"
            "或在 mcp_server.py 同目录放 api_keys.txt")
    req = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {API_KEY}",
        "Accept": "application/json",
        "User-Agent": "appstore-tracker-mcp/1.0",
    })
    status = 200
    try:
        with urllib.request.urlopen(req, timeout=timeout or HTTP_TIMEOUT) as r:
            raw = r.read().decode("utf-8")
            status = getattr(r, "status", 200) or 200
    except urllib.error.HTTPError as e:
        status = e.code
        raw = e.read().decode("utf-8", "replace")
        if status not in allow_http:
            raise RuntimeError(f"HTTP {status}：{raw[:300]}") from e
    except Exception as e:
        raise RuntimeError(f"请求失败：{e}") from e
    _stats["http"] += 1
    try:
        val = json.loads(raw)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"响应不是合法 JSON：{raw[:200]}") from e
    if use_cache and status == 200:
        _cache[url] = (now, val)
    return val, status


def _get_json(url, use_cache=False, timeout=None):
    """GET 一个 JSON URL，返回解析后的 dict。失败抛 RuntimeError 带原因。"""
    return _request_json(url, use_cache=use_cache, timeout=timeout)[0]


def _api(path, params=None, use_cache=False, timeout=None):
    """调 API 并拆掉 {ok,data,meta,error} 信封，只返回 data。

    🔴 拆信封后若 ok=False 会抛错 —— 调用方拿到的永远是成功数据，
    不会静默把错误信封当成业务数据（这是 Agent 最容易踩的坑）。
    """
    url = API_BASE + path
    if params:
        clean = {k: v for k, v in params.items() if v not in (None, "", [])}
        if clean:
            url += "?" + urllib.parse.urlencode(clean, doseq=True)
    payload = _get_json(url, use_cache=use_cache, timeout=timeout)
    if not isinstance(payload, dict):
        return payload
    if payload.get("ok") is False:
        err = payload.get("error") or {}
        raise RuntimeError(
            f"API 返回错误：{err.get('code', 'UNKNOWN')} — {err.get('message', '')}")
    return payload.get("data")


def _api_envelope(path, params=None, allow_http=(), use_cache=False, timeout=None):
    """调 API 返回 ``(完整信封, http_status)``，供需要解释非 2xx 语义的工具用。

    与 ``_api`` 的区别：不拆信封、不把 ok:false 变成异常。
    """
    url = API_BASE + path
    if params:
        clean = {k: v for k, v in params.items() if v not in (None, "", [])}
        if clean:
            url += "?" + urllib.parse.urlencode(clean, doseq=True)
    return _request_json(url, use_cache=use_cache, allow_http=allow_http,
                         timeout=timeout)


def _static_json(name):
    """读站点根目录的静态 JSON（专题产物就在这里，data/ 被 nginx 屏蔽）。"""
    url = f"{API_BASE}/{name}"
    return _get_json(url, use_cache=True)


# ── MCP 初始化 ──────────────────────────────────────────────────────────
try:
    from fastmcp import FastMCP
except ImportError:  # 兼容老 SDK
    from mcp.server.fastmcp import FastMCP

mcp = FastMCP("appstore-tracker")


# ══════════════════════════════════════════════════════════════════════
# ① 榜单查询（主力能力）
# ══════════════════════════════════════════════════════════════════════
@mcp.tool(
    description="查询 App Store 榜单原始数据（63 国 × 免费/付费/畅销三榜）。"
                "可按国家、榜单类型、品类、搜索词、上架天数、在榜天数、"
                "「新进榜」四粒度（全球首次/新市场首登/段级首登/回归榜）筛选。"
                "返回按 appID 去重后的 App 列表及其各榜名次。"
)
def query_charts(
    countries: str = "",
    chart: str = "all",
    category: str = "",
    search: str = "",
    game: str = "all",
    max_release_days: int = 0,
    max_chart_days: int = 0,
    new_kind: str = "all",
    sort: str = "bestRank",
    order: str = "asc",
    limit: int = 50,
    data_date: str = "latest",
) -> dict:
    """查询榜单。countries 用逗号分隔（如 'us,jp,de'），空 = 全部。

    chart: all|free|paid|grossing
    game: all|game|nongame
    new_kind: all|first|market|seg|reentry
    sort: bestRank|releaseDays|chartDays|name|rank
    """
    data = _api("/api/raw", {
        "countries": countries,
        "chart": chart,
        "category": category,
        "search": search,
        "game": game,
        "max_release_days": max_release_days or None,
        "max_chart_days": max_chart_days or None,
        "new_kind": new_kind,
        "sort": sort,
        "order": order,
        "limit": max(1, min(int(limit), 2000)),
        "data_date": data_date,
    })
    apps = data if isinstance(data, list) else []
    # 🔴 裁剪输出：`appear` 列表有 120 条（每 App 的全部国家×榜型名次），
    #    直接返回会让 Agent 的上下文爆掉。只留 bestRank 相关的关键字段，
    #    并把 appear 压成「上榜国家数 + 最佳名次所在国」。
    slim = []
    for a in apps:
        appear = a.get("appear") or []
        slim.append({
            "id": a.get("id"),
            "name": a.get("name"),
            "developer": a.get("developer"),
            "category": a.get("category"),
            "releaseDate": a.get("releaseDate"),
            "releaseDays": a.get("releaseDays"),
            "charts": a.get("charts"),
            "bestRank": a.get("bestRank"),
            "nCountries": len(a.get("countries") or []),
            "chartDays": a.get("chartDays"),
            "streakDays": a.get("streakDays"),
            "chartFirst": a.get("chartFirst"),
            "rating": a.get("rating"),
            "ratingCount": a.get("ratingCount"),
            "price": a.get("price"),
            "isGame": a.get("isGame"),
            "isWatch": a.get("isWatch"),
            "newToday": a.get("newToday"),
            "newWeek": a.get("newWeek"),
            "chartFirstToday": a.get("chartFirstToday"),
            "chartReentryToday": a.get("chartReentryToday"),
            "marketFirstCount": a.get("marketFirstCount"),
            "segFirstCount": a.get("segFirstCount"),
            "nAppear": len(appear),
        })
    return {"count": len(slim), "apps": slim}


@mcp.tool(
    description="查询单个 App 的榜单明细：它在哪些国家、哪些榜、名次多少、"
                "上架多久、在榜多久、有没有 Watch 版本、评分与评论数。"
                "用于「这个 App 表现如何」「它是不是巨头产品」这类追问。"
)
def get_app_detail(app_id: str, data_date: str = "latest") -> dict:
    """按 appID 查明细。app_id 如 '6448311069'。"""
    data = _api(f"/api/raw/{app_id}", {"data_date": data_date})
    if not data:
        raise RuntimeError(f"未找到 app_id={app_id} 的记录（该 App 可能当日不在榜）")
    appear = data.get("appear") or []
    best = data.get("bestByCountry") or {}
    return {
        "id": data.get("id"),
        "name": data.get("name"),
        "developer": data.get("developer"),
        "category": data.get("category"),
        "releaseDate": data.get("releaseDate"),
        "releaseDays": data.get("releaseDays"),
        "releaseDateSource": data.get("releaseDateSource"),
        "charts": data.get("charts"),
        "bestRank": data.get("bestRank"),
        "nCountries": len(data.get("countries") or []),
        "appear": appear[:120],
        "bestByCountry": dict(sorted(best.items(), key=lambda kv: kv[1])[:40]),
        "chartDays": data.get("chartDays"),
        "streakDays": data.get("streakDays"),
        "chartFirst": data.get("chartFirst"),
        "chartSpan": data.get("chartSpan"),
        "rating": data.get("rating"),
        "ratingCount": data.get("ratingCount"),
        "price": data.get("price"),
        "formattedPrice": data.get("formattedPrice"),
        "isGame": data.get("isGame"),
        "isWatch": data.get("isWatch"),
        "url": data.get("url"),
        "lastUpdate": data.get("lastUpdate"),
    }


# ══════════════════════════════════════════════════════════════════════
# ② 专题深读机制（第七轮新增的核心能力）
# ══════════════════════════════════════════════════════════════════════
@mcp.tool(
    description="查看「专题深读」的待深读主题候选池：每个主题有几家独立开发者、"
                "覆盖几个国家、代表产品是什么、上架多久。"
                "触发口径 = 大市场（美中+日英德加澳法台韩 10 国）内同主题 ≥3 个"
                "独立开发者的新上架 App 首次进榜，近 45 天滚动窗。"
                "答「有什么值得写专题」「现在什么方向冒头」用这个。"
)
def list_topic_candidates() -> dict:
    """返回专题候选池。"""
    doc = _static_json("topic_candidates.json")
    meta = doc.get("meta") or {}
    params = meta.get("params") or {}
    cands = doc.get("candidates") or []
    out = []
    for c in cands:
        apps = []
        for a in (c.get("apps") or [])[:6]:
            apps.append({
                "name": a.get("name"),
                "developer": a.get("dev"),
                "country": a.get("cc"),
                "releaseDays": a.get("rel_days"),
                "nCountries": a.get("n_cc"),
                "rank": a.get("rank"),
            })
        out.append({
            "theme": c.get("theme"),
            "category": c.get("category"),
            "devCount": c.get("dev_count"),
            "appCount": c.get("app_count"),
            "nCountries": c.get("n_countries"),
            "countries": c.get("countries"),
            "categoryPurity": c.get("cat_purity"),
            "eventCount": c.get("event_count"),
            "firstHit": c.get("first_hit"),
            "lastHit": c.get("last_hit"),
            "apps": apps,
        })
    return {
        "dataDate": meta.get("data_date"),
        "windowDays": params.get("window_days"),
        "threshold": {
            "minDev": params.get("theme_min_dev"),
            "minCategoryPurity": params.get("theme_min_cat_purity"),
            "releaseMaxDays": params.get("release_max_days"),
            "bigCountries": params.get("big_ccs"),
        },
        "count": len(out),
        "candidates": out,
    }


@mcp.tool(
    description="查看已发布专题的跟踪裁决结果。每篇专题有一条可证伪断言，"
                "系统每日重算实测值并给出四态裁决：仍成立 / 观点被加强 / "
                "需修正措辞 / 信号误读。答「之前的判断还站得住吗」"
                "「哪些结论被推翻了」用这个。"
)
def get_topic_verdicts() -> dict:
    """返回四态裁决 + 每条断言的实测值/阈值。"""
    doc = _static_json("topic_tracking.json")
    summary = doc.get("summary") or {}
    verdicts = doc.get("verdicts") or []
    out = []
    for v in verdicts:
        out.append({
            "id": v.get("id"),
            "title": v.get("title"),
            "topic": v.get("topic"),
            "state": v.get("state"),
            "stateLabel": v.get("state_label"),
            "value": v.get("value"),
            "threshold": v.get("threshold"),
            "metric": v.get("metric"),
            "windowDays": v.get("window_days"),
            "lastChecked": v.get("last_checked") or v.get("date"),
            "history": (v.get("history") or [])[-5:],
        })
    return {
        "summary": {
            "held": summary.get("held"),
            "strengthened": summary.get("strengthened"),
            "refine": summary.get("refine"),
            "misread": summary.get("misread"),
        },
        "count": len(out),
        "verdicts": out,
    }


# ══════════════════════════════════════════════════════════════════════
# ③ 元数据 / 语境
# ══════════════════════════════════════════════════════════════════════
@mcp.tool(
    description="获取榜单数据的全局元信息：最新数据日、覆盖国家数、榜单段数、"
                "App 总数、各榜 Top100 统计等。答「现在数据到哪天了」"
                "「覆盖多少国家」用这个。"
)
def get_meta() -> dict:
    """返回全局元信息（走 5 分钟缓存，实测该端点需 11s）。"""
    data = _api("/api/meta", use_cache=True)
    return data


@mcp.tool(
    description="按国家×榜单列出所有分段统计（每个国家每个榜的 App 数与 Top 位置）。"
                "用于「哪些国家有数据」「某个榜单覆盖情况」。"
                "走 5 分钟缓存（实测 11s）。"
)
def get_segments(data_date: str = "latest") -> dict:
    """返回分段统计。"""
    data = _api("/api/segments", {"data_date": data_date}, use_cache=True)
    segs = data if isinstance(data, list) else []
    return {"count": len(segs), "segments": segs}


@mcp.tool(
    description="按品类统计：每个二级品类有多少 App、多少是 Watch 应用、占比多少。"
                "用于判断「某个品类还挤不挤」。"
)
def get_categories() -> dict:
    """返回品类维度统计。"""
    data = _api("/api/categories")
    cats = data if isinstance(data, list) else []
    return {"count": len(cats), "categories": cats}


@mcp.tool(
    description="按国家统计：每个国家在榜 App 数、其中 Watch 应用多少。"
                "用于判断「哪个市场体量大」。"
)
def get_countries() -> dict:
    """返回国家维度统计。"""
    data = _api("/api/countries")
    cs = data if isinstance(data, list) else []
    return {"count": len(cs), "countries": cs}


@mcp.tool(
    description="健康检查与本 MCP server 的调用统计（HTTP 次数 / 缓存命中 / 错误数）。"
                "排查「数据是不是不更新了」时用。"
)
def health() -> dict:
    """返回 server 状态。"""
    return {
        "ok": True,
        "apiBase": API_BASE,
        "keyConfigured": bool(API_KEY),
        "slowCacheTtlSeconds": SLOW_CACHE_TTL,
        "stats": dict(_stats),
        "cachedUrls": len(_cache),
    }


# ══════════════════════════════════════════════════════════════════════
# ④ 跨日变化信号（P1-1，11-25 审查整改）
#    审查裁定：原先 9 个工具全是单日/静态查询，Agent 问「最近有什么变化」
#    只能自己拼 HTTP 请求。这里把 /api/diff、/api/trends、
#    /api/app/<id>/history 和站点新涌现报告包成一次调用。
# ══════════════════════════════════════════════════════════════════════
@mcp.tool(
    description="跨日榜单变化：两天之间新进榜 / 掉榜 / 排名跃升的 App。"
                "答「昨天到今天什么变了」「有哪些新 App 冒出来」用这个。"
                "🔴 采集扩容日（如 2026-11-20→11-21，17 国扩到 63 国）会返回 "
                "comparable=false 的护栏结果：此时 newApps 是补采伪信号，不可用；"
                "请改用 get_emerging_opportunities（逐日差分口径）。"
)
def get_chart_diff(from_date: str = "", to_date: str = "", limit: int = 50) -> dict:
    """from/to 留空则由 API 取最新一天及其前一天；limit 1-500。"""
    lim = max(1, min(int(limit), 500))
    params = {"from": from_date or None, "to": to_date or None, "limit": lim}
    payload, status = _api_envelope("/api/diff", params, allow_http=(409,))
    payload = payload if isinstance(payload, dict) else {}
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    inner_meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}
    outer_meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else {}
    guard = (data.get("guard") or inner_meta.get("guard")
             or outer_meta.get("guard") or {})

    if payload.get("ok") is False:
        err = payload.get("error") or {}
        return {
            "usable": False,
            "comparable": False,
            "httpStatus": status,
            "errorCode": err.get("code"),
            "message": err.get("message"),
            "guard": guard,
            "reason": guard.get("reason"),
            "hint": guard.get("hint"),
            "rawSummary": data.get("raw_summary"),
            "note": "两天的采集面不可比，new/dropped/rank_changes 全是补采伪信号；"
                    "rawSummary 只供排查，不能当新机会。请剔除扩容日或改用 "
                    "get_emerging_opportunities。",
        }

    summary = data.get("summary") or {}
    return {
        "usable": True,
        "comparable": bool(guard.get("comparable", True)),
        "httpStatus": status,
        "from": inner_meta.get("from"),
        "to": inner_meta.get("to"),
        "guard": guard,
        "summary": summary,
        "newApps": (data.get("new_apps") or [])[:lim],
        "droppedApps": (data.get("dropped_apps") or [])[:lim],
        "rankChanges": (data.get("rank_changes") or [])[:lim],
        "watchNew": (data.get("watch_new") or [])[:lim],
        "note": "newApps 是跨日 set diff 口径（当日出现/前日未出现），"
                "不等于「全球首次进榜」；判断新机会请用 "
                "get_emerging_opportunities 或 get_metric_glossary 看四粒度定义。",
    }


@mcp.tool(
    description="周度趋势摘要：窗口内新增/掉榜总量、品类动能、涨幅榜与跌幅榜、"
                "Watch 新进榜。答「这周整体什么趋势」「哪个品类在起量」用这个。"
                "残缺采集日会自动跳过，见 window.skippedIncompleteDates。"
)
def get_trends(window: int = 7, limit: int = 20) -> dict:
    """window 1-365 天（默认 7）；limit 控制每个榜单返回条数。"""
    lim = max(1, min(int(limit), 100))
    w = max(1, min(int(window), 365))
    data = _api("/api/trends", {"window": w})
    data = data if isinstance(data, dict) else {}
    return {
        "window": data.get("window"),
        "summary": data.get("summary"),
        "categoryMomentum": (data.get("category_momentum") or [])[:lim],
        "topRisers": (data.get("top_risers") or [])[:lim],
        "topFallers": (data.get("top_fallers") or [])[:lim],
        "watchNewApps": (data.get("watch_new_apps") or [])[:lim],
        "counts": {
            "categoryMomentum": len(data.get("category_momentum") or []),
            "topRisers": len(data.get("top_risers") or []),
            "topFallers": len(data.get("top_fallers") or []),
            "watchNewApps": len(data.get("watch_new_apps") or []),
        },
        "note": "rank_delta 正值 = 名次数字变小 = 上升。",
    }


@mcp.tool(
    description="单个 App 的逐日排名与覆盖国家轨迹，并给出爬升/覆盖/断档摘要。"
                "答「这个 App 怎么起来的」「是不是先铺量再提排名」用这个。"
                "返回的是多日聚合结果，不是单日快照。"
)
def get_app_history(app_id: str, days: int = 0, limit: int = 120) -> dict:
    """app_id 如 '6831317859'；days=0 表示全部历史；limit 控制 timeline 条数。

    🔴 days>0 会把窗口**下推到 API**（只扫最近 N 个采集日），不是本地截断：
       全历史扫描在服务器上约 73s，14 天窗口约十几秒。days=0 仍按需全扫，
       走 SLOW_TIMEOUT=180s；结果按 URL 缓存 300s，避免连续追问同一 App
       重复触发全量扫描。
    """
    n_days = int(days) if days else 0
    params = {"days": n_days} if n_days > 0 else None
    data = _api(f"/api/app/{app_id}/history", params=params,
                use_cache=True, timeout=SLOW_TIMEOUT)
    if not isinstance(data, dict) or not data:
        raise RuntimeError(f"未找到 app_id={app_id} 的历史轨迹")
    timeline = sorted(data.get("timeline") or [], key=lambda x: x.get("date") or "")
    total_days = len(timeline)
    if days and days > 0:
        timeline = timeline[-int(days):]
    cap = max(1, min(int(limit), 366))
    truncated = len(timeline) > cap
    timeline = timeline[-cap:]

    def rank(t):
        v = t.get("best_rank")
        return v if isinstance(v, (int, float)) else None

    def ncc(t):
        return t.get("countries_count") or 0

    ranks = [rank(t) for t in timeline if rank(t) is not None]
    first_rank = ranks[0] if ranks else None
    last_rank = ranks[-1] if ranks else None
    rank_rise = (first_rank - last_rank) if (first_rank is not None and last_rank is not None) else None
    coverage_growth = (ncc(timeline[-1]) - ncc(timeline[0])) if timeline else 0
    mid = len(timeline) // 2
    early_cov = (ncc(timeline[mid]) - ncc(timeline[0])) if mid > 0 else 0
    late_rise = (rank(timeline[mid]) - rank(timeline[-1])) if (
        mid > 0 and rank(timeline[mid]) is not None and rank(timeline[-1]) is not None) else 0

    if early_cov >= 3 and late_rise >= 5:
        shape = "先铺量再提排名"
    elif rank_rise is not None and rank_rise > 0:
        shape = "排名爬升"
    elif coverage_growth > 0:
        shape = "覆盖扩张"
    else:
        shape = "平稳/回落"

    summary = data.get("summary") or {}
    return {
        "app": data.get("app"),
        "apiSummary": summary,
        "derived": {
            "firstDate": timeline[0].get("date") if timeline else None,
            "lastDate": timeline[-1].get("date") if timeline else None,
            "daysReturned": len(timeline),
            "daysAvailable": total_days,
            "firstRank": first_rank,
            "lastRank": last_rank,
            "peakRank": min(ranks) if ranks else None,
            "rankRise": rank_rise,
            "firstNcc": ncc(timeline[0]) if timeline else 0,
            "lastNcc": ncc(timeline[-1]) if timeline else 0,
            "coverageGrowth": coverage_growth,
            "earlyCoverageGain": early_cov,
            "lateRankRise": late_rise,
            "gapDays": max(0, (summary.get("days_observed") or 0)
                           - (summary.get("days_in_chart") or 0)),
            "shape": shape,
            "truncated": truncated,
        },
        "timeline": timeline,
        "window": {"requestedDays": n_days or None,
                   "fullHistory": n_days == 0,
                   "daysObserved": summary.get("days_observed"),
                   "derivedScope": "window-only",
                   "slowEndpoint": True},
        "note": "timeline.best_rank 是跨国家/榜型取最小的**未加权**名次；"
                "新涌现页的 wLive/wBest 是分榜型加权等效名次，两者不可直接比较。"
                "见 get_metric_glossary。days=0 为全历史扫描（服务器约 73s），"
                "需要快答请显式传 days（如 14），窗口下推到 API 只扫最近 N 天。"
                "🔴 derived.shape 只按**本次窗口内**计算，窗口含未上榜空白日会"
                "改变结论，与 emergence_report.json 的 trajectoryShape（固定 10 天"
                "涌现窗口、只数在榜段）不是同一口径，两者不可直接比较。",
    }


@mcp.tool(
    description="最近 10 天从榜单变化里新涌现的真实机会（游戏/非游戏、新品/老品出海、"
                "付费榜独占）。这是逐日差分 + 轨迹闸门 + 规模筛后的结果，"
                "不是跨日 set diff，也不依赖既有专题。"
                "答「最近有什么新机会冒出来」「有什么新游戏/新工具」用这个。"
)
def get_emerging_opportunities(game: str = "all", signal: str = "all",
                               limit: int = 25, paid_only: bool = False) -> dict:
    """game: all|game|nongame；signal: all|new|old|watchlist|blueocean；paid_only=True 只看付费榜独占。"""
    lim = max(1, min(int(limit), 100))
    doc = _static_json("emergence_report.json")
    if not isinstance(doc, dict):
        raise RuntimeError("emergence_report.json 结构异常")
    # 🔴 不静默提供不自洽的数据：产物违反口径契约时直接报错。
    contract.assert_emergence_report(doc, where="emergence_report.json")

    by = doc.get("byLine") or {}
    sig = doc.get("signalTypes") or {}

    def slim(r):
        v = r.get("verify") or {}
        tr = v.get("trajectory") or {}
        s = r.get("score") or {}
        return {
            "id": r.get("id"), "name": r.get("name"),
            "developer": r.get("developer"), "category": r.get("category"),
            "isGame": r.get("isGame"), "signalType": r.get("signalType"),
            "ageType": r.get("ageType"),
            "releaseDays": r.get("releaseDays"), "chartDays": r.get("chartDays"),
            "charts": r.get("charts"),
            "liveNcc": r.get("liveNcc"), "spreadNcc": r.get("spreadNcc"),
            "wLive": r.get("wLive"), "wBest": r.get("wBest"),
            "bigHits": r.get("bigHits"), "bigRank": r.get("bigRank"),
            "score": s.get("total"),
            "scoreDetail": {k: s.get(k) for k in ("speed", "reach", "rank", "big",
                                                  "bonus", "penalty", "trajectory")},
            "postExpansionAddedCcs": v.get("postExpansionAddedCcs"),
            "trajectoryShape": tr.get("shape"),
            "trajectoryQualified": tr.get("qualified"),
            "url": r.get("url"),
        }

    # 🔴 R6：signal=watchlist 走独立层。不进 byLine/signalTypes，不参与 total，
    #    只从 report.watchlist 取。观测层与主池互斥（契约已断言）。
    if signal == "watchlist":
        rows = list(doc.get("watchlist") or [])
        if game != "all":
            rows = [r for r in rows if bool(r.get("isGame")) == (game == "game")]
        if paid_only:
            rows = [r for r in rows if set(r.get("charts") or []) == {"paid"}]
        rows = sorted(rows, key=lambda r: (-(r.get("liveNcc") or 0),
                                            r.get("wLive") or 999))
        return {
            "usable": True,
            "dataDate": doc.get("dataDate"),
            "window": doc.get("window"),
            "layer": "watchlist",
            "matched": len(rows),
            "returned": min(len(rows), lim),
            "opportunities": [slim(r) for r in rows[:lim]],
            "note": "观察名单 = 当日在榜 <3 国、未过主池门槛，但已命中大市场（T0/T1）"
                    "且扩容后有净新增的边缘样本。不计入漏斗、不参与打分。"
                    "是「待确认」不是「已确认」。",
        }
    # 🔴 R5：signal=blueocean 走蓝海带层。数据源是独立产物 blueocean_band.json
    #    （主池的结构性切片，不是另一套扫描）。数据日必须与主池一致——不一致
    #    说明没接在 emergence 链路里跑，直接拒绝而不是静默返回错位数据。
    if signal == "blueocean":
        bo = _static_json("blueocean_band.json")
        if not isinstance(bo, dict):
            raise RuntimeError("blueocean_band.json 结构异常或尚未生成（10:15 emergence 链路产出）")
        blueocean_band.assert_band(bo, where="blueocean_band.json")
        if str(bo.get("dataDate")) != str(doc.get("dataDate")):
            raise RuntimeError(
                "blueocean_band.json 数据日 %s ≠ 主池 %s，拒绝返回（蓝海带未与主池同链路生成）"
                % (bo.get("dataDate"), doc.get("dataDate")))
        # 带内 item 不带 isGame（蓝海带只收非游戏白名单品类），game 过滤回主池查
        pool_games = {str(r.get("id")): bool(r.get("isGame"))
                      for v in by.values() for r in v}
        items = list(bo.get("items") or [])
        if game != "all":
            items = [i for i in items if bool((pool_games or {}).get(str(i.get("id")))) == (game == "game")]
        if paid_only:
            items = [i for i in items if set(i.get("charts") or []) == {"paid"}]
        cl = bo.get("claim") or {}
        return {
            "usable": True,
            "dataDate": bo.get("dataDate"),
            "window": bo.get("window"),
            "layer": "blueocean",
            "params": bo.get("params"),
            "summary": bo.get("summary"),
            "clusters": bo.get("clusters"),
            "claim": {k: cl.get(k) for k in ("title", "metric", "threshold", "value",
                                              "z", "state", "stateLabel", "lowSample")},
            "claimDetail": {k: (cl.get("detail") or {}).get(k)
                            for k in ("matureCount", "matureValues", "immatureCount",
                                      "unobservedCount", "notEntrantCount")},
            "matched": len(items),
            "returned": min(len(items), lim),
            "opportunities": [dict(i, score=i.get("scoreTotal")) for i in items[:lim]],
            "note": "蓝海带 = 主池内「付费榜 × $0.99–$9.99 × 品类白名单 × 当日在榜≥3 × 上架≤120 × 独立开发者」"
                    "的结构性切片，不另扫榜单。🔴 claim.lowSample=true 时裁决不具统计意义，"
                    "不得作为结论引用；clusters 来自宽口径池（含老品验证者），只作品类验证证据。",
        }
    groups = {
        "all": [r for v in by.values() for r in v],
        "game": list(by.get("game") or []),
        "nongame": list(by.get("nongame") or []),
    }
    if game not in groups:
        raise RuntimeError("game 必须是 all|game|nongame")
    rows = groups[game]
    if signal == "new":
        rows = [r for r in sig.get("A_新品首发") or [] if game == "all" or bool(r.get("isGame")) == (game == "game")]
    elif signal == "old":
        rows = [r for r in sig.get("B_老品出海") or [] if game == "all" or bool(r.get("isGame")) == (game == "game")]
    elif signal != "all":
        raise RuntimeError("signal 必须是 all|new|old|watchlist|blueocean")
    if paid_only:
        rows = [r for r in rows if set(r.get("charts") or []) == {"paid"}]
    rows = sorted(rows, key=lambda r: -((r.get("score") or {}).get("total") or 0))

    return {
        "usable": True,
        "dataDate": doc.get("dataDate"),
        "window": doc.get("window"),
        "expansionDays": doc.get("expansionDays"),
        "chartWeight": doc.get("chartWeight"),
        "funnel": doc.get("funnel"),
        "total": doc.get("total"),
        "matched": len(rows),
        "returned": min(len(rows), lim),
        "opportunities": [slim(r) for r in rows[:lim]],
        "note": "liveNcc = 数据日当天在榜国家数（打分口径）；"
                "spreadNcc = 窗口内新增覆盖国家数。postExpansionAddedCcs = 扩容后净新增国家数"
                "（掉榜回榜不计入）。付费榜独占 -8 / paid 偏重（无 free）-4。见 get_metric_glossary。",
    }


@mcp.tool(
    description="获取全站机会指标的**唯一口径字典**：四粒度「新」、四类「天」、"
                "nCc/liveNcc/wBest 等覆盖指标、三页不同窗口、榜单类型权重、"
                "大市场名单、采集扩容日、生产门槛常量。"
                "答「这个字段什么意思」「两页数字为什么不一样」用这个。"
)
def get_metric_glossary() -> dict:
    """返回 opportunity_contract 下发的口径字典（单一来源）。"""
    return contract.glossary()


if __name__ == "__main__":
    # stdio 传输 —— WorkBuddy / Claude Desktop / Codex 都走这个
    mcp.run(transport="stdio")
