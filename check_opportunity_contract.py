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
import datetime
import json
import os
import re
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import opportunity_contract as contract  # noqa: E402

# R5 蓝海带的自洽断言由 blueocean_band.assert_band 提供（同一函数在生成器写盘前
# 也跑一遍）。这里 import 而不是复制：断言只有一份，不会漂。
import blueocean_band  # noqa: E402

ARTIFACTS = {
    "emergence_report.json": contract.assert_emergence_report,
    "true_opportunity_data.json": contract.assert_true_opportunity,
    "blueocean_band.json": blueocean_band.assert_band,
    # 🔴🔴 12-05：「今天就能动手」池（首页行动台数据源）。
    #    早期池口径曾静默漂移成「主池子集」，622 个早期 App 被卡成 6 条小国 App
    #    且无任何断言报错 → 新池必须进审计，否则同样会漂。
    "actionable_opportunity.json": contract.assert_actionable,
    # 🔴🔴 12-17：社媒取证层。陈旧证据曾以「4 条」冒充当期命中（实际 0），
    #    必须纳入审计，否则页面会一直显示「可能滞后 1 天」的假新鲜度。
    "social_breakout_data.json": contract.assert_social_breakout,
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


def check_blueocean_cross(directory, report):
    """R5 蓝海带 ↔ 新涌现主池 的跨产物不变式（单看任一文件验不出来）。

    ① 数据日必须一致——蓝海带若落后一天，说明它没接在 emergence 链路里跑
       （计划文档曾误写「并入 09:00 run_pipeline」，此断言就是防那个错）。
    ② 带内 items 必须是主池 byLine 的子集——蓝海带是主池切片，不是独立扫描。
    """
    p = os.path.join(directory, "blueocean_band.json")
    if not os.path.exists(p):
        return {"skipped": "blueocean_band.json 不存在"}
    with open(p, encoding="utf-8") as f:
        bo = json.load(f)
    pool = {}
    for line in ("game", "nongame"):
        for r in (report.get("byLine") or {}).get(line) or []:
            pool[str(r.get("id"))] = r
    if str(bo.get("dataDate")) != str(report.get("dataDate")):
        raise contract.ContractViolation(
            "blueocean_band.json 数据日 %s ≠ emergence_report 数据日 %s（蓝海带没与主池同链路生成）"
            % (bo.get("dataDate"), report.get("dataDate")))
    stray = [i.get("name") for i in bo.get("items") or [] if str(i.get("id")) not in pool]
    if stray:
        raise contract.ContractViolation("blueocean_band.json 含主池外的 App：%s" % stray[:5])
    # 带内每个 App 的 liveNcc/spreadNcc 必须与主池同源同值（防两边各算一套）
    drift = []
    for i in bo.get("items") or []:
        src = pool.get(str(i.get("id"))) or {}
        for k in ("liveNcc", "spreadNcc"):
            if i.get(k) != src.get(k):
                drift.append("%s.%s band=%s pool=%s" % (i.get("name"), k, i.get(k), src.get(k)))
    if drift:
        raise contract.ContractViolation("blueocean_band.json 与主池指标漂移：%s" % drift[:5])
    return {"ok": True, "items": len(bo.get("items") or []), "dataDate": bo.get("dataDate")}


def check_pipeline_freshness(directory):
    """🔴🔴 11-29：审计必须判「本轮真的刷新了产物」，不能只判文件存在。

    现场事故：11-29 10:15 的 emergence 因 API 被 OOM kill 后冷启动而 504 失败，
    但 emergence_report.json / emergence.html 仍是**前一天**的残留文件 ——
    内容自洽、口径一致 → 旧审计逻辑报「PASS」→ 失败被完全掩盖。
    （run_emergence_pipeline 内部其实已经判了 refreshed，但那是它自己看自己，
      审计是独立环节，必须独立再判一次。）

    判据：读 emergence_pipeline.json
      ① ok 必须为 true
      ② 每个 step 的 refreshed 必须为 true
      ③ 每个 step 的 output 文件 mtime 必须 ≥ 该轮的 startedAt
         （防止 meta 被手改 / 产物被单独替换）
    """
    p = os.path.join(directory, "emergence_pipeline.json")
    if not os.path.exists(p):
        return {"skipped": "emergence_pipeline.json 不存在"}
    with open(p, encoding="utf-8") as f:
        meta = json.load(f)
    if not meta.get("ok"):
        err = meta.get("error") or "未记录原因"
        raise contract.ContractViolation(
            "emergence_pipeline.json ok=false（上一轮 emergence 失败：%s）" % err)
    steps = meta.get("steps") or []
    if not steps:
        raise contract.ContractViolation("emergence_pipeline.json 没有 steps 记录")
    started = meta.get("startedAt") or ""
    # 🔴 时区：startedAt 带 +08:00 偏移，mtime 从 epoch 转出来是 UTC。
    #    必须把两者归一到同一时区再比较，否则 +08:00 的字符串跟 UTC 字符串
    #    直接比字符串大小 → 永远不等 → 误报 stale。
    try:
        started_dt = datetime.datetime.fromisoformat(started) if started else None
        if started_dt and started_dt.tzinfo is not None:
            started_dt = started_dt.astimezone(datetime.timezone.utc)
    except Exception:
        started_dt = None
    stale = []
    for s in steps:
        if not s.get("ok"):
            stale.append(f"{s.get('name')}: ok=false")
        if not s.get("refreshed"):
            stale.append(f"{s.get('name')}: refreshed=false（产物是上一轮残留）")
        out = s.get("output")
        if out and os.path.exists(out) and started_dt:
            # 🔴🔴 12-05 修误报：output 可能是**目录**（如 archive 写
            #    data/blueocean_hist/）。目录的 mtime 只在增删条目时变，
            #    **覆写已有文件不改目录 mtime** → 用 getmtime(目录) 判 freshness
            #    会每轮都误报 stale，把真实问题淹掉。
            #    实测：archive 明明写出了 watch_2026-12-04.json（22:36:51
            #    > startedAt 22:35:23），审计却报「产物早于本轮」。
            #    → 目录取其下**最新文件**的 mtime；空目录才算没刷新。
            try:
                if os.path.isdir(out):
                    _mtimes = []
                    for _root, _dirs, _files in os.walk(out):
                        for _fn in _files:
                            _fp = os.path.join(_root, _fn)
                            try:
                                _mtimes.append(os.path.getmtime(_fp))
                            except OSError:
                                pass
                    _ts = max(_mtimes) if _mtimes else None
                else:
                    _ts = os.path.getmtime(out)
                mtime = (datetime.datetime.fromtimestamp(_ts, datetime.timezone.utc)
                         if _ts is not None else None)
            except Exception:
                mtime = None
            if mtime is None:
                stale.append(f"{s.get('name')}: 产物目录为空（本轮没写出任何文件）")
            elif mtime < started_dt:
                stale.append(f"{s.get('name')}: 产物早于本轮 startedAt（是上一轮残留）")
    if stale:
        raise contract.ContractViolation(
            "emergence 产物不是本轮刷新（残留旧产物冒充成功）：%s" % stale[:6])
    return {"ok": True, "steps": len(steps), "dataDate": meta.get("dataDate"),
            "startedAt": started}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=BASE, help="站点根目录")
    ap.add_argument("--json", action="store_true", help="只输出 JSON")
    args = ap.parse_args()

    results = {"dir": args.dir, "checks": {}, "ok": True, "violations": []}
    # 🔴 11-29：先判本轮 freshness —— 上一轮失败时产物是残留文件，
    #    后面那些内容一致性检查会在「昨天的数据」上全部通过（假 PASS）。
    try:
        results["checks"]["emergence_freshness"] = check_pipeline_freshness(args.dir)
    except contract.ContractViolation as e:
        results["checks"]["emergence_freshness"] = {"ok": False, "error": str(e)}
        results["ok"] = False
        results["violations"].append("emergence_freshness: %s" % e)
    except Exception as e:
        results["checks"]["emergence_freshness"] = {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}
        results["ok"] = False
        results["violations"].append("emergence_freshness: %s: %s" % (type(e).__name__, e))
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
                # R5：蓝海带 ↔ 主池 跨产物不变式（单独记一项，失败同样让审计 FAIL）
                try:
                    results["checks"]["blueocean_x_emergence"] = check_blueocean_cross(args.dir, doc)
                except contract.ContractViolation as e:
                    results["checks"]["blueocean_x_emergence"] = {"ok": False, "error": str(e)}
                    results["ok"] = False
                    results["violations"].append("blueocean_x_emergence: %s" % e)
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
