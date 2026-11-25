#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""#87 回归测试：重启归因审计 + 内存护栏覆盖。

锁死四件事：
  H1 `mem_guard.maybe_install()` 只在生产机生效（本地调试不受 RLIMIT_AS 干扰）。
  H2 11-22 事故里缺护栏的 5 个脚本现在都接了护栏。
  H3 `guard_coverage()` 能真的抓出缺口，并把编排器地板闸门单列（不误报）。
  H4 状态真实性：采集不到 ≠ 健康；本地 ≠ 生产机；硬复位 ≠ 计划内重启。
"""
import os
import pathlib
import sys
import tempfile
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import check_server_health as H  # noqa: E402
import mem_guard  # noqa: E402

FAILED = []
PASSED = []


def check(name, cond, detail=""):
    if cond:
        PASSED.append(name)
        print("  ok   %s" % name)
    else:
        FAILED.append((name, detail))
        print("  FAIL %s %s" % (name, detail))


def src(name):
    return pathlib.Path(HERE, name).read_text(encoding="utf-8")


# ── H1 maybe_install ──────────────────────────────────────────────────
print("[H1] 生产机判定")
with mock.patch.object(mem_guard.os.path, "isdir", return_value=False), \
     mock.patch.object(mem_guard, "install") as inst0:
    check("H1.1 非生产机不装护栏（不依赖测试跑在哪台机器）",
          mem_guard.maybe_install() is False and not inst0.called)
with mock.patch.object(mem_guard.os.path, "isdir", return_value=True), \
     mock.patch.object(mem_guard, "install") as inst:
    r = mem_guard.maybe_install(limit_mb=900)
    check("H1.2 生产机装护栏并把 limit 传下去",
          r is True and inst.call_args.kwargs.get("limit_mb") == 900,
          str(inst.call_args))
check("H1.3 判定依据写进 docstring / 注释",
      "/www/wwwroot/opening" in src("mem_guard.py"))

# ── H2 五个缺口已补 ───────────────────────────────────────────────────
print()
print("[H2] 11-22 护栏缺口已补齐")
patched = ("topic_signals.py", "backtest_opportunity.py",
           "backtest_true_opportunity.py", "backtest_chart_weight.py",
           "run_emergence_pipeline.py")
for f in patched:
    s = src(f)
    check("H2 %s 入口装护栏" % f,
          "mem_guard.maybe_install()" in s
          and s.rstrip().endswith("main()")
          and "if __name__ == \"__main__\":" in s)
check("H2.6 五个脚本都 import os（本地判定可用）",
      all("import os" in src(f) for f in patched))

# ── H3 覆盖审计 ───────────────────────────────────────────────────────
print()
print("[H3] guard_coverage 真调用")
gc = H.guard_coverage()
check("H3.1 真实项目零缺口", gc["missing"] == [], str(gc["missing"]))
check("H3.2 编排器地板闸门单列且不误报",
      gc["orchestratorGate"] is True
      and "run_pipeline.py" not in H.HEAVY_SCRIPTS)
check("H3.3 checked 数 = 在位重脚本数",
      gc["checked"] == len(gc["guarded"]) + len(gc["missing"]))
check("H3.4 #86 新脚本已纳入审计白名单",
      "build_history_index.py" in H.HEAVY_SCRIPTS)

# 破坏验证：临时目录里造一个没护栏的重脚本
with tempfile.TemporaryDirectory() as td:
    pathlib.Path(td, "collect.py").write_text("print('no guard')\n", encoding="utf-8")
    pathlib.Path(td, "run_pipeline.py").write_text("def mem_guard(where): pass\n",
                                                  encoding="utf-8")
    with mock.patch.object(H, "BASE", td):
        bad = H.guard_coverage()
    check("H3.5 删掉护栏 → 能被抓成缺口",
          "collect.py" in bad["missing"] and bad["orchestratorGate"] is True,
          str(bad["missing"]))
    d = H.diagnose({"available": False, "boots": []},
                   {"available": False, "count7d": 0, "samples": []},
                   bad, {"available": True, "installed": True, "line": ""}, {})
    check("H3.6 有缺口 → healthy=False", d["healthy"] is False)

# ── H4 状态真实性 ─────────────────────────────────────────────────────
print()
print("[H4] 不把「采集不到」当健康")
clean_gc = {"guarded": ["x"], "missing": [], "absent": [], "checked": 1,
            "orchestratorGate": True}
wd_ok = {"available": True, "installed": True, "line": ""}
no_oom = {"available": False, "count7d": 0, "samples": []}
d1 = H.diagnose({"available": False, "boots": []}, no_oom, clean_gc, wd_ok, {})
check("H4.1 journalctl 不可用 → 不说「0 条 OOM」",
      "不是 0 条" in d1["verdict"] and "排除内核 OOM" not in d1["verdict"],
      d1["verdict"])
check("H4.2 采集不到不导致假红",
      d1["healthy"] is True)
d2 = H.diagnose({"available": True,
                 "boots": [{"cleanShutdown": False}, {"cleanShutdown": False}]},
                {"available": True, "count7d": 0, "samples": []},
                clean_gc, wd_ok, {})
check("H4.3 无关机标记 → 判外部硬复位",
      "外部强制复位" in d2["verdict"] and d2["hardResetBoots"] == 2,
      d2["verdict"])
d3 = H.diagnose({"available": True,
                 "boots": [{"cleanShutdown": True}, {"cleanShutdown": True}]},
                {"available": True, "count7d": 0, "samples": []},
                clean_gc, wd_ok, {})
check("H4.4 有关机标记 → 判计划内重启", "计划内重启" in d3["verdict"])
d4 = H.diagnose({"available": True, "boots": []},
                {"available": True, "count7d": 3, "samples": ["oom"]},
                clean_gc, wd_ok, {})
check("H4.5 有 OOM 记录 → healthy=False", d4["healthy"] is False)
check("H4.6 关机标记正则覆盖 systemd-shutdown / reboot",
      bool(H.SHUTDOWN_RE.search("systemd[1]: Reached target shutdown.target"))
      and bool(H.SHUTDOWN_RE.search("kernel: reboot: Restarting system")))
check("H4.7 脚本顶层不自动采集（可安全 import）",
      not src("check_server_health.py").rstrip().endswith("main()")
      and 'if __name__ == "__main__":' in src("check_server_health.py"))
check("H4.8 审计产物与索引目录被 .gitignore 排除",
      "server_health.json" in src(".gitignore")
      and "data/history_index/" in src(".gitignore"))

print()
print("通过 %d / 失败 %d" % (len(PASSED), len(FAILED)))
if FAILED:
    for name, detail in FAILED:
        print("  - %s: %s" % (name, detail))
    sys.exit(1)
print("✅ #87 重启归因与护栏审计测试通过")
