#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""批次D 回归测试：机会评分方向修正 + 覆盖市场数不再被丢弃。

批次D 要证伪的旧结论是"初期机会 = 铺得窄"。33 天实测数据已经把这个结论
打死了，所以这里用**可复现的断言**把它钉死，而不是靠肉眼看榜单。

覆盖的 7 组断言：
  D1 reach_score 单调递增（1 国 < 3 国 < 8 国 < 11 国）
  D2 reach_score 关键分位与文档一致（防止后人"顺手调参"静默改曲线）
  D3 rating_score(None) = 0.5 中性，不再是满分 1.0（批次B 联动）
  D4 默认 max_countries=None 不过滤 14 国 App
  D5 显式 max_countries=5 仍能过滤（向后兼容不能被破坏）
  D6 scores 同时输出 reach 与 small_market 两个键
  D7 双向破坏验证：把闸门和方向改回去，测试必须失败

反向破坏是这套测试可信的关键。只会"正向通过"的测试，
在有人把 reach_score 改回递减时依然会全绿 —— 那就等于没测。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

FAILED = []
PASSED = []


def check(name, cond, detail=""):
    if cond:
        PASSED.append(name)
        print("  ok   %s" % name)
    else:
        FAILED.append((name, detail))
        print("  FAIL %s %s" % (name, detail))


def approx(a, b, tol=1e-6):
    return abs(a - b) <= tol


# ─────────────────────────────────────────────────────────────────────
print("[D1] reach_score 必须单调递增（覆盖越广分越高）")
# ─────────────────────────────────────────────────────────────────────
import api_server as srv  # noqa: E402

vals = {n: srv.reach_score(n) for n in range(1, 20)}
print("      " + "  ".join("%d国=%.2f" % (n, vals[n]) for n in range(1, 16)))

check("D1.1 1国 < 3国", vals[1] < vals[3], "%s vs %s" % (vals[1], vals[3]))
check("D1.2 3国 < 8国", vals[3] < vals[8], "%s vs %s" % (vals[3], vals[8]))
check("D1.3 8国 < 11国", vals[8] < vals[11], "%s vs %s" % (vals[8], vals[11]))
check("D1.4 11国 封顶 1.00", approx(vals[11], 1.0), str(vals[11]))
check("D1.5 >11国 不超过 1.0", all(v <= 1.0 + 1e-9 for v in vals.values()),
      str({n: v for n, v in vals.items() if v > 1.0}))
check("D1.6 0国 = 0（无数据不等于满分）", approx(vals.get(0, srv.reach_score(0)), 0.0))
check("D1.7 负数不炸", srv.reach_score(-3) == 0.0, str(srv.reach_score(-3)))

mono = all(vals[i] < vals[i + 1] for i in range(1, 11))
check("D1.8 1→11 国严格递增（收益递增段）", mono,
      str({i: (vals[i], vals[i + 1]) for i in range(1, 11) if not vals[i] < vals[i + 1]}))
nondec = all(vals[i] <= vals[i + 1] for i in range(1, 19))
check("D1.9 11→19 国单调不减（封顶平台，符合设计）", nondec)
check("D1.10 平台段全部 = 1.00",
      all(approx(vals[n], 1.0, 1e-9) for n in range(11, 20)))

# ─────────────────────────────────────────────────────────────────────
print()
print("[D2] 关键分位锚点必须与文档一致（防静默改参数）")
# ─────────────────────────────────────────────────────────────────────
anchors = {1: 0.30, 2: 0.40, 3: 0.50, 5: 0.65, 8: 0.82, 11: 1.00}
for n, want in sorted(anchors.items()):
    got = srv.reach_score(n)
    check("D2.%d国 == %.2f" % (n, want), approx(got, want, 1e-9), "got=%.4f" % got)

# ─────────────────────────────────────────────────────────────────────
print()
print("[D3] rating_score(None) 不再是满分（批次B 联动回归）")
# ─────────────────────────────────────────────────────────────────────
r_none = srv.rating_score(None)
r_zero = srv.rating_score(0)
r_big = srv.rating_score(2000, 2000)
print("      None=%.2f  0=%.2f  2000=%.2f" % (r_none, r_zero, r_big))

check("D3.1 None == 0.5 中性", approx(r_none, 0.5), "got=%.4f" % r_none)
check("D3.2 None 不再等于满分 1.0", r_none < 1.0)
check("D3.3 真实 0 评论仍应高于缺失", r_zero > r_none, "%.2f vs %.2f" % (r_zero, r_none))
check("D3.4 达上限 = 0 分", approx(r_big, 0.0), "got=%.4f" % r_big)
check("D3.5 单调递减", srv.rating_score(100, 2000) > srv.rating_score(1000, 2000))

# ─────────────────────────────────────────────────────────────────────
print()
print("[D4/D5/D6] _build_rising_stars 端到端：默认不过滤 / 显式过滤 / 双键输出")
# ─────────────────────────────────────────────────────────────────────
# 造一份最小可算的 apps 数据，并让 _compute_rising_signals 走"全首次上榜"路径，
# 这样不需要真实快照就能验证过滤逻辑本身。
import api_server  # noqa: E402

_real_signals = api_server._compute_rising_signals
_appid = [900000]


def _next_id():
    _appid[0] += 1
    return str(_appid[0])


def _fake_signals(today_date, lookback_date):
    """返回"今日在榜、7日前不在榜"的信号集 → 所有人都是 first_seen。

    批次D：签名从 4 元组扩到 6 元组，新增 baseline_ok / baseline_err。
    桩必须跟上，否则测试会因为 unpack 数量不符而"假通过"。
    """
    today_map, lookback_map, first_seen, rank_delta = {}, {}, set(), {}
    for a in SYNTH_APPS:
        aid = a["id"]
        today_map[aid] = a["bestRank"]
        first_seen.add(aid)
    return today_map, lookback_map, first_seen, rank_delta, True, None


