"""CDP 验收：社媒页陈旧告警不再伪装成 1 天滞后。"""
import json, time, urllib.request, websocket, sys, subprocess, atexit

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
PORT = 9336
_proc = subprocess.Popen([
    CHROME, "--headless=new", "--no-sandbox", "--disable-gpu", "--no-first-run",
    "--no-default-browser-check", "--user-data-dir=/tmp/chrome_probe_social_self",
    "--remote-debugging-port=%d" % PORT, "--window-size=1440,1000",
    "--noproxy=*", "about:blank",
], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
atexit.register(lambda: _proc.terminate())

URL = "https://opening.yan.pub/social_breakout.html"
t = None
for _ in range(40):
    try:
        tabs = json.load(urllib.request.urlopen("http://127.0.0.1:%d/json/list" % PORT, timeout=2))
        t = next((x for x in tabs if x["type"] == "page"), None)
        if t:
            break
    except Exception:
        pass
    time.sleep(0.25)
assert t, "Chrome CDP 未就绪"
w = websocket.create_connection(t["webSocketDebuggerUrl"], timeout=30, suppress_origin=True)
n = [0]
def cmd(m, p=None):
    n[0] += 1
    i = n[0]
    w.send(json.dumps({"id": i, "method": m, "params": p or {}}))
    while True:
        r = json.loads(w.recv())
        if r.get("id") == i:
            if "error" in r:
                raise RuntimeError(r["error"])
            return r.get("result", {})
def ev(e):
    r = cmd("Runtime.evaluate", {"expression": e, "returnByValue": True})
    if "exceptionDetails" in r:
        raise RuntimeError(r["exceptionDetails"].get("text", "eval"))
    return r.get("result", {}).get("value")

cmd("Runtime.enable"); cmd("Page.enable")
cmd("Page.navigate", {"url": URL})
for _ in range(80):
    try:
        if ev("typeof DATA!=='undefined' && DATA && document.querySelectorAll('#grid .app').length>0"):
            break
    except Exception:
        pass
    time.sleep(0.25)
else:
    raise RuntimeError("页面未加载")

checks=[]
def ck(name, got, want):
    ok = got == want
    checks.append(ok)
    print("%s %-38s got=%s want=%s" % ("PASS" if ok else "FAIL", name, got, want))

ck("告警条可见", ev("getComputedStyle(document.getElementById('evwarn')).display!=='none'"), True)
ck("告警条为陈旧态", ev("document.getElementById('evwarn').classList.contains('ok')"), False)
ck("告警写明停更天数", ev("document.getElementById('evwarn').textContent.indexOf('停更 27 天')>=0"), True)
ck("告警写明本期可用 0 条", ev("document.getElementById('evwarn').textContent.indexOf('可用 0 条')>=0"), True)
ck("副标题显示证据日期", ev("document.getElementById('subtitle').textContent.indexOf('2026-11-20')>=0"), True)
ck("副标题不再写 4 条", ev("document.getElementById('subtitle').textContent.indexOf('社媒取证 4 条')<0"), True)
ck("时间轴写明不采信", ev("document.getElementById('tl').textContent.indexOf('本期不采信')>=0"), True)
ck("caveat 写明停更", ev("document.getElementById('caveat').textContent.indexOf('已停更')>=0"), True)
ck("KPI 取证数为 0", ev("Array.from(document.querySelectorAll('.kpi')).find(x=>x.textContent.indexOf('社媒已取证')>=0).querySelector('.v').textContent.trim()"), "0")
ck("榜单卡仍有内容", ev("document.querySelectorAll('#grid .app').length>0"), True)

bad = len(checks) - sum(checks)
print("\n%d/%d PASS" % (sum(checks), len(checks)))
sys.exit(1 if bad else 0)
