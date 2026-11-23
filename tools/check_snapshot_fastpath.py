#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""验证 appstore_feed 的「每段最新一份」快路径与旧实现严格等价，并对比内存。

背景（2026-09-22）：iter_snapshots() 会把 data/ 下每个 snapshot_*.json 都 json.load
并常驻内存，数据涨到 2054 份 / 792MB 后单次 build_apps() 峰值 RSS 达 358MB，把
api_server 顶到 369MB。新增的 iter_snapshots_latest() 只解析每段最新一份（≈51 份）。

本脚本做四件事：
  equiv   —— 逐段最新 + 每个可用日期的 cutoff，两种实现结果是否**完全相等**
  order   —— 校验「文件名时间排序 ≡ 内部 ts 排序」这一前提（O(1) 内存，可在大库上跑）
  bench   —— 单实现跑 build_apps，输出峰值 RSS / 耗时 / 结果指纹（隔离在独立进程）
  verify  —— 自动起两个子进程跑 bench old/new，比对指纹并打印对比表

用法（在项目根目录执行）：
    python3 tools/check_snapshot_fastpath.py equiv
    python3 tools/check_snapshot_fastpath.py order
    python3 tools/check_snapshot_fastpath.py verify
    python3 tools/check_snapshot_fastpath.py verify --target-dates 2026-09-20 2026-08-27
    python3 tools/check_snapshot_fastpath.py bench --impl new --max-rss-mb 600