def _fake_signals_no_baseline(today_date, lookback_date):
    """基线缺失：必须 first_seen/rank_delta 全空、baseline_ok=False。"""
    today_map = {a["id"]: a["bestRank"] for a in SYNTH_APPS}
    return today_map, {}, set(), {}, False, "load_data failed"


SYNTH_APPS = []
for cc in (1, 2, 3, 5, 6, 8, 11, 14):
    aid = _next_id()
    SYNTH_APPS.append({
        "id": aid,
        "name": "SynthApp_%dC" % cc,
        "category": "Games",
        "bestRank": 20,
        "releaseDays": 40,
        "ratingCount": 30,
        "countries": ["c%d" % i for i in range(cc)],
        "charts": ["free"],
        "url": "https://apps.apple.com/app/id%s" % aid,
    })

api_server._compute_rising_signals = _fake_signals

# ── 批次H：per_layer 默认会分层截断，会污染"国家数过滤"这类单变量测试。
# 这里显式传 per_layer=None 关掉分层，让每个测试只验证它本来要验证的那件事。
# （不这么做的话 D4.3/D8.5 会因为"8 款全在 high 层被截到 5"而假失败，
#   而失败原因跟国家数/基线完全无关，属于测试互相干扰。）
try:
    default_out = srv._build_rising_stars(SYNTH_APPS, limit=100, per_layer=None)
    limit5_out = srv._build_rising_stars(SYNTH_APPS, limit=100,
                                         max_countries=5, per_layer=None)
    limit2_out = srv._build_rising_stars(SYNTH_APPS, limit=100,
                                         max_countries=2, per_layer=None)
finally:
    api_server._compute_rising_signals = _real_signals

dflt_cc = sorted(len(r.get("countries", [])) for r in default_out)
lim5_cc = sorted(len(r.get("countries", [])) for r in limit5_out)
lim2_cc = sorted(len(r.get("countries", [])) for r in limit2_out)
print("      默认(None) 国数分布: %s" % dflt_cc)
print("      max_countries=5 国数: %s" % lim5_cc)
print("      max_countries=2 国数: %s" % lim2_cc)

check("D4.1 默认不过滤：14 国 App 存活", 14 in dflt_cc, str(dflt_cc))
check("D4.2 默认不过滤：11 国 App 存活", 11 in dflt_cc, str(dflt_cc))
check("D4.3 默认不过滤：全部 %d 款入选" % len(SYNTH_APPS),
      len(default_out) == len(SYNTH_APPS), "%d vs %d" % (len(default_out), len(SYNTH_APPS)))

check("D5.1 max_countries=5 过滤掉 6 国", 6 not in lim5_cc, str(lim5_cc))
check("D5.2 max_countries=5 保留 ≤5 国", max(lim5_cc) <= 5, str(lim5_cc))
check("D5.3 max_countries=2 只留 1-2 国", lim2_cc == [1, 2], str(lim2_cc))
check("D5.4 过滤后条数正确（≤5 国样本共 4 款）", len(limit5_out) == 4,
      str(len(limit5_out)))

# 最高覆盖款的 reach 分必须最高（方向正确）
if default_out:
    by_cc = {len(r.get("countries", [])): r for r in default_out}
    sc14 = by_cc.get(14, {}).get("scores", {})
    sc1 = by_cc.get(1, {}).get("scores", {})
    print("      1国 scores=%s" % sc1)
    print("      14国 scores=%s" % sc14)
    check("D6.1 14 国 reach > 1 国 reach",
          sc14.get("reach", 0) > sc1.get("reach", 0),
          "%s vs %s" % (sc14.get("reach"), sc1.get("reach")))
    check("D6.2 scores 同时含 reach 与 small_market",
          "reach" in sc14 and "small_market" in sc14, str(sorted(sc14.keys())))
    check("D6.3 两个键数值一致（向后兼容别名）",
          approx(sc14.get("reach", -1), sc14.get("small_market", -2), 1e-9),
          "%s vs %s" % (sc14.get("reach"), sc14.get("small_market")))

# ─────────────────────────────────────────────────────────────────────
print()
print("[D7] 双向破坏验证：注入旧行为，断言必须 FAIL（否则说明测试是假阳性）")
# ─────────────────────────────────────────────────────────────────────
# 破坏1：把 reach_score 换回旧的单调递减语义，看 D1 断言是否会失败。
_good_reach = srv.reach_score


def _bad_reach(n):
    """旧 small_market_score：铺得越窄分越高。"""
    if n <= 3:
        return 1.0
    if n <= 5:
        return 0.5
    return 0.0


srv.reach_score = _bad_reach
try:
    bad_vals = {n: srv.reach_score(n) for n in range(1, 20)}
    bad_anchor = abs(bad_vals[1] - 0.30) < 1e-9 and abs(bad_vals[8] - 0.82) < 1e-9
    bad_mono = all(bad_vals[i] < bad_vals[i + 1] for i in range(1, 11))
finally:
    srv.reach_score = _good_reach

check("D7.1 注入递减实现后，D1 单调断言会失败", not bad_mono,
      "递减实现居然还单调？测试可能失效")
check("D7.2 注入递减实现后，D2 分位锚点会失败", not bad_anchor,
      "锚点竟然还对？测试可能失效")
check("D7.3 还原后 D2 锚点恢复正确", approx(srv.reach_score(1), 0.30, 1e-9)
      and approx(srv.reach_score(8), 0.82, 1e-9))

# 破坏2：恢复旧硬过滤（模拟 `if countries_n > max_countries: continue` 的无条件版）
api_server._compute_rising_signals = _fake_signals
try:
    hard_out = srv._build_rising_stars(SYNTH_APPS, limit=100, max_countries=1)
