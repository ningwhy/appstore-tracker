#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mem_guard 三道防线的自测（第四次整机停摆后新增）。

测三件事：
  ① RLIMIT_AS 触顶 → MemoryError → 若被业务 `except Exception: pass` 吞掉，
     守护线程仍会因 RSS 越线而自杀（这是 11-22 真实发生的情形）。
  ② 瞬时尖峰（分配后立刻释放）能否被「区间峰值」机制捕获。
  ③ MemoryError 未被捕获时，excepthook 能否打印现场并立刻退出。

用法：python3 tools/verify_mem_guard.py
"""
import os
import subprocess
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CASES = []


def _child(code, expect_exit=None, timeout=60):
    src = "import sys, os\nsys.path.insert(0, %r)\n" % BASE + code
    p = subprocess.run([sys.executable, "-c", src], capture_output=True,
                       text=True, cwd=BASE, timeout=timeout)
    return p


def case_1_swallowed_memoryerror():
    """① RLIMIT_AS 触顶 + 业务 except Exception 吞掉 → 守护线程必须自杀。"""
    code = r'''
import mem_guard
mem_guard.install(limit_mb=120, poll_seconds=0.3)
try:
    ballast = []
    while True:
        ballast.append(bytearray(4 * 1024 * 1024))   # 4MB 一块
except Exception as e:
    print("业务代码吞掉了:", type(e).__name__, flush=True)
    # 关键：模拟业务里「吞掉异常后继续跑」的情形
    ballast = None
    import time
    time.sleep(30)
print("❌ 不该走到这里", flush=True)
'''
    p = _child(code, timeout=60)
    out = p.stdout + p.stderr
    ok = ("内存自愈触发" in out) and ("❌ 不该走到这里" not in out)
    print("[%s] ① RLIMIT_AS 触顶 → MemoryError 被 except Exception 吞掉 → "
          "守护线程仍自杀" % ("✅" if ok else "❌"))
    if not ok:
        print("    stdout:", p.stdout[-800:])
        print("    stderr:", p.stderr[-800:])
    return ok


def case_2_transient_spike():
    """② 瞬时尖峰：分配 400MB 后立刻释放 → 区间峰值机制必须捕获。"""
    code = r'''
import mem_guard
mem_guard.install(limit_mb=150, poll_seconds=0.2)
peak = bytearray(400 * 1024 * 1024)   # 400MB 尖峰
print("尖峰已分配", flush=True)
del peak                            # 立刻释放
import time
time.sleep(30)
print("❌ 不该走到这里", flush=True)
'''
    p = _child(code, timeout=60)
    out = p.stdout + p.stderr
    ok = ("内存自愈触发" in out) and ("❌ 不该走到这里" not in out)
    print("[%s] ② 瞬时尖峰（分配后立刻释放）被区间峰值机制捕获" % ("✅" if ok else "❌"))
    if not ok:
        print("    stdout:", p.stdout[-800:])
        print("    stderr:", p.stderr[-800:])
    return ok


def case_3_excepthook():
    """③ MemoryError 未被捕获 → excepthook 打印现场并退出码 2。"""
    code = r'''
import mem_guard
mem_guard.install(limit_mb=120, poll_seconds=5)
raise MemoryError("模拟未捕获的 MemoryError")
'''
    p = _child(code, timeout=60)
    out = p.stdout + p.stderr
    ok = ("未捕获的 MemoryError" in out) and (p.returncode == 2)
    print("[%s] ③ 未捕获 MemoryError → excepthook 打印现场 + 退出码 2"
          % ("✅" if ok else "❌"))
    if not ok:
        print("    returncode:", p.returncode)
        print("    stdout:", p.stdout[-800:])
        print("    stderr:", p.stderr[-800:])
    return ok


def case_4_normal_unaffected():
    """④ 正常负载不受影响（护栏不误杀）。"""
    code = r'''
import mem_guard
mem_guard.install(limit_mb=1200, poll_seconds=0.3)
x = bytearray(50 * 1024 * 1024)
import time
time.sleep(2)
print("✅ 正常负载未被误杀", flush=True)
'''
    p = _child(code, timeout=30)
    out = p.stdout + p.stderr
    ok = "✅ 正常负载未被误杀" in out and "内存自愈触发" not in out
    print("[%s] ④ 正常负载（50MB，阈值 1200MB）不被误杀" % ("✅" if ok else "❌"))
    if not ok:
        print("    stdout:", p.stdout[-500:])
        print("    stderr:", p.stderr[-500:])
    return ok


def main():
    print("=== mem_guard 三道防线自测 ===")
    print()
    results = []
    for fn in (case_1_swallowed_memoryerror, case_2_transient_spike,
               case_3_excepthook, case_4_normal_unaffected):
        try:
            results.append(fn())
        except Exception as e:
            print("❌ 用例异常:", repr(e))
            results.append(False)
        print()
    n_ok = sum(1 for r in results if r)
    print("=== 结果：%d/%d 通过 ===" % (n_ok, len(results)))
    return 0 if n_ok == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
