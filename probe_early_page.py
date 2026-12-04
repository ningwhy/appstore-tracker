# -*- coding: utf-8 -*-
"""CDP 实测 early_opportunity.html。

🔴 铁律（记忆）：
  ① /json/new?url 用 GET 无效 → 用 Page.navigate
  ② drain 全部消息会吃掉 id 匹配响应 → 每条命令各自按 id 匹配
  ③ 模板字符串里的正则必须双反斜杠
  ④ 断言前必须显式查 exceptionDetails
  ⑤ 视口自检必须排在所有宽度断言之前
"""
import json, subprocess, sys, time, urllib.request, base64, socket

HOST = "127.0.0.1"
PORT = 9222
URL = "https://opening.yan.pub/early_opportunity.html"

def http(path, method="GET"):
    req = urllib.request.Request(f"http://{HOST}:{PORT}{path}", method=method)
    return json.loads(urllib.request.urlopen(req, timeout=10).read())

class CDP:
    def __init__(self, ws_url):
        self.ws_url = ws_url
        self.sock = socket.create_connection((HOST, PORT), timeout=30)
        # 极简 WS 握手
        key = base64.b64encode(b"0123456789abcdef").decode()
        req = (f"GET {ws_url.split('127.0.0.1:9222')[1]} HTTP/1.1\r\n"
               f"Host: {HOST}:{PORT}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
               f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
        self.sock.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += self.sock.recv(4096)
        self.buf = buf.split(b"\r\n\r\n", 1)[1]
        self._id = 0
        self.pending = {}

    def _send(self, payload):
        data = json.dumps(payload).encode()
        mask = b"\x00\x00\x00\x00"
        hdr = b"\x81"
        n = len(data)
        if n < 126:
            hdr += bytes([0x80 | n])
        elif n < 65536:
            hdr += bytes([0x80 | 126]) + n.to_bytes(2, "big")
        else:
            hdr += bytes([0x80 | 127]) + n.to_bytes(8, "big")
        self.sock.sendall(hdr + mask + data)

    def _recv_frame(self):
        def need(n):
            while len(self.buf) < n:
                chunk = self.sock.recv(65536)
                if not chunk:
                    raise RuntimeError("ws closed")
                self.buf += chunk
        need(2)
        b1, b2 = self.buf[0], self.buf[1]
        ln = b2 & 0x7F
        off = 2
        if ln == 126:
            need(4); ln = int.from_bytes(self.buf[2:4], "big"); off = 4
        elif ln == 127:
            need(10); ln = int.from_bytes(self.buf[2:10], "big"); off = 10
        need(off + ln)
        payload = self.buf[off:off+ln]
        self.buf = self.buf[off+ln:]
        return json.loads(payload.decode("utf-8", "replace"))

    def cmd(self, method, params=None, timeout=30):
        self._id += 1
        mid = self._id
        self._send({"id": mid, "method": method, "params": params or {}})
        t0 = time.time()
        while True:
            if time.time() - t0 > timeout:
                raise TimeoutError(method)
            msg = self._recv_frame()
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})

    def eval(self, expr, timeout=30):
        r = self.cmd("Runtime.evaluate", {"expression": expr, "returnByValue": True,
                                          "awaitPromise": True}, timeout=timeout)
        if "exceptionDetails" in r:
            raise RuntimeError("JS exception: " + json.dumps(r["exceptionDetails"], ensure_ascii=False)[:600])
        return r.get("result", {}).get("value")

