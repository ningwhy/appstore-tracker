# App Store 多市场榜单 · 每日结论日报

一个**零第三方依赖**、可独立部署的 App Store 榜单跟踪与蓝海研判工具。
覆盖 **美国 / 中国 / 日本 / 英国 × 免费榜 / 付费榜**，自动识别近 180 天新晋 App、
聚合官方 lookup 详情、生成「趋势信号 + 蓝海候选」研判，并产出可浏览的入口页。

> 本项目已**去除对 WorkBuddy 插件 / 自动化的依赖**：取数逻辑内联为 `appstore_feed.py`，
> 整套流水线由 `run_pipeline.py` 统一驱动，可直接拷到任意装有 Python 3.8+ 的机器用 cron 定时运行。

## 能力一览

| 步骤 | 脚本 | 产物 |
|------|------|------|
| 采集 | `collect.py` | `data/snapshot_{country}_{type}_{时间戳}.json`（每段独立快照，带 3 次重试） |
| 原始日报 | `generate_report.py` | `report_YYYY-MM-DD.html` + `summary_YYYY-MM-DD.json`（中英双语，逐 App 研究卡） |
| 研判 | `generate_analysis.py` | `analysis_YYYY-MM-DD.html` + `analysis_summary_YYYY-MM-DD.json`（数据驱动赛道分级） |
| 入口页 | `build_index.py` | `index.html`（头条 KPI + 当日报告主入口 + 历史表） |

研判报告的「赛道研判」由当日真实数据驱动（分类密度 / 跨市场验证 / 稀疏信号），
不再写死；lookup 结果按日期缓存，保证 report 与 analysis 的统计一致。

## 快速开始

```bash
cd appstore-tracker
python3 run_pipeline.py          # 跑完整管线，约 1 分钟内完成
python3 run_pipeline.py --quiet  # 仅看每步成败（适合 cron）
```

打开 `index.html` 即可查看当日报告与历史。

## 目录结构

```
appstore-tracker/
├── appstore_feed.py     # 内联取数（Apple 官方 RSS，无插件依赖）
├── collect.py           # 多国家×多榜单采集（含重试）
├── generate_report.py   # 原始榜单结论日报
├── generate_analysis.py # 趋势信号 + 蓝海候选研判
├── build_index.py       # 入口页
├── run_pipeline.py      # 一键管线（项目自有统一入口）
├── server.py            # 可选：us/paid 实时看板（同目录静态服务）
├── data/                # 快照与 lookup 缓存
├── requirements.txt     # 仅标准库，无需 pip 安装
├── setup_cron.sh        # 一键安装定时任务
├── DEPLOY.md            # 云服务器部署指南
└── *.html / *.json      # 生成的报告与概要
```

## 部署与定时

见 [DEPLOY.md](./DEPLOY.md)：把本目录整体拷到云服务器，跑一次 `run_pipeline.py` 验证，
再用 `setup_cron.sh` 装一条 crontab 即可每日自动产出。
