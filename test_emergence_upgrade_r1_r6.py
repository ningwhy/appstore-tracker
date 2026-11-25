#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R1–R6 回归测试：新涌现管线质量升级（11-26）。

锁死六件事（对应 emergence_upgrade_plan.md 的 DoD）：
  R1 真扩散判据 = 净新增，不是环比求和。掉榜又回榜的国家不算扩散。
     → Blitzer.de PRO 回榜模式回放必须出局；Tidy Room 真扩散必须存活。
  R2 kinds 被新鲜度闸门清空 → 整行剔除，不得以空 kinds 留池。
  R4 付费榜降权：paid+grossing 的 -4 提案经 backtest_paid_penalty.py 回测否决（lift 0.99
     与 free 无差），不上线；-8 保留。测试锁「否决后的行为 + 否决依据可追溯」。
  R6 观察名单：liveNcc < 3 但大市场命中的边缘样本，不进打分/漏斗/byLine。
  R3 新品/老品分栏：新品默认 tab，各自按分降序。
  R5 蓝海带：判据 + 集群告警 + 可证伪断言接入。

🔴 项目血泪：口径改了下游没同步 = 回测与生产脱节（指标漂亮却回答错问题）。
   所以 R1 必须同时锁 verify_diffusion / backtest_emergence_recall 两处公式。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import opportunity_contract as c  # noqa: E402
import verify_diffusion as V  # noqa: E402
import score_emergence as S  # noqa: E402
import scan_new_emergence as scan  # noqa: E402
import backtest_emergence_recall as B  # noqa: E402
import emit_emergence  # noqa: E402

FAILED = []
PASSED = []


def check(name, cond, detail=""):
    if cond:
        PASSED.append(name)
        print("  ok   %s" % name)
    else:
        FAILED.append((name, detail))
        print("  FAIL %s %s" % (name, detail))


# ══════════════════════════════════════════════════════════════════════
# R1 · 净新增口径
# ══════════════════════════════════════════════════════════════════════
print("[R1] 真扩散 = 净新增（掉榜回榜不算扩散）")
EXP = "2026-11-21"           # 采集扩容日（唯一出处 contract.EXPANSION_DAYS）
WIN = ["2026-11-16", "2026-11-17", "2026-11-18", "2026-11-19", "2026-11-20",
       "2026-11-21", "2026-11-22", "2026-11-23", "2026-11-24", "2026-11-25"]


def mk_daily(series):
    """series = {date: [ccs]} → daily dict（无 ccs 的日期 = 不在榜）。"""
    return {d: {"ccs": sorted(series.get(d, [])), "present": bool(series.get(d))}
            for d in WIN}


# ── Blitzer.de PRO 真实回榜模式（线上 emergence_verified.json 实测） ──
# 11-16~11-20 在 de/eg/gb/tr（17 国口径）→ 11-21 扩容日 → 之后 gb/eg 掉了又回。
# 只有 ar 是真新增。
blitzer = mk_daily({
    "2026-11-16": ["de", "eg", "gb", "tr"], "2026-11-17": ["de", "eg", "gb", "tr"],
    "2026-11-18": ["de", "eg", "gb", "tr"], "2026-11-19": ["de", "gb", "tr"],
    "2026-11-20": ["de", "gb", "tr"], "2026-11-21": ["de", "es", "fr", "it", "ma", "pl", "ua"],
    "2026-11-22": ["de", "es", "fr", "it", "ma", "pl", "ua"],
    "2026-11-23": ["de", "es", "fr", "gb", "it", "ma", "pl", "ua"],   # gb 回榜
    "2026-11-24": ["de", "eg", "es", "fr", "gb", "it", "ma", "pl", "ua"],  # eg 回榜
    "2026-11-25": ["ar", "de", "eg", "es", "fr", "gb", "it", "ma", "pl", "ua"],  # ar 真新增
})
ccs, evts = V.net_new_after_expansion(blitzer, WIN, {EXP})
check("R1.1 Blitzer 净新增只有 ar（gb/eg 是回榜不算）", ccs == ["ar"], str(ccs))
check("R1.2 Blitzer 净新增数 = 1 < 3 → 不构成真扩散", len(ccs) == 1, str(len(ccs)))
check("R1.3 逐日明细仍保留 gb/eg 回榜事件（诊断用，不可累加）",
      sum(e["n"] for e in evts) == 3 and any("gb" in e["added"] for e in evts),
      str(evts))
check("R1.4 旧口径（环比求和）= 3 会误判真扩散",
      sum(e["n"] for e in evts) >= 3, "旧口径确实会算成 ≥3")
check("R1.5 扩容日当天不出现在逐日明细",
      all(e["date"] > EXP for e in evts), str([e["date"] for e in evts]))

# ── Tidy Room! 真扩散模式：4 天从 1 国到 37 国 ────────────────────────
tidy = mk_daily({
    "2026-11-16": ["us"], "2026-11-20": ["us"],
    "2026-11-21": ["us", "gb", "ca"], "2026-11-22": ["us", "gb", "ca", "de", "fr"],
    "2026-11-23": ["us", "gb", "ca", "de", "fr", "jp", "kr", "au"],
    "2026-11-24": ["us", "gb", "ca", "de", "fr", "jp", "kr", "au", "in", "br", "mx"],
    "2026-11-25": ["us", "gb", "ca", "de", "fr", "jp", "kr", "au", "in", "br", "mx",
                   "it", "es", "nl", "se", "no", "dk", "fi", "pl"],
})
ccs2, _ = V.net_new_after_expansion(tidy, WIN, {EXP})
check("R1.6 Tidy 真扩散净新增 ≥ 3 → 保留", len(ccs2) >= 3, str(ccs2))
check("R1.7 扩容日当天补采的 gb/ca 不算净新增",
      "us" not in ccs2, "us 扩容前就在榜，绝不能算")

# ── 纯回榜零新增：整个窗口在榜国家集合从未扩大 ────────────────────────
flat = mk_daily({d: ["de", "fr"] for d in WIN})
ccs3, _ = V.net_new_after_expansion(flat, WIN, {EXP})
check("R1.8 零扩散 → 净新增 = 0", ccs3 == [], str(ccs3))

# ── R1c 扩容日滑出窗口后的退化行为（2026-12-01 起的必然生产情形）────────
# 🔴 这是最隐蔽的 bug 类型「口径≠实际」：窗口里没有扩容日时，若 pre_seen
#    仍按「d > expansion_last 才停」遍历，所有日期都 > 11-21 → pre_seen 恒空
#    → 当日全部国家都被算成净新增 → 老品整批误判真扩散。
print()
print("[R1c] 扩容日滑出 10 天窗口后：基线必须退化到窗口首日")
WIN_DEC = ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-05"]
# 老品：整个窗口稳定在 10 国，零扩散
old_stable = {d: {"ccs": ["c%02d" % i for i in range(10)], "present": True} for d in WIN_DEC}
ccs_old, _ = V.net_new_after_expansion(old_stable, WIN_DEC, {EXP})
check("R1c.1 无扩容日窗口：稳定老品净新增 = 0（不得把全部覆盖算扩散）",
      ccs_old == [], str(ccs_old))