注意：bench 的 old 实现是**旧代码的逐字副本**（见 _old_iter_snapshots_latest），
仅用于对照，不参与线上运行。
"""
import argparse
import glob
import hashlib
import json
import os
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import appstore_feed as feed            # noqa: E402
import generate_raw as rawmod           # noqa: E402

DATA = os.path.join(ROOT, "data")


# --------------------------------------------------------------------------
# 旧实现的逐字副本（2026-09-22 改造前），仅用于对照
# --------------------------------------------------------------------------
def _old_iter_snapshots_latest(data_dir, cutoff_ts=None):
    """等价于改造前 ``{k: v[-1] for k, v in iter_snapshots()[0].items()}``。"""
    groups, _flat = feed.iter_snapshots(data_dir)
    if cutoff_ts is None:
        return {k: v[-1] for k, v in groups.items()}
    out = {}
    for k, lst in groups.items():
        valid = [s for s in lst if s.get("ts", "") <= cutoff_ts]
        if valid:
            out[k] = valid[-1]
    return out


def _old_latest_snapshot_date(data_dir):
    """等价于改造前 ``data_date_str(iter_snapshots()[1])``。"""
    _groups, flat = feed.iter_snapshots(data_dir)
    return feed.data_date_str(flat)


def _apply_impl(impl):
    """把 feed 的两个函数替换成 old/new 实现。"""
    if impl == "old":
        feed.iter_snapshots_latest = _old_iter_snapshots_latest
        feed.latest_snapshot_date = _old_latest_snapshot_date
    elif impl == "new":
        pass  # 保持新实现
    else:
        raise SystemExit(f"未知 impl: {impl}")


# --------------------------------------------------------------------------
# RSS
# --------------------------------------------------------------------------
def _rss_kb():
    """当前进程 RSS(KB)。macOS 用 ps，Linux 读 /proc。"""
    try:
        with open("/proc/self/statm", encoding="utf-8") as f:
            return int(f.read().split()[1]) * (os.sysconf("SC_PAGE_SIZE") // 1024)
    except Exception:
        pass
    try:
        out = subprocess.check_output(["ps", "-o", "rss=", "-p", str(os.getpid())])
        return int(out.strip())
    except Exception:
        return -1


def _peak_rss_kb():
    """进程峰值 RSS(KB)。ru_maxrss 单位：macOS=字节，Linux=KB。"""
    import resource
    v = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return v // 1024 if sys.platform == "darwin" else v


class RssWatchdog:
    """后台采样 RSS；超过上限直接 os._exit(9)，避免把服务器拖进 OOM。"""

    def __init__(self, max_mb=0, interval=0.1):
        self.peak = 0
        self.max_kb = int(max_mb * 1024) if max_mb else 0
        self.interval = interval
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        while not self._stop.wait(self.interval):
            cur = _rss_kb()
            if cur > self.peak:
                self.peak = cur
            if self.max_kb and cur > self.max_kb:
                sys.stderr.write(
                    f"\n[FATAL] RSS {cur/1024:.1f}MB 超过上限 {self.max_kb/1024:.1f}MB，"
                    f"主动退出以保护机器\n")
                sys.stderr.flush()
                os._exit(9)

    def __enter__(self):
        self._t.start()
        return self

    def __exit__(self, *a):
        self._stop.set()
        self._t.join(timeout=1)
        if self.peak < _peak_rss_kb():
            self.peak = _peak_rss_kb()


def _fingerprint(obj):
    blob = json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _canon_app(a):
    """把单个 app 记录规范化为确定性形式。

    ⚠️ 为什么需要：build_apps 里 ``e["charts"]`` 是 **set**，而
       ``sorted(e["charts"], key=lambda t: 0 if t=="free" else 1)`` 在
       {"paid","grossing"} 上 key 并列（都是 1）→ 退化为 set 迭代顺序，
       而 str 的 set 迭代顺序受 PYTHONHASHSEED 影响 → **同一份输入在不同进程
       里产出顺序不同的 charts**。这是改造前就存在的既有非确定性（见
       determinism 子命令），不是本次改动引入的。所以判据用规范化后的指纹。
    """
    a = dict(a)
    if isinstance(a.get("charts"), (list, set, tuple)):
        a["charts"] = sorted(a["charts"])
    if isinstance(a.get("countries"), (list, set, tuple)):
        a["countries"] = sorted(a["countries"])
    if isinstance(a.get("appear"), list):
        a["appear"] = sorted(a["appear"], key=lambda x: (str(x.get("c")),
                                                         str(x.get("t")),
                                                         x.get("rank", 999)))
    return a


# build_apps 里由「当前时间」推出的字段 —— 跨运行必然随墙上时钟漂移，
# 只有 releaseDays 跨过某个 App 的"周年秒"时才会差 1（实测就是这么发生的，
# 不是缺陷）。determinism 判定可复现性时要先抹掉这几个字段。
_TIME_VOLATILE = ("releaseDays", "newToday", "newWeek", "recentRelease")


def _canon_fps(apps):
    """返回 (保序规范化指纹, 按 id 排序规范化指纹, 抹掉时间字段后的稳定指纹)。"""
    canon = [_canon_app(a) for a in apps]
    fp_order = _fingerprint(canon)
    fp_set = _fingerprint(sorted(canon, key=lambda a: str(a.get("id"))))
    stable = [dict(a, **{k: None for k in _TIME_VOLATILE}) for a in canon]
    fp_stable = _fingerprint(sorted(stable, key=lambda a: str(a.get("id"))))
    return fp_order, fp_set, fp_stable


# --------------------------------------------------------------------------
# equiv：两种实现的结果是否完全相等
# --------------------------------------------------------------------------
def cmd_equiv(args):
    print(f"data_dir = {DATA}")
    n_files = len(glob.glob(os.path.join(DATA, "snapshot_*.json")))
    print(f"snapshot 文件数 = {n_files}\n")

    ref_snaps = _old_iter_snapshots_latest(DATA)
    ref_date = _old_latest_snapshot_date(DATA)
    t0 = time.time()
    new_snaps = feed.iter_snapshots_latest(DATA)
    new_date = feed.latest_snapshot_date(DATA)
    dt = time.time() - t0

    ok = True

    print(f"[1] 每段最新一份：old {len(ref_snaps)} 段 / new {len(new_snaps)} 段")
    missing = set(ref_snaps) - set(new_snaps)
    extra = set(new_snaps) - set(ref_snaps)
    if missing or extra:
        ok = False
        print(f"    ✗ 段集合不一致  missing={sorted(missing)}  extra={sorted(extra)}")
    else:
        print("    ✓ 段集合一致")
    diff_keys = [k for k in ref_snaps if k in new_snaps and ref_snaps[k] != new_snaps[k]]
    if diff_keys:
        ok = False
        print(f"    ✗ {len(diff_keys)} 段内容不一致: {sorted(diff_keys)[:5]}")
    else:
        print("    ✓ 每段内容逐字节一致")

    print(f"[2] data_date：old={ref_date!r}  new={new_date!r}")
    if ref_date != new_date:
        ok = False
        print("    ✗ 不一致")
    else:
        print("    ✓ 一致")

    # 文件名推断的 (cc,type) 必须与文件内部一致（否则按名筛选取错段）
    mismatch = [k for k, d in new_snaps.items() if (d.get("country"), d.get("type")) != k]
    print(f"[3] 文件名 (cc,type) vs 内容 (cc,type)")
    if mismatch:
        ok = False
        print(f"    ✗ {len(mismatch)} 段不符: {sorted(mismatch)[:5]}")
    else:
        print("    ✓ 全部一致")

    # 各日期 cutoff
    dates = []
    for p in glob.glob(os.path.join(DATA, "snapshot_*.json")):
        pat = "_" + os.path.basename(p).rsplit("_", 2)[-2]
        if len(pat) == 9 and pat[1:].isdigit():
            dates.append(f"{pat[1:5]}-{pat[5:7]}-{pat[7:9]}")
    dates = sorted(set(dates))
    print(f"[4] cutoff 变体：{len(dates)} 个日期")
    bad = []
    for d in dates:
        cutoff = d + "T23:59:59"
        a = _old_iter_snapshots_latest(DATA, cutoff)
        b = feed.iter_snapshots_latest(DATA, cutoff_ts=cutoff)
        if a != b:
            bad.append((d, sorted(set(a) - set(b)), sorted(set(b) - set(a)),
                        [k for k in a if k in b and a[k] != b[k]]))
    if bad:
        ok = False
        print(f"    ✗ {len(bad)}/{len(dates)} 个日期不一致")
        for d, m, e, k in bad[:5]:
            print(f"      {d}: missing={m[:3]} extra={e[:3]} content_diff={k[:3]}")
    else:
        print(f"    ✓ 全部 {len(dates)} 个日期结果一致")

    print(f"\n新增实现扫描耗时 {dt*1000:.0f} ms（不含旧实现对照）")
    print("\n=== equiv 结论：" + ("全部通过 ✓" if ok else "存在不一致 ✗") + " ===")
    return 0 if ok else 1


# --------------------------------------------------------------------------
# order：文件名序 ≡ ts 序（O(1) 内存，逐个解析，只保留上一份的 ts）
# --------------------------------------------------------------------------
def cmd_order(args):
    """校验「同一段内，按文件名时间键排序 ≡ 按内部 ts 排序」。

    注意两点容易踩坑的地方：
      - 偏移要用**朴素时间**相减（文件名墙钟 vs ts 墙钟），不能用带时区相减 ——
        后者得到的是绝对时刻之差，恰好为 0，看不出时区偏移。
      - 必须**段内**比较。文件名前缀是 <cc>_<type>，先于日期出现，所以全局按文件
        名排序根本不等价于时间序（例如 br_free_20260831 会排在 br_grossing_20260827
        之前）。真正用到的是段内排序，因为每段前缀相同、只有日期时间在变。
    """
    files = glob.glob(os.path.join(DATA, "snapshot_*.json"))
    print(f"data_dir = {DATA}\nsnapshot 文件数 = {len(files)}\n")

    import datetime as _dt

    offsets = {}          # 段 -> 朴素偏移小时集合
    _all_offsets = set()
    seg_last = {}         # 段 -> (sk, ts, base) 上一次
    inversions = []
    bad_ts = []
    no_name = []

    with RssWatchdog(args.max_rss_mb):
        for p in files:
            base = os.path.basename(p)
            key, sk = feed.parse_snapshot_filename(p)
            if sk is None:
                no_name.append(base)
                continue
            try:
                d = json.load(open(p, encoding="utf-8"))
            except Exception as e:
                bad_ts.append((base, f"load: {e}"))
                continue
            ts = d.get("ts", "")
            if not ts:
                bad_ts.append((base, "no ts"))
                continue
            # 朴素墙钟偏移（文件名时间 - ts 墙钟）
            try:
                lt = _dt.datetime.strptime(sk[0] + sk[1], "%Y%m%d%H%M%S")
                ut = _dt.datetime.fromisoformat(ts.replace("Z", "+00:00")).replace(tzinfo=None)
                off = round((lt - ut).total_seconds() / 3600.0, 3)
                _all_offsets.add(off)
                offsets.setdefault(key, set()).add(off)
            except Exception:
                pass
            # 段内单调性：段内按 sk 升序时 ts 必须单调不减
            if key is not None:
                prev = seg_last.get(key)
                if prev and sk > prev[0] and ts < prev[1]:
                    inversions.append((base, prev[2], ts, prev[1]))
                if prev is None or sk > prev[0]:
                    seg_last[key] = (sk, ts, base)

    print(f"[1] 文件名墙钟 - ts 墙钟 的偏移集合 = {sorted(_all_offsets)} 小时")
    if len(_all_offsets) == 1:
        print(f"    ✓ 偏移恒定（= {list(_all_offsets)[0]}h）→ 段内文件名序可代表 ts 序")
    else:
        print("    ⚠ 偏移不唯一，请人工确认（可能来自不同机器/时区）")
    per_seg_bad = {k: sorted(v) for k, v in offsets.items() if len(v) > 1}
    print(f"    段内偏移不一致的段数 = {len(per_seg_bad)}"
          + (f"  {list(per_seg_bad)[:5]}" if per_seg_bad else ""))

    print(f"[2] 段内 ts 逆序对 = {len(inversions)}（共 {len(seg_last)} 段）")
    if inversions:
        for b, a, tb, ta in inversions[:5]:
            print(f"    ✗ {a} (ts={ta}) 与 {b} (ts={tb}) 顺序与 ts 不符")
    else:
        print("    ✓ 段内无逆序：按文件名时间键排序 ≡ 按 ts 排序")

    if no_name:
        print(f"[3] 文件名不符合约定、无法按名归段 = {len(no_name)} 个"
              f"（这些会走内容兜底/被跳过）")
        for b in no_name[:3]:
            print(f"    - {b}")
    else:
        print("[3] 全部文件名均可解析出时间键")
    if bad_ts:
        print(f"[4] 缺 ts / 读失败 = {len(bad_ts)} 个（两版实现会同样跳过）")
        for b, r in bad_ts[:3]:
            print(f"    - {b}: {r}")

    ok = (len(_all_offsets) <= 1) and not inversions
    print("\n=== order 结论：" + ("前提成立 ✓" if ok else "前提不成立 ✗") + " ===")
    return 0 if ok else 1


# --------------------------------------------------------------------------
# bench：单实现跑 build_apps
# --------------------------------------------------------------------------
def cmd_bench(args):
    _apply_impl(args.impl)
    targets = args.target_dates or [None]
    results = []
    wd = RssWatchdog(args.max_rss_mb)
    with wd:
        for t in targets:
            t0 = time.time()
            apps, data_date, n_seg = rawmod.build_apps(t)
            dt = time.time() - t0
            fp_canon, fp_canon_set, fp_stable = _canon_fps(apps)
            results.append({
                "target": t,
                "seconds": round(dt, 3),
                "n_apps": len(apps),
                "n_seg": n_seg,
                "data_date": data_date,
                "fp": _fingerprint(apps),          # 原样（受 hash seed 影响）
                "fp_canon": fp_canon,              # 规范化，保序
                "fp_canon_set": fp_canon_set,      # 规范化，按 id 排序（纯内容）
                "fp_stable": fp_stable,            # 再抹掉时间字段（可复现性判据）
            })
            print(f"  build_apps({t!r})  {dt:.2f}s  apps={len(apps)}  seg={n_seg}  "
                  f"date={data_date}  canon={fp_canon[:16]} "
                  f"canonset={fp_canon_set[:16]}", flush=True)
            if args.dump:
                dump = args.dump if len(targets) == 1 else f"{args.dump}.{t}"
                with open(dump, "w", encoding="utf-8") as f:
                    json.dump([_canon_app(a) for a in apps], f,
                              ensure_ascii=False, sort_keys=True, indent=1)
                print(f"  已 dump 规范化结果 → {dump}", flush=True)
    print(json.dumps({
        "impl": args.impl,
        "peak_rss_mb": round(wd.peak / 1024, 1),
        "elapsed_total": round(sum(r["seconds"] for r in results), 3),
        "results": results,
    }, ensure_ascii=False))
    return 0


# --------------------------------------------------------------------------
# verify：起子进程对比 old/new
# --------------------------------------------------------------------------
def cmd_verify(args):
    argv_common = []
    if args.target_dates:
        # nargs="*" 只能出现一次，重复传会被后一次覆盖
        argv_common += ["--target-dates"] + list(args.target_dates)
    if args.max_rss_mb:
        argv_common += ["--max-rss-mb", str(args.max_rss_mb)]

    runs = {}
    for impl in ("old", "new"):
        cmd = [sys.executable, os.path.abspath(__file__), "bench", "--impl", impl] + argv_common
        print(f"--- 运行 bench --impl {impl} ---", flush=True)
        p = subprocess.run(cmd, capture_output=True, text=True)
        tail = [ln for ln in p.stdout.strip().splitlines() if ln.startswith("{")]
        if p.returncode != 0 or not tail:
            print(p.stdout)
            print(p.stderr[-3000:])
            raise SystemExit(f"bench {impl} 失败 (rc={p.returncode})")
        runs[impl] = json.loads(tail[-1])
        print(f"  peak RSS = {runs[impl]['peak_rss_mb']} MB, "
              f"耗时合计 {runs[impl]['elapsed_total']} s")

    old, new = runs["old"], runs["new"]
    print("\n| 实现 | 峰值 RSS | 耗时(s) | apps | 段数 | 规范化指纹 |")
    print("|---|---|---|---|---|---|")
    for name, r in (("old", old), ("new", new)):
        res = r["results"][0]
        print(f"| {name} | {r['peak_rss_mb']} MB | {r['elapsed_total']} | {res['n_apps']} | "
              f"{res['n_seg']} | `{res['fp_canon'][:16]}` |")

    ok = True
    for a, b in zip(old["results"], new["results"]):
        same_order = (a["fp_canon"] == b["fp_canon"])
        same_set = (a["fp_canon_set"] == b["fp_canon_set"])
        same_meta = (a["data_date"] == b["data_date"] and a["n_seg"] == b["n_seg"]
                     and a["n_apps"] == b["n_apps"])
        if same_order and same_meta:
            print(f"\n✓ target={a['target']} 完全一致（含 app 顺序）"
                  f"canon={a['fp_canon'][:16]}，apps={a['n_apps']}，段数={a['n_seg']}，"
                  f"data_date={a['data_date']}")
        elif same_set and same_meta:
            ok = False
            print(f"\n✗ target={a['target']} 内容相同但 **app 顺序不同** "
                  f"(canonset 相同 {a['fp_canon_set'][:16]}，canon 不同 "
                  f"old={a['fp_canon'][:16]} new={b['fp_canon'][:16]})")
        else:
            ok = False
            print(f"\n✗ target={a['target']} 内容不一致: old canonset="
                  f"{a['fp_canon_set'][:16]}/{a['data_date']}/{a['n_seg']}  "
                  f"new canonset={b['fp_canon_set'][:16]}/{b['data_date']}/{b['n_seg']}")

    if old["peak_rss_mb"] > 0 and new["peak_rss_mb"] > 0:
        ratio = old["peak_rss_mb"] / new["peak_rss_mb"]
        print(f"\n峰值 RSS: {old['peak_rss_mb']} MB → {new['peak_rss_mb']} MB "
              f"(降低 {100*(1-new['peak_rss_mb']/old['peak_rss_mb']):.1f}%，约 {ratio:.1f}×)")
        sp = old["elapsed_total"] / new["elapsed_total"] if new["elapsed_total"] else 0
        print(f"耗时:     {old['elapsed_total']} s → {new['elapsed_total']} s (约 {sp:.1f}× 更快)")

    if old["peak_rss_mb"] > 0 and new["peak_rss_mb"] > 0:
        # 旧实现峰值高是"设计如此"；若新实现峰值反而 >= 旧实现，说明优化没生效
        if new["peak_rss_mb"] >= old["peak_rss_mb"]:
            ok = False
            print("\n✗ 新实现峰值 RSS 未下降，优化未生效")
    print("\n=== verify 结论：" + ("全部通过 ✓" if ok else "存在问题 ✗") + " ===")
    return 0 if ok else 1


# --------------------------------------------------------------------------
# determinism：量化 build_apps 输出的可复现性（跨进程，hash seed 每进程随机）
# --------------------------------------------------------------------------
def cmd_determinism(args):
    print(f"每个实现跑 {args.runs} 次独立进程，统计指纹去重数\n")
    report = {}
    for impl in ("old", "new"):
        raws, canons, stables, rss = set(), set(), set(), []
        for _i in range(args.runs):
            cmd = [sys.executable, os.path.abspath(__file__), "bench", "--impl", impl]
            p = subprocess.run(cmd, capture_output=True, text=True)
            tail = [ln for ln in p.stdout.strip().splitlines() if ln.startswith("{")]
            if p.returncode != 0 or not tail:
                print(p.stdout, p.stderr[-2000:])
                raise SystemExit(f"bench {impl} 失败")
            r = json.loads(tail[-1])
            res = r["results"][0]
            raws.add(res["fp"])
            canons.add(res["fp_canon"])
            stables.add(res["fp_stable"])
            rss.append(r["peak_rss_mb"])
        report[impl] = (raws, canons, stables, rss)
        print(f"[{impl}] 原始fp去重={len(raws)}/{args.runs}   "
              f"规范化(保序)去重={len(canons)}/{args.runs}   "
              f"抹掉时间字段去重={len(stables)}/{args.runs}   "
              f"峰值RSS={min(rss)}~{max(rss)}MB")

    print("\n解读：")
    print("  原始fp 去重 > 1 ← 既有隐患：build_apps 里 charts 是 set，而")
    print("      sorted(charts, key=0 if free else 1) 在 {paid,grossing} 上 key 并列，")
    print("      退化为 set 迭代顺序 → 受 PYTHONHASHSEED 影响。非本次改动引入。")
    print("  规范化(保序) 去重 > 1 ← 通常是 releaseDays 随墙上时钟跨过某 App 的")
    print("      '周年秒'（实测 3556→3557），属正常时间漂移。")
    print("  抹掉时间字段 去重 = 1 ← 除上述两者外，输出完全可复现。")
    ok = True
    for impl, (_raws, _canons, stables, _rss) in report.items():
        if len(stables) != 1:
            ok = False
            print(f"  ✗ [{impl}] 抹掉时间字段后仍不稳定（{len(stables)} 种）→ 存在真实非确定性")
    if len(report["old"][2]) == 1 and len(report["new"][2]) == 1 \
            and report["old"][2] == report["new"][2]:
        print("  ✓ old 与 new 的稳定指纹完全相同（跨实现一致）")
    print("\n=== determinism 结论：" + ("稳定指纹完全可复现 ✓" if ok else "仍有非确定性 ✗") + " ===")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("equiv", help="两种实现结果是否完全相等")
    p.add_argument("--max-rss-mb", type=float, default=0)
    p.set_defaults(func=cmd_equiv)

    p = sub.add_parser("order", help="校验 文件名序 ≡ ts 序")
    p.add_argument("--max-rss-mb", type=float, default=0)
    p.set_defaults(func=cmd_order)

    p = sub.add_parser("bench", help="单实现跑 build_apps")
    p.add_argument("--impl", choices=["old", "new"], required=True)
    p.add_argument("--target-dates", nargs="*", default=None)
    p.add_argument("--max-rss-mb", type=float, default=0)
    p.add_argument("--dump", default=None, help="把规范化后的 apps 写到该文件（调试用）")
    p.set_defaults(func=cmd_bench)

    p = sub.add_parser("verify", help="子进程对比 old/new")
    p.add_argument("--target-dates", nargs="*", default=None)
    p.add_argument("--max-rss-mb", type=float, default=0)
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("determinism", help="量化 build_apps 输出的可复现性")
    p.add_argument("--runs", type=int, default=3)
    p.set_defaults(func=cmd_determinism)

    args = ap.parse_args()
    if not hasattr(args, "max_rss_mb"):
        args.max_rss_mb = 0      # determinism 子命令不需要
    if args.max_rss_mb <= 0:
        args.max_rss_mb = 0
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
