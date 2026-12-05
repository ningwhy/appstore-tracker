# -*- coding: utf-8 -*-
import json, os, socket, subprocess, sys, time, urllib.request, base64, struct
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
PORT = 9345
URL = "https://opening.yan.pub/index.html"
proc = subprocess.Popen([CHROME, "--headless=new", "--no-sandbox",
    "--disable-setuid-sandbox", "--disable-features=RendererCodeIntegrity",
    "--disable-gpu", f"--remote-debugging-port={PORT}",
    "--window-size=1440,900", "--user-data-dir=/tmp/cdp_badge", "about:blank"],
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(2.5)
def http(p): return urllib.request.urlopen(f"http://127.0.0.1:{PORT}{p}", timeout=10).read()
tg = json.loads(http("/json/list"))
ws_url = [t for t in tg if t.get("type")=="page"][0]["webSocketDebuggerUrl"]
sock = socket.create_connection(("127.0.0.1", PORT), timeout=10)
key = base64.b64encode(os.urandom(16)).decode()
sock.sendall((f"GET {ws_url.split('127.0.0.1:%d'%PORT)[1]} HTTP/1.1\r\n"
  f"Host: 127.0.0.1:{PORT}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
  f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
buf=b""
while b"\r\n\r\n" not in buf: buf += sock.recv(4096)
def send(o):
    d=json.dumps(o).encode(); m=os.urandom(4); n=len(d)
    if n<126: h=struct.pack("!BB",0x81,0x80|n)
    elif n<65536: h=struct.pack("!BBH",0x81,0x80|126,n)
    else: h=struct.pack("!BBQ",0x81,0x80|127,n)
    sock.sendall(h+m+bytes(b^m[i%4] for i,b in enumerate(d)))
def recv(w,t=60):
    sock.settimeout(t); end=time.time()+t
    while time.time()<end:
        hh=sock.recv(2)
        if len(hh)<2: continue
        ln=hh[1]&0x7F
        if ln==126: ln=struct.unpack("!H",sock.recv(2))[0]
        elif ln==127: ln=struct.unpack("!Q",sock.recv(8))[0]
        p=b""
        while len(p)<ln:
            c=sock.recv(min(65536,ln-len(p)))
            if not c: break
            p+=c
        try: mm=json.loads(p)
        except: continue
        if mm.get("id")==w: return mm
    return None
def cmd(m,p=None,t=60):
    i=int(time.time()*1000)%1000000000
    send({"id":i,"method":m,"params":p or {}}); return recv(i,t)
def ev(js,t=90):
    m=cmd("Runtime.evaluate",{"expression":js,"returnByValue":True,"awaitPromise":True},t)
    if not m: return None
    if "exceptionDetails" in m.get("result",{}): return {"ERR":json.dumps(m["result"]["exceptionDetails"])[:400]}
    v=m.get("result",{}).get("result",{}).get("value")
    return json.loads(v) if v else None
cmd("Page.enable"); cmd("Runtime.enable")
cmd("Emulation.setDeviceMetricsOverride",{"width":1440,"height":900,"deviceScaleFactor":2,"mobile":False})
cmd("Page.navigate",{"url":URL})
time.sleep(9)
JS = r"""
(function(){
  var out=[];
  var cards=document.querySelectorAll('section.desk article.acard');
  for(var i=0;i<cards.length;i++){
    var c=cards[i];
    var nm=c.querySelector('.aname');
    var fr=c.querySelector('.afresh');
    var dev=c.querySelector('.adev');
    var am=c.querySelector('.ametrics');
    var ams=c.querySelectorAll('.am');
    var r=function(e){ if(!e) return null; var b=e.getBoundingClientRect();
      return {w:Math.round(b.width),h:Math.round(b.height)}; };
    // 名称是否被 ellipsis 截断：scrollWidth > clientWidth
    var nameTrunc = nm ? (nm.scrollWidth > nm.clientWidth + 1) : null;
    var devTrunc = dev ? (dev.scrollWidth > dev.clientWidth + 1) : null;
    // 徽标是否折行：line-height * 行数 判断；用 height / lineHeight
    var frH = fr ? fr.getBoundingClientRect().height : null;
    var frLH = fr ? parseFloat(getComputedStyle(fr).lineHeight) || parseFloat(getComputedStyle(fr).fontSize)*1.2 : null;
    var frLines = (frH && frLH) ? Math.round(frH / frLH) : null;
    // 指标格是否同 y
    var ys = Array.prototype.map.call(ams, function(e){ return Math.round(e.getBoundingClientRect().y); });
    var sameRow = ys.length ? ys.every(function(v){ return v===ys[0]; }) : null;
    var cardR = c.getBoundingClientRect();
    out.push({
      i: i+1,
      name: nm ? nm.textContent.trim() : null,
      nameTrunc: nameTrunc,
      devTrunc: devTrunc,
      fresh: fr ? fr.textContent.trim() : null,
      freshH: frH, freshLines: frLines,
      amCount: ams.length, amSameRow: sameRow,
      cardW: Math.round(cardR.width), cardH: Math.round(cardR.height),
      amH: am ? Math.round(am.getBoundingClientRect().height) : null
    });
  }
  return JSON.stringify(out);
})()
"""
d = ev(JS)
if isinstance(d, dict) and d.get("ERR"):
    print("JS ERR:", d["ERR"]); sys.exit(1)
print("=== 卡片实测 ===")
for c in d:
    print("#%d %-34s nameTrunc=%-5s devTrunc=%-5s fresh=%-12s lines=%s am=%d sameRow=%-5s w=%d h=%d" % (
        c["i"], (c["name"] or "")[:34], c["nameTrunc"], c["devTrunc"],
        c["fresh"], c["freshLines"], c["amCount"], c["amSameRow"], c["cardW"], c["cardH"]))
print()
PASS=FAIL=0
def chk(n,cond,extra=""):
    global PASS,FAIL
    if cond: PASS+=1; print("  ok   %s %s"%(n,extra))
    else: FAIL+=1; print("  FAIL %s %s"%(n,extra))
chk("卡片数 8", len(d)==8, "(实测 %d)"%len(d))
chk("无名称截断", all(not c["nameTrunc"] for c in d),
    "(截断: %s)"%[c["i"] for c in d if c["nameTrunc"]])
chk("徽标全部单行", all(c["freshLines"]==1 for c in d),
    "(多行: %s)"%[ (c["i"],c["freshLines"]) for c in d if c["freshLines"]!=1])
chk("指标格全部同排", all(c["amSameRow"] for c in d),
    "(不同排: %s)"%[c["i"] for c in d if not c["amSameRow"]])
chk("每卡 4 个指标格", all(c["amCount"]==4 for c in d))
print("\n结果: PASS=%d FAIL=%d"%(PASS,FAIL))
sock.close(); proc.terminate()
sys.exit(0 if FAIL==0 else 1)