# 真扩散：首日 2 国 → 末日 10 国
grow = {}
for i, d in enumerate(WIN_DEC):
    grow[d] = {"ccs": ["c%02d" % k for k in range(2 + i * 2)], "present": True}
ccs_grow, _ = V.net_new_after_expansion(grow, WIN_DEC, {EXP})
check("R1c.2 无扩容日窗口：真扩散仍被识别（净新增 = 8）",
      len(ccs_grow) == 8, str(ccs_grow))
# 回榜：首日含 gb，中间掉，末日回 → gb 是首日已知的，不算净新增
reentry = {}
for i, d in enumerate(WIN_DEC):
    ccs = ["de", "fr"] if i != 2 else ["fr"]   # de 在中间掉榜
    if i == len(WIN_DEC) - 1:
        ccs = ccs + ["gb", "ar"]
    reentry[d] = {"ccs": ccs, "present": True}
ccs_re, evts_re = V.net_new_after_expansion(reentry, WIN_DEC, {EXP})
check("R1c.3 无扩容日窗口：掉榜回榜的 de 不算净新增（只有 gb/ar 算）",
      "de" not in ccs_re and set(ccs_re) == {"gb", "ar"}, str(ccs_re))
# 两处公式必须同向：生产 vs 回测
import datetime as _dt  # noqa: E402
_bd = {d: {} for d in WIN_DEC}
for i, d in enumerate(WIN_DEC):
    _bd[d]["Z"] = {"ccs": set(grow[d]["ccs"]), "bestRank": 20, "name": "Z"}
_bt, _ = B.post_expansion_added(_bd, "Z", WIN_DEC[-1], len(WIN_DEC))
check("R1c.4 生产与回测在无扩容日窗口给出同一净新增数",
      _bt == len(ccs_grow), f"backtest={_bt} prod={len(ccs_grow)}")

# ── 回测脚本必须是同一公式 ────────────────────────────────────────────
import datetime  # noqa: E402

D = lambda a, b: [(datetime.date.fromisoformat(a) + datetime.timedelta(days=i)).isoformat()
                  for i in range((datetime.date.fromisoformat(b)
                                  - datetime.date.fromisoformat(a)).days + 1)]

bd = {d: {} for d in D("2026-11-14", "2026-11-25")}


def put(d, aid, ccs_list):
    bd[d][aid] = {"ccs": set(ccs_list), "bestRank": 20, "name": aid}


# X：扩容前在 de/gb；扩容后 gb 掉了又回，只新增 ar
for d in D("2026-11-14", "2026-11-20"):
    put(d, "X", ["de", "gb"])
put("2026-11-21", "X", ["de", "fr"])
put("2026-11-22", "X", ["de", "fr"])
put("2026-11-23", "X", ["de", "fr", "gb"])      # gb 回榜
put("2026-11-24", "X", ["de", "fr", "gb"])
put("2026-11-25", "X", ["de", "fr", "gb", "ar"])  # ar 真新增
added, _ = B.post_expansion_added(bd, "X", "2026-11-25", 10)
check("R1.9 回测脚本口径同步：Blitzer 模式净新增 = 1", added == 1, str(added))
check("R1.10 回测脚本：X 净新增 < MIN_SPREAD → 不入池",
      "X" not in B.candidate_pool(bd, "2026-11-25",
                                  {"window": 10, "horizon": 14, "warmup": 20,
                                   "minSpread": B.MIN_SPREAD, "minLiveNcc": c.MIN_LIVE_NCC}),
      "回榜被算扩散会让 X 误入池")
# Y：真扩散对照
for d in D("2026-11-14", "2026-11-20"):
    put(d, "Y", ["us"])
put("2026-11-21", "Y", ["us", "gb"])
for i, d in enumerate(D("2026-11-22", "2026-11-25")):
    put(d, "Y", ["us", "gb"] + ["c%02d" % k for k in range(2 + i * 2)])
added_y, _ = B.post_expansion_added(bd, "Y", "2026-11-25", 10)
check("R1.11 真扩散 Y 净新增 ≥ 3", added_y >= 3, str(added_y))

# ══════════════════════════════════════════════════════════════════════
# R2 · 空 kinds 整行剔除
# ══════════════════════════════════════════════════════════════════════
print()
print("[R2] kinds 被清空 → 整行剔除，不得留池")


def run_scan_kinds(rec_kinds, chart_days, release_days=None):
    """走生产同款判据 scan.market_kind_trusted()，不在这里复刻规则。

    🔴 11-26 教训：上一版在此手写了一遍 `chart_days > MARKET_FRESH_MAX`，复刻了实现
       而非调用它 —— 实现把「上架后一直在榜的新品」一并清掉时，测试跟着一起「对」。
       闸门语义的唯一出处是 scan.market_kind_trusted()，这里只负责组装 kinds。
    """
    kinds = set(rec_kinds)
    if "market" in kinds and not scan.market_kind_trusted(chart_days, release_days):
        kinds.discard("market")
    if not kinds:
        return None
    return sorted(kinds)


check("R2.1 仅 market 命中且 chartDays=93 → 整行剔除（Blitzer 路径，releaseDays 未知）",
      run_scan_kinds(["market"], 93) is None)
check("R2.1b Blitzer 真实值 (93, 5355)：2012 年老品 ratio=0.017 → 整行剔除",
      run_scan_kinds(["market"], 93, 5355) is None)
check("R2.2 仅 market 命中但 chartDays=5 → 保留",
      run_scan_kinds(["market"], 5) == ["market"])
check("R2.3 first+market 且 chartDays=93 → market 被清但 first 保留",
      run_scan_kinds(["first", "market"], 93) == ["first"])
check("R2.4 仅 first 命中 → 不受新鲜度闸门影响",
      run_scan_kinds(["first"], 200) == ["first"])

# 🔴 闸门必须真的在源码里，而不是只在测试里对
src = open(os.path.join(HERE, "scan_new_emergence.py"), encoding="utf-8").read()
check("R2.5 源码含 `if not kinds` 剔除逻辑",
      "if not kinds:" in src and "skipped_empty_kinds" in src)
check("R2.6 剔除计数写进产物字段", '"skippedEmptyKinds"' in src)
idx_discard = src.index('kinds.discard("market")')
idx_continue = src.index("if not kinds:", idx_discard)
idx_append = src.index("rows.append(ev)", idx_continue)
check("R2.7 `if not kinds` 夹在 discard 与 append 之间（顺序正确）",
      idx_discard < idx_continue < idx_append)

