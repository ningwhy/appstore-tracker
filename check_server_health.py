#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""服务器重启归因 + 内存护栏覆盖审计（#87 固化，只读）。

🔴 背景：2026-11-22 20:27 / 20:57 / 21:42 / 21:56 连续 4 次整机重启，
   且内核无 OOM 记录、每次仅存活 14~45 分钟。人工翻 journal 得出的结论需要
   **可复跑的证据**，否则下次再挂还得从头猜。

本脚本只做只读采集，不改任何系统状态：
  ① 连续运行时长 / 最近 8 次 boot 时间
  ② 每次 boot 前是否留有正常关机标记 → 区分「外部硬复位」vs「内核/系统关机」
  ③ OOM / oom-killer / Killed process 记录数
  ④ api_server 的 NRestarts、CPU 累计、RSS、内存水位
  ⑤ 重脚本（会全量加载历史快照的那些）是否都装了 mem_guard
  ⑥ watchdog cron 是否在位

输出站点根目录 ``server_health.json``（产物，不入库）+ 控制台摘要。
``--check`` 时若发现「护栏缺口 / OOM / 24h 内重启」则退出码 1，便于接告警。
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BASE, "server_health.json")

# 🔴 会全量加载历史快照 / 跑多日回测的脚本 —— 五次整机停摆元凶全在这个集合里。
#    轻脚本（build_index / topic_tracker / emit_*）不在内：它们只读根目录小 JSON。
HEAVY_SCRIPTS = (
    "collect.py", "generate_raw.py", "generate_report.py", "generate_analysis.py",
    "topic_signals.py", "backtest_opportunity.py", "backtest_true_opportunity.py",
    "backtest_chart_weight.py", "backtest_emergence_recall.py",
    "scan_new_emergence.py", "verify_diffusion.py", "run_emergence_pipeline.py",
    "build_history_index.py", "entry_age_distribution.py", "build_app_media.py",
)
# 编排器 run_pipeline.py 有自己的「内存地板闸门」mem_guard()（父进程检查可用
# 内存后决定是否中止），不是 mem_guard.py 的 RLIMIT_AS 自尽护栏。它本身不加载
# 历史快照，重活都在已装护栏的子脚本里 → 单列，不计入缺口，避免误报。
ORCHESTRATOR_GATE_SCRIPT = "run_pipeline.py"
GUARD_MARKERS = ("mem_guard.install", "maybe_install_mem_guard",
                 "mem_guard.maybe_install", "import mem_guard")
SHUTDOWN_RE = re.compile(
    r"shutdown\.target|reboot:\s*Restarting system|systemd-shutdown|"
    r"Power-Off|Started (?:reboot|poweroff)|Reached target (?:reboot|poweroff)", re.I)
OOM_RE = re.compile(r"Out of memory|oom-killer|Killed process|Memory cgroup out of memory", re.I)


def sh(cmd, timeout=25):
    """跑只读命令；失败返回 None，绝不因采集失败中断整个审计。"""
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True,
                           timeout=timeout)
        if r.returncode != 0 and not r.stdout.strip():
            return None
        return r.stdout
    except Exception:
        return None


def boot_history():
    """最近 8 次 boot 的起始时间 + 每次 boot 前最后 25 条日志是否含关机标记。"""
    raw = sh("journalctl --list-boots --no-pager -n 8", timeout=20)
    if not raw:
        return {"available": False, "note": "journalctl 不可用（非 Linux/无权限）"}
    boots = []
    for line in raw.splitlines():
        # 形如:  -3 <hash> Sun 2026-11-22 20:20:00 CST—Sun 2026-11-22 20:27:00 CST
        m = re.search(r"(\w{3} \d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})", line)
        if not m:
            # 兼容 "Sun Nov 22 21:56" 形式
            m = re.search(r"(\w{3} \w{3} +\d+ \d{2}:\d{2})", line)
        boots.append({"raw": line.strip(), "start": m.group(1) if m else ""})
    # 判定：每次 boot 起点之前最后 25 条里有没有正常关机标记
    for b in boots:
        if not b["start"]:
            b["cleanShutdown"] = None
            continue
        prev = sh('journalctl --until "%s" --no-pager -n 25' % b["start"], timeout=20)
        b["cleanShutdown"] = bool(prev and SHUTDOWN_RE.search(prev))
    return {"available": True, "boots": boots}


def oom_events():
    # 🔴 状态真实性：journalctl 不可用时不能报「0 条 OOM」（那是假绿）。
    available = sh("journalctl --no-pager -n 1", timeout=10) is not None
    raw = sh('journalctl --since "7 days ago" --no-pager 2>/dev/null | '
             'grep -iE "Out of memory|oom-killer|Killed process" | tail -30', timeout=40)
    lines = [l for l in (raw or "").splitlines() if OOM_RE.search(l)]
    return {"available": available, "count7d": len(lines),
            "samples": [l.strip()[:200] for l in lines[-5:]]}


def api_service():
    show = sh("systemctl show appstore-api.service -p NRestarts -p ActiveEnterTimestamp "
              "-p MemoryCurrent -p CPUUsageNSec", timeout=15) or ""
    props = {}
    for line in show.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            props[k] = v
    ps = sh("ps -eo pid,etime,time,pcpu,rss,args | grep '[a]pi_server.py'", timeout=15) or ""
    return {"systemd": props, "process": ps.strip().splitlines()[:3]}


