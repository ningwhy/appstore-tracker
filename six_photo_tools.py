# -*- coding: utf-8 -*-
"""第九版：拍照辅助需求包全景扫描（六国 68 天真实数据）。

用户问题：拍照滤镜的原理是什么？能不能做「元滤镜」产品（AI 帮助制作与售卖滤镜）？
拍照过程中还有哪些需求（水印、去路人等）？

本脚本扫描的是**「拍照辅助 / 图像处理工具」这一整族**，而不是消费端滤镜 App。
口径与 v7/v8 一致：
1. 任务归属只看 名称 或 描述前 250 字符
2. AI 判定只认 LLM 名 + 理解/生成型动词（传统 OCR / 滤镜不算「现代 AI」）
3. 剔除线下服务客户端（银行/电商/打车/…）

🔴 本脚本新增的关键拆分：**「消费端用滤镜拍照」 vs 「制作端做滤镜」**
   - 前者：VSCO / Lightroom / Huji 等（拍完直接套预设）
   - 后者：卖 .cube / 卖 LUT / 做预设包 —— 这才是「元滤镜」所在的位置
   两者评测量级差一个数量级，必须分开算。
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
rappi|deliveroo|talabat|netflix|hotstar|disney|prime\s?video|\bbivi\b|\bkion\b|fpt\s?play|myty|
\bvtv\b|airtel|vodafone|\bjio\b|viettel|mobifone|vinaphone|megafon|мегафон|beeline|билайн|\bmts\b|\bмтс\b|
gosuslugi|госуслуги|tinder|bumble|hinge|mamba|мамба|shaadi|facebook|telegram|whatsapp|wechat|
\bvk\b|viber|zalo|spotify|deezer|tiktok|kwai|\btwitter\b|\bburger\b|mcdonald|\bkfc\b|domino|subway|pizza|nestle|
starbucks|blinkit|zepto|instamart|bigbasket|jiomart|netshoes|centauro|make\s?mytrip|traveloka|caliente|
lojas\s|renner|coppel|oxxo|sams\s?club|atacad|\bmetro\b|farmacias|ahorro|aerobus|volaris|viva\s?aero|
cnh|navi\b|popclub|linkaja|pospay|snapmint|jet\b|99\s?tecnologia|michat|xiaomi|ezviz|
hh:|headhunter|naukri|linkedin|glints|info\s?edge|revolut|olx|avito|\bsnapchat\b)""")
# 🔴 修正 1：删掉 \bwink\b —— 「Wink: Video Enhancer & Editor」(38万评) 是真实摄影工具，不是 Wink 社交App。
#    加 \bsnapchat\b 替代：Snapchat 是 AR 面具滤镜(152万评)，属消费端但需单列，不能混进色彩滤镜池。

DEEP = re.compile(r"""(?xi)(
(?<![a-zа-я])(ai|ии)(?![a-zа-я])|artificial intelligence|нейросет|искусственн\w*\s+интеллект|
intelig[êe]ncia artificial|inteligencia artificial|kecerdasan buatan|trí tuệ nhân tạo|人工智能|
\bllm\b|\bgpt|chatgpt|gemini|claude|copilot|deepseek|\bqwen\b|
explain\w*|summar\w+|recogni[sz]e\b|detect\w*\b|classif\w+|generat\w+|распозна\w+|сгенерир\w+)""")

