# -*- coding: utf-8 -*-
"""CDP 验收：首页分组导航 20 个链接全部可达 + 两个锚点真实跳转定位。"""
import json, os, socket, subprocess, sys, time, urllib.request, base64, struct

CHROME = None
for c in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
          "/Applications/Chromium.app/Contents/MacOS/Chromium"):
    if os.path.exists(c):
        CHROME = c; break
if not CHROME:
    print("SKIP: 本机无 Chrome"); sys.exit(0)

PORT = 9335
URL = "https://opening.yan.pub/index.html"
proc = subprocess.Popen([CHROME, "--headless=new", "--no-sandbox",
    "--disable-setuid-sandbox", "--disable-features=RendererCodeIntegrity",
    "--disable-gpu", f"--remote-debugging-port={PORT}",
    "--window-size=1440,900", "--user-data-dir=/tmp/cdp_deadlink",
    "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(2.5)

def http(path):
    return urllib.request.urlopen(f"http://127.0.0.1:{PORT}{path}", timeout=10).read()

try:
    tg = json.loads(http("/json/list"))
    page = [t for t in tg if t.get("type") == "page"][0]
    ws_url = page["webSocketDebuggerUrl"]
except Exception as e:
    print("SKIP: 无法取 target %r" % e); proc.terminate(); sys.exit(0)

sock = socket.create_connection(("127.0.0.1", PORT), timeout=10)
key = base64.b64encode(os.urandom(16)).decode()
req = (f"GET {ws_url.split('127.0.0.1:%d' % PORT)[1]} HTTP/1.1\r\n"
       f"Host: 127.0.0.1:{PORT}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
       f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
sock.sendall(req.encode())
buf = b""
while b"\r\n\r\n" not in buf:
    buf += sock.recv(4096)

def send(obj):
    data = json.dumps(obj).encode()
    mask = os.urandom(4)
    n = len(data)
    if n < 126:
        hdr = struct.pack("!BB", 0x81, 0x80 | n)
    elif n < 65536:
        hdr = struct.pack("!BBH", 0x81, 0x80 | 126, n)
    else:
        hdr = struct.pack("!BBQ", 0x81, 0x80 | 127, n)
    sock.sendall(hdr + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

def recv_until_id(want, timeout=60):
    sock.settimeout(timeout)
    end = time.time() + timeout
    while time.time() < end:
        h = sock.recv(2)
        if len(h) < 2: continue
        ln = h[1] & 0x7F
        if ln == 126: ln = struct.unpack("!H", sock.recv(2))[0]
        elif ln == 127: ln = struct.unpack("!Q", sock.recv(8))[0]
        payload = b""
        while len(payload) < ln:
            chunk = sock.recv(min(65536, ln - len(payload)))
            if not chunk: break
            payload += chunk
        try:
            m = json.loads(payload)
        except Exception:
            continue
        if m.get("id") == want:
            return m
    return None

def cmd(method, params=None, timeout=60):
    _id = int(time.time() * 1000) % 1000000000
    send({"id": _id, "method": method, "params": params or {}})
    return recv_until_id(_id, timeout)

def ev(js, timeout=90):
    m = cmd("Runtime.evaluate", {"expression": js, "returnByValue": True,
                                 "awaitPromise": True}, timeout)
    if not m: return None, "no response"
    if "exceptionDetails" in m.get("result", {}):
        return None, json.dumps(m["result"]["exceptionDetails"])[:500]
    return m.get("result", {}).get("result", {}).get("value"), None

cmd("Page.enable"); cmd("Runtime.enable")
cmd("Emulation.setDeviceMetricsOverride",
    {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False})
cmd("Page.navigate", {"url": URL})

# 等页面稳定
got = None
for i in range(40):
    time.sleep(1.5)
    v, err = ev("(function(){var d=document.querySelector('section.desk');"
                "return d?String(document.querySelectorAll('article.acard').length):''})()")
    if err: print("JS 异常:", err); break
    if v and v != "0":
        got = v; break

print("=== 卡片数 =", got, "===\n")

# ① 20 个链接逐个真实 fetch
JS_LINKS = r"""
(async function(){
  var out = [];
  var items = document.querySelectorAll('a.gitem');
  for (var i = 0; i < items.length; i++) {
    var a = items[i];
    var href = a.getAttribute('href');
    var file = href.split('#')[0];
    var hash = href.indexOf('#') >= 0 ? href.split('#')[1] : '';
    var status = null, err = null;
    if (file === '' || file === 'index.html') {
      status = 'self';
    } else {
      try {
        var r = await fetch(file, {method:'GET', cache:'no-store'});
        status = r.status;
      } catch(e) { err = String(e); }
    }
    var anchorOk = null;
    if (hash) {
      anchorOk = !!document.getElementById(hash);
    }
    out.push({href: href, name: (a.querySelector('.gn')||{}).textContent,
              status: status, err: err, hash: hash, anchorOk: anchorOk});
  }
  return JSON.stringify(out);
})()
"""
v, err = ev(JS_LINKS, 120)
if err:
    print("JS_LINKS 异常:", err)
    rows = []
else:
    rows = json.loads(v)

print("=== 链接可达性 ===")
PASS = FAIL = 0
def chk(name, cond, extra=""):
    global PASS, FAIL
    if cond: PASS += 1; print("  ok   %s %s" % (name, extra))
    else: FAIL += 1; print("  FAIL %s %s" % (name, extra))

bad = []
for r in rows:
    st = r.get("status")
    ok = (st == 200 or st == "self")
    anch = r.get("anchorOk")
    anch_ok = (anch is None) or (anch is True)
    line = "%-46s status=%s%s" % (r["href"], st,
        (" anchor=%s" % anch) if anch is not None else "")
    if ok and anch_ok:
        print("  ok   %s" % line)
    else:
        bad.append(r); print("  FAIL %s  err=%s" % (line, r.get("err")))

print("\n=== 汇总断言 ===")
chk("链接总数 = 20", len(rows) == 20, "(实测 %d)" % len(rows))
chk("无死链", len(bad) == 0, "(死链 %d)" % len(bad))
chk("存在 index.html#desk 锚点链接",
    any(r["href"] == "index.html#desk" for r in rows))
chk("存在 index.html#dp-sel 锚点链接",
    any(r["href"] == "index.html#dp-sel" for r in rows))
chk("actionable_opportunity.html 已清除",
    not any("actionable_opportunity.html" in r["href"] for r in rows))
chk("index.html#archive 已清除",
    not any("#archive" in r["href"] for r in rows))

# ② 锚点真实跳转定位
print("\n=== 锚点跳转实测 ===")
for anchor in ("desk", "dp-sel"):
    v, err = ev(r"""
    (function(){
      var el = document.getElementById('%s');
      if (!el) return JSON.stringify({found:false});
      var before = window.scrollY;
      el.scrollIntoView();
      var r = el.getBoundingClientRect();
      return JSON.stringify({found:true, scrollBefore: Math.round(before),
        scrollAfter: Math.round(window.scrollY),
        topInView: Math.round(r.top), visible: r.height > 0});
    })()
    """ % anchor)
    if err:
        chk("锚点 #%s 可定位" % anchor, False, err); continue
    d = json.loads(v)
    chk("锚点 #%s 存在且可见" % anchor,
        d.get("found") and d.get("visible"),
        "(scroll %s -> %s, top=%s)" % (d.get("scrollBefore"),
                                       d.get("scrollAfter"), d.get("topInView")))

# ③ 行动台完整性回归
v, err = ev(r"""
(function(){
  var d=document.querySelector('section.desk');
  return JSON.stringify({
    deskId: d ? d.id : null,
    cards: document.querySelectorAll('article.acard').length,
    paidCards: document.querySelectorAll('article.acard[data-chart="paid"]').length,
    freeCards: document.querySelectorAll('article.acard[data-chart="free"]').length,
    steps: document.querySelectorAll('div.astep').length,
    groups: document.querySelectorAll('div.ggroup').length,
    items: document.querySelectorAll('a.gitem').length,
    firstName: (document.querySelector('article.acard[data-chart="paid"] .aname')||{}).getAttribute
               ? document.querySelector('article.acard[data-chart="paid"] .aname').getAttribute('data-appname')
               : null,
    firstRank: (document.querySelector('.acard .arank')||{}).textContent,
    title: document.title
  });
})()
""")
if err:
    print("回归 JS 异常:", err)
else:
    d = json.loads(v)
    print("\n=== 行动台回归 ===")
    print(json.dumps(d, ensure_ascii=False, indent=1))
    chk("行动台 id=desk", d.get("deskId") == "desk", "(实测 %s)" % d.get("deskId"))
    chk("卡片数 ≥3", d.get("cards", 0) >= 3, "(实测 %s)" % d.get("cards"))
    # 🔴 免费/畅销卡故意没有 firstStep（标的是壁垒）→ 只验付费卡
    chk("每张付费卡有第一步验证", d.get("steps") == d.get("paidCards"),
        "(steps=%s paidCards=%s)" % (d.get("steps"), d.get("paidCards")))
    chk("免费卡独立计数", d.get("freeCards", 0) >= 1,
        "(实测 %s)" % d.get("freeCards"))
    chk("分组 4 组", d.get("groups") == 4, "(实测 %s)" % d.get("groups"))
    # 🔴 不能写死具体 App 名（数据日一变就假 FAIL）
    chk("首卡名称非空且非占位",
        bool((d.get("firstName") or "").strip())
        and (d.get("firstName") or "").strip() != "—",
        "(实测 %r)" % d.get("firstName"))

print("\n结果: PASS=%d FAIL=%d" % (PASS, FAIL))

shot = cmd("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False}, 60)
if shot and "result" in shot and "data" in shot["result"]:
    open("/tmp/deadlink_shot.png", "wb").write(base64.b64decode(shot["result"]["data"]))
    print("截图: /tmp/deadlink_shot.png")

sock.close(); proc.terminate()
sys.exit(0 if FAIL == 0 else 1)
