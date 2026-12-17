"""CDP 验收：早期机会页双轨（新冒头 / 已验证）。真浏览器，不靠 grep HTML。"""
import json, time, urllib.request, sys, subprocess, atexit

URL = "https://opening.yan.pub/early_opportunity.html"
# 🔴 CDP 铁律：--noproxy 必须写成 `--noproxy=*`（空格形式会被当成第二个 URL target，
#    headless 直接拒绝启动）；--no-sandbox 在受限环境下必需。
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
PORT = 9335
_proc = subprocess.Popen([
    CHROME, "--headless=new", "--no-sandbox", "--disable-gpu", "--no-first-run",
    "--no-default-browser-check", "--user-data-dir=/tmp/chrome_probe_newly_self",
    "--remote-debugging-port=%d" % PORT, "--window-size=1440,1000",
    "--noproxy=*", "about:blank",
], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
atexit.register(lambda: _proc.terminate())

def http(path):
    return json.load(urllib.request.urlopen("http://127.0.0.1:%d%s" % (PORT, path),
                                            timeout=5))

target = None
for _ in range(40):
    try:
        tabs = http("/json/list")
        target = next((t for t in tabs if t.get("type") == "page"), None)
        if target:
            break
    except Exception:
        pass
    time.sleep(0.25)
assert target, "Chrome CDP 未就绪"

import websocket
ws = websocket.create_connection(target["webSocketDebuggerUrl"], timeout=30,
                                 suppress_origin=True)
_seq = [0]
def cmd(method, params=None):
    _seq[0] += 1
    mid = _seq[0]
    ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
    while True:
        msg = json.loads(ws.recv())
        if msg.get("id") == mid:
            if "error" in msg:
                raise RuntimeError(msg["error"])
            return msg.get("result", {})

def ev(expr):
    r = cmd("Runtime.evaluate", {"expression": expr, "returnByValue": True,
                                 "awaitPromise": True})
    if "exceptionDetails" in r:
        raise RuntimeError(r["exceptionDetails"].get("text", "eval error"))
    return r.get("result", {}).get("value")

cmd("Runtime.enable")
cmd("Page.enable")
cmd("Page.navigate", {"url": URL})
for _ in range(80):
    try:
        if ev("typeof DATA!=='undefined' && DATA && document.querySelectorAll('.app').length>0"):
            break
    except Exception:
        pass
    time.sleep(0.25)
else:
    raise RuntimeError("页面未加载出卡片")

checks = []
def check(name, got, want):
    ok = got == want
    checks.append((name, ok, got, want))
    print("%s %-42s got=%s want=%s" % ("PASS" if ok else "FAIL", name, got, want))

D = ev("JSON.stringify({ng:(DATA.newly_game||[]).length,nn:(DATA.newly_nongame||[]).length,"
      "eg:(DATA.early_game||[]).length,en:(DATA.early_nongame||[]).length,"
      "nfirst:(DATA.newly_nongame||[])[0]&&(DATA.newly_nongame||[])[0].name,"
      "efirst:(DATA.early_nongame||[])[0]&&(DATA.early_nongame||[])[0].name,"
      "ngfirst:(DATA.newly_game||[])[0]&&(DATA.newly_game||[])[0].name})")
D = json.loads(D)
print("data:", D)

check("默认轨 = 新冒头", ev("curTrack"), "newly")
check("轨道按钮数", ev("document.querySelectorAll('#tracks .track').length"), 2)
check("默认高亮第一个轨道", ev("document.querySelector('#tracks .track').dataset.k"), "newly")
check("轨道说明披露固化根因", ev("document.getElementById('tracknote').textContent.indexOf('9/10')>=0"), True)
check("默认非游戏卡数", ev("document.querySelectorAll('#grid .app').length"), D["nn"])
check("默认首卡 = 新轨首卡", ev("document.querySelector('#grid .app a[data-appname]').getAttribute('data-appname')"), D["nfirst"])
check("延迟筛选 chip 用当前轨计数",
      ev("document.querySelector('#dfilter .dchip[data-d=all]').textContent.indexOf('%d')>=0" % D["nn"]), True)

# 切到已验证早期
ev("document.querySelector('#tracks .track[data-k=verified]').click()")
check("切轨后 curTrack", ev("curTrack"), "verified")
check("已验证轨卡数", ev("document.querySelectorAll('#grid .app').length"), D["en"])
check("已验证轨首卡", ev("document.querySelector('#grid .app a[data-appname]').getAttribute('data-appname')"), D["efirst"])
check("切轨后高亮", ev("document.querySelector('#tracks .track.on').dataset.k"), "verified")
check("切轨后 chip 计数同步",
      ev("document.querySelector('#dfilter .dchip[data-d=all]').textContent.indexOf('%d')>=0" % D["en"]), True)

# 切回新冒头
ev("document.querySelector('#tracks .track[data-k=newly]').click()")
check("回切新轨卡数", ev("document.querySelectorAll('#grid .app').length"), D["nn"])
check("回切首卡", ev("document.querySelector('#grid .app a[data-appname]').getAttribute('data-appname')"), D["nfirst"])

# 分类 tab
ev("document.querySelector('.tab[data-t=game]').click()")
check("新轨游戏卡数", ev("document.querySelectorAll('#grid .app').length"), D["ng"])
check("新轨游戏首卡", ev("document.querySelector('#grid .app a[data-appname]').getAttribute('data-appname')"), D["ngfirst"])
check("分类 tab 保持当前轨", ev("curTrack"), "newly")

# 延迟筛选重置验证：切轨后 filter 归 all
ev("document.querySelector('#dfilter .dchip[data-d=early]').click();"
   "document.querySelector('#tracks .track[data-k=verified]').click()")
check("切轨重置延迟筛选", ev("window.__dFilter"), "all")

bad = [x for x in checks if not x[1]]
print("\n%d/%d PASS" % (len(checks) - len(bad), len(checks)))
if bad:
    sys.exit(1)