# ══════════ 拍照辅助需求包全景 ══════════
TASKS = {
    # —— 消费端：套预设拍照 / 修图 ——
    # 🔴 修正 2：拆成「色彩滤镜」与「广义滤镜(含AR面具)」两格。
    #    Snapchat(152万评) 是 AR 面具不是色彩滤镜，混池会让滤镜格子虚高 78%。
    "滤镜预设（消费端·色彩）": r"(film\s?look|film\s?emulat|胶片相机|胶片感|lut\s?look|look\s?up\s?table|\blut\b|color\s?filter|色彩滤镜|滤镜预设)",
    # 🔴 修正 6：filter 必须加词边界，否则 X 的文案 "raw and unfiltered" 会被判成滤镜工具(93万评)。
    #    同类噪音：unfiltered / filtering / filter out / water filter / filtered。
    "滤镜预设（消费端·广义）": r"((?<!un)(?<!water )\bfilters?\b(?!\s+(out|ing)\b)|presets?|\blut\b|film\s?look|film\s?emulat|胶片|滤镜|tone|look\s?up\s?table)",
    # 🔴 修正 3：原正则 `r移除.*路人` 里的 r 是原始字符串前缀被当字面量 → 中文永不匹配。
    #    同时补齐 inpaint / object remover / photobomber 等主流写法。
    "去路人 / 去物体": r"(remove\s+(people|person|persons|objects?|object|photobomber|stranger|unwanted)|erase\s+(people|person|objects?|object)|delete\s+(people|persons?|objects?|object)|magic\s+eraser|cleanup\s+photo|clean\s+up\s+(photo|picture)|clear\s+photo|inpaint|object\s+remov|remove\s+unwanted|移除.*路人|去掉路人|消除路人|去除路人|删除路人|清除路人)",
    "去背景 / 抠图": r"(remove\s+background|background\s+remover|transparent\s+background|cut\s?out|抠图|换背景|background\s+changer)",
    "扩图 / 补全": r"(expand\s+(image|photo|picture)|outpaint|generative\s+fill|uncrop|extend\s+(photo|image)|扩图)",
    "画质修复 / 放大": r"(upscale|enhance\s+(photo|image|quality)|deblur|denoise|photo\s+repair|fix\s+(blur|noise)|photo\s+restor|restor\w*\s+photo|超分|画质|修复\s+老照片)",
    "老照片修复 / 上色": r"(old\s+photo|photo\s+restor|restore\s+(old|photo)|colori[sz]\w*\s+(old|photo)|face\s+enhance|photo\s+enhance\s+face|老照片|照片上色|retro\s+photo)",
    "美颜 / 磨皮 / 瘦脸": r"(beauty\s+(cam|filter|mode|face)|skin\s+smooth|smooth\s+skin|face\s+(reshape|slim|beauty)|美颜|磨皮|瘦脸)",
    "拼图 / 长图 / 排版": r"(collage\s*(maker|creator|app)|photo\s*grid|poster\s*(maker|creator)|拼图|长图|九宫格|montage\s*maker)",
    # —— 拍摄现场辅助 ——
    # 🔴 修正 4（关键）：watermark 有两极语义，混池导致「水印格子 215 万评」是假象。
    #    "Free with No Watermark"/"without ads or watermarks" = 无水印承诺（去水印侧），不是水印工具。
    #    越南 Ubiquiti Labs 的剪辑 App(209万评) 就是这样混进来 → 单池撑起 97% 的数字。
    #    只认「添加水印」语义：add/custom watermark + brand kit + logo stamp + 中文水印词。
    "水印 / 品牌标注": r"(add\s+(a\s+)?(custom\s+)?watermark|watermark\s+(to\s+(your\s+)?(camera|photos?|images?|pictures?)|stamp|on\s+photo)|custom\s+watermark|brand(ing)?\s+(kit|stamp|label)|logo\s+(stamp|overlay)|添加水印|加水印|水印相机|时间水印|定制水印|品牌水印)",
    "去水印": r"(remove\s+watermark|watermark\s+remov|去水印|去除水印|无水印|no\s+watermark|without\s+(ads\s+or\s+)?watermarks?|free\s+with\s+no\s+watermark)",
    "拼贴画 / 手动拼贴": r"(collage\s*(maker|creator|app)|拼图|贴纸|sticker\s*(book|pack|editor)|拍照拼图)",
    "画质/构图辅助（拍摄时）": r"(grid\s+(line|guide)|composition\s+(guide|helper)|rule\s+of\s+thirds|level\s+(meter|guide)|horizon\s+(level|guide)|构图|水平仪|网格线)",
    # —— 制作端：卖滤镜/预设 ——
    "LUT / 预设制作与售卖": r"(\.cube\b|lut\s*(maker|creator|generator|pack|collection|bundle|market)|preset\s*(maker|creator|pack|bundle|market|store|shop|seller)|make\s+(your\s+own\s+)?(lut|filter|preset)|sell\s+(your\s+)?(lut|filter|preset)|filter\s+(market|store|shop|pack|collection)|перепродаж\w*\s+(фильтр|пресет))",
    "批量处理 / 调色管线": r"(batch\s+(edit|process|convert|renam)|bulk\s+(edit|process|convert)|pipeline|bulk\s*mode|mass\s+(rename|convert))",
    "色彩管理 / 校色": r"(color\s*(profile|management)|icc\s*profile|calibrat\w+|monitor\s+calibrat|display\s?p3|rec\.?709|rec\.?2020|色彩管理|校色|显示器校准)",
    # —— 商业/专业辅助 ——
    "客户交付 / 选片": r"(client\s+(gallery|proofing|review)|proofing\s+(gallery|app)|gallery\s+for\s+(clients|photographers)|选片|客户审片|交付给客户|album\s+proof)",
    "版权 / 水印溯源": r"(c2pa|content\s+credentials|exif\s+(strip|remov|edit)|copyright\s+(protect|watermark)|exif\s*(remov|strip)|隐私|去除\s*exif)",
}

