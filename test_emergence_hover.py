#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""11-25 用户反馈回归：新涌现页必须有详情弹窗、点击必须跳七麦。

用户原话：「这个页面 emergence.html 没有详情弹窗。而且点击跳转的不是 qimai」

三个根因，逐条锁死：
  A. emit_emergence.app_card() 生成 apps.apple.com 链接，而全站 app_hover.js
     只扫描 a[href*="appid/"] 的七麦链接 → 图标/截图/hover 全都不会注入。
  B. render_html() 根本没引入 app_hover.js。
  C. 本页 10 天窗口里约 1/3 App 不在 app_media.json（媒体库只按当日在榜构建），
     而 app_hover.js 的 showTip() 遇到 !m 直接 return → 只补脚本仍有 1/3 不弹。

另有一处实测缺陷：feed.pick_country() 在 6 个优先市场都不命中时取
sorted(ccs)[0]（字母序最小国），244 张卡有 41 张落到 bf/af 等小国店面。
本页按「七麦优先 → 市场分档 → 人口序」派生店面顺序，不改动全站函数。

测试分层：
  E 组 生成器（链接 / 店面 / 脚本 / 兜底数据 / --from-report 真跑）
  H 组 app_hover.js（静态断言 + Node DOM stub 真触发 mouseenter）
  V 组 五处 cache-bust 版本号一致
  S 组 部署纪律（产物不入库 / 源码入库）
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import appstore_feed as feed  # noqa: E402
import emit_emergence as emit  # noqa: E402
import generate_report  # noqa: E402
import market_tiers  # noqa: E402

FAILED = []
PASSED = []


def check(name, cond, detail=""):
    if cond:
        PASSED.append(name)
        print("  ok   %s" % name)
    else:
        FAILED.append((name, detail))
        print("  FAIL %s %s" % (name, detail))


def read(fn):
    return pathlib.Path(HERE, fn).read_text(encoding="utf-8")


EMIT = read("emit_emergence.py")
HOVER = read("app_hover.js")
GREP = read("generate_report.py")

# ── 自包含的最小报告样本，不依赖服务器上是否存在产物 ──────────────────
ROW = {
    "id": "6831317859",
    "name": "Tidy Room!",
    "developer": "Circle Games",
    "category": "Games",
    "isGame": True,
    "releaseDays": 6,
    "chartDays": 4,
    "charts": ["free"],
    "bigHits": ["de", "us"],
    "wLive": 2.0,
    "url": "https://apps.apple.com/app/id6831317859",  # 🔴 旧上游字段，必须被忽略
    "ccRankByChart": {"free": {"us": 4, "de": 6, "bf": 11, "jp": 11}},
    "signalType": "A_新品首发",
    "score": {"total": 99, "speed": 30, "reach": 15, "rank": 25,
              "big": 14, "bonus": 10, "penalty": 0, "trajectory": 13},
    "verify": {
        "liveNcc": 37, "postExpansionAddedCcs": 20,
        "trajectory": {"qualified": True, "shape": "先铺量再提排名",
                       "coverBeforeRank": True, "reentryDetected": False,
                       "firstWRank": 23.0, "lastWRank": 2.0,
                       "rankRiseSpeed": 7.0, "firstNcc": 17, "lastNcc": 37},
    },
}
OUT = {
    "dataDate": "2026-11-25", "window": ["2026-11-16", "2026-11-25"],
    "expansionDays": ["2026-11-21"], "chartWeight": market_tiers.CHART_WEIGHT,
    "trajectoryFilter": {"MIN_STABLE_OBS": 2, "RANK_COLLAPSE": -10, "MAX_SCORE": 15},
    "funnel": {"firstHits": 100, "excludedSubjects": 5, "candidates": 95,
               "passedGate": 10, "verified": 10, "realDiffusion": 4,
               "scaledOut": 1, "trajectoryRejected": 1, "subjectRejected": 1,
               "scored": 1},
    "total": 1, "byLine": {"game": [ROW], "nongame": []},
    "signalTypes": {"A_新品首发": [ROW], "B_老品出海": []},
    "paidOnly": [], "gameCategories": {"Puzzle": 1}, "nongameCategories": {},
}

