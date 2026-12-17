#!/usr/bin/env python3
"""仓库 ↔ 服务器源码一致性核查（防止「修复只活在服务器」）。

🔴 背景（12-18 实战抓出）：`build_app_media.py` 的 12-04 截图拆分、
   `backtest_true_opportunity.py` 的 12-04 segFirst 修复，都只改在服务器，
   git 仓库仍是旧版。一旦有人拿仓库源码重部署，会静默回退这两个修复。

判据：服务器 `/www/wwwroot/opening` 是唯一权威源。
  · MD5_DIFF      → 严重：同名文件两边不同，必须确认哪边权威后同步。
  · LOCAL_MISSING → 仓库缺文件（服务器有）→ 按入库判据决定是否回拉。
  · SERVER_MISSING→ 服务器没有（多为探针/测试/研究页/一次性脚本，未部署属正常）。

用法：python3 check_source_sync.py [--host lighthouse] [--dir /www/wwwroot/opening]
"""
import argparse, hashlib, os, subprocess, sys

ROOT = os.path.dirname(os.path.abspath(__file__))


def local_md5(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def tracked_root_sources():
    out = subprocess.run(["git", "ls-files", "*.py", "*.html"], cwd=ROOT,
                         capture_output=True, text=True, check=True).stdout.splitlines()
    # 只比较部署面上的根级文件；子目录（tests/tools/archive）不部署
    return sorted(f for f in out if "/" not in f)


def server_md5(host, directory):
    script = (
        "cd %s && md5sum *.py *.html 2>/dev/null" % directory
    )
    out = subprocess.run(["ssh", "-o", "BatchMode=yes", host, script],
                         capture_output=True, text=True, check=True).stdout
    m = {}
    for line in out.splitlines():
        parts = line.split(None, 1)
        if len(parts) == 2:
            m[parts[1].strip()] = parts[0].strip()
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="lighthouse")
    ap.add_argument("--dir", default="/www/wwwroot/opening")
    ap.add_argument("--strict", action="store_true",
                    help="发现 MD5_DIFF 时以退出码 1 结束（适合接 CI / cron）")
    args = ap.parse_args()

    remote = server_md5(args.host, args.dir)
    files = tracked_root_sources()
    diffs, local_missing, server_missing = [], [], []
    for f in files:
        lp = os.path.join(ROOT, f)
        lh = local_md5(lp) if os.path.exists(lp) else None
        rh = remote.get(f)
        if lh is None:
            local_missing.append(f)
        elif rh is None:
            server_missing.append(f)
        elif lh != rh:
            diffs.append((f, lh, rh))

    print("tracked root sources: %d | server files: %d" % (len(files), len(remote)))
    print("\n=== MD5_DIFF（严重）===")
    for f, lh, rh in diffs:
        print("  %-36s local=%s server=%s" % (f, lh[:10], rh[:10]))
    if not diffs:
        print("  无")
    print("\n=== LOCAL_MISSING（仓库缺，服务器有）===")
    for f in local_missing:
        print("  " + f)
    if not local_missing:
        print("  无")
    print("\n=== SERVER_MISSING（未部署到本地工具，通常正常）===")
    print("  " + ", ".join(server_missing) if server_missing else "  无")
    print("\n判定：%d 处 MD5 漂移，%d 处仓库缺文件" % (len(diffs), len(local_missing)))
    if args.strict and diffs:
        sys.exit(1)


if __name__ == "__main__":
    main()
