"""批次J：排名改善准入门槛（min_rise）分档实验。

## 为什么必须用真实 outcome 回测来定，而不是凭直觉

`rise >= 5` 这个门槛从批次D 起就是硬编码的，从来没被验证过。
直觉上"门槛越严越准"，但真实数据里存在一个硬约束：

    **门槛抬高 = 候选池变小 = 高位/榜尾两层可能凑不够 per_layer 条**

一旦某层凑不够，_build_rising_stars 的分层截断就会失效，
层内剩下的空位只能靠 is_first_seen 的候选补位 —— 而 first_seen
已被批次I 证明是弱信号（存活 66.9% vs 真实改善 100%，p=1.18e-06）。
于是"提高门槛"可能反而把更多弱信号放进来。

所以本实验对每个门槛同时报告三组数字：
    1. 样本量（每天/每层还能出几条）—— 决定可行性
    2. 质量指标（存活/终点升段/峰值升段/假阳）—— 决定收益
    3. 候选构成（first_seen 占比）—— 门槛是否真的在筛掉弱信号

## 为什么复用 candidates_for_date 而不是另写筛选

另写一份筛选逻辑再跑，测的就是"实验脚本自己的逻辑"，
和生产算法可能已经分叉。这里统一走
backtest_opportunity.candidates_for_date(build_kwargs={"min_rise": N})，
保证**实验与生产同一条代码路径**。

## 用法
    python3 experiment_min_rise.py            # 默认扫这几档
    python3 experiment_min_rise.py 5 10 20    # 自定义门槛
"""
import json
import os
import sys
from collections import Counter

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import backtest_opportunity as bt   # noqa: E402

DEFAULT_LADDER = [5, 10, 15, 20, 25, 30, 40, 50, 60, 70]
H_MAIN = 14
LOOKBACK = 7


def _fisher(a, b, c, d):
    from math import comb
    n = a + b + c + d
    if min(a + b, a + c) <= 0:
        return 1.0

    def p(x):
        return comb(a + b, x) * comb(c + d, a + c - x) / comb(n, a + c)
    p0 = p(a)
    return sum(p(x) for x in range(0, min(a + b, a + c) + 1)
               if p(x) <= p0 * 1.0000001)


def collect(min_rise):
    """对单个门槛跑完整回测，返回逐候选 outcome 行 + 每日候选数。"""
    kwargs = {"min_rise": min_rise}
    res = bt.run_backtest(horizons=(H_MAIN,), top_n=bt.TOP_N,
                          lookback_days=LOOKBACK, verbose=False,
                          build_kwargs=kwargs)
    if res.get("error"):
        return None, res

    rows, per_day, layer_gap = [], {}, []
    for e in res["days"]:
        o = e["horizons"].get(str(H_MAIN), {})
        if not o.get("available") or not o.get("rows"):
            continue
        rr = o["rows"]
        per_day[e["date"]] = len(rr)
        for r in rr:
            r = dict(r)
            r["_day"] = e["date"]
            rows.append(r)
        # 某天某层不足 5 条 = 分层被饿着
        hi = sum(1 for r in rr if (r.get("rank_d0") or 999) <= 40)
        layer_gap.append(10 - len(rr))
        _ = hi
    return {"rows": rows, "per_day": per_day,
            "n_days": len(per_day), "layer_gap": layer_gap}, res