# ══ [E] 生成器 ═══════════════════════════════════════════════════════
print("[E] 生成器：七麦链接 / 店面 / 脚本 / 兜底明细")
url = emit.app_url(ROW)
check("E1 app_url 忽略上游 Apple url 字段",
      url and "apps.apple.com" not in url, str(url))
check("E2 链接是七麦 appid + country 格式",
      bool(re.fullmatch(r"https://www\.qimai\.cn/app/baseinfo/appid/\d+/country/[a-z]{2}",
                        url or "")), str(url))
check("E3 出现市场取 ccRankByChart 全量而非只看 bigHits",
      emit.market_codes(ROW) == {"us", "de", "bf", "jp"},
      str(emit.market_codes(ROW)))

prio = emit.qimai_cc_priority()
check("E4 店面优先级覆盖全部 63 国且无重复",
      len(prio) == len(feed.COUNTRIES) == 63 and len(set(prio)) == 63,
      "n=%d / uniq=%d" % (len(prio), len(set(prio))))
check("E4b TIERS 里的非采集市场 ae/hk 不混入店面候选",
      "ae" not in prio and "hk" not in prio
      and set(prio) == {c[0] for c in feed.COUNTRIES})
check("E5 优先级头部 = 七麦优先市场（唯一来源）",
      prio[:len(feed.QIMAI_PRIMARY)] == list(feed.QIMAI_PRIMARY), str(prio[:8]))
check("E6 有大市场时优先选大市场，不落字母序小国",
      url.endswith("/us") and "/bf" not in url, str(url))
check("E7 只在小国上榜时按市场价值排序，绝不选字母序最小",
      emit.app_url({"id": "1", "ccRankByChart": {"free": {"bf": 3, "tz": 9}}}).endswith("/tz"),
      str(emit.app_url({"id": "1", "ccRankByChart": {"free": {"bf": 3, "tz": 9}}})))
check("E8 完全无市场数据回退 us",
      emit.app_url({"id": "1"}).endswith("/us"))
check("E9 非数字 id 不生成伪链接", emit.app_url({"id": "abc"}) is None)

html = emit.render_html(OUT)
links = re.findall(r'<a class="cname" href="([^"]+)"', html)
check("E10 所有卡片链接都是七麦", bool(links) and all(
      x.startswith("https://www.qimai.cn/app/baseinfo/appid/") for x in links),
      str(links[:2]))
check("E11 页面不再出现任何 Apple 链接", "apps.apple.com" not in html)
check("E12 引入 app_hover.js 且带版本号",
      'app_hover.js?v=%s' % emit.HOVER_ASSET_VER in html)
check("E13 app_hover.js 只扫 appid/ 的规则未被改动",
      "a[href*=\"appid/\"]" in HOVER)

m = re.search(r'<script id="__emergenceFallback"[^>]*>(.*?)</script>', html, re.S)
fb = json.loads(m.group(1)) if m else {}
check("E14 内联兜底明细可被 JSON 解析且按 appid 索引",
      bool(m) and list(fb.keys()) == ["6831317859"], str(list(fb.keys())))
check("E15 兜底明细字段与报告一致",
      fb.get("6831317859", {}).get("liveNcc") == 37
      and fb.get("6831317859", {}).get("developer") == "Circle Games"
      and fb.get("6831317859", {}).get("qimai") == url,
      str(fb.get("6831317859")))
evil = dict(OUT)
evil_row = dict(ROW)
evil_row["name"] = "</script><img src=x onerror=alert(1)>"
evil["byLine"] = {"game": [evil_row], "nongame": []}
evil_html = emit.render_html(evil)
evil_m = re.search(r'<script id="__emergenceFallback"[^>]*>(.*?)</script>',
                   evil_html, re.S)
check("E16 内联 JSON 已转义 </script> 注入",
      bool(evil_m) and "\\u003c/script\\u003e" in evil_m.group(1),
      str(evil_m.group(1))[:160] if evil_m else "no script")