def main():
    # 找 page target
    targets = http("/json/list")
    page = next((t for t in targets if t.get("type") == "page"), None)
    if page is None:
        page = http("/json/new?about:blank", method="PUT")
    c = CDP(page["webSocketDebuggerUrl"])
    c.cmd("Page.enable"); c.cmd("Runtime.enable"); c.cmd("Network.enable")
    c.cmd("Emulation.setDeviceMetricsOverride",
          {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False})

    t0 = time.time()
    c.cmd("Page.navigate", {"url": URL})
    # 等 DOM + 数据
    for _ in range(120):
        time.sleep(0.5)
        try:
            ok = c.eval("!!(window.DATA && document.querySelectorAll('#grid .app').length>=0 "
                        "&& document.getElementById('subtitle').textContent.indexOf('加载中')<0)")
        except Exception:
            ok = False
        if ok:
            break
    wall = time.time() - t0

    # 视口自检（必须最先）
    vp = c.eval("JSON.stringify({w:innerWidth,h:innerHeight,sw:document.documentElement.scrollWidth})")
    print("viewport:", vp)
    print("wall: %.2fs" % wall)

    res = c.eval(r"""
    (function(){
      var out={};
      out.subtitle=document.getElementById('subtitle').textContent;
      out.kpiN=document.querySelectorAll('#kpis .kpi').length;
      out.dkpiN=document.querySelectorAll('#dkpis .dk').length;
      out.dkpiTxt=Array.prototype.map.call(document.querySelectorAll('#dkpis .dk'),
        function(d){return d.querySelector('.l').textContent+'='+d.querySelector('.v').textContent;});
      out.dbarSegs=document.querySelectorAll('#dbar > i').length;
      out.dlegendN=document.querySelectorAll('#dlegend span').length;
      out.dfilterN=document.querySelectorAll('#dfilter .dchip').length;
      out.dwarnLen=(document.getElementById('dwarn').textContent||'').length;
      out.tabs=Array.prototype.map.call(document.querySelectorAll('#tabs .tab'),
        function(t){return t.querySelector('.tt').textContent;});
      out.cards=document.querySelectorAll('#grid .app').length;
      out.dtags=Array.prototype.map.call(document.querySelectorAll('#grid .dtag'),
        function(t){return t.textContent;}).slice(0,6);
      out.nextN=document.querySelectorAll('#grid .next').length;
      out.nextSample=(document.querySelector('#grid .next')||{textContent:''}).textContent.slice(0,200);
      out.scoreN=document.querySelectorAll('#grid .scorebox').length;
      out.stoggleN=document.querySelectorAll('#grid .stoggle').length;
      out.ccTags=document.querySelectorAll('#grid .ccrow .cc').length;
      out.icons=document.querySelectorAll('#grid img').length;
      out.ph=document.querySelectorAll('#grid .ph, #grid .placeholder').length;
      out.caveatLen=(document.getElementById('caveat').textContent||'').length;
      out.maxAge=document.getElementById('maxAge').textContent;
      return JSON.stringify(out);
    })()
    """)
    d = json.loads(res)
    for k, v in d.items():
        print(f"  {k}: {v}")

    # 断言
    fails = []
    def chk(cond, msg):
        if not cond: fails.append(msg)

    chk(d["kpiN"] >= 4, f"kpi 数 {d['kpiN']} < 4")
    chk(d["dkpiN"] == 4, f"延迟 KPI 数 {d['dkpiN']} != 4")
    chk(d["dbarSegs"] >= 2, f"延迟分档条段数 {d['dbarSegs']} < 2")
    chk(d["dlegendN"] >= 3, f"延迟图例 {d['dlegendN']} < 3")
    chk(d["dfilterN"] >= 3, f"延迟筛选按钮 {d['dfilterN']} < 3")
    chk(d["dwarnLen"] > 100, f"延迟口径说明过短 {d['dwarnLen']}")
    chk(len(d["tabs"]) == 2, f"tab 数 {len(d['tabs'])} != 2")
    chk(d["cards"] > 0, "卡片数为 0（默认非游戏视角应有 6 条）")
    chk(d["nextN"] == d["cards"], f"下一步块 {d['nextN']} != 卡片 {d['cards']}")
    chk(d["scoreN"] == d["cards"], f"分数块 {d['scoreN']} != 卡片 {d['cards']}")
    chk(d["stoggleN"] == d["cards"], f"折叠开关 {d['stoggleN']} != 卡片 {d['cards']}")
    chk(d["caveatLen"] > 200, f"口径说明过短 {d['caveatLen']}")
    chk("加载中" not in d["subtitle"], "subtitle 仍是加载中")
    chk(d["maxAge"] == "90", f"maxAge={d['maxAge']} != 90")

    # 切游戏 tab
    c.eval("document.querySelector('#tabs .tab.g').click()")
    time.sleep(0.6)
    g = c.eval(r"""
    (function(){
      return JSON.stringify({
        cards:document.querySelectorAll('#grid .app').length,
        tabTxt:document.querySelector('#tabs .tab.g .tt').textContent,
        nextN:document.querySelectorAll('#grid .next').length
      });
    })()
    """)
    gd = json.loads(g)
    print("  [游戏 tab]", gd)
    chk(gd["cards"] > 0, "游戏 tab 卡片数为 0")
    chk(gd["nextN"] == gd["cards"], "游戏 tab 下一步块数不匹配")

    # 切延迟筛选：≤7 天
    c.eval("(function(){var b=document.querySelectorAll('#dfilter .dchip');"
           "for(var i=0;i<b.length;i++){if(b[i].dataset.d==='early'){b[i].click();return 1;}}return 0;})()")
    time.sleep(0.6)
    f = c.eval(r"""
    (function(){
      var arr=Array.prototype.map.call(document.querySelectorAll('#grid .app'),
        function(a){return a.getAttribute('data-appid');});
      return JSON.stringify({
        cards:document.querySelectorAll('#grid .app').length,
        onChip:(document.querySelector('#dfilter .dchip.on')||{textContent:''}).textContent,
        empty:!!document.querySelector('#grid .empty')
      });
    })()
    """)
    fd = json.loads(f)
    print("  [延迟筛选 ≤7天]", fd)
    chk(fd["cards"] < gd["cards"], f"筛选后卡片 {fd['cards']} 未少于筛选前 {gd['cards']}")
    chk("≤7" in fd["onChip"] or "7 天" in fd["onChip"], f"选中 chip 文案异常：{fd['onChip']}")
    # 🔴 12-04：chip 计数必须 == 当前 tab 实际渲染卡片数（初版用全池计数 → 18 vs 17）
    import re as _re
    m=_re.search(r"(\d+)\s*$", fd["onChip"].strip())
    chipN=int(m.group(1)) if m else -1
    print("  [chip 计数核对] chip=%d cards=%d" % (chipN, fd["cards"]))
    chk(chipN == fd["cards"], f"chip 计数 {chipN} != 实际卡片 {fd['cards']}")
    # 切回非游戏 tab，chip 计数必须跟着变
    c.eval("document.querySelector('#tabs .tab.n').click()")
    time.sleep(0.6)
    ng = c.eval(r"""
    (function(){
      var on=document.querySelector('#dfilter .dchip.on');
      return JSON.stringify({
        cards:document.querySelectorAll('#grid .app').length,
        onChip:(on||{textContent:''}).textContent.trim(),
        tabTxt:document.querySelector('#tabs .tab.n .tt').textContent
      });
    })()
    """)
    ngd=json.loads(ng)
    print("  [切非游戏后 chip]", ngd)
    m2=_re.search(r"(\d+)\s*$", ngd["onChip"])
    chipN2=int(m2.group(1)) if m2 else -1
    chk(chipN2 == ngd["cards"], f"切 tab 后 chip {chipN2} != 卡片 {ngd['cards']}")

    # 展开分数构成（事件委托验证）
    c.eval("document.querySelector('#dfilter .dchip[data-d=all]').click()")
    time.sleep(0.5)
    c.eval("document.querySelector('#grid .stoggle').click()")
    time.sleep(0.4)
    op = c.eval(r"""
    (function(){
      var b=document.querySelector('#grid .scorebox');
      return JSON.stringify({
        open:b.classList.contains('open'),
        bodyVisible:getComputedStyle(b.querySelector('.sbody')).display,
        dimRows:b.querySelectorAll('.dmrow').length,
        aria:b.querySelector('.stoggle').getAttribute('aria-expanded')
      });
    })()
    """)
    od = json.loads(op)
    print("  [分数展开]", od)
    chk(od["open"], "分数块未展开")
    chk(od["bodyVisible"] == "block", f"sbody display={od['bodyVisible']}")
    chk(od["dimRows"] == 6, f"六维行数 {od['dimRows']} != 6")
    chk(od["aria"] == "true", f"aria-expanded={od['aria']}")

    print()
    if fails:
        print("❌ FAIL:")
        for x in fails: print("   -", x)
        sys.exit(1)
    print("✅ ALL PASS")

main()