# 消费端 vs 制作端：把这几类明确归到「制作端」
MAKE_SIDE = {"LUT / 预设制作与售卖", "批量处理 / 调色管线", "色彩管理 / 校色",
              "客户交付 / 选片", "版权 / 水印溯源"}
# 消费端：套预设拍照 / 修图
CONSUME_SIDE = {"滤镜预设（消费端·色彩）", "滤镜预设（消费端·广义）"}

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
            "price": x.get("price") or "",
        })
    for r in rows:
        r["ai"] = bool(DEEP.search(r["desc"][:800]) or DEEP.search(r["name"]))
    return rows


def main():
    rows = load()
    print("全池 %d（六国 68 天非游戏）\n" % len(rows))

    print("=" * 122)
    print("【拍照辅助需求包全景】按「累计评测 × (1 − AI渗透)」排序")
    print("=" * 122)
    print("{:<22}{:>5}{:>5}{:>8}{:>13}{:>12}  {}".format(
        "需求包", "池", "AI", "渗透", "累计评测", "机会分", "判定"))

    cells = []
    for t, pat in TASKS.items():
        sub = []
        for x in rows:
            # 🔴 修正 5：BRAND 判定查 name + dev，不查 desc。
            #    desc 里的 instagram/twitter/whatsapp 绝大多数是「分享到…」噪音，
            #    早期版本用它把 SCRL 拼贴画、filmhwa 滤镜等真产品误杀了。
            if BRAND.search(x["name"] + " " + x["dev"]):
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
        cells.append((t, sub, na, pen, v, opp))

    for t, sub, na, pen, v, opp in sorted(cells, key=lambda r: -r[5]):
        if pen <= 15 and v >= 100000:
            flag = "★窗口"
        elif pen >= 55 and v >= 100000:
            flag = "✕红海"
        elif v < 20000:
            flag = "·体量小"
        else:
            flag = "~中位"
        top = sorted(sub, key=lambda y: -(y["votes"] or 0))[:2]
        print("{:<22}池{:>4} AI{:>4} {:>6.1f}% {:>13,} {:>12,}  {} {}".format(
            t, len(sub), na, pen, v, int(opp), flag,
            " ; ".join("%s(%s)" % (x["name"][:20], "{:,}".format(x["votes"] or 0)) for x in top)))

    print("\n" + "=" * 122)
    print("【消费端 vs 制作端】关键分水岭")
    print("=" * 122)
    consume = [c for c in cells if c[0] in CONSUME_SIDE]
    make = [c for c in cells if c[0] in MAKE_SIDE]
    for label, group in (("消费端（套预设拍照/修图）", consume), ("制作端（卖滤镜/预设/交付）", make)):
        print("\n▸ %s" % label)
        for t, sub, na, pen, v, opp in group:
            print("   %-22s 池%3d  AI%2d (%5.1f%%)  评测 %12s" % (
                t, len(sub), na, pen, "{:,}".format(v)))
            for x in sorted(sub, key=lambda y: -(y["votes"] or 0))[:6]:
                print("       %-40s | %-18s | %-9s | %s评 | %s" % (
                    x["name"][:40], x["dev"][:18], ",".join(x["ccs"])[:9],
                    "{:,}".format(x["votes"] or 0), x["rel"]))

    # 制作端深挖：定价 + 是否有付费模式
    print("\n" + "=" * 122)
    print("【制作端深挖】这些产品卖什么、怎么收费、是不是一个人能做的规模")
    print("=" * 122)
    for t, sub, na, pen, v, opp in make:
        if t not in ("LUT / 预设制作与售卖", "客户交付 / 选片", "批量处理 / 调色管线"):
            continue
        print("\n▸ %s ｜ 池 %d ｜ AI %d（%.1f%%）｜ 评测 %s" % (
            t, len(sub), na, pen, "{:,}".format(v)))
        for x in sorted(sub, key=lambda y: -(y["votes"] or 0)):
            paid = "💰" if x["price"] and "Free" not in str(x["price"]) else "  "
            ai = "AI" if x["ai"] else "  "
            print("   %s %s %-38s | %-17s | %-9s | %7s评 | %-12s | %s" % (
                paid, ai, x["name"][:38], x["dev"][:17], ",".join(x["ccs"])[:9],
                "{:,}".format(x["votes"] or 0), str(x["price"])[:12], x["rel"]))
            d = (x["desc"] or "").replace("\n", " ")[:230]
            print("        %s" % d)

    json.dump([{"task": t, "pool": len(sub), "ai": na, "pen": round(pen, 1),
                "votes": v, "opportunity": int(opp)} for t, sub, na, pen, v, opp in cells],
              open(os.path.join(DATA, "six_photo_tools.json"), "w"),
              ensure_ascii=False, indent=1)
    print("\n→ data/six_photo_tools.json")


if __name__ == "__main__":
    main()
