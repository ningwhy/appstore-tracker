# -*- coding: utf-8 -*-
"""CDP 验收：行动台榜型切换交互 + 壁垒标注 + 布局。"""
import json, os, socket, subprocess, sys, time, urllib.request, base64, struct

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
PORT = 9361
URL = "https://opening.yan.pub/index.html"
proc = subprocess.Popen([CHROME, "--headless=new", "--no-sandbox",
    "--disable-setuid-sandbox", "--disable-features=RendererCodeIntegrity",
    "--disable-gpu", f"--remote-debugging-port={PORT}",
    "--window-size=1440,900", "--user-data-dir=/tmp/cdp_tabs", "about:blank"],
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(2.5)

def http(p):
    return urllib.request.urlopen(f"http://127.0.0.1:{PORT}{p}", timeout=10).read()

try:
    tg = json.loads(http("/json/list"))
    ws = [t for t in tg if t.get("type") == "page"][0]["webSocketDebuggerUrl"]
except Exception as e:
    print("SKIP", e); proc.terminate(); sys.exit(0)

sock = socket.create_connection(("127.0.0.1", PORT), timeout=10)
key = base64.b64encode(os.urandom(16)).decode()
sock.sendall((f"GET {ws.split('127.0.0.1:%d' % PORT)[1]} HTTP/1.1\r\n"
   f"Host: 127.0.0.1:{PORT}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
   f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
buf = b""
while b"\r\n\r\n" not in buf: buf += sock.recv(4096)

def send(o):
    d = json.dumps(o).encode(); m = os.urandom(4); n = len(d)
    if n < 126: h = struct.pack("!BB", 0x81, 0x80 | n)
    elif n < 65536: h = struct.pack("!BBH", 0x81, 0x80 | 126, n)
    else: h = struct.pack("!BBQ", 0x81, 0x80 | 127, n)
    sock.sendall(h + m + bytes(b ^ m[i % 4] for i, b in enumerate(d)))

def recv(w, t=90):
    sock.settimeout(t); end = time.time() + t
    while time.time() < end:
        hh = sock.recv(2)
        if len(hh) < 2: continue
        ln = hh[1] & 0x7F
        if ln == 126: ln = struct.unpack("!H", sock.recv(2))[0]
        elif ln == 127: ln = struct.unpack("!Q", sock.recv(8))[0]
        p = b""
        while len(p) < ln:
            c = sock.recv(min(65536, ln - len(p)))
            if not c: break
            p += c
        try: mm = json.loads(p)
        except Exception: continue
        if mm.get("id") == w: return mm
    return None

def cmd(m, p=None, t=90):
    i = int(time.time() * 1000) % 1000000000
    send({"id": i, "method": m, "params": p or {}}); return recv(i, t)

def ev(js, t=90):
    m = cmd("Runtime.evaluate", {"expression": js, "returnByValue": True,
                                 "awaitPromise": True}, t)
    if not m: return None, "no response"
    if "exceptionDetails" in m.get("result", {}):
        return None, json.dumps(m["result"]["exceptionDetails"])[:500]
    v = m.get("result", {}).get("result", {}).get("value")
    if not v: return None, None
    try:
        return json.loads(v), None
    except Exception:
        return v, None

cmd("Page.enable"); cmd("Runtime.enable")
cmd("Emulation.setDeviceMetricsOverride",
    {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False})
cmd("Page.navigate", {"url": URL})

STATE = r"""
(function(){
  function vis(el){ return !!el && !el.hidden && getComputedStyle(el).display!=='none'; }
  var desk=document.getElementById('desk');
  var out={
    tabs:[], views:{}, active:null,
    cards:{paid:0,free:0,grossing:0},
    barrier:0, blocked:0, firstStep:0, empty:0,
    deskTop:desk?Math.round(desk.getBoundingClientRect().top+window.scrollY):null
  };
  var bs=desk?desk.querySelectorAll('[data-ct]'):[];
  for(var i=0;i<bs.length;i++){
    out.tabs.push({t:bs[i].getAttribute('data-ct'),
      label:bs[i].textContent.trim().replace(/\s+/g,' '),
      active:bs[i].classList.contains('active'),
      pressed:bs[i].getAttribute('aria-pressed')});
    if(bs[i].classList.contains('active')) out.active=bs[i].getAttribute('data-ct');
  }
  var vs=desk?desk.querySelectorAll('[data-cview]'):[];
  for(var j=0;j<vs.length;j++){
    var t=vs[j].getAttribute('data-cview');
    out.views[t]=vis(vs[j]);
  }
  var cs=desk?desk.querySelectorAll('article.acard'):[];
  for(var k=0;k<cs.length;k++){
    var ct=cs[k].getAttribute('data-chart');
    if(ct && out.cards[ct]!==undefined) out.cards[ct]++;
  }
  out.barrier=desk?desk.querySelectorAll('.abarrier').length:0;
  out.blocked=desk?desk.querySelectorAll('.anotable').length:0;
  out.firstStep=desk?desk.querySelectorAll('.astep').length:0;
  out.empty=desk?desk.querySelectorAll('.cempty').length:0;
  out.bound=desk?desk.dataset.tabBound:null;
  return JSON.stringify(out);
})()
"""

got = None
for _ in range(40):
    time.sleep(1.5)
    v, err = ev(STATE)
    if err:
        print("JS ERR:", err); break
    if v and v.get("active"): got = v; break

print("=== 默认状态 ===")
print(json.dumps(got, ensure_ascii=False, indent=1) if got else "未取到")

PASS = FAIL = 0
def chk(name, cond, extra=""):
    global PASS, FAIL
    if cond: PASS += 1; print("  ok   %s %s" % (name, extra))
    else: FAIL += 1; print("  FAIL %s %s" % (name, extra))

if not got:
    print("无法继续"); sys.exit(1)

print("\n=== 默认断言 ===")
chk("3 个榜型按钮", len(got["tabs"]) == 3, str([t["label"] for t in got["tabs"]]))
chk("默认付费 active", got["active"] == "paid")
chk("付费视图可见", got["views"].get("paid") is True)
chk("免费视图隐藏", got["views"].get("free") is False)
chk("畅销视图隐藏", got["views"].get("grossing") is False)
chk("付费卡 8", got["cards"]["paid"] == 8, str(got["cards"]))
chk("免费卡 1", got["cards"]["free"] == 1)
chk("免费卡有壁垒标注", got["barrier"] == 1)
chk("免费卡标非可动手", got["blocked"] == 1)
chk("无畅销卡", got["cards"]["grossing"] == 0)
chk("事件已委托(不逐卡)", got["bound"] == "1")
NOTE = "(function(){var n=document.querySelector('[data-cnote]');return n?n.textContent.trim().slice(0,60):'';})()"
note0, _ = ev(NOTE)
chk("默认说明=付费口径", "付费榜" in (note0 or ""), "(%s)" % note0)

# ── 点击免费 ──
CLICK = "(function(){var b=document.querySelector('[data-ct=\"free\"]');if(!b)return 'no btn';b.click();return 'ok';})()"
v, err = ev(CLICK)
print("\n=== 点击「免费榜」===", v, err or "")
st, err = ev(STATE)
print(json.dumps(st, ensure_ascii=False, indent=1))
chk("切换到免费 active", st.get("active") == "free")
chk("免费视图可见", st.get("views", {}).get("free") is True)
chk("付费视图隐藏", st.get("views", {}).get("paid") is False)
chk("aria-pressed 同步",
    [t["pressed"] for t in st.get("tabs", [])] == ["false", "true", "false"])
# 免费视图里不应出现「第一步验证」；付费的隐藏但 DOM 里仍有 8 个 —— 按可见性判断
JS_FREE = r"""
(function(){
  var v=document.querySelector('[data-cview="free"]');
  if(!v) return JSON.stringify({err:'no view'});
  var r=v.querySelector('.arank'), a=v.querySelector('.aname'),
      b=v.querySelector('.abarrier'), n=v.querySelector('.anotable'),
      s=v.querySelector('.astep'), m=v.querySelectorAll('.am'),
      ys=Array.prototype.map.call(m,function(e){return Math.round(e.getBoundingClientRect().y)});
  return JSON.stringify({
    rank:r?r.textContent:null, name:a?a.getAttribute('data-appname'):null,
    barrier:b?b.textContent.trim():null, note:n?n.textContent.trim():null,
    hasFirstStep:!!s, amCount:m.length,
    amSameRow:ys.length?ys.every(function(x){return x===ys[0]}):false
  });
})()
"""
d, err = ev(JS_FREE)
print("免费卡详情:", json.dumps(d, ensure_ascii=False))
chk("免费卡无第一步验证", d and d.get("hasFirstStep") is False)
chk("免费卡壁垒=大厂/平台", d and "大厂" in (d.get("barrier") or ""))
chk("免费卡 4 指标同排", d and d.get("amCount") == 4 and d.get("amSameRow"))
note1, _ = ev(NOTE)
chk("说明条随免费切换", "规模壁垒" in (note1 or "") and "做不了" in (note1 or ""),
    "(%s)" % note1)

# ── 点击畅销 ──
CLICK2 = "(function(){var b=document.querySelector('[data-ct=\"grossing\"]');if(!b)return 'no btn';b.click();return 'ok';})()"
ev(CLICK2)
st, _ = ev(STATE)
print("\n=== 点击「畅销榜」===", json.dumps(st, ensure_ascii=False))
chk("切换到畅销 active", st.get("active") == "grossing")
chk("畅销视图可见", st.get("views", {}).get("grossing") is True)
chk("畅销空态显示", st.get("empty") == 1, "(实测 %s)" % st.get("empty"))

# ── 点回付费 ──
CLICK3 = "(function(){var b=document.querySelector('[data-ct=\"paid\"]');if(!b)return 'no btn';b.click();return 'ok';})()"
ev(CLICK3)
st, _ = ev(STATE)
print("\n=== 点回「付费榜」===", json.dumps(st, ensure_ascii=False))
chk("回切付费 active", st.get("active") == "paid")
chk("付费视图恢复可见", st.get("views", {}).get("paid") is True)

shot = cmd("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False}, 90)
if shot and "data" in shot.get("result", {}):
    open("/tmp/tabs_shot.png", "wb").write(base64.b64decode(shot["result"]["data"]))
    print("\n截图 /tmp/tabs_shot.png")

print("\n结果: PASS=%d FAIL=%d" % (PASS, FAIL))
sock.close(); proc.terminate()
sys.exit(0 if FAIL == 0 else 1)
