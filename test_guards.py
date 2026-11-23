#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""批次A 护栏单元测试 —— 用 33 天实测的真实场景做断言。

必须覆盖 4 类，且**每类都要故意破坏一次**以证明测试真的会失败：
  1. 采集面扩张（8-27 实测 322 → 892，ratio 0.36）必须被拦
  2. 正常日（yest ≈ today）必须放行
  3. 无昨日数据（回填首日）必须被拦
  4. 采集完整度门禁：8 段 / 51 段 = 严重缺失；48 段 = 完整

运行：python3 test_guards.py
"""
import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import generate_analysis as ga


def check(name, got, want):
    ok = got == want
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}: got={got!r} want={want!r}")
    return ok


def main():
    fails = 0

    print("== 1. cross_delta_guard: 采集面扩张必须拦截 ==")
    # 8-27 实测：昨日 322 款，今日 892 款
    ok, reason, ratio = ga.cross_delta_guard(892, [0] * 322)
    fails += not check("扩张日拦截", ok, False)
    fails += not check("扩张日 ratio≈0.36", round(ratio, 2), 0.36)
    print(f"        reason = {reason}")

    print("\n== 2. cross_delta_guard: 正常日必须放行 ==")
    ok, reason, ratio = ga.cross_delta_guard(1000, [0] * 980)
    fails += not check("正常日放行", ok, True)
    print(f"        reason = {reason}")

    print("\n== 3. cross_delta_guard: 无昨日 / 空基线必须拦截 ==")
    ok, _, _ = ga.cross_delta_guard(500, None)
    fails += not check("None 拦截", ok, False)
    ok, _, _ = ga.cross_delta_guard(500, [])
    fails += not check("空基线拦截", ok, False)

    print("\n== 4. cross_delta_guard: 边界（恰好等于 1/1.8）==")
    # len(yest) * 1.8 >= today  → 900 * 1.8 = 1620 >= 1620 → 放行
    ok, _, _ = ga.cross_delta_guard(1620, [0] * 900)
    fails += not check("边界内放行", ok, True)
    # 899 * 1.8 = 1618.2 < 1620 → 拦截
    ok, _, _ = ga.cross_delta_guard(1620, [0] * 899)
    fails += not check("边界外拦截", ok, False)

    print("\n== 4b. 首页 CC 注入占位符（11-21 回归：双花括号导致首页 JS SyntaxError）==")
    # 🔴 回归：build_index.py 模板写 `var CC={__CC_JSON__};` 而 _cc_map_json() 返回
    #    完整 JSON（含 {}）→ 替换后变成 `var CC={{...}}` → 整页 JS SyntaxError，
    #    首页所有动态内容静默失效（表能渲染，但脚本全挂）。
    _bi = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "build_index.py"),
               encoding="utf-8").read()
    fails += not check("模板不含多余外层花括号",
                       "var CC={__CC_JSON__};" in _bi, False)
    fails += not check("模板为 var CC=__CC_JSON__;",
                       "var CC=__CC_JSON__;" in _bi, True)
    # 实际产物：若 index.html 存在，扫一遍有没有双花括号
    _idx = os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html")
    if os.path.exists(_idx):
        _h = open(_idx, encoding="utf-8").read()
        # ⚠️ 本地 index.html 是历史产物（本地数据永远滞后于服务器），本地跑时若产物
        #    早于 build_index.py 的修改时间就跳过产物检查，只在服务器（生产目录）生效。
        _stale = os.path.getmtime(_idx) < os.path.getmtime(
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "build_index.py"))
        if _stale:
            print("        （本地 index.html 早于 build_index.py，跳过产物检查）")
        else:
            fails += not check("产物无 {{ 残留", ("CC={{" in _h), False)

    print("\n== 5. coverage_gate: 采集完整度 ==")
    # 🔴 11-21：国家数从 17 扩到 63，分母**必须动态派生**，写死 17/51 会让门禁失效
    # （或反过来：把「已扩国」误判成「采集缺失」）。
    _ncc = len(ga.g.COUNTRY_NAME)
    fails += not check("国家数已扩到 63", _ncc, 63)
    fails += not check(
        "全量期望段数 = 国家数 × 3 榜", ga.EXPECTED_SEGMENTS_ALL, _ncc * 3)
    # 分母必须按榜类型算：单榜只聚合 N 国 × 1 榜 = N 段
    ok, ratio, label = ga.coverage_gate(_ncc, _ncc)
    fails += not check(f"{_ncc}/{_ncc} 段完整", (ok, label), (True, "完整"))
    ok, ratio, label = ga.coverage_gate(_ncc)
    fails += not check(f"默认分母={_ncc}（单榜）", ok, True)
    ok, ratio, label = ga.coverage_gate(_ncc * 3, ga.EXPECTED_SEGMENTS_ALL)
    fails += not check(f"{_ncc*3}/{_ncc*3} 全量完整", (ok, label), (True, "完整"))
    # 🔴 11-21：用**相对比例**构造用例，不用固定段数。
    # 扩国后分母从 17 变 63，同样的绝对段数含义已变（8/17=47% 部分覆盖，
    # 8/63=12.7% 严重缺失）——写死绝对段数会让测试在扩国时误报。
    _half = max(1, int(_ncc * 0.5))
    ok, ratio, label = ga.coverage_gate(_half, _ncc)
    fails += not check(f"{_half}/{_ncc} 部分覆盖", (ok, label), (False, "部分覆盖"))
    _tenth = max(1, int(_ncc * 0.1))
    ok, ratio, label = ga.coverage_gate(_tenth, _ncc)
    fails += not check(f"{_tenth}/{_ncc} 严重缺失", (ok, label), (False, "严重缺失"))
    print(f"        {_half}/{_ncc} ratio = {ga.coverage_gate(_half, _ncc)[1]:.2f}")

    print("\n== 6. _fmt_delta_with_guard: 文案必须随护栏切换 ==")
    s, reason, ratio = ga._fmt_delta_with_guard(892, [0] * 322)
    fails += not check("扩张日返回 None", s, None)
    print(f"        拦截原因 = {reason}")
    s, reason, ratio = ga._fmt_delta_with_guard(1000, [0] * 980)
    fails += not check("正常日返回文案含昨日", ("昨日" in s), True)
    print(f"        正常文案 = {s}")

    print("\n== 7. 故意破坏验证（确认测试真的会红）==")
    # 把闸门放宽到 3.0（> 892/322 ≈ 2.77），扩张日就该被放行。
    # 若放开后仍拦截，说明门禁根本没生效，这个测试就是假的。
    orig = ga.CROSS_DELTA_GATE
    ga.CROSS_DELTA_GATE = 3.0
    ok, _, _ = ga.cross_delta_guard(892, [0] * 322)
    print(f"  [EXPECT-PASS] 放宽闸门后扩张日是否放行: {ok}  (必须为 True 才说明门禁在起作用)")
    fails += not check("放宽闸门后确实放行", ok, True)
    ga.CROSS_DELTA_GATE = orig
    # 反向：闸门收到 0.5，连正常日都该被拦
    ga.CROSS_DELTA_GATE = 0.5
    ok, _, _ = ga.cross_delta_guard(1000, [0] * 980)
    print(f"  [EXPECT-PASS] 收紧闸门后正常日是否被拦: {ok}  (必须为 False)")
    fails += not check("收紧闸门后正常日被拦", ok, False)
    ga.CROSS_DELTA_GATE = orig

    print("\n== 8. 文案空格检查（回归：曾输出「今日 1000款」缺空格）==")
    s, _, _ = ga._fmt_delta_with_guard(1000, [0] * 980)
    fails += not check("今日与款之间有空格", ("1000 款" in s), True)
    print(f"        文案 = {s}")

    print("\n" + "=" * 52)
    if fails:
        print(f"FAILED: {fails} 项断言不通过")
        return 1
    print("ALL PASS: 批次A 护栏全部按预期工作")
    return 0


if __name__ == "__main__":
    sys.exit(main())
