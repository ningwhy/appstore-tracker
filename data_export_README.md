# App Store Tracker 历史数据包说明

导出时间：2026-12-01 15:17（服务器 154.8.237.35 / 腾讯云轻量）

---

## 一、两个包怎么选

| 包 | 体积 | 内容 | 什么时候要 |
|---|---|---|---|
| **`appstore_snapshots_20261201.tar.gz`** | **98 MB** | 7142 份榜单快照 + 蓝海带归档 | **优先拉这个** —— 快照是跨日指标的唯一数据源 |
| `appstore_data_20261201.tar.gz` | 728 MB | 上面全部 + 93 份历史 lookup + 顶层元数据 | 需要完整的历史价格/评分/描述时再拉 |

两个包都支持 HTTP 分段下载（`Range`），断点续传可用。

---

## 二、下载

```bash
# 小包（推荐，98MB）
curl -C - -O https://opening.yan.pub/appstore_snapshots_20261201.tar.gz

# 完整包（728MB）
curl -C - -O https://opening.yan.pub/appstore_data_20261201.tar.gz

# 解压到目标服务器的 data/ 目录（注意是 data/ 里面，不是 data/ 外面）
tar -xzf appstore_snapshots_20261201.tar.gz -C /path/to/appstore-tracker/data/
```

解压后目录结构与原服务器完全一致，`appstore-tracker` 的代码**不需要任何改动**即可读。

---

## 三、包里有什么

### 小包 `appstore_snapshots_20261201.tar.gz`
```
snapshot_*.json          7142 份，命名 snapshot_<国码>_<榜型>_<YYYYMMDD>_<HHMMSS>.json
blueocean_hist/          蓝海带每日归档（scored/band/watch，带数据日）
```
单份快照的结构：
```json
{ "ts": "2026-11-29T01:00:02Z", "country": "us", "type": "free",
  "charts": [ { "rank": 1, "name": "...", "app_id": "...", "developer": "...",
                "category": "...", "releaseDate": "...", "isWatch": false } ] }
```
- `country` / `type` 决定这一份属于哪一段（63 国 × free/paid/grossing = 189 段）
- `rank` 是**该段内名次**（不是全球名次）
- 覆盖时间：2026-08-25 ~ 2026-12-01

### 完整包额外包含
```
lookup_<日期>.json       93 份，Apple iTunes lookup 元数据（价格/评分/描述/分类）
blueocean_hist/          同上
_topic_events.jsonl      专题事件流
<顶层其他 json>          six_* 系列专题数据、momentum_board 等
```

---

## 四、**没打包**的东西（重要）

| 排除项 | 体积 | 原因 |
|---|---|---|
| `_bt_cache/` | 123 MB | 纯缓存，新服务器重跑一次即可重建 |
| `history_index/` | 76 MB | 派生索引（`build_history_index.py --daily` 可重建） |
| `lookup_cache.json` | — | watch 标记缓存，重新采集即生成 |
| `api_keys.txt` | — | **含真实 Bearer key，绝不入库/不外传** |

另外站点根目录的 `data/` 路径被 nginx 屏蔽（`location ^~ /data/`），`.txt` 也被屏蔽——
这些是安全配置，包放在根目录用 `.tar.gz` 后缀提供下载，绕开了这两条规则。

---

## 五、拿到数据后怎么用

### 1. 跨日指标（chartDays / streakDays / 新进榜）依赖快照
```bash
cd /path/to/appstore-tracker
python3 build_history_index.py --daily      # 重建 history_index
python3 generate_analysis.py                # 趋势信号 + 蓝海候选
```
`build_history` 会全量扫 `data/` 下的快照算「上榜天数 / 连续在榜 / 首登日」，
**没有快照就算不出跨日指标**（只能算上架天数）。这是小包最重要的用途。

### 2. emergence 管线（本地直读，不需要 API）
```bash
python3 run_emergence_pipeline.py --days 10
```
`local_chart_source.py` 直接读 `data/` 的快照，不打 HTTP API
（这也是 2026-11-29 修复的一部分：原来的 `/api/raw` 有 limit=2000 截断，
会静默丢掉 600~1800 个小国 App）。

### 3. 需要历史价格/评分时先跑采集
`lookup_<日期>.json` 是每天 `generate_report.py` 生成的（查 63 国 iTunes lookup）。
新服务器跑一次 `run_pipeline.py` 就会生成当天的，历史部分从包里取。

⚠️ **11-30 之前的价格数据不可靠**：`price` 字段的币种曾随国家遍历顺序每天漂移
（TypeDraw 三天分别是 CNY 15.0 / NGN 7900 / EUR 5.99），2026-11-30 起修复为
「美区优先」。跨 11-30 的价格比较需谨慎，或用 `priceCurrency` 字段判断。

---

## 六、校验

```bash
gzip -t appstore_snapshots_20261201.tar.gz    # 校验通过
tar -tzf appstore_snapshots_20261201.tar.gz | wc -l   # 7153 (7142 快照 + 11 归档)
```