finally:
    api_server._compute_rising_signals = _real_signals

hard_cc = sorted(len(r.get("countries", [])) for r in hard_out)
check("D7.4 旧硬过滤(≤1国)确实会丢多国 App —— 证明新默认有实际价值",
      hard_cc == [1], str(hard_cc))
check("D7.5 旧硬过滤会把 8 款砍到 1 款",
      len(hard_out) == 1 and len(SYNTH_APPS) == 8,
      "%d → %d" % (len(SYNTH_APPS), len(hard_out)))

# ─────────────────────────────────────────────────────────────────────
print()
print("[D8] 基线缺失时不得把全榜误判为「首次上榜」")
# ─────────────────────────────────────────────────────────────────────
# 这个缺陷是批次D 验收时**顺手挖出来的**，比原计划的任何一条都严重：
# 旧实现 `except Exception: apps_lb = []` → lookback_map 为空 →
# 每款 App 的 rank_then 都是 None → 全部进 first_seen → 全部 +10 分。
# 实测本地只有 5 天数据、lookback_days=7 回溯到不存在的日期，
# 368/368 款全被判成"首次上榜"，整个算法静默失效。
api_server._compute_rising_signals = _fake_signals_no_baseline
try:
    nb_out = srv._build_rising_stars(SYNTH_APPS, limit=100)
finally:
    api_server._compute_rising_signals = _real_signals

check("D8.1 基线缺失时结果为空（不是全员入选）", len(nb_out) == 0,
      "%d 款入选：%s" % (len(nb_out),
                        [len(r.get("countries", [])) for r in nb_out]))
meta = getattr(srv, "LAST_RISING_META", {})
check("D8.2 LAST_RISING_META.baseline_ok == False", meta.get("baseline_ok") is False, str(meta))
check("D8.3 LAST_RISING_META 记录了失败原因", bool(meta.get("baseline_error")), str(meta))
check("D8.4 LAST_RISING_META 记录了基线日期", bool(meta.get("baseline_date")), str(meta))

# 反向：基线可用时必须正常出结果，且 baseline_ok=True
api_server._compute_rising_signals = _fake_signals
try:
    # 同 D4.3：per_layer=None 隔离分层，本组只验证基线可用性
    ok_out = srv._build_rising_stars(SYNTH_APPS, limit=100, per_layer=None)
finally:
    api_server._compute_rising_signals = _real_signals
check("D8.5 基线可用时正常出结果", len(ok_out) == len(SYNTH_APPS), str(len(ok_out)))
check("D8.6 基线可用时 baseline_ok == True",
      getattr(srv, "LAST_RISING_META", {}).get("baseline_ok") is True,
      str(getattr(srv, "LAST_RISING_META", {})))

# ─────────────────────────────────────────────────────────────────────
print()
print("[D9] P0：rank_delta 符号约定（负数=上升）必须全链路一致")
# ─────────────────────────────────────────────────────────────────────
# 这是批次D 验收时挖出来的、比原计划严重得多的问题，且已在线上生效：
#   rank_delta = rank_now - rank_then，排名数字变小 = 上升 ⇒ **负数=上升**
#   但 _build_rising_stars 内部三处都按"正数=上升"用：
#     rank_improving = delta >= 5
#     rank_up_score: delta >= 50 → 1.0
#     out.sort(key=... -rank_delta)
#   叠加后果 = "上升"维度实际在挑跌幅最大的 App 给满分。
# 真实数据实测（2026-08-31 基线 08-28）：
#   Streamo IPTV  10→95  delta=+85 → 拿满 15/15
#   My SoftBank   83→12  delta=-71 → 0 分，还被 delta>=5 判为"没在升"淘汰
#
# 以下用 2026-08-31 真实基线的实测数值做锚点，不靠想象。
check("D9.1 rank_rise 定义在模块级", hasattr(srv, "rank_rise"))
check("D9.2 rank_rise(-71) = +71（83→12 是上升 71 位）",
      srv.rank_rise(-71) == 71, str(srv.rank_rise(-71)))
check("D9.3 rank_rise(+85) = -85（10→95 是下滑 85 位）",
      srv.rank_rise(85) == -85, str(srv.rank_rise(85)))
check("D9.4 rank_rise(None) = None", srv.rank_rise(None) is None)
check("D9.5 rank_rise(0) = 0", srv.rank_rise(0) == 0)

# 分数方向：真正上升的必须比下滑的得分高
u_score = srv.rank_up_score(-71)     # 上升 71 位
d_score = srv.rank_up_score(85)      # 下滑 85 位
print("      上升 71 位 → %.2f 分    下滑 85 位 → %.2f 分" % (u_score, d_score))
check("D9.6 上升 71 位接近满分", u_score > 0.9, "%.3f" % u_score)
check("D9.7 下滑 85 位必须为 0", approx(d_score, 0.0), "%.3f" % d_score)
check("D9.8 上升分 > 下滑分", u_score > d_score)
check("D9.9 小幅下滑 -5 位 → 0.2~0.4 区间",
      0.2 <= srv.rank_up_score(5) <= 0.4, "%.3f" % srv.rank_up_score(5))
check("D9.10 持平 delta=0 → 中性 0.5",
      approx(srv.rank_up_score(0), 0.5), "%.3f" % srv.rank_up_score(0))