check("E17 恶意 App 名不会提前闭合内联脚本",
      "</script><img src=x" not in evil_html
      and "\\u003c/script\\u003e" in evil_html)

branch = EMIT.split("if args.from_report:")[1].split("src = json.load")[0]
# render_html(out) / render_html(out, args.top) 都算：首参必须是 out（重渲染读到的报告）
check("E18 --from-report 分支只读 report 不重算",
      '"--from-report"' in EMIT and "if args.from_report:" in EMIT
      and re.search(r"render_html\(out[,)]", branch) is not None
      and "json.dump" not in branch
      and "assert_emergence_report" not in branch)

# 真跑 --from-report：报告文件必须逐字节不变，HTML 必须真的被重写
with tempfile.TemporaryDirectory() as td:
    rp = os.path.join(td, "emergence_report.json")
    hp = os.path.join(td, "emergence.html")
    raw = json.dumps(OUT, ensure_ascii=False).encode("utf-8")
    with open(rp, "wb") as f:
        f.write(raw)
    with open(hp, "w", encoding="utf-8") as f:
        f.write("STALE PLACEHOLDER")
    r = subprocess.run([sys.executable, os.path.join(HERE, "emit_emergence.py"),
                        "--out", rp, "--html", hp, "--from-report"],
                       cwd=HERE, capture_output=True, text=True, timeout=60)
    got_html = pathlib.Path(hp).read_text(encoding="utf-8")
    check("E19 --from-report 真跑成功且重写 HTML",
          r.returncode == 0 and "新涌现机会" in got_html
          and "STALE PLACEHOLDER" not in got_html,
          r.stderr[-200:] if r.returncode else "")
    check("E20 --from-report 不改动报告 JSON（零回退）",
          pathlib.Path(rp).read_bytes() == raw)
    check("E21 --from-report 的 HTML 同样带七麦链接与 hover 脚本",
          "www.qimai.cn/app/baseinfo/appid/" in got_html
          and "app_hover.js?v=" in got_html)

# ══ [H] app_hover.js ════════════════════════════════════════════════
print()
print("[H] hover 组件：无媒体数据也必须弹详情卡")
check("H1 新增 showFallbackTip", "function showFallbackTip(" in HOVER)
# 🔴 decorate() 里还有一句合法的 `if (!m) return;`（appid 正则不匹配时跳过链接），
#    不能全文件一刀切地禁掉 → 只看 showTip 函数体。
tip_body = HOVER.split("function showTip(")[1].split("function moveTip(")[0]
check("H2 showTip 里 !m 不再直接 return，改为调兜底",
      re.search(r"if \(!m\) \{ showFallbackTip\(appId, ev, cc\); return; \}",
                tip_body) is not None
      and "if (!m) return;" not in tip_body)
check("H3 兜底数据同时支持 window 变量与内联 JSON script",
      "window.__APP_HOVER_FALLBACK__" in HOVER
      and "__emergenceFallback" in HOVER and "JSON.parse" in HOVER)
check("H4 兜底卡片动态文本全部经 esc()",
      "function esc(" in HOVER
      and HOVER.count("esc(f.") >= 7 and "esc(label)" in HOVER)
check("H5 data-appname 在注入图标前取纯文本",
      # 🔴 12-02：写法从 `var label = (a.textContent...` 改为
      #   `var label = a.getAttribute('data-appname') || (a.textContent...`
      #   （阶段 2 重跑时复用阶段 1 捕获的值，避免占位块首字母污染）。
      #   断言意图不变：**纯文本必须在 insertIcon 之前捕获**。
      HOVER.index("(a.textContent || '')") < HOVER.index("insertIcon(a, media, false);")
      and HOVER.index("a.setAttribute('data-appname', label);")
          < HOVER.index("insertIcon(a, media, false);"))
check("H5b 阶段 2 复用阶段 1 的 label（防占位块污染 data-appname）",
      "a.getAttribute('data-appname') ||" in HOVER,
      True)