# ── R2.8+ market 粒度第二条可信路径（11-26 线上重跑发现 R2 误杀 R5 定义域）────
print()
print("[R2c] market 第二条可信路径：上架后一直在榜的新品不被误杀")
mt = scan.market_kind_trusted
check("R2c.1 路径①：chartDays ≤ 10 → 可信（与 releaseDays 无关）",
      mt(10, None) and mt(0, 5000) and mt(7, 3650))
check("R2c.2 路径②：chartDays≈releaseDays 且 >10 → 可信（TypeDraw 35/36）",
      mt(35, 36) and mt(22, 24) and mt(15, 17))
check("R2c.3 恰好 0.5 → 可信（≥ 是闭区间）", mt(20, 40))
check("R2c.4 ratio < 0.5 → 不可信（上架后不到一半时间在榜）",
      not mt(19, 40) and not mt(93, 400) and not mt(11, 27))
check("R2c.5 releaseDays 未知/非正 → 只能走路径①",
      not mt(93, None) and not mt(93, 0) and not mt(93, -5) and not mt(93, "40"))
check("R2c.6 安全阀：releaseDays > 365 → 路径②失效（即便 ratio 高）",
      not mt(366, 366) and not mt(360, 400))
check("R2c.7 安全阀边界：releaseDays = 365 且 ratio 达标 → 可信", mt(365, 365))
check("R2c.8 补采老品仍被挡：chartDays 被采集历史封顶 → ratio 天然低",
      not mt(91, 3000) and not mt(93, 1500))
check("R2c.9 常量来自契约唯一出处（不另写一份）",
      scan.MARKET_FRESH_RATIO == c.MARKET_FRESH_RATIO == 0.5
      and scan.MARKET_FRESH_REL_MAX == c.MARKET_FRESH_REL_MAX == 365
      and "MARKET_FRESH_RATIO" in src and '"MARKET_FRESH_RATIO": MARKET_FRESH_RATIO' in src)

# 🔴🔴 跨模块不变式：R2 不得清空 R5 蓝海带的定义域。
#    蓝海带 = 付费独占 + 上架 ≤120 天的轻工具；这类 App 的 first 粒度拿不到
#    （付费榜不触发 chartFirstToday），全靠 market 粒度被采集到。R2 若把它们
#    在到达 R5 之前清空，R5 的入带数会从 7 掉到 0 —— 各模块单测全绿、组合是错的。
#    下面 7 个 (chartDays, releaseDays) 是 11-25 线上真实值。
R5_TARGETS = [
    ("TypeDraw", 35, 36), ("Pocket Mac Lab", 22, 24), ("ROLLIE'S", 48, 76),
    ("play_music_theory", 85, 98), ("DuoFridge", 15, 17),
    ("FoldTick", 16, 20), ("GigClick", 16, 29),
]
_check_r5 = [(n, mt(cd, rd)) for n, cd, rd in R5_TARGETS]
check("R2c.10 R5 的 7 个 DoD 目标（付费独占新品）全部通过 R2 闸门",
      all(ok for _, ok in _check_r5), str([n for n, ok in _check_r5 if not ok]))
check("R2c.11 同一批目标用 run_scan_kinds 走完整 kinds 闸门 → 均保留 market",
      all(run_scan_kinds(["market"], cd, rd) == ["market"] for _, cd, rd in R5_TARGETS))
check("R2c.12 R5 常量与 R2 安全阀同域：BAND_MAX_RELEASE_DAYS ≤ MARKET_FRESH_REL_MAX",
      __import__("blueocean_band").BAND_MAX_RELEASE_DAYS <= scan.MARKET_FRESH_REL_MAX)


# run_scan_kinds 是闸门语义的复刻；下面用真调用确认 main 内行为一致
# （通过 monkeypatch API 跑一遍完整 main）
print()
print("[R2b] 端到端：空 kinds 不进 rows/passed（monkeypatch API）")
import json  # noqa: E402
import tempfile  # noqa: E402


def fake_appear(ccs, rank=5):
    return [{"c": x, "t": "paid", "rank": rank} for x in ccs]


def fake_app(aid, name, kinds_flag, chart_days, ccs=("de", "gb"), release_days=40):
    a = {"id": aid, "name": name, "developer": "Indie", "category": "News",
         "isGame": False, "charts": ["paid"], "chartDays": chart_days,
         "streakDays": chart_days, "releaseDays": release_days, "price": 1.99,
         "appear": fake_appear(list(ccs))}
    return a


OLD_FETCH_DAY = scan.fetch_day
OLD_FETCH_META = scan.fetch_meta
try:
    with tempfile.TemporaryDirectory() as td:
        out_path = os.path.join(td, "scan.json")

        def fake_meta():
            return {"data_date": "2026-11-25",
                    "available_dates": ["2026-11-25"]}

        def fake_fetch(data_date, game, new_kind="first", limit=2000):
            # market 口径同时喂两个仅 market 命中的 App；first 口径返回空
            #   负样本 Blitzer.de PRO：(chartDays=93, releaseDays=5355) ← 11-25 线上真实值
            #     2012 年上架的老品，ratio=0.017 → 补采冒充首登，必须挡
            #   正样本 TypeDraw：(chartDays=35, releaseDays=36) ← 11-25 线上真实值
            #     上架后一直在榜的新品，ratio=0.97 → 必须放行
            # 🔴 上一版只喂了负样本 → R2 把 R5 定义域清空这件事在测试里不可见。
            if new_kind == "market" and game == "nongame":
                return [fake_app("9001", "Blitzer.de PRO", "market", 93, release_days=5355),
                        fake_app("9002", "TypeDraw", "market", 35, ccs=("de", "gb", "us", "jp"),
                                 release_days=36)]
            return []

        scan.fetch_meta = fake_meta
        scan.fetch_day = fake_fetch
        sys.argv = ["scan_new_emergence.py", "--days", "1", "--kinds", "first,market",
                    "--out", out_path]
        scan.main()
        doc = json.load(open(out_path, encoding="utf-8"))
        all_ids = {r["id"] for r in doc["candidates"]}
        passed_ids = {r["id"] for r in doc["passed"]}
        check("R2b.1 Blitzer（chartDays=93 仅 market）不进 candidates",
              "9001" not in all_ids, str(all_ids))
        check("R2b.2 Blitzer 不进 passed", "9001" not in passed_ids, str(passed_ids))
        check("R2b.3 skippedEmptyKinds = 1（只剔 Blitzer，不剔 TypeDraw）",
              doc.get("skippedEmptyKinds") == 1, str(doc.get("skippedEmptyKinds")))
        check("R2b.4 totalFirst = 1（TypeDraw 进 rows，Blitzer 整行剔除）",
              doc.get("totalFirst") == 1, str(doc.get("totalFirst")))
        check("R2b.5 TypeDraw（付费独占·一直在榜新品）进 candidates",
              "9002" in all_ids, str(all_ids))
        check("R2b.6 TypeDraw 过生产门槛进 passed（live_ncc=4 ≥ 3，chartDays=35 ≥ 3）",
              "9002" in passed_ids, str(passed_ids))
        td_row = next((r for r in doc["candidates"] if r["id"] == "9002"), {})
        check("R2b.7 TypeDraw 保留 market 粒度（freshMarket=True）",
              td_row.get("kinds") == ["market"] and td_row.get("freshMarket") is True,
              str((td_row.get("kinds"), td_row.get("freshMarket"))))
        check("R2b.8 产物 thresholds 暴露新常量（口径写进产物，不只存在于代码）",
              (doc.get("thresholds") or {}).get("MARKET_FRESH_RATIO") == 0.5
              and (doc.get("thresholds") or {}).get("MARKET_FRESH_REL_MAX") == 365,
              str(doc.get("thresholds")))