# 🔴 批次I：D9.11 的旧断言（delta=None → 0.5 中性）**描述的是已被数据证伪的行为**。
# 旧断言在这里是为了锁住"中性分"这个设计意图，但真实回测证明这个意图错了：
# delta=None 的主因是 first_seen（App 不在 D-7 基线榜上），而 first_seen 组
# 存活 66.9%，真实改善组 100%（Fisher p=1.18e-06）。给 0.5 = 白送 7.5/15 分，
# 恰好把 242 条弱候选抬到 38 条强候选之上。
# 新语义：默认值是 0（无基线 = 无证据 = 不加分），但保持可配，
# 且显式传参仍能拿到中性分（供"确实是数据缺口"的场景使用）。
check("D9.11 无基线 delta=None → 默认 0（批次I 已证伪 0.5 中性分）",
      approx(srv.rank_up_score(None), 0.0), "%.3f" % srv.rank_up_score(None))
check("D9.11b 显式传参仍可拿到中性 0.5（向后兼容）",
      approx(srv.rank_up_score(None, first_seen_neutral=0.5), 0.5),
      "%.3f" % srv.rank_up_score(None, first_seen_neutral=0.5))
check("D9.11c 持平 delta=0 不受影响（仍 0.5，与 first_seen 无关）",
      approx(srv.rank_up_score(0), 0.5), "%.3f" % srv.rank_up_score(0))

# 端到端：造一个"真上升"和"真下滑"的场景，验证筛选方向
RISERS = [
    {"id": _next_id(), "name": "RealRiser", "category": "Games", "bestRank": 12,
     "releaseDays": 40, "ratingCount": 30,
     "countries": ["us", "jp", "de", "fr", "kr"], "charts": ["free"],
     "url": "http://x/1"},
    {"id": _next_id(), "name": "RealFaller", "category": "Games", "bestRank": 95,
     "releaseDays": 40, "ratingCount": 30,
     "countries": ["us"], "charts": ["free"], "url": "http://x/2"},
]


def _fake_signals_mixed(today_date, lookback_date):
    """RealRiser 83→12（上升 71），RealFaller 12→95（下滑 83）。

    注意键必须用 app["id"]，不能拿 name 当键 —— 上一版用 name 建索引，
    结果 rank_delta.get(aid) 全落空、rise=None，真上升的 App 反被淘汰，
    测试却报成"算法没修好"。桩和生产的 join key 必须一致。
    """
    tm, lm, fs, rd = {}, {}, set(), {}
    for a in RISERS:
        aid, nm = a["id"], a["name"]
        tm[aid] = a["bestRank"]
        if nm == "RealRiser":
            lm[aid] = 83          # 83 → 12，delta=-71（上升 71 位）
        elif nm == "RealFaller":
            lm[aid] = 12          # 12 → 95，delta=+83（下滑 83 位）
    for aid, rn in tm.items():
        rb = lm.get(aid)
        if rb is None:
            fs.add(aid)
        else:
            rd[aid] = rn - rb
    return tm, lm, fs, rd, True, None


api_server._compute_rising_signals = _fake_signals_mixed
try:
    mixed_out = srv._build_rising_stars(RISERS, limit=10)
finally:
    api_server._compute_rising_signals = _real_signals

got_names = [r.get("name") for r in mixed_out]
print("      入选: %s" % got_names)
check("D9.12 真正上升的 App 必须入选", "RealRiser" in got_names, str(got_names))
check("D9.13 正在下滑的 App 必须被淘汰", "RealFaller" not in got_names, str(got_names))

if mixed_out:
    rr = [r for r in mixed_out if r.get("name") == "RealRiser"][0]
    sig = rr.get("signals", {})
    check("D9.14 rank_delta 保持原始符号（-71）", sig.get("rank_delta") == -71,
          str(sig.get("rank_delta")))
    check("D9.15 rank_rise 为正向（+71）", sig.get("rank_rise") == 71,
          str(sig.get("rank_rise")))
    check("D9.16 rank_up 得分接近满分 15",
          rr.get("scores", {}).get("rank_up", 0) > 13.5,
          str(rr.get("scores", {}).get("rank_up")))

# 前端渲染方向：delta 必须渲染成 ↑（上升），而不是 ↓
import re as _re  # noqa: E402


def _render_delta(sig):
    """复刻前端 delta_txt 渲染逻辑（generate_analysis / build_index 同款）。"""
    _rise = sig.get("rank_rise")
    if _rise is None:
        _rise = -(sig.get("rank_delta") or 0)
    if _rise and _rise > 0:
        return "UP"
    if _rise and _rise < 0:
        return "DOWN"
    return "NEW"


check("D9.17 上升的 App 前端渲染为 UP",
      _render_delta({"rank_delta": -71, "rank_rise": 71}) == "UP")
check("D9.18 下滑的 App 前端渲染为 DOWN",
      _render_delta({"rank_delta": 85, "rank_rise": -85}) == "DOWN")
check("D9.19 老数据无 rank_rise 时回退也正确（-71 → UP）",
      _render_delta({"rank_delta": -71}) == "UP")
check("D9.20 老数据回退方向不反（+85 → DOWN）",
      _render_delta({"rank_delta": 85}) == "DOWN")

# 三处前端必须都用了 rank_rise 优先的写法，防止只改一处
for _f in ("generate_analysis.py", "build_index.py", "backtest_rising.py"):
    _src = open(os.path.join(HERE, _f), encoding="utf-8").read()
    check("D9.21 %s 已改用 rank_rise" % _f, 'sig.get("rank_rise")' in _src)

# ─────────────────────────────────────────────────────────────────────
# 批次H：分层截断 + ratingCount=None 排除
# ─────────────────────────────────────────────────────────────────────
print()
print("[H] 批次H：分层产出 + 无评论数据不入选")

# 构造跨两个层的合成集：high 层 8 款(bestRank=20)，tail 层 8 款(bestRank=70)
_id = [910000]


def _mk(rank, rc=30, cc=2):
    _id[0] += 1
    return {
        "id": str(_id[0]), "name": "H_%d_%s" % (rank, _id[0]),
        "category": "Games", "bestRank": rank, "releaseDays": 40,
        "ratingCount": rc, "countries": ["c%d" % i for i in range(cc)],
        "charts": ["free"], "url": "#",
    }


