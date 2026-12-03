# App Store Tracker 数据与页面归档包 · 说明（2026-12-03 更新）

服务器：154.8.237.35（腾讯云轻量）· 站点根目录 `/www/wwwroot/opening`

---

## 一、先说结论：「覆盖了没反应」是为什么

因为**页面 HTML 和数据 JSON 都是「生成产物」，不是数据源**。

```
data/  ← 真正的数据源（快照 + lookup）
   │
   ├─ generate_report.py    ─→ report_<date>.html（13KB 壳页）
   │                       ─→ report_fragments_<date>.json（6.1MB，页面真正的内容）
   │                       ─→ summary_<date>.json
   │
   ├─ generate_analysis.py  ─→ analysis_<date>.html（16KB 壳页）
   │                       ─→ analysis_fragments_<date>.json（0.2MB）
   │                       ─→ analysis_summary_<date>.json
   │
   ├─ generate_raw.py       ─→ raw_<date>.html（17.9MB，⚠ 全量榜单**内联**在 HTML 里）
   │
   └─ build_index.py        ─→ index.html（历史表靠 fetch fragments 拼出来）
```

**所以**：
- 只覆盖 `data/` → 页面**不会变**，因为 fragments / HTML 没重新生成
- 想让页面跟着变 → **必须重跑生成器**
- 🔴 `raw_<date>.html` 是例外：**它把全量榜单直接内联进 HTML**（17.9MB/页 × 93 页 = 695MB），
  这才是「数据写在 html 里」真正成立的地方

**实测验证（12-03）**：`data/` 足够重建一切。
```bash
python3 generate_report.py --date 2026-11-27
# → report generated: report_fragments_2026-11-27.json  size: 6195.5 KB
# → 耗时 148.95s | 峰值 RSS 277956kB
# → 且 data/lookup_2026-11-27.json 的 md5 **未变**（重建不破坏历史数据）
```

---

## 二、三个包怎么选

| 包 | 体积 | 内容 | 用途 |
|---|---|---|---|
| **`appstore_snapshots_20261201.tar.gz`** | **94 MB** | 7142 份榜单快照 + 蓝海带归档 | **算跨日指标**（chartDays / streakDays / 新进榜）的唯一数据源 |
| **`appstore_pages_20261203.tar.gz`** | **163 MB** | 704 个页面产物：93 个 raw 页 + 192 份 fragments + 194 个壳页 + summary + 静态资源 | **保留原样的历史页面**（不想重跑就解压即用） |
| `appstore_data_20261201.tar.gz` | 695 MB | 上面 snapshots + 93 份历史 lookup + 顶层元数据 | 需要历史价格/评分/描述时用 |

### 典型用法

**用法 A：只想在新服务器上继续跑（推荐）**
```bash
# 1) 拉快照包
curl -C - -O https://opening.yan.pub/appstore_snapshots_20261201.tar.gz
tar -xzf appstore_snapshots_20261201.tar.gz -C /path/to/appstore-tracker/data/

# 2) 拉代码（另一个仓库）
git clone git@github.com:ningwhy/appstore-tracker.git

# 3) 跑生成器重建页面（数据源齐全即可）
cd /path/to/appstore-tracker
python3 generate_report.py --date 2026-11-27    # 支持补日重建
python3 generate_analysis.py --date 2026-11-27
python3 build_index.py
```

**用法 B：要保留原样的历史页面（不重跑）**
```bash
curl -C - -O https://opening.yan.pub/appstore_pages_20261203.tar.gz
tar -xzf appstore_pages_20261203.tar.gz -C /path/to/appstore-tracker/
# 解压后站点根目录就有 report_*.html / analysis_*.html / raw_*.html /
# *_fragments_*.json / index.html / app_hover.js / app_media.json …
# 直接用 nginx 托管即可
```
⚠ 用法 B 的页面是**旧口径**（12-30 之前的价格币种是漂移的，见下）。

---

## 三、包里有什么（704 个文件）

```
report_*.html               98 个  13KB 壳页（fetch report_fragments_<date>.json）
analysis_*.html             98 个  16KB 壳页（fetch analysis_fragments_<date>.json）
report_fragments_*.json     96 个  6.1MB  ← report 页真正的内容
analysis_fragments_*.json   96 个  0.2MB
summary_*.json              98 个
analysis_summary_*.json     98 个
raw_*.html                  93 个  17.9MB ← ⚠ 全量榜单内联在 HTML 里
raw.html / index.html / last30days.html / momentum.html / topic*.html
blueocean_paid_tools.html / emergence.html / entry_age_trend.html
entry_age_data.json / topic_*.json / blueocean_* / emergence* / *_data.json / device_watch.json
app_hover.js / genre_filter.js / genre_filter.css / genre_map.json / app_media.json
```

**没包含**（重要）：
| 排除项 | 原因 |
|---|---|
| `api_keys.txt` | **含真实 Bearer key，绝不外传** |
| `data/` | 另两个包（snapshots / data） |
| `_bak_*` / `*.log` | 备份与日志 |
| `_internal/` | 内部服务 |

---

## 四、坑位提醒

### 🔴 1. 价格字段的币种：12-30 之前不可信
`price` 曾随国家遍历顺序每天漂移（TypeDraw 三天分别是 CNY 15.0 / NGN 7900 / EUR 5.99），
蓝海带的美元带因此把 25 个里的 21 个误判「价格出带」。
- 12-30 起修复为「美区优先」，`lookup_*.json` 带 `priceCurrency` 字段
- **跨 12-30 比较价格要用 `priceCurrency` 判断**，否则结论会错
- 用法 A 重建出来的是**新口径**；用法 B 直接解压是**旧口径** —— 两者混用会导致数字对不上

### 🔴 2. 区域独占 App 拿不到图
美区不存在的 App（只在 1~2 国上架）拿不到统一 icon/截图 URL，
`app_media.json` 里会缺 → 页面显示首字母占位块。12-03 实测 18224 个里 87 个如此。

### 🔴 3. `app_media.json` 有 14.6MB
页面加载它要 ~11 秒（服务器上行 ~350KB/s）。
`app_hover.js` 已改成**两阶段**：先插首字母占位块，媒体库到位后再换成真图 → 首屏不再空白。

### 🔴 4. raw 页很重
`raw_*.html` 每个 17.9MB（榜单全量内联），93 个共 695MB。
如果只需要 report/analysis 的内容，可以不带走 raw 页。

---

## 五、校验

```bash
gzip -t appstore_pages_20261203.tar.gz              # 通过
tar -tzf appstore_pages_20261203.tar.gz | wc -l      # 704
tar -tzf appstore_pages_20261203.tar.gz | grep -c fragments   # 192
tar -tzf appstore_pages_20261203.tar.gz | grep -c '^raw_'      # 93
```