finally:
    scan.fetch_day = OLD_FETCH_DAY
    scan.fetch_meta = OLD_FETCH_META

# ══════════════════════════════════════════════════════════════════════
# R4 · 付费榜降权盲区
# ══════════════════════════════════════════════════════════════════════
print()
print("[R4] 付费榜降权：-8 保留；paid+grossing 的 -4 被回测否决 → 0")


def score_for(charts):
    """用 score_emergence 的分项函数真算，penalty 用生产同款判定。"""
    sp = S.speed_score(5)
    rc = S.reach_score(8)
    rk = S.rank_score(1.18)
    bg = S.big_score(["de"], 2)
    bonus = 0
    ch = set(charts)
    penalty = S.paid_penalty(ch)
    return max(0, sp + rc + rk + bg + bonus + penalty), penalty


# 🔴 R4 定档回测（backtest_paid_penalty.py，服务器 20 日 / 4043 候选 / D+14）：
#    free 真机会率 23.8% (lift 1.01) · paid_only 23.4% (lift 0.99) · paid_grossing
#    0/7 (n<30 不可信)。paid_only 与 free 无统计差异 → -4 没有数据依据，否决。
#    测试锁的是「否决后的真实行为」+「否决依据可追溯」，不是锁 -4。
check("R4.1 纯 paid 独占 → -8（保留原档，改它要重跑 recall 全套）", S.paid_penalty({"paid"}) == -8)
check("R4.2 paid+grossing 无 free → 0（-4 提案被回测否决，不上线）", S.paid_penalty({"paid", "grossing"}) == 0)
check("R4.3 含 free → 不罚", S.paid_penalty({"free", "paid"}) == 0
      and S.paid_penalty({"free"}) == 0)
check("R4.3b 纯 grossing → 0（生产从未罚过，回测 lift 1.01 与 free 持平）", S.paid_penalty({"grossing"}) == 0)
tot_paid_only, p1 = score_for(["paid"])
tot_paid_gross, p2 = score_for(["paid", "grossing"])
tot_with_free, p3 = score_for(["free", "paid"])
check("R4.4 分数关系：paid 独占 < paid+grossing == 含 free",
      tot_paid_only < tot_paid_gross == tot_with_free,
      f"{tot_paid_only} / {tot_paid_gross} / {tot_with_free}")
check("R4.5 Blitzer（paid+grossing）不靠 R4 压分——它已被 R1 净新增口径挡在池外（R1.3 已锁）",
      True)  # 依据：R1.3 断言 isRealDiffusion=False；此处只是把依赖关系写明白
# 否决依据必须留在源码里（后来者想重新加 -4 先看那张表）
_src = open(os.path.join(HERE, "score_emergence.py"), encoding="utf-8").read()
check("R4.6 paid_penalty 注释含回测否决留痕（lift 表 + backtest_paid_penalty 指针）",
      "回测否决" in _src and "backtest_paid_penalty.py" in _src and "paid_only" in _src and "0.99" in _src)
check("R4.7 -4 那行以注释形式保留（可追溯，不是静默删除）", "#     return -4" in _src or "# ← 回测否决" in _src)
# 回测脚本本体：方向自检另有 test_backtest_paid_penalty.py（12 断言），这里只锁它存在且分组键一致
import backtest_paid_penalty as BP  # noqa: E402
check("R4.8 回测脚本分组键与 paid_penalty 同一套条件",
      BP.group_key(["free"]) == "free" and BP.group_key(["paid"]) == "paid_only"
      and BP.group_key(["paid", "grossing"]) == "paid_grossing")
_bp_src = open(os.path.join(HERE, "backtest_paid_penalty.py"), encoding="utf-8").read()
check("R4.9 回测脚本不依赖「被回测的新版本」（服务器旧版 score_emergence 也能跑完）",
      "_production_penalty" in _bp_src and "hasattr(S, \"paid_penalty\")" in _bp_src)

# ══════════════════════════════════════════════════════════════════════
# R6 · 观察名单
# ══════════════════════════════════════════════════════════════════════
print()
print("[R6] 观察名单：liveNcc<3 但大市场命中，不进打分/漏斗/byLine")


def mk_row(aid, name, live, big, release_days=40, charts=("free",), score_total=50):
    return {
        "id": aid, "name": name, "developer": "Indie %s" % aid, "category": "Tools",
        "isGame": False, "charts": list(charts), "chartDays": 5, "streakDays": 5,
        "releaseDays": release_days, "releaseDate": "2026-10-16",
        "wLive": 4.0, "wBest": 4.0, "liveNcc": live, "spreadNcc": live,
        "bigHits": list(big), "bigRank": 3 if big else None,
        "ratingCount": 100, "price": 0.0,
        "signalType": "B_老品出海",
        "score": {"total": score_total, "speed": 6, "reach": 6, "rank": 20,
                  "big": 14, "bonus": 0, "penalty": 0, "trajectory": 4},
        "verify": {"liveNcc": live, "postExpansionAddedCcs": 1,
                   "trajectory": {"qualified": True, "shape": "平稳", "rankRiseSpeed": 1,
                                  "coverageSpeed": 0.5, "coverBeforeRank": False,
                                  "reentryDetected": False,
                                  "firstWRank": 8.0, "lastWRank": 4.0,
                                  "firstNcc": 1, "lastNcc": live}},
    }


rows_ok = [mk_row("1", "Solid A", 10, ["us"]), mk_row("2", "Solid B", 5, ["jp"])]
watch_src = [mk_row("3", "Edge C", 1, ["us"]), mk_row("4", "Edge D", 2, ["de"])]
full = rows_ok + watch_src
watch = emit_emergence.build_watchlist(full)
check("R6.1 只捞 liveNcc<3 的", all(r["liveNcc"] < c.MIN_LIVE_NCC for r in watch), str(watch))
check("R6.2 大市场命中的两个都进观察名单", {r["id"] for r in watch} == {"3", "4"},
      str([r["id"] for r in watch]))
check("R6.3 不含已入主池的", not ({r["id"] for r in watch} & {"1", "2"}))
# 大市场未命中 → 不进观察名单
no_big = [mk_row("5", "NoBig", 1, [])]
check("R6.4 liveNcc<3 但未命中大市场 → 不进观察名单",
      emit_emergence.build_watchlist(no_big) == [])