check("H6 兜底卡片有独立 dataset.id，不与媒体卡串味",
      "t.dataset.id = 'fb|' + appId" in HOVER)
check("H7 兜底卡片明确说明无官方图 + 七麦跳转",
      "媒体库暂无该 App 的苹果官方图标与截图" in HOVER
      and "点击名称打开七麦数据详情" in HOVER)
if shutil.which("node"):
    rc = subprocess.run(["node", "--check", os.path.join(HERE, "app_hover.js")],
                        capture_output=True).returncode
    check("H8 node --check 语法通过", rc == 0, "rc=%d" % rc)

    # 真执行：极简 DOM stub 触发 mouseenter，验证两条路径都真的渲染出卡片
    # 🔴 用占位符替换而不是 % 格式化：app_hover.js 全文里出现任何 '%'
    #    都会被 Python 当成格式符直接炸掉。
    probe = r'''
const fs = require('fs'), vm = require('vm');
const HOVER = __HOVER_SRC__, FB = __FB_JSON__;
function mkEl(tag) {
  const e = {
    tagName: tag, style: {cssText:'', display:'none'}, dataset: {},
    children: [], textContent: '', innerHTML: '', className: '',
    attributes: {}, handlers: {}, offsetWidth: 420, offsetHeight: 260,
    firstChild: null,
    classList: {add(){}, contains(){return false;}},
    setAttribute(k,v){this.attributes[k]=String(v);},
    getAttribute(k){return this.attributes[k] === undefined ? null : this.attributes[k];},
    appendChild(c){this.children.push(c); return c;},
    insertBefore(c){this.children.unshift(c); return c;},
    addEventListener(t,f){(this.handlers[t]=this.handlers[t]||[]).push(f);},
    querySelectorAll(){return [];}, querySelector(){return null;},
    closest(){return null;}, matches(){return false;},
  };
  return e;
}
function makeLink(id, name, cc) {
  const a = mkEl('a');
  a.setAttribute('href', 'https://www.qimai.cn/app/baseinfo/appid/' + id + '/country/' + cc);
  a.textContent = name;
  return a;
}
function run(mediaApps, linkId, linkName, cc) {
  const link = makeLink(linkId, linkName, cc);
  const fbScript = mkEl('script');
  fbScript.textContent = FB;
  const tipHolder = {};
  const document = {
    readyState: 'complete',
    head: mkEl('head'), body: mkEl('body'),
    getElementById(id) { return id === '__emergenceFallback' ? fbScript : null; },
    querySelectorAll(sel) { return sel.indexOf('appid/') >= 0 ? [link] : []; },
    createElement(tag) { const e = mkEl(tag); if (tag === 'div') tipHolder.tip = e; return e; },
    addEventListener() {},
  };
  const window = {innerWidth: 1440, innerHeight: 900, addEventListener() {}};
  const sandbox = {
    document, window, console,
    fetch: () => Promise.resolve({json: () => Promise.resolve({apps: mediaApps})}),
    MutationObserver: function () { this.observe = function () {}; },
    Promise, Object, Array, String, Math, JSON, RegExp, Date, WeakSet,
    setTimeout, clearTimeout,   // 11-25 晚：浮层可滚动时 hideTip 会用到定时器
  };
  vm.createContext(sandbox);
  vm.runInContext(HOVER, sandbox);
  return new Promise(resolve => setTimeout(() => {
    const ev = {clientX: 300, clientY: 200, currentTarget: link};
    (link.handlers.mouseenter || [])[0](ev);
    const t = tipHolder.tip;
    resolve({display: t && t.style.display, html: t && t.innerHTML,
             id: t && t.dataset.id, appname: link.getAttribute('data-appname')});
  }, 30));
}
(async () => {
  const a = await run({}, '6831317859', 'Tidy Room!', 'us');
  const b = await run({'111': {i:'icon.png', s:['shot1.jpg','shot2.jpg'],
                              g:'Puzzle', c:['us'], r:{us:{free:3}}}},
                      '111', '有图的 App', 'us');
  console.log(JSON.stringify({fallback: a, media: b}));
})();
'''
    probe = (probe
             .replace("__HOVER_SRC__", json.dumps(HOVER, ensure_ascii=False))
             .replace("__FB_JSON__",
                      json.dumps(json.dumps(emit.fallback_payload(OUT),
                                            ensure_ascii=False))))
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "probe.js")
        with open(p, "w", encoding="utf-8") as f:
            f.write(probe)
        r = subprocess.run(["node", p], capture_output=True, text=True, timeout=60)
    try:
        res = json.loads(r.stdout.strip().splitlines()[-1])
    except Exception:
        res = {}
    fb_tip = res.get("fallback") or {}
    md_tip = res.get("media") or {}
    check("H9 DOM 真触发：媒体库为空时弹详情卡",
          fb_tip.get("display") == "block"
          and "Tidy Room!" in (fb_tip.get("html") or "")
          and "Circle Games" in (fb_tip.get("html") or ""),
          str(fb_tip)[:240])
    check("H10 兜底卡含机会明细与无官方图说明",
          "当日在榜 <b>37</b> 国" in (fb_tip.get("html") or "")
          and "媒体库暂无该 App" in (fb_tip.get("html") or "")
          and "七麦数据详情" in (fb_tip.get("html") or ""),
          str(fb_tip.get("html"))[:240])
    check("H11 兜底卡 dataset.id 独立于媒体卡",
          str(fb_tip.get("id") or "").startswith("fb|"), str(fb_tip.get("id")))
    check("H12 有媒体数据时仍走原截图卡（不回归）",
          md_tip.get("display") == "block"
          and "产品截图" in (md_tip.get("html") or "")
          and "媒体库暂无该 App" not in (md_tip.get("html") or ""),
          str(md_tip.get("html"))[:240])
    check("H13 data-appname 为未注入图标前的纯 App 名",
          fb_tip.get("appname") == "Tidy Room!", str(fb_tip.get("appname")))
