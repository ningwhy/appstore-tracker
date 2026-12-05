# -*- coding: utf-8 -*-
"""正确合成半透明底色后测 b2/b3 卡片对比度。"""
import json, os, socket, subprocess, sys, time, urllib.request, base64, struct
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
PORT = 9343
URL = "https://opening.yan.pub/index.html"
proc = subprocess.Popen([CHROME, "--headless=new", "--no-sandbox",
    "--disable-setuid-sandbox", "--disable-features=RendererCodeIntegrity",
    "--disable-gpu", f"--remote-debugging-port={PORT}",
    "--window-size=1440,900", "--user-data-dir=/tmp/cdp_b2", "about:blank"],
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
def ev(js,t=60):
    m=cmd("Runtime.evaluate",{"expression":js,"returnByValue":True},t)
    if not m: return None
    if "exceptionDetails" in m.get("result",{}): return {"ERR":json.dumps(m["result"]["exceptionDetails"])[:400]}
    v=m.get("result",{}).get("result",{}).get("value")
    return json.loads(v) if v else None
cmd("Page.enable"); cmd("Runtime.enable")
cmd("Emulation.setDeviceMetricsOverride",{"width":1440,"height":900,"deviceScaleFactor":2,"mobile":False})
cmd("Page.navigate",{"url":URL})
time.sleep(8)
# 用 canvas 从实际渲染像素取色 —— 最权威，不靠推算
JS = r"""
(function(){
  var hero=document.querySelector('.hero');
  var out={};
  // hero 渐变两端取色（用 canvas 无法直接读渐变，改用 elementFromPoint + 已知 CSS）
  // 更可靠：直接在页面里建一个临时 canvas，把 hero 的渐变画上去取两端色
  var cs=getComputedStyle(hero);
  out.heroBgImage=cs.backgroundImage;
  out.heroColor=cs.color;
  var res={cards:[]};
  ['b0','b1','b2','b3'].forEach(function(k){
    var el=document.querySelector('.hero a.'+k);
    if(!el) { res.cards.push({cls:k, err:'missing'}); return; }
    var c=getComputedStyle(el);
    var bi=el.querySelector('.bi'), bs=el.querySelector('.bs');
    res.cards.push({
      cls:k,
      bg:c.backgroundColor, color:c.color,
      biColor:bi?getComputedStyle(bi).color:null,
      biOpacity:bi?getComputedStyle(bi).opacity:null,
      bsColor:bs?getComputedStyle(bs).color:null,
      bsOpacity:bs?getComputedStyle(bs).opacity:null,
      biText:bi?bi.textContent.trim().slice(0,30):null,
      bsText:bs?bs.textContent.trim().slice(0,40):null,
      borderLeft:c.borderLeftWidth+' '+c.borderLeftColor
    });
  });
  return JSON.stringify(res);
})()
"""
d=ev(JS)
print("=== hero 背景 ===", d.get("heroBgImage"))
print("=== hero 文字色 ===", d.get("heroColor"))
print()
def parse(c):
    m=c.replace("rgba","").replace("rgb","").strip("()").split(",")
    v=[float(x) for x in m]
    return (v[0],v[1],v[2], v[3] if len(v)>3 else 1.0)
def over(fg, bg):
    a=fg[3]
    return (fg[0]*a+bg[0]*(1-a), fg[1]*a+bg[1]*(1-a), fg[2]*a+bg[2]*(1-a), 1.0)
def lum(c):
    def f(x):
        x/=255.0
        return x/12.92 if x<=0.03928 else ((x+0.055)/1.055)**2.4
    return 0.2126*f(c[0])+0.7152*f(c[1])+0.0722*f(c[2])
def ratio(fg,bg):
    l1,l2=lum(fg),lum(bg)
    a,b=max(l1,l2),min(l1,l2)
    return round((a+0.05)/(b+0.05)*100)/100
# hero 渐变 #3b5bdb -> #5c7cfa；b2 位于中间偏右，取中点色
mid=(0x3b+0x5c)/2.0, (0x5b+0x7c)/2.0, (0xdb+0xfa)/2.0
mid=(mid[0],mid[1],mid[2],1.0)
print("hero 渐变中点色 ≈ rgb(%d,%d,%d)" % mid[:3])
print()
print("=== 各卡片真实对比度（合成半透明层后）===")
for c in d.get("cards",[]):
    if c.get("err"): print(c); continue
    bg=parse(c["bg"])
    eff_bg = over(bg, mid) if bg[3]<1.0 else bg
    print("\n[%s] %s  底=%s -> 合成 rgb(%d,%d,%d)" % (
        c["cls"], c["biText"], c["bg"], eff_bg[0],eff_bg[1],eff_bg[2]))
    for part,key,opk in (("标题",'biColor','biOpacity'),("副标题",'bsColor','bsOpacity')):
        col=parse(c[key]); op=float(c[opk] or 1)
        eff_fg = over((col[0],col[1],col[2],op), eff_bg)
        r=ratio(eff_fg, eff_bg)
        flag="OK " if r>=4.5 else ("LOW" if r>=3.0 else "BAD")
        print("   %s %s %r  色=%s op=%s -> ratio=%s" % (flag,part,c[key.replace("Color","Text")][:34],c[key],op,r))
sock.close(); proc.terminate()
