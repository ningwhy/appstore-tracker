# -*- coding: utf-8 -*-
"""第八版：六国 × 全部任务格子（无池大小阈值）+ 机会分排序。

🔴 为什么必须重做而不沿用 v7 主表：
v7 主表有 `len(sub) < 8` 的过滤阈值，把「池子小但评测量巨大」的隐藏格子整行滤掉了。
最典型的：「名片 / 单据归档」只有 4 个池，但累计评测 302,209、AI 渗透 0% ——
这恰恰是最符合「渗透率低 + 评测量大 = 需求未满足」判据的格子，却被阈值滤掉了。
所以本表不设阈值，全 15 类全出。

机会分（用于排序，非魔法数，只做同口径排序）：
  opportunity = 累计评测 × (1 - AI渗透率)
  含义：这个格子里「还没被 AI 兑现的需求体量」有多大。

口径沿用 v7（不可改）：
1. 任务归属只看 App 名称 或 描述前 250 字符（产品定位句）
2. AI 判定只认 LLM 名 + 理解/生成型动词；传统 OCR / 滤镜不算
3. 剔除线下服务客户端（银行/电商/打车/外卖/运营商/政府/流媒体/约会）
"""
import json
import os
import re

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")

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

TASKS = {
    "外勤取证拍照": r"(time\s?mark|timestamp ?(camera|photo)|gps ?(map )?camera|geo\s?tag|watermark ?(camera|photo)|фото с геолокац)",
    "宗教 / 诵经": r"(quran|qur.an|b[íi]blia|bible|prayer times|adzan|azan|tajweed|gita\b|mantra|psalm)",
    "简历 / 求职": r"(resume builder|resume maker|\bresume\b|\bcv\b|interview prep|loker|ваканс|lamaran kerja|job search|поиск работы)",
    "记账 / 预算": r"(expense tracker|expense manager|budget app|controle de gastos|учет расходов|учёт расходов|hitung uang|dompet|personal finance)",
    "文档扫描 / OCR": r"(scanner|scan documents|document scan|pdf scan|\bocr\b|сканер|digitaliz|scan pdf)",
    "视频编辑 / 字幕": r"(video edit|video editor|subtitle|caption generator|dubbing|дубляж|legenda otomatis)",
    "健身 / 训练": r"(workout|fitness|gym\b|home trainer|тренировк|фитнес|olahraga|exerc[íi]cio)",
    "学习答疑 / 作业": r"(homework|math solver|study helper|study companion|flashcard|решебник|гдз|tarea|tugas sekolah)",
    "医疗 / 症状 / 用药": r"(symptom|medicine (reminder|tracker)|medication|аптек|лекарств|obat|pill reminder)",
    "翻译 / 口语互译": r"(translator|translation|переводчик|traductor|tradutor|penerjemah|dịch thuật|voice translat)",
    "名片 / 单据归档": r"(business card|name card|receipt (scan|track)|invoice (scan|track)|визитк|nota fiscal|expense receipt)",
    "饮食 / 卡路里": r"(calorie|kalori|nutrition tracker|nutri[çc][aã]o|калори|\bdiet\b|gizi)",
    "语言学习 / 口语": r"(learn english|spoken english|english speak|pronunciation|ielts|toefl|aprender ingl|ingl[eê]s|английск|tiếng anh)",
    # —— 以下为第八版新增/修正 ——
    "语音 / 会议记录": r"(voice (memo|note|recorder)|meeting (notes|recorder|memo)|speech to text|transcri\w+|диктофон|голосов\w+\s+замет|запис\w+\s+(голос|аудио)|catatan\s+suara|transkrip\w+)",
    "化验 / 报告解读": r"(lab\s?result|lab\s?report|blood\s?test|analysis\s?result|анализ\w*\s+(крови|биохим|гормон)|результат\w*\s+анализ|медицинск\w*\s+анализ|medical\s+report|lab\s+report)",
    "二手 / 物品估值": r"(resell|second\s?hand|used\s+(mobile\s+)?(phone|device|iphone|macbook)|buy\s?back|trade\s?in|device\s+(price|value|valuation|condition)|price\s+(evaluation|estimator)|sell\s+(your\s+)?old|с\/?ч\w*\s+телефон|оценк\w*\s+(техник|устройств))",
}