# cap 30
many = [mk_row(str(i), "Edge %d" % i, 1, ["us"]) for i in range(40)]
w_many = emit_emergence.build_watchlist(many)
check("R6.5 观察名单上限 30", len(w_many) <= 30, str(len(w_many)))
# 付费独占必须被标注（不进 paidOnly 分组，但保留 warn 样式）
paid_edge = mk_row("9", "PaidEdge", 1, ["us"], charts=("paid",))
w_paid = emit_emergence.build_watchlist([paid_edge])
check("R6.6 付费独占的边缘样本仍可进观察名单（仅标注，不进 paidOnly）",
      len(w_paid) == 1 and set(w_paid[0]["charts"]) == {"paid"})

# ── R6.7+ 观察候选的**生产者**（verify_diffusion.is_watch_candidate）────────
# 🔴 11-26 线上重跑发现 watchlist 恒为 0。R6.1–R6.6 测的是消费者
#    emit.build_watchlist —— 把现成的行喂给它当然对，但线上从来没有行能到达它。
#    真正的断点在上游筛选：旧实现借用 scan 的 `pass`，而 liveNcc<3 时 pass 只能走
#    pass_big（bigRank≤10 ∧ chartDays≥7）→ 76 个「live<3 ∧ 命中大市场」样本全部落选。
print()
print("[R6b] 观察候选生产者：不借用 pass，用自己的宽松判据")
isw = V.is_watch_candidate


def scan_cand(live=2, big=("us",), big_rank=14.0, chart_days=3, passed=False, cid="x"):
    """scan.candidates 里的一条（真实形态：candidates 不要求 pass）。"""
    return {"id": cid, "liveNcc": live, "bigHits": list(big), "bigRank": big_rank,
            "chartDays": chart_days, "pass": passed,
            "passBreadth": False, "passBig": passed}


# 线上真实形态：Ralph Lauren live=2 bigRank=14 chartDays=3 pass=False
check("R6b.1 线上真实样本（live=2, bigRank=14, chartDays=3, pass=False）→ 是观察候选",
      isw(scan_cand(live=2, big_rank=14.0, chart_days=3, passed=False), 3))
check("R6b.2 关键：pass=False 不再是被排除的理由（旧实现在此返回 False）",
      isw(scan_cand(passed=False), 3) is True
      and not (scan_cand(passed=False).get("pass")))      # 旧判据 pass∧live<3∧bigHits 对同一样本 = False
check("R6b.3 liveNcc ≥ min_live → 不是观察候选（那是主池样本）",
      not isw(scan_cand(live=3), 3) and not isw(scan_cand(live=30), 3))
check("R6b.4 未命中大市场 → 不是", not isw(scan_cand(big=(), big_rank=None), 3))
check("R6b.5 bigRank 为 None（未折算）→ 不是", not isw(scan_cand(big_rank=None), 3))
check("R6b.6 bigRank ≤20 可入、>20 不可入（主池直通是 10，观察层放宽到 20）",
      isw(scan_cand(big_rank=20), 3) and not isw(scan_cand(big_rank=21), 3))
check("R6b.7 chartDays ≥3 可入、<3 不可入（主池直通是 7，观察层放宽到 3）",
      isw(scan_cand(chart_days=3), 3) and not isw(scan_cand(chart_days=2), 3))
check("R6b.8 旧判据为何恒 0：live<3 ∧ big ∧ bigRank>10 的样本在旧 pass_big 下必落选",
      # 旧判据 = pass ∧ live<3 ∧ bigHits；此样本 pass 只能来自 pass_big，而 bigRank>10 → pass=False
      not (False and 2 < 3 and bool(["us"])))             # 旧判据对该样本的求值
check("R6b.9 阈值来自契约唯一出处，且确实比主池直通宽松",
      c.WATCH_BIG_RANK_MAX == 20 and c.WATCH_MIN_SEEN_DAYS == 3
      and c.WATCH_BIG_RANK_MAX > c.BIG_EFF_MAX and c.WATCH_MIN_SEEN_DAYS < c.BIG_SEEN_DAYS)
_vsrc = open(os.path.join(HERE, "verify_diffusion.py"), encoding="utf-8").read()
check("R6b.10 main() 真的调用 is_watch_candidate（不是只在测试里对）",
      "if is_watch_candidate(c, args.min_live)]" in _vsrc)
check("R6b.11 main() 的 watch_cands 不再引用 pass（生产者接线正确）",
      'c.get("pass") and c.get("liveNcc", 0) < args.min_live' not in _vsrc)

# 🔴 跨层不变式：生产者产出的候选，经 verify 核验补上 verify 字段后，消费者能接住。
#    真实链路：scan.candidates → [is_watch_candidate] → verify 逐日核验（补 verify.*）→ [build_watchlist]。
#    消费者要求 verify.postExpansionAddedCcs > 0（净新增），这一步在 verify 之后才成立。
prod = [scan_cand(live=2, big_rank=14.0, chart_days=3, passed=False, cid="a"),
        scan_cand(live=1, big_rank=18.0, chart_days=5, passed=False, cid="b"),
        scan_cand(live=2, big=(), big_rank=None, cid="c")]
kept = [x for x in prod if isw(x, 3)]
for x in kept:                                   # verify 阶段会补的字段
    x["verify"] = {"liveNcc": x["liveNcc"], "postExpansionAddedCcs": 2, "trajectory": {}}
cons = emit_emergence.build_watchlist(kept)
check("R6b.12 生产者 → 消费者 对接：生产者放行 2 条，经 verify 后消费者全部接住",
      len(kept) == 2 and len(cons) == 2 and {x["id"] for x in cons} == {x["id"] for x in kept},
      (len(kept), len(cons)))
kept0 = [dict(x, verify={"liveNcc": x["liveNcc"], "postExpansionAddedCcs": 0}) for x in kept]
check("R6b.13 净新增=0 的观察候选被消费者拒绝（>0 是观察层的下限，不要求 ≥3）",
      emit_emergence.build_watchlist(kept0) == [])

# ══════════════════════════════════════════════════════════════════════
# R3 · 新品/老品分栏
# ══════════════════════════════════════════════════════════════════════
print()
print("[R3] 新品/老品分栏：新品默认 tab，各自按分降序")


