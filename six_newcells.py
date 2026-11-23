# -*- coding: utf-8 -*-
"""第八版补充：13 类任务表之外的「AI 报告解读 / 物品估值」两个新格子。

起因（11-05 增量发现）：
- Хеликс: анализы и здоровье (ru, MEDZUM) —— 按症状推荐检查项与医生、通俗解释每项化验指标
- Cashify (in, Manak Waste Management) —— AI-based price calculator，按设备成色即时估价

这两个都不在 13 类主任务表里。如果它们构成独立格子，
则 11-04/05 的增量不是「旧格子被抢」，而是「冒出两个新格子」。

口径沿用 v7：任务归属只看 名称 或 描述前 250 字符；
AI 判定只认 LLM 名 + 理解/生成型动词（传统 OCR/滤镜不算）。
"""
import json
import os
import re

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")

# 复用 v7 的剔除与 AI 判定口径
BRAND = re.compile(r"""(?xi)(
\bbank|\bbanco|neobank|sberbank|сбербанк|tinkoff|тинькофф|втб|\bvtb\b|paytm|phonepe|mercado\s?pago|
picpay|nubank|akulaku|\bdana\b|\bovo\b|gopay|shopee|tokopedia|lazada|flipkart|myntra|amazon|wildberries|
\bozon\b|lamoda|\buber\b|\bola\b|lyft|\bgrab\b|gojek|\bmaxim\b|indrive|yandex|яндекс|zomato|swiggy|ifood|
rappi|deliveroo|talabat|netflix|hotstar|disney|prime\s?video|\bbivi\b|\bwink\b|\bkion\b|fpt\s?play|myty|
\bvtv\b|airtel|vodafone|\bjio\b|viettel|mobifone|vinaphone|megafon|мегафон|beeline|билайн|\bmts\b|\bмтс\b|
gosuslugi|госуслуги|tinder|bumble|hinge|mamba|мамба|shaadi|facebook|instagram|telegram|whatsapp|wechat|
\bvk\b|viber|zalo|spotify|deezer|tiktok|kwai|twitter|burger|mcdonald|\bkfc\b|domino|subway|pizza|nestle|
starbucks|blinkit|zepto|instamart|bigbasket|jiomart|netshoes|centauro|make\s?mytrip|traveloka|caliente|
lojas\s|renner|coppel|oxxo|sams\s?club|atacad|metro|farmacias|ahorro|aerobus|volaris|viva\s?aero|
cnh|navi\b|popclub|linkaja|pospay|snapmint|jet\b|99\s?tecnologia|michat|xiaomi|ezviz|
hh:|headhunter|naukri|linkedin|glints|info\s?edge|
canva|capcut|adobe|microsoft|apple\s|google|kaspersky|meitu|picsart|lightricks|bending|snow\s|
wps|kingsoft|terabox|flextech|intsig|meliuz|méliuz)""")

DEEP = re.compile(r"""(?xi)(
(?<![a-zа-я])(ai|ии)(?![a-zа-я])|artificial intelligence|нейросет|искусственн\w*\s+интеллект|
intelig[êe]ncia artificial|inteligencia artificial|kecerdasan buatan|trí tuệ nhân tạo|人工智能|
\bllm\b|\bgpt|chatgpt|gemini|claude|copilot|deepseek|\bqwen\b|
explain\w*|summar\w+|recogni[sz]e\b|detect\w*\b|classif\w+|generat\w+|распозна\w+|сгенерир\w+|умный\s+помощник|подбер[её]т\s+(анализ|врач)|объясн\w*\s+(что\s+значит|показател)|подбор\w*\s+по\s+фото|по\s+фото\s+подбер|подбер\w*\s+по\s+фото)""")

# ---- 两个新格子 ----
CELLS = {
    "化验 / 报告解读": r"(lab\s?result|lab\s?report|blood\s?test|analysis\s?result|анализ\w*\s+(крови|биохим|гормон)|анализы|результат\w*\s+анализ|медицинск\w*\s+анализ|medical\s+report|lab\s+report|уанализ)",
    "二手 / 物品估值": r"(resell|second\s?hand|used\s+(phone|device|iphone|macbook)|buy\s?back|trade\s?in|device\s+(price|value|valuation|condition)|price\s+(evaluation|estimator)|sell\s?my\s|used\s?item|оценк\w*\s+(техник|устройств)|с\/?ч\w*\s+телефон|second\s?hand)",
}

LABEL = {"in": "印度", "vn": "越南", "ru": "俄罗斯",
         "br": "巴西", "mx": "墨西哥", "id": "印尼"}


def load_items():
    """合并六国矩阵（68 天）与描述库，取全池。"""
    items = {}
    p = os.path.join(DATA, "six_matrix_68d.json")
    if os.path.exists(p):
        for x in json.load(open(p))["items"]:
            items[x["aid"]] = x
    p2 = os.path.join(DATA, "six_all_desc.json")
    if os.path.exists(p2):
        for x in json.load(open(p2))["items"]:
            if x["aid"] not in items:
                items[x["aid"]] = x
    return list(items.values())


def norm(x):
    return {
        "aid": x.get("aid"),
        "name": x.get("name") or "",
        "dev": x.get("dev") or "",
        "cat": x.get("cat") or x.get("genre") or "",
        "rel": x.get("rel") or "",
        "url": x.get("url") or "",
        "votes": x.get("votes"),
        "rating": x.get("rating"),
        "desc": x.get("desc") or x.get("description") or "",
        "ccs": x.get("ccs") or [],
        "days": x.get("days") or 0,
        "first": x.get("first") or "",
        "ai": x.get("ai"),
    }


def main():
    rows = [norm(x) for x in load_items()]
    print("全池 %d\n" % len(rows))

    for cell, pat in CELLS.items():
        pool = []
        for x in rows:
            if not x["desc"] and not x["name"]:
                continue
            if BRAND.search(x["name"]):
                continue
            head = x["desc"][:250]
            if not (re.search(pat, x["name"], re.I) or re.search(pat, head, re.I)):
                continue
            if x["ai"] is None:
                x["ai"] = bool(DEEP.search(x["desc"][:800]) or DEEP.search(x["name"]))
            pool.append(x)

        na = sum(1 for x in pool if x["ai"])
        v = sum((x["votes"] or 0) for x in pool)
        print("=== %s ===" % cell)
        print("池 %d | 已用现代AI %d | 渗透 %.1f%% | 累计评测 %s"
              % (len(pool), na, na * 100.0 / len(pool) if pool else 0,
                 "{:,}".format(v)))
        for x in sorted(pool, key=lambda y: -(y["votes"] or 0))[:14]:
            print("   %s %-34s | %-18s | %-12s | %s | %s评 | %s" % (
                "AI" if x["ai"] else "  ", x["name"][:34], x["dev"][:18],
                x["cat"][:12], ",".join(x["ccs"]),
                "{:,}".format(x["votes"] or 0), x["rel"]))
        print()

    # 定点核实两个具体产品
    print("=== 定点核实 ===")
    for kw in ["Cashify", "Хеликс", "helix"]:
        for x in rows:
            if kw.lower() in (x["name"] or "").lower():
                print("  [%s] %s | %s | %s | votes=%s rating=%s | ccs=%s | days=%s | ai=%s"
                      % (kw, x["name"], x["dev"], x["cat"],
                         x["votes"], x["rating"], x["ccs"], x["days"], x["ai"]))
                d = (x["desc"] or "")[:900].replace("\n", " ")
                print("      desc: %s" % d[:600])
                print()


if __name__ == "__main__":
    main()
