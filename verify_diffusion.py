#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""第二阶段：对新涌现候选做**逐日核验**，识别真扩散 vs 补采伪扩散。

🔴🔴 为什么必须有第二阶段（11-25 实测踩坑）
─────────────────────────────────────────────────────────────
第一阶段（scan_new_emergence.py）用 API 的 new_kind 粒度筛，结果里混着两类：
  A. 真扩散 —— App 这几天真的在**新增国家**上榜（如 Tidy Room! 4 天从 1 国到 37 国）
  B. 补采伪扩散 —— 11-22 采集扩到 63 国后，**所有老品**一次性在所有国家
                  「首次入档」，marketFirstToday 全部误报为「新市场首登」。
     实测证据：Sled Surfers / Coin Master / Angry Birds 2 等
     chartDays=91（= 采集历史全量），却被标成 market 首登。

🔴 唯一可靠的判据 = **逐日差分**：
   今天在榜的国家集合 ⊃ 昨天在榜的国家集合 → 新增的国家 = 真扩散。
   采集扩容不会让老品「昨天不在、今天在」，因为它昨天也在（只是当时没采到那个国）。

⚠️ 但逐日差分有反向陷阱：扩容日当天，老品在**新采的国家**上「昨天没数据」。
   → 判据必须是：**该国在扩容前有采集历史**（老国）才能算真扩散。
   → 实操：用「昨天的 appear」做差集；若昨天该 App 在该国**有数据但不在榜**，
      才是真掉榜/真新进。

运行：python3 verify_diffusion.py
  # 默认读站点根目录 emergence_scan.json，输出 emergence_verified.json

🔴 P0-2（11-25 审查整改）：逐日索引同时保留「当日加权最优名次 wRank」，
   并用 emergence_trajectory 提炼爬升速度 / 先铺量再提排名 / 断档重回。
   这些轨迹特征会进入 score_emergence 的准入与打分，不再只用于展示。

🔴🔴 R1（11-26 整改）：真扩散判据 = **净新增**，不是环比求和。
─────────────────────────────────────────────────────────────────────
旧口径 postExpansionAddedCcs = Σ(当日 − 前一日) 逐日累加，有两个漏洞：
  ① 掉榜又回榜的同一个国家被重复计入；
  ② 不扣除「扩容前就在榜、扩容日整批剔除、之后又回来」的国家。
实测铁证（Blitzer.de PRO，chartDays=93 的老品）：
  gb 11-16 起在榜 → 11-21 后消失 → 11-23 回榜；
  eg 11-16~11-18 在榜 → 掉 5 天 → 11-24 回榜；ar 才是唯一真新增。
  旧口径 = 3（gb/eg/ar）→ isRealDiffusion=True → 霸榜头名。
  净新增口径 = 1（仅 ar）→ 不满足 ≥3 → 出局。
净新增 = 当日在榜 − 扩容前（含扩容日之前所有天）曾在榜的国家集合。
实现 = net_new_after_expansion()（纯函数）；旧字段 postExpansionEvents 改名
postExpansionDailyEvents，明示只是诊断明细、不可累加当扩散计数。
🔴 下游三处同步：score_emergence.speed_score / backtest_emergence_recall.
post_expansion_added / MCP get_emerging_opportunities。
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
import emergence_trajectory as ET  # noqa: E402
import opportunity_contract as contract  # noqa: E402


def maybe_install_mem_guard(limit_mb=1200):
    """🔴 逐日索引是内存峰值最高的一步，服务器侧必须自带自尽护栏。

    与 scan_new_emergence.py 同口径：只在生产机安装，本机调试不受影响。
    """
    if not os.path.isdir("/www/wwwroot/opening"):
        return False
    import mem_guard
    mem_guard.install(limit_mb=limit_mb)
    return True


maybe_install_mem_guard()

