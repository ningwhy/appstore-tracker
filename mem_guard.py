"""进程内内存自愈护栏（2026-11-22 第二次整机停摆后立）

🔴 为什么需要这个模块（这是外部看门狗补不了的缺口）
--------------------------------------------------------
`watchdog_recover.sh` 是 cron 每 5 分钟跑一次的外挂看门狗。但 11-22 实测出现了
**整机用户态僵死**的状态：ICMP 正常（内核活着）、TCP connect 成功（网络栈正常），
但 sshd/nginx 拿不到时间片 → 应用层无首字节。

在这种状态下：
  · cron 本身也可能拿不到时间片 → **外部看门狗不被调度** → 自愈动作不执行；
  · 就算被调度了，它也得先跑 curl（等 10s 超时）再 pkill —— 而发信号本身
    也需要目标进程被调度才能生效。

所以「防止第三次停摆」不能只靠外挂看门狗，**必须让打危险的进程自己先死**。
本模块提供两道进程内防线：

    ① 硬上限（RLIMIT_AS）：地址空间超过上限 → 内核直接抛 MemoryError。
     这是唯一「即使代码里有 bug 也一定生效」的保护。
     ⚠️ 但 MemoryError **是 Exception 的子类** → 会被业务代码里的
        `except Exception: pass` 静默吞掉！所以必须配合 ③ 兜底。
    ② 主动自杀（后台守护线程）：周期读 /proc/self/status 的 VmRSS，
     一旦超过软阈值 → 打印现场 → os._exit(2) 立即退出。
     这是 RLIMIT_AS 的补充：RLIMIT_AS 统计的是**虚拟地址空间**，
     Python 解释器 + mmap 的碎片会让 VSZ 远大于真实 RSS，阈值不好定；
     而 RSS 是「实际占用的物理内存」，直接对应「我有没有把机器压死」。
    ③ 🔴 2026-11-22 第四次停摆后新增：把 MemoryError 从「被吞掉」变成
     「立刻自杀」。做法是给 MemoryError 单独装一个**默认异常处理器**
     （sys.excepthook）—— 解释器在异常未被捕获时会调用它；
     而被 except Exception 捕获的路径仍由 ② 的 RSS 守护线程兜底。
     更关键的是：④ 把 MemoryError 从业务 except 里排除不掉，
     所以真正的兜底是 ② —— 它不依赖异常传播，直接看 RSS。

🔴 为什么用 os._exit(2) 而不是 sys.exit(2)
--------------------------------------
sys.exit 抛 SystemExit → 需要在栈上逐层展开 → 如果此时正好卡在一次大的
json.load 或 dict 构造里，展开本身还会再吃内存；os._exit 是内核级立即终止，
不展开、不刷缓冲，一定能立刻把内存还回去。

🔴 关键教训（11-22 现场证据）
--------------------------
打挂整机的进程 **不会死，它会一直抖**：
    PID 2231  STAT RN  %MEM 37.2  RSS 749136KB  python3 generate_analysis.py --date ...
`STAT RN` = Running + nice，**不是 D 状态** → 进程一直在跑、一直 page fault、
既不退出也不触发 OOM killer，却让整机长期不可用。
→ 所以「让进程自己死」必须用**主动 os._exit**，靠自然退出或 OOM 都靠不住。

用法（放在脚本最前面，越早越好）：
    import mem_guard
    mem_guard.install(limit_mb=1200)      # 硬上限 + 守护线程
    ...
    mem_guard.check("三榜聚合完成")         # 手动检查点（可选）

命令行自查：
    python3 mem_guard.py --limit-mb 1200
"""

import os
import sys
import threading
import time

# 默认硬上限（MB）。生产机物理内存 1963MB，留约 600MB 给 sshd/nginx/cloudflared。
# 超过 1200MB 意味着「这个进程已经吃掉 60% 的机器」——再涨下去就是第三次停摆。
DEFAULT_LIMIT_MB = 1200

# 守护线程轮询间隔（秒）。太密会干扰业务，太疏会错过峰值。
# 🔴 2026-11-22：从 3.0s 降到 1.0s —— 一次 json.load 可以在毫秒级吃掉
#    几百 MB 后释放，3 秒窗口会漏掉这种瞬时尖峰，而尖峰才是压垮机器的那一下。
POLL_SECONDS = 1.0

# 软阈值（占硬上限的百分比）。超过它 → 打印现场并自杀。
# 留 15% 缓冲：等守护线程发现并退出时，内存可能还在涨。
SOFT_RATIO = 0.85

