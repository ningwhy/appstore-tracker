#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""11-25 两个 UI 反馈的专项回归：hover 卡片放大 + 缺失图标/截图补回。

缺陷 A：app_hover.js 弹框 max-width 420px、截图固定 126px，横版截图被压成细条。
缺陷 B：generate_report.py 11-22 起把 lookup 缓存里的图片字段裁掉（省内存），
        build_app_media.py 仍依赖它 → 11-23 起新进榜 App 永远没 logo / 没截图
        （线上实测 16018 个里 1499 个两者皆缺）。修法是按市场分组向 Apple
        lookup 补抓 + media_gap.json 增量缓存。

本测试不联网、不读全量快照：mock fetch 真跑补抓函数，静态页做源码级契约断言。
"""
import os
import re
import sys
import json
import shutil
import tempfile
import subprocess
from unittest import mock

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import build_app_media as B  # noqa: E402

PASSED, FAILED = [], []


def check(name, cond, detail=""):
    (PASSED if cond else FAILED).append(name)
    print(("✅ " if cond else "❌ ") + name + ("  " + str(detail) if detail else ""))


def read(fn):
    with open(os.path.join(BASE, fn), encoding="utf-8") as f:
        return f.read()


HOVER = read("app_hover.js")
B_SRC = read("build_app_media.py")
GREP = read("generate_report.py")
GRAW = read("generate_raw.py")
BIDX = read("build_index.py")
EA = read("entry_age_trend.html")
HEALTH = read("check_server_health.py")


def make_fetch(registry):
    """registry: {(country, app_id): {artworkUrl512, screenshotUrls}}。"""
    calls = []

    def fetch(url):
        calls.append(url)
        q = url.split("?", 1)[1]
        parts = dict(p.split("=", 1) for p in q.split("&"))
        cc, ids = parts["country"], parts["id"].split(",")
        out = []
        for aid in ids:
            rec = registry.get((cc, aid))
            if rec:
                out.append(dict(rec, trackId=int(aid)))
        return {"resultCount": len(out), "results": out}
    return fetch, calls


def cc_of(url):
    return dict(p.split("=", 1) for p in url.split("?", 1)[1].split("&"))["country"]


def ids_of(url):
    return dict(p.split("=", 1) for p in url.split("?", 1)[1].split("&"))["id"].split(",")


print("=== [G] 缺口补抓逻辑（mock Apple lookup，真执行） ===")
with mock.patch.object(B, "GAP_THROTTLE", 0):
    registry = {
        ("cn", "1"): {"artworkUrl512": "http://icon/1", "screenshotUrls": ["s1", "s2", "s3", "s4"]},
        ("cn", "3"): {"artworkUrl512": "http://icon/3", "screenshotUrls": ["t1"]},
        ("us", "4"): {"artworkUrl512": "http://icon/4", "screenshotUrls": ["u1", "u2"]},
    }
    fetch, calls = make_fetch(registry)
    media = {
        "1": {"i": "", "s": [], "c": ["cn"]},
        "2": {"i": "existing", "s": ["existing"], "c": ["us"]},
        "3": {"i": "", "s": [], "c": ["cn"]},
        "4": {"i": "", "s": [], "c": ["us"]},
        "5": {"i": "", "s": [], "c": ["cn"]},
    }
    ok, fail, stat = B.fill_media_gaps(media, fetch=fetch)

    check("G1.1 只挑缺图标/缺截图的 4 个，不碰已有图的 #2",
          stat["needed"] == 4 and "2" not in ok)
    check("G1.2 命中 3 个 / 未命中 1 个",
          stat["hit"] == 3 and stat["missing"] == 1, str(stat))
    check("G1.3 截图截断到 MAX_SHOTS=3",
          len(ok["1"]["s"]) == 3, ok["1"]["s"])
    check("G1.4 未命中记失败次数、成功后清零",
          fail.get("5") == 1 and "1" not in fail)
    check("G1.5 请求按市场分组，绝不把不同 c[0] 混进同一批",
          all(all((media[a].get("c") or ["us"])[0] == cc_of(u) for a in ids_of(u))
              for u in calls), "calls=%d" % len(calls))
    check("G1.6 Apple 返回的 icon 与截图都进缓存",
          ok["1"]["i"] == "http://icon/1" and ok["4"]["i"] == "http://icon/4")

    # limit / 已成功 / 失败上限
    fetch2, calls2 = make_fetch(registry)
    ok2, fail2, stat2 = B.fill_media_gaps(media, ok=ok, fail=fail,
                                          limit=1, fetch=fetch2)
    check("G2.1 已成功的不再请求，limit=1 时只补 1 个",
          stat2["needed"] == 1 and len(calls2) >= 1)
    fail3 = {"1": B.GAP_FAIL_MAX}
    _, _, stat3 = B.fill_media_gaps({"1": media["1"]}, fail=fail3, fetch=fetch2)
    check("G2.2 连续失败达上限后不再请求", stat3["needed"] == 0)

    # 第二轮：首市场查不到，换其余市场命中
    registry_b = {("jp", "9"): {"artworkUrl100": "http://icon/9", "screenshotUrls": ["j1"]}}
    fetch3, calls3 = make_fetch(registry_b)
    media_b = {"9": {"i": "", "s": [], "c": ["br", "jp", "de"]}}
    okb, failb, statb = B.fill_media_gaps(media_b, fetch=fetch3)
    check("G3.1 首市场未命中时换其余市场再查并命中",
          statb["hit"] == 1 and "9" in okb, str(statb))
    check("G3.2 第二轮同样按市场分组",
          all(cc_of(u) in ("br", "jp", "de") for u in calls3))

    # fetch 异常不中断
    def boom(url):
        raise RuntimeError("network down")
    oke, faile, state = B.fill_media_gaps({"1": media["1"]}, fetch=boom)
    check("G4 单批网络异常不抛、计入失败", state["missing"] == 1 and faile.get("1") == 1)

print("\n=== [A] apply_gap_cache 只补缺失 ===")
m2 = {
    "1": {"i": "", "s": []},
    "2": {"i": "keep", "s": ["keep"]},
    "3": {"i": "", "s": []},
}
gap = {"1": {"i": "new1", "s": ["n1"]}, "2": {"i": "new2", "s": ["n2"]},
       "3": {"i": "new3", "s": []}}
r = B.apply_gap_cache(m2, gap)
check("A1 补图标 2 个 / 补截图 1 个", r == {"icon": 2, "shots": 1}, str(r))
check("A2 已有图标截图绝不被覆盖",
      m2["2"] == {"i": "keep", "s": ["keep"]})
check("A3 只有截图为空的才补 (#3 无截图可补)",
      m2["3"] == {"i": "new3", "s": []})
check("A4 不在 media 里的缓存条目安全跳过",
      B.apply_gap_cache({}, {"999": {"i": "x", "s": ["x"]}}) == {"icon": 0, "shots": 0})

print("\n=== [C] 增量缓存读写 ===")
with tempfile.TemporaryDirectory() as tmp:
    with mock.patch.object(B, "GAP_CACHE", os.path.join(tmp, "media_gap.json")):
        check("C1 缓存不存在时返回空 ok/fail", B._load_gap_cache() == ({}, {}))
        B._save_gap_cache({"1": {"i": "x", "s": []}}, {"5": 2})
        o, f = B._load_gap_cache()
        check("C2 写后可读回", o == {"1": {"i": "x", "s": []}} and f == {"5": 2})
        B._save_gap_cache({}, {})
        check("C3 重复写不残留 .tmp",
              not os.path.exists(B.GAP_CACHE + ".tmp"))

print("\n=== [H] hover 卡片放大与横图自适应 ===")
check("H1 卡片宽度放大到 min(860px,92vw)",
      "max-width:min(860px,92vw)" in HOVER and "max-width:420px" not in HOVER)
check("H2 竖图 200px、横图 .land 占满整行（同元素类连写）",
      "img.shot{display:block;width:200px" in HOVER
      and "#__appShotTip img.shot.land{flex:0 0 100%;width:100%" in HOVER)
check("H3 旧的 126px 固定宽度已彻底移除",
      "width:126px" not in HOVER and "max-height:230px" not in HOVER)
check("H4 用 naturalWidth/naturalHeight 判方向",
      "im.naturalWidth > im.naturalHeight * 1.15" in HOVER
      and "classList.add('land')" in HOVER)
check("H5 图片已缓存时也会判方向（complete 分支）",
      "if (im.complete && im.naturalWidth) orient();" in HOVER)
check("H6 放大后位置双向夹逼，底部不被裁",
      "Math.min(x, window.innerWidth - w - 8)" in HOVER
      and "Math.min(y, window.innerHeight - h - 8)" in HOVER)
check("H7 无截图给明确说明，不留空标题",
      'class="shotempty"' in HOVER and "该 App 暂无苹果官方截图" in HOVER)
check("H8 无图标给首字母占位块",
      "app-icon-ph" in HOVER and "暂无苹果官方图标" in HOVER
      and HOVER.count("insertIcon(") >= 3)
check("H9 样式注入只做一次",
      "document.getElementById('__appShotStyle')" in HOVER)
if shutil.which("node"):
    rc = subprocess.run(["node", "--check", os.path.join(BASE, "app_hover.js")],
                        capture_output=True).returncode
    check("H10 node --check 语法通过", rc == 0, "rc=%d" % rc)

print("\n=== [V] 四处 cache-bust 版本号必须同步 ===")
m = re.search(r'^ASSET_VER = "([^"]+)"', GREP, re.M)
ver = m.group(1) if m else ""
check("V1 generate_report.ASSET_VER 已 bump", bool(ver) and ver not in ("20261122a", "20261123b"), ver)
for fn, src in (("generate_raw.py", GRAW), ("build_index.py", BIDX),
                ("entry_age_trend.html", EA)):
    found = re.findall(r'app_hover\.js\?v=([^"\'<]+)', src)
    check("V2 %s 版本号 = %s" % (fn, ver), found == [ver], str(found))
check("V3 report/analysis 走模板注入（不是字面量）",
      'app_hover.js?v={ASSET_VER}' in GREP
      and "ASSET_VER = g.ASSET_VER" in read("generate_analysis.py"))

print("\n=== [S] 护栏与口径文档 ===")
check("S1 重脚本清单纳入 build_app_media.py",
      '"build_app_media.py"' in HEALTH)
check("S2 生成器入口装 mem_guard",
      "mem_guard.maybe_install()" in B_SRC)
check("S3 --gap-full 支持首次全量补齐",
      '"--gap-full" in sys.argv' in B_SRC and "main(gap_limit=lim)" in B_SRC)
check("S4 docstring 已纠正「lookup 含图片」的过时说法",
      "11-23 起不再含任何图片" in B_SRC
      and "data/media_gap.json" in B_SRC)
check("S5 _meta.source 标注补抓来源",
      "Apple lookup 缺口补抓(media_gap.json)" in B_SRC)

print("\n通过 %d / 失败 %d" % (len(PASSED), len(FAILED)))
sys.exit(1 if FAILED else 0)