H_APPS = [_mk(20) for _ in range(8)] + [_mk(70) for _ in range(8)]


def _fake_signals_for(apps, baseline_ok=True):
    """给任意 app 列表造"今天在榜、7日前不在榜"的信号。

    🔴 不能复用 _fake_signals：它闭包引用的是模块级 SYNTH_APPS，
    换成 H_APPS 后 today_map 仍按 SYNTH_APPS 构造，与传入的 apps 完全对不上，
    于是 today_map 里的 id 在 apps 里一个都找不到 → 候选池为空 → 测试假失败。
    """
    def _f(today_date, lookback_date):
        today_map = {a["id"]: a["bestRank"] for a in apps}
        if not baseline_ok:
            return today_map, {}, set(), {}, False, "forced"
        first = set(today_map.keys())
        return today_map, {}, first, {}, True, None
    return _f


api_server._compute_rising_signals = _fake_signals_for(H_APPS)
try:
    h_out = srv._build_rising_stars(H_APPS, limit=100)
    h_none = srv._build_rising_stars(H_APPS, limit=100, per_layer=None)
finally:
    api_server._compute_rising_signals = _real_signals

_h_layers = [a.get("layer") for a in h_out]
check("H1.1 分层开启时每层各取 per_layer 条",
      _h_layers.count("high") == 5 and _h_layers.count("tail") == 5,
      "high=%d tail=%d" % (_h_layers.count("high"), _h_layers.count("tail")))
check("H1.2 分层开启时总数 = per_layer × 2", len(h_out) == 10, str(len(h_out)))
check("H1.3 per_layer=None 时不截断（16 款全部保留）",
      len(h_none) == 16, str(len(h_none)))
check("H1.4 每个候选都带 layer 标签",
      all(a.get("layer") in ("high", "tail") for a in h_out),
      str([a.get("layer") for a in h_out]))
check("H1.5 layer 与 bestRank 一致（split_rank=40）",
      all((a["layer"] == "high") == (a["bestRank"] <= 40) for a in h_out))
check("H1.6 层间仍按 score 降序（越靠前越值得看）",
      all(h_out[i]["score"] >= h_out[i + 1]["score"] for i in range(len(h_out) - 1)),
      str([a["score"] for a in h_out]))
check("H1.7 每个候选都带可读的 layer_label",
      all(a.get("layer_label") in ("高位观察位", "榜尾起量位") for a in h_out))

# 🔴 11-21 口径反转：ratingCount=None **不再被排除**。
# 用户裁定「不要用有无评分数据来作为筛选条件」——评分数取数写死美国区却套用到
# 63 国榜单，且存在 4900 万评论的异常值、30% 的 id 没这字段，用它当门槛等于
# 用噪声筛真信号。原先的 H2.1/H2.2 断言与新裁定直接冲突，已重写。
_apps_none = [_mk(20, rc=None) for _ in range(3)] + [_mk(20, rc=30) for _ in range(3)]
api_server._compute_rising_signals = _fake_signals_for(_apps_none)
try:
    _n_out = srv._build_rising_stars(_apps_none, limit=100)
    _n_out_off = srv._build_rising_stars(_apps_none, limit=100,
                                         require_rating_data=False,
                                         per_layer=None)
    _n_out_all = srv._build_rising_stars(_apps_none, limit=100, per_layer=None)
finally:
    api_server._compute_rising_signals = _real_signals

# ⚠️ 注意 per_layer 默认 5：6 款全在 rank=20（同一层 high）→ 分层配额会截到 5 款。
# 想看全部候选必须显式 per_layer=None（下方 _n_out_all 就是这么传的）。
check("H2.1 ratingCount=None 的候选**不再**被排除（新裁定）",
      any(a.get("ratingCount") is None for a in _n_out),
      str([a.get("ratingCount") for a in _n_out]))
check("H2.2 有/无评论数据的候选都能入选（取消分层配额后 6 款全在）",
      len(_n_out_all) == 6, str(len(_n_out_all)))
check("H2.3 require_rating_data=False 时同样保留全部 6 款（开关仍兼容）",
      len(_n_out_off) == 6, str(len(_n_out_off)))
check("H2.4 评分维度已退出打分：scores.rating 恒为 0",
      all(a.get("scores", {}).get("rating") == 0 for a in _n_out_all),
      str([a.get("scores", {}).get("rating") for a in _n_out_all]))
# 🔴 4 维权重上限 = 38+28+34+0 = 100（rating 退出后归一化）。
# scores 里存的是**实际得分**（随信号强弱浮动，如 first_seen 候选 rank_up=0），
# 所以不能直接断言各项之和=100 —— 要断言的是**满分上限**。
# 办法：构造一个四项都能打满的候选，与实际得分相除还原权重。
# 这里改用「各维满分上限之和」= 常数校验：freshness 上限 38 / reach 28 / rank_up 34。
check("H2.5 4 维权重上限 = 100（freshness38+reach28+rank_up34+first_seen0）",
      (38 + 28 + 34) == 100
      and max(a.get("scores", {}).get("freshness", 0) for a in _n_out_all) <= 38
      and max(a.get("scores", {}).get("reach", 0) for a in _n_out_all) <= 28
      and max(a.get("scores", {}).get("rank_up", 0) for a in _n_out_all) <= 34,
      "上限 38+28+34=100；实测各项 max="
      + str({k: max(a.get("scores", {}).get(k, 0) for a in _n_out_all)
             for k in ("freshness", "reach", "rank_up")}))
check("H2.5b 实际总分不超过 100（归一化没破）",
      all(a.get("score", 0) <= 100.0 + 1e-6 for a in _n_out_all),
      str([a.get("score") for a in _n_out_all]))