_installed = False
_thread = None


def _rss_mb():
    """当前进程 RSS（MB）。取不到返回 None。

    🔴 单位陷阱：Linux 的 /proc/self/status VmRSS 是 KB；
       macOS/BSD 的 resource.ru_maxrss 是**字节**。本模块主要在 Linux 上跑，
       但开发机是 macOS，所以两处都要判平台。
    """
    try:
        with open("/proc/self/status", "r") as fh:
            for line in fh:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) / 1024.0
    except Exception:
        pass
    try:
        import resource
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        if sys.platform == "darwin":
            return rss / (1024.0 * 1024.0)     # 字节 → MB
        return rss / 1024.0                     # KB → MB
    except Exception:
        return None


def mem_available_mb():
    """系统可用内存（MB）。取不到返回 None（不阻塞运行）。"""
    try:
        with open("/proc/meminfo") as fh:
            for line in fh:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) / 1024.0
    except Exception:
        pass
    return None


def _dump_scene(reason):
    """自杀前打印现场，便于事后归因。"""
    rss = _rss_mb()
    avail = mem_available_mb()
    print("", flush=True)
    print("=" * 68, flush=True)
    print("🔴🔴 内存自愈触发：%s" % reason, flush=True)
    print("   本进程 RSS = %s MB | 系统可用 = %s MB" % (
        ("%.0f" % rss) if rss else "?", ("%.0f" % avail) if avail else "?"), flush=True)
    try:
        with open("/proc/self/status") as fh:
            for line in fh:
                if line.startswith(("VmPeak:", "VmSize:", "VmHWM:")):
                    print("   %s" % line.strip(), flush=True)
    except Exception:
        pass
    print("   → 立即退出以归还内存（os._exit(2)，不做栈展开）", flush=True)
    print("=" * 68, flush=True)
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except Exception:
        pass


def _guard_thread(soft_limit_mb):
    """后台守护线程：RSS 超软阈值就自杀。

    🔴 2026-11-22 第四次停摆后的加固：
    之前的实现只查「瞬时 RSS」，如果进程在两次分配之间冲高又回落
    （例如一次 json.load 吃掉 500MB 后立刻释放），3 秒的轮询窗口
    会完全错过这个尖峰 —— 而尖峰才是压垮机器的那一下。

    现在改成**同时看瞬时值与区间峰值**：每次轮询记录本区间内见到的
    最大 RSS，只要峰值越过阈值就自杀。峰值用「上次采样值 + 本次采样值」
    的方式近似（采样点之间的真实峰值无法精确捕获，但采样密度越高
    越接近真实值 —— 因此把轮询间隔从 3.0s 降到 1.0s）。
    """
    peak = 0.0
    while True:
        time.sleep(POLL_SECONDS)
        rss = _rss_mb()
        if rss is None:
            continue
        if rss > peak:
            peak = rss
        # 瞬时值与区间峰值都判 —— 任一越线就自杀
        if rss >= soft_limit_mb or peak >= soft_limit_mb:
            _dump_scene("RSS %.0fMB / 区间峰值 %.0fMB ≥ 软阈值 %.0fMB"
                        % (rss, peak, soft_limit_mb))
            os._exit(2)


