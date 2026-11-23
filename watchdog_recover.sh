#!/usr/bin/env bash
# =============================================================================
# 整机停摆看门狗 + 自动恢复（2026-11-22 事故后立）
# =============================================================================
# 背景：11-21 与 11-22 两次，整机因「生成脚本吃光内存」进入 D 状态：
#   - ICMP ping 正常（内核活着）
#   - HTTP/SSH 应用层无首字节（用户态拿不到时间片）
#   - 持续数小时，最终靠人工从腾讯云控制台强制复位才恢复
#
# 本脚本做两件事：
#   ① 看门狗：每 5 分钟探测应用层存活，连续 N 次失败则记录并尝试自愈
#   ② 自愈：杀掉失控的生成进程（最高优先级的止血动作），让机器自己恢复
#
# 🔴 铁律：看门狗**只杀进程，不重启机器**（重启权限在用户/云平台手里）。
# 🔴 铁律：绝不在看门狗里跑 run_pipeline.py（那是重任务）。
# 🔴 铁律：探测用 HTTP 完整请求（curl -w %http_code），不用裸 socket recv
#    —— 裸 socket 的 recv 超时在正常网络下也会出现（本机 11-22 实测 baidu:443
#    也超时，但 curl 返回 200），会误判。
#
# 安装：crontab -e 加入
#   */5 * * * * /www/wwwroot/opening/watchdog_recover.sh >> /tmp/watchdog.log 2>&1
# =============================================================================
set -u
BASE=/www/wwwroot/opening
LOG=/tmp/watchdog.log
STATE=/tmp/watchdog.state      # 连续失败计数
THRESHOLD=3                    # 连续失败次数达到即触发自愈
PORT=80

log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" >> "$LOG"; }

# ---- 1. 存活探测：HTTP 完整请求，拿到 200 就算活 -------------------------
code=$(curl -s -o /dev/null -w '%{http_code}' --noproxy '*' \
        --max-time 10 -H "Host: opening.yan.pub" \
        "http://127.0.0.1:${PORT}/index.html" 2>/dev/null || echo 000)

if [ "$code" = "200" ]; then
    if [ -f "$STATE" ]; then
        log "✅ 恢复正常（HTTP 200），清零失败计数（此前连续 $(cat "$STATE") 次失败）"
        rm -f "$STATE"
    fi
    exit 0
fi

# ---- 2. 失败计数 -----------------------------------------------------------
n=$(cat "$STATE" 2>/dev/null || echo 0)
n=$((n + 1))
echo "$n" > "$STATE"
log "⚠ 应用层无响应（HTTP=$code），连续失败第 $n 次（阈值 $THRESHOLD）"

if [ "$n" -lt "$THRESHOLD" ]; then
    log "   尚未达阈值，继续观察（可能是短暂抖动）"
    exit 0
fi

# ---- 3. 自愈：杀掉失控的生成进程（最高优先级止血） -------------------------
log "🔴 达到阈值，执行自愈：终止可能失控的生成进程"
# 🔴 2026-11-22 现场证据：打挂整机的进程 **不会死，它会一直抖**（STAT RN，不是 D 状态）。
#    pkill 默认发 SIGTERM —— 一个正在不停 page fault 的进程**可能不响应温和信号**。
#    所以：先 SIGTERM，等 3 秒，还在就 SIGKILL。
TARGETS='generate_analysis\.py|generate_report\.py|generate_raw\.py|run_pipeline\.py|collect\.py|backtest_opportunity\.py'

kill_targets() {
    local sig="$1"
    pkill -"$sig" -f "$TARGETS" 2>/dev/null
    return $?
}

if kill_targets TERM; then
    log "   已发送 SIGTERM，等待 3 秒确认"
    sleep 3
    if pgrep -f "$TARGETS" >/dev/null 2>&1; then
        log "   ⚠ 仍有进程存活（不响应 SIGTERM）→ 升级为 SIGKILL"
        kill_targets KILL
        log "   已发送 SIGKILL"
    else
        log "   已全部退出"
    fi
else
    log "   未发现失控进程"
fi

# ---- 4. 记录现场（供事后归因） ---------------------------------------------
log "---- 现场快照 ----"
uptime >> "$LOG" 2>&1
free -m >> "$LOG" 2>&1
ps aux --sort=-%mem 2>/dev/null | head -12 >> "$LOG" 2>&1
dmesg 2>/dev/null | tail -30 >> "$LOG" 2>&1

# ---- 5. 清理计数，下一轮重新观察 -------------------------------------------
echo 0 > "$STATE"
log "✅ 自愈动作完成（已终止失控进程）。若 10 分钟后仍无响应，需人工从云控制台强制复位。"
log "   后续补跑请用 _deploy_20261122a.md 的步骤，**严禁 run_pipeline.py --force**。"
exit 0
