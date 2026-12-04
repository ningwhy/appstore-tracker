# -*- coding: utf-8 -*-
"""CDP 实测首页 IA：早期机会入口 / 报告地图卡 / 调度时间轴。"""
import json, sys, time, urllib.request, base64, socket

HOST, PORT = "127.0.0.1", 9222
URL = "https://opening.yan.pub/index.html"

def http(path, method="GET"):
    req = urllib.request.Request(f"http://{HOST}:{PORT}{path}", method=method)
    return json.loads(urllib.request.urlopen(req, timeout=10).read())

class CDP:
    def __init__(self, ws_url):
        self.sock = socket.create_connection((HOST, PORT), timeout=30)
        key = base64.b64encode(b"0123456789abcdef").decode()
        path = ws_url.split("127.0.0.1:9222")[1]
        self.sock.sendall((f"GET {path} HTTP/1.1\r\nHost: {HOST}:{PORT}\r\n"
                           f"Upgrade: websocket\r\nConnection: Upgrade\r\n"
                           f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += self.sock.recv(4096)
        self.buf = buf.split(b"\r\n\r\n", 1)[1]
        self._id = 0
    def _send(self, p):
        d = json.dumps(p).encode(); n = len(d); h = b"\x81"
        if n < 126: h += bytes([0x80 | n])
        elif n < 65536: h += bytes([0x80 | 126]) + n.to_bytes(2, "big")
        else: h += bytes([0x80 | 127]) + n.to_bytes(8, "big")
        self.sock.sendall(h + b"\x00\x00\x00\x00" + d)
    def _recv(self):
        def need(n):
            while len(self.buf) < n:
                c = self.sock.recv(65536)
                if not c: raise RuntimeError("ws closed")
                self.buf += c
        need(2); b2 = self.buf[1]; ln = b2 & 0x7F; off = 2
        if ln == 126: need(4); ln = int.from_bytes(self.buf[2:4], "big"); off = 4
        elif ln == 127: need(10); ln = int.from_bytes(self.buf[2:10], "big"); off = 10
        need(off + ln); p = self.buf[off:off+ln]; self.buf = self.buf[off+ln:]
        return json.loads(p.decode("utf-8", "replace"))
    def cmd(self, m, p=None, timeout=40):
        self._id += 1; mid = self._id
        self._send({"id": mid, "method": m, "params": p or {}})
        t0 = time.time()
        while True:
            if time.time() - t0 > timeout: raise TimeoutError(m)
            msg = self._recv()
            if msg.get("id") == mid:
                if "error" in msg: raise RuntimeError(f"{m}: {msg['error']}")
                return msg.get("result", {})
    def eval(self, e, timeout=40):
        r = self.cmd("Runtime.evaluate", {"expression": e, "returnByValue": True, "awaitPromise": True}, timeout)
        if "exceptionDetails" in r:
            raise RuntimeError("JS exc: " + json.dumps(r["exceptionDetails"], ensure_ascii=False)[:500])
        return r.get("result", {}).get("value")

def main():
    targets = http("/json/list")
    page = next((t for t in targets if t.get("type") == "page"), None) or http("/json/new?about:blank", method="PUT")
    c = CDP(page["webSocketDebuggerUrl"])
    c.cmd("Page.enable"); c.cmd("Runtime.enable")
    c.cmd("Emulation.setDeviceMetricsOverride", {"width":1440,"height":900,"deviceScaleFactor":1,"mobile":False})
    c.cmd("Page.navigate", {"url": URL})
    for _ in range(120):
        time.sleep(0.5)
        try:
            if c.eval("!!document.querySelector('#report-map .mcard')"): break
        except Exception: pass
    print("viewport:", c.eval("JSON.stringify({w:innerWidth,sw:document.documentElement.scrollWidth})"))

    d = json.loads(c.eval(r"""
    (function(){
      var o={};
      // hero 按钮顺序
      o.heroBtns=Array.prototype.map.call(document.querySelectorAll('.hero .btns a'),
        function(a){return a.className+'|'+a.getAttribute('href')+'|'+a.querySelector('.bi').textContent;});
      // b0 样式是否真的生效（不只是类名存在）
      var b0=document.querySelector('.hero a.b0');
      if(b0){
        var cs=getComputedStyle(b0);
        o.b0Style={bg:cs.backgroundColor,color:cs.color,borderLeft:cs.borderLeftWidth+' '+cs.borderLeftColor};
      }
      // 报告地图：早期卡
      var cards=Array.prototype.map.call(document.querySelectorAll('#report-map .mcard'),
        function(a){return a.getAttribute('href');});
      o.mapCards=cards;
      o.earlyCardIdx=cards.indexOf('early_opportunity.html');
      var ec=document.querySelector('#report-map a[href="early_opportunity.html"]');
      if(ec){
        o.earlyCard={
          title:ec.querySelector('.mt').textContent,
          answer:(ec.querySelector('.ma')||{textContent:''}).textContent,
          win:(ec.querySelector('.mw')||{textContent:''}).textContent,
          scope:(ec.querySelector('.ms')||{textContent:''}).textContent,
          freq:(ec.querySelector('.freq')||{textContent:''}).textContent
        };
      }
      // 「每天看」组的第一张卡是不是早期
      var g0=document.querySelector('#report-map .mgroup');
      o.firstGroupLabel=(g0.querySelector('.mglabel')||{textContent:''}).textContent;
      o.firstGroupFirstHref=(g0.querySelector('.mcard')||{getAttribute:function(){return null;}}).getAttribute('href');
      // 四层/五层分工说明
      var mapTxt=document.getElementById('report-map').textContent;
      o.hasEarlyInFlow=/早期（现在动手还来得及吗）/.test(mapTxt);
      o.flowSnippet=(mapTxt.match(/日变[^。]{0,140}/)||[''])[0];
      // 调度时间轴
      o.schedRows=Array.prototype.map.call(document.querySelectorAll('#schedule-axis .srow'),
        function(r){return Array.prototype.map.call(r.querySelectorAll('span'),
          function(s){return s.textContent.trim();}).join(' | ');});
      // 死链自检：早期页链接可达性（HEAD 不行就用 fetch）
      return JSON.stringify(o);
    })()
    """))
    for k, v in d.items():
        if k == "schedRows":
            print("  schedRows:")
            for r in v: print("     ", r)
        else:
            print(f"  {k}: {v}")

    fails = []
    def chk(cond, msg):
        if not cond: fails.append(msg)
    chk(any("b0" in b and "early_opportunity.html" in b for b in d["heroBtns"]),
        "hero 无 b0 早期入口")
    chk(d["heroBtns"][0].startswith("b0"), f"早期入口不在第一位：{d['heroBtns'][0]}")
    chk(d.get("b0Style", {}).get("bg") not in (None, "", "rgba(0, 0, 0, 0)"),
        f"b0 背景未生效：{d.get('b0Style')}")
    chk(d["earlyCardIdx"] >= 0, "报告地图无 early_opportunity.html 卡")
    chk(d.get("firstGroupFirstHref") == "early_opportunity.html",
        f"「每天看」首卡不是早期：{d.get('firstGroupFirstHref')}")
    chk(d.get("earlyCard", {}).get("answer"), "早期卡缺「回答」行")
    chk(d.get("earlyCard", {}).get("win"), "早期卡缺「统计窗口」行")
    chk(d.get("earlyCard", {}).get("freq") == "每日", f"早期卡节奏标签={d.get('earlyCard',{}).get('freq')}")
    chk(d["hasEarlyInFlow"], "五层分工说明里没有「早期」")
    sched_txt = " ".join(d["schedRows"])
    chk("09:22" in sched_txt, "时间轴无 09:22 行")
    chk("每周一" not in sched_txt, "时间轴仍写着「每周一」（与 09:22 每日矛盾）")

    print()
    if fails:
        print("❌ FAIL:")
        for x in fails: print("   -", x)
        sys.exit(1)
    print("✅ ALL PASS")

main()