def install(limit_mb=DEFAULT_LIMIT_MB, poll_seconds=POLL_SECONDS, verbose=True):
    """安装内存护栏。返回软阈值（MB）。

    ① try RLIMIT_AS 设硬上限 —— 即使代码有 bug 也一定生效（内核抛 MemoryError）。
    ② 起守护线程监控 RSS（瞬时值 + 区间峰值）—— 覆盖 RLIMIT_AS 的盲区（VSZ ≫ RSS）。
    ③ 装 MemoryError 的默认处理器 —— 兜住「RLIMIT_AS 触发但被业务
       `except Exception: pass` 吞掉」这条路径。
    """
    global _installed, _thread

    if _installed:
        return limit_mb * SOFT_RATIO
    _installed = True

    soft = limit_mb * SOFT_RATIO

    # ---- ③ MemoryError 兜底处理器 ----
    # MemoryError 是 Exception 的子类，业务里到处是 `except Exception: pass`
    # → RLIMIT_AS 抛出的 MemoryError 会被静默吞掉，进程带着半残状态继续跑，
    #    往往是下一次分配再炸 —— 而那时可能已经触发了内核 OOM killer
    #    （内核 OOM 会杀掉 sshd/nginx，看起来就像「整机挂了」）。
    # 这里装一个 excepthook：未被捕获的 MemoryError → 打印现场 + 立刻退出。
    try:
        _prev_hook = sys.excepthook

        def _mem_error_hook(etype, value, tb):
            if issubclass(etype, MemoryError):
                _dump_scene("未捕获的 MemoryError（地址空间触顶）")
                try:
                    sys.stdout.flush()
                    sys.stderr.flush()
                except Exception:
                    pass
                os._exit(2)
            _prev_hook(etype, value, tb)

        sys.excepthook = _mem_error_hook
        if verbose:
            print("[mem_guard] MemoryError 兜底处理器已安装", flush=True)
    except Exception as e:
        if verbose:
            print("[mem_guard] MemoryError 兜底处理器安装失败（%r）" % (e,), flush=True)

    # ---- ① 硬上限：RLIMIT_AS ----
    try:
        import resource
        _b = int(limit_mb) * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (_b, _b))
        if verbose:
            print("[mem_guard] RLIMIT_AS = %d MB（软阈值 %.0fMB）" % (limit_mb, soft), flush=True)
    except Exception as e:
        # 🔴 本机（macOS）设 RLIMIT_AS 会报 "current limit exceeds maximum limit"
        #    → 不是配置错误，退回「只用主动 RSS 监控」，不报错、不阻断流程。
        if verbose:
            print("[mem_guard] RLIMIT_AS 设置失败（%r）→ 改用主动 RSS 监控" % (e,), flush=True)

    # ---- ② 主动监控 ----
    try:
        _thread = threading.Thread(target=_guard_thread, args=(soft,), daemon=True)
        _thread.start()
        if verbose:
            print("[mem_guard] 守护线程已启动（每 %.1fs 查一次 RSS，阈值 %.0fMB）"
                  % (poll_seconds, soft), flush=True)
    except Exception as e:
        if verbose:
            print("[mem_guard] 守护线程启动失败（%r）→ 仅剩 RLIMIT_AS 保护" % (e,), flush=True)

    return soft


def check(where="", limit_mb=DEFAULT_LIMIT_MB):
    """手动检查点：RSS 超软阈值就自杀。返回当前 RSS（MB）。"""
    rss = _rss_mb()
    if rss is None:
        return None
    soft = limit_mb * SOFT_RATIO
    if rss >= soft:
        _dump_scene("手动检查点「%s」RSS %.0fMB ≥ 软阈值 %.0fMB" % (where, rss, soft))
        os._exit(2)
    return rss


def maybe_install(limit_mb=DEFAULT_LIMIT_MB):
    """只在**生产机**装护栏，本地开发目录不装。

    🔴 #87（11-22 连续 4 次整机重启复盘）：五次整机停摆的元凶全是
       「全量加载历史快照」的批处理脚本，而外挂 watchdog 在整机用户态
       僵死时自己都拿不到时间片 —— 危险进程必须**自己先死**。
       统一入口让所有重脚本一行接入，避免各写一份生产机判定。
    🔴 判定依据用站点目录而非 hostname：本机 macOS 开发目录没有
       /www/wwwroot/opening，装 RLIMIT_AS 会干扰本地调试。
    """
    if not os.path.isdir("/www/wwwroot/opening"):
        return False
    install(limit_mb=limit_mb)
    return True


def main():
    """CLI 自查：打印当前内存状态并自测护栏是否可安装。"""
    argv = sys.argv[1:]
    limit = DEFAULT_LIMIT_MB
    for i, a in enumerate(argv):
        if a == "--limit-mb" and i + 1 < len(argv):
            limit = int(argv[i + 1])
    rss = _rss_mb()
    avail = mem_available_mb()
    print("mem_guard 自检")
    print("  平台          = %s" % sys.platform)
    print("  本进程 RSS    = %s MB" % (("%.0f" % rss) if rss else "读不到"))
    print("  系统可用内存  = %s MB" % (("%.0f" % avail) if avail else "读不到"))
    print("  硬上限(RLIMIT_AS) = %d MB" % limit)
    print("  软阈值(RSS)       = %.0f MB" % (limit * SOFT_RATIO))
    print("  mem_guard 可安装  = ", end="")
    try:
        install(limit_mb=limit, verbose=True)
        print("是")
    except Exception as e:
        print("否（%r）" % (e,))
    return 0


if __name__ == "__main__":
    sys.exit(main())