API_BASE = os.environ.get("APPSTORE_API_BASE", "https://opening.yan.pub").rstrip("/")
API_KEY = os.environ.get("APPSTORE_API_KEY", "")
API_HOST = os.environ.get("APPSTORE_API_HOST", "").strip()
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
HTTP_TIMEOUT = 180
# 🔴 11-29：API 重试（冷启动 17.46s + systemd 重启窗口）
API_RETRY = 4
API_RETRY_WAIT = 20

# 🔴🔴 11-29：本地直读快照路径（DATA 目录）。
#   背景：verify 要为**窗口内每一天**建全量索引（10 天 × 6679 App）。
#   走 API 时每次请求都要在 api_server 进程里全量构建（build_apps 100MB +
#   build_history 68MB）→ 10 个日期 × 并发 → api_server 撞 MemoryHigh
#   → 线程卡 D 状态 → 整体假死（实测 36 并发全部 300 秒超时）。
#   → 本地直读：build_apps 用的 iter_snapshots_latest 每段只取最新一份（51 份），
#     峰值约 20MB，单进程逐日处理完全不碰 api_server 的内存。
#   🔴 口径等价性：走的是同一批快照文件、同一套 weighted_best_rank 权重、
#      同样的「每段最新一份」选择规则 → 索引内容与 API 路径一致。
#   🔴 额外好处：不受 /api/raw 的 limit=2000 截断影响（D1 的真正根因）。
DATA = os.path.join(BASE, "data")
DEFAULT_CANDIDATES = os.path.join(BASE, "emergence_scan.json")
DEFAULT_OUT = os.path.join(BASE, "emergence_verified.json")

# 🔴 P1-2：采集扩容日唯一出处 = opportunity_contract.EXPANSION_DAYS。
#    这一天的「新增国家」不可信（当天全量首次入档）。
COLLECTION_EXPANSION_DAYS = set(contract.EXPANSION_DAYS)
EXPANSION_LAST = max(COLLECTION_EXPANSION_DAYS)


def is_watch_candidate(c, min_live: int) -> bool:
    """R6 观察名单候选判据（纯函数，可单测）。**不借用 scan 的 pass 开关。**

    🔴 11-26 线上重跑发现 watchlist 恒为 0：上一版写成
       `c.get("pass") and liveNcc < min_live and bigHits`。但
       pass = pass_breadth ∨ pass_big —— liveNcc<3 时 pass_breadth 必为 False，
       只能走 pass_big（要求 bigRank ≤10 **且** chartDays ≥7）。四重叠加后
       线上 76 个「live<3 ∧ 命中大市场」样本全部落选（66 个 bigRank>10、10 个 chartDays<7）。
    🔴 观察层是人工复核入口，不是主池的影子 → 用自己的宽松判据：
         ① liveNcc < min_live（≥门槛的是主池样本）
         ② 命中大市场
         ③ 大市场等效名次 ≤ WATCH_BIG_RANK_MAX（20；主池直通 10）
         ④ 在榜 ≥ WATCH_MIN_SEEN_DAYS（3；主池直通 7）
       净新增 >0 的条件在 verify 逐日核验之后才判（watch_pool），不在此处。
    """
    if (c.get("liveNcc") or 0) >= min_live:
        return False
    if not c.get("bigHits"):
        return False
    rank = c.get("bigRank")
    if not isinstance(rank, (int, float)) or rank > contract.WATCH_BIG_RANK_MAX:
        return False
    return (c.get("chartDays") or 0) >= contract.WATCH_MIN_SEEN_DAYS


