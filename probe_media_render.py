"""probe_media_render.py —— CDP 探针：验证页面上 App 图标/截图是否真的渲染出来。

🔴 为什么需要这个探针（12-02）
--------------------------------------------------------------------------------
用户报「logo 和截图加载不出来」。这类问题**看 JSON 数据是查不出来的** ——
必须用真实浏览器验证：媒体库是否被 fetch 到、<img> 是否加载成功、
占位块是否被正确替换、徽章是否齐全。

🔴 三条踩过的坑（写这个探针时踩的，别再踩）
--------------------------------------------------------------------------------
① `curl http://127.0.0.1:<port>/json/new?<url>` **在新版 Chrome 上不生效**
   （需要 PUT 方法）→ 页面停在 about:blank，看起来像「脚本没跑」。
   → 正确做法：用 CDP 的 `Page.navigate`。
② 监听响应时若用一个「drain 全部消息」的循环，它会**顺手吃掉 id 匹配的响应**
   → 后面再等就永远等不到 → 表现为「探针无输出」。
   → 正确做法：每条命令各自按 id 匹配，不要在 drain 里消费目标 id。
③ 模板字符串里的正则必须**双反斜杠**；否则 JS 侧抛
   `SyntaxError: Invalid or unexpected token`，而 Python 侧看不到，
   只会表现为「探针结果全是 None」。
   → 断言前必须先查 `exceptionDetails`。

用法：
    python3 probe_media_render.py --url https://opening.yan.pub/true_opportunity.html
    python3 probe_media_render.py --url ... --wait 25 --shot /tmp/shot.png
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--port", type=int, default=9240)
    ap.add_argument("--wait", type=int, default=20, help="等多少秒后取样")
    ap.add_argument("--shot", help="截图保存路径")
    ap.add_argument("--no-cache", action="store_true", default=True)
    args = ap.parse_args()

    if not os.path.exists(CHROME):
        print("SKIP: 找不到 Chrome（%s）" % CHROME)
        return 3
    try:
        import websocket  # websocket-client
    except ImportError:
        print("SKIP: 缺 websocket-client（pip3 install websocket-client）")
        return 3

    profile = "/tmp/_probe_media_profile_%d" % args.port
    subprocess.run(["rm", "-rf", profile], check=False)
    # 🔴 铁律：--no-sandbox 等三个开关必须带，否则 macOS 上起不来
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
            print("FAIL: Chrome CDP 未就绪")
            return 2
        with urllib.request.urlopen(
                "http://127.0.0.1:%d/json/list" % args.port, timeout=10) as r:
            targets = json.loads(r.read())
        page = None
        for t in targets:
            if t.get("type") == "page" and t.get("webSocketDebuggerUrl"):
                page = t
                break
        if not page:
            print("FAIL: 没有找到 page target")
            return 2

        ws = websocket.create_connection(page["webSocketDebuggerUrl"], timeout=120)

        def cmd(mid, method, params=None, timeout=120):
            """按 id 精确匹配响应（🔴 坑②：不要用会消费目标 id 的 drain 循环）。"""
            ws.send(json.dumps({"id": mid, "method": method,
                                "params": params or {}}))
            deadline = time.time() + timeout
            while time.time() < deadline:
                ws.settimeout(max(1, int(deadline - time.time())))
                try:
                    m = json.loads(ws.recv())
                except Exception:
                    continue
                if m.get("id") == mid:
                    return m
            return None

        cmd(1, "Page.enable")
        cmd(2, "Runtime.enable")
        cmd(3, "Network.enable")
        if args.no_cache:
            cmd(4, "Network.setCacheDisabled", {"cacheDisabled": True})
        # 🔴 坑①：用 Page.navigate，不要用 /json/new（GET 无效）
        if cmd(5, "Page.navigate", {"url": args.url}) is None:
            print("FAIL: Page.navigate 无响应")
            return 2

        print("等待 %d 秒…" % args.wait)
        time.sleep(args.wait)

        expr = r"""
        (function(){
          var o = {};
          var imgs = document.querySelectorAll('img.app-mini-icon');
          o.iconImgs = imgs.length;
          var ok = 0, bad = 0, notStarted = 0;
          for (var i = 0; i < imgs.length; i++) {
            var x = imgs[i];
            if (x.complete && x.naturalWidth > 0) ok++;
            else if (x.complete) bad++;
            else notStarted++;
          }
          o.iconOk = ok; o.iconBad = bad; o.iconNotStarted = notStarted;
          o.placeholders = document.querySelectorAll('.app-icon-ph').length;
          o.badges = document.querySelectorAll(
            '.app-genre-badge,.app-country-badge,.app-paid-badge,.app-price-badge').length;
          var mz = 0;
          var all = document.querySelectorAll('img');
          for (var j = 0; j < all.length; j++) {
            if ((all[j].getAttribute('src')||'').indexOf('mzstatic') >= 0) mz++;
          }
          o.mzstaticImgs = mz;
          o.dupIcons = (function(){
            var n = 0;
            var ls = document.querySelectorAll('a[href*="appid/"]');
            for (var k = 0; k < ls.length; k++) {
              var c = ls[k].querySelectorAll('.app-icon-ph,img.app-mini-icon').length;
              if (c > 1) n++;
            }
            return n;
          })();
          var m = performance.getEntriesByType('resource').filter(function(e){
            return e.name.indexOf('app_media') >= 0; })[0];
          o.mediaTransfer = m ? m.transferSize : null;
          o.mediaDurationMs = m ? Math.round(m.duration) : null;
          o.title = document.title;
          return JSON.stringify(o);
        })()
        """
        r = cmd(6, "Runtime.evaluate",
                {"expression": expr, "returnByValue": True})
        res = (r or {}).get("result") or {}
        # 🔴 铁律：断言前先查 exceptionDetails
        if res.get("exceptionDetails"):
            print("FAIL: JS 异常 →", json.dumps(
                res["exceptionDetails"], ensure_ascii=False)[:500])
            return 2
        val = res.get("result", {}).get("value")
        if not val:
            print("FAIL: 探针无返回值（脚本可能没执行）")
            return 2
        d = json.loads(val)

        print("=== 媒体渲染实测 ===")
        print("  页面标题        :", d.get("title"))
        print("  媒体库传输      : %s bytes / %s ms" % (
            d.get("mediaTransfer"), d.get("mediaDurationMs")))
        print("  图标 img       : %s（已加载 %s / 失败 %s / 未开始 %s）" % (
            d.get("iconImgs"), d.get("iconOk"),
            d.get("iconBad"), d.get("iconNotStarted")))
        print("  mzstatic img   :", d.get("mzstaticImgs"))
        print("  占位块         :", d.get("placeholders"))
        print("  徽章总数       :", d.get("badges"))
        print("  图标重复的元素 :", d.get("dupIcons"))
        print()
        ok = (d.get("iconImgs") or 0) > 0 and (d.get("dupIcons") or 0) == 0
        print("  ", "✅ 通过（图标已就位且无重复）" if ok
              else "❌ 有问题")

        if args.shot:
            import base64
            shot = cmd(7, "Page.captureScreenshot", {"format": "png"})
            data = (shot or {}).get("result", {}).get("data")
            if data:
                with open(args.shot, "wb") as f:
                    f.write(base64.b64decode(data))
                print("  截图已存:", args.shot)
        ws.close()
        return 0 if ok else 1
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
