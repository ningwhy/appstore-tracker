#!/usr/bin/env bash
# 安装/更新本项目三条 crontab 定时任务（幂等：先移除本项目旧条目再添加）
#   09:00 run_pipeline.py           → 采集 + 日报 + 首页
#   10:15 run_emergence_pipeline.py → 新涌现机会 HTML + JSON
#   10:30 check_opportunity_contract.py → P1-2 产物口径审计（轻量，秒级）
# 其它项目的 crontab 行会原样保留；10:15 错开 09:00~09:55 的重任务串。
set -e

DIR="$(cd "$(dirname "$0")" && pwd)"
PYTHON="${PYTHON_BIN:-$(command -v python3)}"
MARKER_MAIN="# OPENING_YAN_PUB"
MARKER_EMERGENCE="# OPENING_EMERGENCE"
MARKER_AUDIT="# OPENING_CONTRACT_AUDIT"
# 🔴 2026-11-27：LINE_MAIN 禁止再加外层 flock。run_pipeline.py 内部 acquire_lock() 已对
#    /tmp/opening.lock 做 LOCK_EX|LOCK_NB；外层 flock 进程先持有同一把锁，子进程再去拿
#    必然 Errno 11 → 61ms 内打印「已有其它实例」退出 → 整条采集静默跳过（11-26/11-27 连续两天）。
#    锁只能有一个持有者 = run_pipeline.py 自身。
LINE_MAIN="0 9 * * * cd '$DIR' && '$PYTHON' run_pipeline.py --quiet >> '$DIR/cron.log' 2>&1 $MARKER_MAIN"
LINE_EMERGENCE="15 10 * * * cd '$DIR' && flock -xn /tmp/emergence.lock -c \"$PYTHON run_emergence_pipeline.py --days 10 >> '$DIR/cron.log' 2>&1\" $MARKER_EMERGENCE"
LINE_AUDIT="30 10 * * * cd '$DIR' && $PYTHON check_opportunity_contract.py --dir '$DIR' >> '$DIR/cron.log' 2>&1 $MARKER_AUDIT"

# 保留所有非本项目条目，避免把服务器上 momentum / last30days / watchdog 等行覆盖掉。
CURRENT="$(crontab -l 2>/dev/null | grep -v "$MARKER_MAIN" | grep -v "$MARKER_EMERGENCE" | grep -v "$MARKER_AUDIT" || true)"
{
  if [ -n "$CURRENT" ]; then printf '%s\n' "$CURRENT"; fi
  echo "$LINE_MAIN"
  echo "$LINE_EMERGENCE"
  echo "$LINE_AUDIT"
} | crontab -

echo "已安装定时任务："
echo "$LINE_MAIN"
echo "$LINE_EMERGENCE"
echo "$LINE_AUDIT"
echo ""
echo "查看：crontab -l    |    日志：tail -f '$DIR/cron.log'"
echo "防并发：主链路由 run_pipeline.py 内部 acquire_lock() 持 /tmp/opening.lock（crontab 不再外层 flock）；新涌现链路 flock /tmp/emergence.lock。"
