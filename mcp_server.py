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

# ── 配置 ────────────────────────────────────────────────────────────────
API_BASE = os.environ.get("APPSTORE_API_BASE", "https://opening.yan.pub").rstrip("/")
# 慢端点缓存 TTL（秒）。实测 meta/segments 各 11s，不缓存的话
# Agent 连续问 3 个问题 = 33 秒等待。
SLOW_CACHE_TTL = int(os.environ.get("APPSTORE_SLOW_CACHE_TTL", "300"))
HTTP_TIMEOUT = int(os.environ.get("APPSTORE_HTTP_TIMEOUT", "60"))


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


def _get_json(url, use_cache=False):
    """GET 一个 JSON URL，返回解析后的 dict。失败抛 RuntimeError 带原因。"""
    now = time.time()
    if use_cache and url in _cache:
        ts, val = _cache[url]
        if now - ts < SLOW_CACHE_TTL:
            _stats["cache_hit"] += 1
            return val
    if not API_KEY:
        raise RuntimeError(
            "未配置 API Key：设环境变量 APPSTORE_API_KEY，"
            "或在 mcp_server.py 同目录放 api_keys.txt")
    req = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {API_KEY}",
        "Accept": "application/json",
        "User-Agent": "appstore-tracker-mcp/1.0",
    })
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as r:
            raw = r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"HTTP {e.code}：{body}") from e
    except Exception as e:
        raise RuntimeError(f"请求失败：{e}") from e
    _stats["http"] += 1
    try:
        val = json.loads(raw)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"响应不是合法 JSON：{raw[:200]}") from e
    if use_cache:
        _cache[url] = (now, val)
    return val


def _api(path, params=None, use_cache=False):
    """调 API 并拆掉 {ok,data,meta,error} 信封，只返回 data。

    🔴 拆信封后若 ok=False 会抛错 —— 调用方拿到的永远是成功数据，
    不会静默把错误信封当成业务数据（这是 Agent 最容易踩的坑）。
    """
    url = API_BASE + path
    if params:
        clean = {k: v for k, v in params.items() if v not in (None, "", [])}
        if clean:
            url += "?" + urllib.parse.urlencode(clean, doseq=True)
    payload = _get_json(url, use_cache=use_cache)
    if not isinstance(payload, dict):
        return payload
    if payload.get("ok") is False:
        err = payload.get("error") or {}
        raise RuntimeError(
            f"API 返回错误：{err.get('code', 'UNKNOWN')} — {err.get('message', '')}")
    return payload.get("data")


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


if __name__ == "__main__":
    # stdio 传输 —— WorkBuddy / Claude Desktop / Codex 都走这个
    mcp.run(transport="stdio")