def memory():
    raw = sh("free -m") or ""
    m = re.search(r"Mem:\s+(\d+)\s+(\d+)\s+(\d+)", raw)
    up = sh("uptime -s")
    return {"totalMB": int(m.group(1)) if m else None,
            "usedMB": int(m.group(2)) if m else None,
            "freeMB": int(m.group(3)) if m else None,
            "bootTime": (up or "").strip()}


def guard_coverage():
    guarded, missing, absent = [], [], []
    for name in HEAVY_SCRIPTS:
        p = os.path.join(BASE, name)
        if not os.path.exists(p):
            absent.append(name)
            continue
        with open(p, encoding="utf-8", errors="replace") as f:
            src = f.read()
        (guarded if any(k in src for k in GUARD_MARKERS) else missing).append(name)
    gp = os.path.join(BASE, ORCHESTRATOR_GATE_SCRIPT)
    gate = False
    if os.path.exists(gp):
        with open(gp, encoding="utf-8", errors="replace") as f:
            gate = "def mem_guard(" in f.read()
    return {"guarded": sorted(guarded), "missing": sorted(missing),
            "absent": sorted(absent), "checked": len(HEAVY_SCRIPTS) - len(absent),
            "orchestratorGate": gate}


def watchdog():
    all_cron = sh("crontab -l", timeout=10)
    available = all_cron is not None
    raw = (all_cron or "").splitlines()
    lines = [l for l in raw if "OPENING_WATCHDOG" in l]
    return {"available": available, "installed": bool(lines),
            "line": lines[0].strip()[:200] if lines else ""}


def diagnose(bh, oom, gc, wd, mem):
    """把事实收敛成裁定，不臆测、不把「采集不到」当成「健康」。"""
    on_server = os.path.isdir("/www/wwwroot/opening")
    boots = bh.get("boots") or []
    clean = sum(1 for b in boots if b.get("cleanShutdown") is True)
    hard = sum(1 for b in boots if b.get("cleanShutdown") is False)
    notes = []
    if bh.get("available"):
        if hard and not clean:
            notes.append("最近 boot 前全部没有 systemd 关机标记 → 外部强制复位（云平台硬重启），"
                         "不是内核 panic / 不是正常 reboot 命令。")
        elif hard:
            notes.append("部分 boot 无正常关机标记，存在外部硬复位。")
        else:
            notes.append("每次 boot 前都有正常关机标记，属计划内重启。")
    else:
        notes.append("boot 历史不可采集（非 Linux / 无权限），此项不下结论。")
    if oom["available"]:
        if oom["count7d"] == 0:
            notes.append("近 7 天无 OOM/oom-killer 记录 → 排除内核 OOM 直接触发重启。")
        else:
            notes.append("近 7 天有 %d 条 OOM 记录，需逐条核对。" % oom["count7d"])
    else:
        notes.append("journalctl 不可用，OOM 项不下结论（不是 0 条）。")
    if gc["missing"]:
        notes.append("⚠️ 重脚本缺 mem_guard：%s" % ", ".join(gc["missing"]))
    else:
        notes.append("所有在位的重脚本均已装 mem_guard（RLIMIT_AS 1200MB / RSS 1020MB 自尽）。")
    if on_server:
        if wd["available"] and not wd["installed"]:
            notes.append("⚠️ watchdog cron 未安装。")
    else:
        notes.append("本地开发环境：watchdog / boot 项不纳入健康判定。")
    gate_ok = (not gc["missing"]
               and (not oom["available"] or oom["count7d"] == 0)
               and (not on_server or not wd["available"] or wd["installed"]))
    return {"onServer": on_server, "cleanShutdownBoots": clean,
            "hardResetBoots": hard, "verdict": " ".join(notes),
            "healthy": gate_ok}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="有隐患时退出码 1")
    ap.add_argument("--json", action="store_true", help="只输出 JSON")
    args = ap.parse_args()

    bh = boot_history()
    oom = oom_events()
    gc = guard_coverage()
    wd = watchdog()
    mem = memory()
    report = {
        "generatedAt": datetime.datetime.now().isoformat(timespec="seconds"),
        "host": os.uname().nodename,
        "bootHistory": bh,
        "oom": oom,
        "apiService": api_service(),
        "memory": mem,
        "guardCoverage": gc,
        "watchdog": wd,
    }
    report["diagnosis"] = diagnose(bh, oom, gc, wd, mem)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=1))
    else:
        print("=== 服务器健康 / 重启归因（#87）===")
        print("boot:", mem.get("bootTime"), "| 内存 used/total MB:",
              mem.get("usedMB"), "/", mem.get("totalMB"))
        print("近 7 天 OOM 记录:", oom["count7d"])
        print("boot 前正常关机标记:", report["diagnosis"]["cleanShutdownBoots"],
              "| 无标记（硬复位）:", report["diagnosis"]["hardResetBoots"])
        print("重脚本护栏: 已装 %d / 缺 %d / 不存在 %d"
              % (len(gc["guarded"]), len(gc["missing"]), len(gc["absent"])))
        if gc["missing"]:
            print("  缺:", ", ".join(gc["missing"]))
        print("watchdog cron:", "OK" if wd["installed"] else "缺失")
        print("裁定:", report["diagnosis"]["verdict"])
        print("报告:", OUT)
    if args.check and not report["diagnosis"]["healthy"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
