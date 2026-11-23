#!/usr/bin/env bash
# 安装/更新 crontab 定时任务（幂等：先移除本项目旧条目再添加）
# 默认每天 09:00（服务器本地时区）运行 run_pipeline.py，日志写入 cron.log。
# 09:00 = 用户早高峰前自动出当日数据；早上 9 点后访问看到的就是当天数据。
# flock 守护：防止上一次任务未结束又被新一轮触发导致并发（重叠运行只会刷新
# 当日同名产物，但浪费接口配额与时间，故防并行）。
set -e

DIR="$(cd "$(dirname "$0")" && pwd)"
PYTHON="${PYTHON_BIN:-$(command -v python3)}"
MARKER="# OPENING_YAN_PUB"
# flock -n：非阻塞获取锁，已有其它实例在跑则本次直接退出（不重跑，避免重复刷新当日产物）。
LINE="0 9 * * * cd '$DIR' && flock -n /tmp/opening.lock '$PYTHON' run_pipeline.py --quiet >> '$DIR/cron.log' 2>&1 $MARKER"

# 取出非本项目的现有 crontab 行（过滤掉旧 marker）
( crontab -l 2>/dev/null | grep -v "$MARKER" ) > /tmp/crontab.appstore.current || true

# 写回：保留其它条目 + 新增本项目条目
{ cat /tmp/crontab.appstore.current; echo "$LINE"; } | crontab -

echo "✅ 已安装定时任务："
echo "$LINE"
echo ""
echo "查看：crontab -l    |    日志：tail -f '$DIR/cron.log'"
echo "防并发：脚本通过 flock /tmp/opening.lock 守护，重叠触发会被跳过。"