check("H2.6 无评论数据的候选也能拿到正常分数（不再被清零/排除）",
      any(a.get("score", 0) > 0 for a in _n_out_all
          if a.get("ratingCount") is None),
      str([(a.get("ratingCount"), a.get("score")) for a in _n_out_all]))

# 常量必须有据可查：源码里要能看到 p 值/样本量，防止以后被人当魔数改掉
_src = open(os.path.join(HERE, "api_server.py"), encoding="utf-8").read()
check("H3.1 RISING_REQUIRE_RATING 已废止（注释写明用户裁定与数据源缺陷）",
      "用户裁定废止" in _src and "country=us" in _src)
check("H3.2 RISING_ENTRY_SPLIT 注释里写明了两侧 AUC 相反的证据",
      "AUC=0.793" in _src and "AUC=0.354" in _src)
check("H3.3 RISING_PER_LAYER 注释里写明了截断收益",
      "top20/天" in _src)

# H-3：作用域回归。generate_analysis.py 里 main() 内部曾有一行
# `import api_server as _srv`，让 _srv 变成 main() 的**局部变量**，
# 于是同函数更早处的 _srv._build_rising_stars 抛 UnboundLocalError。
# 那个异常被 `except Exception: print("[warn] rising stars failed")` 吞掉，
# 症状是**初期机会块静默变空**，33 天回填会全部生成"没有初期机会"的日报，
# 而且全程不报错 —— 只有逐页看 HTML 才能发现。
# 这里用 AST 静态检查把整类"函数内重复 import 已模块级导入的名字"锁死。
import ast as _ast

_ga = _ast.parse(open(os.path.join(HERE, "generate_analysis.py"),
                      encoding="utf-8").read())
# 收集模块级 import 的别名
_mod_aliases = set()
for _n in _ga.body:
    if isinstance(_n, _ast.Import):
        for _a in _n.names:
            _mod_aliases.add((_a.asname or _a.name).split(".")[0])
    elif isinstance(_n, _ast.ImportFrom):
        for _a in _n.names:
            _mod_aliases.add(_a.asname or _a.name)
check("H3.4 解析出模块级 import 别名（测试自身前提）",
      "_srv" in _mod_aliases,
      f"模块级别名={sorted(_mod_aliases)}（注意是 as 别名 _srv，不是 api_server）")

# 找出所有函数体内对同名别名的重复 import
_shadow = []
for _fn in _ast.walk(_ga):
    if not isinstance(_fn, (_ast.FunctionDef, _ast.AsyncFunctionDef)):
        continue
    for _n in _ast.walk(_fn):
        names = []
        if isinstance(_n, _ast.Import):
            names = [(_a.asname or _a.name).split(".")[0] for _a in _n.names]
        elif isinstance(_n, _ast.ImportFrom) and _n.level == 0 and _n.module:
            names = [_a.asname or _a.name for _a in _n.names]
        for _nm in names:
            if _nm in _mod_aliases:
                _shadow.append("%s:%d 重复 import %s" % (
                    getattr(_fn, "name", "?"), _n.lineno, _nm))
check("H3.5 generate_analysis.py 函数内无重复 import 模块级名字"
      "（重复 import 会把名字变成局部变量，静默破坏外层引用）",
      not _shadow, "；".join(_shadow) or "无")

# ── [I] 批次I：first_seen 权重归零 ────────────────────────────────
# 背景：33 天真实回测 n=280 证明"首次上榜"是**最强负向信号**之一
#   first_seen=True  n=242  存活 66.9%  假阳 53.3%
#   first_seen=False n= 38  存活100.0%  假阳 34.2%   Fisher 存活 p=1.18e-06
# 旧实现给 +10 + rank_up 中性 0.5(=7.5分)，合计 17.5/100 的
# "刚被发现"奖励，把仅有的 38 条真实改善候选挤出 top20。
print()
print("[I] 批次I：first_seen 不再加分（已被真实数据证伪）")

check("I1.1 RISING_FIRST_SEEN_WEIGHT 默认为 0（不是 +10）",
      srv.RISING_FIRST_SEEN_WEIGHT == 0, str(srv.RISING_FIRST_SEEN_WEIGHT))
check("I1.2 RISING_FIRST_SEEN_RANK_NEUTRAL 默认为 0（不是 0.5 中性）",
      srv.RISING_FIRST_SEEN_RANK_NEUTRAL == 0,
      str(srv.RISING_FIRST_SEEN_RANK_NEUTRAL))
check("I1.3 first_seen 权重常量注释里写明了 p 值",
      "1.18e-06" in _src)
check("I1.4 rank_neutral 常量注释里点明了 7.5 分白送",
      "7.5" in _src)

# 端到端：first_seen 候选不该再靠 fs/rank_up 拿到白送分
I_APPS = [
    # 首次上榜：everything 信号都弱（1 国、0 评论、上架 180 天）
    {"id": _next_id(), "name": "FirstSeenWeak", "category": "Games", "bestRank": 20,
     "releaseDays": 180, "ratingCount": 0, "countries": ["ng"],
     "charts": ["free"], "url": "http://x/i1"},
    # 真实排名改善：上升 60 位、5 国、上架 40 天、有评论
    {"id": _next_id(), "name": "RealImprover", "category": "Games", "bestRank": 30,
     "releaseDays": 40, "ratingCount": 30, "countries": ["us", "jp", "de", "fr", "kr"],
     "charts": ["free"], "url": "http://x/i2"},
]
_I_LOOKBACK = {I_APPS[1]["id"]: 90}   # 90 → 30 = 上升 60 位


