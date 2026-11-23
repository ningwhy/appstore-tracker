"""重 IO 护栏：跑批处理脚本前先预估「读放大」，超阈值直接拦下。

🔴 背景（2026-11-22 事故）：
    在 2 核 + 云盘 IOPS 有限的腾讯云轻量服务器上直接裸跑
    `backtest_opportunity.py` → 单日 build_apps 读 189 段全量快照 JSON，
    60+ 日期 × 多 horizon = 数千次全量读取 → 云盘 IO 队列塞满
    → 整机停止推进（sshd 连 banner 都发不出，公网 curl 返回 000）。

🔴 为什么 `flock` + `nice` + `ionice` 不够：
    三者只做「防并发」和「降优先级」，**不限制 IO 总量**。
    IO 总量够大时，优先级再低也会把队列塞满。

用法：
    from io_guard import estimate, guard
    est = estimate(reads_per_iter=189, iterations=70)
    guard(est)          # 超过阈值直接 raise，提示改造方案

CLI（自查用）：
    python3 io_guard.py --reads-per-iter 189 --iterations 70
"""

import os
import sys

# 🔴 阈值：单次迭代读 N 段快照 × 迭代次数。
#    经验值：2 核云盘在该量级以下可安全跑；超过就必须先分片/缓存。
DEFAULT_MAX_READS = 1000

# 单段快照的典型体积（字节），用于估算总读量
TYPICAL_SNAPSHOT_BYTES = 115 * 1024   # ≈115KB


class IOTooHeavy(RuntimeError):
    """读放大超过安全阈值。"""


def estimate(reads_per_iter, iterations, bytes_per_read=TYPICAL_SNAPSHOT_BYTES):
    """估算一次批量任务的读放大。

    reads_per_iter : 每次迭代读取的段数（快照段 × 文件数）
    iterations     : 迭代次数（日期数 × horizon 数等）
    """
    total_reads = int(reads_per_iter) * int(iterations)
    total_bytes = total_reads * int(bytes_per_read)
    return {
        "reads_per_iter": int(reads_per_iter),
        "iterations": int(iterations),
        "total_reads": total_reads,
        "total_bytes": total_bytes,
        "total_mb": round(total_bytes / 1024 / 1024, 1),
    }


def guard(est, max_reads=DEFAULT_MAX_READS, task=""):
    """超阈值直接抛异常；否则返回 est 供打印。"""
    label = (" [%s]" % task) if task else ""
    if est["total_reads"] > max_reads:
        raise IOTooHeavy(
            "🔴 读放大超阈值%s：%d 次读（%d 段/次 × %d 次 ≈ %.1f MB），阈值 %d。\n"
            "   禁止直接在这台 2 核云机上跑。必须先改造：\n"
            "     ① 落盘缓存：build_apps 的结果按日期缓存到磁盘 → 重跑零快照读\n"
            "     ② 分批限速：每次 build_apps 后 sleep（throttle≥0.5s）\n"
            "     ③ 改到本地跑：把 data/ 拉到本地执行，产物再回传\n"
            "   注意：flock + nice + ionice 只防并发/降优先级，**不限制 IO 总量**。"
            % (label, est["total_reads"], est["reads_per_iter"], est["iterations"],
               est["total_mb"], max_reads)
        )
    return est


def main():
    reads_per_iter = 189
    iterations = 70
    max_reads = DEFAULT_MAX_READS
    argv = sys.argv[1:]
    for i, a in enumerate(argv):
        if a == "--reads-per-iter" and i + 1 < len(argv):
            reads_per_iter = int(argv[i + 1])
        elif a == "--iterations" and i + 1 < len(argv):
            iterations = int(argv[i + 1])
        elif a == "--max-reads" and i + 1 < len(argv):
            max_reads = int(argv[i + 1])
    est = estimate(reads_per_iter, iterations)
    print("读放大预估：")
    for k, v in est.items():
        print("  %-16s = %s" % (k, v))
    try:
        guard(est, max_reads, task="io_guard 自检")
        print("\n✅ 通过（阈值 %d）—— 可直接执行" % max_reads)
    except IOTooHeavy as e:
        print("\n%s" % e)
        sys.exit(1)


if __name__ == "__main__":
    main()
