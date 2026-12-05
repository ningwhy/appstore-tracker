#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
App Store 多市场榜单 · 每日结论日报 —— 一键管线（项目自有能力）
========================================================================
按固定顺序运行六个步骤，产出当日全部报告与入口页：
  collect.py         采集 63 国（全球人口 > 2000 万）× 免费榜/付费榜/畅销榜 快照
  generate_report.py 生成结论日报（report_YYYY-MM-DD.html，免费/付费双 Tab）
  generate_raw.py    生成最原始榜单数据页（raw.html，全量 Top100 无研判）
  generate_analysis.py 生成趋势信号 + 蓝海候选研判（analysis_YYYY-MM-DD.html）
  build_index.py     重建入口页 index.html
  entry_age_distribution.py 生成新进产品上架天数分布数据

设计目标：让项目脱离 WorkBuddy 自动化独立运行——拷贝本目录到任意
装有 Python 3.8+ 的机器，用 cron 调用本脚本即可，无需任何第三方包。

幂等性
------
当日产物（HTML / JSON）按「YYYY-MM-DD」日期索引命名，重复跑会**覆盖**
同名文件而非追加，所以「每天一份」天然满足：
  report.html / analysis.html / index.html           — 常驻最新（每次覆盖）
  report_YYYY-MM-DD.html / analysis_YYYY-MM-DD.html  — 当日归档（覆盖）
  report_fragments_YYYY-MM-DD.json ...               — 同上
  data/lookup_YYYY-MM-DD.json                        — Apple lookup 缓存
  data/snapshot_<country>_<type>_<HHMMSS>.json       — 按采集时刻命名，
    历史快照是数据资产而非重复：累计保留用于「跨日新进榜」判定，无需清理。
🔴 锁的唯一持有者是本脚本的 acquire_lock()（/tmp/opening.lock，LOCK_EX|LOCK_NB）。
   防止 cron 上一轮没结束又被新一轮触发造成真正的并发浪费（接口配额 + 时间）。
   🔴 crontab **禁止**再包一层 `flock -n /tmp/opening.lock run_pipeline.py`：
   外层 flock 进程先持锁，子进程再 acquire_lock() 必然 Errno 11 → 61ms 内静默退出，
   整条采集被跳过。2026-11-25 setup_cron.sh 重装后 11-26/11-27 连续两天如此。
   （2026-11-27 修复：setup_cron.sh LINE_MAIN 已去掉外层 flock。）

用法：
  python3 run_pipeline.py              # 跑完整管线
  python3 run_pipeline.py --quiet      # 仅打印每步成败，不回显子脚本细节
  python3 run_pipeline.py --force      # 跳过 flock 守护（调试/手动补跑用）
退出码：0 = 全部成功；1 = 有步骤失败（cron 据此发告警）。

🔴 2026-11-22 加固（第二次整机停摆后）：
  · 每步之前检查系统可用内存，低于地板立即中止整条管线（exit 2）——
    「闸门必须在进入每个步骤之前检查」，放在步骤之后就晚了。
  · 子进程统一 nice -n 15 + ionice -c 3（尽力而为，缺失 ionice 不报错）。
  · 这两层是**第二道防线**，第一道是各生成器自身的内存治理
    （generate_report/analysis 改走 slim_segments，每段只留首/次末/末 3 份）。
