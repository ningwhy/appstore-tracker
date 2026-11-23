#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""批次B/C 验收脚本：在目标环境用真实数据验证起量率与口径对齐。

用法（在服务器 /www/wwwroot/opening 下）：
    python3 verify_batch_bc.py [--ga /path/to/generate_analysis.py] [D0 D1 ...]

默认用本目录的 generate_analysis.py。输出：
  1. 口径对齐检查（基线集合 vs 今日集合是否同量级）
  2. 起量率分布（旧判据 vs 新判据的红蓝灰对照）
  3. 赛道结构稳定性（structure_shift）
"""
import sys
import importlib.util
import argparse


def load_ga(path):
    sys.path.insert(0, ".")
    spec = importlib.util.spec_from_file_location("ganew", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ga", default="./generate_analysis.py")
    ap.add_argument("--type", default="free")
    ap.add_argument("pairs", nargs="*", default=[])
    a = ap.parse_args()

    ga = load_ga(a.ga)
    import generate_report as g

    pairs = []
    for p in a.pairs:
        d0, d1 = p.split(":")
        pairs.append((d0, d1))
    if not pairs:
        pairs = [("2026-09-26", "2026-09-27"), ("2026-09-13", "2026-09-14"),
                 ("2026-09-20", "2026-09-21")]

    print("=" * 74)
    print("1. 口径对齐检查（基线 vs 今日 必须同量级）")
    print("=" * 74)
    ok_align = True
    stores = {}
    for d0, d1 in pairs:
        y = ga._load_apps_for_date(d0)
        yf = [x for x in y if a.type in x.get("charts", [])]
        gs, apps, _g, _n, _s = g.build(a.type, None, target_date=d1)
        tf = [x for x in apps if a.type in x.get("charts", [])]
        A = {x["app_id"] for x in yf}
        B = {x["app_id"] for x in tf}
        stores[d1] = (apps, A)
        ratio = len(A) / max(1, len(B))
        ok = 0.6 <= ratio <= 1.6
        ok_align = ok_align and ok
        print(f"  {d0}→{d1}: 基线={len(A):>5} 今日={len(B):>5} "
              f"比值={ratio:.2f} {'OK' if ok else '!! 口径仍不一致'}")
    print(f"\n  口径对齐: {'PASS' if ok_align else 'FAIL'}")

    print("\n" + "=" * 74)
    print("2. 起量率分布")
    print("=" * 74)
    d1 = pairs[-1][1]
    apps, yids = stores[d1]
    cat = ga.aggregate(apps, yids)
    okg, reason, ratio = ga.cross_delta_guard(len(apps), list(yids))
    print(f"  护栏 ok={okg}  ratio={ratio:.3f}  ({reason})\n")
    print(f"  {'分类':<22}{'存量':>7}{'新增':>7}{'起量率':>9}{'旧判据':>9}")
    for c, d in sorted(cat.items(), key=lambda x: -(x[1]["base_n"] or 0))[:13]:
        n = d["base_n"]
        old = "红海" if n >= 8 else "非红"
        rr = ("%.2f%%" % (d["rise_rate"] * 100)) if d["rise_rate"] is not None else "--"
        nn = d["new_n"] if d["new_n"] is not None else "--"
        print(f"  {c:<22}{n:>7}{str(nn):>7}{rr:>9}{old:>9}")
    rs = [d["rise_rate"] for d in cat.values()
          if d["rise_rate"] is not None and d["base_n"] >= 15]
    if rs:
        print(f"\n  存量>=15 的起量率: min={min(rs)*100:.2f}%  max={max(rs)*100:.2f}%  "
              f"离散={max(rs)-min(rs):.4f}")
    nz = sum(1 for d in cat.values() if (d["new_n"] or 0) > 0)
    print(f"  有新增的分类: {nz}/{len(cat)}   (若为 0 说明口径仍未对齐)")
    oldred = sum(1 for d in cat.values() if d["base_n"] >= 8)
    print(f"  旧判据判红海: {oldred}/{len(cat)}  ← 纯基数效应，不是拥挤度")

    print("\n" + "=" * 74)
    print("3. 赛道结构稳定性（structure_shift）")
    print("=" * 74)
    prev = pairs[-2][1] if len(pairs) >= 2 else pairs[-1][0]
    p_apps = ga._load_apps_for_date(prev)
    p_ids = {x["app_id"] for x in p_apps if a.type in x.get("charts", [])}
    p_cat = ga.aggregate(p_apps, p_ids)
    label, rows = ga.structure_shift(cat, p_cat)
    print(f"  基线 {prev} → {d1}")
    print(f"  结构判定: 【{label}】  (阈值 5%)")
    for c, b, n_, rel, ad in rows[:8]:
        print(f"    {c:<22} {b:>6} → {n_:<6} {rel*100:>+6.2f}%  ({ad:+d})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
