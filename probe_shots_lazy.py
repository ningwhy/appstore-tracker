"""probe_shots_lazy.py —— 验证截图懒加载：首屏不拉 app_shots.json，hover 才拉。"""
from __future__ import annotations
import argparse, json, os, subprocess, sys, time, urllib.request

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

BEFORE = r"""
(function(){
  var o={};
  var res=performance.getEntriesByType('resource');
  o.shotsLoaded=res.some(function(e){return e.name.indexOf('app_shots')>=0;});
  o.mediaLoaded=res.some(function(e){return e.name.indexOf('app_media')>=0;});
  var m=res.filter(function(e){return e.name.indexOf('app_media')>=0;})[0];
  o.mediaBytes=m?m.transferSize:null;
  o.mediaMs=m?Math.round(m.duration):null;
  o.icons=document.querySelectorAll('img.app-mini-icon').length;
  o.ph=document.querySelectorAll('.app-icon-ph').length;
  o.tipExists=!!document.querySelector('.shotrow, .shotempty');
  return JSON.stringify(o);
})()
"""

# 🔴 12-04 踩坑：app_hover.js 绑的是 **mouseenter**（不冒泡），
#    用 dispatchEvent(new MouseEvent('mouseover')) 不会触发。
#    改用 CDP 原生 Input.dispatchMouseEvent（真实鼠标移动，浏览器自己派发 mouseenter）。
HOVER = r"""
(function(){
  var a=document.querySelector('a[href*="appid/"]');
  if(!a) return JSON.stringify({err:'no app link'});
  a.scrollIntoView({block:'center'});
  var r=a.getBoundingClientRect();
  return JSON.stringify({
    name:a.getAttribute('data-appname')||a.textContent.slice(0,30),
    x:Math.round(r.left+r.width/2), y:Math.round(r.top+r.height/2)
  });
})()
"""

AFTER = r"""
(function(){
  var o={};
  var res=performance.getEntriesByType('resource');
  o.shotsLoaded=res.some(function(e){return e.name.indexOf('app_shots')>=0;});
  var s=res.filter(function(e){return e.name.indexOf('app_shots')>=0;})[0];
  o.shotsBytes=s?s.transferSize:null;
  o.shotsMs=s?Math.round(s.duration):null;
  o.shotImgs=document.querySelectorAll('img.shot').length;
  o.shotRow=!!document.querySelector('.shotrow');
  o.shotEmpty=!!document.querySelector('.shotempty');
  o.tipText=(function(){
    var t=document.querySelector('.shotrow,.shotempty');
    return t?(t.parentElement.textContent||'').slice(0,80):null;})();
  return JSON.stringify(o);
})()
"""


def wait_cdp(port, timeout=25):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/json/version" % port, timeout=2) as r:
                return json.loads(r.read())
        except Exception:
            time.sleep(0.4)
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="https://opening.yan.pub/true_opportunity.html")
    ap.add_argument("--port", type=int, default=9262)
    ap.add_argument("--wait", type=int, default=12)
    args = ap.parse_args()
    if not os.path.exists(CHROME):
        print("SKIP 无 Chrome"); return 3
    try:
        import websocket
    except ImportError:
        print("SKIP 缺 websocket-client"); return 3

    profile = "/tmp/_psl_%d" % args.port
    subprocess.run(["rm", "-rf", profile], check=False)
    proc = subprocess.Popen([
        CHROME, "--headless=new", "--no-sandbox", "--disable-setuid-sandbox",
        "--disable-features=RendererCodeIntegrity",
        "--remote-debugging-port=%d" % args.port,
        "--user-data-dir=%s" % profile,
        "--window-size=1440,900", "about:blank",
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        if not wait_cdp(args.port):
            print("FAIL CDP"); return 2
        with urllib.request.urlopen("http://127.0.0.1:%d/json/list" % args.port, timeout=10) as r:
            tg = json.loads(r.read())
        pg = next((t for t in tg if t.get("type") == "page"), None)
        ws = websocket.create_connection(pg["webSocketDebuggerUrl"], timeout=120)
        mid = [0]

        def cmd(method, params=None, timeout=120):
            mid[0] += 1; my = mid[0]
            ws.send(json.dumps({"id": my, "method": method, "params": params or {}}))
            dl = time.time() + timeout
            while time.time() < dl:
                ws.settimeout(max(1, int(dl - time.time())))
                try:
                    m = json.loads(ws.recv())
                except Exception:
                    continue
                if m.get("id") == my:
                    return m
            return None

        def ev(expr):
            r = cmd("Runtime.evaluate", {"expression": expr, "returnByValue": True})
            res = (r or {}).get("result") or {}
            if res.get("exceptionDetails"):
                return None, "JS异常: " + json.dumps(res["exceptionDetails"], ensure_ascii=False)[:300]
            return res.get("result", {}).get("value"), None

        cmd("Page.enable"); cmd("Runtime.enable"); cmd("Network.enable")
        cmd("Network.setCacheDisabled", {"cacheDisabled": True})
        cmd("Emulation.setDeviceMetricsOverride",
            {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False})
        cmd("Page.navigate", {"url": args.url})
        time.sleep(args.wait)

        v, err = ev(BEFORE)
        if err:
            print("FAIL", err); return 2
        b = json.loads(v)
        print("=== hover 前（首屏）===")
        print("  app_media 已加载 :", b["mediaLoaded"], "(%s B / %s ms)" % (b["mediaBytes"], b["mediaMs"]))
        print("  app_shots 已加载 :", b["shotsLoaded"], "← 应为 false")
        print("  图标 img         :", b["icons"], "· 占位块:", b["ph"])
        print("  截图浮层存在     :", b["tipExists"], "← 应为 false")

        h, err = ev(HOVER)
        if err:
            print("FAIL", err); return 2
        hv = json.loads(h)
        print()
        print("=== 触发 hover（CDP 原生鼠标移动）===")
        print("  ", hv)
        if hv.get("err"):
            print("FAIL", hv["err"]); return 2
        # 🔴 Input.dispatchMouseEvent 才能触发 mouseenter
        cmd("Input.dispatchMouseEvent",
            {"type": "mouseMoved", "x": hv["x"], "y": hv["y"]})
        time.sleep(8)

        v2, err2 = ev(AFTER)
        if err2:
            print("FAIL", err2); return 2
        a = json.loads(v2)
        print()
        print("=== hover 后 ===")
        print("  app_shots 已加载 :", a["shotsLoaded"], "(%s B / %s ms)" % (a["shotsBytes"], a["shotsMs"]))
        print("  截图 img 数      :", a["shotImgs"])
        print("  截图行存在       :", a["shotRow"])
        print("  无截图提示       :", a["shotEmpty"])
        print("  浮层文本         :", a["tipText"])

        ok = (not b["shotsLoaded"]) and b["mediaLoaded"] and a["shotsLoaded"]
        print()
        print("=== 判定 ===")
        print("  ", "✅ 懒加载正常：首屏不拉截图，hover 才拉" if ok else "❌ 有问题")
        return 0 if ok else 1
    finally:
        try:
            proc.terminate(); proc.wait(timeout=8)
        except Exception:
            try: proc.kill()
            except Exception: pass
        subprocess.run(["rm", "-rf", profile], check=False)


if __name__ == "__main__":
    sys.exit(main())
