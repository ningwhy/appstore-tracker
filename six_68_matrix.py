# -*- coding: utf-8 -*-
"""68 天完整矩阵 + 与 66 天基线对比。
输出：
1) 13 类任务渗透率（68 天）vs 基线
2) 重点格子：新玩家进场检测（谁在 11-04/05 进入已有格子）
3) 掉榜检测
4) 已用 AI 的新增玩家（窗口是否被 AI 玩家抢走）
"""
import os, re, json, sys, time, urllib.request, urllib.parse

DATA = "/www/wwwroot/opening/data"
FOCUS = ["in", "vn", "ru", "br", "mx", "id"]
LABEL = {"in": "印度", "vn": "越南", "ru": "俄罗斯",
         "br": "巴西", "mx": "墨西哥", "id": "印尼"}
NEW_DAYS = {"2026-11-04", "2026-11-05"}
OLD_DAYS = {"2026-11-03"}
FP = re.compile(r"^snapshot_([a-z]{2})_\w+?_(\d{8})_\d+\.json$")
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"}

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
wps|kingsoft|terabox|flextech|intsig|meliuz|méliuz)""")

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
DEEP = re.compile(r"""(?xi)(
(?<![a-zа-я])(ai|ии)(?![a-zа-я])|artificial intelligence|нейросет|искусственн\w*\s+интеллект|
intelig[êe]ncia artificial|inteligencia artificial|kecerdasan buatan|trí tuệ nhân tạo|人工智能|
\bllm\b|\bgpt|chatgpt|gemini|claude|copilot|deepseek|\bqwen\b|
explain\w*|summar\w+|recogni[sz]e\b|detect\w*\b|classif\w+|generat\w+|распозна\w+|сгенерир\w+|умный\s+помощник|подбер[её]т\s+(анализ|врач)|объясн\w*\s+(что\s+значит|показател)|подбор\w*\s+по\s+фото|по\s+фото\s+подбер|подбер\w*\s+по\s+фото)""")


def lookup(ids, cc):
    out = {}
    for i in range(0, len(ids), 40):
        url = "https://itunes.apple.com/lookup?" + urllib.parse.urlencode(
            {"id": ",".join(ids[i:i+40]), "country": cc, "entity": "software"})
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=25) as r:
                js = json.loads(r.read().decode("utf-8", "replace"))
        except Exception as e:
            print("  fail %s %s" % (cc, e), file=sys.stderr)
            continue
        for it in js.get("results") or []:
            out[str(it.get("trackId"))] = it
        time.sleep(0.28)
    return out


def main():
    files = []
    for fn in os.listdir(DATA):
        m = FP.match(fn)
        if m and m.group(1) in FOCUS:
            files.append((m.group(1), m.group(2), fn))

    apps, all_days = {}, set()
    first_seen = {}
    day_chart = {}
    for cc, day, fn in files:
        d = "%s-%s-%s" % (day[:4], day[4:6], day[6:8])
        all_days.add(d)
        try:
            snap = json.load(open(os.path.join(DATA, fn)))
        except Exception:
            continue
        ct = snap.get("type") or "?"
        bucket = day_chart.setdefault((cc, d), set())
        for row in snap.get("charts") or []:
            aid = str(row.get("app_id") or "")
            if not aid:
                continue
            bucket.add(aid)
            e = apps.get(aid)
            if e is None:
                e = apps[aid] = {"aid": aid, "name": row.get("name") or "",
                                 "dev": row.get("developer") or "",
                                 "cat": row.get("category") or "",
                                 "cid": str(row.get("category_id") or ""),
                                 "rel": (row.get("releaseDate") or "")[:10],
                                 "url": row.get("url") or "",
                                 "ccs": {}, "charts": set(), "days": set()}
            e["ccs"].setdefault(cc, set()).add(d)
            e["charts"].add(ct)
            e["days"].add(d)
            if d < first_seen.get(aid, "9999"):
                first_seen[aid] = d

    ng = {k: v for k, v in apps.items() if v["cid"] != "6014"}
    nd = len(all_days)
    print("非游戏 %d，%d 天\n" % (len(ng), nd))

    # 新玩家 lookup（11-04/05 首现）
    delta = [v for v in ng.values() if first_seen[v["aid"]] in NEW_DAYS]
    by_cc = {}
    for v in delta:
        ccs = [c for c in FOCUS if c in v["ccs"]]
        by_cc.setdefault(ccs[0] if ccs else "us", []).append(v["aid"])
    meta = {}
    for cc, ids in sorted(by_cc.items()):
        meta.update(lookup(ids, cc))
    miss = [v["aid"] for v in delta if v["aid"] not in meta]
    if miss:
        meta.update(lookup(miss, "us"))

    # 已有描述库 + 新描述合并
    desc_db = {}
    p = os.path.join(DATA, "six_all_desc.json")
    if os.path.exists(p):
        for x in json.load(open(p))["items"]:
            desc_db[x["aid"]] = x

    # 🔴 两套字段名：iTunes lookup 原始结构用 description/userRatingCount/trackName/sellerName；
    #    six_all_desc.json 归一化后用 desc/votes/rating/name/dev。取不到就是全空 → 池子塌陷。
    def norm(m):
        if not m:
            return {}
        return {
            "desc": m.get("description") or m.get("desc") or "",
            "name": m.get("trackName") or m.get("name") or "",
            "dev": m.get("sellerName") or m.get("dev") or "",
            "votes": m.get("userRatingCount") if m.get("userRatingCount") is not None else m.get("votes"),
            "rating": m.get("averageUserRating") if m.get("averageUserRating") is not None else m.get("rating"),
        }

    rows_all = []
    for v in ng.values():
        m = norm(meta.get(v["aid"])) or norm(desc_db.get(v["aid"])) or {}
        blob = m.get("desc") or ""
        name = v["name"] or m.get("name") or ""
        dev = m.get("dev") or v["dev"]
        votes = m.get("votes")
        rating = m.get("rating")
        head = blob[:250]
        ai = bool(DEEP.search(blob[:800]) or DEEP.search(name))
        ts = []
        if not BRAND.search(name):
            for t, pat in TASKS.items():
                if re.search(pat, name, re.I) or re.search(pat, head, re.I):
                    ts.append(t)
        rows_all.append({
            "aid": v["aid"], "name": name, "dev": dev, "cat": v["cat"],
            "rel": v["rel"], "url": v["url"], "days": len(v["days"]),
            "dayset": sorted(v["days"]),
            "ncc": len(v["ccs"]), "ccs": sorted(v["ccs"]), "charts": sorted(v["charts"]),
            "first": first_seen[v["aid"]], "votes": votes, "rating": rating,
            "ai": ai, "tasks": ts, "desc": blob[:1400],
            "is_new": first_seen[v["aid"]] in NEW_DAYS,
        })

    json.dump({"meta": {"n_days": nd, "n_pool": len(ng), "n_delta": len(delta)},
               "items": rows_all},
              open(os.path.join(DATA, "six_matrix_68d.json"), "w"), ensure_ascii=False)

    # ---- 1. 渗透率：同一次运行同时算 68 天窗口与 66 天窗口（真 diff，不用硬编码基线）----
    CUT = "2026-11-03"

    def stats(rows, t):
        sub = [x for x in rows if t in x["tasks"]]
        na = sum(1 for x in sub if x["ai"])
        return len(sub), na, sum((x["votes"] or 0) for x in sub)

    rows_66 = [x for x in rows_all if any(d <= CUT for d in x["dayset"])]
    print("=== 68 天窗口 vs 66 天窗口（同源 diff）===")
    print("68天池 %d（含描述 %d） / 66天池 %d" % (
        len(rows_all), sum(1 for x in rows_all if x["desc"]),
        len(rows_66)))
    print("{:<20}{:>5}{:>5}{:>7}{:>13}  |  {:<5}{:>5}{:>7}{:>13}  {}".format(
        "任务", "池68", "AI", "渗透", "评测68", "池66", "AI", "渗透", "评测66", "Δ"))
    for t in TASKS:
        n8, na8, v8 = stats(rows_all, t)
        n6, na6, v6 = stats(rows_66, t)
        if max(n8, n6) < 8:
            continue
        p8 = na8 * 100.0 / n8 if n8 else 0
        p6 = na6 * 100.0 / n6 if n6 else 0
        dp = p8 - p6
        mark = ""
        if dp >= 1.0:
            mark = "⬆ 窗口被抢"
        elif dp <= -1.0:
            mark = "⬇ 窗口打开"
        print("{:<20}池{:>3} AI{:>3} {:>6.1f}% 评测{:>13,}  |  池{:>3} AI{:>3} {:>6.1f}% 评测{:>13,}  {:+.1f}pp {}".format(
            t, n8, na8, p8, v8, n6, na6, p6, v6, dp, mark))

    # ---- 2. 重点格子新玩家 ----
    print("\n=== 新入榜（11-04/05）且命中可AI化任务的玩家 ===")
    np_ = [x for x in rows_all if x["is_new"] and x["tasks"]]
    if not np_:
        print("   （无）")
    for x in sorted(np_, key=lambda y: -(y["votes"] or 0)):
        print("   %s %-32s | %-20s | %s | 天%d | %s评 | %s" % (
            "AI" if x["ai"] else "  ", x["name"][:32], (x["dev"] or "")[:20],
            ",".join(x["tasks"]), x["days"], "{:,}".format(x["votes"] or 0), x["rel"]))

    # ---- 3. 掉榜 ----
    print("\n=== 11-03 → 11-05 掉榜（历史体量大的）===")
    gone = []
    for cc in FOCUS:
        s0 = day_chart.get((cc, "2026-11-03"), set())
        s1 = day_chart.get((cc, "2026-11-05"), set())
        for aid in s0 - s1:
            if aid in ng:
                gone.append((cc, ng[aid]))
    key = [x for x in gone if len(x[1]["days"]) >= 30 or len(x[1]["ccs"]) >= 3]
    for cc, v in sorted(key, key=lambda x: -len(x[1]["days"]))[:24]:
        print("   %-4s %-36s | %-20s | 历史天%3d | %s" % (
            LABEL[cc], v["name"][:36], (v["dev"] or "")[:20],
            len(v["days"]), ",".join(sorted(v["ccs"]))))
    print("   掉榜条目共 %d" % len(gone))

    # ---- 4. 新入榜的 AI 玩家 ----
    print("\n=== 新入榜且用现代AI的玩家（窗口是否被抢）===")
    for x in sorted([y for y in rows_all if y["is_new"] and y["ai"]],
                    key=lambda y: -(y["votes"] or 0)):
        print("   %-36s | %-20s | %-14s | 天%d | %s | %s评 | %s" % (
            x["name"][:36], (x["dev"] or "")[:20], x["cat"][:14], x["days"],
            ",".join(x["ccs"]), "{:,}".format(x["votes"] or 0), x["rel"]))

    # ---- 5. 只看新增两日新入场者：窗口是否被抢（纯增量口径，不被稀释效应污染）----
    print("\n=== 重点格子：仅 11-04/05 新入场者（纯增量口径）===")
    print("{:<20}{:>6}{:>6}{:>8}   {}".format("任务", "新进", "AI", "新进AI率", "名单"))
    for t in ["外勤取证拍照", "宗教 / 诵经", "文档扫描 / OCR", "名片 / 单据归档",
              "医疗 / 症状 / 用药", "翻译 / 口语互译", "语音 / 会议记录"]:
        sub = [x for x in rows_all if x["is_new"] and t in x["tasks"]]
        if not sub:
            continue
        na = sum(1 for x in sub if x["ai"])
        names = "; ".join("%s(%s%s,%s评)" % (
            x["name"][:22], "AI/" if x["ai"] else "",
            ",".join(x["ccs"]), "{:,}".format(x["votes"] or 0)) for x in sub[:6])
        print("{:<20}{:>6}{:>6}{:>8}   {}".format(
            t, len(sub), na, "{:.1f}%".format(na * 100.0 / len(sub)), names))
    print("   （新入场总 %d，其中带 AI 标记 %d）" % (
        len([x for x in rows_all if x["is_new"]]),
        len([x for x in rows_all if x["is_new"] and x["ai"]])))


if __name__ == "__main__":
    main()
