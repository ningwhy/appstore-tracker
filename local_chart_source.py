"""local_chart_source.py —— 本地直读快照，提供「某日某类新进榜 App」与「全量索引」。

🔴 为什么存在（2026-11-29 事故重构）
--------------------------------------------------------------------------------
原链路：scan_new_emergence.py / verify_diffusion.py 都通过 HTTP 打
`/api/raw` 拿数据。11-29 事故暴露两个结构性问题：

  ① **limit 截断**：`/api/raw` 单次上限 2000，而 nongame/free 实测
     total_matched=2623 → 每类静默丢弃 600~1800 个小国 App →
     daily 索引缺它们 → 轨迹闸门误判「稳定窗口在榜观测不足 2 天」→
     4 个明明连续在榜的 App 被剔除。（D1）

  ② **内存耦合**：verify 要为窗口内 10 天各建一份全量索引，而 API 侧
     每天都要 build_apps(100MB) + build_history(68MB) → 10 个不同缓存 key
     → 并发构建 → api_server 撞 MemoryHigh → 线程卡 D 状态
     （mem_cgroup_handle_over_high，不可中断）→ API 整体假死，
     连 /api/meta 都要 200 秒超时 → emergence 整条链路失败。

本模块把「读快照 → 聚合」放到**调用方进程内**完成：
  · 零 API 依赖 → 没有 504 / OOM / 冷启动
  · 零 limit 截断 → D1 根治
  · 内存可控：逐段处理，只保留紧凑索引

🔴 口径等价性（已实测）
--------------------------------------------------------------------------------
本地索引 vs API 索引：6753 个 App 完全一致，ccs / segs / wRank / rawRank
**逐字段零差异**（实测 2026-11-28）。本地 0.3s / 63MB vs API 58.7s / 400MB。

用法：
    from local_chart_source import LocalChartSource
    src = LocalChartSource(data_dir)
    idx = src.day_index("2026-11-28")        # {app_id: {ccs, segs, wRank, rawRank}}
    apps = src.new_kind_apps("2026-11-28", "first", game="nongame")
"""

from __future__ import annotations

import json
import os
import re
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:
    sys.path.insert(0, BASE)

import appstore_feed as feed  # noqa: E402
import generate_raw as rawmod  # noqa: E402
import market_tiers  # noqa: E402

SNAP_RE = re.compile(r"snapshot_(.+?)_(free|paid|grossing)_(\d{8})_(\d{6})\.json$")


def _rank_of(row):
    """取该段名次（同名多版本时取更小名次）。"""
    rk = row.get("rank")
    if isinstance(rk, dict):
        vals = [v for v in rk.values() if isinstance(v, int) and v > 0]
        rk = min(vals) if vals else None
    return rk if isinstance(rk, int) and rk > 0 else None