def _api_key() -> str:
    """取 API Key：环境变量优先，其次 api_keys.txt 第一行有效 key。

    🔴 与 api_server._load_keys / scan_new_emergence._api_key 同口径：
    逐行跳过 ``#`` 注释、支持 ``admin:`` 前缀，并强制 ASCII 校验，
    防止中文说明行进入 Authorization header 触发 UnicodeEncodeError。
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
        raise SystemExit("未配置 API Key")
    bad = [c for c in API_KEY if ord(c) > 127 or ord(c) < 32]
    if bad:
        raise SystemExit(
            "API Key 含非 ASCII/控制字符，疑似读进了注释行；"
            "检查 api_keys.txt 首行是否为 '#' 注释")
    return API_KEY


def api(path: str, params: dict | None = None, raw: bool = False):
    """请求 API。raw=True 时返回完整信封 {ok,data,meta,error}（拿 meta.total_matched）。

    🔴 D1（11-29）：翻页拉全量必须知道总数（meta.total_matched），
       旧实现只返回 data → 无法判断有没有被 limit 截断。
    🔴🔴 11-29 加重试：API 冷启动（刚被 OOM kill 重启）实测首次请求 17.46 秒；
       verify 要发 60+ 次请求，任一次撞上重启窗口就整条链路失败。
       只重试瞬时错误（超时 / 5xx / 连接错误），4xx 直接抛（重试也没用）。
    """
    url = API_BASE + path
    if params:
        clean = {k: v for k, v in params.items() if v not in (None, "", [], 0)}
        if clean:
            url += "?" + urllib.parse.urlencode(clean, doseq=True)
    headers = {
        "Authorization": f"Bearer {_api_key()}",
        "Accept": "application/json",
        "User-Agent": "appstore-tracker-verify/1.0",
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
                if raw:
                    return payload
                return payload.get("data")
            return payload
        except urllib.error.HTTPError as e:
            last_err = e
            if 400 <= e.code < 500:
                raise
        except Exception as e:
            last_err = e
        if attempt < API_RETRY - 1:
            wait = API_RETRY_WAIT * (attempt + 1)
            print(f"    ! API 失败（{type(last_err).__name__}: {last_err}）"
                  f"→ {wait}s 后重试 [{attempt+1}/{API_RETRY-1}]", flush=True)
            time.sleep(wait)
    raise RuntimeError(f"API 请求 {path} 连续 {API_RETRY} 次失败：{last_err}")


def fetch_day_index_local(data_date: str) -> dict:
    """🔴🔴 11-29：直接从 data/ 快照建某天的全量索引（不走 API）。

    返回与 fetch_day_index 完全同构的 dict：
        {app_id: {"ccs": set[str], "segs": int, "wRank": float, "rawRank": int|None}}

    🔴 为什么必须本地直读（事故后重构）
    ------------------------------------------------------------------
    走 API 时，**每一天**的索引都要在 api_server 进程里全量构建
    （build_apps 峰值 100MB + build_history 68MB）。verify 要 10 天 →
    10 个不同缓存 key → 并发构建 → api_server 撞 MemoryHigh →
    线程卡 D 状态（mem_cgroup_handle_over_high，不可中断）→ 整体假死。
    实测：36 并发请求全部 300 秒超时，API 连 /api/meta 都要 200 秒。
    → 本地直读完全绕开 api_server 的内存，也顺带解决 D1 的 limit 截断。

    🔴 口径等价性（必须成立，否则线上/回测会脱节）
    ------------------------------------------------------------------
    · 快照选择：与 build_apps 一致，用 appstore_feed.iter_snapshots_latest
      的「每段最新一份」规则（cutoff = data_date 23:59:59）。
    · 名次口径：rank 就是**该段内名次**（每份快照就是一段 cc×榜型）。
    · wRank：market_tiers.weighted_best_rank（与 API 路径同一套权重）。
    · rawRank：全部段里的最小名次。
    · segs：出现的 (cc, 榜型) 段数。
    · ccs：在榜国家集合。
    → 与 API 路径逐字段一致。

    🔴 内存：每段文件读进来只提取 (app_id, rank) 后立刻丢弃；
      最终只留紧凑索引（6679 个 App × 约 200 字节 ≈ 1.5MB）。
    """
    import appstore_feed as feed
    import generate_raw as rawmod
    snaps = feed.iter_snapshots_latest(rawmod.DATA,
                                       cutoff_ts=data_date + "T23:59:59")
    idx: dict = {}
    for (cc, typ), snap in snaps.items():
        rows = (snap or {}).get("charts") or []
        for row in rows:
            aid = str(row.get("app_id") or row.get("id") or "")
            if not aid:
                continue
            rk = row.get("rank")
            if isinstance(rk, dict):
                # 同名多版本时取更小名次（与 API 路径一致）
                vals = [v for v in rk.values() if isinstance(v, int) and v > 0]
                rk = min(vals) if vals else None
            if not isinstance(rk, int) or rk <= 0:
                continue
            rec = idx.get(aid)
            if rec is None:
                rec = idx[aid] = {"ccs": set(), "segs": 0, "wRank": 999, "rawRank": 999,
                                  "_by_chart": {}}
            rec["ccs"].add(cc)
            rec["segs"] += 1
            if rk < rec["rawRank"]:
                rec["rawRank"] = rk
            d = rec["_by_chart"].setdefault(typ, {})
            if cc not in d or rk < d[cc]:
                d[cc] = rk
    # 收尾：算加权名次，丢掉临时结构
    for rec in idx.values():
        w = market_tiers.weighted_best_rank(rec.pop("_by_chart"))
        rec["wRank"] = w if w < 999 else (float(rec["rawRank"]) if rec["rawRank"] < 999 else 999)
        if rec["rawRank"] >= 999:
            rec["rawRank"] = None
    return idx


def fetch_day_index(data_date: str) -> dict:
    """拉某天全量在榜 App 的「国家集合 + 加权最优名次」索引。

    🔴 /api/raw 的 limit 上限是 2000（超过会 400）→ 必须按
       game × chart 拆成 6 次请求才能覆盖全量 6694 个 App。
    🔴 内存：只留 app_id → {ccs:set, wRank, rawRank}，不保留完整 app 对象。
    🔴 P0-2：wRank = min(各榜名次 / 该榜权重)，与 market_tiers 生产口径一致。

    🔴🔴 D1（11-29 修复）：**必须翻页拉全量，不能只取第一页**。
       旧实现每个 (game, chart) 只请求一次 limit=2000，而 nongame/free 实测
       total_matched=2623 → 每类静默丢弃 600–1800 个小国 App。
       后果：小国 App 从 daily 索引里消失 → 轨迹闸门误判「稳定窗口在榜观测不足
       2 天」→ 被剔除。实测 11-27 有 4 个 App 明明连续在榜（Lefties 在
       11-23/25/27/28/29 都在），却被判观测不足 2 天。
       → 现在按 offset 循环翻页，meta.total_matched 是权威总数。
       🔴 翻页必须防死循环：returned=0 或 offset 不前进就停。
    """
    idx: dict = {}
    for game in ("game", "nongame"):
        for chart in ("free", "paid", "grossing"):
            offset = 0
            fetched = 0
            total = None
            while True:
                try:
                    payload = api("/api/raw", {
                        "game": game, "chart": chart, "data_date": data_date,
                        "limit": 2000, "offset": offset,
                    }, raw=True)
                except Exception as e:
                    print(f"    ! {data_date} {game}/{chart} offset={offset} 失败：{e}",
                          flush=True)
                    break
                apps = (payload.get("data") if isinstance(payload, dict) else payload) or []
                meta = (payload.get("meta") or {}) if isinstance(payload, dict) else {}
                if total is None:
                    total = meta.get("total_matched")
                if not apps:
                    break
                for a in apps:
                    aid = str(a.get("id"))
                    appear = a.get("appear") or []
                    ccs = {ap.get("c") for ap in appear if ap.get("c")}
                    segs = {(ap.get("c"), ap.get("t")) for ap in appear
                            if ap.get("c") and ap.get("t")}
                    by_chart: dict = {}
                    raw_rank = 999
                    for ap in appear:
                        cc = ap.get("c")
                        rk = ap.get("rank")
                        typ = ap.get("t")
                        if not cc or not isinstance(rk, int) or rk <= 0:
                            continue
                        if rk < raw_rank:
                            raw_rank = rk
                        if typ:
                            d = by_chart.setdefault(typ, {})
                            if cc not in d or rk < d[cc]:
                                d[cc] = rk
                    w_rank = market_tiers.weighted_best_rank(by_chart)
                    if w_rank >= 999 and raw_rank < 999:
                        w_rank = float(raw_rank)
                    rec = idx.get(aid)
                    if rec is None:
                        idx[aid] = {
                            "ccs": set(ccs), "segs": len(segs),
                            "wRank": w_rank,
                            "rawRank": raw_rank if raw_rank < 999 else None,
                        }
                    else:
                        rec["ccs"] |= ccs
                        rec["segs"] = max(rec["segs"], len(segs))
                        if w_rank < rec["wRank"]:
                            rec["wRank"] = w_rank
                        if raw_rank < (rec["rawRank"] or 999):
                            rec["rawRank"] = raw_rank
                offset += len(apps)
                fetched += len(apps)
                # 🔴 11-29：每页处理完立刻释放（翻页时旧页的 app 对象还在
                #    apps 变量里 → 累积到下一页 → 内存翻倍）。
                apps = None
                # 🔴 死循环防护：没数据 / 已达总数 → 停
                if total is not None and offset >= total:
                    break
            if total is not None and fetched < total:
                print(f"    ! {data_date} {game}/{chart} 只拉到 {fetched}/{total}"
                      f"（可能有截断）", flush=True)
            # 🔴 11-29：原来在这里 `del apps`（请求失败时 apps 未定义 →
            #    UnboundLocalError 掩盖真正的错误）。改为在循环体内及时释放。
            apps = None
    return idx


def net_new_after_expansion(daily: dict, window: list, expansion_days) -> tuple:
    """R1 净新增口径（纯函数，可被单元测试注入合成数据）。

    返回 (post_added_ccs: list[str], post_events: list[dict])：
      · post_added_ccs = 当日在榜 − 基线日（含）之前曾在榜的国家
        → 只认「基线前从未在榜、之后才首次出现」的国家 = 真扩散。
      · post_events    = 逐日环比明细（诊断用，🔴 不可累加当扩散计数）。

    🔴 为什么不用 Σ(当日−前一日)：
      掉榜又回榜的国家会被重复计入（Blitzer 的 gb/eg 正是这样被算成扩散的）。

    🔴🔴 基线日选择（与 backtest_emergence_recall.post_expansion_added 完全一致）：
      · 窗口内有采集扩容日 → 基线 = 最晚扩容日。扩容日当天 63 国全量首次入档，
        当天新增全是补采 → 必须算作「已知」。这是 11-21 扩容后的当前生产情形。
      · 窗口内无扩容日       → 基线 = 窗口首日。
        ⚠️ 这是扩容日滑出 10 天窗口后（2026-12-01 起）的必然情形。
        若此时仍用「窗口首日之前」当基线 → pre_seen 恒空 → 当日全部国家都算净新增
        → 老品被整批误判真扩散。所以必须退化到「首日 = 基线」。
    🔴 两处（生产 / 回测）必须同一公式，否则回测与生产脱节。
    """
    exp = set(expansion_days or contract.EXPANSION_DAYS)
    win = [str(d) for d in (window or [])]
    if not win:
        return [], []
    exp_in_win = [d for d in win if d in exp]
    cutoff = max(exp_in_win) if exp_in_win else win[0]

    pre_seen = set()
    for d in win:
        if d > cutoff:
            break
        pre_seen |= set((daily.get(d) or {}).get("ccs") or [])

    latest = win[-1]
    today_ccs = set((daily.get(latest) or {}).get("ccs") or [])
    post_added_ccs = sorted(today_ccs - pre_seen)

    # 逐日环比明细：只在基线日之后算（扩容日 / 首日当天的新增是补采，不算）
    post_events = []
    prev = None
    for d in win:
        cur = set((daily.get(d) or {}).get("ccs") or [])
        if prev is not None and d > cutoff:
            added = sorted(cur - prev)
            if added:
                post_events.append({"date": d, "added": added, "n": len(added)})
        prev = cur
    return post_added_ccs, post_events


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidates", default=DEFAULT_CANDIDATES)
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--min-live", type=int, default=3,
                    help="当日在榜国家数下限（生产门槛）")
    ap.add_argument("--days", type=int, default=10)
    args = ap.parse_args()

    src = json.load(open(args.candidates, encoding="utf-8"))
    meta = api("/api/meta")
    latest = meta["data_date"]
    all_dates = set(meta.get("available_dates") or [])
    end = date.fromisoformat(latest)

    # 🔴 只核验第一阶段过门槛的候选
    cands = [c for c in src["candidates"]
             if c.get("pass") and c.get("liveNcc", 0) >= args.min_live]
    # 🔴🔴 R6（11-26 整改）：观察名单候选 = liveNcc < min_live 但已命中大市场。
    #    以前这批在 verify 入口就被丢弃，连逐日核验都没做 → 「进了美国榜但只覆盖 2 国」
    #    这种强信号彻底不可见。现在纳入核验（day_index 是全量索引，零额外请求），
    #    但单独归入 watchPool，绝不进 realDiffusion / 主池。
    #    🔴 边界：watchPool 只要求 post_added > 0（有扩散迹象），不要求 ≥3。
    #
    # 🔴🔴 11-26 线上重跑发现 watchlist 恒为 0 —— 上一版借用 `pass` 筛观察候选，
    #    而 pass = pass_breadth ∨ pass_big：liveNcc<3 时只能走 pass_big，它要求
    #    「大市场等效名次 ≤10 **且** 在榜 ≥7 天」。四重叠加 → 线上一个都没有。
    #    观察层是人工复核入口，不是主池的影子 → **不借用 pass**，用自己的判据：
    #      ① liveNcc < min_live（否则是主池样本）
    #      ② 命中大市场
    #      ③ 大市场等效名次 ≤ WATCH_BIG_RANK_MAX（20；主池直通是 10）
    #      ④ 在榜 ≥ WATCH_MIN_SEEN_DAYS（3；主池直通是 7）
    #    注意 scan 的 candidates = 排除主体后的全部行（不要求 pass），这批样本就在其中。
    #    判据抽成 is_watch_candidate()（纯函数，有单测）——🔴 测试必须测这个生产者，
    #    不能只测 emit.build_watchlist 那个消费者：消费者喂现成的行当然对，
    #    但线上从来没有行能到达它（R2⊗R5 同构的盲区）。
    watch_cands = [c for c in src["candidates"] if is_watch_candidate(c, args.min_live)]
    print(f"待核验候选 {len(cands)} 个（数据日 {latest}）｜观察候选 {len(watch_cands)} 个")

    # 🔴 逐日建全量索引（每天 6 次请求）
    window = []
    for k in range(args.days):
        d = (end - timedelta(days=k)).isoformat()
        if d in all_dates:
            window.append(d)
    window = sorted(window)
    day_index: dict = {}
    for d in window:
        # 🔴 11-29：优先本地直读快照（不碰 api_server 的内存，且不受 limit 截断）。
        #    本地失败（快照缺失/结构异常）→ 回退 API 路径，保证不中断。
        try:
            idx = fetch_day_index_local(d)
            if not idx:
                raise RuntimeError("本地索引为空")
            day_index[d] = idx
            print(f"  索引 {d}: {len(idx)} 个 App（本地快照）", flush=True)
            continue
        except Exception as e:
            print(f"  ! {d} 本地索引失败（{e}）→ 回退 API", flush=True)
        day_index[d] = fetch_day_index(d)
        print(f"  索引 {d}: {len(day_index[d])} 个 App（API）", flush=True)

    results = []
    watch_results = []
    for c in list(cands) + list(watch_cands):
        aid = str(c["id"])
        is_watch = c in watch_cands
        daily = {}
        for d in window:
            rec = day_index[d].get(aid)
            daily[d] = {
                "ccs": sorted(rec["ccs"]) if rec else [],
                "segs": rec["segs"] if rec else 0,
                "present": rec is not None,
                # 🔴 P0-2：逐日等效名次，供轨迹特征使用。
                "wRank": round(rec["wRank"], 2) if rec and rec["wRank"] < 999 else None,
                "rawRank": rec["rawRank"] if rec else None,
            }
        today = daily.get(latest) or {"ccs": [], "segs": 0, "present": False}
        prev_days = sorted(d for d in daily if d < latest)

        # 🔴 真扩散：逐日新增的国家（排除扩容日当天）
        new_cc_events = []
        prev = None
        for d in window:
            cur = set(daily[d]["ccs"])
            if prev is not None:
                added = sorted(cur - prev)
                if added and d not in COLLECTION_EXPANSION_DAYS:
                    new_cc_events.append({"date": d, "added": added, "n": len(added)})
            prev = cur
        total_added = sum(e["n"] for e in new_cc_events)

        yest = prev_days[-1] if prev_days else None
        y_added_ccs = sorted(set(today["ccs"]) - set(daily[yest]["ccs"])) if yest else []
        y_added = len(y_added_ccs)

        # 🔴 基线日选择：采集扩容前的最后一天（实测 11-21 从 ~3100 跳到 5979）。
        #    用「窗口首日」当基线是错的 —— 首日覆盖最小，growth 会虚高。
        #    基线必须是扩容前最后一个完整采集日，才能量出「扩容后新增了什么」。
        pre_expansion = [d for d in window if d not in COLLECTION_EXPANSION_DAYS
                         and d < min(COLLECTION_EXPANSION_DAYS)]
        base_day = pre_expansion[-1] if pre_expansion else window[0]
        base_n = len(daily[base_day]["ccs"])
        growth_after_base = len(today["ccs"]) - base_n
        first_day = window[0]
        first_n = len(daily[first_day]["ccs"])
        # 扩容日当天新增的国家 = 伪扩散（一次性补采）
        expansion_added = []
        if EXPANSION_LAST in daily:
            expansion_added = sorted(set(daily[EXPANSION_LAST]["ccs"]) - set(daily[base_day]["ccs"]))

        # 🔴🔴 关键：真扩散必须发生在**采集面稳定之后**。
        #    实测采集面：11-16~11-20 每天 ~3100 个 App（17 国口径）
        #                11-21 起 ~6000 个 App（63 国口径）
        #    → 11-21 当天的新增全是「补采」，不是「扩散」。
        #    → 11-21 之后（11-22~11-25）的新增才可能是真扩散。
        #
        # 🔴🔴 R1（11-26 整改）：判据必须是**净新增**，不是环比求和。
        #    旧口径 post_added = Σ(当日 − 前一日) 逐日累加：
        #      · 同一个国家掉榜又回榜会被重复计入
        #      · 不扣除「扩容前就在榜、扩容日被剔除、之后又回来」的国家
        #    实测铁证（Blitzer.de PRO）：gb 11-16 起在榜 → 11-21 后消失 → 11-23 回榜；
        #    eg 11-16~11-18 在榜 → 掉 5 天 → 11-24 回榜。两国都是回榜，不是扩散。
        #    旧口径算出 post_added=3（gb/eg/ar）→ isRealDiffusion=True → 霸榜头名。
        #    净新增口径只认「扩容前从未在榜 + 扩容日补采不算 + 之后首次出现」的国家。
        #    → Blitzer 净新增 = 1（仅 ar）→ 不再满足 ≥3 → 出局。
        #    🔴 下游三处必须同步换口径，否则回测与生产脱节：
        #      ① score_emergence.speed_score 吃的就是这个 postExpansionAddedCcs；
        #      ② backtest_emergence_recall.post_expansion_added 必须是同一公式；
        #      ③ MCP get_emerging_opportunities 透传该字段。
        #    实现见 net_new_after_expansion()（纯函数，可单测）。
        #    🔴 入参传整个扩容日集合而非 EXPANSION_LAST：窗口内无扩容日时
        #       （扩容日滑出 10 天窗后必然发生）要退化到「首日 = 基线」，
        #       否则 pre_seen 恒空 → 当日全部国家被误判净新增。
        post_added_ccs, post_events = net_new_after_expansion(
            daily, window, COLLECTION_EXPANSION_DAYS)
        post_added = len(post_added_ccs)

        r = dict(c)
        r["verify"] = {
            "daily": daily,
            "liveNcc": len(today["ccs"]),
            "liveSegs": today["segs"],
            "newCcEvents": new_cc_events,
            "totalAddedCcs": total_added,
            "postExpansionAddedCcs": post_added,
            "postExpansionAddedList": post_added_ccs,
            # 🔴 R1：字段改名，明示这是「逐日环比诊断明细」，不是净新增口径。
            #    旧名 postExpansionEvents 会被下游误当成扩散计数累加 → 回榜被算扩散。
            "postExpansionDailyEvents": post_events,
            "yesterdayAddedCcs": y_added_ccs,
            "yesterdayAddedN": y_added,
            "baseDay": base_day,
            "baseDayNcc": base_n,
            "firstDay": first_day,
            "firstDayNcc": first_n,
            "growthAfterBase": growth_after_base,
            "expansionAddedCcs": expansion_added,
            # 🔴 真扩散 = 采集面稳定后（11-21 之后）新增国家数 ≥ 3
            "isRealDiffusion": post_added >= 3,
            # 🔴 补采特征：扩容日一次性补齐，之后零增长
            "looksBackfill": (growth_after_base <= 1 and base_n >= 10
                              and (c.get("chartDays") or 0) >= 60),
        }
        # 🔴 P0-2：逐日轨迹只在扩容后稳定窗口计算，避免把补采 0→N 国当扩散。
        r["verify"]["trajectory"] = ET.trajectory_features(
            daily, window, COLLECTION_EXPANSION_DAYS)
        # 🔴 R6：观察候选单独归池，绝不进 results（否则会污染 realDiffusion/漏斗）。
        if is_watch:
            watch_results.append(r)
        else:
            results.append(r)
    # 🔴 内存：索引用完即释放
    day_index.clear()

    real = [r for r in results if r["verify"]["isRealDiffusion"]]
    # 🔴 R6：观察名单只保留「扩容后有净新增」的边缘样本（>0 即可，不要求 ≥3）。
    watch_pool = [r for r in watch_results if r["verify"]["postExpansionAddedCcs"] > 0]
    out = {
        "dataDate": latest,
        "window": window,
        "expansionDays": sorted(COLLECTION_EXPANSION_DAYS),
        "trajectoryEnabled": True,
        "total": len(results),
        "realDiffusion": real,
        "backfillLookalike": [r for r in results if r["verify"]["looksBackfill"]],
        "all": results,
        # 🔴 R6：观察池（liveNcc<3 但命中大市场 + 有净新增）。不进 realDiffusion，
        #    不计入 verifySummary / funnel；由 emit 阶段 cap 到 30 条渲染折叠区。
        "watchPool": watch_pool,
        # 🔴 把上游计数透传给打分/HTML，漏斗才能逐段对得上。
        #    totalFirst = 双口径去重命中（扩容日已剔除）；excludedCount = 大厂等主体排除。
        "scanSummary": {
            "firstHits": src.get("totalFirst"),
            "excludedSubjects": src.get("excludedCount"),
            "candidates": len(src.get("candidates") or []),
            "passedGate": len(src.get("passed") or []),
            "verifiedInput": len(cands),
            "scanWindow": src.get("window"),
            "days": src.get("days"),
        },
        "verifySummary": {
            "verified": len(results),
            "realDiffusion": len(real),
            "nonDiffusion": len(results) - len(real),
        },
    }
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"\n真扩散 {len(out['realDiffusion'])}｜补采疑似 {len(out['backfillLookalike'])}"
          f"｜总核验 {len(results)}\n→ {args.out}")


if __name__ == "__main__":
    main()
