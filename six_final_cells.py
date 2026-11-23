# -*- coding: utf-8 -*-
"""第八版最终口径：六国 × AI 改造格子（收紧污染后的定稿）。

🔴 上一版全量表暴露的四类口径污染，本脚本逐一修掉：

1. 翻译格子混入《古兰经》/《圣经》App
   —— 经文逐句翻译 ≠ 跨语言口语互译，两者用户和场景完全不同。
   修：翻译格子排除 宗教类（quran/bible/psalm/gita/…）。

2. 医疗格子混入在线药店（Apteka.ru / Аптека Апрель，23.7 万评）
   —— 药品电商是「服务入口」不是「工具」，AI 改造空间为零，
   和「用药提醒」这种真工具混算会让该格子的评测量虚高 20 倍。
   修：医疗格子剔除 pharmacy/аптека/лекарств+заказ 品牌。

3. 二手估值格子混入股票 App（Groww Stocks，21.6 万评）
   —— 匹配到了 resell/price 相关表述，与「二手设备估值」无关。
   修：二手格子要求出现 设备类词（phone/device/iphone/macbook/техник…）。

4. 化验格子正则漏了裸词 `анализы`
   —— 导致 Хеликс 这类俄语「化验单解读」产品被漏检。

另外补一条新判据（第八版新增，重要）：
   「服务平台的 AI 增值层」不等于「独立可做的格子」。
   Хеликс(MEDZUM) 有 3,645 评、100% AI 渗透，但它是
   「在线预约检验 + 线下采样 + AI 解读」的医疗服务平台，
   牌照壁垒极高、n=2 样本不足 → 记为「模式验证」而非「格子」。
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

# 🔴 第八版新增：在线药店 / 药品电商 —— 服务入口，AI 改造空间为零
PHARMACY = re.compile(r"""(?xi)(
apteka|аптек|pharmacy|pharmacies|farmacia|farmácias|лекарств\w*\s+достав|medicines?\s+delivery|
drug\s?store|обув\w*\s+аптек)""")

# 🔴 第八版新增：宗教类 —— 经文翻译 ≠ 口语互译
RELIGION = re.compile(r"""(?xi)(
quran|qur.an|b[íi]blia|bible|psalm|tajweed|gita\b|mantra|surah|ayat|hadith|коран|библия|al\s?quran)""")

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
    "语音 / 会议记录": r"(voice (memo|note|recorder)|meeting (notes|recorder|memo)|speech to text|transcri\w+|диктофон|голосов\w+\s+замет|запис\w+\s+(голос|аудио)|catatan\s+suara|transkrip\w+)",
    # 🔴 补漏裸词 анализы，但必须排除「金融分析」语境
    #    Kimi 匹配到 "в финансовом анализе"、Investing.com 匹配到 "анализа"（=in analysis）
    #    → 俄语「化验单」必须与检验名词 / 指标 / 解读 共现
    #    🔴 注意：不能用裸词 анализ\w* —— 俄语形容词属格（анализа/анализе）
    #       与金融语境完全同形，字面无法区分，只能靠共现词消歧。
    "化验 / 报告解读": r"(lab\s?result|lab\s?report|blood\s?test|analysis\s?result|medical\s+report|"
                        r"экспресс\s?анализ|"
                        r"анализ\w*\s+(крови|биохим\w*|гормон\w*|мочи|кал\w*|общ\w*\s+анализ)|"
                        r"анализы\s+(и|на|для|по|можно|заказ)|"
                        r"(показател\w+|расшифровк\w+|расшифровка|здоров\w*)\s+анализ|"
                        r"анализ\w*\s+здоров|медицинск\w*\s+анализ|"
                        r"кров\w*\s+(анализ|исследован)|"
                        r"research\w*\s+lab|laboratory\s+result)",
    # 🔴 收紧：必须同时出现设备类词；trade-in 必须带连字符或后接设备词
    #    Groww 匹配到 "trade in"（股票交易语境）→ trade-in 单独不成立
    "二手 / 物品估值": r"((used|old|second\s?hand)\s+(mobile\s+)?(phone|device|iphone|macbook|tablet|laptop|watch)|"
                        r"buy\s?back|trade[\s-]?in\s+(your\s+)?(old\s+)?(phone|device|iphone)|"
                        r"device\s+(price|value|valuation|condition)|price\s+(evaluation|estimator)|"
                        r"sell\s+(your\s+)?old\s+(phone|device)|"
                        r"с\/?ч\w*\s+телефон|оценк\w*\s+(техник|устройств))",
}

# 逐格子的额外排除规则
EXCLUDE = {
    "翻译 / 口语互译": RELIGION,
    "医疗 / 症状 / 用药": PHARMACY,
    "语言学习 / 口语": RELIGION,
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

    print("=" * 120)
    print("【定稿】16 类格子 · 池大小不设阈值 · 污染已剔除 · 按「未兑现需求体量」排序")
    print("=" * 120)
    print("{:<18}{:>5}{:>5}{:>8}{:>13}{:>12}  {}".format(
        "格子", "池", "AI", "渗透", "累计评测", "机会分", "判定"))
    out = []
    for t, pat in TASKS.items():
        exc = EXCLUDE.get(t)
        sub = []
        for x in rows:
            if BRAND.search(x["name"]):
                continue
            if exc and exc.search(x["name"]):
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
        out.append((t, len(sub), na, pen, v, opp, sub))

    for t, n, na, pen, v, opp, sub in sorted(out, key=lambda r: -r[5]):
        flag = "✕红海" if pen >= 55 else ("★窗口" if pen <= 20 and v >= 50000 else "")
        top = sorted(sub, key=lambda y: -(y["votes"] or 0))[:2]
        print("{:<18}池{:>4} AI{:>4} {:>6.1f}% {:>13,} {:>12,}  {} {}".format(
            t, n, na, pen, v, int(opp), flag,
            " ; ".join("%s(%s)" % (x["name"][:20], "{:,}".format(x["votes"] or 0)) for x in top)))

    print("\n" + "=" * 120)
    print("【明细】窗口格子 + 新格子 + 三个重点格子")
    print("=" * 120)
    for t, n, na, pen, v, opp, sub in sorted(out, key=lambda r: -r[5]):
        show = (pen <= 20 and v >= 50000) or t in (
            "语音 / 会议记录", "化验 / 报告解读", "二手 / 物品估值",
            "外勤取证拍照", "宗教 / 诵经", "文档扫描 / OCR")
        if not show:
            continue
        print("\n▸ %s ｜ 池 %d ｜ AI %d（%.1f%%）｜ 累计评测 %s ｜ 机会分 %s"
              % (t, n, na, pen, "{:,}".format(v), "{:,}".format(int(opp))))
        for x in sorted(sub, key=lambda y: -(y["votes"] or 0))[:8]:
            print("    %s %-36s | %-20s | %-10s | %-9s | %s评 | %s" % (
                "AI" if x["ai"] else "  ", x["name"][:36], x["dev"][:20],
                x["cat"][:10], ",".join(x["ccs"]),
                "{:,}".format(x["votes"] or 0), x["rel"]))
        cc_cnt = {}
        for x in sub:
            for cc in x["ccs"]:
                cc_cnt[cc] = cc_cnt.get(cc, 0) + 1
        print("    国家分布: %s" % ", ".join(
            "%s%d" % (LABEL.get(c, c), n2) for c, n2 in
            sorted(cc_cnt.items(), key=lambda kv: -kv[1])))

    json.dump({"cells": [{"task": t, "pool": n, "ai": na, "pen": round(pen, 1),
                          "votes": v, "opportunity": int(opp)}
                         for t, n, na, pen, v, opp, _ in out]},
              open(os.path.join(DATA, "six_final_cells.json"), "w"),
              ensure_ascii=False, indent=1)
    print("\n→ data/six_final_cells.json")


if __name__ == "__main__":
    main()