LABEL = {"in": "印度", "vn": "越南", "ru": "俄罗斯",
         "br": "巴西", "mx": "墨西哥", "id": "印尼"}


def load_rows():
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
    rows = []
    for x in items.values():
        rows.append({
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
        })
    for r in rows:
        r["ai"] = bool(DEEP.search(r["desc"][:800]) or DEEP.search(r["name"]))
    return rows


def main():
    rows = load_rows()
    print("全池 %d（六国 68 天非游戏）\n" % len(rows))

    print("=" * 118)
    print("【全 16 类格子】池大小不设阈值 —— 按「未兑现需求体量」排序")
    print("=" * 118)
    print("{:<18}{:>5}{:>5}{:>8}{:>13}{:>13}  {}".format(
        "格子", "池", "AI", "渗透", "累计评测", "机会分", "头部产品"))
    out = []
    for t, pat in TASKS.items():
        sub = []
        for x in rows:
            if BRAND.search(x["name"]):
                continue
            head = x["desc"][:250]
            if re.search(pat, x["name"], re.I) or re.search(pat, head, re.I):
                sub.append(x)
        if not sub:
            continue
        na = sum(1 for x in sub if x["ai"])
        v = sum((x["votes"] or 0) for x in sub)
        pen = na * 100.0 / len(sub)
        opp = v * (1 - pen / 100.0)
        top = sorted(sub, key=lambda y: -(y["votes"] or 0))[:2]
        out.append((t, len(sub), na, pen, v, opp, top))

    for t, n, na, pen, v, opp, top in sorted(out, key=lambda r: -r[5]):
        flag = ""
        if pen <= 20 and v >= 100000:
            flag = "★窗口"
        elif pen >= 55:
            flag = "✕红海"
        print("{:<18}池{:>4} AI{:>4} {:>6.1f}% {:>13,} {:>13,}  {} {}".format(
            t, n, na, pen, v, int(opp), flag,
            " ; ".join("%s(%s)" % (x["name"][:22], "{:,}".format(x["votes"] or 0)) for x in top)))

    # 逐格明细（只输出有窗口信号或红海信号的格子）
    print("\n" + "=" * 118)
    print("【明细】窗口格子（渗透≤20% 且累计评测≥10万）与新格子全部展开")
    print("=" * 118)
    for t, n, na, pen, v, opp, top in sorted(out, key=lambda r: -r[5]):
        if not ((pen <= 20 and v >= 100000) or t in
                ("语音 / 会议记录", "化验 / 报告解读", "二手 / 物品估值")):
            continue
        sub = [x for x in rows if t in [k for k in [t]] and False]
        print("\n▸ %s ｜ 池 %d ｜ AI %d（%.1f%%）｜ 累计评测 %s"
              % (t, n, na, pen, "{:,}".format(v)))
        for x in top:
            pass
        # 重新取该格全池
        pat = TASKS[t]
        sub = [x for x in rows if not BRAND.search(x["name"]) and
               (re.search(pat, x["name"], re.I) or re.search(pat, x["desc"][:250], re.I))]
        for x in sorted(sub, key=lambda y: -(y["votes"] or 0))[:8]:
            print("    %s %-36s | %-20s | %-10s | %-9s | %s评 | %s" % (
                "AI" if x["ai"] else "  ", x["name"][:36], x["dev"][:20],
                x["cat"][:10], ",".join(x["ccs"]),
                "{:,}".format(x["votes"] or 0), x["rel"]))
        # 国家分布
        cc_cnt = {}
        for x in sub:
            for cc in x["ccs"]:
                cc_cnt[cc] = cc_cnt.get(cc, 0) + 1
        print("    国家分布: %s" % ", ".join(
            "%s%d" % (LABEL.get(c, c), n2) for c, n2 in
            sorted(cc_cnt.items(), key=lambda kv: -kv[1])))

    json.dump({"tasks": list(TASKS.keys()),
               "cells": [{"task": t, "pool": n, "ai": na, "pen": round(pen, 1),
                          "votes": v, "opportunity": int(opp)}
                         for t, n, na, pen, v, opp, _ in out]},
              open(os.path.join(DATA, "six_full_matrix.json"), "w"),
              ensure_ascii=False, indent=1)
    print("\n→ data/six_full_matrix.json")


if __name__ == "__main__":
    main()
