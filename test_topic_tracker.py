#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""专题跟踪裁决的单元测试 —— 🔴 四态判定方向不能算反
==========================================================================
🔴 铁律（来自第五轮 AUC 方向算反的教训）：
   任何写「排序质量/裁决正确性」的指标之前**必须单元测试**，
   尤其要验证「极端情况给出极端正确的结果」：
     · 完美命中  → 必须得到最强档
     · 完全反向  → 必须得到最弱档（误读）
   否则会出现「AUC=0.35 还以为不错」这类静默错误。

运行：python3 test_topic_tracker.py
"""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from topic_tracker import (                      # noqa: E402
    judge, STATE_LABEL, STRENGTHEN_Z, REFINE_Z,
    WRITE_BACK_STATES, resolve_themes, THEME_ALIAS,
)

FAILS = []


def check(name, got, want):
    ok = (got == want)
    print(f"  {'PASS' if ok else 'FAIL'}  {name}: got={got!r} want={want!r}")
    if not ok:
        FAILS.append(name)


def main():
    print("=== 四态裁决 · 方向测试 ===")
    # gte 方向（实测越大越支持断言）
    check("gte 实测=0 → 误读", judge(0, 5, "gte"), "misread")
    check("gte 实测=阈值 → 仍成立", judge(5, 5, "gte"), "held")
    check("gte 实测=阈值*1.5 → 加强",
          judge(5 * STRENGTHEN_Z, 5, "gte"), "strengthened")
    check("gte 实测=阈值*3 → 加强（远强）",
          judge(15, 5, "gte"), "strengthened")
    check("gte 实测=阈值*0.5 → 需修正",
          judge(2.5, 5, "gte"), "refine")
    check("gte 实测=1 → 需修正（远低于）", judge(1, 5, "gte"), "refine")

    # lte 方向（实测越小越支持断言）
    check("lte 实测=0 → 误读", judge(0, 5, "lte"), "misread")
    check("lte 实测=阈值 → 仍成立", judge(5, 5, "lte"), "held")
    check("lte 实测=阈值/1.5 → 加强（更小=更强支持）",
          judge(5 / STRENGTHEN_Z, 5, "lte"), "strengthened")
    check("lte 实测=阈值*2 → 需修正",
          judge(10, 5, "lte"), "refine")

    print()
    print("=== 边界单调性（gte 方向必须单调增强）===")
    # 🔴 阈值分档（z = 实测/阈值）：
    #     z == 0        → 误读
    #     0 < z < 0.67  → 需修正
    #     0.67 ≤ z < 1.5 → 仍成立（接近阈值，无实质变化）
    #     z ≥ 1.5       → 加强
    #   故阈值 5 时：0→误读 · 1..3→修正 · 4..7→成立 · 8+→加强
    seq = [(0, "misread"), (1, "refine"), (2, "refine"), (3, "refine"),
           (4, "held"), (5, "held"), (7, "held"), (8, "strengthened"),
           (20, "strengthened")]
    order = {"misread": 0, "refine": 1, "held": 2, "strengthened": 3}
    prev = -1
    mono_ok = True
    for val, want in seq:
        got = judge(val, 5, "gte")
        if got != want:
            mono_ok = False
            print(f"    FAIL 值为 {val} 时得到 {got}，应为 {want}")
        cur = order[got]
        if cur < prev:
            mono_ok = False
            print(f"    FAIL 值为 {val} 时状态退步")
        prev = cur
    print(f"  {'PASS' if mono_ok else 'FAIL'}  gte 方向随实测值单调不降")
    if not mono_ok:
        FAILS.append("gte 单调性")

    print()
    print("=== 写回纪律 ===")
    check("held 不写回", "held" in WRITE_BACK_STATES, False)
    check("strengthened 写回", "strengthened" in WRITE_BACK_STATES, True)
    check("refine 写回", "refine" in WRITE_BACK_STATES, True)
    check("misread 写回", "misread" in WRITE_BACK_STATES, True)

    print()
    print("=== 主题同义组展开 ===")
    check("camera 别名展开",
          resolve_themes(["camera"]),
          {"camera", "film", "cam"})
    check("未知主题保持原样",
          resolve_themes(["foobar"]), {"foobar"})

    print()
    print("=== 状态标签完整性 ===")
    for s in ("held", "strengthened", "refine", "misread"):
        check(f"标签存在 {s}", s in STATE_LABEL, True)

    print()
    if FAILS:
        print(f"❌ {len(FAILS)} 项失败: {FAILS}")
        sys.exit(1)
    print("✅ 全部通过")


if __name__ == "__main__":
    main()
