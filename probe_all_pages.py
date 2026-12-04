"""probe_all_pages.py —— 逐页实测「用户多久能看到可操作内容」。

测三件事（决定「目的能否达成」的核心）：
  ① 首屏时间：HTML 解析完到「有可读卡片」多久
  ② 媒体库阻塞：app_media.json 多久到位、到位后装饰是否补齐
  ③ 可见信息密度：首屏有多少 App 卡片 / 有多少 actionable 链接

用法：
    python3 probe_all_pages.py                 # 全站核心页
    python3 probe_all_pages.py --only true_opportunity.html
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
BASE = "https://opening.yan.pub/"

# (页面, 该页「机会」判据：出现什么就算内容到位)
PAGES = [
    ("index.html",                 "首页"),
    ("true_opportunity.html",      "真机会周报"),
    ("social_breakout.html",       "社媒爆发雷达"),
    ("emergence.html",             "新涌现"),
    ("blueocean_paid_tools.html",  "蓝海付费工具"),
    ("analysis.html",              "每日研判"),
    ("report.html",                "分榜段日报"),
    ("entry_age_trend.html",       "新进分布趋势"),
    ("momentum.html",              "动量看板"),
    ("last30days.html",            "30天资讯"),
]

EXPR = r"""
(function(){
  var o = {};
  o.title = document.title;
  o.bodyLen = (document.body && document.body.innerText || '').length;
  o.rows = document.querySelectorAll('tr, .card, .app-card, .opp-card, li.opp').length;
  o.appLinks = document.querySelectorAll('a[href*="appid/"], a[href*="apps.apple"]').length;
  var imgs = document.querySelectorAll('img.app-mini-icon');
  o.iconImgs = imgs.length;
  var ok=0, bad=0, pend=0;
  for (var i=0;i<imgs.length;i++){
    var x=imgs[i];
    if (x.complete && x.naturalWidth>0) ok++;
    else if (x.complete) bad++;
    else pend++;
  }
  o.iconOk=ok; o.iconBad=bad; o.iconPend=pend;
  o.placeholders = document.querySelectorAll('.app-icon-ph').length;
  o.badges = document.querySelectorAll(
    '.app-genre-badge,.app-country-badge,.app-paid-badge,.app-price-badge').length;
  var res = performance.getEntriesByType('resource');
  var m = null;
  for (var j=0;j<res.length;j++){ if (res[j].name.indexOf('app_media')>=0) m=res[j]; }
  o.mediaMs = m ? Math.round(m.duration) : null;
  o.mediaBytes = m ? m.transferSize : null;
  o.domReady = Math.round(performance.timing.domContentLoadedEventEnd -
                          performance.timing.navigationStart);
  o.loadDone = Math.round(performance.timing.loadEventEnd -
                          performance.timing.navigationStart);
  o.resources = res.length;
  // 是否还停在「加载中」骨架
  o.loadingText = (document.body.innerText||'').indexOf('正在加载')>=0 ||
                  (document.body.innerText||'').indexOf('Loading')>=0;
  return JSON.stringify(o);
})()
"""


def wait_cdp(port, timeout=25):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with urllib.request.urlopen(
                    "http://127.0.0.1:%d/json/version" % port, timeout=2) as r:
                return json.loads(r.read())
        except Exception:
            time.sleep(0.4)
    return None


def probe(port, url, wait):
    import websocket
    with urllib.request.urlopen("http://127.0.0.1:%d/json/list" % port,
                                timeout=10) as r:
        targets = json.loads(r.read())
    page = next((t for t in targets
                 if t.get("type") == "page" and t.get("webSocketDebuggerUrl")), None)
    if not page:
        return None, "no page target"
    ws = websocket.create_connection(page["webSocketDebuggerUrl"], timeout=180)
    mid = [0]

    def cmd(method, params=None, timeout=180):
        mid[0] += 1
        my = mid[0]
        ws.send(json.dumps({"id": my, "method": method, "params": params or {}}))
        deadline = time.time() + timeout
        while time.time() < deadline:
            ws.settimeout(max(1, int(deadline - time.time())))
            try:
                m = json.loads(ws.recv())
            except Exception:
                continue
            if m.get("id") == my:
                return m
        return None

    try:
        cmd("Page.enable")
        cmd("Runtime.enable")
        cmd("Network.enable")
        cmd("Network.setCacheDisabled", {"cacheDisabled": True})
        t0 = time.time()
        if cmd("Page.navigate", {"url": url}) is None:
            return None, "navigate 无响应"
        time.sleep(wait)
        r = cmd("Runtime.evaluate", {"expression": EXPR, "returnByValue": True})
        res = (r or {}).get("result") or {}
        if res.get("exceptionDetails"):
            return None, "JS 异常: " + json.dumps(
                res["exceptionDetails"], ensure_ascii=False)[:300]
        val = res.get("result", {}).get("value")
        if not val:
            return None, "无返回值"
        d = json.loads(val)
        d["_wall"] = round(time.time() - t0, 1)
        return d, None
    finally:
        try:
            ws.close()
        except Exception:
            pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only")
    ap.add_argument("--port", type=int, default=9251)
    ap.add_argument("--wait", type=int, default=30)
    args = ap.parse_args()

    if not os.path.exists(CHROME):
        print("SKIP: 无 Chrome")
        return 3
    try:
        import websocket  # noqa
    except ImportError:
        print("SKIP: 缺 websocket-client")
        return 3

    pages = ([p for p in PAGES if p[0] == args.only] if args.only else PAGES)
    profile = "/tmp/_probe_all_%d" % args.port
    subprocess.run(["rm", "-rf", profile], check=False)
    proc = subprocess.Popen([
        CHROME, "--headless=new",
        "--no-sandbox", "--disable-setuid-sandbox",
        "--disable-features=RendererCodeIntegrity",
        "--remote-debugging-port=%d" % args.port,
        "--user-data-dir=%s" % profile,
        "--window-size=1440,900", "about:blank",
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    try:
        if not wait_cdp(args.port):
            print("FAIL: CDP 未就绪")
            return 2
        print("%-28s %6s %7s %7s %6s %6s %6s %6s %8s %s" % (
            "页面", "wall", "DOM就绪", "load完", "卡片", "App链", "图标", "占位", "媒体库ms", "状态"))
        print("-" * 118)
        rows = []
        for fn, label in pages:
            d, err = probe(args.port, BASE + fn, args.wait)
            if err:
                print("%-28s ERROR: %s" % (fn, err))
                rows.append((fn, label, None, err))
                continue
            flags = []
            if d["loadingText"]:
                flags.append("仍在加载中")
            if d["placeholders"] > 0:
                flags.append("占位块%d" % d["placeholders"])
            if d["iconBad"] > 0:
                flags.append("坏图%d" % d["iconBad"])
            if d["appLinks"] == 0:
                flags.append("无App链接")
            if d["bodyLen"] < 500:
                flags.append("正文极短")
            st = "OK" if not flags else "⚠ " + ",".join(flags)
            print("%-28s %5.1fs %6dms %6dms %6d %6d %6d %6d %8s %s" % (
                fn, d["_wall"], d["domReady"], d["loadDone"], d["rows"],
                d["appLinks"], d["iconImgs"], d["placeholders"],
                d["mediaMs"], st))
            rows.append((fn, label, d, None))
        print()
        print("=== 关键结论 ===")
        for fn, label, d, err in rows:
            if err or not d:
                continue
            print("  %-26s 卡片%4d · App链%4d · 图标%4d(占位%d) · 媒体库 %sms/%sB" % (
                label, d["rows"], d["appLinks"], d["iconImgs"],
                d["placeholders"], d["mediaMs"], d["mediaBytes"]))
        return 0
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=8)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        subprocess.run(["rm", "-rf", profile], check=False)


if __name__ == "__main__":
    sys.exit(main())