def report(label, pack, min_rise):
    rows = pack["rows"]
    n = len(rows)
    if not n:
        return None
    per_day = pack["per_day"]
    days = pack["n_days"] or 1
    fs = sum(1 for r in rows if r.get("is_first_seen"))
    # 真实改善（rank_rise 有值）里，rise 分布中位数
    rises = sorted((r.get("rank_rise") or 0) for r in rows
                   if not r.get("is_first_seen"))
    med = rises[len(rises) // 2] if rises else 0

    out = {
        "min_rise": min_rise,
        "n": n,
        "per_day": n / days,
        "days_under_10": sum(1 for v in per_day.values() if v < 10),
        "survived": sum(1 for r in rows if r.get("survived")) / n,
        "tier_up": sum(1 for r in rows if r.get("tier_up")) / n,
        "peak_tier_up": sum(1 for r in rows if r.get("peak_tier_up")) / n,
        "false_pos": sum(1 for r in rows if r.get("is_false_pos")) / n,
        "spread": sum(1 for r in rows if r.get("spread")) / n,
        "fs_ratio": fs / n,
        "med_rise_real": med,
    }
    return out


def main():
    ladder = [int(x) for x in sys.argv[1:]] or DEFAULT_LADDER
    print("=" * 118)
    print("批次J：排名改善准入门槛（min_rise）分档实验 · D+%d · 33 天真实数据" % H_MAIN)
    print("=" * 118)

    results = []
    for mr in ladder:
        pack, res = collect(mr)
        if pack is None:
            print("  min_rise=%-4d 跳过：%s" % (mr, res.get("error")))
            continue
        r = report("min_rise=%d" % mr, pack, mr)
        if r:
            results.append((r, pack))

    if not results:
        print("没有可用结果 —— 数据不足以跑 D+%d" % H_MAIN)
        return

    print()
    print("%-9s%6s%8s%9s%8s%8s%8s%8s%9s%8s" % (
        "min_rise", "n", "条/天", "天数<10", "存活", "终点升段",
        "峰值升段", "假阳", "扩散", "首上占比"))
    print("-" * 118)
    for r, _ in results:
        print("%-9d%6d%8.1f%9d%7.1f%%%7.1f%%%7.1f%%%7.1f%%%8.1f%%%7.1f%%" % (
            r["min_rise"], r["n"], r["per_day"], r["days_under_10"],
            r["survived"] * 100, r["tier_up"] * 100, r["peak_tier_up"] * 100,
            r["false_pos"] * 100, r["spread"] * 100, r["fs_ratio"] * 100))

    # ── 与当前生产门槛（最小那档）逐项比显著性 ──
    base, base_pack = results[0]
    print()
    print("=== 相对当前门槛（min_rise=%d）的变化（Fisher 精确检验）===" % base["min_rise"])
    print("%-9s%11s%11s%7s%9s" % ("min_rise", "存活 OR", "假阳 OR", "p(存活)", "p(假阳)"))
    print("-" * 60)
    b0 = [r for r in base_pack["rows"] if r.get("survived")]
    b1 = [r for r in base_pack["rows"] if r.get("is_false_pos")]
    for r, pack in results[1:]:
        a0 = sum(1 for x in pack["rows"] if x.get("survived"))
        a1 = sum(1 for x in pack["rows"] if x.get("is_false_pos"))
        n1, n0 = len(pack["rows"]), base["n"]
        or_s = ((a0 * (n0 - len(b0))) / ((n1 - a0) * len(b0))
                if (n1 - a0) and len(b0) else float("nan"))
        or_f = ((a1 * (n0 - len(b1))) / ((n1 - a1) * len(b1))
                if (n1 - a1) and len(b1) else float("nan"))
        p_s = _fisher(a0, n1 - a0, len(b0), n0 - len(b0))
        p_f = _fisher(a1, n1 - a1, len(b1), n0 - len(b1))
        mark = lambda p: "  ← 显著" if p < 0.05 else ""
        print("%-9d%11.2f%11.2f%11.4f%s%9.4f%s" % (
            r["min_rise"], or_s, or_f, p_s, mark(p_s), p_f, mark(p_f)))

    # ── 分层是否还凑得够 ──
    print()
    print("=== 分层可行性（每层需 5 条）===")
    for r, pack in results:
        hi = [x for x in pack["rows"] if (x.get("rank_d0") or 999) <= 40]
        ta = [x for x in pack["rows"] if (x.get("rank_d0") or 999) > 40]
        # 按天看每层最少出几条
        hd, td = Counter(), Counter()
        for x in pack["rows"]:
            if (x.get("rank_d0") or 999) <= 40:
                hd[x["_day"]] += 1
            else:
                td[x["_day"]] += 1
        days = pack["n_days"] or 1
        short_hi = sum(1 for v in hd.values() if v < 5)
        short_ta = sum(1 for v in td.values() if v < 5)
        print("%-9d 天数=%-3d high 平均 %.1f/天(缺 %d 天)  tail 平均 %.1f/天(缺 %d 天)  首上占比 %.0f%%"
              % (r["min_rise"], days, len(hi) / days, short_hi,
                 len(ta) / days, short_ta, r["fs_ratio"] * 100))

    out = os.path.join(BASE, "experiment_min_rise.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump([r for r, _ in results], f, ensure_ascii=False, indent=1)
    print()
    print("结果已写入:", out)


if __name__ == "__main__":
    main()
