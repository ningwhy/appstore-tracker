#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""不可复制主体排除名单单元测试（11-25 新涌现扫描带出的第三轮补名单）。

🔴 为什么必须有这个测试：
   排除名单每轮都在补，但**子串匹配会误杀长尾小开发者**是反复踩的坑
   （imo / xai / honor 三次实战误杀）。本测试双向锁死：
     正向：名单里的主体必须被排除
     反向：含关键词的**长尾小开发者**必须不被误杀

🔴 特别针对 11-25 新增的 "next vision limited"：
   如果用子串 "next" 匹配，会误杀 "Next Level"、"Nextbit"、"Next Games" 等
   无数独立开发者 —— 这是本轮差点犯的错。

运行：python3 test_exclude_publishers.py
"""
import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import true_opportunity as T


def check(name, got, want):
    ok = got == want
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}: got={got!r} want={want!r}")
    return ok


def main():
    fails = 0

    print("== 1. 11-25 第三轮补入的大厂必须被排除 ==")
    # (App 名, 开发者, 期望排除原因)
    must_exclude = [
        ("Pure Crime: Gangster City RP", "Miniclip.com", "大厂/发行商"),
        ("Baldur's Gate II: EE", "Overhaul Games", "大厂/发行商"),
        ("FotMob - Football Live Scores", "FotMob AS", "大厂/发行商"),
        ("GitHub", "GitHub, Inc.", "大厂/发行商"),
        ("Paper: Sketch, Draw & Create", "Evernote Corporation", "大厂/发行商"),
        ("MANGO - Online fashion", "MANGO MNG, S.A.", "大厂/发行商"),
        ("Art of War 3", "GEAR GAMES GLOBAL FZE", "大厂/发行商"),
        ("Dunk Shot", "Ketchapp", "大厂/发行商"),
        ("Rock Identifier: Stone ID", "Next Vision Limited", "大厂/发行商"),
    ]
    for name, dev, want in must_exclude:
        got = T.classify_exclude(name, dev)
        fails += 0 if check(f"排除 [{dev}]", got, want) else 1

    print("== 2. 长尾小开发者不得被误杀（子串匹配陷阱）==")
    # 🔴 这些开发者名里含名单关键词的子串，但都是独立小团队
    must_keep = [
        ("Next Level Runner", "Next Level Games"),
        ("Nextbit Studio", "Nextbit"),
        ("Next Games", "NEXTGAMES PTE LTD"),
        ("Git Doctor", "Git Tools Lab"),
        ("Mango Recipes", "Mango Studio"),
        ("Kraken Dive Log", "Kraken Apps"),
        ("Overhaul Racing", "Overhaul Racing Ltd"),
        ("Ketch App Editor", "Ketch Studio"),
        ("Miniclip Draw", "MiniClip Drawing Co"),
        ("Fotography Tool", "Foto Tools"),
        ("Rock Band Helper", "Rock Helper Apps"),
        # 🔴🔴 11-25 第四轮补名单后新出现的通名陷阱（通用词必须精确匹配）：
        ("Cleanup Pro", "CleanUp Tools"),
        ("Deep Cleaner", "DEEP CLEAN CO"),
        ("Flow Notes", "Flow Studio"),
        ("Play Puzzle", "Play Fun Studio"),
        ("Wild Life Tracker", "Wild Life Apps"),
        ("Terminal Emulator", "Terminal Tools"),
        ("Rusty Bolt", "Rusty Games"),
        ("Sky View Pro", "Sky View Studio"),
        ("Truecaller Blocker", "TrueBlock Tools"),
        ("Short Video Maker", "ShortVid Studio"),
        ("Image Editor Lite", "Image Edit Co"),
        ("Car Racing Sim", "CarSim Studio"),
        ("Bend Studio", "Bend Games"),
    ]
    for name, dev in must_keep:
        got = T.classify_exclude(name, dev)
        fails += 0 if check(f"保留 [{dev}]", got, None) else 1

    print("== 3. 历史已验证的误杀案例仍必须保留 ==")
    # 11-23 实战踩过的坑，回归防护
    must_keep_hist = [
        ("iMoSyS Chat", "iMoSyS Limited"),
        ("FLUXAI Studio", "FLUXAI TECHNOLOGY"),
        ("iFUTUR Notes", "iFUTUR"),
        ("Simon Calculator", "Simon Brizuela"),
    ]
    for name, dev in must_keep_hist:
        got = T.classify_exclude(name, dev)
        fails += 0 if check(f"保留 [{dev}]", got, None) else 1

    print("== 4. 正向基线：大厂/机构/VPN 仍被正确排除 ==")
    baseline = [
        ("PineDrama", "TikTok Ltd.", "大厂/发行商"),
        ("Instants", "Instagram, Inc.", "大厂/发行商"),
        ("Grok Bot", "X Corp.", "大厂/发行商"),
        ("MyBank App", "Banco do Brasil", "银行/官方机构"),
        ("Fast VPN", "SomeStudio", "VPN红海"),
        ("Subway Surfers", "SYBO Games", None),
    ]
    for name, dev, want in baseline:
        got = T.classify_exclude(name, dev)
        fails += 0 if check(f"分类 [{dev}]", got, want) else 1

    print()
    if fails:
        print(f"❌ {fails} 项断言失败")
        return 1
    print("✅ 全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
