#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""#105 回归测试：专题生命周期三态 + 三格计数。

锁死四件事：
  S1 `topic_page_states()` 的映射真调用正确（页面→claim id 来自 TOPICS，
     不是 verdict.topic 反查 —— 6 页共用 4 条断言，反查会误判「候选中」）。
  S2 misread 优先、缺断言 → 候选中、TOPICS 外的新页面自动补状态。
  S3 统计条三格与报告地图卡片标签**同源**，不各算各的、不硬编码数字。
  S4 CSS 同元素类连写、探针断言同步、说明文案不过时。
  S5 R5 蓝海带页的三态合并：映射四分支 + 合并开关（显式 None = 不合并）。
     🔴 蓝海态默认读盘 blueocean_band.json；本套件测 topic_tracking 链路时必须
        显式传 blueocean=None 隔离，否则返回值会随磁盘上另一个文件变化。

🔴 `build_index.py` 是脚本式模块（顶层就写 index.html），**不能 import**。
   这里用 AST 把 `topic_page_states` 单独摘出来在隔离 namespace 里真执行，
   其余用源码文本断言（与 test_emergence_productization.py 惯例一致）。
"""
import ast
import copy
import json
import os
import pathlib
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import topic_page_kit  # noqa: E402

FAILED = []
PASSED = []


def check(name, cond, detail=""):
    if cond:
        PASSED.append(name)
        print("  ok   %s" % name)
    else:
        FAILED.append((name, detail))
        print("  FAIL %s %s" % (name, detail))


BI = pathlib.Path(HERE, "build_index.py").read_text(encoding="utf-8")
PROBE = pathlib.Path(HERE, "tools/probe_topic.js").read_text(encoding="utf-8")


def extract(name):
    tree = ast.parse(BI, filename="build_index.py")
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            # _AUTO 是 build_index 顶层的哨兵（topic_page_states 的 blueocean 默认值）
            ns = {"os": os, "sys": sys, "json": json, "BASE": HERE,
                  "_TOPIC_DATA_CACHE": None, "_AUTO": object()}
            mod = ast.Module(body=[node], type_ignores=[])
            exec(compile(mod, "build_index.py", "exec"), ns)
            return ns[name]
    raise AssertionError("function not found: " + name)


_raw_states = extract("topic_page_states")


def states_fn(track, blueocean=None):
    """被测函数的隔离入口。

    🔴 必须显式传 blueocean=None：topic_page_states 默认会读磁盘上真实的
       blueocean_band.json（R5），不隔离的话本套件只测 topic_tracking 链路的
       夹具会被蓝海页污染（len 对不上 / 蓝海页混进「其它页」集合）。
       要测蓝海态合并，显式传 dict（见 S5）。
    """
    return _raw_states(track, blueocean=blueocean)

with open(pathlib.Path(HERE, "topic_tracking.json"), encoding="utf-8") as f:
    TRACK = json.load(f)
with open(pathlib.Path(HERE, "topic_candidates.json"), encoding="utf-8") as f:
    CANDS = json.load(f)

# ── S1 真实数据映射 ──────────────────────────────────────────────────
print("[S1] 页面→三态映射（真调用）")
st = states_fn(TRACK)
check("S1.1 6 篇专题页全部有状态", len(st) == len(topic_page_kit.TOPICS),
      str(sorted(st)))
check("S1.2 当前 4 条断言均活跃 → 全部跟踪中",
      set(st.values()) == {"tracking"}, str(st))
check("S1.3 值域只有三态",
      set(st.values()) <= {"candidate", "tracking", "misread"})
shared = [p for p, v in topic_page_kit.TOPICS.items()
          if v["id"] == "antizuck_viral_spike"]
check("S1.4 共用 claim 的两页没被误判成候选中",
      len(shared) == 2 and all(st[p] == "tracking" for p in shared),
      str({p: st.get(p) for p in shared}))
check("S1.5 页→claim 的唯一出处是 TOPICS",
      "topic_page_kit.TOPICS" in BI and "page_claim" in BI)

# ── S2 破坏/边界 ─────────────────────────────────────────────────────
print()
print("[S2] misread 优先 / 缺断言 / 新页面")
mis = copy.deepcopy(TRACK)
for v in mis["verdicts"]:
    if v["id"] == "antizuck_viral_spike":
        v["state"] = "misread"
st_mis = states_fn(mis)
check("S2.1 断言被判误读 → 引用它的两页都变已误读",
      all(st_mis[p] == "misread" for p in shared),
      str({p: st_mis.get(p) for p in shared}))
check("S2.2 其它页仍是跟踪中",
      all(st_mis[p] == "tracking" for p in st_mis if p not in shared))

held = copy.deepcopy(TRACK)
for v in held["verdicts"]:
    if v["id"] == "antizuck_viral_spike":
        v["state"] = "held"
        v["topic"] = "research_antizuck.html"
st_held = states_fn(held)
check("S2.3 held 仍属于跟踪中（不是已误读）",
      all(st_held[p] == "tracking" for p in shared))

missing = copy.deepcopy(TRACK)
missing["verdicts"] = [v for v in missing["verdicts"]
                       if v["id"] != "sensor_tool_red_ocean"]
st_missing = states_fn(missing)
sensor_pages = [p for p, v in topic_page_kit.TOPICS.items()
                if v["id"] == "sensor_tool_red_ocean"]
check("S2.4 缺裁决 → 引用该断言的页回落为候选中",
      len(sensor_pages) == 2
      and all(st_missing[p] == "candidate" for p in sensor_pages),
      str({p: st_missing.get(p) for p in sensor_pages}))

newp = copy.deepcopy(TRACK)
newp["verdicts"].append({"id": "brand_new_claim", "topic": "topic_brand_new.html",
                         "state": "misread"})
st_new = states_fn(newp)
check("S2.5 TOPICS 外的新页面按 verdict 自动补状态",
      st_new.get("topic_brand_new.html") == "misread")
check("S2.6 空 verdicts → 所有已登记页面为候选中",
      all(s == "candidate" for s in states_fn({"verdicts": []}).values()))

# ── S3 统计条三格与卡片同源 ──────────────────────────────────────────
print()
print("[S3] 三格计数 / 同源 / 不硬编码")
check("S3.1 统计条恰好三格",
      BI.count('(str(len(clist)), "待深读 · 候选中")') == 1
      and '(str(n_tracking), "跟踪中 · 已发布")' in BI
      and '(str(n_misread), "已误读 · 需重写")' in BI)
check("S3.2 三格计数来自 topic_page_states，不是四态细分",
      "states = topic_page_states(track)" in BI
      and "summary.get('held', 0)" not in BI
      and "跟踪中·观点加强" not in BI)
check("S3.3 报告地图标签也来自 topic_page_states",
      "_states = topic_page_states()" in BI
      and "freq=_states.get(href, \"candidate\")" in BI)
check("S3.4 三格单位说明齐全（条/篇/条）",
      "单位：条" in BI and "单位：篇" in BI)
check("S3.5 三态语义已写进 fcls / flab",
      all(('"%s": "mfreq-%s"' % (k, k)) in BI
          for k in ("candidate", "tracking", "misread"))
      and all(('"%s": "%s"' % (k, lab)) in BI
              for k, lab in (("candidate", "候选中"), ("tracking", "跟踪中"),
                             ("misread", "已误读"))))
check("S3.6 专题组 6 张卡全部走 tcard（不再写死 tracked/topic）",
      BI.count("tcard(") >= 7)   # 1 处定义 + 6 处调用
check("S3.7 旧写死频率不在专题组出现",
      '"单品拆解 + 同类扫描，非日更数据", "tracked"' not in BI
      and '"技术可行性研究 + 需求包扫描，非日更数据", "topic"' not in BI)

# ── S4 CSS / 探针 / 文案 ─────────────────────────────────────────────
print()
print("[S4] CSS 连写 / 探针 / 说明文案")
check("S4.1 CSS 同元素类必须连写（三个三态类）",
      all(".map a.mcard.mfreq-%s .freq" % k in BI
          for k in ("candidate", "tracking", "misread")))
check("S4.2 CSS 没写成后代选择器",
      ".map a.mcard .mfreq-tracking .freq" not in BI)
check("S4.3 探针 T6b 已同步为三格",
      "T6b 有三态统计条" in PROBE and "d2.nStats >= 3" in PROBE
      and "d2.nStats >= 4" not in PROBE)
check("S4.4 探针 T6e 仍守裁决四态（三态≠四态）",
      "T6e 裁决四态说明齐全" in PROBE and "d2.nBadges >= 4" in PROBE)
check("S4.5 「标签怎么读」补上专题组例外",
      "「专题深读」组是例外" in BI and "生命周期状态" in BI)
check("S4.6 时刻表仍保留四态裁决（下轨没被误改）",
      "实测值 vs 阈值 → 四态裁决" in BI)
check("S4.7 不硬编码候选数（运行时取 len(clist)）",
      "(str(len(clist)), \"待深读 · 候选中\")" in BI
      and 'f"{len(clist)}", "待深读主题"' not in BI)

# ── S5 R5 蓝海带页三态合并（注入 dict，不读盘）─────────────────────────
print()
print("[S5] 蓝海带页：三态映射 + 合并开关（R5）")
BO_PAGE = "blueocean_paid_tools.html"
base = states_fn(TRACK, blueocean=None)                 # 基线：只有 topic_tracking 链路


def bo(state, low_sample=False, topic=None):
    c = {"state": state}
    if low_sample:
        c["lowSample"] = True
    if topic:
        c["topic"] = topic
    return {"claim": c}


check("S5.1 显式 blueocean=None → 不合并蓝海页（隔离契约）",
      BO_PAGE not in base and len(base) == len(topic_page_kit.TOPICS),
      str(sorted(base)))
check("S5.2 蓝海带空产物 → 蓝海页为候选中，不影响其它页",
      states_fn(TRACK, blueocean={}).get(BO_PAGE) == "candidate"
      and {p: v for p, v in states_fn(TRACK, blueocean={}).items() if p != BO_PAGE} == base)
check("S5.3 held 且样本充足 → 跟踪中（11-25 实测态）",
      states_fn(TRACK, blueocean=bo("held")).get(BO_PAGE) == "tracking")
check("S5.4 strengthened / refine 且样本充足 → 跟踪中",
      all(states_fn(TRACK, blueocean=bo(s)).get(BO_PAGE) == "tracking"
          for s in ("strengthened", "refine")))
check("S5.5 held 但 lowSample → 候选中（样本不足不得标跟踪中）",
      states_fn(TRACK, blueocean=bo("held", low_sample=True)).get(BO_PAGE) == "candidate")
check("S5.6 no_sample → 候选中",
      states_fn(TRACK, blueocean=bo("no_sample")).get(BO_PAGE) == "candidate")
check("S5.7 misread → 已误读",
      states_fn(TRACK, blueocean=bo("misread")).get(BO_PAGE) == "misread")
check("S5.8 合并蓝海页只多一页，topic_tracking 各页状态不漂移",
      (lambda s: len(s) == len(base) + 1
       and {p: v for p, v in s.items() if p != BO_PAGE} == base)(states_fn(TRACK, blueocean=bo("held"))))
check("S5.9 蓝海页不在 topic_page_kit.TOPICS 里（两套清单互不侵占）",
      BO_PAGE not in topic_page_kit.TOPICS)
check("S5.10 生产默认仍读盘合并（_AUTO 哨兵 + 两个调用点未显式传参）",
      "blueocean=_AUTO" in BI and "_AUTO = object()" in BI
      and "states = topic_page_states(track)" in BI
      and "_states = topic_page_states()" in BI)

print()
print("通过 %d / 失败 %d" % (len(PASSED), len(FAILED)))
if FAILED:
    for name, detail in FAILED:
        print("  - %s: %s" % (name, detail))
    sys.exit(1)
print("✅ #105 专题生命周期三态测试通过")
