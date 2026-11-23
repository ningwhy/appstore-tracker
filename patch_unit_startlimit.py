#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""给 appstore-api.service 增加启动失败限流，避免「端口被占用 -> 无限重启 -> CPU 打满」。"""
import io
import os
import shutil
import sys

TARGET = "/etc/systemd/system/appstore-api.service"
WANT = ["StartLimitIntervalSec=120", "StartLimitBurst=5"]

with io.open(TARGET, "r", encoding="utf-8") as fh:
    src = fh.read()

if all(w in src for w in WANT):
    print("[unit] 限流配置已存在，无需改动")
    sys.exit(0)

backup = TARGET + ".bak-limit"
if not os.path.exists(backup):
    shutil.copy2(TARGET, backup)
    print("[unit] 已备份 -> " + backup)

lines = src.splitlines()
out = []
inserted = False
for ln in lines:
    out.append(ln)
    # 在 [Unit] 段的最后一行之后插入（用 After= 作为锚点）
    if not inserted and ln.strip() == "After=network.target":
        out.append("StartLimitIntervalSec=120")
        out.append("StartLimitBurst=5")
        inserted = True

if not inserted:
    print("[unit] 未找到锚点 After=network.target，中止（未改动）")
    sys.exit(1)

with io.open(TARGET, "w", encoding="utf-8") as fh:
    fh.write("\n".join(out) + "\n")

print("[unit] 已插入启动失败限流：120 秒内连续失败 5 次即停止重启")
