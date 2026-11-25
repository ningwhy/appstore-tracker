#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""11-25 晚用户反馈回归：横版截图「看不全」。

量化取证（CDP 线上实测，视口 900px）：
  3 张横图 Fresh Today：浮层上限 880px / 内容 1171px → 被裁 291px，top=8 贴顶
  3 张竖图 Tidy Room!  ：内容 513px 未溢出，但 bottom=1004 > 900 → 底部被切 104px

两个独立缺陷：
  A. 每张横图固定 max-height:340px，N 张竖排 → 总高超过视口，
     浮层 overflow:hidden 直接裁掉下半段。
  B. 图片异步加载后浮层变高，moveTip 只在 orient() 判为横图时重算，
     竖图卡片位置不重算 → 底部超出视口。

修法：fitShots(t) 按「实际堆叠行数」动态分配每张图 max-height，
      不溢出时完全不动尺寸；极端多图才退化为可滚动（此时才放开指针事件）。
      bindShotEvents 在每张图 load 后都调 fitShots，位置也一并重算。

测试分层：
  F 组 静态断言（关键实现细节，防止被改回去）
  N 组 从源码摘出 fitShots 真执行（Node vm + DOM stub）
  V 组 五处 ASSET_VER 同步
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
import emit_emergence  # noqa: E402
import generate_report  # noqa: E402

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


HOVER = read("app_hover.js")
GREP = read("generate_report.py")

# ══ [F] 静态断言 ════════════════════════════════════════════════════
print("[F] 实现细节")
check("F1 新增 fitShots / bindShotEvents",
      "function fitShots(t) {" in HOVER
      and "function bindShotEvents(t, key) {" in HOVER)
check("F2 用 scrollHeight 量自然高度（offsetHeight 会被 max-height clamp）",
      "var natural = t.scrollHeight;" in HOVER
      and "var chrome = natural - row.scrollHeight;" in HOVER
      and "var natural = t.offsetHeight" not in HOVER)
check("F3 按行数而非张数分配（横图各占一行，竖图合占一行）",
      "var landN = t.querySelectorAll('img.shot.land').length;" in HOVER
      and "landN + (imgs.length > landN ? 1 : 0)" in HOVER)
check("F4 每张图高度有下限 110 / 上限 360",
      "Math.max(110, Math.min(per, 360))" in HOVER)
check("F5 不溢出时保持 pointer-events:none，绝不挡页面链接",
      "t.style.pointerEvents = 'auto';" in HOVER
      and "t.style.pointerEvents = 'none';" in HOVER)
check("F6 可滚动时 mouseleave 延迟隐藏，mouseenter 可取消",
      "hideTimer = setTimeout(" in HOVER
      and "tip.addEventListener('mouseenter'" in HOVER
      and "clearTimeout(hideTimer)" in HOVER)
check("F7 fitShots 末尾重算位置（修竖图底部被切）",
      "if (lastTipEv) moveTip(lastTipEv);" in HOVER
      and HOVER.count("bindShotEvents(") >= 2)
check("F8 旧图 load 不污染新卡片",
      "if (t.dataset.id !== key) return;" in HOVER)
check("F9 浮层截图改 eager（lazy 会让裁切区外的图不加载/尺寸晚到）",
      'loading="eager"' in HOVER and 'loading="lazy" referrerpolicy' not in HOVER)
check("F10 横图留白不再显示灰底",
      "img.shot.land{flex:0 0 100%;width:100%" in HOVER
      and "object-fit:contain;background:transparent;" in HOVER)
if shutil.which("node"):
    rc = subprocess.run(["node", "--check", os.path.join(HERE, "app_hover.js")],
                        capture_output=True).returncode
    check("F11 node --check 语法通过", rc == 0, "rc=%d" % rc)

