"""全站死链扫描（服务器端执行）。

🔴 按 MEMORY 铁律：**必须过滤 JS 模板串** —— 朴素正则会把
`' + FRAG_URL + '`、`${qimai(...)}` 扫成死链（曾误报 339 处），
过滤含 `+ $ { }` 的拼接后，正确结果应为 0 死链。

用法：python3 tools/deadlink_scan.py [base_dir]
"""

import os
import re
import sys

BASE = sys.argv[1] if len(sys.argv) > 1 else "/www/wwwroot/opening"
PAGES = ["index.html", "analysis.html", "raw.html", "report.html",
         "true_opportunity.html", "social_breakout.html", "momentum.html",
         "l30days.html", "entry_age_trend.html"]

# 🔴 铁律：过滤 JS 模板串
JS_TMPL = re.compile(r"[+\$]\s*\{|\$\{|\+\s*['\"]")


def main():
    print("=== 全站死链扫描 ===")
    print("根目录: %s" % BASE)
    dead = []
    scanned = 0
    skipped = []
    for p in PAGES:
        fp = os.path.join(BASE, p)
        if not os.path.exists(fp):
            skipped.append(p)
            continue
        scanned += 1
        try:
            s = open(fp, encoding="utf-8", errors="replace").read()
        except Exception as e:
            print("读取失败 %s: %r" % (p, e))
            continue
        for m in re.finditer(r"""href\s*=\s*["']([^"']+)["']""", s):
            u = m.group(1).strip()
            if not u:
                continue
            if u.startswith(("http://", "https://", "//", "mailto:", "tel:",
                             "javascript:", "#", "data:")):
                continue
            # 🔴 过滤 JS 模板串
            if JS_TMPL.search(u):
                continue
            base = u.split("?")[0].split("#")[0]
            if not base:
                continue
            target = base[1:] if base.startswith("/") else base
            if not target:
                continue
            if not os.path.exists(os.path.join(BASE, target)):
                dead.append((p, u))

    if skipped:
        print("跳过(不存在): %s" % ", ".join(skipped))
    print("扫描页面数: %d" % scanned)
    print()
    if dead:
        seen = set()
        for p, u in dead:
            if (p, u) in seen:
                continue
            seen.add((p, u))
            print("  ❌ %s → %s" % (p, u))
        print("❌ 共 %d 处死链" % len(seen))
        return 1
    print("✅ 0 死链")
    return 0


if __name__ == "__main__":
    sys.exit(main())
