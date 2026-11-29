"""test_device_tags.py —— 设备形态标签（device_tags）的单元测试。

🔴 这个模块的价值全在「不误伤」上：裸 \\bduo\\b / \\bhinge\\b 在普通 App 描述里
极常见（Spotify "Premium Duo"、Hinge Dating App 公司名）。
所以测试重点是**误命中防线**，不是「能命中几个」。

运行：python3 test_device_tags.py
"""

from __future__ import annotations

import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import device_tags as DT  # noqa: E402

PASS = 0
FAIL = 0


def check(name, got, want):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}: got={got!r} want={want!r}")


print("[1] iPhone Duo 精确短语")
check("1a 描述含 iPhone Duo", DT.tag_list("Made for your iPhone Duo.", "X"), ["duo"])
check("1b iPhone Duo 大小写不敏感", DT.tag_list("for your IPHONE DUO", "X"), ["duo"])
check("1c iPhone-Duo 连字符", DT.tag_list("built for iPhone-Duo", "X"), ["duo"])
check("1d 裸 duo 不算", DT.tag_list("subscribe to Premium Duo today", "X"), [])
check("1e 其它品牌的 duo 不算", DT.tag_list("works with Xiaomi Duo", "X"), [])

print("\n[2] 误命中防线")
check("2a Spotify Premium Duo 不算 duo", "duo" in DT.tag_list("Premium Duo plan", "Spotify: Music"), False)
check("2b Spotify 仍被正确识别为非设备 App",
      DT.is_device_native("Premium Duo plan for two", "Spotify: Music"), False)
check("2c Hinge Dating 公司名不算 hinge",
      "hinge" in DT.tag_list("Meet people on Hinge", "Hinge: Meet & Date"), False)
check("2d Hinge Dating 不算设备原生",
      DT.is_device_native("Meet people on Hinge", "Hinge: Meet & Date"), False)
check("2e 普通描述里的 hinge（枢纽义）不算",
      DT.tag_list("the hinge of the whole strategy", "BizNotes"), [])
check("2f fold 的非设备义不算",
      DT.tag_list("fold in the egg whites", "RecipeApp"), [])

print("\n[3] hinge 需要物理语境")
check("3a hinge + fold 语境 = 真 hinge",
      "hinge" in DT.tag_list("the hinge lets you fold it shut", "FlipThing"), True)
check("3b hinge + open 语境 = 真 hinge",
      "hinge" in DT.tag_list("open it at the hinge", "FlipThing"), True)
check("3c hinge + crease 语境 = 真 hinge",
      "hinge" in DT.tag_list("crease and hinge", "FlipThing"), True)
check("3d 只有 hinge 无语境 = 不算",
      "hinge" in DT.tag_list("the hinge of the market", "MarketApp"), False)

print("\n[4] 双屏术语")
check("4a inner display 命中",
      DT.tag_list("adapts to the inner display", "X"), ["foldable", "inner_display", "fold"])
check("4b cover display 命中",
      "cover_display" in DT.tag_list("works on the cover display", "X"), True)
check("4c outer screen 也算 cover",
      "cover_display" in DT.tag_list("runs on the outer screen", "X"), True)
check("4d 双屏隐含折叠形态",
      DT.is_device_native("adapts to the inner display", "X"), True)

print("\n[5] 设备原生判定")
check("5a duo 是设备原生", DT.is_device_native("for iPhone Duo", "X"), True)
check("5b 普通 App 不是", DT.is_device_native("a todo list app", "X"), False)
check("5c foldable 是设备原生", DT.is_device_native("a foldable phone game", "X"), True)

print("\n[6] 真实样本（11-27 已验证的产品）")
check("6a TypeDraw",
      DT.tag_list("TypeDraw brings the joy of a paper notebook. Made for iPhone Duo.",
                  "TypeDraw"), ["duo"])
check("6b Satisfy hinge is the toy",
      DT.tag_list("made for iPhone Duo, where the hinge is the toy",
                  "Satisfy: ASMR Fidget Toys"), ["duo", "hinge"])
check("6c Deck-Man",
      DT.tag_list("brings the look of classic cassette players to your iPhone Duo",
                  "Deck-Man: Cassette Player"), ["duo"])
check("6d Duo Aquarium 真命中（名字带 duo 但描述明确）",
      DT.is_device_native("an aquarium for your iPhone Duo", "Duo Aquarium"), True)

print("\n[7] summarize 聚合")
rows = [
    {"id": "1", "name": "A", "developer": "DevA", "deviceTags": ["duo"], "bigHits": ["us"]},
    {"id": "2", "name": "B", "developer": "DevB", "deviceTags": ["duo", "hinge"], "bigHits": []},
    {"id": "3", "name": "C", "developer": "DevA", "deviceTags": ["foldable"], "bigHits": ["jp"]},
    {"id": "4", "name": "D", "developer": "DevD", "deviceTags": [], "bigHits": ["us"]},
]
s = DT.summarize(rows)
check("7a deviceNative 计数", s["deviceNative"], 3)
check("7b 独立开发者数", s["deviceNativeDevs"], 2)
check("7c 命中大市场数", s["deviceNativeBig"], 2)
check("7d duo 标签计数", s["tagCounts"]["duo"], 2)
check("7e foldable 标签计数", s["tagCounts"]["foldable"], 1)
check("7f hinge 标签计数", s["tagCounts"]["hinge"], 1)
check("7g 无标签行不计入", DT.summarize([{"id": "9", "deviceTags": []}])["deviceNative"], 0)

print("\n[8] 边界")
check("8a 空描述", DT.tag_list("", ""), [])
check("8b None 描述", DT.tag_list(None, None), [])
check("8c 空 rows", DT.summarize([])["deviceNative"], 0)
check("8d None rows", DT.summarize(None)["deviceNative"], 0)

print(f"\n通过 {PASS} / 失败 {FAIL}")
sys.exit(1 if FAIL else 0)
