# -*- coding: utf-8 -*-
"""第八版：三个候选格子的「窗口状态」取证。

回答三个问题（每个都要用数据回答，不能靠感觉）：
Q1 外勤取证格子：印尼/越南之外的国家有没有需求？为什么只有这两个国家？
Q2 这个格子里的头部产品 Timemark 到底在做什么业务？（B 端工程取证 vs C 端旅行打卡）
Q3 有没有任何 AI 玩家在盯着这个格子（包括还没进榜的）
"""
import json
import os
import re

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")
LABEL = {"in": "印度", "vn": "越南", "ru": "俄罗斯",
         "br": "巴西", "mx": "墨西哥", "id": "印尼"}


def load():
    items = {}
    for fn in ["six_matrix_68d.json", "six_all_desc.json"]:
        p = os.path.join(DATA, fn)
        if not os.path.exists(p):
            continue
        d = json.load(open(p))
        arr = d["items"] if isinstance(d, dict) and "items" in d else d
        for x in arr:
            if x.get("aid") not in items:
                items[x["aid"]] = x
    return list(items.values())


def main():
    rows = load()
    print("=" * 100)
    print("Q1｜外勤取证格子的国家分布：需求是不是只在印尼/越南？")
    print("=" * 100)
    PAT = re.compile(r"(time\s?mark|timestamp ?(camera|photo)|gps ?(map )?camera|geo\s?tag|"
                     r"watermark ?(camera|photo)|фото с геолокац)", re.I)
    # 🔴 正则对象不能带 flags 参数再传 re.I（ValueError: cannot process flags
    #    argument with a compiled pattern）——统一用 .search(x, ...) 不传 flags。
    sub = []
    for x in rows:
        head = (x.get("desc") or "")[:250]
        if PAT.search(x.get("name") or "") or PAT.search(head):
            sub.append(x)
    cc_votes = {}
    cc_cnt = {}
    for x in sub:
        for cc in (x.get("ccs") or []):
            cc_cnt[cc] = cc_cnt.get(cc, 0) + 1
            cc_votes[cc] = cc_votes.get(cc, 0) + (x.get("votes") or 0)
    for cc in ["id", "vn", "in", "br", "mx", "ru"]:
        print("  %-6s 池%2d  累计评测 %s" % (LABEL[cc], cc_cnt.get(cc, 0),
                                            "{:,}".format(cc_votes.get(cc, 0))))

    print("\n" + "=" * 100)
    print("Q2｜头部产品到底是什么生意？（看定位句，不看名字）")
    print("=" * 100)
    for kw in ["Timemark", "GPS Map Camera"]:
        for x in rows:
            if kw.lower() in (x.get("name") or "").lower():
                print("\n▸ %s" % x["name"])
                print("   开发者: %s | 国家: %s | 评: %s | 首入: %s | 上架: %s"
                      % (x.get("dev"), ",".join(x.get("ccs") or []),
                         "{:,}".format(x.get("votes") or 0), x.get("first"), x.get("rel")))
                d = (x.get("desc") or "").replace("\n", " ")
                print("   定位: %s" % d[:700])

    print("\n" + "=" * 100)
    print("Q3｜有没有 AI 玩家在盯外勤取证 / 记账 / 单据归档这三个格子？")
    print("    （搜六国全池里所有跟 AI + 现场/报告/单据沾边的产品）")
    print("=" * 100)
    DEEP = re.compile(r"(?<![a-zа-я])(ai|ии)(?![a-zа-я])|artificial intelligence|нейросет|"
                      r"intelig[êe]ncia artificial|kecerdasan buatan|trí tuệ nhân tạo|"
                      r"\bllm\b|\bgpt|chatgpt|gemini|claude|copilot|deepseek|"
                      r"explain\w*|summar\w+|recogni[sz]e\b|detect\w*\b|classif\w+|generat\w+",
                      re.I | re.X)
    CONTEXT = re.compile(r"(site\s?visit|inspection|field\s?(work|service)|contractor|"
                          r"progress\s?report|daily\s+report|site\s?report|proof\s+of\s+work|"
                          r"jurnal\s+k工地|lapangan|izin\s+kerja|overseh|черт[её]ж|объект|"
                          r"smt?\s?report|invoice|receipt|expense\s+report|timesheet|"
                          r"logbook|дневник|акт\s+выполненн)", re.I | re.X)
    hits = []
    for x in rows:
        d = (x.get("desc") or "")[:1500]
        if DEEP.search(d) or DEEP.search(x.get("name") or ""):
            if CONTEXT.search(d) or CONTEXT.search(x.get("name") or ""):
                hits.append(x)
    print("命中 %d 个" % len(hits))
    for x in sorted(hits, key=lambda y: -(y.get("votes") or 0))[:20]:
        print("   %-38s | %-18s | %-9s | %s评 | %s" % (
            x["name"][:38], (x.get("dev") or "")[:18],
            ",".join(x.get("ccs") or [])[:9],
            "{:,}".format(x.get("votes") or 0), x.get("rel")))
        dd = (x.get("desc") or "").replace("\n", " ")[:260]
        print("      %s" % dd)


if __name__ == "__main__":
    main()
