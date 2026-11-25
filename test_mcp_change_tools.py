#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P1-1 回归测试：MCP 跨日聚合工具（写桩真调用，不依赖网络 / fastmcp）。

锁死五件事：
  D1 5 个新工具确实注册，且原 9 个仍在。
  D2 HTTP 409 的**完整 body** 必须被解析返回，不能被 `HTTP 409: xxx` 截断吞掉。
  D3 非允许状态码仍抛 RuntimeError（护栏只放行 409）。
  D4 四个变化类工具的输出裁剪、结构化失败、derived 轨迹摘要都正确。
  D5 口径字典由 opportunity_contract 下发，不是 MCP 里另写一份。
"""
import copy
import io
import json
import os
import sys
import types
import urllib.error
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

# 🔴 服务器没有 fastmcp；测试要能在任意 Python 3.11+ 上跑。
#    写桩 FastMCP 只保留注册行为，工具函数仍是被测的真函数。
try:
    import fastmcp  # noqa: F401
except ImportError:
    stub = types.ModuleType("fastmcp")

    class FastMCP:
        def __init__(self, name):
            self.name = name
            self.tools = {}

        def tool(self, description=""):
            if callable(description):
                self.tools[description.__name__] = description
                return description

            def deco(fn):
                self.tools[fn.__name__] = fn
                return fn
            return deco

        def run(self, *a, **kw):
            pass

    stub.FastMCP = FastMCP
    sys.modules["fastmcp"] = stub

import mcp_server as M  # noqa: E402
import opportunity_contract as c  # noqa: E402

FAILED = []
PASSED = []


def check(name, cond, detail=""):
    if cond:
        PASSED.append(name)
        print("  ok   %s" % name)
    else:
        FAILED.append((name, detail))
        print("  FAIL %s %s" % (name, detail))


# ── D1 注册 ──────────────────────────────────────────────────────────
print("[D1] 工具注册")
new_tools = {"get_chart_diff", "get_trends", "get_app_history",
             "get_emerging_opportunities", "get_metric_glossary"}
old_tools = {"query_charts", "get_app_detail", "list_topic_candidates",
             "get_topic_verdicts", "get_meta", "get_segments",
             "get_categories", "get_countries", "health"}
registered = set(M.mcp.tools) if hasattr(M.mcp, "tools") else set()
if registered:
    check("D1.1 5 个新工具已注册", new_tools <= registered, str(sorted(new_tools - registered)))
    check("D1.2 原 9 个工具仍在", old_tools <= registered, str(sorted(old_tools - registered)))
    check("D1.3 共 14 个工具", len(registered) == 14, str(len(registered)))
else:
    # 用真 fastmcp 时通过 list_tools 取
    import asyncio
    names = {t.name for t in asyncio.run(M.mcp.list_tools())}
    check("D1.1 5 个新工具已注册", new_tools <= names, str(sorted(new_tools - names)))
    check("D1.2 原 9 个工具仍在", old_tools <= names, str(sorted(old_tools - names)))
    check("D1.3 共 14 个工具", len(names) == 14, str(len(names)))

# ── D2/D3 HTTP 409 语义 ──────────────────────────────────────────────
print()
print("[D2] HTTP 409 完整 body 不得被吞")
guard = {"comparable": False, "reason": "采集段数扩大 3.57×（53→189）",
         "from_segments": 53, "to_segments": 189, "hint": "请剔除扩容日"}
body = json.dumps({"ok": False, "error": {"code": "NON_COMPARABLE_SNAPSHOTS",
                                          "message": "两日采集面不可比"},
                   "data": {"guard": guard, "raw_summary": {"new_count": 3737}},
                   "meta": {"guard": guard}}, ensure_ascii=False).encode("utf-8")


def http_error(code):
    return urllib.error.HTTPError("http://x/api/diff", code, "err", {},
                                  io.BytesIO(body))


M._cache.clear()
with mock.patch.object(M.urllib.request, "urlopen", side_effect=http_error(409)):
    payload, status = M._request_json("http://x/api/diff", allow_http=(409,))
check("D2.1 409 返回完整 payload", payload.get("ok") is False and status == 409)
check("D2.2 guard 倍率完整保留",
      (payload.get("data") or {}).get("guard", {}).get("from_segments") == 53)
check("D2.3 raw_summary 未被截断",
      (payload.get("data") or {}).get("raw_summary", {}).get("new_count") == 3737)

with mock.patch.object(M.urllib.request, "urlopen", side_effect=http_error(409)):
    try:
        M._request_json("http://x/api/diff", allow_http=())
        other_status_raises = False
    except RuntimeError as e:
        other_status_raises = "HTTP 409" in str(e)
check("D3.1 未放行的 409 仍抛 RuntimeError", other_status_raises)

# ── D4 工具真调用（桩掉 _request_json 作为 HTTP 层） ─────────────────
print()
print("[D4] 变化类工具输出")

captured = []
captured_kwargs = []


def valid_emergence_doc():
    row = {
        "id": "1000000001", "name": "Demo", "isGame": True,
        "signalType": "A_新品首发", "charts": ["free"],
        "liveNcc": 8, "spreadNcc": 12, "verify": {"liveNcc": 8, "daily": {"x": 1}},
        "score": {"total": 90, "speed": 30, "reach": 20, "rank": 25,
                  "big": 14, "bonus": 10, "penalty": 0, "trajectory": 13},
    }
    return {
        "dataDate": "2026-11-25", "window": ["2026-11-16", "2026-11-25"],
        "expansionDays": sorted(c.EXPANSION_DAYS), "chartWeight": c.chart_weights(),
        "funnel": {"firstHits": 100, "candidates": 90, "passedGate": 10,
                   "verified": 10, "realDiffusion": 4, "scaledOut": 1,
                   "trajectoryRejected": 1, "subjectRejected": 1, "scored": 1},
        "total": 1,
        "byLine": {"game": [copy.deepcopy(row)], "nongame": []},
        "signalTypes": {"A_新品首发": [copy.deepcopy(row)], "B_老品出海": []},
        "paidOnly": [],
    }


diff_200 = {
    "ok": True, "meta": None,
    "data": {
        "summary": {"new_count": 1100, "dropped_count": 925},
        "new_apps": [{"id": str(i), "name": "N%d" % i} for i in range(30)],
        "dropped_apps": [{"id": "d"}], "rank_changes": [{"id": "r"}],
        "watch_new": [], "guard": dict(guard, comparable=True, reason=None),
        "meta": {"from": "2026-11-24", "to": "2026-11-25",
                 "guard": dict(guard, comparable=True, reason=None)},
    }, "error": None,
}
trends = {
    "ok": True, "meta": None, "error": None,
    "data": {
        "window": {"from": "2026-11-18", "to": "2026-11-25", "days": 7},
        "summary": {"new_apps": 1100},
        "category_momentum": [{"category": "Games"}] * 30,
        "top_risers": [{"id": "u"}] * 30,
        "top_fallers": [{"id": "d"}] * 30,
        "watch_new_apps": [{"id": "w"}] * 30,
    },
}
history = {
    "ok": True, "meta": None, "error": None,
    "data": {
        "app": {"id": "6831317859", "name": "Tidy Room!"},
        "summary": {"days_observed": 5, "days_in_chart": 4,
                    "first_seen": "2026-11-21", "last_seen": "2026-11-25"},
        "timeline": [
            {"date": "2026-11-21", "best_rank": 30, "countries_count": 2},
            {"date": "2026-11-22", "best_rank": 25, "countries_count": 17},
            {"date": "2026-11-23", "best_rank": 20, "countries_count": 27},
            {"date": "2026-11-24", "best_rank": 10, "countries_count": 35},
            {"date": "2026-11-25", "best_rank": 2, "countries_count": 37},
        ],
    },
}


def fake_request(url, use_cache=False, allow_http=(), timeout=None):
    captured.append(url)
    captured_kwargs.append({"use_cache": use_cache, "timeout": timeout})
    if "/api/diff" in url:
        if "from=2026-11-20" in url:
            return ({"ok": False, "error": {"code": "NON_COMPARABLE_SNAPSHOTS",
                                            "message": "两日采集面不可比"},
                     "data": {"guard": guard, "raw_summary": {"new_count": 3737}},
                     "meta": {"guard": guard}}, 409)
        return diff_200, 200
    if "/api/trends" in url:
        return trends, 200
    if "/api/app/" in url and "/history" in url:
        return history, 200
    if url.endswith("emergence_report.json"):
        return valid_emergence_doc(), 200
    raise AssertionError("unexpected url: " + url)


M._cache.clear()
with mock.patch.object(M, "_request_json", side_effect=fake_request):
    bad = M.get_chart_diff.fn("2026-11-20", "2026-11-21") if hasattr(M.get_chart_diff, "fn") else M.get_chart_diff("2026-11-20", "2026-11-21")
    good = M.get_chart_diff.fn("2026-11-24", "2026-11-25") if hasattr(M.get_chart_diff, "fn") else M.get_chart_diff("2026-11-24", "2026-11-25")
    tr = M.get_trends.fn(7, 5) if hasattr(M.get_trends, "fn") else M.get_trends(7, 5)
    hist = M.get_app_history.fn("6831317859") if hasattr(M.get_app_history, "fn") else M.get_app_history("6831317859")
    em = M.get_emerging_opportunities.fn() if hasattr(M.get_emerging_opportunities, "fn") else M.get_emerging_opportunities()

check("D4.1 409 返回 usable=false",
      bad.get("usable") is False and bad.get("comparable") is False)
check("D4.2 409 带 guard 原因与 hint",
      "3.57" in (bad.get("reason") or "") and bool(bad.get("hint")))
check("D4.3 409 不带 newApps（不泄露伪信号）", "newApps" not in bad)
check("D4.4 409 保留 rawSummary 供排查",
      (bad.get("rawSummary") or {}).get("new_count") == 3737)
check("D4.5 200 返回 usable=true", good.get("usable") is True
      and good.get("comparable") is True)
check("D4.6 200 参数透传", "from=2026-11-24" in " ".join(captured))
check("D4.7 200 列表按 limit 裁剪",
      len(good["newApps"]) == 30 and good["httpStatus"] == 200)
check("D4.8 trends 列表裁剪 + counts 保留全量",
      len(tr["topRisers"]) == 5 and tr["counts"]["topRisers"] == 30)
check("D4.9 history derived 识别出「先铺量再提排名」",
      hist["derived"]["shape"] == "先铺量再提排名", str(hist["derived"]))
check("D4.10 history rankRise / coverageGrowth 正确",
      hist["derived"]["rankRise"] == 28
      and hist["derived"]["coverageGrowth"] == 35)
check("D4.11 history gapDays = 断档天数", hist["derived"]["gapDays"] == 1)
check("D4.12 history 注明未加权名次口径", "未加权" in hist["note"])
check("D4.13 emerging 通过契约断言并返回漏斗",
      em["usable"] is True and em["funnel"]["scored"] == 1)
check("D4.14 emerging 输出已裁剪掉 verify.daily",
      "verify" not in (em["opportunities"][0] if em["opportunities"] else {}))
check("D4.15 emerging 返回 scoreDetail",
      em["opportunities"][0]["scoreDetail"]["trajectory"] == 13)

# 过滤分支
with mock.patch.object(M, "_request_json", side_effect=fake_request):
    f = M.get_emerging_opportunities.fn("nongame") if hasattr(M.get_emerging_opportunities, "fn") else M.get_emerging_opportunities("nongame")
    s = M.get_emerging_opportunities.fn("all", "old") if hasattr(M.get_emerging_opportunities, "fn") else M.get_emerging_opportunities("all", "old")
    p = M.get_emerging_opportunities.fn("all", "all", 25, True) if hasattr(M.get_emerging_opportunities, "fn") else M.get_emerging_opportunities("all", "all", 25, True)
check("D4.16 game=nongame 过滤生效", f["matched"] == 0)
check("D4.17 signal=old 过滤生效", s["matched"] == 0)
check("D4.18 paid_only 过滤生效", p["matched"] == 0)

# ── D5 口径字典 ──────────────────────────────────────────────────────
print()
print("[D5] 口径字典来自唯一出处")
gl = M.get_metric_glossary.fn() if hasattr(M.get_metric_glossary, "fn") else M.get_metric_glossary()
check("D5.1 与 contract.glossary() 完全一致", gl == c.glossary())
check("D5.2 四粒度齐全", len(gl["newSignalKinds"]) == 4)
check("D5.3 大市场十国", len(gl["bigMarkets"]) == 10)
check("D5.4 权重与 market_tiers 一致", gl["chartWeight"] == c.chart_weights())
check("D5.5 shape / trajectoryShape 口径分歧随 glossary 下发",
      gl.get("derivedShapeCaveat", {}).get("comparable") is False
      and gl["derivedShapeCaveat"] == c.DERIVED_SHAPE_CAVEAT)

# ── D6 慢端点护栏：窗口下推 + 按调用放宽超时 ────────────────────────
print()
print("[D6] get_app_history 慢端点护栏")
gh = getattr(M.get_app_history, "fn", M.get_app_history)
gd = getattr(M.get_chart_diff, "fn", M.get_chart_diff)
check("D6.1 SLOW_TIMEOUT 严格大于全局 HTTP_TIMEOUT",
      M.SLOW_TIMEOUT > M.HTTP_TIMEOUT,
      "%s vs %s" % (M.SLOW_TIMEOUT, M.HTTP_TIMEOUT))

M._cache.clear()
captured.clear()
captured_kwargs.clear()
with mock.patch.object(M, "_request_json", side_effect=fake_request):
    h14 = gh("6831317859", 14)
    h0 = gh("6831317859")
    gd("2026-11-24", "2026-11-25")
check("D6.2 days>0 窗口下推到 API",
      "days=14" in captured[0], str(captured[0]))
check("D6.3 days=0 保持全历史且不带 days 参数",
      "/history" in captured[1] and "days=" not in captured[1], str(captured[1]))
check("D6.4 慢端点按调用放宽超时",
      all(k["timeout"] == M.SLOW_TIMEOUT for k in captured_kwargs[:2]),
      str(captured_kwargs[:2]))
check("D6.5 慢端点启用 300s 结果缓存",
      all(k["use_cache"] for k in captured_kwargs[:2]), str(captured_kwargs[:2]))
check("D6.6 普通工具未全局放宽超时",
      captured_kwargs[-1]["timeout"] is None, str(captured_kwargs[-1]))
check("D6.7 返回窗口元数据",
      h14["window"]["requestedDays"] == 14
      and h14["window"]["slowEndpoint"] is True, str(h14.get("window")))
check("D6.8 全历史标记正确",
      h0["window"]["fullHistory"] is True
      and h0["window"]["requestedDays"] is None, str(h0.get("window")))
check("D6.9 note 同时保留口径与慢端点提示",
      "未加权" in h14["note"] and "73s" in h14["note"])
check("D6.9b derived 只能按窗口算且明确不可与 trajectoryShape 比较",
      h14["window"]["derivedScope"] == "window-only"
      and "trajectoryShape" in h14["note"] and "不可直接比较" in h14["note"])


class _Resp(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


raw_history = json.dumps(history, ensure_ascii=False).encode("utf-8")
seen_timeouts = []


def _urlopen(req, timeout=None):
    seen_timeouts.append(timeout)
    return _Resp(raw_history)


M._cache.clear()
with mock.patch.object(M.urllib.request, "urlopen", side_effect=_urlopen):
    gh("6831317859", 14)
    gh("6831317859", 14)
check("D6.10 同一 App 二次调用命中缓存不再发 HTTP",
      len(seen_timeouts) == 1, str(len(seen_timeouts)))
check("D6.11 urlopen 实际收到 SLOW_TIMEOUT",
      seen_timeouts == [M.SLOW_TIMEOUT], str(seen_timeouts))

print()
print("通过 %d / 失败 %d" % (len(PASSED), len(FAILED)))
if FAILED:
    for name, detail in FAILED:
        print("  - %s: %s" % (name, detail))
    sys.exit(1)
print("✅ P1-1 MCP 跨日聚合工具测试通过")
