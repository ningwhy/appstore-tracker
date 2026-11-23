#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""探测候选国家的 App Store RSS 榜单是否有真实数据。

用途：扩采集国家清单前，先用实测数据筛掉「有店面但榜单 0 条」的国家
（孟加拉 bd / 埃塞俄比亚 et 就是这种情况），以及完全无店面的国家（伊朗 ir）。

用法：python3 probe_countries.py            # 跑全部候选
      python3 probe_countries.py gb fr ca   # 只跑指定国家
"""
import sys
import json
import time
import datetime
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError

BASE = "https://itunes.apple.com"
UA = "Mozilla/5.0 (compatible; appstore-tracker/1.0)"
FEED = {
    "free": "topfreeapplications",
    "paid": "toppaidapplications",
    "grossing": "topgrossingapplications",
}

# 全球人口 > 2000 万的国家（UN WPP 2024 / 2025 估算），含 Apple 店面代码
CANDIDATES = [
    ("gb", "英国", "United Kingdom", "🇬🇧"),
    ("fr", "法国", "France", "🇫🇷"),
    ("ca", "加拿大", "Canada", "🇨🇦"),
    ("kr", "韩国", "South Korea", "🇰🇷"),
    ("it", "意大利", "Italy", "🇮🇹"),
    ("es", "西班牙", "Spain", "🇪🇸"),
    ("au", "澳大利亚", "Australia", "🇦🇺"),
    ("pl", "波兰", "Poland", "🇵🇱"),
    ("za", "南非", "South Africa", "🇿🇦"),
    ("ar", "阿根廷", "Argentina", "🇦🇷"),
    ("col", "哥伦比亚", "Colombia", "🇨🇴"),
    ("sa", "沙特阿拉伯", "Saudi Arabia", "🇸🇦"),
    ("ma", "摩洛哥", "Morocco", "🇲🇦"),
    ("ke", "肯尼亚", "Kenya", "🇰🇪"),
    ("mm", "缅甸", "Myanmar", "🇲🇲"),
    ("pe", "秘鲁", "Peru", "🇵🇪"),
    ("ua", "乌克兰", "Ukraine", "🇺🇦"),
    ("dz", "阿尔及利亚", "Algeria", "🇩🇿"),
    ("uz", "乌兹别克斯坦", "Uzbekistan", "🇺🇿"),
    ("my", "马来西亚", "Malaysia", "🇲🇾"),
    ("gh", "加纳", "Ghana", "🇬🇭"),
    ("iq", "伊拉克", "Iraq", "🇮🇶"),
    ("af", "阿富汗", "Afghanistan", "🇦🇫"),
    ("ye", "也门", "Yemen", "🇾🇪"),
    ("kh", "柬埔寨", "Cambodia", "🇰🇭"),
    ("np", "尼泊尔", "Nepal", "🇳🇵"),
    ("ve", "委内瑞拉", "Venezuela", "🇻🇪"),
    ("kz", "哈萨克斯坦", "Kazakhstan", "🇰🇿"),
    ("lk", "斯里兰卡", "Sri Lanka", "🇱🇰"),
    ("td", "乍得", "Chad", "🇹🇩"),
    ("zm", "赞比亚", "Zambia", "🇿🇲"),
    ("mg", "马达加斯加", "Madagascar", "🇲🇬"),
    ("ci", "科特迪瓦", "Côte d'Ivoire", "🇨🇮"),
    ("cm", "喀麦隆", "Cameroon", "🇨🇲"),
    ("bw", "博茨瓦纳", "Botswana", "🇧🇼"),
    ("sn", "塞内加尔", "Senegal", "🇸🇳"),
    ("ug", "乌干达", "Uganda", "🇺🇬"),
    ("sd", "苏丹", "Sudan", "🇸🇩"),
    ("mz", "莫桑比克", "Mozambique", "🇲🇿"),
    ("ne", "尼日尔", "Niger", "🇳🇪"),
    ("ml", "马里", "Mali", "🇲🇱"),
    ("bf", "布基纳法索", "Burkina Faso", "🇧🇫"),
    ("sy", "叙利亚", "Syria", "🇸🇾"),
    ("mw", "马拉维", "Malawi", "🇲🇼"),
    ("zw", "津巴布韦", "Zimbabwe", "🇿🇼"),
    ("gn", "几内亚", "Guinea", "🇬🇳"),
    ("rw", "卢旺达", "Rwanda", "🇷🇼"),
    ("bi", "布隆迪", "Burundi", "🇧🇮"),
    ("mw2", "马拉维2", "Malawi2", "🇲🇼"),
    ("tz", "坦桑尼亚", "Tanzania", "🇹🇿"),
    ("et", "埃塞俄比亚", "Ethiopia", "🇪🇹"),
    ("bd", "孟加拉国", "Bangladesh", "🇧🇩"),
    ("ir", "伊朗", "Iran", "🇮🇷"),
    ("kp", "朝鲜", "North Korea", "🇰🇵"),
    ("tw", "中国台湾", "Taiwan", "🇨🇳"),
    ("mn", "蒙古", "Mongolia", "🇲🇳"),
]


def probe(cc, ctype, limit=100, timeout=20):
    """返回该国该榜的条目数。

    ⚠️ RSS JSON 的条目在 `feed.entry`，**不是** `feed.results`（后者是
    Apple 的 iTunes 私有格式）。用 results 探测会让所有国家都返回 0，
    看起来像「全球都拿不到数据」——这是 11-21 排查时踩过的坑。
    """
    url = f"{BASE}/{cc}/rss/{FEED[ctype]}/limit={limit}/json"
    req = Request(url, headers={"User-Agent": UA})
    with urlopen(req, timeout=timeout) as r:
        raw = r.read().decode("utf-8", "replace")
    d = json.loads(raw)
    feed = d.get("feed") or {}
    entries = feed.get("entry") or []
    return len(entries)


def main():
    targets = sys.argv[1:] or [c[0] for c in CANDIDATES]
    by_cc = {c[0]: c for c in CANDIDATES}
    rows = []
    for cc in targets:
        if cc not in by_cc:
            print(f"?? unknown cc {cc}")
            continue
        info = by_cc[cc]
        res = {}
        for t in ("free", "paid", "grossing"):
            try:
                res[t] = probe(cc, t)
            except HTTPError as e:
                res[t] = f"HTTP {e.code}"
            except Exception as e:
                res[t] = f"ERR {type(e).__name__}"
            time.sleep(0.25)
        ok = all(isinstance(v, int) and v > 0 for v in res.values())
        rows.append((cc, info[1], res, ok))
        print(f"{cc:4} {info[1]:8} free={res['free']!s:>8} paid={res['paid']!s:>8} "
              f"grossing={res['grossing']!s:>8}  {'OK' if ok else '--'}")
    print("\n=== 三榜均有数据 ===")
    for cc, zh, res, ok in rows:
        if ok:
            print(f"  {cc} {zh}  {res}")
    print("\n=== 不可用 ===")
    for cc, zh, res, ok in rows:
        if not ok:
            print(f"  {cc} {zh}  {res}")


if __name__ == "__main__":
    main()
