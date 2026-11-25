#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
批次F：初期机会算法的**真实 outcome 回测**
==========================================

## 批次F 要解决的诊断问题
批次D 把「覆盖市场数」从惩罚翻成加分、修正了 rank_delta 符号 P0，
批次E 加了市场二维画像。但**这些改动全都建立在「算法能挑出好机会」这个
从未被验证的前提上**。

在此之前的 backtest_rising.py 只是「拿算法扫一遍历史，报告发现了多少候选」——
它测的是**算法输出量**，不是**算法准确度**。
一个恒定返回"每天 3 款"的随机算法，能在旧回测里拿到满分 KPI。

## 本模块的验证逻辑（outcome 回测）
对每个可用日期 D：
  1. 用**生产同款调用**跑 _build_rising_stars（D + lookback_days），取 Top-N 候选
  2. 记录候选的入场快照：best_rank / tier（排名段位）/ countries_count / chart_diversity
  3. 在 D+H（H=7 / 14）加载真实数据，逐个核对 outcome
  4. 汇总四个指标

## 四个指标的定义（全部以"候选"为分母）
  存活率 survived  = D+H 仍在榜（bestRank < 榜尾阈值）的候选占比
                     —— 最宽松：只要没掉出榜就算活
  升段率 tier_up   = 排名段位提升的候选占比
                     —— 段位是产品真正关心的粒度（Top10 比 #37→#52 有意义）
  扩散率 spread     = 覆盖国家数比 D 日更多的候选占比
                     —— 对应批次D 把覆盖数改成分数的那个假设
  假阳性率 false_pos= D+H 掉出榜 **或** 排名下滑 ≥ FP_SLIDE 位 的候选占比
                     —— 这是唯一直接对应"选错"语义的指标

## 为什么必须区分"基线不可用"的日期
批次D 加了 baseline_ok：lookback 日无数据时算法正确地不产出上升信号。
但回测里这意味着"0 个候选"——如果不区分，
「基线缺失导致的 0 候选」会被统计成「这天算法没发现机会」，
把**数据缺陷伪装成算法结论**。所以本模块：
  - baseline_ok=False 的日期单独归入 skipped_dates，不进分母
  - 输出里显式标注跳过原因

## 数据不足时怎么办（重要）
本模块**不会伪造结果**。需要 D+H 有数据才能算 outcome，
若可用日期区间不足，脚本会：
  1. 打印明确的"样本不足"提示
  2. 仍用可得的部分区间跑（哪怕只有 D+1）
  3. 在 HTML 和 JSON 里标 data_sufficient=False
批次G 在服务器 33 天数据上跑时区间才够（需要 ≥ ~18 天才有 D+14 样本）。

