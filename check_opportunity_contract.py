#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P1-2 产物审计器：对**已生成**的站点产物跑口径一致性断言。

与生成器内断言的区别：生成器内断言拦在写盘前；本脚本用于：
  · 部署后线上复核（不重跑生成器，避免 2 核机再吃一次重任务）
  · 排查「页面数字对不上」时给出精确的违规字段
  · 后续可挂到 cron 生成链末尾做兜底

用法：
  python3 check_opportunity_contract.py
  python3 check_opportunity_contract.py --dir /www/wwwroot/opening
  python3 check_opportunity_contract.py --json  # 机器可读输出
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import opportunity_contract as contract  # noqa: E402

ARTIFACTS = {
    "emergence_report.json": contract.assert_emergence_report,
    "true_opportunity_data.json": contract.assert_true_opportunity,
}


def check_html_funnel(directory, report):
    """页面上的漏斗文案必须与 JSON 逐段一致，防止渲染层另算一套数字。"""
    p = os.path.join(directory, "emergence.html")
    if not os.path.exists(p):
        return {"skipped": "emergence.html 不存在"}
    html = open(p, encoding="utf-8").read()
    m = re.search(r"漏斗：([^<]+)", html)
    if not m:
        raise contract.ContractViolation("emergence.html 缺漏斗文案")
    f = report.get("funnel") or {}
    expected = [
        ("双口径命中", "firstHits"),
        ("主体排除", "excludedSubjects"),
        ("候选", "candidates"),
        ("过生产门槛", "passedGate"),
        ("逐日核验", "verified"),
        ("真扩散", "realDiffusion"),
        ("规模筛掉", "scaledOut"),
        ("轨迹闸门剔除", "trajectoryRejected"),
        ("计分", "scored"),
    ]
    line = m.group(1)
    missing = []
    for label, key in expected:
        val = f.get(key)
        if val is None:
            continue
        if "%s %s" % (label, val) not in line:
            missing.append("%s=%s" % (label, val))
    if missing:
        raise contract.ContractViolation(
            "emergence.html 漏斗文案与 JSON 不一致：%s；页面=%s" % (missing, line))
    return {"ok": True, "checked": len(expected), "line": line.strip()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=BASE, help="站点根目录")
    ap.add_argument("--json", action="store_true", help="只输出 JSON")
    args = ap.parse_args()

    results = {"dir": args.dir, "checks": {}, "ok": True, "violations": []}
    for name, fn in ARTIFACTS.items():
        p = os.path.join(args.dir, name)
        if not os.path.exists(p):
            results["checks"][name] = {"skipped": "文件不存在"}
            continue
        try:
            with open(p, encoding="utf-8") as f:
                doc = json.load(f)
            fn(doc, where=name)
            results["checks"][name] = {"ok": True}
            if name == "emergence_report.json":
                try:
                    results["checks"]["emergence.html"] = check_html_funnel(args.dir, doc)
                except contract.ContractViolation as e:
                    results["checks"]["emergence.html"] = {"ok": False, "error": str(e)}
                    raise
        except contract.ContractViolation as e:
            results["checks"][name] = {"ok": False, "error": str(e)}
            results["ok"] = False
            results["violations"].append("%s: %s" % (name, e))
        except Exception as e:
            results["checks"][name] = {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}
            results["ok"] = False
            results["violations"].append("%s: %s" % (name, e))

    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=1))
    else:
        for name, r in results["checks"].items():
            if "skipped" in r:
                print("SKIP %-32s %s" % (name, r["skipped"]))
            elif r.get("ok"):
                print("OK   %-32s %s" % (name, r.get("line", "")))
            else:
                print("FAIL %-32s %s" % (name, r.get("error")))
        print("\n口径审计：%s" % ("PASS" if results["ok"] else "FAIL"))
    return 0 if results["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