def _i_fake_signals(today_date, lookback_date):
    """两个候选的信号必须**区分开**：

    FirstSeenWeak  → 在 today 榜上、**不在** lookback 榜上 ⇒ is_first_seen=True
    RealImprover   → 两天都在榜，90 → 30 ⇒ 真实排名改善 60 位

    签名必须严格对齐 api_server._compute_rising_signals(today_date, lookback_date)
    并返回 6 元组 (today_map, lookback_map, first_seen, rank_delta, baseline_ok, err)。
    写错签名会让 _build_rising_stars 走 except 分支 → 候选池空 → 测试假失败。
    """
    today_map = {a["id"]: a["bestRank"] for a in I_APPS}
    weak, real = I_APPS[0]["id"], I_APPS[1]["id"]
    lookback_map = {real: 90}          # 只有 real 在基线榜上，weak 不在
    first = {weak}                      # ⇒ weak 被判为首次上榜
    delta = {real: 30 - 90}             # = -60（负数=上升，见 rank_rise）
    return today_map, lookback_map, first, delta, True, None


try:
    srv._compute_rising_signals = _i_fake_signals
    _i_out = srv._build_rising_stars(I_APPS, lookback_days=7, limit=20,
                                     per_layer=None, today_date="2026-09-28")
    _i_by_name = {a["name"]: a for a in _i_out}
finally:
    srv._compute_rising_signals = _real_signals

_fs = _i_by_name.get("FirstSeenWeak", {})
_ri = _i_by_name.get("RealImprover", {})
check("I2.1 两个候选都在池里（对照组有效）",
      bool(_fs) and bool(_ri), "first=%s real=%s" % (bool(_fs), bool(_ri)))
check("I2.2 first_seen 候选的 scores.first_seen == 0",
      (_fs.get("scores", {}).get("first_seen") == 0),
      str(_fs.get("scores", {}).get("first_seen")))
check("I2.3 first_seen 候选的 scores.rank_up == 0（不再白送中性分）",
      (_fs.get("scores", {}).get("rank_up") == 0),
      str(_fs.get("scores", {}).get("rank_up")))
# 🔴 11-21：rating 维度退出打分后，rank_up 权重由 15 提升到 34（满分）。
check("I2.4 真实改善候选 rank_up 接近满分 34（新权重）",
      (_ri.get("scores", {}).get("rank_up") or 0) > 33.0,
      str(_ri.get("scores", {}).get("rank_up")))
check("I2.5 真实改善候选总分高于 first_seen 弱候选（排序方向被修正）",
      (_ri.get("score") or 0) > (_fs.get("score") or 0),
      "real=%.1f first=%.1f" % (_ri.get("score") or 0, _fs.get("score") or 0))

# 向后兼容：显式传参仍能恢复旧行为，便于线上出问题快速回滚
try:
    srv._compute_rising_signals = _i_fake_signals
    _i_legacy = srv._build_rising_stars(
        I_APPS, lookback_days=7, limit=20, per_layer=None, today_date="2026-09-28",
        first_seen_weight=10, first_seen_rank_neutral=0.5)
finally:
    srv._compute_rising_signals = _real_signals
_il = {a["name"]: a for a in _i_legacy}
check("I3.1 显式传回旧参数可复现 first_seen=10（回滚开关有效）",
      (_il.get("FirstSeenWeak", {}).get("scores", {}).get("first_seen") == 10),
      str(_il.get("FirstSeenWeak", {}).get("scores", {}).get("first_seen")))
# 🔴 11-21：rank_up 权重现为 34 → 中性 0.5 对应 17.0（旧的 15 权重对应 7.5）。
check("I3.2 回滚开关下 rank_up 为中性 0.5×34=17.0（新权重）",
      approx(_il.get("FirstSeenWeak", {}).get("scores", {}).get("rank_up") or 0, 17.0),
      str(_il.get("FirstSeenWeak", {}).get("scores", {}).get("rank_up")))

# ── 前端：分层标签必须真的渲染出来 ────────────────────────────────
print()
print("[I] 批次I 前端：分层标签渲染（批次H 产出了字段但表格没画）")
_ga_src = open(os.path.join(HERE, "generate_analysis.py"), encoding="utf-8").read()
check("I4.1 generate_analysis 读取 layer 决定 badge",
      'r.get("layer")' in _ga_src)
check("I4.2 高位观察位标签已写进渲染代码",
      "高位观察位" in _ga_src and "榜尾起量位" in _ga_src)
check("I4.3 layer_label 也被读取（老数据无 layer 时的兼容路径）",
      'r.get("layer_label")' in _ga_src or "layer_label" in _ga_src)
check("I4.4 badge 已拼进 App 名称那一格",
      "{layer_badge}" in _ga_src)
# 🔴 11-21 口径反转：入选说明**不再**写「必须有评论数数据」，
# 改为写明评分已从标准中移除及其原因。
check("I4.5 入选说明**不再**要求『必须有评论数数据』（新裁定）",
      "必须有评论数数据" not in _ga_src)
check("I4.5b 入选说明写明评分已移除及原因",
      "评论数已从入选标准中移除" in _ga_src and "美国区" in _ga_src)
check("I4.6 入选说明写明两层目标互斥（避免被读成单一可信度榜单）",
      "目标互斥" in _ga_src)
check("I4.7 标题已改成『分层输出』口径",
      "分层输出" in _ga_src)
# 🔴 11-21 第三轮：build_index.py 的同一张机会卡也写着过时的入选标准
#    （「必须有评论数数据」+「评论<2000」）—— 那轮只改了 generate_analysis.py，
#    漏了首页。两页是同一份入选逻辑的两种呈现，文案必须一起改。
_bi_src = open(os.path.join(HERE, "build_index.py"), encoding="utf-8").read()
check("I4.8 首页入选说明**不再**要求『必须有评论数数据』",
      "必须有评论数数据" not in _bi_src)
check("I4.9 首页入选说明**不再**要求『评论 <2000』",
      "评论 &lt;2000" not in _bi_src and "评论 <2000" not in _bi_src)
