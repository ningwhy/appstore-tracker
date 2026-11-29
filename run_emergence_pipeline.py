#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P0-3：把 4 个新涌现脚本串成一步，产出站点根目录 HTML + JSON。

🔴 为什么独立编排器而不塞进 run_pipeline.py
─────────────────────────────────────────────────────────────
run_pipeline.py 从 collect 开始，重跑会连带 189 段采集；本项目部署铁律禁止
为了生成任务重跑 collect。新涌现扫描是「只读 REST 聚合」链路，独立成一步，
由服务器 crontab 单独调度，串行执行即可。

🔴 产物全部落在站点根目录（nginx 不屏蔽根目录）：
   emergence_scan.json / emergence_verified.json / emergence_scored.json
   emergence_report.json / emergence.html / emergence_pipeline.json
   blueocean_band.json / blueocean_paid_tools.html（R5，emit 之后）
   绝不写 /tmp —— 审查时发现旧链路产物全在 /tmp，能力与产品化断开。

服务器 cron 用 APPSTORE_API_BASE=http://127.0.0.1 + APPSTORE_API_HOST
走回环 nginx，避免公网 Cloudflare 判机器人；本机跑则默认公网域名。
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import shutil
import subprocess
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
OUTPUTS = {
    "scan": os.path.join(BASE, "emergence_scan.json"),
    "verified": os.path.join(BASE, "emergence_verified.json"),
    "scored": os.path.join(BASE, "emergence_scored.json"),
    "report": os.path.join(BASE, "emergence_report.json"),
    "html": os.path.join(BASE, "emergence.html"),
    "meta": os.path.join(BASE, "emergence_pipeline.json"),
    # R5 蓝海带：主池的结构性切片，数据源 = report，必须排在 emit 之后
    "blueocean": os.path.join(BASE, "blueocean_band.json"),
    "blueocean_html": os.path.join(BASE, "blueocean_paid_tools.html"),
    # 🔴 D3（11-29）：设备形态潮监控（iPhone Duo 等）。
    #    落在站点根目录（nginx 屏蔽 data/，写在里面前端取不到）。
    "device_watch": os.path.join(BASE, "device_watch.json"),
}
ON_SERVER = os.path.isdir("/www/wwwroot/opening")


def build_env():
    env = os.environ.copy()
    if ON_SERVER:
        # 🔴🔴 11-29 修正：**直连 API 端口 8080，不走 nginx 的 80 虚拟主机**。
        #   原走 nginx 的问题：nginx proxy_read_timeout=120s，而 API 冷启动
        #   （重启后首次请求要全量 build_apps 63 国 189 段）实测 **17.46 秒**；
        #   若同时撞上 memcg OOM 边缘（RSS 逼近 400M），API 几乎无响应 →
        #   nginx 504 → scan 失败 → 整条 emergence 链路失败（11-29 实际发生：
        #   10:13 API 被 OOM kill → 10:14 systemd 重启 → 10:15 emergence 撞 504）。
        #   直连 8080 后：① 没有 nginx 的超时层；② 失败信息是真实的 socket 错误
        #   而不是 504，能被重试逻辑正确识别。
        #   🔴 api_server 是独立 HTTP server，不做虚拟主机路由 → 不需要 Host 头。
        env.setdefault("APPSTORE_API_BASE", "http://127.0.0.1:8080")
        env.setdefault("NO_PROXY", "127.0.0.1,localhost")
        env.setdefault("no_proxy", "127.0.0.1,localhost")
    return env


def step_cmd(script, args):
    cmd = []
    if shutil.which("ionice"):
        cmd += ["ionice", "-c", "3"]
    if shutil.which("nice"):
        cmd += ["nice", "-n", "15"]
    cmd += [sys.executable, os.path.join(BASE, script)] + [str(a) for a in args]
    return cmd


def run_step(name, script, args, timeout, env, steps, expect_path):
    started = time.monotonic()
    wall_start = time.time()
    print(f"[emergence] {name}: {script} {' '.join(map(str, args))}", flush=True)
    r = subprocess.run(step_cmd(script, args), cwd=BASE, env=env,
                       timeout=timeout, check=False)
    seconds = round(time.monotonic() - started, 2)
    exists = os.path.exists(expect_path)
    # 🔴 只判「文件存在」会让上一轮残留产物冒充本轮结果（静默降级）。
    #    必须同时确认 mtime 在本步启动之后，即这一轮真的重写了文件。
    fresh = False
    if exists:
        fresh = os.path.getmtime(expect_path) >= wall_start - 1
    ok = r.returncode == 0 and exists and fresh
    steps.append({
        "name": name, "script": script, "returncode": r.returncode,
        "seconds": seconds, "ok": ok, "output": expect_path,
        "refreshed": fresh,
    })
    if not ok:
        raise RuntimeError(
            f"{name} 失败：returncode={r.returncode}，产物存在={exists}，"
            f"本轮已刷新={fresh}（未刷新=脚本静默没写/残留旧产物）"
        )
    print(f"[emergence] {name}: ok ({seconds}s)", flush=True)


