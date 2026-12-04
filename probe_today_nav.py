# -*- coding: utf-8 -*-
"""CDP 实测首页「今天先看哪页」决策条。"""
import json, sys, time, urllib.request, base64, socket
HOST, PORT = "127.0.0.1", 9222
URL = "https://opening.yan.pub/index.html"
def http(p, m="GET"):
    return json.loads(urllib.request.urlopen(urllib.request.Request(f"http://{HOST}:{PORT}{p}", method=m), timeout=10).read())
class CDP:
    def __init__(s, w):
        s.sock = socket.create_connection((HOST, PORT), timeout=30)
        k = base64.b64encode(b"0123456789abcdef").decode(); path = w.split("127.0.0.1:9222")[1]
        s.sock.sendall((f"GET {path} HTTP/1.1\r\nHost: {HOST}:{PORT}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {k}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        b=b""
        while b"\r\n\r\n" not in b: b += s.sock.recv(4096)
        s.buf=b.split(b"\r\n\r\n",1)[1]; s._id=0
    def _send(s,p):
        d=json.dumps(p).encode(); n=len(d); h=b"\x81"
        if n<126: h+=bytes([0x80|n])
        elif n<65536: h+=bytes([0x80|126])+n.to_bytes(2,"big")
        else: h+=bytes([0x80|127])+n.to_bytes(8,"big")
        s.sock.sendall(h+b"\x00\x00\x00\x00"+d)
    def _recv(s):
        def need(n):
            while len(s.buf)<n:
                c=s.sock.recv(65536)
                if not c: raise RuntimeError("closed")
                s.buf+=c
        need(2); ln=s.buf[1]&0x7F; off=2
        if ln==126: need(4); ln=int.from_bytes(s.buf[2:4],"big"); off=4
        elif ln==127: need(10); ln=int.from_bytes(s.buf[2:10],"big"); off=10
        need(off+ln); p=s.buf[off:off+ln]; s.buf=s.buf[off+ln:]
        return json.loads(p.decode("utf-8","replace"))
    def cmd(s,m,p=None,t=40):
        s._id+=1; mid=s._id; s._send({"id":mid,"method":m,"params":p or {}}); t0=time.time()
        while True:
            if time.time()-t0>t: raise TimeoutError(m)
            msg=s._recv()
            if msg.get("id")==mid: return msg.get("result",{})
    def ev(s,e,t=40):
        r=s.cmd("Runtime.evaluate",{"expression":e,"returnByValue":True,"awaitPromise":True},t)
        if "exceptionDetails" in r: raise RuntimeError("JS exc: "+json.dumps(r["exceptionDetails"],ensure_ascii=False)[:400])
        return r.get("result",{}).get("value")
def main():
    tg=http("/json/list"); pg=next((t for t in tg if t.get("type")=="page"),None) or http("/json/new?about:blank",m="PUT")
    c=CDP(pg["webSocketDebuggerUrl"]); c.cmd("Page.enable"); c.cmd("Runtime.enable")
    c.cmd("Emulation.setDeviceMetricsOverride",{"width":1440,"height":900,"deviceScaleFactor":1,"mobile":False})
    c.cmd("Page.navigate",{"url":URL})
    for _ in range(120):
        time.sleep(0.5)
        try:
            if c.eval("!!document.querySelector('#today-nav .tnav')"): break
        except Exception: pass
    print("viewport:", c.ev("JSON.stringify({w:innerWidth,sw:document.documentElement.scrollWidth})"))
    d=json.loads(c.ev(r"""
    (function(){
      var nav=document.getElementById('today-nav');
      var cards=Array.prototype.map.call(nav.querySelectorAll('.tnav'),function(a){
        return {
          href:a.getAttribute('href'),
          name:a.querySelector('.tn-nm').textContent,
          ng:a.querySelector('.tn-ng b').textContent,
          g:a.querySelector('.tn-g b').textContent,
          tot:a.querySelector('.tn-tot b').textContent,
          extra:a.querySelector('.tn-extra').textContent,
          why:a.querySelector('.tn-why').textContent,
          rec:a.classList.contains('rec'),
          badge:!!a.querySelector('.tn-badge')
        };
      });
      var recEl=nav.querySelector('.tn-rec');
      var recCard=nav.querySelector('.tnav.rec');
      var cs=recCard?getComputedStyle(recCard):null;
      return JSON.stringify({
        cards:cards,
        recTxt:recEl?recEl.textContent.slice(0,260):null,
        noteTxt:(nav.querySelector('.tn-note')||{textContent:''}).textContent.slice(0,160),
        recStyle:cs?{bg:cs.backgroundColor,border:cs.borderColor}:null,
        pos:{top:nav.getBoundingClientRect().top+scrollY,
             heroBottom:document.querySelector('.hero').getBoundingClientRect().bottom+scrollY}
      });
    })()
    """))
    print("  卡片:")
    for x in d["cards"]:
        print("    ", x["name"], "| 非游戏", x["ng"], "| 游戏", x["g"], "| 共", x["tot"],
              "| rec" if x["rec"] else "", "| badge" if x["badge"] else "")
        print("        extra:", x["extra"])
    print("  recTxt:", d["recTxt"])
    print("  recStyle:", d["recStyle"])
    print("  位置: todaynav.top=%.0f hero.bottom=%.0f" % (d["pos"]["top"], d["pos"]["heroBottom"]))
    fails=[]
    def chk(cond,msg):
        if not cond: fails.append(msg)
    chk(len(d["cards"])==4, f"决策条卡片数 {len(d['cards'])} != 4")
    hrefs=[x["href"] for x in d["cards"]]
    for want in ("early_opportunity.html","true_opportunity.html","social_breakout.html","emergence.html"):
        chk(want in hrefs, f"缺 {want}")
    # 数字必须实算（早期 6/31、真机会 27/94、社媒 3/28）
    early=next(x for x in d["cards"] if x["href"]=="early_opportunity.html")
    chk(early["ng"]=="6" and early["g"]=="31", f"早期池数字异常 ng={early['ng']} g={early['g']}")
    sb=next(x for x in d["cards"] if x["href"]=="social_breakout.html")
    chk(sb["ng"]=="3" and sb["g"]=="28", f"社媒数字异常 ng={sb['ng']} g={sb['g']}")
    # 🔴 12-04：推荐必须**固定指向早期页**，不是「非游戏数量最多」的页。
    #    （初版按数量推荐 → 推了含老品的真机会，与「尽早发现」目的相反）
    recs=[x for x in d["cards"] if x["rec"]]
    chk(len(recs)==1, f"推荐卡数 {len(recs)} != 1")
    if recs:
        chk(recs[0]["href"]=="early_opportunity.html",
            f"推荐页是 {recs[0]['href']}，应为 early_opportunity.html")
        chk(recs[0]["badge"], "推荐卡缺「今天先看」徽标")
    # 新涌现数据源修好后必须有数字（不再「—」）
    em=next(x for x in d["cards"] if x["href"]=="emergence.html")
    chk(em["ng"].isdigit() and em["g"].isdigit(), f"新涌现仍无数字：ng={em['ng']} g={em['g']}")
    chk(em["ng"]=="11" and em["g"]=="17", f"新涌现数字异常 ng={em['ng']} g={em['g']}（应为 11/17）")
    # 推荐语必须讲「早期性」而非「数量最多」
    chk("数量最多" not in (d["recTxt"] or "") or "不按数量" in (d["recTxt"] or ""),
        "推荐语仍以「数量最多」为理由")
    chk("不按数量" in (d["recTxt"] or ""), "推荐语未说明「为什么不按数量推荐」")
    chk(d["recStyle"] and d["recStyle"]["bg"] not in (None,"rgba(0, 0, 0, 0)"), f"推荐卡样式未生效：{d['recStyle']}")
    chk(d["recTxt"] and "今天先看" in d["recTxt"], "推荐语缺失")
    chk(d["pos"]["top"] >= d["pos"]["heroBottom"]-5, "决策条不在 hero 之后")
    print()
    if fails:
        print("❌ FAIL:")
        for x in fails: print("   -",x)
        sys.exit(1)
    print("✅ ALL PASS")
main()