else:
    print("  skip H9~H13（本机无 node）")

# ══ [V] 五处 cache-bust 版本号 ══════════════════════════════════════
print()
print("[V] 五处 app_hover.js 版本号同步")
ver = generate_report.ASSET_VER
# 🔴 别写死具体版本：每次 bump 都会让旧断言误红；只要求「不落后于本轮基线」。
check("V1 ASSET_VER 未落后于 20261125c", ver >= "20261125c", ver)
check("V2 emit_emergence.HOVER_ASSET_VER == ASSET_VER",
      emit.HOVER_ASSET_VER == ver, emit.HOVER_ASSET_VER)
for fn in ("generate_raw.py", "build_index.py", "entry_age_trend.html"):
    found = re.findall(r'app_hover\.js\?v=([^"\'<]+)', read(fn))
    check("V3 %s 版本号 = %s" % (fn, ver), found == [ver], str(found))
check("V4 report/analysis 走模板注入而非字面量",
      'app_hover.js?v={ASSET_VER}' in GREP
      and "ASSET_VER = g.ASSET_VER" in read("generate_analysis.py"))

# ══ [S] 部署纪律 ════════════════════════════════════════════════════
print()
print("[S] 部署纪律：只上传源码，产物由服务器生成")
ignore = read(".gitignore")
check("S1 emergence.html 仍是生成产物、不入库", "emergence.html" in ignore)
check("S2 emergence_report.json 仍是生成产物、不入库",
      "emergence_report.json" in ignore)
check("S3 --from-report 是服务器重渲染外观的唯一入口",
      "仅重渲染" in EMIT and "--from-report" in EMIT)
check("S4 生成器 docstring 记录了两个根因",
      "没有详情弹窗" in EMIT and "app_hover.js" in EMIT and "81 个" in EMIT)

print()
print("通过 %d / 失败 %d" % (len(PASSED), len(FAILED)))
if FAILED:
    for name, detail in FAILED:
        print("  - %s: %s" % (name, detail))
    sys.exit(1)
print("✅ 新涌现页 hover / qimai 回归通过")
