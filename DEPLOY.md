# 部署到云服务器

目标：让日报在云服务器上**独立定时运行**，不再依赖 WorkBuddy 自动化。
整套工具纯 Python 标准库实现，无需 pip 安装任何包。

## 1. 环境要求

- Python 3.8+（推荐 3.11/3.12），命令为 `python3`
- 出网权限：能访问 `itunes.apple.com`（Apple 官方 RSS，无需 API Key）
- 约 50MB 磁盘（历史快照会累积，可定期清理 `data/`）

## 2. 上传项目

把整个 `appstore-tracker/` 目录拷到服务器，例如 `/opt/appstore-tracker`：

```bash
# 本地（示例，路径按你的服务器改）
rsync -az --exclude='__pycache__' appstore-tracker/ user@<服务器IP>:/opt/appstore-tracker/
```

> 注意：目录本身已**零插件依赖**（`appstore_feed.py` 内联了取数逻辑），
> 所以拷过去直接能跑，不需要 WorkBuddy 环境。

## 3. 验证一次

```bash
ssh user@<服务器IP>
cd /opt/appstore-tracker
python3 run_pipeline.py
```

看到 `采集完成：8/8 段成功` 且产出 `index.html` 即正常。
（首跑会现场抓取并缓存 lookup；之后每天复用缓存，速度更快。）

## 4. 安装定时任务

两种方式任选其一。

### 方式 A：crontab（最轻量，推荐）

运行自带脚本（会幂等安装，重复执行不会重复添加）：

```bash
cd /opt/appstore-tracker
bash setup_cron.sh
```

默认每天 **17:00（服务器本地时区）** 运行，日志写入 `cron.log`。
要改时间，编辑 `setup_cron.sh` 里的 `0 17 * * *` 字段
（cron 时间按服务器时区，注意与你的目标市场时区对齐）。

查看已安装任务：`crontab -l`
临时停用：注释掉该行或 `crontab -r`（会清空全部，谨慎）

### 方式 B：systemd timer（服务器长期运行更稳）

`/etc/systemd/system/appstore-tracker.service`：
```ini
[Unit]
Description=App Store 多市场日报管线
After=network-online.target

[Service]
Type=oneshot
WorkingDirectory=/opt/appstore-tracker
ExecStart=/usr/bin/python3 /opt/appstore-tracker/run_pipeline.py --quiet
```

`/etc/systemd/system/appstore-tracker.timer`：
```ini
[Unit]
Description=每日运行 App Store 日报
[Timer]
OnCalendar=*-*-* 17:00:00
Persistent=true
[Install]
WantedBy=timers.target
```
启用：`systemctl enable --now appstore-tracker.timer`

## 5. 在服务器上查看报告

报告是静态 HTML，任选一种方式暴露：

- **最简**：`python3 -m http.server 8080 --directory /opt/appstore-tracker`，浏览器开 `http://<IP>:8080/`
- **生产**：用 nginx 反代该目录（建议加 basic auth 或仅内网访问，内容含榜单数据）
- **实时看板**（可选）：`python3 server.py` 提供 us/paid 实时刷新看板（默认 127.0.0.1:8799）

## 6. 故障排查

| 现象 | 处理 |
|------|------|
| 某段 `[SKIP]` | `collect.py` 对该段重试 3 次仍失败；多为网络抖动，次日自动恢复。可手动重跑该段（改 `MATRIX` 单段后跑 `collect.py`） |
| `cron.log` 报 `ModuleNotFoundError: appstore_feed` | 确认 crontab 的 `cd` 到了项目目录；cron 的 `PATH` 不含当前目录，必须用绝对路径 `cd` |
| 报告空白 / 旧数据 | 检查 `data/` 是否有当日快照；必要时删 `data/lookup_*.json` 后重跑以强制刷新缓存 |
| Apple RSS 偶发限流 | `appstore_feed.http_get` 已内置 2 次重试；若仍频繁，可在 `FEED` 调用处降低并发（本工具本就是串行） |

## 7. 与 WorkBuddy 自动化的关系

迁移到云服务器后，建议在 WorkBuddy 侧**停用**原来的每日自动化
（避免两端重复跑、双写同一批文件）。本项目的 `run_pipeline.py` 即为唯一生产入口。