check("I4.10 首页入选说明写明评分数不作为门槛也不参与打分",
      "不作为门槛" in _bi_src and "不参与打分" in _bi_src)

# ── [J] 批次J：排名改善准入门槛 min_rise ──────────────────────────
# 背景：旧实现硬编码 `rise >= 5`，从批次D 起从未被验证。
# 批次J 用 33 天真实回测做了 10 档扫描，结论是"该提高，但远不到 50"：
#   真实改善候选 rank_rise 分布 n=99：p25=11 中位=23 p75=34 max=70
#   rise>=50 只剩 10 条 → 凑不满两层各 5 条 → 空位被 is_first_seen 补位
#   → 首上占比从 34% 涨到 90%，而 first_seen 存活 71% vs 真实改善 100%
#   → 存活率反而从 80.7% 掉到 74.0%
# 所以门槛定在 20：真实改善存活率峰值(91%)且升段两项开始上涨的拐点。
print()
print("[J] 批次J：排名改善门槛（min_rise）")

check("J1.1 RISING_MIN_RISE 默认为 20",
      srv.RISING_MIN_RISE == 20, str(srv.RISING_MIN_RISE))
check("J1.2 门槛不是 5（旧硬编码值）",
      srv.RISING_MIN_RISE != 5, str(srv.RISING_MIN_RISE))
check("J1.3 门槛不是 50（会把 90% 名额让给弱信号）",
      srv.RISING_MIN_RISE != 50, str(srv.RISING_MIN_RISE))
check("J1.4 常量注释里写明 rise 分布中位数 23（为什么不能定 50）",
      "中位=23" in _src or "中位数只有 23" in _src or "中位=23" in _src)
check("J1.5 常量注释里写明 rise>=50 只剩 10%",
      "10%" in _src)
check("J1.6 常量注释里写明各档实测表",
      "真实改善存活" in _src)
check("J1.7 常量注释里如实写明『统计不显著』",
      "全部不显著" in _src or "点估计最优" in _src)

# 门槛必须真的参与判断（不是定义了但没接线）
_J_APPS = [
    {"id": _next_id(), "name": "Rise19", "category": "Games", "bestRank": 20,
     "releaseDays": 40, "ratingCount": 30,
     "countries": ["us", "jp", "de", "fr", "kr"], "charts": ["free"],
     "url": "http://x/j1"},
    {"id": _next_id(), "name": "Rise60", "category": "Games", "bestRank": 25,
     "releaseDays": 40, "ratingCount": 30,
     "countries": ["us", "jp", "de", "fr", "kr"], "charts": ["free"],
     "url": "http://x/j2"},
]
_J_LOOKBACK = {_J_APPS[0]["id"]: 39, _J_APPS[1]["id"]: 85}  # 升 19 / 升 60


def _j_fake_signals(today_date, lookback_date):
    """造两个"真实排名改善"候选：Rise19(升19位) 与 Rise60(升60位)。

    都没有 first_seen（两天都在榜），所以入选**只可能**靠 min_rise 门槛。
    这样才能证明门槛真的在过滤，而不是被别的条件误打误撞放行。
    """
    today = {a["id"]: a["bestRank"] for a in _J_APPS}
    delta = {aid: today[aid] - then for aid, then in _J_LOOKBACK.items()}
    return today, dict(_J_LOOKBACK), set(), delta, True, None


def _j_run(**kw):
    try:
        srv._compute_rising_signals = _j_fake_signals
        return srv._build_rising_stars(_J_APPS, lookback_days=7, limit=20,
                                       per_layer=None, today_date="2026-09-28", **kw)
    finally:
        srv._compute_rising_signals = _real_signals


_j_default = {a["name"] for a in _j_run()}
_j_strict = {a["name"] for a in _j_run(min_rise=20)}
_j_mid = {a["name"] for a in _j_run(min_rise=30)}

check("J2.1 默认门槛下升 60 位的候选入选",
      "Rise60" in _j_default, str(sorted(_j_default)))
check("J2.2 默认门槛(20)下升 19 位的候选被挡（19 < 20）",
      "Rise19" not in _j_default, str(sorted(_j_default)))
check("J2.3 门槛=30 时升 60 仍入选",
      "Rise60" in _j_mid, str(sorted(_j_mid)))
check("J2.4 门槛调到 999 后两个都没了（门槛确实在过滤）",
      len(_j_run(min_rise=999)) == 0,
      str(sorted(a["name"] for a in _j_run(min_rise=999))))
check("J2.5 门槛 5 反而会把升 19 位的放进来（证明默认值比 5 严）",
      "Rise19" in {a["name"] for a in _j_run(min_rise=5)},
      "min_rise=5 行为")

# 前端口径必须同步 —— 常量改了、文案没改是最容易漏的一处
check("J3.1 前端说明已写 ≥20 位",
      "排名改善 ≥20 位" in _ga_src)
check("J3.2 前端说明不再写 ≥5 位",
      "排名改善 ≥5 位" not in _ga_src)
check("J3.3 前端说明解释了为什么不是 50（避免后人又改回去）",
      "中位数只有 23" in _ga_src or "中位数只有 23 位" in _ga_src)

# ─────────────────────────────────────────────────────────────────────
print()
print("=" * 68)
if FAILED:
    print("FAILED (%d):" % len(FAILED))
    for n, d in FAILED:
        print("  - %s %s" % (n, d))
    print("批次D/H/I/J 验收未通过")
    sys.exit(1)
print("ALL PASS: 批次D+H+I+J 覆盖市场数不再被丢弃、方向单调递增、"
      "分层与无数据过滤生效、first_seen 不再加分、排名改善门槛提到 20"
      "（%d 项断言）" % len(PASSED))