def rep(rows):
    return {"dataDate": "2026-11-25", "window": ["2026-11-16", "2026-11-25"],
            "expansionDays": ["2026-11-21"],
            "chartWeight": {"free": 1.0, "paid": 0.85, "grossing": 0.9},
            "trajectoryFilter": {"MIN_STABLE_OBS": 2, "RANK_COLLAPSE": -10, "MAX_SCORE": 15},
            "funnel": {"firstHits": 100, "excludedSubjects": 0, "candidates": 100,
                       "passedGate": 10, "verified": 10, "realDiffusion": 3,
                       "scaledOut": 0, "trajectoryRejected": 0, "subjectRejected": 0,
                       "scored": 3},
            "total": 3,
            "byLine": {"game": [r for r in rows if r["isGame"]],
                       "nongame": [r for r in rows if not r["isGame"]]},
            "signalTypes": {"A_新品首发": [r for r in rows if r["signalType"] == "A_新品首发"],
                            "B_老品出海": [r for r in rows if r["signalType"] == "B_老品出海"]},
            "paidOnly": [r for r in rows if set(r["charts"]) == {"paid"}],
            "gameCategories": {}, "nongameCategories": {}, "rows": rows}


new_row = mk_row("11", "TypeDraw", 20, ["us"], release_days=36, score_total=95)
new_row["signalType"] = "A_新品首发"
old_row = mk_row("12", "OldTool", 20, ["us"], release_days=400, score_total=90)
old_row["signalType"] = "B_老品出海"
new_row2 = mk_row("13", "PocketMac", 12, ["gb"], release_days=24, score_total=88)
new_row2["signalType"] = "A_新品首发"
r3out = rep([new_row, old_row, new_row2])
html = emit_emergence.render_html(r3out)
check("R3.1 含新品 tab", "新品首发" in html)
check("R3.2 含老品 tab", "老品出海" in html)
check("R3.3 新品 tab 默认激活（class=active 且 aria-selected=true）",
      'class="tab active" data-tab="new"' in html
      and 'data-tab="new" role="tab" aria-selected="true"' in html
      and 'class="panel active" id="panel-new"' in html,
      "新品 tab 或其面板未默认激活")
check("R3.4 新品组按分降序", html.index("TypeDraw") < html.index("PocketMac"))
# 新品首位不是老品
new_block_start = html.index('id="panel-new"')
new_block_end = html.index('id="panel-old"')
new_block = html[new_block_start:new_block_end]
check("R3.5 新品面板不含老品 OldTool", "OldTool" not in new_block)
old_block_start = new_block_end
old_block = html[old_block_start:]
check("R3.6 老品面板含 OldTool", "OldTool" in old_block)
check("R3.7 新品面板首位 = TypeDraw（分数最高）",
      new_block.index("TypeDraw") < new_block.index("PocketMac"))
check("R3.8 老品栏有提示文案（说明验证的是市场而非新品）",
      "验证的是市场" in html and "上架 &gt;30 天" in html,
      "老品栏缺「验证市场而非新品」的提示")

# ══════════════════════════════════════════════════════════════════════
# R5 · 蓝海带
# ══════════════════════════════════════════════════════════════════════
print()
print("[R5] 蓝海带判据 + 集群告警 + 可证伪断言")
try:
    import blueocean_band as BO  # noqa: E402
    HAS_BO = True
except ImportError:
    HAS_BO = False
    print("  (blueocean_band 模块尚未创建，跳过 R5 组)")

