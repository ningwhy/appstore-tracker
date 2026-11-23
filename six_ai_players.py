# -*- coding: utf-8 -*-
"""第八版：外勤取证格子的 AI 玩家监控（精准版）。

🔴 上一版 CONTEXT 太宽，47 个命中里混进了 Налоги ФЛ（税务）、Дневник МЭШ（学校电子日记）、
Microsoft Word、Yazio（卡路里）等完全无关的产品 → 结论会被污染。
本版把语义限定在「外勤/现场/工单/巡检」上，并逐条打印 AI 命中词供人工复核。

Q3 的正确问法：不是「六国有没有 AI + 现场的产品」，而是
「有没有产品同时具备 (a) 外勤取证定位 (b) 现代 AI 能力」。
"""
import json
import os
import re

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")

DEEP = re.compile(r"""(?xi)(
(?<![a-zа-я])(ai|ии)(?![a-zа-я])|artificial intelligence|нейросет|искусственн\w*\s+интеллект|
intelig[êe]ncia artificial|inteligencia artificial|kecerdasan buatan|trí tuệ nhân tạo|人工智能|
\bllm\b|\bgpt|chatgpt|gemini|claude|copilot|deepseek|\bqwen\b|
explain\w*|summar\w+|recogni[sz]e\b|detect\w*\b|classif\w+|generat\w+|распозна\w+|сгенерир\w+|умный\s+помощник|подбер[её]т\s+(анализ|врач)|объясн\w*\s+(что\s+значит|показател)|подбор\w*\s+по\s+фото|по\s+фото\s+подбер|подбер\w*\s+по\s+фото)""")

FIELD = re.compile(r"""(?xi)(
site\s?visit|site\s?inspection|field\s?(work|service|engineer)|proof\s+of\s+work|
contractor|inspection\s+(report|photo|app)|daily\s+(site\s+)?(report|log)|progress\s+(report|photo)|
jurnal\s+lapangan|lapangan|izin\s+kerja|tukang|mandor|supervisor\s+lapangan|
черт[её]ж|объект\s+работ|акт\s+(выполненн|сдач)|исполнител[ья]|строительств\w*|монтаж\w*|
подрядчик\w*|объект\w*|работа\s+на\s+объект)""")

FIELD_PAT = re.compile(r"""(?xi)(
time\s?mark|timestamp\s?(camera|photo)|gps\s?(map\s?)?camera|geo\s?tag|
watermark\s?(camera|photo)|фото с геолокац)""")
# 🔴 陷阱：(?x) verbose 模式下「空格 + ?」里的空格是【字面空格】，
#    所以 `timestamp ?(camera|photo)` 会去匹配 "timestamp camera" 而不是
#    "timestampcamera"/"timestamp camera" 都行 → 池子从 9 塌到 2。
#    正确写法：量词前一律用 \s? 而不是 空格+?。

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

    print("=" * 96)
    print("A｜外勤取证格子全池逐个查 AI 命中（人工可复核）")
    print("=" * 96)
    field = [x for x in rows
             if FIELD_PAT.search(x.get("name") or "") or
             FIELD_PAT.search((x.get("desc") or "")[:250])]
    print("池 %d 个\n" % len(field))
    ai_n = 0
    for x in sorted(field, key=lambda y: -(y.get("votes") or 0)):
        d = x.get("desc") or ""
        m = DEEP.search(d[:800]) or DEEP.search(x.get("name") or "")
        if m:
            ai_n += 1
        print("  %-40s AI=%-5s 命中=%-16s %s评 %s" % (
            x["name"][:40], bool(m), (m.group(0)[:16] if m else "-"),
            "{:,}".format(x.get("votes") or 0), ",".join(x.get("ccs") or [])))
    print("\n→ 外勤取证格子 AI 渗透：%d / %d" % (ai_n, len(field)))

    print("\n" + "=" * 96)
    print("B｜六国全池：同时具备「外勤/现场语义」与「现代 AI」的玩家")
    print("=" * 96)
    hits = []
    for x in rows:
        d = x.get("desc") or ""
        blob = (d[:1500] + " " + (x.get("name") or ""))
        m = DEEP.search(d[:1500]) or DEEP.search(x.get("name") or "")
        if m and FIELD.search(blob):
            hits.append((x, m.group(0)))
    print("命中 %d 个" % len(hits))
    for x, g in sorted(hits, key=lambda t: -(t[0].get("votes") or 0)):
        print("   %-38s | %-18s | %-9s | %s评 | AI词=%s" % (
            x["name"][:38], (x.get("dev") or "")[:18],
            ",".join(x.get("ccs") or [])[:9],
            "{:,}".format(x.get("votes") or 0), g))

    print("\n" + "=" * 96)
    print("C｜该语义下最有价值的「未被兑现」形态：外勤取证 + 单据/日报 语义")
    print("=" * 96)
    REPORT = re.compile(r"""(?xi)(
daily\s+(site\s+)?report|daily\s+log|jurnal\s+harian|laporan\s+harian|
отчет\w*\s+(по\s+объект|за\s+смену)|журнал\s+(работ|выполненн)|act\s+of\s+work|
timesheet|time\s?sheet|sertifikat\s+serah|terima\s+kasih|serah\s+terima|
voucher|claim\s+form|reimbursement)""")
    rep = []
    for x in rows:
        d = x.get("desc") or ""
        if REPORT.search(d[:1500]) or REPORT.search(x.get("name") or ""):
            rep.append(x)
    print("命中 %d 个（含单据/日报语义的全部产品）" % len(rep))
    for x in sorted(rep, key=lambda y: -(y.get("votes") or 0))[:16]:
        ai = bool(DEEP.search((x.get("desc") or "")[:800]) or DEEP.search(x.get("name") or ""))
        print("   %s %-38s | %-18s | %-9s | %s评" % (
            "AI" if ai else "  ", x["name"][:38], (x.get("dev") or "")[:18],
            ",".join(x.get("ccs") or [])[:9], "{:,}".format(x.get("votes") or 0)))


if __name__ == "__main__":
    main()
