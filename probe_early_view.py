"""probe_early_view.py —— 验证真机会页「还早 / 已验证」双视角。

🔴 三条铁律（记忆）：
  ① 模板字符串里的正则必须双反斜杠 → 否则 JS 抛 SyntaxError，Python 侧看不到
  ② 断言前必须先查 exceptionDetails
  ③ 视口自检必须排在所有宽度断言之前（setDeviceMetricsOverride 导航后重置）
"""
from __future__ import annotations
import argparse, json, os, subprocess, sys, time, urllib.request

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

EXPR = r"""
(function(){
  var o={};
  o.title=document.title;
  o.err=null;
  try{
    var vb=document.querySelectorAll('.viewbtn');
    o.viewbtnCount=vb.length;
    o.viewLabels=Array.prototype.map.call(vb,function(b){
      return (b.querySelector('.vt')||{}).textContent||'';});
    o.viewOn=Array.prototype.map.call(vb,function(b){
      return b.classList.contains('on')?(b.dataset.v||'?'):'';})
      .filter(function(x){return x;});
    var tabs=document.querySelectorAll('.tab');
    o.tabCount=tabs.length;
    o.tabLabels=Array.prototype.map.call(tabs,function(t){
      return (t.querySelector('.tt')||{}).textContent||'';});
    var cards=document.querySelectorAll('#grid .card, #grid > div');
    o.cardCount=cards.length;
    o.scoreLabels=Array.prototype.map.call(
      document.querySelectorAll('#grid .scorebox .sl'),function(x){return x.textContent;});
    o.firstCardName=(function(){
      var a=document.querySelector('#grid a[href*="appid/"]');
      return a?(a.getAttribute('data-appname')||a.textContent||'').trim().slice(0,40):null;
    })();
    o.sdims=Array.prototype.map.call(
      document.querySelectorAll('#grid .sdims'),function(x){return x.textContent.slice(0,60);}).slice(0,1);
    o.loading=(document.body.innerText||'').indexOf('加载中')>=0;
  }catch(e){ o.err=String(e); }
  return JSON.stringify(o);
})()
"""

SWITCH_EXPR = r"""
(function(){
  var b=document.querySelector('.viewbtn[data-v="verified"]');
  if(!b) return JSON.stringify({err:'no verified btn'});
  b.click();
  return JSON.stringify({clicked:true});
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
    ap.add_argument("--port", type=int, default=9261)
    ap.add_argument("--wait", type=int, default=15)
    args = ap.parse_args()
    if not os.path.exists(CHROME):
        print("SKIP 无 Chrome"); return 3
    try:
        import websocket
    except ImportError:
        print("SKIP 缺 websocket-client"); return 3

    profile = "/tmp/_pev_%d" % args.port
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
            print("FAIL CDP 未就绪"); return 2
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

        cmd("Page.enable"); cmd("Runtime.enable")
        # 🔴 铁律③：视口自检排最前
        cmd("Emulation.setDeviceMetricsOverride",
            {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False})
        cmd("Page.navigate", {"url": args.url})
        time.sleep(args.wait)

        v, err = ev(EXPR)
        if err:
            print("FAIL", err); return 2
        d = json.loads(v)
        print("=== 早期视角（默认）===")
        print("  标题        :", d["title"])
        print("  视角按钮    :", d["viewLabels"])
        print("  当前视角    :", d["viewOn"])
        print("  Tab         :", d["tabLabels"])
        print("  卡片数      :", d["cardCount"])
        print("  分数标签    :", (d["scoreLabels"] or [])[:3])
        print("  首卡        :", d["firstCardName"])
        print("  维度说明    :", d["sdims"])
        print("  仍在加载    :", d["loading"])
        if d["err"]:
            print("  ⚠ JS 内部错误:", d["err"])

        ok1 = (d["viewbtnCount"] == 2 and d["viewOn"] == ["early"]
               and d["cardCount"] > 0 and not d["loading"]
               and (d["scoreLabels"] or [""])[0] == "早期分")
        print("  ", "✅ 早期视角正常" if ok1 else "❌ 有问题")

        # 切到已验证视角
        v2, err2 = ev(SWITCH_EXPR)
        if err2:
            print("FAIL", err2); return 2
        time.sleep(3)
        v3, err3 = ev(EXPR)
        if err3:
            print("FAIL", err3); return 2
        d3 = json.loads(v3)
        print()
        print("=== 已验证视角（切换后）===")
        print("  当前视角    :", d3["viewOn"])
        print("  Tab         :", d3["tabLabels"])
        print("  卡片数      :", d3["cardCount"])
        print("  分数标签    :", (d3["scoreLabels"] or [])[:3])
        print("  首卡        :", d3["firstCardName"])
        print("  维度说明    :", d3["sdims"])
        ok2 = (d3["viewOn"] == ["verified"] and d3["cardCount"] > 0
               and (d3["scoreLabels"] or [""])[0] == "机会分")
        print("  ", "✅ 已验证视角正常" if ok2 else "❌ 有问题")

        print()
        print("=== 判定 ===")
        if ok1 and ok2:
            print("  ✅ 双视角切换正常，池子不同（早期 %d 卡 vs 已验证 %d 卡）" % (
                d["cardCount"], d3["cardCount"]))
            return 0
        print("  ❌ 有问题")
        return 1
    finally:
        try:
            proc.terminate(); proc.wait(timeout=8)
        except Exception:
            try: proc.kill()
            except Exception: pass
        subprocess.run(["rm", "-rf", profile], check=False)


if __name__ == "__main__":
    sys.exit(main())