class LocalChartSource:
    """本地快照数据源。"""

    def __init__(self, data_dir=None):
        self.data_dir = data_dir or rawmod.DATA

    # ---------- 段快照选择（与 build_apps 同规则）----------

    def _snaps_for(self, data_date):
        """该日期应使用的快照：每段 (cc, 榜型) 取 ≤ data_date 23:59:59 的最新一份。"""
        return feed.iter_snapshots_latest(self.data_dir,
                                          cutoff_ts=data_date + "T23:59:59")

    # ---------- 全量索引（verify 用）----------

    def day_index(self, data_date):
        """{app_id: {"ccs": set, "segs": int, "wRank": float, "rawRank": int|None}}"""
        idx = {}
        for (cc, typ), snap in self._snaps_for(data_date).items():
            for row in (snap or {}).get("charts") or []:
                aid = str(row.get("app_id") or row.get("id") or "")
                if not aid:
                    continue
                rk = _rank_of(row)
                if rk is None:
                    continue
                rec = idx.get(aid)
                if rec is None:
                    rec = idx[aid] = {"ccs": set(), "segs": 0, "wRank": 999,
                                      "rawRank": 999, "_bc": {}}
                rec["ccs"].add(cc)
                rec["segs"] += 1
                if rk < rec["rawRank"]:
                    rec["rawRank"] = rk
                d = rec["_bc"].setdefault(typ, {})
                if cc not in d or rk < d[cc]:
                    d[cc] = rk
        for rec in idx.values():
            w = market_tiers.weighted_best_rank(rec.pop("_bc"))
            rec["wRank"] = w if w < 999 else (
                float(rec["rawRank"]) if rec["rawRank"] < 999 else 999)
            if rec["rawRank"] >= 999:
                rec["rawRank"] = None
        return idx

    # ---------- 带 metadata 的 App 记录（scan 用）----------

    def day_apps(self, data_date, meta_date=None):
        """返回该日期的 App 记录（含 appear / charts / releaseDate 等）。

        🔴 不含「上榜维度」字段（chartDays / streakDays / chartFirstToday 等）——
           那些需要跨日轨迹，见 with_chart_stats()。
        🔴 meta_date：元数据（price/评分/描述）取自哪一份 lookup。
           默认跟随 data_date，但 **scan 场景应传最新日期**——
           price 是 App 属性，不该随在榜日期变（见 _attach_lookup 注释）。
        """
        snaps = self._snaps_for(data_date)
        by_app = {}
        rel_candidates = {}   # app_id -> {cc: (iso_str, days)}（跨区取最早）
        for (cc, typ), snap in snaps.items():
            for row in (snap or {}).get("charts") or []:
                aid = str(row.get("app_id") or row.get("id") or "")
                if not aid:
                    continue
                rk = _rank_of(row)
                rec = by_app.get(aid)
                if rec is None:
                    rec = by_app[aid] = {
                        "id": aid, "name": row.get("name"),
                        "developer": row.get("developer"),
                        "category": feed.canon_category(row),
                        "isWatch": bool(row.get("isWatch")),
                        "releaseDate": "",
                        "appear": [], "charts": set(),
                    }
                rec["appear"].append({"c": cc, "t": typ, "rank": rk})
                rec["charts"].add(typ)
                # 🔴 上架日：收集各区日期，稍后取**最早已知值**
                #    （与 generate_raw 的 rel_candidates 同口径，11-22 修正：
                #     first-wins 会让分区上架日取决于遍历顺序 = 实质随机）
                rd = row.get("releaseDate") or ""
                if rd:
                    slot = rel_candidates.setdefault(aid, {})
                    prev = slot.get(cc)
                    if prev is None or str(rd) < str(prev[0]):
                        slot[cc] = (str(rd), rawmod._rel_days(str(rd)))
        # 跨区取最早
        for aid, rec in by_app.items():
            slot = rel_candidates.get(aid) or {}
            best_dt = None
            best_days = None
            for _cc, (rd, days) in slot.items():
                dt = rawmod._parse_release_dt(rd)
                if dt is None:
                    continue
                if best_dt is None or dt < best_dt:
                    best_dt, best_days = dt, days
            if best_dt is not None:
                rec["releaseDate"] = best_dt.strftime("%Y-%m-%d")
                rec["releaseDays"] = best_days
        # 挂 lookup 元数据（releaseDays / rating / price / genre 等）
        self._attach_lookup(by_app, data_date, meta_date)
        for rec in by_app.values():
            rec["charts"] = sorted(rec["charts"])
            # 🔴 isGame 口径必须与 generate_raw 一致：category == "Games"
            #    （generate_raw.py:341 `e["isGame"] = (e["category"] == "Games")`）
            rec["isGame"] = (rec.get("category") == "Games")
        return by_app

    def _attach_lookup(self, by_app, data_date, meta_date=None):
        """把 lookup 里的元数据挂到 App 记录上（内存吃紧 → 只取需要的字段）。

        🔴🔴 11-30：元数据统一取**最新一份 lookup**（meta_date），不按在榜日期取。
           原因：price/评分/描述是 **App 属性**，不是时序数据。
           而旧实现的按日取法会让 price 随「App 首次进榜那天」漂移：
           修复前 lookup 的币种每天随机 → 窗口内老 App 拿到的仍是旧（随机）币种。
           实测 ROLLIE'S 十天价格：$6.99 → ₹199 → ₩3900 → €7.99 → …→ $6.99
           （11-30 起才稳定为美元）。
           → 统一用最新 lookup → 整个窗口的 price 口径一致。
        """
        meta_date = meta_date or data_date
        path = os.path.join(self.data_dir, f"lookup_{meta_date}.json")
        if not os.path.exists(path):
            import glob
            cands = sorted(glob.glob(os.path.join(self.data_dir, "lookup_*.json")))
            cands = [c for c in cands
                     if len(os.path.basename(c)) == len("lookup_2026-09-20.json")
                     and os.path.basename(c)[7:17] <= meta_date]
            path = cands[-1] if cands else None
        if not path or not os.path.exists(path):
            return
        try:
            raw = json.load(open(path, encoding="utf-8"))
        except Exception:
            return
        if not isinstance(raw, dict):
            return
        for aid, rec in by_app.items():
            v = raw.get(aid)
            if not isinstance(v, dict):
                continue
            rec["genre"] = v.get("primaryGenreName")
            rec["genres"] = v.get("genres")
            rec["rating"] = v.get("averageUserRating")
            rec["ratingCount"] = v.get("userRatingCount")
            rec["price"] = v.get("price")
            # 🔴🔴 11-30：必须带上币种！主池的 price 会被蓝海带的美元带判据用，
            #    而 price 是**本币**（美区查不到的 App 走本币兜底）——
            #    不带币种 → 本币价被当美元价比较 → 误判「在带内」。
            #    实测 11-30：Hamburger Hill 主池 price=7700（实为 ₹7,700 ≈ $92）
            #    但 lookup 里是 $2.49 → 主池与 lookup 口径不一致。
            rec["priceCurrency"] = v.get("currency") or v.get("priceCurrency")
            rec["priceLocalPrice"] = v.get("priceLocalPrice")
            rec["formattedPrice"] = v.get("formattedPrice")
            rec["version"] = v.get("version")
            rec["bundle"] = v.get("bundleId")
            # 🔴 不覆盖 releaseDate / releaseDays —— 那是「跨区取最早已知值」的
            #    分区口径（generate_raw 同口径）；lookup 的 releaseDate 是美区值，
            #    两者可能不同（11-22 实测 12.2% 的 App 跨区日期不一致）。
            if not rec.get("releaseDate"):
                rd = v.get("releaseDate")
                rec["releaseDate"] = rd or ""
                rec["releaseDays"] = rawmod._rel_days(rd) if rd else None
            rec["_desc"] = v.get("description") or ""
        raw = None

    # ---------- 上榜维度（new_kind 过滤用）----------

    def with_chart_stats(self, data_date, apps_by_id):
        """补上 chartDays / streakDays / chartFirstToday / marketFirstCount 等。

        🔴 与 api_server.load_data 用的是同一套函数（build_history +
        compute_chart_stats），口径一致。
        🔴 内存：build_history 全量扫快照（约 20s / 峰值 68MB），调用方需有余量。
        """
        _hist, _segs, _mfirst, _sfirst = rawmod.build_history(with_segs=True,
                                                            with_market=True)
        _cdays = rawmod.collect_calendar(self.data_dir)
        rawmod.compute_chart_stats(_hist, list(apps_by_id.values()), data_date,
                                   _cdays, _segs, _mfirst, _sfirst)
        _hist = _segs = _mfirst = _sfirst = None
        return apps_by_id
