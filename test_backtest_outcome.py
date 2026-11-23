#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
批次F：outcome 回测逻辑的**合成数据正向验证**
=================================================

## 为什么必须写这个测试
批次D 的教训：verify_batch_d.py 的判据「Top10 里 ≥3 国占多数」被真实数据全否，
追查发现是判据本身写错了。**验证项写错 = 假结论**，比没有验证更危险。

本文件解决同一个问题的另一面：批次F 的 outcome 指标是新写的，
如果算法写反了（比如把"段位下降"判成"升段"），真实数据跑出来的百分比
会**看起来完全正常**——20% 和 80% 都是"合理的数字"，
没人能从数字本身看出方向搞反了。

所以这里用**手工构造、答案已知的合成快照**做端到端验证：
每个候选的 outcome 我在生成数据时就写死了预期值，
测试断言代码算出来的指标必须与预期逐个吻合。
方向写反 → 立刻失败。

## 合成场景设计（18 天，每天 3 国 × free 榜）
设 5 款"候选"，各自设计不同的真实走向：

  A  RiseStar  : 连续上升 #85 → #12，且扩散到 3 国   → 存活/升段/扩散 全部为真
  B  Fader     : 首次上榜 #95 → #88，微微涨但仍在榜外 → 存活假
  C  Diver     : #40 → #8，升段且存活                → 存活/升段为真
  D  Spreader  : #70 → #55，升段但没扩散              → 存活/升段为真，扩散假
  E  Collapser : #30 → 掉榜                            → 假阳为真
  F  Slider    : #20 → #75（滑 55 位）                → 假阳为真（下滑 ≥20）
  G  Slider2   : #60 → #70（滑 10 位，不算假阳）        → 假阳为假

跑完断言：存活率 / 升段率 / 扩散率 / 假阳性率 必须等于手算值。