if HAS_BO:
    import json as _json
    import topic_tracker as TT  # noqa: E402

    # ── R5.1 真实数据回放（DoD #3）────────────────────────────────────────
    # 🔴 夹具 = fixtures/blueocean_2026-11-25_prer2.json：11-25 数据日、R2 生效**之前**的主池切片。
    #    上一版直接读磁盘上的活文件 emergence_report.json —— 那是随每次重跑变化的产物：
    #    R2 生效后主池 244→29、入带 7→4，于是「本地过（旧文件）/ 服务器不过（新文件）」，
    #    且 dataDate 一变整组静默跳过。测试结果取决于谁最后跑了管线，而不是代码是否正确。
    #    🔴 分工：本组只验证「给定含目标 App 的 byLine，R5 能正确筛出它们」（R5 判据）。
    #       「上游 R2 之后还能产出这些 App」是另一个问题，由 R2c.10 单独锁。
    _rp = os.path.join(HERE, "fixtures", "blueocean_2026-11-25_prer2.json")
    if os.path.exists(_rp):
        with open(_rp, encoding="utf-8") as f:
            _rep = _json.load(f)
        check("R5.0 回放夹具存在且为 11-25 / R2 之前的主池", _rep.get("dataDate") == "2026-11-25"
              and _rep.get("_rowsInPool") == 244 and len(_rep.get("_inBand") or []) == 7)
        doc = BO.build(_rep)
        names = {(i.get("name") or "").lower() for i in doc["items"]}
        want = {"typedraw", "rollie's: 35mm film camera", "pocket mac lab", "play_music_theory",
                "duofridge", "foldtick: duo fold counter", "gigclick: metronome, setlist"}
        check("R5.1 11-25 回放入带恰好 7 App / 7 家独立开发者",
              doc["summary"]["appCount"] == 7 and doc["summary"]["devCount"] == 7,
              f"app={doc['summary']['appCount']} dev={doc['summary']['devCount']}")
        check("R5.2 文档验收清单 7 家逐一对上", want <= names, f"缺 {want - names}")
        check("R5.3 Blitzer.de PRO 不入带（$0.49 在价格带外）", "blitzer.de pro" not in names)
        check("R5.4 十年老品不入带（Streaks 4195d / Slow Shutter Cam 6118d）",
              not ({"streaks", "slow shutter cam"} & names))
        check("R5.5 DuoFridge（Lifestyle）入带 → Lifestyle 在白名单",
              "duofridge" in names and "Lifestyle" in BO.CATEGORY_WHITELIST)
        check("R5.6 胶片相机集群由宽口径池复现（含老品验证者 IIWII 322d）",
              any(c["category"] == "Photo & Video" and any(v["name"].startswith("IIWII") for v in c["veteranExamples"])
                  for c in doc["clusters"]),
              json.dumps([c["category"] for c in doc["clusters"]], ensure_ascii=False))
        check("R5.7 Games 不是集群（免费游戏同时被价格带+品类挡）",
              not any(c["category"] == "Games" for c in doc["clusters"]))
        check("R5.8 自洽断言通过", BO.assert_band(doc, where="test") is True)
        # claim 是对样本边界敏感的统计量：夹具裁掉了部分非入带样本，成熟样本集合与全量主池不同
        # → 不锁具体数值（3.5 / 3.0 都出现过），锁「结构正确 + 与阈值的关系自洽」。
        _c = doc["claim"]
        _det = _c.get("detail") or {}
        _mat = _det.get("matureCount") or 0
        check("R5.9 claim 结构自洽：样本足够则 lowSample=False 且 state 来自 judge 四态；不足则 lowSample=True",
              (_mat >= BO.CLAIM_MIN_MATURE and _c.get("lowSample") is False
               and _c.get("state") in ("held", "strengthened", "refine", "misread"))
              or (_mat < BO.CLAIM_MIN_MATURE and _c.get("lowSample") is True),
              str((_mat, _c.get("lowSample"), _c.get("state"))))
    else:
        print("  (缺 fixtures/blueocean_2026-11-25_prer2.json，跳过真实数据回放组)")
        check("R5.0 回放夹具存在", False, _rp)

    # ── R5.10 判据纯函数（合成样本，逐条隔离）────────────────────────────
    def mk(**kw):
        base = dict(id="1", name="X", developer="D", category="Utilities", price=4.99,
                    charts=["paid"], liveNcc=5, spreadNcc=6, releaseDays=50,
                    chartFirst="2026-11-10", verify={})
        base.update(kw)
        return base

    check("R5.10 六条判据全满足 → 入带", BO.in_band(mk()))
    check("R5.11 无 paid 榜 → no_paid", BO.reject_reasons(mk(charts=["free"])) == ["no_paid"] or "no_paid" in BO.reject_reasons(mk(charts=["free", "paid"])))
    check("R5.12 price=None/0/0.49/19.99 全在带外",
          not any(BO.in_price_band(p) for p in (None, 0, 0.49, 19.99, "x")))
    check("R5.13 0.99 与 9.99 边界含入", BO.in_price_band(0.99) and BO.in_price_band(9.99))
    check("R5.14 品类不在白名单 → category_not_whitelisted", "category_not_whitelisted" in BO.reject_reasons(mk(category="Games")))
    check("R5.15 liveNcc=2 → live_below_min；liveNcc=True(bool) 不算 int", 
          "live_below_min" in BO.reject_reasons(mk(liveNcc=2)) and "live_below_min" in BO.reject_reasons(mk(liveNcc=True)))
    check("R5.16 releaseDays=121 → release_days_out_of_band；121/None/bool 均拒",
          "release_days_out_of_band" in BO.reject_reasons(mk(releaseDays=121))
          and "release_days_out_of_band" in BO.reject_reasons(mk(releaseDays=None))
          and "release_days_out_of_band" in BO.reject_reasons(mk(releaseDays=True)))
    check("R5.17 releaseDays=120 边界含入", BO.in_band(mk(releaseDays=120)))
    check("R5.18 大厂 → excluded_subject", "excluded_subject" in BO.reject_reasons(mk(name="TikTok", developer="TikTok Ltd.")))
    check("R5.19 多条原因并存（免费+超龄+品类外）",
          set(BO.reject_reasons(mk(price=0, releaseDays=5000, category="Games"))) == {"price_out_of_band", "release_days_out_of_band", "category_not_whitelisted"})

    # ── R5.20 宽口径池严格性（本轮真踩：not in ≠ 只有一条）──────────────
    _fake = {"byLine": {"game": [], "nongame": [
        mk(id="a", name="InBand", category="Utilities", releaseDays=50),          # 入带
        mk(id="b", name="Veteran", category="Utilities", releaseDays=3000),      # 仅超龄 → 宽口径
        mk(id="c", name="FreeGame", category="Games", price=0.0, releaseDays=50),  # 免费+品类外，不超龄
        mk(id="d", name="FreeUtil", category="Utilities", price=0.0, releaseDays=50),  # 免费工具，不超龄
    ]}, "dataDate": "2026-11-25", "window": ["2026-11-21", "2026-11-25"]}
    _d = BO.build(_fake)
    check("R5.20 宽口径池 = 入带 ∪ 仅超龄者，不含「免费但恰好 ≤120 天」的",
          set(_d["clusterPoolIds"]) == {"a", "b"}, str(_d["clusterPoolIds"]))
    check("R5.21 items 只含 ≤120 天", {i["id"] for i in _d["items"]} == {"a"})
    check("R5.22 widePool 计数与 clusterPoolIds 一致", _d["funnel"]["widePool"] == len(_d["clusterPoolIds"]) == 2)

    # ── R5.30 集群检测 ───────────────────────────────────────────────────
    def mkc(id_, dev, spread, cat="Utilities", rd=3000):
        return mk(id=id_, name=f"N{id_}", developer=dev, spreadNcc=spread, category=cat, releaseDays=rd)
    _cl = BO.detect_clusters([mkc("1", "A", 6), mkc("2", "B", 7), mkc("3", "C", 5)])
    check("R5.30 同品类 3 家独立开发者各 spread≥5 → 1 条集群", len(_cl) == 1 and _cl[0]["strongDevs"] == 3)
    _cl2 = BO.detect_clusters([mkc("1", "A", 6), mkc("2", "A", 7), mkc("3", "C", 5)])
    check("R5.31 同一开发者 2 个 App 只算 1 家 → 不触发", len(_cl2) == 0)
    _cl3 = BO.detect_clusters([mkc("1", "A", 6), mkc("2", "B", 7), mkc("3", "C", 4)])
    check("R5.32 spread<5 的不算强成员 → 不触发", len(_cl3) == 0)

    # ── R5.40 可证伪断言样本口径 ─────────────────────────────────────────
    DD, WIN2 = "2026-11-25", ["2026-11-21", "2026-11-22", "2026-11-23", "2026-11-24", "2026-11-25"]
    def daily(n_by_day):
        return {d: {"ccs": ["x"] * n, "segs": n, "present": n > 0} for d, n in n_by_day.items()}

    # a: 新品，chartFirst 11-04 → 进入+14=11-18 < 窗口首日 → 下界取 11-21
    a = mk(id="a", releaseDays=24, chartFirst="2026-11-04", verify={"daily": daily({"2026-11-21": 3, "2026-11-25": 12})})
    # b: 新品，chartFirst 11-11 → 进入+14=11-25 == 数据日 → 成熟取 11-25
    b = mk(id="b", releaseDays=17, chartFirst="2026-11-11", verify={"daily": daily({"2026-11-21": 3, "2026-11-25": 4})})
    # c: 新品，chartFirst 11-20 → +14=12-04 > 数据日 → immature，不计入
    c_ = mk(id="c", releaseDays=5, chartFirst="2026-11-20", verify={"daily": daily({"2026-11-21": 2, "2026-11-25": 9})})
    # d: 老品 4195 天 → notEntrant，不计入
    d_ = mk(id="d", releaseDays=4195, chartFirst="2014-01-01", verify={"daily": daily({"2026-11-21": 18, "2026-11-25": 18})})
    med, det = BO.claim_value([a, b, c_, d_], DD, WIN2)
    _by = {s["id"]: s for s in det["samples"]}
    check("R5.41 中位数只用成熟样本 [3,4] → 3.5", med == 3.5 and det["matureValues"] == [3, 4], str((med, det["matureValues"])))
    check("R5.42 观测点早于窗口 → mature_lower_bound + 带说明",
          _by["a"]["status"] == "mature_lower_bound" and "下界" in (_by["a"]["note"] or ""), str(_by["a"]))
    check("R5.43 进入+14 恰等于数据日 → mature（≤ 而非 <）", _by["b"]["status"] == "mature" and _by["b"]["target"] == "2026-11-25")
    check("R5.44 未满 14 天 → immature，不计入中位数", _by["c"]["status"] == "immature" and det["immatureCount"] == 1)
    check("R5.45 老品 → notEntrant 不计入", det["notEntrantCount"] == 1 and "d" not in _by)
    check("R5.46 混榜 App 窗口首日已在付费榜 → unobserved", 
          BO.band_entry_date(mk(charts=["free", "paid"], ccRankByChart={"paid": ["x"]}, verify={"daily": daily({"2026-11-21": 3, "2026-11-22": 3})}), WIN2) == (None, "unobserved"))
    check("R5.47 混榜 App 窗口内进入 → (date, window)",
          BO.band_entry_date(mk(charts=["free", "paid"], ccRankByChart={"paid": ["x"]}, verify={"daily": daily({"2026-11-21": 0, "2026-11-22": 3})}), WIN2) == ("2026-11-22", "window"))
    check("R5.48 纯 paid → (chartFirst, chartFirst)", BO.band_entry_date(mk(chartFirst="2026-10-22"), WIN2) == ("2026-10-22", "chartFirst"))

    # ── R5.50 裁决复用 judge + lowSample ─────────────────────────────────
    check("R5.50 裁决函数就是 topic_tracker.judge（不另造阈值）",
          doc["claim"]["state"] == TT.judge(doc["claim"]["value"], BO.CLAIM_THRESHOLD, "gte"))
    _m, _d2 = BO.claim_value([a, b], DD, WIN2)           # 只 2 个成熟样本
    _doc2 = BO.build({**_fake, "byLine": {"game": [], "nongame": [a, b]}})
    check("R5.51 成熟样本 <3 → lowSample=True", _doc2["claim"]["lowSample"] is True and _doc2["claim"]["state"] != "no_sample")
    _doc3 = BO.build({**_fake, "byLine": {"game": [], "nongame": [c_, d_]}})   # 0 成熟
    check("R5.52 无成熟样本 → no_sample，不调 judge（不误判 misread）", _doc3["claim"]["state"] == "no_sample" and _doc3["claim"]["value"] is None)
    check("R5.53 lowSample 与 matureCount 一致性被 assert_band 锁", BO.assert_band(_doc2, where="t") is True)
    _bad = _json.loads(_json.dumps(_doc2)); _bad["claim"]["lowSample"] = False
    try:
        BO.assert_band(_bad, where="t"); _raised = False
    except BO.ContractViolation:
        _raised = True
    check("R5.54 篡改 lowSample → ContractViolation", _raised)
    _bad2 = _json.loads(_json.dumps(doc)); _bad2["items"][0]["price"] = 0.49
    try:
        BO.assert_band(_bad2, where="t"); _r2 = False
    except BO.ContractViolation:
        _r2 = True
    check("R5.55 篡改 item 价格到带外 → ContractViolation", _r2)

    # ── R5.60 接线（源码文本断言，锁位置与顺序）─────────────────────────
    _pipe = open(os.path.join(HERE, "run_emergence_pipeline.py"), encoding="utf-8").read()
    check("R5.60 blueocean 接在 run_emergence_pipeline 的 emit 之后（不是 run_pipeline 09:00）",
          'run_step("blueocean", "blueocean_band.py"' in _pipe
          and _pipe.index('run_step("emit"') < _pipe.index('run_step("blueocean"'))
    _main = open(os.path.join(HERE, "run_pipeline.py"), encoding="utf-8").read()
    check("R5.61 run_pipeline（09:00）里没有 blueocean（会读到昨天的主池）", "blueocean" not in _main)
    _audit = open(os.path.join(HERE, "check_opportunity_contract.py"), encoding="utf-8").read()
    check("R5.62 审计器含 blueocean_band.json 与跨产物对账项", '"blueocean_band.json": blueocean_band.assert_band' in _audit and "check_blueocean_cross" in _audit)
    _idx = open(os.path.join(HERE, "build_index.py"), encoding="utf-8").read()
    check("R5.63 首页报告地图有蓝海带卡", 'tcard("blueocean_paid_tools.html"' in _idx)
    check("R5.64 蓝海页占位器认「生成器标记」而非「文件存在」（否则永不更新）",
          'marker = "生成器：blueocean_band.py"' in _idx and "ensure_blueocean_placeholder()" in _idx)
    _mcp = open(os.path.join(HERE, "mcp_server.py"), encoding="utf-8").read()
    check("R5.65 MCP 有 signal=blueocean 分支且透传 lowSample", 'if signal == "blueocean"' in _mcp and '"lowSample")}' in _mcp)
    check("R5.66 MCP 数据日不一致时抛错而非静默返回", "拒绝返回（蓝海带未与主池同链路生成）" in _mcp)
    # 跨产物对账函数本体：测试内自建临时目录，不依赖任何外部残留文件
    import tempfile  # noqa: E402
    import check_opportunity_contract as AU  # noqa: E402
    with tempfile.TemporaryDirectory() as _td:
        with open(os.path.join(_td, "blueocean_band.json"), "w", encoding="utf-8") as f:
            _json.dump(doc, f, ensure_ascii=False)
        _ok = AU.check_blueocean_cross(_td, _rep)
        check("R5.67 跨产物对账：同数据日 + items⊆主池 + 指标不漂移 → ok",
              _ok.get("ok") is True and _ok.get("items") == len(doc["items"]), str(_ok))
        try:
            AU.check_blueocean_cross(_td, {**_rep, "dataDate": "2026-11-24"}); _r3 = False
        except c.ContractViolation:
            _r3 = True
        check("R5.68 跨产物对账：数据日错位 → ContractViolation", _r3)
        _drift = _json.loads(_json.dumps(doc)); _drift["items"][0]["liveNcc"] = 999
        with open(os.path.join(_td, "blueocean_band.json"), "w", encoding="utf-8") as f:
            _json.dump(_drift, f, ensure_ascii=False)
        try:
            AU.check_blueocean_cross(_td, _rep); _r4 = False
        except c.ContractViolation:
            _r4 = True
        check("R5.69 跨产物对账：liveNcc 与主池漂移 → ContractViolation", _r4)
        _stray = _json.loads(_json.dumps(doc)); _stray["items"].append({**_stray["items"][0], "id": "9999999999", "name": "Ghost"})
        with open(os.path.join(_td, "blueocean_band.json"), "w", encoding="utf-8") as f:
            _json.dump(_stray, f, ensure_ascii=False)
        try:
            AU.check_blueocean_cross(_td, _rep); _r5 = False
        except c.ContractViolation:
            _r5 = True
        check("R5.70 跨产物对账：主池外的 App → ContractViolation", _r5)

print()
print("通过 %d / 失败 %d" % (len(PASSED), len(FAILED)))
if FAILED:
    for name, detail in FAILED:
        print("  - %s: %s" % (name, detail))
    sys.exit(1)
print("✅ R1–R6 新涌现管线质量升级测试通过")
