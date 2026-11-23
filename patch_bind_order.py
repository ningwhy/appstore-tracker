#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
修复 api_server.py 的启动顺序缺陷：
将 ThreadingHTTPServer 绑定端口提前到「全量缓存预热」之前。

背景（2026-09-28 事故）：
8080 端口被一个手工启动的野进程占用后，systemd 每 5 秒重启一次服务，
而旧代码在 bind 之前会先执行 load_data(None) 全量缓存预热
（读入全部 2258 个快照 JSON 并聚合），于是每轮重启都白跑一遍重活才失败退出，
累计 95006 轮，单核 CPU 被反复打满。
"""
import io
import os
import shutil
import sys

TARGET = sys.argv[1] if len(sys.argv) > 1 else "/www/wwwroot/opening/api_server.py"

OLD = '''    # 预热缓存（latest）
    try:
        load_data(None)
        print(f"[api] 内存缓存预热完成，可用数据日期：{available_dates()}")
    except Exception as e:
        print(f"[api] 预热警告：{e}")

    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"[api] 监听 http://{args.host}:{args.port}")
'''

NEW = '''    # 先绑定端口：端口争夺属于致命错误，必须立刻暴露。
    # 【重要】旧顺序是先做全量缓存预热（读入全部快照并聚合）再 bind，
    # 导致 8080 被占用时 systemd 每 5 秒白跑一遍全量聚合后才失败退出，
    # 单核 CPU 被反复打满（2026-09-28 实测累计 95006 轮）。
    try:
        srv = ThreadingHTTPServer((args.host, args.port), Handler)
    except OSError as e:
        print("[api] 致命错误：无法监听 {}:{} -> {}".format(args.host, args.port, e), file=sys.stderr)
        sys.exit(2)
    print(f"[api] 监听 http://{args.host}:{args.port}")

    # 预热缓存（latest）
    try:
        load_data(None)
        print(f"[api] 内存缓存预热完成，可用数据日期：{available_dates()}")
    except Exception as e:
        print(f"[api] 预热警告：{e}")
'''

with io.open(TARGET, "r", encoding="utf-8") as fh:
    src = fh.read()

if NEW in src and OLD not in src:
    print("[patch] 已是修复后的顺序，无需改动")
    sys.exit(0)

if OLD not in src:
    print("[patch] 未找到待替换片段，中止（未改动文件）")
    sys.exit(1)

if src.count(OLD) != 1:
    print("[patch] 片段出现 {} 次（应为 1 次），中止".format(src.count(OLD)))
    sys.exit(1)

backup = TARGET + ".bak-20260928-bindorder"
if not os.path.exists(backup):
    shutil.copy2(TARGET, backup)
    print("[patch] 已备份 -> {}".format(backup))
else:
    print("[patch] 备份已存在 -> {}".format(backup))

with io.open(TARGET, "w", encoding="utf-8") as fh:
    fh.write(src.replace(OLD, NEW, 1))

print("[patch] 已修复启动顺序：bind 先于全量预热")