"""
import os
import sys
import subprocess
import datetime
import fcntl
import shutil

BASE = os.path.dirname(os.path.abspath(__file__))
LOCK_PATH = "/tmp/opening.lock"

# 可用内存地板（MB）。低于此值中止整条管线。
MEM_FLOOR_MB = 350
# 子进程降优先级参数
NICE_LEVEL = 15

STEPS = [
    ("collect.py",          "采集多国家×多榜单快照"),
    ("generate_report.py",  "生成结论日报（免费/付费双 Tab）"),
    ("generate_raw.py",     "生成最原始榜单数据页"),
    ("generate_analysis.py","生成趋势信号 + 蓝海候选研判"),
    # 🔴 专题深读机制（第六轮新增）——必须夹在 generate_analysis 之后、
    #    build_index 之前：build_index 要读根目录的 topic_candidates.json /
    #    topic_tracking.json 才能渲染「专题深读 · 更新机制」看板。
    ("topic_signals.py --daily",  "专题候选池扫描（每日榜单变化 → 专题候选）"),
    ("topic_tracker.py --check",  "专题断言复核（实测值 vs 阈值 → 四态裁决）"),
    # 🔴🔴 12-05：「今天就能动手」池 —— 必须夹在 build_index 之前：
    #    build_index 的首页行动台要读 actionable_opportunity.json。
    #    放在 topic_tracker 之后、build_index 之前，与其他产物同锁同数据日。
    ("generate_actionable.py",    "今天就能动手的机会（早期×付费榜×大市场）"),
    ("build_index.py",      "重建入口页 index.html"),
    # 🔴 #86：history 秒级索引的**每日增量**。放在主管线末尾而不是另起 cron：
    #    ① 与 collect 共用同一把 flock，天然串行，不与 10:15 涌现任务撞；
    #    ② 主管线结束即索引到位，不留下「新采集日未覆盖」的空窗；
    #    ③ 只读当天快照（1 天 / 约 2MB 写入），不是重任务。
    #    失败只记 ❌ 不中断后续（run_pipeline 的既有行为）。
    ("build_history_index.py --daily", "增量更新逐日轨迹索引（history 秒级）"),
    # 🔴 11-25：这份数据曾被移出 STEPS 且没有独立 cron → entry_age_data.json
    #    停在 11-22，页面上 46 个新市场全 0（数据其实每天都在采）。
    #    放回主管线末位：① 与 collect 共用 flock，天然串行不撞车；
    #    ② 该脚本全量读 63 国历史快照，属重脚本，放最后不影响前面的日报产物；
    #    ③ 已装 mem_guard.maybe_install() 护栏，沿用 ionice/nice。
    ("entry_age_distribution.py", "重建新进产品上架天数分布数据（entry_age_data.json）"),
]


def mem_available_mb():
    """读 /proc/meminfo 的 MemAvailable（MB）。取不到返回 None（不阻塞运行）。"""
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) // 1024
    except Exception:
        pass
    return None


def mem_guard(where, floor=MEM_FLOOR_MB):
    """内存地板闸门。返回 True = 可继续；False = 必须中止。

    🔴 这条存在的唯一原因：2026-11-22 09:22，cron 的 generate_analysis 步骤
    把整机内存吃光 → sshd/nginx 虽 LISTEN 但拿不到时间片 → 整机停摆 6.5 小时，
    直到用户从腾讯云控制台强制复位才恢复。进程自己必须知道「我快把机器压死了」。
    """
    mb = mem_available_mb()
    if mb is None:
        return True          # 非 Linux / 读不到 → 不阻塞
    if mb < floor:
        print(f"🔴 内存闸门触发：可用 {mb}MB < 地板 {floor}MB（{where}）→ 中止管线。", flush=True)
        print("   建议：① 只补特定日期用 --date；② 只改页面样式用 rerender_shells.py。", flush=True)
        return False
    return True


def step_cmd(script):
    """构造子进程命令：优先用 ionice -c 3 + nice -n 15 降低 IO/CPU 优先级。

    ionice 在部分环境缺失 → 降级为只用 nice（不报错，不阻断流程）。

    🔴 第六轮起支持「脚本 + 参数」形式（STEPS 里写成 "script.py --daily"）：
       topic_signals.py / topic_tracker.py 必须带参数运行，
       否则会走错分支（--daily 走增量、--check 走复核输出）。
    """
    py = sys.executable
    parts = str(script).split()
    script_path = os.path.join(BASE, parts[0])
    extra = parts[1:]
    if shutil.which("ionice"):
        base = ["ionice", "-c", "3", "nice", "-n", str(NICE_LEVEL), py, script_path]
    else:
        base = ["nice", "-n", str(NICE_LEVEL), py, script_path]
    return base + extra


def acquire_lock():
    """尝试非阻塞获取 /tmp/opening.lock；已经被别的实例持有则抛 SystemExit(0)。"""
    fd = open(LOCK_PATH, "w")
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd
    except OSError:
        print(f"⚠ 已有其它 run_pipeline 实例在跑（{LOCK_PATH} 被持有），本次跳过。", flush=True)
        fd.close()
        raise SystemExit(0)


def run_pipeline(quiet=False, force=False):
    today = datetime.date.today().strftime("%Y-%m-%d")
    print(f"=== App Store 多市场日报管线 · {today} ===", flush=True)
    # 🔴 2026-11-27：--force 真正跳过锁（此前 if/else 两分支相同，--force 是死代码）。
    #    跳过锁 = 不拿锁（lock_fd=None），而不是「拿了再假装没拿」。
    #    注意：--force 仍可能与 cron 当日实例撞车，只在确认锁空闲时用于手动补跑。
    lock_fd = None if force else acquire_lock()
    try:
        results = []
        for script, desc in STEPS:
            # 🔴 闸门必须在**进入步骤之前**检查（2026-11-22 事故教训）
            if not mem_guard(f"步骤开始前 · {desc}"):
                print("\n=== 已安全中止（内存地板触发），未执行后续步骤 ===", flush=True)
                return 2
            print(f"\n--- [{desc}] {script} ---", flush=True)
            cmd = step_cmd(script)
            r = subprocess.run(cmd, cwd=BASE,
                               stdout=subprocess.DEVNULL if quiet else None,
                               stderr=subprocess.DEVNULL if quiet else None)
            ok = (r.returncode == 0)
            results.append((script, ok))
            print(("✅ 成功" if ok else "❌ 失败 (exit %d)" % r.returncode), flush=True)
            # 步骤结束后再查一次：若某步把内存吃光，后面几步直接别跑
            if not mem_guard(f"步骤结束后 · {desc}"):
                print("\n=== 已安全中止（内存地板触发），未执行后续步骤 ===", flush=True)
                return 2
        failed = [s for s, ok in results if not ok]
        print(f"\n=== 完成：成功 {sum(1 for _,ok in results if ok)}/{len(results)} 步"
              + (f"，失败：{failed}" if failed else "，全部成功") + " ===", flush=True)
        return 1 if failed else 0
    finally:
        if lock_fd is not None:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
            lock_fd.close()


if __name__ == "__main__":
    args = set(sys.argv[1:])
    quiet = "--quiet" in args
    # 🔴 严禁 cron / 看门狗 / 任何自动化使用 --force（见顶部铁律）。
    #    --force 仅限人工确认 /tmp/opening.lock 空闲后手动补跑。
    sys.exit(run_pipeline(quiet=quiet, force="--force" in args))