# 🔴 首页 09:00 会先写一张占位页，标题也含「新涌现机会」。
#    只判标题会把占位页当真实报告，必须认生成器留下的独有标记。
REAL_PAGE_MARKERS = (
    "<title>新涌现机会 · App Store 多市场榜单</title>",
    "生成器：emit_emergence.py",
)
PLACEHOLDER_TEXT = "今日报告正在生成"


def assert_outputs():
    with open(OUTPUTS["report"], encoding="utf-8") as f:
        report = json.load(f)
    with open(OUTPUTS["html"], encoding="utf-8") as f:
        html_text = f.read()
    if "新涌现机会" not in html_text:
        raise RuntimeError("emergence.html 未包含页面标题，渲染疑似静默失败")
    if PLACEHOLDER_TEXT in html_text:
        raise RuntimeError("emergence.html 仍是 build_index 占位页，emit 未真正覆盖")
    missing = [m for m in REAL_PAGE_MARKERS if m not in html_text]
    if missing:
        raise RuntimeError(f"emergence.html 缺真实报告标记 {missing}，疑似占位/截断")
    if not isinstance(report.get("total"), int):
        raise RuntimeError("emergence_report.json 缺 total，结构异常")
    if not report.get("dataDate"):
        raise RuntimeError("emergence_report.json 缺 dataDate，结构异常")
    return report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=10)
    ap.add_argument("--top", type=int, default=25)
    args = ap.parse_args()

    env = build_env()
    started_at = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    steps = []
    meta = {
        "ok": False,
        "startedAt": started_at,
        "finishedAt": None,
        "onServer": ON_SERVER,
        "apiBase": env.get("APPSTORE_API_BASE", "https://opening.yan.pub"),
        "apiHost": env.get("APPSTORE_API_HOST", ""),
        "outputs": OUTPUTS,
        "steps": steps,
        "error": None,
    }
    try:
        run_step("scan", "scan_new_emergence.py",
                 ["--days", args.days, "--kinds", "first,market",
                  "--out", OUTPUTS["scan"]],
                 900, env, steps, OUTPUTS["scan"])
        run_step("verify", "verify_diffusion.py",
                 ["--candidates", OUTPUTS["scan"], "--out", OUTPUTS["verified"],
                  "--days", args.days, "--min-live", 3],
                 1200, env, steps, OUTPUTS["verified"])
        run_step("score", "score_emergence.py",
                 ["--in", OUTPUTS["verified"], "--out", OUTPUTS["scored"]],
                 300, env, steps, OUTPUTS["scored"])
        run_step("emit", "emit_emergence.py",
                 ["--in", OUTPUTS["scored"], "--out", OUTPUTS["report"],
                  "--html", OUTPUTS["html"], "--top", args.top],
                 300, env, steps, OUTPUTS["html"])
        report = assert_outputs()
        # 🔴 R5 蓝海带：接在 emit 之后而不是 run_pipeline（09:00）。
        #    emergence_report.json 在本条链路才生成；09:00 的主管线读到的是昨天的
        #    主池，数据日会与同页其他区块错一天。同链路 = 同锁 = 同数据日。
        #    expect_path 认 JSON（主产物）；HTML 由 blueocean_band 自身原子写出。
        run_step("blueocean", "blueocean_band.py",
                 ["--report", OUTPUTS["report"], "--out", OUTPUTS["blueocean"],
                  "--html", OUTPUTS["blueocean_html"]],
                 120, env, steps, OUTPUTS["blueocean"])
        # 🔴 D3（11-29）：设备形态潮监控。
        #    🔴 必须排在最后：它扫全量 189 段快照（~3s / 118MB RSS），
        #    且读的是 data/ 下当天快照，不依赖前面任何一步的产物。
        #    --append：追加进历史序列，才能看出潮在扩还是在缩（delta 字段）。
        #    🔴 这步失败**不应拖垮整条管线**（它是新增的监控维度，不是主产物），
        #    所以单独 try 而不是用 run_step（run_step 失败会 raise）。
        device_watch_meta = {}
        try:
            run_step("device_watch", "device_watch.py",
                     ["--date", report.get("dataDate") or "latest",
                      "--out", OUTPUTS["device_watch"], "--append"],
                     300, env, steps, OUTPUTS["device_watch"])
            with open(OUTPUTS["device_watch"], encoding="utf-8") as f:
                dw = json.load(f)
            last = (dw.get("history") or [{}])[-1]
            device_watch_meta = {
                "date": last.get("date"),
                "deviceNative": last.get("deviceNative"),
                "deviceNativeDevs": last.get("deviceNativeDevs"),
                "deviceNativeBig": last.get("deviceNativeBig"),
                "tagCounts": last.get("tagCounts"),
                "delta": last.get("delta"),
            }
        except Exception as e:
            # 🔴 监控维度失败只记不抛：主产物（emergence.html 等）已生成，
            #    不能因为一个附加维度让整条管线看起来失败。
            print(f"[emergence] device_watch: 失败但不影响主产物：{e}", flush=True)
            device_watch_meta = {"error": str(e)}
        # 🔴 归档：把本轮的 scored / band / watch 按**数据日**存一份。
        #    11-29 教训：price 币种漂移导致入带数 6→2，排查时**没有历史归档**
        #    → 只能靠 cron.log 和残留产物反推，11-28 更是完全没数据。
        #    归档必须在同一轮内完成（产物已是本轮刷新过的）。
        #    失败只记不抛（归档是辅助产物，不影响主链路）。
        #    🔴 不用 run_step：它的 expect_path 语义是「单个文件且本轮刷新过」，
        #    而归档产物是目录里的多个文件 → 这里直接调用并单独记录。
        try:
            _arc = subprocess.run(
                step_cmd("archive_blueocean.py",
                         ["--date", report.get("dataDate") or "latest"]),
                cwd=BASE, env=env, timeout=60, check=False)
            _arc_ok = (_arc.returncode == 0)
            print(f"[emergence] archive: {'ok' if _arc_ok else '失败'}", flush=True)
            steps.append({"name": "archive", "script": "archive_blueocean.py",
                          "returncode": _arc.returncode, "seconds": 0,
                          "ok": _arc_ok,
                          "output": os.path.join(BASE, "data", "blueocean_hist"),
                          "refreshed": _arc_ok})
        except Exception as e:
            print(f"[emergence] archive: 失败但不影响主产物：{e}", flush=True)
            steps.append({"name": "archive", "script": "archive_blueocean.py",
                          "ok": False, "error": str(e),
                          "output": os.path.join(BASE, "data", "blueocean_hist"),
                          "refreshed": False})
        meta["ok"] = True
        meta["dataDate"] = report.get("dataDate")
        meta["window"] = report.get("window")
        with open(OUTPUTS["blueocean"], encoding="utf-8") as f:
            bo = json.load(f)
        meta["counts"] = {
            "total": report.get("total"),
            "game": len(report.get("byLine", {}).get("game", [])),
            "nongame": len(report.get("byLine", {}).get("nongame", [])),
            "paidOnly": len(report.get("paidOnly", [])),
            "trajectoryRejected": len(report.get("trajectoryRejected", [])),
            "watchlist": len(report.get("watchlist") or []),
            "blueoceanApps": (bo.get("summary") or {}).get("appCount"),
            "blueoceanDevs": (bo.get("summary") or {}).get("devCount"),
            "blueoceanClusters": (bo.get("summary") or {}).get("clusterCount"),
            "blueoceanClaim": (bo.get("claim") or {}).get("state"),
            # 🔴 D3：设备形态潮（iPhone Duo 等）当日快照
            "deviceNative": device_watch_meta.get("deviceNative"),
            "deviceNativeBig": device_watch_meta.get("deviceNativeBig"),
            "deviceTags": device_watch_meta.get("tagCounts"),
        }
    except Exception as e:
        meta["error"] = repr(e)
        meta["finishedAt"] = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
        with open(OUTPUTS["meta"], "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=1)
        print(f"[emergence] FAILED: {e!r}", flush=True)
        raise SystemExit(1)
    meta["finishedAt"] = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    with open(OUTPUTS["meta"], "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    print(f"[emergence] done: {meta['counts']} → {OUTPUTS['html']}", flush=True)


if __name__ == "__main__":
    # 🔴 #87：常驻 cron（10:15）的编排器自身也带护栏；子脚本
    #    scan_new_emergence.py / verify_diffusion.py 已各自装过，双层不冲突。
    import mem_guard
    mem_guard.maybe_install()
    main()