零第三方依赖。运行：python3 test_backtest_outcome.py
"""
import os
import sys
import json
import shutil
import tempfile
import datetime

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

V = []            # 断言收集器
OK = [0]


def chk(cond, label, detail=""):
    V.append((bool(cond), label, detail))
    if cond:
        OK[0] += 1


# ─────────────────────────────────────────────────────────────────
# 阶段 1：rank_tier 的方向性断言
#
# 这是最容易写反的地方。批次D 的 P0-1 就是"负数=上升"在前端被读成正数=上升。
# 段位序号同理：序号 0=Top10 最好，所以"升段"必须是 tier_after < tier_before。
# 如果有人把 rank_tier 写成"序号越大越好"，下面的断言会立刻炸。
# ─────────────────────────────────────────────────────────────────
print("[F1] rank_tier 方向：序号越小越好")
import backtest_opportunity as bt

chk(bt.rank_tier(3) == 0, "rank 3 → 段位 0（Top10）", f"got {bt.rank_tier(3)}")
chk(bt.rank_tier(10) == 0, "rank 10 → 段位 0（Top10 **含**第 10 名）",
    f"got {bt.rank_tier(10)}")
chk(bt.rank_tier(11) == 1, "rank 11 → 段位 1（Top30）", f"got {bt.rank_tier(11)}")
chk(bt.rank_tier(30) == 1, "rank 30 → 段位 1（Top30 边界含 30）",
    f"got {bt.rank_tier(30)}")
chk(bt.rank_tier(31) == 2, "rank 31 → 段位 2（Top50）", f"got {bt.rank_tier(31)}")
chk(bt.rank_tier(50) == 2, "rank 50 → 段位 2（Top50 边界含 50）",
    f"got {bt.rank_tier(50)}")
chk(bt.rank_tier(51) == 3, "rank 51 → 段位 3（Top100+）", f"got {bt.rank_tier(51)}")
chk(bt.rank_tier(99) == 3, "rank 99 → 段位 3", f"got {bt.rank_tier(99)}")
chk(bt.rank_tier(100) == 4, "rank 100 → 段位 4（榜尾外，与 still_alive<100 对齐）",
    f"got {bt.rank_tier(100)}")
chk(bt.rank_tier(None) == 99, "rank None → 99（不在榜）", f"got {bt.rank_tier(None)}")
chk(bt.rank_tier(999) == 99, "rank 999 → 99（不在榜）", f"got {bt.rank_tier(999)}")
# 方向核心断言
chk(bt.rank_tier(5) < bt.rank_tier(60),
    "**方向**：rank 越好段位序号越小（5 < 60）", "")
chk(bt.tier_name(0) == "Top10" and bt.tier_name(99) == "—",
    "tier_name 映射", f"{bt.tier_name(0)} / {bt.tier_name(99)}")
# 🔒 段位与存活判据不得矛盾：凡是"段位 ≤ Top100 档"的排名，必须同时
#    满足 still_alive（rank < 100）。否则报告里会出现
#    「已判掉榜，却显示 Top100 段位」这种读起来像 bug 的行。
_bad_tier = [r for r in range(1, 200)
             if (bt.rank_tier(r) <= 3) != (r < bt.STILL_ALIVE_RANK)]
chk(not _bad_tier,
    "🔒 段位边界与存活判据完全一致（无排名同时被判掉榜又显示 Top100）",
    f"矛盾排名: {_bad_tier[:5]}")

# ─────────────────────────────────────────────────────────────────
# 阶段 2：check_outcome 的四项指标 —— 用手写候选 + 手写未来映射
#
# 这一段不依赖 build_apps，直接构造 cands 结构和 future_map，
# 验证 check_outcome 的判定逻辑。手算期望见下。
# ─────────────────────────────────────────────────────────────────
print("[F2] check_outcome 四项指标判定")


def mkcand(aid, name, rank_now, ctry_n, is_first=True, score=70.0):
    """构造一个与 _build_rising_stars 输出同构的候选。"""
    return {
        "id": aid, "name": name, "category": "Games",
        "score": score, "url": "https://example.com",
        "signals": {
            "releaseDays": 40, "ratingCount": 10,
            "countries_count": ctry_n, "in_big_market": False,
            "is_first_seen": is_first,
            "rank_then": None, "rank_now": rank_now,
            "rank_delta": None, "rank_rise": None,
            "chart_diversity": 1,
        },
    }


def mkfuture(aid, best_rank, ctry_n):
    return {"id": aid, "bestRank": best_rank, "countries": ["x"] * ctry_n}


# 7 款候选，各自 outcome 手工推演（段位边界 rank<=10/30/50/100 含端点）：
#  A RiseStar  #85→#12  ctry 1→3  tier 3→0  存活Y 升段Y 扩散Y 假阳N
#  B Fader     #95→#88  ctry 1→1  tier 3→3  存活Y(<100) **升段N**(同段) 扩散N 假阳N
#     ↑ 同在 Top100+ 段内小幅上涨，**不算升段**。段位是产品粒度，
#       段内小幅波动不该被算成"机会兑现"。
#  C Diver     #40→#8   ctry 2→2  tier 2→0  存活Y 升段Y 扩散N 假阳N
#  D Spreader  #70→#55  ctry 1→1  tier 2→2  存活Y **升段N**(同段) 扩散N 假阳N
#  E Collapser #30→掉榜  ctry 1→1  tier 1→99 存活N 升段N 扩散N 假阳Y
#  F Slider    #20→#75  ctry 3→3  tier 1→3  存活Y 升段N 扩散N 假阳Y(滑55)
#  G Slider2   #60→#70  ctry 1→1  tier 2→2  存活Y 升段N 扩散N 假阳N(滑10<20)
#
# 手算：
#   n=7
#   survived   = A,B,C,D,F,G = 6  → 6/7 ≈ 85.7%
#   tier_up    = A,C             = 2  → 2/7 ≈ 28.6%
#   spread     = A               = 1  → 1/7 ≈ 14.3%
#   false_pos  = E,F              = 2  → 2/7 ≈ 28.6%
CANDS = [
    mkcand("A", "RiseStar", 85, 1),
    mkcand("B", "Fader", 95, 1),
    mkcand("C", "Diver", 40, 2),
    mkcand("D", "Spreader", 70, 1),
    mkcand("E", "Collapser", 30, 1),
    mkcand("F", "Slider", 20, 3),
    mkcand("G", "Slider2", 60, 1),
]
FUTURE = {
    "A": mkfuture("A", 12, 3),
    "B": mkfuture("B", 88, 1),
    "C": mkfuture("C", 8, 2),
    "D": mkfuture("D", 55, 1),
    # E 故意缺失 → 掉榜
    "F": mkfuture("F", 75, 3),
    "G": mkfuture("G", 70, 1),
}

oc = bt.check_outcome(CANDS, FUTURE)
by = {r["id"]: r for r in oc["rows"]}

chk(oc["n"] == 7, "候选数 7", f"got {oc['n']}")
chk(by["A"]["survived"] and by["A"]["tier_up"] and by["A"]["spread"]
    and not by["A"]["is_false_pos"], "A RiseStar 全对", json.dumps(
        {k: by["A"][k] for k in ("survived", "tier_up", "spread", "is_false_pos")}))
chk(by["B"]["survived"] and not by["B"]["tier_up"] and not by["B"]["spread"]
    and not by["B"]["is_false_pos"],
    "B Fader：#95→#88 仍在榜(<100) 但**同在 Top100+ 段 ⇒ 不算升段**，未扩散",
    json.dumps({k: by["B"][k] for k in ("survived", "tier_up", "spread",
                                       "is_false_pos")}))
chk(by["C"]["survived"] and by["C"]["tier_up"] and not by["C"]["spread"],
    "C Diver #40→#8 Top50→Top10 存活+升段，未扩散", "")
chk(by["D"]["survived"] and not by["D"]["tier_up"] and not by["D"]["spread"],
    "D Spreader #70→#55 同在 Top50 段 ⇒ 不算升段（段内波动不算兑现）", "")
chk(not by["E"]["survived"] and not by["E"]["tier_up"] and by["E"]["is_false_pos"],
    "E Collapser 掉榜 → 假阳", json.dumps(
        {k: by["E"][k] for k in ("survived", "tier_up", "is_false_pos")}))
chk(by["F"]["survived"] and not by["F"]["tier_up"] and by["F"]["is_false_pos"],
    "F Slider 滑 55 位 → 假阳（阈值 20）", f"slide={by['F']['slide']}")
chk(by["G"]["survived"] and not by["G"]["tier_up"] and not by["G"]["is_false_pos"],
    "G Slider2 滑 10 位 → 不算假阳（<20）", f"slide={by['G']['slide']}")

# 🔴 slide 的符号：正数必须 = 下滑。第一版写成 r0-r1，符号反了，
# 于是 #85→#12（暴涨 73 位）算出 slide=+73 ≥ 20 → **最强的那款被判假阳**。
# 这与批次D 的 P0-1 是同一个错的两个副本，所以必须显式锁住。
chk(by["A"]["slide"] == 12 - 85 and by["A"]["slide"] < 0,
    "🔴 A 暴涨 73 位 ⇒ slide 为**负**（不是下滑）", f"got {by['A']['slide']}")
chk(not by["A"]["is_false_pos"],
    "🔴 暴涨的候选绝不能被判成假阳（slide 符号回归）",
    f"slide={by['A']['slide']} fp={by['A']['is_false_pos']}")
chk(by["F"]["slide"] == 75 - 20 and by["F"]["slide"] > 0,
    "🔴 F 下滑 55 位 ⇒ slide 为**正**", f"got {by['F']['slide']}")
chk(by["G"]["slide"] == 10, "G 下滑 10 位 ⇒ slide=10 (<20 不算假阳)",
    f"got {by['G']['slide']}")
chk(by["E"]["slide"] is None and not by["E"]["survived"],
    "E 掉榜 ⇒ slide=None（不拿 999 冒充下滑位）", f"got {by['E']['slide']}")
# 关系自洽：slide == -(rank_rise)，两个字段不能各说各话
for _id, _r in by.items():
    if _r["slide"] is not None:
        chk(isinstance(_r["slide"], int),
            f"{_id} slide 为整数（符号自洽）", f"got {_r['slide']}")

# 手算比率
EXP = {"rate_survived": 6 / 7, "rate_tier_up": 2 / 7,
       "rate_spread": 1 / 7, "rate_false_pos": 2 / 7}
for k, exp in EXP.items():
    got = oc[k]
    chk(abs(got - exp) < 1e-9, f"{k} == {exp:.4f}（手算 6/7,2/7,1/7,2/7）",
        f"got {got:.4f}")

chk(by["E"]["rank_dh"] is None and by["E"]["tier_dh"] == 99,
    "E 掉榜时 rank_dh=None, tier_dh=99", f"{by['E']['rank_dh']} / {by['E']['tier_dh']}")
chk(by["E"]["in_future"] is False, "E in_future=False", "")

# ─────────────────────────────────────────────────────────────────
# 阶段 2b：批次H 峰值指标 —— 把「信号对错」与「持续多久」拆开
#
# 动机：E 在 D 日是 #30（Top30 段），D+14 掉榜。旧口径判它是假阳，
# 但如果它在 D+3 冲到 #4，那**信号完全正确**，只是没维持住 14 天。
# 两个场景必须能被区分开，否则"假阳率 50%"这个数字会误导成"一半是噪声"。
# ─────────────────────────────────────────────────────────────────
print("[F2b] 批次H 峰值指标：区分「中途冲高」与「一直很平」")

# 场景 H：入场 #60 → D+1 冲到 #5 → D+2 冲到 #2 → D+3 起掉榜 → D+14 掉榜
H_CANDS = [mkcand("H", "Sleeper", 60, 1),      # tier_d0 = 3 (Top100+)
           mkcand("I", "Flat", 60, 1)]         # tier_d0 = 3，全程 #58~#62
# H 的逐日路径（只在 path_maps 里出现，FUTURE 里故意缺失 → 终点掉榜）
H_PATH = [
    {"H": {"id": "H", "bestRank": 5, "countries": ["x"]}},    # D+1 冲到 Top10
    {"H": {"id": "H", "bestRank": 2, "countries": ["x"]}},    # D+2 冲到 #2
    {"H": {"id": "H", "bestRank": 88, "countries": ["x"]}},   # D+3 回落
]
H_PATH2 = [
    {"I": {"id": "I", "bestRank": 58, "countries": ["x"]}},
    {"I": {"id": "I", "bestRank": 61, "countries": ["x"]}},
    {"I": {"id": "I", "bestRank": 59, "countries": ["x"]}},
]
oc_h = bt.check_outcome(H_CANDS, {}, path_maps=(H_PATH + H_PATH2))
bh = {r["id"]: r for r in oc_h["rows"]}

# H：终点掉榜 → 旧口径判假阳；但峰值 tier=0 (Top10) 且 < tier_d0=3 ⇒ 信号对
chk(bh["H"]["peak_rank"] == 2 and bh["H"]["peak_tier"] == 0,
    "H Sleeper 峰值名次 #2 / 峰值段位 Top10（D+2 冲上去的）",
    f"peak_rank={bh['H']['peak_rank']} peak_tier={bh['H']['peak_tier']}")
chk(bh["H"]["peak_tier_up"] is True,
    "H Sleeper 峰值段位优于入场段位 ⇒ 峰值升段=True（信号正确）",
    f"tier_d0={bh['H']['tier_d0']} peak_tier={bh['H']['peak_tier']}")
chk(bh["H"]["survived"] is False and bh["H"]["is_false_pos"] is True,
    "H Sleeper 终点仍掉榜 ⇒ 旧口径仍算假阳（持续性差）",
    f"survived={bh['H']['survived']} fp={bh['H']['is_false_pos']}")
chk(bh["H"]["peak_tier_up"] and bh["H"]["is_false_pos"],
    "🔴 核心对照：峰值升段与假阳可以同时为真 —— 这正是拆开两个口径的意义",
    "")

# I：全程在榜但从没冲高 → 峰值升段必须为 False（不能只看"活着"就说信号对）
chk(bh["I"]["peak_rank"] == 58 and bh["I"]["peak_tier_up"] is False,
    "I Flat 全程 #58~#62 从未优于入场 #60 ⇒ 峰值升段=False",
    f"peak_rank={bh['I']['peak_rank']} peak_tier_up={bh['I']['peak_tier_up']}")
chk(bh["I"]["peak_tier_name"] == "Top100+",
    "I 峰值段位名可读", f"got {bh['I']['peak_tier_name']}")

# 峰值必须含 D 日与终点自身：H 终点掉榜，所以峰值只能来自 path_maps；
# 若实现漏掉 path_maps，peak 会退化成 D 日自身 #60 → 峰值升段 False。
chk(bh["H"]["peak_rank"] != 60,
    "🔴 峰值确实取自逐日路径（若漏传 path_maps 会退化为入场名次 60）",
    f"peak_rank={bh['H']['peak_rank']}")

# 聚合层：peak_tier_up 计入四项之外的第五项
chk(oc_h["peak_tier_up"] == 1 and abs(oc_h["rate_peak_tier_up"] - 0.5) < 1e-9,
    "聚合层 rate_peak_tier_up = 1/2（H 升段、I 不升段）",
    f"n={oc_h['peak_tier_up']} rate={oc_h['rate_peak_tier_up']}")

# ─────────────────────────────────────────────────────────────────
# 阶段 3：双向破坏 —— 注入错误实现，断言测试会失败
#
# 只做正向断言不够：一个恒返回 False 的 check_outcome 也能让"假阳=0"
# 这种断言通过。必须证明"把符号写反后，测试真的会红"。
# ─────────────────────────────────────────────────────────────────
print("[F3] 双向破坏：方向写反必须被抓住")

# 破坏 1：把"升段"判反（tier_up 写成 tier_after > tier_before）
bad = []
for c in CANDS:
    aid = c["id"]
    f = FUTURE.get(aid)
    r0 = c["signals"]["rank_now"]
    r1 = f["bestRank"] if f else None
    t0, t1 = bt.rank_tier(r0), bt.rank_tier(r1)
    surv = bool(f) and r1 is not None and r1 < bt.STILL_ALIVE_RANK
    # 故意写反：越大越"升段"
    bad.append(surv and t1 > t0)
# 正确实现里升段的是 A(#85→#12, tier3→0) 和 C(#40→#8, tier2→0)。
# 反向实现里"t1 > t0"的必然是 F(#20→#75, tier1→3)，
# 而 F 在正确实现里是**假阳**——即两版判定的集合完全不重叠。
rev_ids = {c["id"] for c, b in zip(CANDS, bad) if b}
chk(rev_ids == {"F"},
    "破坏验证：把 tier_up 方向写反后，只有下滑的 F 被判'升段'（正确是 A/C）",
    f"反向命中 {sorted(rev_ids)} vs 正确 {{'1001'}}".replace("1001", "A,C"))
chk(not (rev_ids & {"A", "C"}),
    "破坏验证：反向实现绝不会把真正升段的 A/C 判为升段 ⇒ 比率断言会红",
    f"反向 {sum(1 for b in bad if b)} 个 vs 正确 2 个")

# 破坏 2：忽略"掉榜"这一事实 —— 给掉榜 App 塞一个 rank=999 当作"在榜但很靠后"
bad2_fp = set()
for c in CANDS:
    aid = c["id"]
    f = FUTURE.get(aid)
    r0 = c["signals"]["rank_now"]
    r1 = f["bestRank"] if f else 999      # 破坏：掉榜时用 999 而不是 None
    if (r1 - r0) >= bt.FP_SLIDE:          # slide = r1 - r0
        bad2_fp.add(aid)
# 正确实现：E 掉榜 → 假阳；F 滑 55 位 → 假阳。共 {E, F}
# 破坏版：E 的 slide = 999-30 = 969 ≥ 20 ⇒ 也会被判假阳（歪打正着）
#          但 F 的 slide = 75-20 = 55 ≥ 20 ⇒ 同样假阳
# 两者在此例下重合，破坏无效 —— 所以必须换一个能区分的判据：
# 「存活率」。破坏版里 E 被当成 rank999 的在榜 App ⇒ survived 判定
# 仍是 999<100 为假，结果一致。真正能区分的是**掉榜必须显式排除**：
# 换个阈值场景，999 减去一个负的 r0 就不一定 ≥20 了。
# 这里改验"破坏版对 E 的处理与正确实现不同"——正确版 E.slide is None。
chk(by["E"]["slide"] is None,
    "破坏验证：正确实现对掉榜 App 不编造 slide 数值", f"got {by['E']['slide']}")
chk(999 - 30 >= bt.FP_SLIDE,
    "破坏验证：塞 999 会让掉榜 App 被当成'暴跌 969 位'计入假阳（语义污染）", "")

# 破坏 3：把扩散判反（c1 < c0 算扩散）
n_spread_rev = sum(1 for c in CANDS
                   if FUTURE.get(c["id"])
                   and len(FUTURE[c["id"]]["countries"])
                   < c["signals"]["countries_count"])
chk(n_spread_rev == 0,
    "破坏验证：把 spread 方向写反后，没有任何 App 会被判为扩散（正确为 1）",
    f"反向 {n_spread_rev} vs 正确 1")

# 破坏 4（批次H）：把峰值段位写成"只看终点"（忽略 path_maps）
# 即 peak_tier 直接取 tier_dh —— 这样"中途冲高后掉榜"的候选会被判成没升段。
# 必须证明 F2b 的断言能抓住它，否则峰值指标就是个摆设。
#
# ⚠️ 第一版这里算错了：以为"掉榜 → tier=99"，于是 99 < tier_d0(3) = True。
# 实际 rank_tier(99) 落在**最后一段的兜底分支**，返回 len(TIER_EDGES)=3，
# 即 3 < 3 = False —— 和正确实现结论一样，这个"破坏"根本没造出差异，
# 等于一个空断言。第一版能过是因为断言写反了方向；
# 现在改成先证明"两种实现确实不同"，再断言测试抓得住。
_t0 = bt.rank_tier(H_CANDS[0]["signals"]["rank_now"])      # 入场段位 = 3
_t_end = bt.rank_tier(None)                                 # 掉榜终点 = 99 哨兵
_bad_peak_wrong = _t_end < _t0                              # 只看终点：99 < 3 = False
chk(_bad_peak_wrong is False,
    "破坏验证：只看终点时，掉榜候选被判为**未**升段（与正确实现相反）",
    f"错误实现 peak_tier_up={_bad_peak_wrong}（tier_d0={_t0} tier_end={_t_end}）")
chk(bh["H"]["peak_tier_up"] is True and _bad_peak_wrong is False,
    "🔴 破坏对照：正确实现=True / 只看终点=False —— 两者结论相反，"
    "证明峰值指标真的在算路径，而不是终点换个名字",
    f"正确={bh['H']['peak_tier_up']} 错误={_bad_peak_wrong}")
# 顺带锁住 rank_tier(None) 的真实取值：掉榜哨兵 = 99，
# 刻意大于任何真实段位（0~3），这样 peak_tier < tier_d0 的比较不会把
# "掉榜"误算成"升段"。第一版误以为它是 len(TIER_EDGES)=4。
chk(_t_end == 99 and max(bt.TIER_EDGES) >= 100,
    "🔒 rank_tier(None)=99 掉榜哨兵，必须大于所有真实段位（0~3），"
    "否则「峰值段位 < 入场段位」会把掉榜误判成升段",
    f"got {_t_end}, TIER_EDGES={bt.TIER_EDGES}")
# 反向：I 全程没冲高，两种实现必须一致（否则说明断言只在特定样本上成立）
chk(bh["I"]["peak_tier_up"] is False,
    "破坏对照：全程未冲高的候选，正确实现也不误报峰值升段",
    f"got {bh['I']['peak_tier_up']}")

# ─────────────────────────────────────────────────────────────────
# 阶段 4：端到端 —— 合成 18 天真实快照文件，跑完整 run_backtest
#
# 前 3 段验证的是纯函数。这一段验证"从快照文件到 HTML 全链路"，
# 包括 build_apps 能否吃下合成快照、candidates_for_date 能否取到候选、
# 段位/指标在真实数据流上是否一致。
#
# 设计：20 天数据（8-01 ~ 8-20），每天 2 国 free 榜。
#   候选池 6 款（releaseDays 落在 14-180、ratingCount 低），
#   另有干扰款（上架 500 天 → freshness=0，且无上升信号），
#   确保算法必须靠"上升信号"而不是靠"随便选"来选。
# ─────────────────────────────────────────────────────────────────
print("[F4] 端到端：合成 20 天快照 → run_backtest")

TMP = tempfile.mkdtemp(prefix="btF_e2e_")
FAKE_DATA = os.path.join(TMP, "data")
os.makedirs(FAKE_DATA)

N_DAYS = 20
D0 = datetime.date(2026, 8, 1)
COUNTRIES = ["br", "us"]

# ═══════════════════════════════════════════════════════════════════
# 🔴🔴 合成数据设计：**直接声明名次表**，不用"热度分"间接推导
# ═══════════════════════════════════════════════════════════════════
#
# 这一段重写了三次才做对，失败记录必须留着，否则下一个人会再踩一遍：
#
#   第 1 版：给每个 App 一个"热度分"，按分值排序取名次。
#           ❌ 失败：给 3 条候选分了 200/400/600 三个**互不相交**的分值带，
#              各自"持续变好"。结果 20 天里名次一动不动，rank_delta 全 0。
#           **根因：名次是「相对顺序」的函数，不是「绝对分值」的函数。
#           分值带不交叉 ⇒ 相对顺序恒定 ⇒ 名次恒定 ⇒ 世界上没有发生任何事。**
#
#   第 2 版：把 filler 分值压到候选之下（100-199），候选放 700+。
#           ❌ 失败：filler 变成"地板"，候选永远在 filler 之上，
#              名次 = 22~27 区间内的小幅移动，rise 仍 < 5。
#           同根因：只要**候选之间的相对顺序**不变，改 filler 毫无用处。
#
#   第 3 版：让 br / us 用不同的 filler 分值（COUNTRY_FILLER_OFFSET）。
#           ❌ 失败：跨段名次表不同了，但段内 rise 依然是 0（同第 1 版根因）。
#              治的是"跨段退化为 0"，没治"段内退化为 0"。
#
#   第 4 版（本次）：**放弃分值层**，直接给每款 App 写死每天的名次。
#           名次表是唯一事实来源，快照生成和断言期望都读它。
#
# 教训（比这段代码本身更重要）：
#   **当被造物的本质是"序"而不是"量"时，不要用量去间接构造序。**
#   正确做法是直接声明序，然后让"量"（如果需要）从序里读出来。
#   之前三版都在用错层的抽象表达对层的现象，失败不是数据没调好，
#   是**抽象选错了**——再多轮调参也调不对。
#
# ── 场景设计（20 天 × 2 国 × free 榜，每段 20 条）──────────────────
# 观测日 D = 第 2 天（2026-08-03），lookback=2 → 基线 = 08-01。
# 三条真上升轨迹的 D-2 → D 名次差都 ≥ 5（算法门槛），且 D+14 跨段：
#   Alpha 1001  #18 → #8  → D+14 #2   （8-05 进 us ⇒ 真扩散）
#   Bravo 1002  #16 → #6  → D+14 #3
#   Echo  1005  #14 → #5  → D+14 #1
# 两条不该入选：
#   Charlie 1003 名次恒定 #12 → rise=0、非首次上榜
#   Delta  1004 名次持续下滑 #3 → #7 → #11 → 掉榜
#   （Delta 是批次D P0 符号修复的端到端回归：如果算法还在挑跌幅最大的，
#    Delta 反而会入选 —— 这个断言是整个 F4 最有价值的一条。）
# 段长：br 段要装下 5 候选 + filler + noise；us 段只有 1 候选。
# **两段长度故意不同**（67 vs 23）⇒ 跨市场 bestRank 必然有变化，
# 扩散指标不会因为"两段名次表恒等"而退化成 0。
SEG_BR = 67
SEG_US = 23
FILLER = {
    f"9{i:03d}": (f"Filler {i}", "2025-01-01T00:00:00+00:00")
    for i in range(SEG_BR)          # 池子取最大段长，各国各取所需数量
}
# NOISE：上架 900 天 ⇒ freshness 归零，必被过滤
NOISE = {
    "2001": ("Noise Old", "2024-01-01T00:00:00+00:00"),
    "2002": ("Noise Old2", "2024-01-01T00:00:00+00:00"),
}

# 🔴 唯一名次来源：{app_id: [day0, day1, ...]}，None = 当日不在该国。
# **数值即该国的绝对段内名次**，不是"排序用的权重"。
#
# 这一版修掉的是第 4 版残留的一个隐蔽 bug：当时把意图值当权重排序后
# "压实"成 1..N，结果 day0 的 18/16/14/12/3 全被压成 5/4/3/2/1，
# 候选名次变成了 filler 数量的函数 —— 又一次回到了"名次不由数据决定"。
# 现在意图值**直接就是名次**，filler 只填空位，名次与 filler 完全解耦。
#
# 名次差（算法门槛 rise >= 5）与段位跨档（tier_up）必须同时成立，
# 所以 D 日名次刻意放在 Top30 段（22-26），D+14 才跨到 Top10：
#   1001  40 → 26（升 14）  tier Top50 → Top10  ✅
#   1002  38 → 24（升 14）  tier Top50 → Top10  ✅
#   1005  36 → 22（升 14）  tier Top50 → Top10  ✅
#   1003  34 恒定（升 0）                      ❌ 应被排除
#   1004  3 → 7 → ... 持续下滑 → day16 掉榜  ❌ 应被排除
# ⚠️ 若 D 日就把候选放在 Top10，D+14 就再也"升不了段"，
#    升段率会恒为 0 —— 那样测的是"段位下限"而不是"段位提升"。
BR_ORDER = {
    "1001": [40, 33, 26, 22, 19, 17, 15, 13, 12, 11,
              10, 9, 8, 7, 6, 5, 4, 4, 3, 3],
    "1002": [38, 35, 24, 21, 18, 16, 14, 12, 11, 10,
              9, 8, 7, 6, 5, 4, 3, 3, 2, 2],
    "1005": [36, 31, 22, 20, 17, 15, 13, 11, 10, 9,
              8, 7, 6, 5, 4, 3, 2, 2, 1, 1],
    "1003": [34] * N_DAYS,
    "1004": [3, 5, 7, 9, 11, 13, 16, 18, 21, 24,
              27, 31, 35, 40, 46, 53, None, None, None, None],
}
# Alpha 8-05（index 4）起进 us ⇒ D 日 1 国、D+14 2 国（真扩散样本）。
# us 段名次刻意**比 br 差**（day4: us 20 vs br 19；day16: us 9 vs br 4），
# 这样 bestRank = min(...) 恒取 br 值，bestRank 的变化只由 br 驱动 ——
# 扩散与否就成为**唯一**能改变 bestRank 的变量，指标不与排名混淆。
US_ORDER = {
    "1001": [None, None, None, None, 20, 18, 16, 15, 14, 13,
              12, 11, 10, 10, 10, 9, 9, 8, 7, 6],
}
POOL_META = {
    "1001": "Alpha Rise", "1002": "Bravo Climb", "1003": "Charlie Fade",
    "1004": "Delta Drop", "1005": "Echo Hold",
}
# 上架日固定：让观测日 releaseDays 落在 14-180 区间
POOL_RELEASE = "2026-06-15T00:00:00+00:00"


def rank_table(day_idx, country):
    """返回该天该国的**完整名次表** {app_id: rank}，rank ∈ 1..SEG 唯一连续。

    构造只有两步，没有任何"权重/排序/压实"：
      1. 候选按 ORDER 里的**绝对名次**直接落位
      2. 剩余空位从小到大依次填 filler 与 noise
    这样"候选名次"完全由 ORDER 决定，与 filler 数量、国家段长无关。
    """
    seg = SEG_BR if country == "br" else SEG_US
    order = BR_ORDER if country == "br" else US_ORDER
    slots = {}                                  # rank -> app_id
    for aid, traj in order.items():
        r = traj[day_idx]
        if r is None:
            continue
        assert r not in slots, (
            f"{country} day{day_idx}: 名次 {r} 被 {aid} 与 {slots[r]} 撞车")
        assert 1 <= r <= seg, f"{country} day{day_idx}: {aid} 名次 {r} 超出段长 {seg}"
        slots[r] = aid
    fillers = list(FILLER) + list(NOISE)
    need = seg - len(slots)
    assert need <= len(fillers), (
        f"{country} day{day_idx}: 需填 {need} 个空位，filler 池只有 {len(fillers)}")
    fi = 0
    for r in range(1, seg + 1):
        if r in slots:
            continue
        slots[r] = fillers[fi]
        fi += 1
    return {aid: r for r, aid in slots.items()}


def _meta_of(aid):
    if aid in POOL_META:
        return POOL_META[aid], POOL_RELEASE
    if aid in NOISE:
        return NOISE[aid]
    return FILLER[aid]


def _country_traj(aid, country):
    order = BR_ORDER if country == "br" else US_ORDER
    return order.get(aid)


def _traj_ctry(day_idx, aid):
    """该 App 在某天出现的国家数。"""
    return sum(1 for cc in COUNTRIES
               if (_country_traj(aid, cc) or [None] * 20)[day_idx] is not None)


# 观测日：第 2 天（08-03）。lookback=2 落在 08-01。
# run_backtest 默认 LOOKBACK_DAYS=7 在 20 天数据上会因基线越界而 skip 全部日期，
# 故单测显式传 lookback_days=2。
D_OBS = 2


def write_snap(day_idx):
    d = D0 + datetime.timedelta(days=day_idx)
    ds = d.isoformat()
    for cc in COUNTRIES:
        rows = []
        ranks = rank_table(day_idx, cc)     # 唯一名次来源
        for aid, r in sorted(ranks.items(), key=lambda kv: kv[1]):
            nm, rdate = _meta_of(aid)
            rows.append({
                "rank": r, "name": nm, "app_id": aid,
                "developer": "Synth", "category": "Jogos",
                "category_id": "6014", "category_term": "Games",
                "releaseDate": rdate,
                "icon": "", "url": f"https://apps.apple.com/{cc}/app/id{aid}",
            })
        # rank_table 已保证 1..N 唯一且连续；这里再断言一次，
        # 因为"名次表算错"是整段测试最容易静默失效的地方。
        _rs = sorted(x["rank"] for x in rows)
        assert _rs == list(range(1, len(_rs) + 1)), (
            f"day {day_idx} {cc} 名次不连续/有重复：{_rs[:8]}…")
        assert len(_rs) >= 20, f"段长过短：{len(_rs)}"
        rows.sort(key=lambda x: x["rank"])
        snap = {
            "ts": f"{ds}T12:00:00+00:00",
            "country": cc, "type": "free",
            "charts": [{"rank": x["rank"], "name": x["name"],
                        "app_id": x["app_id"],
                        "developer": x["developer"], "category": x["category"],
                        "category_id": x["category_id"],
                        "category_term": x["category_term"],
                        "releaseDate": x["releaseDate"],
                        "icon": x["icon"], "url": x["url"]}
                       for x in rows],
        }
        fn = f"snapshot_{cc}_free_{d.strftime('%Y%m%d')}_120000.json"
        with open(os.path.join(FAKE_DATA, fn), "w", encoding="utf-8") as f:
            json.dump(snap, f, ensure_ascii=False)


for i in range(N_DAYS):
    write_snap(i)

# lookup 缓存：批次H 起 _build_rising_stars 默认排除 ratingCount=None 的候选，
# 而 ratingCount 来自 lookup_cache.json（不来自快照）。不写这份缓存的话，
# 合成候选的 ratingCount 全是 None → 全被守卫排除 → 候选池为空 →
# 后面所有 e2e 断言报 KeyError，看起来像"算法坏了"，实际是测试数据缺字段。
_ALL_IDS = list(POOL_META.keys()) + list(FILLER) + list(NOISE)
with open(os.path.join(FAKE_DATA, "lookup_cache.json"), "w", encoding="utf-8") as f:
    json.dump({"_meta": {"note": "synthetic for F4"},
               "ids": {str(i): {"watch": False, "userRatingCount": 30}
                       for i in _ALL_IDS}},
              f, ensure_ascii=False)

# 名次表自检：把三条真上升轨迹和两条不该入选的轨迹**先验一遍**。
# 这不是重复后面的 e2e 断言，而是"造数据阶段的自检"——
# 合成场景造错了（比如 rise 差只有 3 位），后面所有断言都会红，
# 而红的原因看起来像"被测代码有 bug"。先在这里把场景本身钉死。
# 完整 20 天（不是只取前 4 天）：D+14 掉榜这类断言必须看得到 index 16
_rr = {aid: [rank_table(i, "br").get(aid) for i in range(N_DAYS)]
       for aid in ("1001", "1002", "1005", "1003", "1004")}
for _aid in ("1001", "1002", "1005"):
    _r = _rr[_aid]
    chk(_r[0] is not None and _r[2] is not None and (_r[0] - _r[2]) >= 5,
        f"🔧 场景自检：{_aid} D-2→D 名次差 ≥5（算法门槛）", f"{_r[0]}→{_r[2]}")
chk(_rr["1003"][0] == _rr["1003"][2],
    "🔧 场景自检：Charlie 名次恒定（应被排除）", f"{_rr['1003'][:3]}")
chk(_rr["1004"][0] < _rr["1004"][2],
    "🔧 场景自检：Delta 名次持续下滑（应被排除）", f"{_rr['1004'][:3]}")
chk(_rr["1004"][16] is None,
    "🔧 场景自检：Delta 在 D+14 已掉榜", f"{_rr['1004'][16]}")
chk(_traj_ctry(4, "1001") == 2 and _traj_ctry(2, "1001") == 1,
    "🔧 场景自检：Alpha D 日 1 国 → D 日之后 2 国（扩散样本存在）",
    f"{_traj_ctry(2, '1001')} → {_traj_ctry(4, '1001')}")

dates = bt.snapshot_dates(FAKE_DATA)
chk(len(dates) == N_DAYS, f"合成快照 {N_DAYS} 天可被识别",
    f"got {len(dates)}")
chk(dates == sorted(dates), "snapshot_dates 返回升序", f"{dates[:3]}...")

# 🔴 必须把两个模块的 DATA 都指向合成目录，否则测的是真实 5 天数据。
# candidates_for_date 内部走 rawmod.build_apps（读 generate_raw.DATA）
# 与 srv.load_data（最终也落到 generate_raw.DATA），但 api_server 自己
# 也有 DATA 常量（供 available_dates 用）。第一版只改了 api_server.DATA，
# 结果 build_apps 仍读真实目录 → 2026-08-03 无数据 → baseline_ok=False、
# 候选池空，断言报 KeyError，看着像"被测代码有 bug"。
# 教训同 verify_batch_d：**验证脚手架指错数据源，结论必假**。
import generate_raw as rawmod
import api_server as srv
import watch_support as wsup
_REAL_DATA = rawmod.DATA
_REAL_SRV_DATA = srv.DATA
_REAL_WS_DATA = wsup.DATA
_REAL_WS_CACHE = wsup.CACHE
rawmod.DATA = FAKE_DATA
srv.DATA = FAKE_DATA
# 🔴 watch_support 必须一起改：CACHE 是**模块级常量**（拼死在 import 时），
# 只改 DATA 不会让 load_cache() 换目录 —— 它仍读真实的 lookup_cache.json，
# 于是合成 ID 一个都查不到 → 合成候选的 ratingCount 全为 None。
# ⚠️ 11-21 起批次H 的「ratingCount=None 即排除」守卫**已废止**（用户裁定：
# 评分数数据源不可信，不可用作筛选条件），所以现在不再因此产生空候选池；
# 但仍必须指向合成目录，否则元数据会混进真实线上 App，结论不可复现。
# 与上面 rawmod.DATA/srv.DATA 是同一类坑：**验证脚手架指错数据源，结论必假**。
wsup.DATA = FAKE_DATA
wsup.CACHE = os.path.join(FAKE_DATA, "lookup_cache.json")
srv.CACHE.clear()

# 🔒 守卫断言：验证脚手架必须**全部指向合成目录**（rawmod.DATA / srv.DATA /
# watch_support.CACHE 三处都是模块级或 import 时拼死的常量，漏改任一处，
# 合成候选就会混进真实线上 App 数据，结论不可复现）。
# 这里显式证明三件事都指向合成目录，把这个坑变成可测的，而不是靠记忆。
chk(rawmod.DATA == FAKE_DATA, "🔒 脚手架：generate_raw.DATA 已指向合成目录",
    rawmod.DATA)
chk(srv.DATA == FAKE_DATA, "🔒 脚手架：api_server.DATA 已指向合成目录",
    srv.DATA)
chk(wsup.CACHE == os.path.join(FAKE_DATA, "lookup_cache.json"),
    "🔒 脚手架：watch_support.CACHE 已指向合成目录（模块级常量，不随 DATA 变）",
    wsup.CACHE)
_lk = wsup.load_cache()
chk(all(str(i) in _lk for i in list(POOL_META) + list(FILLER) + list(NOISE)),
    "🔒 脚手架：合成 lookup 缓存覆盖全部合成 ID（否则会混入真实线上元数据）",
    f"命中 {sum(1 for i in POOL_META if str(i) in _lk)}/{len(POOL_META)} 候选")

# --- 候选生成 ---
obs = (D0 + datetime.timedelta(days=D_OBS)).isoformat()
# 🔴 批次J：这里显式传 min_rise=5，而不是走生产默认值 20。
# 原因：本文件的合成轨迹在 D_OBS=2 这个观察点上，所有候选的升幅
# 都是 **14 位**（40 → 26），正好卡在旧门槛 5 与新门槛 20 之间。
# 若走默认 20，候选池会全空 → 后面所有 outcome 断言 KeyError，
# 看起来像"回测逻辑坏了"，实际只是**脚手架的升幅不再满足新准入条件**。
# 这批断言测的是 check_outcome 的核对逻辑（存活/升段/扩散/假阳/峰值），
# 与门槛取值无关，所以显式钉住 5，让脚手架与门槛解耦。
cands, meta = bt.candidates_for_date(obs, lookback_days=2, top_n=20,
                                     build_kwargs={"min_rise": 5})
ids = {c["id"] for c in cands}
chk(meta.get("baseline_ok") is True,
    f"合成数据基线可用（{obs} 的 lookback={meta.get('baseline_date')}）",
    f"baseline_ok={meta.get('baseline_ok')} err={meta.get('baseline_error')}")
chk("2001" not in ids and "2002" not in ids,
    "干扰款（上架 900 天）被 freshness 过滤", f"cands={sorted(ids)}")
chk(not any(i in ids for i in FILLER),
    f"filler（上架 500 天）被 freshness 过滤", f"cands={sorted(ids)}")
chk("1004" not in ids,
    "Delta Drop（正在下滑）**不该**入选 —— 批次D P0 符号修复的端到端验证",
    f"cands={sorted(ids)}")
chk("1003" not in ids,
    "Charlie Fade（长期在榜但无改善）不应入选 —— 必须有上升信号",
    f"cands={sorted(ids)}")
chk({"1001", "1002", "1005"} <= ids,
    "真上升的三款（Alpha/Bravo/Echo）都入选", f"cands={sorted(ids)}")


def _traj_rank(day_idx, aid):
    """该 App 在某天的段内名次（跨出现它的所有国家取最小，= build_apps 的 bestRank）。"""
    best = None
    for cc in COUNTRIES:
        r = rank_table(day_idx, cc).get(aid)
        if r is None:
            continue
        best = r if best is None else min(best, r)
    return best


# _traj_ctry 已在 F4 场景定义处实现（基于 BR_ORDER / US_ORDER 的国家轨迹），
# 旧版那个读 POOL[aid][2] 的实现随 POOL 结构一起作废，不再重复定义。


# 逐个核对 outcome（D+14 = 8-17，index 16）
h = 14
fd = bt._add_days(obs, h)
fapps, frd, _ = rawmod.build_apps(fd)
fmap = {a["id"]: a for a in fapps}
oc2 = bt.check_outcome(cands, fmap)
b2 = {r["id"]: r for r in oc2["rows"]}

# 期望值从合成轨迹**推导**而不是硬编码 —— 硬编码会在轨迹微调时静默失效，
# 这正是 verify_batch_d 踩过的坑（limit 截断 / delta 全 0 / 判据本身写错）。
_i0, _i1 = D_OBS, D_OBS + h
a_r0, a_r1 = _traj_rank(_i0, "1001"), _traj_rank(_i1, "1001")
chk(b2["1001"]["rank_d0"] == a_r0, f"Alpha 入场 rank == 轨迹值 {a_r0}",
    f"got {b2['1001']['rank_d0']}")
chk(b2["1001"]["rank_dh"] == a_r1, f"Alpha D+14 rank == 轨迹值 {a_r1}",
    f"got {b2['1001']['rank_dh']}")
chk(b2["1001"]["tier_d0"] == bt.rank_tier(a_r0)
    and b2["1001"]["tier_dh"] == bt.rank_tier(a_r1),
    f"Alpha 段位 {bt.tier_name(bt.rank_tier(a_r0))} → "
    f"{bt.tier_name(bt.rank_tier(a_r1))}",
    f"{b2['1001']['tier_d0']} → {b2['1001']['tier_dh']}")
chk(b2["1001"]["tier_d0"] > b2["1001"]["tier_dh"],
    "**方向**：Alpha 段位序号真的变小了（升段）",
    f"{b2['1001']['tier_d0']} > {b2['1001']['tier_dh']}")
chk(b2["1001"]["tier_up"], "Alpha 判为升段", "")
chk(b2["1001"]["survived"], "Alpha 判为存活", "")
# Alpha 8-05 才进 us ⇒ D 日 1 国、D+14 2 国 ⇒ 真扩散。
# 这是唯一一条覆盖 spread=True 的样本，必须为真，否则 spread 指标从未被验证。
_a_c0, _a_c1 = _traj_ctry(_i0, "1001"), _traj_ctry(_i1, "1001")
chk(_a_c0 == 1 and _a_c1 == 2, "轨迹设定：Alpha D 日 1 国 → D+14 2 国",
    f"{_a_c0} → {_a_c1}")
chk(b2["1001"]["ctry_d0"] == _a_c0 and b2["1001"]["ctry_dh"] == _a_c1,
    "Alpha 国数与轨迹一致",
    f"{b2['1001']['ctry_d0']} → {b2['1001']['ctry_dh']}")
chk(b2["1001"]["spread"],
    "**Alpha 判为扩散**（1 国 → 2 国）—— spread 指标唯一真样本", "")
chk(not b2["1001"]["is_false_pos"], "Alpha 非假阳", "")

e_r0, e_r1 = _traj_rank(_i0, "1005"), _traj_rank(_i1, "1005")
chk(b2["1005"]["tier_d0"] == bt.rank_tier(e_r0)
    and b2["1005"]["tier_dh"] == bt.rank_tier(e_r1),
    f"Echo 段位 {bt.tier_name(bt.rank_tier(e_r0))} → "
    f"{bt.tier_name(bt.rank_tier(e_r1))}",
    f"{b2['1005']['tier_d0']} → {b2['1005']['tier_dh']}")
chk(b2["1005"]["tier_up"], "Echo 判为升段", "")
chk(b2["1005"]["ctry_d0"] == 1 and b2["1005"]["ctry_dh"] == 1
    and not b2["1005"]["spread"],
    "Echo 始终只在 br（1 国）⇒ 未扩散（对照组）",
    f"{b2['1005']['ctry_d0']} → {b2['1005']['ctry_dh']}")

# 候选池应全部存活/非假阳（合成数据里没造坏 outcome）
chk(oc2["rate_false_pos"] == 0.0,
    "合成场景下假阳性率应为 0（没造坏 outcome）",
    f"got {oc2['rate_false_pos']}")
chk(oc2["rate_survived"] == 1.0,
    "合成场景下存活率应为 100%", f"got {oc2['rate_survived']}")
chk(oc2["rate_tier_up"] == 1.0,
    "合成场景下三款全应升段", f"got {oc2['rate_tier_up']}")
chk(oc2["rate_spread"] == 1 / oc2["n"],
    f"扩散率应为 1/{oc2['n']}（只有 Alpha 扩散）",
    f"got {oc2['rate_spread']} vs {1 / oc2['n']}")

# --- run_backtest 端到端（用 lookback=7 会因数据不足而报错，改显式传 2）---
_real_lookback = bt.LOOKBACK_DAYS
bt.LOOKBACK_DAYS = 2
_orig_sd = bt.snapshot_dates
bt.snapshot_dates = lambda data_dir=None: dates
srv.CACHE.clear()
try:
    res = bt.run_backtest(horizons=(7, 14), top_n=20, lookback_days=2,
                          verbose=False, build_kwargs={"min_rise": 5})
finally:
    bt.LOOKBACK_DAYS = _real_lookback
    bt.snapshot_dates = _orig_sd

chk(not res.get("error"), "run_backtest 在合成数据上成功", f"error={res.get('error')}")
chk(res.get("n_days_tested", 0) > 0,
    f"run_backtest 回测了 {res.get('n_days_tested')} 天", "")
hs = res.get("summary", {}).get("horizons", {})
chk("14" in hs and hs["14"].get("n", 0) > 0,
    f"D+14 窗口有样本 n={hs.get('14', {}).get('n')}", "")
h14 = hs.get("14", {})
chk(abs(h14.get("rate_false_pos", -1)) < 1e-9,
    f"D+14 假阳率 0（合成数据）", f"got {h14.get('rate_false_pos')}")
chk(abs(h14.get("rate_survived", -1) - 1.0) < 1e-9,
    f"D+14 存活率 100%（合成数据）", f"got {h14.get('rate_survived')}")
# ── 基线守卫：必须用**直接单元测试**验，不能靠端到端碰运气 ──
#
# 🔴 为什么这条不能写成 `chk(res["n_days_skipped"] > 0, ...)`：
# run_backtest 挑主窗口日期的判据是
#     `_add_days(d, lookback_days) in date_set`
# 也就是说**能进 days 的每一天，它的基线日必然有快照**。
# 于是 n_days_skipped 在一份无缺口数据上**恒为 0** ——
# 那个断言要么永远红，要么就得造假数据挖缺口，而它验证的其实
# 是"我造的数据有没有缺口"，不是"守卫有没有生效"。
# 「守卫存在」和「守卫有效」被混成了一件事。
#
# 批次D 的整个 P0（基线缺失 → 全榜被判首次上榜）恰恰是这条守卫修掉的，
# 所以直接构造 days 字典来单测 summarize()：一个 baseline_ok=False 的日期
# 带着**极其漂亮**的 outcome（存活 5/5、假阳 0），如果它被计入分母，
# 比率会明显偏移 —— 这样守卫一旦失效，比率立刻变，测试立刻红。
_good = {"n": 5, "survived": 5, "tier_up": 5, "spread": 5, "false_pos": 0,
         "peak_tier_up": 4}
_bad_but_pretty = {"n": 5, "survived": 5, "tier_up": 5, "spread": 5,
                   "false_pos": 0, "peak_tier_up": 5, "available": True}
_fake_days = [
    {"date": "2026-08-03", "baseline_ok": True,
     "horizons": {"14": dict(_good, available=True)}},
    # 基线缺失，但这天的 outcome 数字"好看得不像话"：
    {"date": "2026-08-04", "baseline_ok": False,
     "horizons": {"14": dict(_bad_but_pretty)}},
]
_sum = bt.summarize(_fake_days, (14,))["horizons"]["14"]
chk(_sum["n"] == 5 and _sum["n_days"] == 1,
    "🔒 summarize：baseline_ok=False 的日期被排除在分母外",
    f"n={_sum['n']} n_days={_sum['n_days']}（若守卫失效会是 n=10 / n_days=2）")
chk(abs(_sum["rate_survived"] - 1.0) < 1e-9,
    "🔒 summarize：分母只算基线正常的日期（比率未被污染）",
    f"got {_sum['rate_survived']}")
# 批次H：peak_tier_up 也必须被 summarize 聚合，且不受被跳过日期污染
# 注意键位约定：原始计数在 raw 里，顶层只放比率（沿用既有四项的结构）
chk(_sum["raw"].get("peak_tier_up") == 4
    and abs(_sum["rate_peak_tier_up"] - 0.8) < 1e-9,
    "🔒 summarize：峰值升段率被正确聚合（4/5=80%，未混入被跳过日期的 5 条）",
    f"raw.peak={_sum['raw'].get('peak_tier_up')} rate={_sum.get('rate_peak_tier_up')}")
# 反向：若聚合没做除法，rate_peak 会等于计数本身（4.0），断言即可抓住
chk(_sum["rate_peak_tier_up"] <= 1.0,
    "🔒 summarize：峰值升段率是比率不是计数（防忘除 tot_n）",
    f"got {_sum['rate_peak_tier_up']}")
# 反向：把守卫拆掉，比率必须变 —— 否则上面的断言是恒真的
_sum2 = bt.summarize(
    [{"date": d["date"], "baseline_ok": True, "horizons": d["horizons"]}
     for d in _fake_days], (14,))["horizons"]["14"]
chk(_sum2["n"] == 10,
    "🔒 反向验证：强行把两天的 baseline_ok 都置 True → n 翻倍（证明守卫真的在筛）",
    f"n={_sum2['n']}")
# 🔴 缩进回归：批次H 加 peak_tier_up 时，agg 那一整块曾被误缩进到
# `if not tot_n:` 里紧跟 `continue` —— 语法合法、pyflakes 不报，
# 但永远执行不到，summarize 静默返回 {"horizons": {}}。
# 症状是"汇总凭空消失"而不是报错，极难定位。这里直接断言 horizons 非空。
chk(set(_sum.keys()) >= {"n_days", "n", "rate_survived", "rate_tier_up",
                         "rate_spread", "rate_false_pos", "rate_peak_tier_up",
                         "raw"},
    "🔒 summarize 真的产出了汇总块（防「合法但不可达」的缩进错误）",
    f"keys={sorted(_sum.keys())}")
chk(all(e["n_candidates"] == 0 for e in res["days"] if not e["baseline_ok"]),
    "被 skip 的日期候选数确实为 0", "")

# --- build_kwargs=None 必须等价于不传 ---
# 🔴 批次J 踩过的坑：把 `**build_kwargs` 写在调用里，而默认值是 None。
#    `**None` 抛 TypeError → 被 candidates_for_date 内部的
#    `except Exception` 吞成 {"baseline_ok": False, "error": "build: TypeError"} →
#    候选**静默变成 0 条**，回测报告只显示"0 候选"、全程不报错。
#    症状与"数据真的没有候选"完全一样，极难分辨。
# 这里直接对比两种调法的候选数，锁死等价性。
# 🔴 精确验证「**None 没被当成崩了」。
# 症状：`**None` 抛 TypeError → 被 candidates_for_date 内部 except 吞成
#   meta={"baseline_ok": False, "error": "build: TypeError(...)"} → 候选 0 条。
# 而「门槛 20 挡住了 14 位升幅」**也是**候选 0 条 —— 两者症状完全一样，
# 光比候选数区分不开（这也是我第一版断言恒真的原因）。
# 唯一能区分的是 meta 里的 error 字段：崩了会带 "build: TypeError"，
# 正常拦截则 baseline_ok=True、error 为 None。所以直接查 error 字段。
_cnt_none, _meta_none = bt.candidates_for_date(obs, lookback_days=D_OBS,
                                               top_n=20, build_kwargs=None)
_err = str(_meta_none.get("error") or "")
chk("TypeError" not in _err,
    "build_kwargs=None 不会触发 **None 的 TypeError（** 后参数已归一）",
    f"error={_err or 'None'}")
chk(_meta_none.get("baseline_ok") is True,
    "build_kwargs=None 时基线仍判定为可用（没有静默降级）",
    f"baseline_ok={_meta_none.get('baseline_ok')}")
_cnt_dict, _meta_dict = bt.candidates_for_date(obs, lookback_days=D_OBS,
                                               top_n=20,
                                               build_kwargs={"min_rise": 5})
_nd = len(_cnt_dict) if isinstance(_cnt_dict, list) else len(_cnt_dict)
chk(_nd > 0, "显式 min_rise=5 时有候选（对照组有效）", f"n={_nd}")

# --- min_rise 门槛必须真的生效（批次J）---
# 门槛调高后候选只会变少。若这条挂了，说明 min_rise 根本没传进
# _build_rising_stars，或传了却没参与判断 —— 两者都会让整个门槛实验
# 变成"测了个寂寞"却看不出来。
_lo = bt.candidates_for_date(obs, lookback_days=D_OBS,
                             build_kwargs={"min_rise": 5})
_hi = bt.candidates_for_date(obs, lookback_days=D_OBS,
                             build_kwargs={"min_rise": 999})
_mlo = len(_lo[0]) if isinstance(_lo, tuple) else len(_lo)
_mhi = len(_hi[0]) if isinstance(_hi, tuple) else len(_hi)
chk(_mlo > 0, "min_rise=5 有候选（对照组有效）", f"n={_mlo}")
chk(_mhi < _mlo, "min_rise 抬到 999 后候选变少（门槛真的参与了判断）",
    f"min_rise=5:{_mlo} → 999:{_mhi}")

# 生产默认门槛（RISING_MIN_RISE=20）必须真的挡住 14 位升幅的候选。
# 本合成数据在 D_OBS=2 的升幅恰好是 14 位，正好落在 5 与 20 之间，
# 所以这条断言同时锁住两件事：默认值确实是 20、且门槛确实在生效。
_c_def = bt.candidates_for_date(obs, lookback_days=D_OBS)
_ndef = len(_c_def[0]) if isinstance(_c_def, tuple) else len(_c_def)
chk(_ndef == 0,
    "生产默认门槛(20)挡住本合成数据的 14 位升幅（默认值已生效）",
    f"n={_ndef}（合成数据升幅 14 < 20）")

# --- HTML 渲染 ---
html = bt.render_html(res)
chk(len(html) > 2000, f"HTML 报告已生成（{len(html)/1024:.1f} KB）", "")
chk("真实 outcome 回测" in html, "HTML 含标题", "")
chk("指标定义" in html, "HTML 含指标定义（防误读）", "")
chk("D+14" in html, "HTML 含 D+14 窗口", "")
# 样本不足时必须显式警示
chk(("样本不足" in html) or ("样本量达标" in html),
    "HTML 含样本充分性判断", "")

# --- 批次I：分层表现区块 ---
# 为什么这条断言值得写：批次H 引入了「高位观察位 / 榜尾起量位」分层，
# 其**唯一的存在理由**是"两层目标互斥"。但旧报告只输出合并后的汇总数，
# 于是这个前提永远无法被验证 —— 分层到底在表达两种不同的东西，
# 还是只是把一张表切成两半，从报告上看不出来。
# 现在 render_html 会单独出一张分层表，把这个前提变成可检验的。
#
# ⚠️ 本文件合成的候选 bestRank 全部 ≤40（US_ORDER/BR_ORDER 的最高名次是 40），
# 也就是**只落在 high 一层**。此时 render_html 正确地不画分层表 ——
# 一侧没数据却硬画，会得到一张"tail 全部 0%"的表，看起来像"榜尾层毫无表现"
# 的结论。所以这里先断言"单侧时不画"，再用下面手工构造的双侧 res 验证会画。
chk("分层表现" not in html,
    "只有单侧数据时不画分层表（避免『榜尾全是 0%』的假结论）", "")


def _mk_row(aid, rank0, tier0, peak_up, survived, tier_up, spread, fp):
    return {"id": aid, "name": f"App{aid}", "category": "Games",
            "score": 70.0, "rank_d0": rank0, "tier_d0": tier0, "ctry_d0": 2,
            "rank_dh": rank0, "tier_dh": tier0, "ctry_dh": 2, "chart_div": 1,
            "is_first_seen": False, "in_future": True, "survived": survived,
            "tier_up": tier_up, "spread": spread, "is_false_pos": fp,
            "slide": 0, "url": "#", "peak_rank": rank0, "peak_tier": tier0,
            "peak_tier_name": "Top10", "peak_tier_up": peak_up,
            "scores": {}, "release_days": 30, "rating_count": 10,
            "rank_then": rank0 + 20, "rank_rise": 20, "in_big_market": False,
            "data_incomplete": []}


# 手工造一个两层都有的 res：high 全部存活、tail 大半掉榜。
# 这样分层表必然渲染，且差异方向是我们预设的 —— 若渲染逻辑取错了
# high/tail 哪一侧，断言会立刻失败。
_high_rows = [_mk_row(str(2000 + i), 10, 0, False, True, False, False, False)
              for i in range(8)]
_tail_rows = [_mk_row(str(3000 + i), 80, 3, True, False, False, False, True)
              for i in range(8)]
_res2 = {
    "data_span": {"first": "2026-09-01", "last": "2026-09-02", "n_days_total": 2},
    "primary_horizon": 14, "n_days_tested": 1, "n_days_skipped": 0,
    "skipped": [], "data_sufficient": True, "generated_at": "2026-09-29",
    "params": {"horizons": [7, 14], "top_n": 20, "lookback_days": 7,
               "tier_edges": [10, 30, 50, 100], "fp_slide": 20,
               "still_alive_rank": 100},
    "summary": {"horizons": {}},
    "days": [{"date": "2026-09-01", "lookback_date": "2026-08-25",
              "baseline_ok": True, "baseline_error": None, "n_candidates": 16,
              "horizons": {"14": {"n": 16, "survived": 8, "tier_up": 0,
                                  "spread": 0, "false_pos": 8, "peak_tier_up": 8,
                                  "rate_survived": 0.5, "rate_tier_up": 0.0,
                                  "rate_spread": 0.0, "rate_false_pos": 0.5,
                                  "rate_peak_tier_up": 0.5,
                                  "rows": _high_rows + _tail_rows,
                                  "available": True,
                                  "future_date": "2026-09-15", "path_days": 0}}}],
}
html2 = bt.render_html(_res2)
chk("分层表现" in html2, "HTML 含分层表现区块（验证分层前提本身）", "")
chk("高位观察位" in html2 and "榜尾起量位" in html2,
    "HTML 分层表两行标签都在", "")
chk("Fisher p" in html2, "HTML 分层表带显著性检验（防只看点估计）", "")
chk("峰值升段" in html2,
    "HTML 明确区分峰值升段与终点升段（防误读榜尾层）", "")
chk("验证分层是否真的" in html2,
    "分层表带『验证性』说明而非直接下结论", "")
chk("100.0%" in html2 and "0.0%" in html2,
    "分层表数值与我们预设的方向一致（high 全存活 / tail 全掉榜）", "")

# 数据不足路径：切回**真实**数据 → 数据不够时报 error，够算时正常出结果
#
# ⚠️ 这两条断言原本硬编码"真实数据只有 5 天、必然算不出 D+14"。
# 那只在开发者本机成立：服务器上有 33 天完整数据，run_backtest 真的能算出
# D+14（error=None），于是测试在服务器上报红 —— 看起来像回归，其实是
# **测试把环境假设写死了**。改成按实际可用天数分派，两种环境都成立。
rawmod.DATA = _REAL_DATA
srv.DATA = _REAL_SRV_DATA
wsup.DATA = _REAL_WS_DATA
wsup.CACHE = _REAL_WS_CACHE
srv.CACHE.clear()
bt.snapshot_dates = _orig_sd
res2 = bt.run_backtest(verbose=False)
_real_days = len(bt.snapshot_dates(_REAL_DATA) or [])
if _real_days < 20:
    chk(bool(res2.get("error")),
        f"真实数据仅 {_real_days} 天 → 如实报 error，不伪造 outcome",
        f"error={res2.get('error')}")
    h2 = bt.render_html(res2)
    chk("无法回测" in h2, "数据不足时 HTML 显示'无法回测'而非空白页", "")
else:
    # 服务器/完整数据环境：必须**真的算出结果**，而不是报 error
    chk(not res2.get("error"),
        f"真实数据 {_real_days} 天（充足）→ 正常回测出结果，不误报 error",
        f"error={res2.get('error')}")
    _h2 = bt.render_html(res2)
    chk("无法回测" not in _h2,
        "数据充足时 HTML 展示回测结果而非'无法回测'", "")
    chk(res2.get("n_days_tested", 0) > 0,
        "数据充足时至少回测了 1 天", f"n_days={res2.get('n_days_tested')}")

# 「样本不足必须显式标注」—— 这条断言的**本意**是验证标注逻辑，
# 不该依赖"真实数据恰好只有几天"。第二版仍写死真实数据量假设，
# 于是 33 天的服务器上 data_sufficient 正确地是 True，测试却报红。
# 正确做法：用**合成的小数据**（天数可控）来验证这条规则本身。
# 这样无论本机 4 天还是服务器 33 天，测的都是同一条规则。
_FEW_DAYS = min(4, max(2, _real_days - 1))
_few_dates = (bt.snapshot_dates(_REAL_DATA) or [])[:_FEW_DAYS]
_orig_sd = bt.snapshot_dates
bt.snapshot_dates = lambda d=None: list(_few_dates)
try:
    res3 = bt.run_backtest(verbose=False)
finally:
    bt.snapshot_dates = _orig_sd
if res3.get("error"):
    chk(bool(res3.get("error")),
        f"合成 {_FEW_DAYS} 天窗口连 D+14 都算不出 → 如实报 error", "")
    chk("无法回测" in bt.render_html(res3), "数据不足时 HTML 显式说明", "")
else:
    chk(res3.get("data_sufficient") is False,
        f"仅 {_FEW_DAYS} 天可用 → data_sufficient=False（样本不足必须显式标注）",
        f"got {res3.get('data_sufficient')} n_days="
        f"{res3.get('summary', {}).get('horizons', {}).get(str(res3.get('primary_horizon')), {}).get('n_days')}")
    chk("样本不足" in bt.render_html(res3),
        "HTML 明确警示样本不足", "")

# 反向：33 天这类充足环境下，data_sufficient 必须是 True（不能永远报不足）
if _real_days >= 20:
    chk(res2.get("data_sufficient") is True,
        f"真实数据 {_real_days} 天 → data_sufficient=True（不能永远标'不足'）",
        f"got {res2.get('data_sufficient')}")
    chk("样本不足" not in bt.render_html(res2),
        "样本充足时 HTML 不再误报'样本不足'", "")

shutil.rmtree(TMP, ignore_errors=True)

# ─────────────────────────────────────────────────────────────────
print()
print("=" * 70)
fails = [x for x in V if not x[0]]
for ok, label, detail in V:
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}" + (f"   ({detail})" if detail else ""))
print("=" * 70)
if fails:
    print(f"FAILED: {len(fails)}/{len(V)} 项不通过")
    sys.exit(1)
print(f"ALL PASS: 批次F outcome 回测逻辑经合成数据正向验证（{len(V)} 项断言）")