# ══ [N] 从源码摘出 fitShots 真执行 ═════════════════════════════════
print()
print("[N] fitShots 真执行（Node vm + DOM stub）")
m = re.search(r"  function fitShots\(t\) \{\n(.*?)\n  \}\n", HOVER, re.S)
check("N0 能从源码摘出完整函数", bool(m), "no match")
if m and shutil.which("node"):
    fn_src = "function fitShots(t) {\n" + m.group(1) + "\n}"

    # 🔴 用占位符替换，别用 % 格式化（源码里可能出现 %）
    probe = r'''
const vm = require('vm');
const FN = __FN_SRC__;
function scenario(natural, rowNatural, imgN, landN) {
  const chrome = natural - rowNatural;
  const perNatural = rowNatural / imgN;
  let moved = 0;
  const imgs = [];
  for (let i = 0; i < imgN; i++) {
    imgs.push({ style: { maxHeight: '' }, land: i < landN });
  }
  const row = { scrollHeight: rowNatural };
  const t = {
    style: { display: 'block', overflowY: 'hidden', pointerEvents: 'none' },
    dataset: {},
    querySelector(s) { return s === '.shotrow' ? row : null; },
    querySelectorAll(s) {
      if (s === 'img.shot') return imgs;
      if (s === 'img.shot.land') return imgs.filter(x => x.land);
      return [];
    },
    get scrollHeight() {
      let sum = 0;
      for (const im of imgs) {
        sum += im.style.maxHeight ? parseFloat(im.style.maxHeight) : perNatural;
      }
      row.scrollHeight = sum + (imgN - 1) * 10;
      return row.scrollHeight + chrome;
    },
  };
  const sb = {
    window: { innerWidth: 1440, innerHeight: 900 },
    lastTipEv: { clientX: 300, clientY: 200 },
    moveTip: function () { moved++; },
    Math, Array, Object, parseFloat, parseInt, String, Number,
    __tip: t, __moved: function () { return moved; },
  };
  vm.createContext(sb);
  vm.runInContext(FN + '\nthis.__fit = fitShots;', sb);
  sb.__fit(t);
  return {
    maxHeights: imgs.map(x => x.style.maxHeight),
    finalScrollH: t.scrollHeight,
    overflowY: t.style.overflowY,
    pointerEvents: t.style.pointerEvents,
    moved: sb.__moved(),
    avail: 880,
  };
}
const out = {
  // 线上实测：3 张横图，内容 1171 / 截图区 1040 / 其它 131
  land3: scenario(1171, 1040, 3, 3),
  // 线上实测：3 张竖图，内容 513 / 截图区 360 / 其它 153
  port3: scenario(513, 360, 3, 0),
  // 极端：8 张横图
  land8: scenario(2921, 2790, 8, 8),
  // 混合：2 横 + 2 竖 → 应是 3 行而不是 4 行
  mixed: scenario(1511, 1380, 4, 2),
};
console.log(JSON.stringify(out));
'''
    probe = probe.replace("__FN_SRC__", json.dumps(fn_src, ensure_ascii=False))
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "fit.js")
        with open(p, "w", encoding="utf-8") as f:
            f.write(probe)
        r = subprocess.run(["node", p], capture_output=True, text=True, timeout=60)
    try:
        res = json.loads(r.stdout.strip().splitlines()[-1])
    except Exception:
        res = {}
    if not res:
        print("  node stderr:", r.stderr[-400:])

    a = res.get("land3") or {}
    check("N1 3 张横图：每张被压到 241px（全部完整可见）",
          a.get("maxHeights") == ["241px"] * 3, str(a.get("maxHeights")))
    check("N2 3 张横图：内容高度收敛到 ≤ 视口 880px",
          0 < a.get("finalScrollH", 0) <= 880, str(a.get("finalScrollH")))
    check("N3 3 张横图：自适应后无需滚动，指针仍穿透",
          a.get("overflowY") == "hidden" and a.get("pointerEvents") == "none",
          str((a.get("overflowY"), a.get("pointerEvents"))))
    check("N4 溢出场景重算了浮层位置",
          a.get("moved", 0) >= 1, str(a.get("moved")))

    b = res.get("port3") or {}
    check("N5 3 张竖图：未溢出时完全不改尺寸（保持 CSS 360px）",
          b.get("maxHeights") == ["", "", ""], str(b.get("maxHeights")))
    check("N6 竖图卡片也重算了位置（修 bottom=1004 > 900）",
          b.get("moved", 0) >= 1 and 0 < b.get("finalScrollH", 0) <= 880,
          str((b.get("moved"), b.get("finalScrollH"))))

    c = res.get("land8") or {}
    check("N7 8 张横图：缩到下限 110px 仍溢出 → 退化可滚动",
          c.get("overflowY") == "auto" and c.get("pointerEvents") == "auto"
          and all(x == "110px" for x in (c.get("maxHeights") or [])),
          str((c.get("overflowY"), c.get("pointerEvents"), c.get("maxHeights"))))

    d = res.get("mixed") or {}
    # 2 横 + 2 竖 = 3 行，per = (880 - 131 - 20 - 4)/3 = 241
    check("N8 混合排布按 3 行分配，不按 4 张算",
          d.get("maxHeights") == ["241px"] * 4, str(d.get("maxHeights")))
else:
    print("  skip N1~N8（无 node 或函数抽取失败）")

# ══ [V] 五处 cache-bust ════════════════════════════════════════════
print()
print("[V] 五处 app_hover.js 版本号同步")
ver = generate_report.ASSET_VER
check("V1 ASSET_VER 未落后于 20261125d", ver >= "20261125d", ver)
check("V2 emit_emergence.HOVER_ASSET_VER == ASSET_VER",
      emit_emergence.HOVER_ASSET_VER == ver, emit_emergence.HOVER_ASSET_VER)
for fn in ("generate_raw.py", "build_index.py", "entry_age_trend.html"):
    found = re.findall(r'app_hover\.js\?v=([^"\'<]+)', read(fn))
    check("V3 %s 版本号 = %s" % (fn, ver), found == [ver], str(found))
check("V4 report/analysis 走模板注入而非字面量",
      'app_hover.js?v={ASSET_VER}' in GREP
      and "ASSET_VER = g.ASSET_VER" in read("generate_analysis.py"))

print()
print("通过 %d / 失败 %d" % (len(PASSED), len(FAILED)))
if FAILED:
    for name, detail in FAILED:
        print("  - %s: %s" % (name, detail))
    sys.exit(1)
print("✅ 横版截图自适应高度回归通过")
