# -*- coding: utf-8 -*-
"""CDP 实测社媒页「非游戏占比偏差提示」。"""
import json, sys, time, urllib.request, base64, socket
HOST, PORT = "127.0.0.1", 9222
URL = "https://opening.yan.pub/social_breakout.html"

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
        while b"\r\n\r\n" not in buf: buf += self.sock.recv(4096)
        self.buf = buf.split(b"\r\n\r\n", 1)[1]; self._id = 0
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
        need(2); ln = self.buf[1] & 0x7F; off = 2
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
            if c.eval("!!document.querySelector('#grid .app') || !!document.querySelector('#grid .empty')"): break
        except Exception: pass
    # 🔴 早期池 JSON 1.6MB，公网 9s+ → 必须轮询等，不能固定 sleep 2s
    #    （第一次跑就因为只等 2s 误判为「未补上」）
    _got=False
    for _ in range(60):
        time.sleep(0.5)
        try:
            if c.eval("(document.getElementById('earlyNg')||{textContent:''}).textContent.indexOf('本期非游戏')>=0"):
                _got=True; break
        except Exception: pass
    print("  [早期池条数补上]:", _got)
    d = json.loads(c.eval(r"""
    (function(){
      var el=document.getElementById('biasnote');
      var cs=el?getComputedStyle(el):null;
      return JSON.stringify({
        exists:!!el,
        on:el?el.classList.contains('on'):false,
        display:cs?cs.display:null,
        bg:cs?cs.backgroundColor:null,
        text:el?el.textContent.slice(0,400):null,
        earlyNg:(document.getElementById('earlyNg')||{textContent:''}).textContent,
        tabs:Array.prototype.map.call(document.querySelectorAll('#tabs .tab'),
          function(t){return t.querySelector('.tt').textContent;}),
        cards:document.querySelectorAll('#grid .app').length,
        links:el?Array.prototype.map.call(el.querySelectorAll('a'),
          function(a){return a.getAttribute('href');}):[]
      });
    })()
    """))
    for k, v in d.items(): print(f"  {k}: {v}")
    fails = []
    def chk(cond, msg):
        if not cond: fails.append(msg)
    chk(d["exists"], "biasnote 元素不存在")
    chk(d["on"], "biasnote 未加 .on（非游戏 9.7% < 20% 应显示）")
    chk(d["display"] == "block", f"biasnote display={d['display']}")
    chk("结构性偏差" in (d["text"] or ""), "提示未提「结构性偏差」")
    chk("early_opportunity.html" in d["links"], "提示未链到早期机会页")
    # 🔴 页面用 Math.round(3/31*100)=10，不是 9.7 —— 断言期望值必须与实现一致
    import re as _re
    _m=_re.search(r"仅 (\d+) / (\d+) 条（(\d+)%）", d["text"] or "")
    chk(_m is not None, f"未显示真实占比：{d['text'][:80]}")
    if _m:
        _n,_t,_p=int(_m.group(1)),int(_m.group(2)),int(_m.group(3))
        chk(_p == round(_n/_t*100), f"占比 {_p}% != {_n}/{_t} 四舍五入 {round(_n/_t*100)}%")
        chk(_p < 20, f"占比 {_p}% >= 20% 却仍显示提示")
        print(f"  [占比核对] {_n}/{_t} = {_p}% OK")
    chk("本期非游戏" in (d["earlyNg"] or ""), f"早期池条数未异步补上：{d['earlyNg']}")
    chk("若干" not in (d["text"] or ""), "仍显示兜底假文案「若干」")
    print()
    if fails:
        print("❌ FAIL:")
        for x in fails: print("   -", x)
        sys.exit(1)
    print("✅ ALL PASS")

main()