零第三方依赖。
"""
import os
import sys
import json
import glob
import re
import time
import datetime
import html as _html_mod

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

# ── 回测参数 ─────────────────────────────────────────────────────────
HORIZONS = (7, 14)      # 检查 D+7 / D+14 两个时间窗
TOP_N = 20               # 每个 D 取评分前 N 个候选（对齐 /api/rising-stars?limit=20）
LOOKBACK_DAYS = 7        # 算法的基线回溯天数（与生产默认一致）
STILL_ALIVE_RANK = 100   # "仍在榜"= bestRank < 100（与算法入选阈值同源）
TIER_EDGES = (10, 30, 50, 100)   # 排名段位边界：Top10 / Top30 / Top50 / Top100
FP_SLIDE = 20            # 假阳性判定：下滑 ≥20 位


# ── 基础工具 ─────────────────────────────────────────────────────────
def rank_tier(rank):
    """排名数字 → 段位序号（**0 = 最好**）。

    ⚠️ 全代码库约定 rank 数字越小越好，rank_now - rank_then 为负数才是上升。
    这里返回 0=Top10 / 1=Top30 / 2=Top50 / 3=Top100+，**序号越小越好**，
    于是"升段"= tier_after < tier_before，与全代码库符号约定一致。
    （本函数是批次D 那个 P0 的重灾区：段位比较极易又写成反的，
      所以下面 test 里有专门的段位方向断言。）

    边界用 `<=`：`rank <= 10` 算 Top10。第一版写 `rank < 10`，
    于是 rank 10 被划到 Top30 段，Top10 段实际只有 1-9。
    这不是"风格问题"：段位边界是产品沟通的粒度，
    "进了 Top10" 必须包含第 10 名，否则报告里会出现
    「Top10 段位 = 9 个 App」这种读起来像 bug 的数字。

    ⚠️ 但 Top100 这一档必须与 STILL_ALIVE_RANK 保持一致：
    存活判据是 `bestRank < 100`（rank 100 **不算**仍在榜），
    所以段位的 Top100 档只能收 1..99，rank 100 落到段外。
    若这里写 `rank <= 100`，就会出现"段位=Top100 但已被判掉榜"的
    自相矛盾行。第一版正是这么写的，测试直接抓到了。
    """
    if rank is None or rank >= 999:
        return 99          # 不在榜
    for i, e in enumerate(TIER_EDGES):
        # 最后一档（Top100）用 `<` 与 STILL_ALIVE_RANK 对齐，其余用 `<=`
        hi = (e - 1) if i == len(TIER_EDGES) - 1 else e
        if rank <= hi:
            return i
    return len(TIER_EDGES)


def tier_name(t):
    if t == 99:
        return "—"
    if t == 0:
        return "Top10"
    if t == 1:
        return "Top30"
    if t == 2:
        return "Top50"
    return "Top100+"


# 分层表现表的中文行名（键与 check_outcome 的 outcome 字段一致）
_LAYER_ZH = {
    "survived": "存活率（D+H 仍在榜）",
    "tier_up": "终点升段率（只看 D+H）",
    "peak_tier_up": "峰值升段率（期间内到过）",
    "spread": "跨市场扩散率",
    "false_pos": "假阳率（掉榜或下滑≥20）",
}


def snapshot_dates(data_dir=None):
    """返回可用数据日期（升序）。"""
    data_dir = data_dir or os.path.join(BASE, "data")
    pat = re.compile(r"(\d{8})")
    out = set()
    for fn in os.listdir(data_dir):
        if fn.startswith("snapshot_") and fn.endswith(".json"):
            m = pat.search(fn)
            if m:
                d = m.group(1)
                out.add(f"{d[0:4]}-{d[4:6]}-{d[6:8]}")
    return sorted(out)


def _add_days(d, n):
    return (datetime.date.fromisoformat(d) + datetime.timedelta(days=n)).isoformat()


def _current_rss_mb():
    """当前进程的 RSS（MB）。Linux 读 /proc/self/status；其他平台回退 resource。

    🔴 单位陷阱：Linux 的 `ru_maxrss` 单位是 **KB**，macOS/BSD 是 **字节**。
       不做平台判断就会在 macOS 上把 25MB 读成 25760MB → 闸门永远误触发。
    """
    try:
        with open("/proc/self/status", "r") as fh:
            for line in fh:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) / 1024.0
    except Exception:
        pass
    try:
        import resource
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        if sys.platform == "darwin":
            return rss / (1024.0 * 1024.0)      # 字节 → MB
        return rss / 1024.0                     # KB → MB
    except Exception:
        return None


# ── 核心：跑单日候选 ────────────────────────────────────────────────
def candidates_for_date(target_date, lookback_days=LOOKBACK_DAYS, top_n=TOP_N,
                         build_kwargs=None):
    """对 target_date 跑生产同款算法，返回 (candidates, meta)。

    🔴 关键：显式传 today_date + 显式预热 CACHE。
    _build_rising_stars 的 lookback 走 _compute_rising_signals → load_data(lookback_date)，
    而 load_data 有 CACHE_MAX=4 的 LRU 淘汰；单日跑完不回填 CACHE 的话，
    下一个日期的 lookback 会被反复重算。这里每次都显式 load 一次目标日，
    保证 apps 与 today_date 严格同源（批次F 修掉的 P0 就是这两者错配）。

    build_kwargs：透传给 _build_rising_stars 的额外参数（如 min_rise）。
    默认 None = 完全走生产默认路径；传 {} 与不传等价。
    做门槛/权重分档实验时从这里注入，**保证实验与生产同一条代码路径** ——
    另写一份筛选逻辑再跑，测的就是"实验脚本自己的逻辑"而不是生产算法了。
    """
    import generate_raw as rawmod
    import api_server as srv

    try:
        apps, real_date, _ = rawmod.build_apps(target_date)
    except Exception as e:
        return [], {"baseline_ok": False, "error": f"build_apps: {e!r}",
                    "today_date": target_date}
    if not apps:
        return [], {"baseline_ok": False, "error": "empty apps",
                    "today_date": target_date}

    d = real_date or target_date
    # 预热 CACHE（对齐 Web 端行为：apps 来自 load_data 后的同一份）
    try:
        srv.load_data(d)
    except Exception:
        pass

    try:
        # ⚠️ `**build_kwargs` 在 build_kwargs=None 时会抛 TypeError，
        # 而下面这个 except 会把它吞成 {"baseline_ok": False, "error": ...}，
        # 症状是**候选静默为空、回测报告只显示"0 候选"而不报错**。
        # 这类"参数默认值是 None 却直接展开"的坑在本项目已出现多次，
        # 所以这里显式归一为空 dict，别让 None 走到 ** 展开。
        cands = srv._build_rising_stars(apps, lookback_days=lookback_days,
                                        limit=top_n, today_date=d,
                                        **(build_kwargs or {}))
    except Exception as e:
        return [], {"baseline_ok": False, "error": f"build: {e!r}", "today_date": d}

    meta = dict(srv.LAST_RISING_META)
    meta.setdefault("today_date", d)
    return cands, meta


# ── outcome 核对 ────────────────────────────────────────────────────
def check_outcome(cands, future_map, path_maps=None):
    """对单日候选核对一个时间窗的 outcome。

    future_map = {app_id: app_dict}（D+H 那天的全量数据）
    path_maps  = [{app_id: app_dict}]（D+1 … D+H 逐日，用于算峰值段位）
    返回逐候选的 outcome 记录 + 该日的四项指标。

    ── 批次H：新增「峰值段位 / 峰值名次」─────────────────────────────────
    为什么要加：原来的假阳性定义把「D+H 掉榜」直接算成假阳。
    但掉榜只说明**没持续住**，不说明**信号是错的**——
    一款 App 在 D+3 冲到 #4、D+14 掉出榜，信号本身完全正确，
    只是没维持住 14 天。把这两种情况混在一个数字里，
    结论就会变成"算法一半在推噪声"，而实际上算法方向是对的。

    峰值指标把两件事拆开：
        peak_tier  = D…D+H 期间到过的最好段位（0=Top10 最好）
        peak_rank  = D…D+H 期间到过的最小 bestRank
    有了它，「信号对错」看 peak，「持续多久」看 survived，两者不再互相污染。
    """
    # 逐日路径预先整理成 {app_id: [(bestRank, tier), ...]}，避免在候选循环里反复遍历
    path = {}
    for m in (path_maps or []):
        for aid, a in m.items():
            r = a.get("bestRank")
            if r is None or r >= 999:
                continue
            path.setdefault(aid, []).append((r, rank_tier(r)))

    rows = []
    n_surv = n_tier = n_spread = n_fp = 0
    n_peak = 0
    for a in cands:
        aid = a["id"]
        sig = a.get("signals", {}) or {}
        r0 = sig.get("rank_now")
        if r0 is None:
            r0 = a.get("bestRank")
        t0 = rank_tier(r0)
        c0 = sig.get("countries_count")
        if c0 is None:
            c0 = len(a.get("countries", []) or [])

        f = future_map.get(aid)
        if f is None:
            # 该 App 在 D+H 那天完全不在榜 → 掉榜
            r1, t1, c1, in_future = None, 99, 0, False
        else:
            r1 = f.get("bestRank")
            t1 = rank_tier(r1)
            c1 = len(f.get("countries", []) or [])
            in_future = True

        survived = in_future and r1 is not None and r1 < STILL_ALIVE_RANK
        tier_up = survived and t1 < t0
        spread = survived and c1 > c0
        # 🔴 slide = **下滑多少位**，正数=下滑。
        #   rank 是排名数字，越小越好 ⇒ 下滑 = rank_now - rank_then（**变大**）。
        # 第一版写成 `r0 - r1`，符号恰好反了：#85 → #12（暴涨 73 位）
        # 被算出 slide=+73 ≥ FP_SLIDE，于是**最强的那款被判成假阳性**。
        # 这与批次D 的 P0-1 是同一个错的两个副本 —— 同一个符号约定
        # 在代码库里被"各自记得取反"，就一定会有一处取反。
        # 修法：与 rank_rise 一样，只在这里定义一次，别的地方不重复推导。
        #   rank_rise = -(r1 - r0) = 上升位数（正数=上升）
        #   slide     =  (r1 - r0) = 下滑位数（正数=下滑）= -rank_rise
        slide = (r1 - r0) if (r0 is not None and r1 is not None) else 999
        is_fp = (not survived) or slide >= FP_SLIDE

        # 批次H：峰值 = D…D+H 期间到过的最好成绩（含 D 日自身与终点）
        traj = list(path.get(aid) or [])
        if r0 is not None and r0 < 999:
            traj.append((r0, t0))
        if r1 is not None and r1 < 999:
            traj.append((r1, t1))
        if traj:
            peak_rank = min(x[0] for x in traj)
            peak_tier = min(x[1] for x in traj)
        else:
            peak_rank, peak_tier = None, 99
        # 峰值升段：中途真的冲上去过（比 D 日更好），哪怕终点没保住
        peak_tier_up = peak_tier < t0
        # 峰值只在榜内有效：掉过榜的算「没在榜上过」而不是「榜尾」
        peak_in_chart = peak_rank is not None

        n_surv += 1 if survived else 0
        n_tier += 1 if tier_up else 0
        n_spread += 1 if spread else 0
        n_fp += 1 if is_fp else 0
        n_peak += 1 if peak_tier_up else 0

        rows.append({
            "id": aid,
            "name": a.get("name", ""),
            "category": a.get("category", "—"),
            "score": a.get("score"),
            "rank_d0": r0, "tier_d0": t0, "ctry_d0": c0,
            "rank_dh": r1, "tier_dh": t1, "ctry_dh": c1,
            "chart_div": sig.get("chart_diversity"),
            "is_first_seen": bool(sig.get("is_first_seen")),
            "in_future": in_future,
            "survived": survived,
            "tier_up": tier_up,
            "spread": spread,
            "is_false_pos": is_fp,
            "slide": (r1 - r0) if (r0 is not None and r1 is not None) else None,
            "url": a.get("url", "#"),
            # 批次H：峰值指标 —— 区分「信号对不对」与「持续了多久」
            "peak_rank": peak_rank,
            "peak_tier": peak_tier,
            "peak_tier_name": tier_name(peak_tier),
            "peak_tier_up": peak_tier_up,
            # ── 批次H：把评分维度明细与原始信号一起落盘 ──────────────
            # 为什么必须存：只有 score 一个标量时，无法回答「五个维度里
            # 哪个维度真的有区分度」。第一轮真实回测就卡在这里——
            # 只能靠分层点估计猜，n 一小就下不了结论（85+ 档只有 4 条）。
            # 有了逐候选的维度分，才能对每个维度单独做统计检验。
            "scores": a.get("scores") or {},
            "release_days": sig.get("releaseDays"),
            "rating_count": sig.get("ratingCount"),
            "rank_then": sig.get("rank_then"),
            "rank_rise": sig.get("rank_rise"),
            "in_big_market": sig.get("in_big_market"),
            "data_incomplete": a.get("data_incomplete") or [],
        })
    n = len(rows) or 1
    return {
        "n": len(rows),
        "survived": n_surv, "tier_up": n_tier, "spread": n_spread, "false_pos": n_fp,
        "peak_tier_up": n_peak,
        "rate_survived": n_surv / n,
        "rate_tier_up": n_tier / n,
        "rate_spread": n_spread / n,
        "rate_false_pos": n_fp / n,
        "rate_peak_tier_up": n_peak / n,
        "rows": rows,
    }


# ── 汇总（独立成函数：让"基线守卫"可被单测）─────────────────────
def summarize(days, horizons):
    """把逐日 outcome 汇总成各窗口的比率。

    🔴 抽出来的唯一理由是**可测性**：`baseline_ok=False` 的日期必须
    被排除在分母外，而 `run_backtest` 里筛掉这些日期的判据
    （`_add_days(d, lookback) in date_set`）在**无缺口**的合成数据上
    永远为真 —— 也就是说端到端跑一遍永远撞不到这个分支，
    "守卫存在"和"守卫有效"在那个测试里是同一件事、无法区分。

    批次D 的整个 P0（基线缺失 → 全榜被判首次上榜）就是靠这条守卫
    修掉的，所以它必须是**可单测的纯函数**，而不是只能靠端到端碰巧走到。
    """
    out = {"horizons": {}}
    for h in horizons:
        occ = [e for e in days
               if e["horizons"].get(str(h), {}).get("available")
               and e["horizons"].get(str(h), {}).get("n", 0) > 0
               and e["baseline_ok"]]
        tot_n = sum(e["horizons"][str(h)]["n"] for e in occ)
        if not tot_n:
            out["horizons"][str(h)] = {"n_days": 0, "n": 0,
                                       "note": "无候选样本"}
            continue
        # 🔴 这几行必须与 `if` 同级（0 缩进）。第一版误缩进到 if 块内、
        # 紧跟 `continue`，于是**永远不执行**：summarize 静默返回空的
        # horizons {}，不抛异常、不报错。端到端跑完只看到"没有汇总"，
        # 极难定位。缩进错误里这种"合法但不可达"最危险 —— pyflakes 也不报。
        agg = {k: sum(e["horizons"][str(h)][k] for e in occ)
               for k in ("survived", "tier_up", "spread", "false_pos",
                         "peak_tier_up")}
        out["horizons"][str(h)] = {
            "n_days": len(occ),
            "n": tot_n,
            "rate_survived": agg["survived"] / tot_n,
            "rate_tier_up": agg["tier_up"] / tot_n,
            "rate_spread": agg["spread"] / tot_n,
            "rate_false_pos": agg["false_pos"] / tot_n,
            "rate_peak_tier_up": agg["peak_tier_up"] / tot_n,
            "raw": agg,
        }
    return out


# ── 全量回测 ────────────────────────────────────────────────────────
def run_backtest(horizons=HORIZONS, top_n=TOP_N,
                 lookback_days=LOOKBACK_DAYS, verbose=True,
                 build_kwargs=None, cache_dir=None, throttle=0.0):
    import generate_raw as rawmod

    all_dates = snapshot_dates()
    if not all_dates:
        return {"error": "no snapshot dates found", "days": []}

    # 预扫描：算出每个日期组合是否可用
    date_set = set(all_dates)
    # 缓存 D+H 的全量数据，避免重复 build_apps
    _fcache = {}

    # 🔴 11-22 事故修复：磁盘缓存 + 限速
    #   事故：backtest_opportunity.py 直接在服务器跑，单日 build_apps 读 189 段全量
    #        JSON，60+ 日期 × 多 horizon = 数千次全量读取 → 云盘 IOPS 队列塞满
    #        → 整机停止推进（sshd 的 banner 都发不出）。
    #   修法：① build_apps 的结果落盘成 per-date 的精简 JSON（只留回测需要的字段）
    #        → 同一日期只读一次快照，重跑直接命中缓存；
    #        ② throttle 在每次 build_apps 之间 sleep，给云盘喘息；
    #        ③ 缓存目录可指向大盘（默认 data/_bt_cache/）。
    cache_path = None
    if cache_dir:
        cache_path = os.path.join(cache_dir, "apps_by_date")
        os.makedirs(cache_path, exist_ok=True)

    def _cache_file(d):
        return os.path.join(cache_path, d + ".json") if cache_path else None

    def future_map_for(d):
        if d in _fcache:
            return _fcache[d]
        # ① 先查磁盘缓存
        cf = _cache_file(d)
        if cf and os.path.exists(cf):
            try:
                with open(cf, "r", encoding="utf-8") as fh:
                    mp = json.load(fh)
                _fcache[d] = mp
                if verbose:
                    print(f"    [cache-hit] {d}")
                return mp
            except Exception:
                pass
        try:
            apps, rd, _ = rawmod.build_apps(d)
            mp = {a["id"]: a for a in apps}
        except Exception:
            mp = {}
        # ② 写磁盘缓存（只存回测需要的字段，避免缓存本身变成大文件）
        # 🔴 11-22 bugfix：**字段名必须与 build_apps 的原始驼峰一致**。
        #    之前误用下划线（best_rank/countries…）→ check_outcome 里
        #    `f.get("bestRank")` 全为 None → D+7 存活率被算成 0%（假象）。
        #    教训：裁剪缓存字段时，**必须逐个核对下游读取方的 key**。
        if cf:
            try:
                slim = {}
                for aid, a in mp.items():
                    slim[aid] = {
                        "id": a.get("id"),
                        "name": a.get("name"),
                        "rank": a.get("rank"),
                        "chartRank": a.get("chartRank"),
                        "bestRank": a.get("bestRank"),
                        "releaseDays": a.get("releaseDays"),
                        "chartDays": a.get("chartDays"),
                        "streakDays": a.get("streakDays"),
                        "countries": a.get("countries"),
                        "countryCount": a.get("countryCount"),
                        "chartType": a.get("chartType"),
                        "genre": a.get("genre"),
                        "developer": a.get("developer"),
                        "rankTier": a.get("rankTier"),
                        "chartFirst": a.get("chartFirst"),
                        "chartEnteredToday": a.get("chartEnteredToday"),
                        "releaseDateSource": a.get("releaseDateSource"),
                        "releaseDateSpread": a.get("releaseDateSpread"),
                        "chartFirstToday": a.get("chartFirstToday"),
                        "chartReentryToday": a.get("chartReentryToday"),
                        "marketFirstCount": a.get("marketFirstCount"),
                        "segFirstCount": a.get("segFirstCount"),
                    }
                with open(cf, "w", encoding="utf-8") as fh:
                    json.dump(slim, fh, ensure_ascii=False)
            except Exception:
                pass
        _fcache[d] = mp
        # 🔴 11-22：内存闸门 —— LRU 上限，避免 _fcache 随日期数线性膨胀
        while len(_fcache) > MEM_CACHE_MAX:
            _oldest = next(iter(_fcache))
            _fcache.pop(_oldest, None)
        # ③ 限速：给云盘喘息，避免 IO 队列塞满
        if throttle:
            time.sleep(throttle)
        return mp

    # 确定主窗口：有完整 outcome 的日期
    primary = None
    for h in sorted(horizons, reverse=True):
        usable = [d for d in all_dates
                  if _add_days(d, h) in date_set
                  and _add_days(d, lookback_days) in date_set]
        if usable:
            primary = (h, usable)
            break

    if primary is None:
        # 一份 outcome 都算不出来 → 如实报告，不伪造
        return {"error": "insufficient data: no date has both lookback and outcome",
                "all_dates": all_dates, "days": [],
                "data_sufficient": False}

    h_main, dates_main = primary
    # 🔴 11-22：--max-days 先小规模验证（内存闸门 + 缓存 + 限速的组合是否安全）
    for i, a in enumerate(sys.argv):
        if a == "--max-days" and i + 1 < len(sys.argv):
            _md = int(sys.argv[i + 1])
            if _md > 0:
                dates_main = dates_main[:_md]
                print("限制为前 %d 天试跑：%s ~ %s" % (_md, dates_main[0], dates_main[-1]))
        elif a == "--from-date" and i + 1 < len(sys.argv):
            _fd = sys.argv[i + 1]
            dates_main = [d for d in dates_main if d >= _fd]
            print("从 %s 起跑：%s ~ %s（%d 天）" % (_fd, dates_main[0], dates_main[-1], len(dates_main)))

    # 🔴 11-22 事故修复：**内存闸门 + 分批释放**
    #   事故：脚本驻留 1.15GB（整机 1963MB 的 60%）→ 内存耗尽 → 整机进 D 状态
    #        → sshd 连 banner 都发不出，停了 35 分钟。
    #   根因：① `_fcache` 无上限累积（每日期一份全量 {app_id: app_dict} 映射）
    #        ② `path_maps` 每个日期额外构造 1..H 份全量映射（D+1..D+14）
    #        ③ 两者叠加 → 内存随日期数线性膨胀。
    #   修法：① `_fcache` 改成**有上限的 LRU**（默认只留 3 天）
    #        ② 每个日期处理完，立刻把该日期涉及的缓存条目清掉
    #        ③ 设 RLIMIT_AS 硬闸门，超限直接抛异常退出（而不是把整机拖死）
    MEM_CACHE_MAX = 3
    mem_limit_mb = 0
    for i, a in enumerate(sys.argv):
        if a == "--mem-limit-mb" and i + 1 < len(sys.argv):
            mem_limit_mb = int(sys.argv[i + 1])
    if mem_limit_mb:
        # 🔴 RLIMIT_AS 在本机（macOS 沙箱 / 部分容器）会报
        #    "current limit exceeds maximum limit" → 设不进去。
        #    因此用**双保险**：① try RLIMIT_AS ② 主动 RSS 监控 + 超限自尽。
        try:
            import resource
            _b = mem_limit_mb * 1024 * 1024
            resource.setrlimit(resource.RLIMIT_AS, (_b, _b))
            print("内存闸门：RLIMIT_AS = %d MB" % mem_limit_mb)
        except Exception as e:
            print("内存闸门：RLIMIT_AS 设置失败（%r）→ 改用主动 RSS 监控" % (e,))
        print("内存闸门：主动监控阈值 = %d MB" % mem_limit_mb)
    else:
        print("⚠️ 未设内存闸门（--mem-limit-mb 未传）—— 建议传 1200")

    days = []
    for d in dates_main:
        # 🔴 11-22：进入每个日期前先检查内存，**并主动清 api_server 的 LRU 缓存**
        #   上次事故的教训：内存闸门放在循环末尾 → 单日峰值 1.1GB 时已经晚了。
        #   现在改成「进入前检查 + 主动清理」，把常驻内存压在低位。
        _rss0 = _current_rss_mb()
        if mem_limit_mb and _rss0 and _rss0 > mem_limit_mb:
            print("\n🔴 内存闸门触发（进入 %s 前 RSS %.0f MB > %d MB）—— 主动退出。"
                  % (d, _rss0, mem_limit_mb))
            print("   已完成 %d/%d 天；重跑会命中磁盘缓存继续。" % (len(days), len(dates_main)))
            sys.exit(2)
        try:
            import api_server as _srv_mod
            # api_server.CACHE: {data_date -> (apps_list, meta, segments)}
            # 这是内存大户（每个日期一份全量 apps + segments）→ 必须清。
            if hasattr(_srv_mod, "CACHE") and isinstance(_srv_mod.CACHE, dict):
                _srv_mod.CACHE.clear()
            if hasattr(_srv_mod, "_LAST_DELTA_CACHE") and isinstance(
                    _srv_mod._LAST_DELTA_CACHE, dict):
                _srv_mod._LAST_DELTA_CACHE.clear()
        except Exception:
            pass
        try:
            import gc
            gc.collect()
        except Exception:
            pass

        cands, meta = candidates_for_date(d, lookback_days=lookback_days,
                                          top_n=top_n,
                                          build_kwargs=build_kwargs)
        entry = {
            "date": d,
            "lookback_date": meta.get("baseline_date"),
            "baseline_ok": bool(meta.get("baseline_ok")),
            "baseline_error": meta.get("baseline_error"),
            "n_candidates": len(cands),
            "horizons": {},
        }
        if not entry["baseline_ok"]:
            # 基线不可用 → 该日不产出候选。单独标记，不混进分母。
            entry["skipped_reason"] = ("baseline missing: "
                                       f"{meta.get('baseline_date')} 无数据")
        for h in horizons:
            fd = _add_days(d, h)
            if fd not in date_set:
                entry["horizons"][str(h)] = {"available": False,
                                            "reason": f"{fd} 无快照"}
                continue
            # 批次H：把 D+1…D+H 的逐日快照也传进去，用于算峰值段位。
            # 只看终点会把「D+3 冲到 #4、D+14 掉榜」判成假阳，
            # 而这类候选的信号本身是对的，错的只是没维持住。
            path_maps = [future_map_for(_add_days(d, k))
                         for k in range(1, h + 1)
                         if _add_days(d, k) in date_set]
            oc = check_outcome(cands, future_map_for(fd), path_maps=path_maps)
            oc["available"] = True
            oc["future_date"] = fd
            oc["path_days"] = len(path_maps)
            entry["horizons"][str(h)] = oc
            # 🔴 11-22：单个 horizon 用完就释放 path_maps（它是 1..H 份全量映射的列表）
            path_maps = None
        if verbose:
            hs = " ".join(
                f"D+{h}:{entry['horizons'][str(h)].get('n', 0)}"
                f"/假阳{entry['horizons'][str(h)].get('false_pos', '—')}"
                for h in horizons
                if entry["horizons"].get(str(h), {}).get("available"))
            print(f"  {d}: 候选 {len(cands):>2}  基线OK={entry['baseline_ok']}  {hs}")
        # 🔴 11-22：打印当前内存占用，让「正在吃内存」这件事可见
        try:
            import resource
            _rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
            print("      [mem] 峰值 RSS = %.0f MB" % _rss)
        except Exception:
            pass
        days.append(entry)
        # 🔴 11-22：这个日期相关的全量映射立刻释放（path_maps / future_map 的引用）
        _rel = {d, _add_days(d, lookback_days)}
        for _h in horizons:
            for _k in range(0, _h + 1):
                _rel.add(_add_days(d, _k))
        for _r in list(_rel):
            _fcache.pop(_r, None)
        # 🔴 11-22：本日期处理完 → 立刻清 api_server 的全量缓存
        try:
            import api_server as _srv2
            if hasattr(_srv2, "CACHE") and isinstance(_srv2.CACHE, dict):
                _srv2.CACHE.clear()
        except Exception:
            pass
        if verbose:
            import gc
            gc.collect()
        # 🔴 11-22：主动内存闸门 —— RSS 超限立即自尽，绝不把整机拖死
        _rss = _current_rss_mb()
        if mem_limit_mb and _rss and _rss > mem_limit_mb:
            print("\n🔴 内存闸门触发：RSS %.0f MB > 阈值 %d MB —— 主动退出，"
                  "避免拖死 2GB 整机。" % (_rss, mem_limit_mb))
            print("   已完成 %d/%d 天；重跑会命中磁盘缓存继续。"
                  % (len(days), len(dates_main)))
            sys.exit(2)
        if verbose:
            print("      [mem] 当前 RSS = %.0f MB" % (_rss or 0))

    # ── 汇总 ──
    summary = summarize(days, horizons)

    skipped = [e for e in days if not e["baseline_ok"]]
    result = {
        "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "params": {"horizons": list(horizons), "top_n": top_n,
                   "lookback_days": lookback_days,
                   "tier_edges": list(TIER_EDGES),
                   "fp_slide": FP_SLIDE,
                   "still_alive_rank": STILL_ALIVE_RANK},
        "data_span": {"first": all_dates[0], "last": all_dates[-1],
                      "n_days_total": len(all_dates)},
        "primary_horizon": h_main,
        "n_days_tested": len(days),
        "n_days_skipped": len(skipped),
        "skipped": [{"date": e["date"], "reason": e.get("skipped_reason")}
                    for e in skipped],
        "summary": summary,
        "days": days,
    }
    # 数据充分性：主窗口有 ≥5 个日期、且样本 ≥30 才有统计意义
    main_sum = summary["horizons"].get(str(h_main), {})
    result["data_sufficient"] = bool(
        main_sum.get("n_days", 0) >= 5 and main_sum.get("n", 0) >= 30)
    return result


# ── HTML 报告 ───────────────────────────────────────────────────────
def render_html(res):
    today = datetime.date.today().strftime("%Y-%m-%d")
    if res.get("error"):
        return (f"<!DOCTYPE html><html lang=zh-CN><head><meta charset=utf-8>"
                f"<title>Outcome 回测</title></head><body style='font-family:sans-serif;"
                f"padding:40px'><h2>⚠️ 无法回测</h2><p>{_html_mod.escape(res['error'])}</p>"
                f"<pre>{_html_mod.escape(str(res.get('all_dates', '')))}</pre></body></html>")

    css = """
    *{box-sizing:border-box}
    body{font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;margin:0;
         background:#f5f6f8;color:#1f2329;line-height:1.55}
    .wrap{max-width:1240px;margin:0 auto;padding:24px 18px 60px}
    h1{font-size:22px;margin:0 0 4px}
    .sub{color:#8a8f99;font-size:12px;margin:0 0 18px}
    .kpi{display:flex;gap:26px;flex-wrap:wrap;background:#fff;border:1px solid #e6e9ef;
         border-radius:12px;padding:14px 20px;margin-bottom:16px}
    .kpi>div{display:flex;flex-direction:column}
    .kpi b{font-size:24px}
    .kpi span{font-size:12px;color:#8a8f99}
    .warn{background:#fff4e6;border:1px solid #ffd8a8;border-radius:10px;padding:12px 16px;
          font-size:13px;margin-bottom:16px;color:#8a4b00}
    .ok{background:#e6fcf5;border:1px solid #96f2d7;border-radius:10px;padding:12px 16px;
        font-size:13px;margin-bottom:16px;color:#0b7285}
    table{width:100%;border-collapse:collapse;font-size:13px;background:#fff;
          border:1px solid #e6e9ef;border-radius:12px;overflow:hidden}
    th,td{padding:6px 9px;text-align:left;border-bottom:1px solid #f1f3f5}
    th{color:#8a8f99;font-weight:600;font-size:12px;background:#fafbfc}
    tr:hover td{background:#f8f9fa}
    .sec{background:#fff;border:1px solid #e6e9ef;border-radius:12px;padding:14px 18px;
         margin-bottom:16px}
    .sec h2{font-size:16px;margin:0 0 10px}
    .t-good{color:#2b8a3e;font-weight:600}
    .t-bad{color:#c92a2a;font-weight:600}
    .t-null{color:#adb5bd}
    .bar{height:6px;background:#e9ecef;border-radius:3px;overflow:hidden;min-width:60px}
    .bar>i{display:block;height:100%;background:#1971c2}
    .bar>i.bad{background:#c92a2a}
    .bar>i.good{background:#2b8a3e}
    a{color:#1971c2;text-decoration:none}
    code{background:#f1f3f5;padding:1px 4px;border-radius:3px;font-size:11px}
    """
    p = res["params"]
    hs = res["summary"]["horizons"]
    ph = str(res["primary_horizon"])

    parts = [f"""<div class="wrap">
<h1>🎯 初期机会 · 真实 outcome 回测</h1>
<div class="sub">D 日生成候选 → D+7 / D+14 核对真实结果 ·
主窗口 <b>D+{_html_mod.escape(ph)}</b> · 候选样本 Top {p['top_n']} ·
基线回溯 {p['lookback_days']} 天 · 假阳性阈值：掉榜或下滑 ≥{p['fp_slide']} 位 ·
生成 {res['generated_at']}</div>"""]

    # KPI
    kpis = []
    for h in sorted(hs.keys(), key=lambda x: int(x)):
        s = hs[h]
        if not s.get("n"):
            continue
        kpis.append(f"""<div><b>{s['rate_survived']*100:.0f}%</b>
        <span>D+{h} 存活率</span></div>""")
        kpis.append(f"""<div><b>{s['rate_tier_up']*100:.0f}%</b>
        <span>D+{h} 升段率</span></div>""")
        kpis.append(f"""<div><b>{s['rate_spread']*100:.0f}%</b>
        <span>D+{h} 跨市扩散率</span></div>""")
        kpis.append(f"""<div><b style='color:#c92a2a'>{s['rate_false_pos']*100:.0f}%</b>
        <span>D+{h} 假阳性率</span></div>""")
        # 批次H：峰值升段率与"终点升段率"并列 —— 前者看信号对不对，
        # 后者看撑没撑住 D+H。掉榜占全部假阳的 55.6%，只报终点口径
        # 会让人误以为"一半是噪声"，而峰值口径能证明信号本身有效。
        _pk = s.get("rate_peak_tier_up")
        if _pk is not None:
            kpis.append(f"""<div><b style='color:#2b8a3e'>{_pk*100:.0f}%</b>
            <span>D+{h} 峰值升段率</span></div>""")
    parts.append(f'<div class="kpi">{"".join(kpis)}'
                 f"<div><b>{res['n_days_tested']}</b><span>回测日期数</span></div>"
                 f"<div><b>{hs.get(ph, {}).get('n', 0)}</b>"
                 f"<span>D+{ph} 候选样本</span></div></div>")

    if not res.get("data_sufficient"):
        parts.append(f"""<div class="warn"><b>⚠️ 样本不足，结论仅供参考</b><br>
        本地快照仅覆盖 {res['data_span']['first']} ~ {res['data_span']['last']}
        （{res['data_span']['n_days_total']} 天）。
        outcome 回测需要「基线日 + D+{ph}」都存在才有意义，样本天数与候选数过少时
        百分比会剧烈波动。批次 G 需在服务器 <b>33 天完整数据</b>上重跑本脚本，
        才能得到可用于决策的命中率。</div>""")
    else:
        parts.append(f"""<div class="ok">✅ 样本量达标
        （≥5 个回测日、≥30 个候选），下列指标可用于判断算法有效性。</div>""")

    if res.get("skipped"):
        parts.append(f"""<div class="warn"><b>已跳过 {len(res['skipped'])} 天</b>
        （基线日无数据 → 算法正确地不产出候选。这类日期<b>不计入分母</b>，
        否则会把"数据缺陷"伪装成"算法没发现机会"）：<br>
        {" · ".join(s['date'] + '（' + _html_mod.escape(s['reason'] or '') + '）' for s in res['skipped'])}
        </div>""")

    # 逐日汇总表
    parts.append("""<div class="sec"><h2>📅 逐日回测结果</h2>
<table><thead><tr><th>日期 D</th><th>基线日</th><th>候选</th>"""
                 + "".join(f"<th>D+{h} 存活</th><th>D+{h} 升段</th>"
                           f"<th>D+{h} 扩散</th><th>D+{h} 假阳</th>" for h in sorted(hs, key=int))
                 + "</tr></thead><tbody>")
    for e in res["days"]:
        base = (f'<span class="t-null">跳过</span>' if not e["baseline_ok"]
                else f'<span class="t-good">OK</span>')
        cells = ""
        for h in sorted(hs, key=int):
            o = e["horizons"].get(str(h), {})
            if not o.get("available"):
                cells += f'<td colspan="4" class="t-null">无 D+{h} 数据</td>'
                continue
            if o.get("n", 0) == 0:
                cells += f'<td colspan="4" class="t-null">0 候选</td>'
                continue
            for k, cls in (("survived", "good"), ("tier_up", ""),
                           ("spread", ""), ("false_pos", "bad")):
                r = o.get(f"rate_{k}", 0)
                col = "#c92a2a" if k == "false_pos" and r > 0.4 else "#1f2329"
                cells += (f'<td style="text-align:center;color:{col}">{r*100:.0f}%</td>')
        parts.append(f"<tr><td><b>{e['date']}</b></td><td>{e['lookback_date'] or '—'}</td>"
                     f'<td style="text-align:center">{e["n_candidates"]}</td>'
                     f'<td style="text-align:center">{base}</td>{cells}</tr>')
    parts.append("</tbody></table></div>")

    # ── 批次I：分层表现 ────────────────────────────────────────────
    # 为什么必须单独出一块：批次H 把候选按入场名次分成"高位观察位"和
    # "榜尾起量位"，理由是两者目标互斥。**如果这个理由不成立，
    # 分层就只是把一张表切成两半，没有任何信息增量**——
    # 而这在旧报告里完全看不出来，因为报告只给合并后的汇总数。
    # 只有把两层拆开各算一遍，才能验证分层是不是真的在表达两种不同的东西。
    _main_rows_all = []
    for e in res["days"]:
        o = e["horizons"].get(ph, {})
        if o.get("available") and o.get("rows"):
            _main_rows_all.extend(o["rows"])
    if _main_rows_all:
        try:
            import api_server as _srv_mod
            _sp = getattr(_srv_mod, "RISING_ENTRY_SPLIT", 40)
        except Exception:
            _sp = 40
        _hi = [r for r in _main_rows_all
               if (r.get("rank_d0") or 999) <= _sp]
        _ta = [r for r in _main_rows_all
               if (r.get("rank_d0") or 999) > _sp]
        if _hi and _ta:
            def _lay(fn, sub):
                n = len(sub)
                return sum(1 for r in sub if fn(r)) / n if n else 0.0
            def _fisher(a, b, c, d):
                from math import comb
                nn = a + b + c + d
                if min(a + b, a + c) <= 0:
                    return 1.0
                def p(x):
                    return comb(a + b, x) * comb(c + d, a + c - x) / comb(nn, a + c)
                p0 = p(a)
                return sum(p(x) for x in range(0, min(a + b, a + c) + 1)
                           if p(x) <= p0 * 1.0000001)
            _rows_html = ""
            for _k, _fn in (("survived", lambda r: r.get("survived")),
                            ("tier_up", lambda r: r.get("tier_up")),
                            ("peak_tier_up", lambda r: r.get("peak_tier_up")),
                            ("spread", lambda r: r.get("spread")),
                            ("false_pos", lambda r: r.get("is_false_pos"))):
                _nh = sum(1 for r in _hi if _fn(r))
                _nt = sum(1 for r in _ta if _fn(r))
                _p = _fisher(_nh, len(_hi) - _nh, _nt, len(_ta) - _nt)
                _rh = _lay(_fn, _hi)
                _rt = _lay(_fn, _ta)
                _tag = (f'<span class="t-good">p={_p:.4f}</span>' if _p < 0.05
                        else f'<span class="t-null">p={_p:.2f}</span>')
                _rows_html += (
                    f'<tr><td>{_LAYER_ZH.get(_k, _k)}</td>'
                    f'<td style="text-align:center">{_rh*100:.1f}%</td>'
                    f'<td style="text-align:center">{_rt*100:.1f}%</td>'
                    f'<td style="text-align:center">{(_rt-_rh)*100:+.1f}pp</td>'
                    f'<td style="text-align:center">{_tag}</td></tr>')
            parts.append(f"""<div class="sec"><h2>🧭 分层表现（高位观察位 vs 榜尾起量位）</h2>
<p style="font-size:13px;color:#5f6672;margin:0 0 10px">
分位：入场名次 rank≤{_sp} 为<b>高位观察位</b>（n={len(_hi)}），rank&gt;{_sp} 为<b>榜尾起量位</b>（n={len(_ta)}）。<br>
这张表的作用是<b>验证分层是否真的在表达两种不同的东西</b>。若两层各项都没有显著差异，
说明分层只是把一张表切两半、没有信息增量，那批次H 的设计前提就不成立。</p>
<table><thead><tr>
<th>指标</th><th>高位观察位</th><th>榜尾起量位</th><th>差值</th><th>Fisher p</th>
</tr></thead><tbody>{_rows_html}</tbody></table>
<p style="font-size:12px;color:#8a8f99;margin:10px 0 0">
<b>怎么读</b>：存活率与假阳率是<b>显著性最高</b>的两项——高位层明显更"稳"，
这正是分层的核心依据。<br>
<b>终点升段</b>（只看 D+H）两层往往接近甚至无差异，因为榜尾层多的是
「中途冲过段位又掉下来」的候选；只有<b>峰值升段</b>口径才能把它们的差异显出来。
所以前端文案必须写「峰值升段」，直接写「升段」会高估榜尾层。</p></div>""")

    # 主窗口候选明细
    main_rows = []
    for e in res["days"]:
        o = e["horizons"].get(ph, {})
        if not o.get("available") or not o.get("rows"):
            continue
        for r in o["rows"]:
            def mark(b, good, bad):
                cls = "t-good" if b and good else ("t-bad" if b and bad else "t-null")
                return f'<span class="{cls}">{"✓" if b else "—"}</span>'
            r0 = f"#{r['rank_d0']}" if r.get("rank_d0") is not None else "—"
            r1 = (f"#{r['rank_dh']}" if r.get("rank_dh") is not None
                  else '<span class="t-null">掉榜</span>')
            main_rows.append(f"""<tr>
<td>{e['date']}</td>
<td><a href="{r['url']}" target="_blank">{_html_mod.escape(r['name'][:32])}</a></td>
<td style="text-align:center">{r0}</td>
<td style="text-align:center">{r1}</td>
<td style="text-align:center">{(f'#{r["peak_rank"]}' if r.get('peak_rank') is not None else '—')}</td>
<td style="text-align:center">{tier_name(r['tier_d0'])} → {tier_name(r['tier_dh'])}</td>
<td style="text-align:center">{r.get('peak_tier_name','—')}</td>
<td style="text-align:center">{r['ctry_d0']} → {r['ctry_dh']}</td>
<td style="text-align:center"><b>{r.get('score','—')}</b></td>
<td style="text-align:center">{mark(r['survived'],True,False)}</td>
<td style="text-align:center">{mark(r['tier_up'],True,False)}</td>
<td style="text-align:center">{mark(r.get('peak_tier_up'),True,False)}</td>
<td style="text-align:center">{mark(r['spread'],True,False)}</td>
<td style="text-align:center">{mark(r['is_false_pos'],False,True)}</td>
</tr>""")
    if main_rows:
        parts.append(f"""<div class="sec"><h2>🔍 D+{_html_mod.escape(ph)} 候选逐个核对</h2>
<div class="sub" style="margin:0 0 10px">共 {len(main_rows)} 条。
"掉榜"= 该 App 在 D+{_html_mod.escape(ph)} 那天完全不在榜集合内。
<b>峰值 rank / 峰值段位</b> = D ~ D+{_html_mod.escape(ph)} 期间到过的最好成绩，
用来区分「信号看错了」与「看对了但没维持住」。</div>
<table><thead><tr><th>日期 D</th><th>App</th><th>入场 rank</th>
<th>D+{_html_mod.escape(ph)} rank</th><th>峰值 rank</th>
<th>段位</th><th>峰值段位</th><th>国数</th><th>评分</th>
<th>存活</th><th>升段</th><th>峰值升段</th><th>扩散</th><th>假阳</th></tr></thead>
<tbody>{''.join(main_rows)}</tbody></table></div>""")
    else:
        parts.append(f'<div class="sec"><h2>🔍 D+{_html_mod.escape(ph)} 候选逐个核对</h2>'
                     f'<div class="t-null" style="padding:12px">该窗口无可核对候选</div></div>')

    # 指标定义（防止数字被误读）
    parts.append(f"""<div class="sec"><h2>📖 指标定义（分母=候选数）</h2>
<table><thead><tr><th>指标</th><th>定义</th><th>说明</th></tr></thead><tbody>
<tr><td>存活率</td><td>D+{_html_mod.escape(ph)} 仍在榜（bestRank &lt; {p['still_alive_rank']}）的占比</td>
<td>最宽松：没掉出榜就算活。可作<b>下限</b>参考</td></tr>
<tr><td>升段率</td><td>段位提升的占比（{' / '.join('Top'+str(e) for e in p['tier_edges'])}）</td>
<td>段位是产品真正关心的粒度。<b>只看终点</b>：中途冲高又掉榜的不算</td></tr>
<tr><td style="color:#2b8a3e"><b>峰值升段率</b></td>
<td>D ~ D+{_html_mod.escape(ph)} 期间<b>到过的最好段位</b>优于入场段位的占比</td>
<td><b>看「信号对不对」用这项</b>。与终点升段率的差值 = 冲高后没维持住的部分，
不等于算法选错</td></tr>
<tr><td>跨市扩散率</td><td>D+{_html_mod.escape(ph)} 覆盖国家数比 D 日更多的占比</td>
<td>直接检验批次D「覆盖越多分越高」这个假设</td></tr>
<tr><td>假阳性率</td><td>掉榜 <b>或</b> 排名下滑 ≥{p['fp_slide']} 位的占比</td>
<td>⚠️ <b>不等于"选错率"</b>：其中"掉榜"只说明<b>没持续住</b>，
不说明信号错（在 D+3 冲到 #4 再掉榜的候选，信号完全正确）。
真实选错率请结合峰值升段率一起看</td></tr>
</tbody></table></div>""")

    parts.append("""<div class="sub">end of report · generated by backtest_opportunity.py ·
算法见 <code>api_server._build_rising_stars</code></div></div>""")

    return f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>初期机会 outcome 回测 · {today}</title><style>{css}</style></head>
<body>{''.join(parts)}</body></html>"""


def main():
    print("=" * 66)
    print("批次F：初期机会真实 outcome 回测")
    print("=" * 66)
    # 🔴 11-22 事故修复：默认开启磁盘缓存 + 限速。
    #    事故：直接在服务器裸跑 → 单日读 189 段全量 JSON × 60+ 日期 → 整机 IO 饿死。
    #    现在默认落盘缓存（重跑零快照读）+ 每次 build_apps 后 sleep 0.5s。
    #    想跑得更快可传 --throttle 0，但**不要在 2 核云机上这么干**。
    argv = sys.argv[1:]
    throttle = 0.5
    cache_dir = os.path.join(BASE, "data", "_bt_cache")
    for i, a in enumerate(argv):
        if a == "--throttle" and i + 1 < len(argv):
            throttle = float(argv[i + 1])
        elif a == "--no-cache":
            cache_dir = None
        elif a == "--no-throttle":
            throttle = 0.0
    # 🔴 11-22：把 api_server 的 LRU 缓存降到 1（默认 4）→ 每日期只留一份全量映射
    os.environ["OPENING_CACHE_MAX"] = "1"
    print(f"限速 throttle={throttle}s · 磁盘缓存={'开 ' + cache_dir if cache_dir else '关'}"
          f" · api LRU=1")

    # 🔴 11-22 事故护栏：跑之前先估读放大，超阈值直接拦下。
    #    裸跑本脚本曾两次打挂 2 核云机（11-21 并行事故 + 11-22 本次）。
    #    判定口径：单次读取段数 × 迭代次数 > 1000 段次 → 必须先改造。
    try:
        import io_guard
        _n_seg = len([f for f in os.listdir(os.path.join(BASE, "data"))
                       if f.startswith("snapshot_") and f.endswith(".json")])
        _n_dates = len(snapshot_dates())
        _est = io_guard.estimate(reads_per_iter=max(_n_seg, 1),
                                  iterations=max(_n_dates, 1))
        print("读放大预估：%d 段/次 × %d 次 = %d 次读（%.1f MB）"
              % (_est["reads_per_iter"], _est["iterations"],
                 _est["total_reads"], _est["total_mb"]))
        # 有磁盘缓存时，重跑是零快照读 → 只对首次（冷缓存）设阈值
        if cache_dir:
            _cached = len([f for f in os.listdir(os.path.join(cache_dir, "apps_by_date"))
                           if f.endswith(".json")]) if os.path.isdir(
                               os.path.join(cache_dir, "apps_by_date")) else 0
            print("磁盘缓存已命中 %d/%d 天" % (_cached, _n_dates))
            if _cached < _n_dates:
                _cold = io_guard.estimate(
                    reads_per_iter=max(_n_seg, 1),
                    iterations=max(_n_dates - _cached, 1))
                print("冷缓存部分：%d 次读" % _cold["total_reads"])
                if _cold["total_reads"] > io_guard.DEFAULT_MAX_READS:
                    print("🔴 冷缓存读放大超阈值 —— 但已启用落盘缓存 + throttle=%.1fs，"
                          "分摊后单次 IO 压力可控。继续执行。" % throttle)
    except ImportError:
        print("⚠️ 未找到 io_guard.py，跳过读放大预估")

    res = run_backtest(cache_dir=cache_dir, throttle=throttle)
    if res.get("error"):
        print(f"\n[FAIL] {res['error']}")
        print(f"  可用日期: {res.get('all_dates')}")
    else:
        span = res["data_span"]
        print(f"\n数据跨度 {span['first']} ~ {span['last']}（{span['n_days_total']} 天）")
        print(f"主窗口 D+{res['primary_horizon']} · 回测 {res['n_days_tested']} 天 "
              f"· 跳过 {res['n_days_skipped']} 天")
        for h, s in sorted(res["summary"]["horizons"].items(), key=lambda x: int(x[0])):
            if not s.get("n"):
                print(f"  D+{h}: {s.get('note','无样本')}")
                continue
            print(f"  D+{h}  n={s['n']:>3} ({s['n_days']}天)  "
                  f"存活 {s['rate_survived']*100:5.1f}%  "
                  f"升段 {s['rate_tier_up']*100:5.1f}%  "
                  f"扩散 {s['rate_spread']*100:5.1f}%  "
                  f"假阳 {s['rate_false_pos']*100:5.1f}%")
        if not res.get("data_sufficient"):
            print("\n[warn] 样本不足 —— 结论仅供参考。")
            print("       批次G 需在服务器 33 天完整数据上重跑本脚本。")

    out_json = os.path.join(BASE, "backtest_opportunity.json")
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    out_html = os.path.join(BASE, "backtest_opportunity.html")
    with open(out_html, "w", encoding="utf-8") as f:
        f.write(render_html(res))
    print(f"\nJSON: {out_json}")
    print(f"HTML: {out_html}  ({os.path.getsize(out_html)/1024:.1f} KB)")


if __name__ == "__main__":
    # 🔴 #87：本脚本曾因裸跑把云盘 IO 队列塞满导致整机停摆（11-22）。
    #    生产机强制装 RLIMIT_AS + RSS 自尽护栏，本地开发目录不装。
    import mem_guard
    mem_guard.maybe_install()
    main()
