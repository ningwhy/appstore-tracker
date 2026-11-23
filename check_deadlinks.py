#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""站内死链扫描（服务器版）。

🔴 铁律：必须过滤 JS 模板串。朴素正则会把 `' + FRAG_URL + '`、`${qimai(...)}`
扫成死链（误报几百条）。含 `+ $ { }` 的不是真实链接值，一律跳过。
"""
import os
import re
import sys

SKIP_DIRS = {".git", "__pycache__", "data", "exports", "outputs", "tools",
             "_bak_20260922_prealign", "_bak_20260928_preopt", "_bak_20261121",
             "_bak_20261121b", "_bak_20261121c", "_internal",
             "_l30d", "true_opp_history"}
LINK_RE = re.compile(r'(?:href|src)=["\']([^"\']+)["\']')


def main():
    base = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
    bad = []
    total = 0
    files = 0
    for root, dirs, fs in os.walk(base):
        # 🔴 用前缀匹配排除所有 _bak_* 备份目录 —— 枚举备份目录名必然漏（新备份一建就漏）。
        dirs[:] = [d for d in dirs
                   if d not in SKIP_DIRS and not d.startswith("_bak_")]
        for f in fs:
            if not f.endswith(".html"):
                continue
            p = os.path.join(root, f)
            files += 1
            try:
                s = open(p, encoding="utf-8").read()
            except Exception:
                continue
            for m in LINK_RE.finditer(s):
                u = m.group(1)
                # JS 模板串不是真链接值
                if any(c in u for c in "+${}"):
                    continue
                if u.startswith(("http", "#", "mailto:", "data:", "javascript:")):
                    continue
                total += 1
                path = u.split("?")[0].split("#")[0]
                if not path:
                    continue
                if path.startswith("/"):
                    tgt = os.path.join(base, path[1:])
                else:
                    tgt = os.path.normpath(os.path.join(os.path.dirname(p), path))
                if not os.path.exists(tgt):
                    bad.append((os.path.relpath(p, base), u))
    print("扫描 HTML 文件: %d" % files)
    print("内部链接总数: %d" % total)
    print("死链: %d" % len(bad))
    for b in bad[:30]:
        print("  %s -> %s" % b)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
