# -*- coding: utf-8 -*-
"""第七版分析：六国 × 「AI 可改造任务」渗透率矩阵。

口径要点（每一处都改变过结论，别随手改）：
1. AI ≠ 名字带 AI。判定看「是否用了现代 AI 能力」：LLM 名 / нейросеть / IA 等，
   加 explain·summarize·recognize·detect·classify·generate·распозна·сгенерир 等
   理解与生成型动词。传统 OCR / 滤镜不算。
2. 任务归属只看 App 名称 或 描述前 250 字符（产品定位句）。
   用整段描述匹配会把 CNH do Brasil（农机金融）、Lojas Renner（服装零售）
   这类长描述里提到 scan 的 App 混进扫描池。
3. 剔除「线下服务客户端」（银行/电商/打车/外卖/运营商/政府/流媒体/约会），
   它们不是产品而是服务入口，AI 改造空间为零。

输入：data/six_all_desc.json（由 six_all_desc.py 生成）
"""
import json
import os
import re

BASE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(BASE, "data", "six_all_desc.json")

# ---------- 服务入口 / 大厂 / 零售 / 金融：统一剔除 ----------
BRAND = re.compile(r"""(?xi)(
\bbank|\bbanco|neobank|sberbank|сбербанк|tinkoff|тинькофф|втб|\bvtb\b|paytm|phonepe|mercado\s?pago|
picpay|nubank|akulaku|\bdana\b|\bovo\b|gopay|shopee|tokopedia|lazada|flipkart|myntra|amazon|wildberries|
\bozon\b|lamoda|\buber\b|\bola\b|lyft|\bgrab\b|gojek|\bmaxim\b|indrive|yandex|яндекс|zomato|swiggy|ifood|
rappi|deliveroo|talabat|netflix|hotstar|disney|prime\s?video|\bivi\b|\bwink\b|\bkion\b|fpt\s?play|myty|
\bvtv\b|airtel|vodafone|\bjio\b|viettel|mobifone|vinaphone|megafon|мегафон|beeline|билайн|\bmts\b|\bмтс\b|
gosuslugi|госуслуги|tinder|bumble|hinge|mamba|мамба|shaadi|facebook|instagram|telegram|whatsapp|wechat|
\bvk\b|viber|zalo|spotify|deezer|tiktok|kwai|twitter|burger|mcdonald|\bkfc\b|domino|subway|pizza|nestle|
starbucks|blinkit|zepto|instamart|bigbasket|jiomart|netshoes|centauro|make\s?mytrip|traveloka|caliente|
lojas\s|renner|coppel|oxxo|sams\s?club|atacad|metro|farmacias|ahorro|aerobus|volaris|viva\s?aero|
cnh|navi\b|popclub|linkaja|pospay|snapmint|jet\b|99\s?tecnologia|michat|xiaomi|ezviz|
hh:|headhunter|naukri|linkedin|glints|info\s?edge|
canva|capcut|adobe|microsoft|apple\s|google|kaspersky|meitu|picsart|lightricks|bending|snow\s|
wps|kingsoft|terabox|flextech|intsig)""")

# ---------- 13 类「AI 能改造」的任务 ----------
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
}

# ---------- 「现代 AI」判定：只认理解与生成型能力 ----------
DEEP = re.compile(r"""(?xi)(
(?<![a-zа-я])(ai|ии)(?![a-zа-я])|artificial intelligence|нейросет|искусственн\w*\s+интеллект|
intelig[êe]ncia artificial|inteligencia artificial|kecerdasan buatan|trí tuệ nhân tạo|人工智能|
\bllm\b|\bgpt|chatgpt|gemini|claude|copilot|deepseek|\bqwen\b|
explain\w*|summar\w+|recogni[sz]e\b|detect\w*\b|classif\w+|generat\w+|распозна\w+|сгенерир\w+|умный\s+помощник|подбер[её]т\s+(анализ|врач)|объясн\w*\s+(что\s+значит|показател)|подбор\w*\s+по\s+фото|по\s+фото\s+подбер|подбер\w*\s+по\s+фото)""")

LABEL = {"in": "印度", "vn": "越南", "ru": "俄罗斯",
         "br": "巴西", "mx": "墨西哥", "id": "印尼"}


def main():
    with open(SRC) as f:
        items = json.load(f)["items"]

    pool = []
    for x in items:
        if x["desc_len"] <= 0:
            continue
        if BRAND.search(x["name"] or ""):
            continue
        blob = x["desc"] or ""
        head = blob[:250]
        x["_ai"] = bool(DEEP.search(blob[:800]) or DEEP.search(x["name"] or ""))
        x["_tasks"] = [t for t, p in TASKS.items()
                       if re.search(p, x["name"] or "", re.I) or re.search(p, head, re.I)]
        if x["_tasks"]:
            pool.append(x)

    print("有描述 %d → 去服务客户端 → 命中任务 %d → 已用现代AI %d"
          % (len(items), len(pool), sum(1 for x in pool if x["_ai"])))

    print("\n{:<20}{:>6}{:>6}{:>9}{:>14}".format("任务", "池", "已AI", "渗透", "累计评测"))
    rows = []
    for t in TASKS:
        sub = [x for x in pool if t in x["_tasks"]]
        if len(sub) < 8:
            continue
        na = sum(1 for x in sub if x["_ai"])
        v = sum((x["votes"] or 0) for x in sub)
        rows.append((t, len(sub), na, na * 100.0 / len(sub), v, sub))
    for t, n, na, p, v, sub in sorted(rows, key=lambda r: r[3]):
        print("{:<20}池{:>4} AI{:>3} {:>6.1f}% 评测{:>14,}".format(t, n, na, p, v))

    print("\n=== 各国 × 任务（池>=6 且渗透<=20%）===")
    out = []
    for cc in ["in", "vn", "ru", "br", "mx", "id"]:
        s0 = [x for x in pool if cc in x["ccs"]]
        for t in TASKS:
            sub = [x for x in s0 if t in x["_tasks"]]
            if len(sub) < 6:
                continue
            na = sum(1 for x in sub if x["_ai"])
            p = na * 100.0 / len(sub)
            if p > 20:
                continue
            out.append((cc, t, len(sub), na, p,
                        sum((x["votes"] or 0) for x in sub), sub))
    for cc, t, n, na, p, v, sub in sorted(out, key=lambda r: -r[5]):
        top = sorted(sub, key=lambda y: -(y["votes"] or 0))[:2]
        print("{:<4}{:<20}池{:>3} AI{} {:>5.1f}% 评测{:>9,} | {}".format(
            LABEL[cc], t, n, na, p, v,
            " ; ".join("{} ({:,})".format(x["name"][:24], x["votes"] or 0) for x in top)))


if __name__ == "__main__":
    main()
