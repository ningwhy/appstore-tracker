# App Store 多市场原始数据 API · 使用说明

> 面向**其他智能体（Agent）**的标准化数据接口，返回机器可读的 JSON。
> 零第三方依赖（仅 Python 标准库）。源码：`api_server.py`

---

## 1. 启动服务

```bash
cd /path/to/appstore-tracker

# 最简：本机 127.0.0.1:8080，无 Key 时自动生成并写入 api_keys.txt
python3 api_server.py

# 指定监听地址 / 端口 / Key
python3 api_server.py --host 0.0.0.0 --port 8080 --key YOUR_SECRET_KEY

# 或用环境变量（推荐生产环境）
export APPSTORE_API_KEY="agent1key,agent2key"   # 可多个，逗号分隔
export APPSTORE_ADMIN_KEY="admin-secret"        # 仅用于 /api/reload
python3 api_server.py --host 0.0.0.0 --port 8080
```

- Key 优先级：`--key` > 环境变量 `APPSTORE_API_KEY` > 文件 `api_keys.txt`（首次自动生成）。
- 管理员 Key：`APPSTORE_ADMIN_KEY` 环境变量，或 `api_keys.txt` 中 `admin:<key>` 行。
- 启动时会**预热内存缓存**（latest 当天数据），日志会打印可用数据日期。

---

## 2. 鉴权（所有数据端点都需要）

二选一：

```bash
# 方式 A：请求头
curl -H "Authorization: Bearer <KEY>" ...

# 方式 B：查询参数
curl "...?api_key=<KEY>"
```

`/api/health` 免鉴权，用于探活。

---

## 3. 统一返回结构

**成功**
```json
{ "ok": true, "data": <object|array>, "meta": { ... }, "error": null }
```

**失败**
```json
{
  "ok": false, "data": null, "meta": null,
  "error": { "code": "INVALID_PARAM", "message": "说明", "param": "字段名" }
}
```

**错误码**

| HTTP | code | 含义 |
|------|------|------|
| 400 | `INVALID_PARAM` | 参数非法（message 说明，param 指出字段） |
| 401 | `UNAUTHORIZED` | 缺少 API Key |
| 403 | `FORBIDDEN` | Key 无效 / 权限不足（如普通 Key 调 reload） |
| 404 | `NOT_FOUND` | 资源不存在（app_id / data_date） |
| 405 | `METHOD_NOT_ALLOWED` | 方法不支持 |
| 429 | `RATE_LIMITED` | 频率超限（每 IP 120 次/分钟） |
| 500 | `INTERNAL` | 服务器内部错误 |

---

## 4. 端点一览

| 方法 | 路径 | 说明 | 鉴权 |
|------|------|------|------|
| GET | `/api/health` | 健康检查 | 免 |
| GET | `/api/meta` | 数据集元信息（含 watch 总览） | 需 |
| GET | `/api/segments` | 国家×榜单段列表 | 需 |
| GET | `/api/categories` | 分类 × watch 渗透率排行（带过滤） | 需 |
| GET | `/api/countries` | 国家 × watch 渗透率排行 | 需 |
| GET | `/api/blue-ocean` | 一键机会候选（见下） | 需 |
| GET | `/api/diff` | 跨日 diff（新增/掉榜/排名变化） | 需 |
| GET | `/api/trends` | 全网周度趋势摘要 | 需 |
| GET | `/api/similar` | 相似 App 推荐（分类+watch+国家+排名） | 需 |
| GET | `/api/app/<id>/history` | 单个 App 多日排名轨迹 | 需 |
| GET | `/api/raw` | 按条件检索原始 App | 需 |
| GET | `/api/raw/<app_id>` | 单个 App 全量信息 | 需 |
| POST | `/api/reload` | 清缓存并重新加载快照 | 需管理员 Key |

---

## 5. 各端点示例

### 5.1 健康检查
```bash
curl http://127.0.0.1:8080/api/health
# {"ok":true,"data":{"status":"up","service":"appstore-raw-api",...},"meta":null,"error":null}
```

### 5.2 元信息 /api/meta
```bash
curl -H "Authorization: Bearer <KEY>" http://127.0.0.1:8080/api/meta
# data = { data_date, total_apps, segments, countries, generated_at,
#          watch: { total: 180, penetration_pct: 5.8 },    # watch 总览
#          available_dates:["2026-08-28","2026-08-27",...], query_data_date }
```
`watch` 字段直给大盘 watch 渗透率，agent 拿到即可判断竞争度。

### 5.3 段列表 /api/segments
返回 53 个「国家×榜单」段，含计数与主导分类：
```bash
curl -H "Authorization: Bearer <KEY>" "http://127.0.0.1:8080/api/segments?data_date=2026-08-28"
# data = [ { "country":"us","country_name":"美国","chart":"free",
#            "app_count":100,"top_category":"Games" }, ... ]
```

### 5.4 分类 × watch 渗透率 /api/categories
直接回答"哪些分类里做手表是标配，哪些是空白窗口"——**agent 做机会评估的核心数据**。

```bash
curl -H "Authorization: Bearer <KEY>" "http://127.0.0.1:8080/api/categories"
# data: [ {category, total, watch_total, watch_pct, avg_best_rank,
#          new_recent_count, sample_watch_apps:[{id,name,bestRank}]}, ... ]
# 按 watch_pct 倒序（高渗透排前 → 蓝海信号）
```
返回示例（top 3 高渗透）：
```
Weather          | watch  8/ 10 (80.0%) | avgRank=42.5
Health & Fitness | watch 23/ 43 (53.5%) | avgRank=61.7
Navigation       | watch  7/ 27 (25.9%) | avgRank=48.4
```
`meta.high_penetration_count` (≥30%) 与 `meta.low_penetration_count` (<10%) 给出**机会窗口数**，agent 一眼读出大盘结构。

**过滤参数**：
| 参数 | 取值 | 默认 | 说明 |
|------|------|------|------|
| `min_total` | 1..10000 | 3 | 分类最少 App 数（过滤小样本） |
| `min_watch_pct` / `max_watch_pct` | 0..100 | 不限 | 渗透率范围（找空白窗口用 `min=0 max=10`；找成熟生态用 `min=30`） |
| `sort` | `watch_pct`/`total`/`new_recent_count` | `watch_pct` | 排序字段 |
| `data_date` | `YYYY-MM-DD` / `latest` | `latest` | 历史归档 |

示例（找"watch 渗透率 < 10% 且分类规模 ≥ 20 款"的窗口）：
```bash
curl -H "Authorization: Bearer <KEY>" \
  "http://127.0.0.1:8080/api/categories?max_watch_pct=10&min_total=20&sort=total"
```

### 5.5 国家 × watch 渗透率 /api/countries
与 /api/categories 对称的地理维度——回答"哪些国家用户对手表买单意愿强"。

```bash
curl -H "Authorization: Bearer <KEY>" "http://127.0.0.1:8080/api/countries"
# data: [ {country, country_name, flag, total, watch_total, watch_pct,
#          avg_best_rank, segment_count, new_recent_count, top_categories:[{category,count}]}, ... ]
# 按 watch_pct 倒序（手表生态最成熟的国家排前）
```
返回示例（top 5）：
```
🇺🇸 us 美国  | watch 37/355 (10.4%) seg=3
🇨🇳 cn 中国  | watch 32/335 ( 9.6%) seg=3
🇩🇪 de 德国  | watch 33/357 ( 9.2%) seg=3
🇬🇧 gb 英国  | watch 18/197 ( 9.1%) seg=2
🇨🇩 cd 刚果金 | watch 29/368 ( 7.9%) seg=3
```
**关键 insight**：🇯🇵 日本 watch 渗透率 2.8% 最低 —— 日本作为传统电子消费品强国，手表 App 几乎是空白，是出海新窗口。

`meta.high_watch_countries` (≥15%) 与 `meta.low_watch_countries` (<5%) 给出地理机会窗口数。

参数：`min_total`（1..10000，默认 5）+ `data_date`。

### 5.6 一键机会候选 /api/blue-ocean
综合多维度的"值得深入看的 App"——agent 一个请求拿现成名单，省去自己拼参数。

**入选条件**（AND）：
- releaseDays ∈ [0, max_release_days]（默认 180）
- bestRank ≤ 100（在榜内）
- countries 数量 ≥ 2（跨段活跃，非单国小众）
- 若 `watch=1` 则必须支持 Apple Watch

**排序**：bestRank 升序（最热门排前）

**参数**：`max_release_days` (0–3650, 默认 180)、`watch` (1/true/yes)、`limit` (1–200, 默认 20)、`data_date`

```bash
# 默认：180 天内上架、跨段活跃
curl -H "Authorization: Bearer <KEY>" \
  "http://127.0.0.1:8080/api/blue-ocean?limit=10"

# 仅看支持手表的：上架 180 天内 + watch + 跨段活跃
curl -H "Authorization: Bearer <KEY>" \
  "http://127.0.0.1:8080/api/blue-ocean?watch=1&limit=10"

# 更激进：90 天内上架 + watch
curl -H "Authorization: Bearer <KEY>" \
  "http://127.0.0.1:8080/api/blue-ocean?watch=1&max_release_days=90&limit=10"
```
返回 data 形如 `/api/raw`，每条 App 完整字段 + `isWatch` 标志。

### 5.7 初期机会（分层） /api/rising-stars

**这是给 agent 做选品最该用的端点**——它把「哪些 App 正在真实起量」算好了，agent 不用自己拼参数。

与 `/api/blue-ocean` 的区别：blue-ocean 是**静态条件过滤**（上架天数 + 在榜 + 跨市场），
rising-stars 是**动态信号**（相对基线的排名改善），能筛掉「一直在榜但已经躺平」的老面孔。

> 🔴 **P0-1（11-25）**：`today_date` 现在固定取本次 `load_data` 的 `meta.data_date`，
> `lookback_date` 由它按 `lookback_days` 推导，不再从 API 进程的 `CACHE.keys()` 猜日期。
> 因此 `meta.baseline.today_date` 必须与 `meta.data_date` 一致；基线缺失或计算失败时
> `data=[]`、`baseline_ok=false`、`baseline_error` 有值，不会回显上一次成功的陈旧基线。

**入选条件**（AND）：
- 上架 14–180 天
- 评分/评论数据已退出门槛与打分（数据源不可信，见项目记忆）
- 排名改善 ≥ 20 位，或当日首次上榜

**分层输出**（各 5 条，共 10 条）：

| 层 | 判据 | 目标 | 14 天存活率 | 峰值升段率 | 跨市场扩散率 |
|---|---|---|---|---|---|
| 高位观察位 `high` | 入场 rank ≤ 40 | 求**稳** | 95.7% | 28.6% | 25.3% |
| 榜尾起量位 `tail` | 入场 rank > 40 | 求**爆** | 65.7% | 50.0% | 8.0% |

> 🔴 **两层目标互斥，不要混读成一张可信度榜单。** 高位层长期活着但涨得慢；
> 榜尾层容易冲高也容易掉。要「稳」看 high，要「爆」看 tail。

> 🔴 **口径铁律：对外只能写「峰值升段」，不能写「升段」。**
> 榜尾层峰值升段 50.0%，但**终点**升段只有 22.9%（与高位层 17.1% 无显著差异，p=0.53）。
> 榜尾层多的是「中途冲过一个段位又掉下来」。把「峰值升段」写成「升段」，
> 会**高估榜尾层 2 倍以上**。

**参数**：`limit`（1–200，默认 20；实际受每层 5 条 × 2 层约束）、`max_countries`、`watch`、`data_date`

```bash
curl -H "Authorization: Bearer <KEY>" \
  "http://127.0.0.1:8080/api/rising-stars"

# 只看支持 Apple Watch 的
curl -H "Authorization: Bearer <KEY>" \
  "http://127.0.0.1:8080/api/rising-stars?watch=1"
```

返回 `data` 形如 `/api/raw`，额外带分层标记：

```json
{
  "id": "6816296165", "name": "GeoTag TM3°",
  "category": "Utilities", "bestRank": 32,
  "releaseDays": 29, "ratingCount": 0,
  "countries": ["id"], "charts": ["free"],
  "layer": "high",              // high = 高位观察位 / tail = 榜尾起量位
  "score": 78,
  "url": "https://www.qimai.cn/app/baseinfo/appid/6816296165/country/id"
}
```

`meta` 回显算法参数与基线健康度：

```json
"meta": {
  "data_date": "2026-11-03",
  "query": { "lookback_days": 7, "min_release_days": 14, "max_release_days": 180,
             "max_rating_count": 2000, "limit": 20 },
  "returned": 10,
  "baseline": { "baseline_ok": true, ... }
}
```

> `baseline.baseline_ok = false` 时说明**基线不可信**（常见于首批采集日、或 D-7 数据缺失），
> 此时候选为 0 或大幅减少是**正确行为，不是故障**。agent 读到 `false` 应降级处理而非重试。

### 5.8 检索原始 App /api/raw（核心）
所有过滤条件见下表，支持组合。

> 🔴 **上架天数 ≠ 上榜天数**（11-21 语义修正，最易误解的一处）
>
> | 概念 | 字段 | 含义 |
> |---|---|---|
> | **上架天数** | `releaseDays` | App Store **商店上架**至今（Apple 官方 releaseDate） |
> | **上榜天数** | `chartDays` | **首次进入我方榜单** → 最新日（含中间断档） |
> | **在榜天数** | `streakDays` | 当前**连续在榜**时长（真掉榜才重置） |
> | **首登日** | `chartFirst` | 首次进入我方榜单的日期 |
>
> 🔴 **上架日口径（11-22 修正）**：`releaseDate` 现在是**跨国家区取的最早已知上架日**。
> Apple RSS 的 `im:releaseDate` 是**该国家区的本地上架日**，不是全球统一首发日。
> 旧实现用 first-wins（取遍历时首个国家区的值），实测 **796/6513（12.2%）** 的 App
> 跨区不一致，最大差 **4813 天**（例 `500003565`：ca/us=2012-02-22，au/mx/gb/es=2024~2025）。
> 新增溯源字段：`releaseDateSource`（取自哪个国家区）、`releaseDateSpread`（跨区最大差，天）、
> `releaseDateCountries`（有几个国家区的日期）。⚠️ 取最早意味着这是**下界**——
> 我们只观测到已采集国家区的日期，未覆盖的更早首发无从得知。
>
> 🔴🔴 **「新进榜」是四个粒度，不是一个**（11-22 语义澄清，最易误解的第二处）
>
> 用户的三个反问：
> > 什么叫新进榜，什么算新进，进了哪个国家算新进？
> > 今天进了，明天没进，后天又进了，还叫不叫新进？
> > 今天进了日本，明天进了韩国，叫不叫新进？
>
> 答案：**「新进榜」拆成四个并列事实**，用 `new_kind` 参数筛选（四者互斥）：
>
> | `new_kind` | 字段 | 含义 | 对应用户的问 |
> |---|---|---|---|
> | `first` | `chartFirstToday` | **全球首次上榜** —— 此前从未出现在任何国家的任何榜单 | 「什么叫新进」 |
> | `market` | `marketFirstToday` / `marketFirstCount` | **新市场首登** —— 首次进入某个国家（列表含国码） | 「进了哪个国家算新进」 |
> | `seg` | `segFirstToday` / `segFirstCount` | **段级首登** —— 首次进入某国某榜型（形如 `jp/free`） | 更细粒度 |
> | `reentry` | `chartReentryToday` | **回归榜** —— 此前进过，今天掉榜后重新进榜（**不是**首次） | 「今天进、明天没进、后天又进」 |
>
> - **掉榜后回来还叫「新进」吗？** 不算「首次」，但算「回归」。旧参数 `new_today`
>   （判据 `chartEnteredToday` = 连续在榜段起点=今天）把两者混为一谈，已由 `new_kind` 取代。
> - **今天进日本、明天进韩国？** 两个都算「新市场首登」（各自记录在该国的首登日），
>   都不算「全球首次上榜」。
> - 🔴 **「新市场首登」带可信度门槛**：该国家段必须在今天之前采过至少 1 天。
>   11-21 扩到 63 国，当天大多数新国家段**只采了 1 天**；不设门槛时
>   18325 个 (app,国家) 组合会被判成新市场首登，其中只有 **310 个**是真的
>   （其余是「我们今天才开始看这个国家」的伪信号）。
>
> ⚠️ `chartTruncated=true` 表示该 App 的 `chartDays` 只是**下界**（它的轨迹首日 == 数据采集起始日，
> 真实上榜更早，只是没采到）—— 需要精确值时看 `chartFirst`。

```bash
# 日本免费榜、仅游戏、当日新上榜，取前 5 个
curl -H "Authorization: Bearer <KEY>" \
  "http://127.0.0.1:8080/api/raw?countries=jp&chart=free&game=game&new_today=1&limit=5"

# 🔴 上榜天数 ≤ 3（近 3 天新进榜的老 App）—— 选品最常用的口径
curl -H "Authorization: Bearer <KEY>" \
  "http://127.0.0.1:8080/api/raw?max_chart_days=3&sort=chartDays&order=asc&limit=20"

# 美国+日本、近 30 天上架的游戏，按上架天数升序
curl -H "Authorization: Bearer <KEY>" \
  "http://127.0.0.1:8080/api/raw?countries=us,jp&game=game&max_release_days=30&sort=releaseDays&order=asc&limit=10"

# Apple Watch 支持：美国免费榜上的 watch 应用
curl -H "Authorization: Bearer <KEY>" \
  "http://127.0.0.1:8080/api/raw?watch=yes&countries=us&chart=free&sort=bestRank&limit=10"

# Apple Watch + 健康健身 + 90 天内新发（找潜在 watch 健康类新机会）
curl -H "Authorization: Bearer <KEY>" \
  "http://127.0.0.1:8080/api/raw?watch=yes&category=health&max_release_days=90&sort=releaseDays&order=asc&limit=10"

# 查询指定日期的历史归档
curl -H "Authorization: Bearer <KEY>" \
  "http://127.0.0.1:8080/api/raw?data_date=2026-08-27&limit=3"
```

**/api/raw 参数表**

| 参数 | 取值 | 默认 | 说明 |
|------|------|------|------|
| `chart` | `all`/`free`/`paid`/`grossing` | `all` | 榜单类型 |
| `game` | `all`/`game`/`nongame` | `all` | 游戏筛选 |
| `watch` | `all`/`yes`/`no` | `all` | Apple Watch 支持（见下） |
| `countries` | 逗号分隔 ISO-2，如 `us,jp,br` | 全部 | App 出现在任一即命中 |
| `category` | 字符串 | 不过滤 | 子串匹配标准化分类名 |
| `max_release_days` | 非负整数 | 不限 | **上架**天数上限（App Store 商店上架至今） |
| `max_chart_days` | 非负整数 | 不限 | **上榜**天数上限（进入我方榜单至今） |
| `new_today` | `1`/`true`/`yes` | 关 | 仅**当日新进榜**（连续在榜天数=1） |
| `new_week` | `1`/`true`/`yes` | 关 | 仅**近 7 天新进榜**（连续在榜≤7 天） |
| `new_recent` | `1`/`true`/`yes` | 关 | 仅**新上架**≤180 天（releaseDays ≤ 180） |
| `min_rank` / `max_rank` | 1–100 | 1 / 100 | 最佳排名区间 |
| `search` | 字符串 | 不过滤 | App 名/开发者 子串（不区分大小写） |
| `sort` | `bestRank`/`releaseDays`/`chartDays`/`name` | `bestRank` | 排序字段 |
| `order` | `asc`/`desc` | `asc` | 排序方向 |
| `limit` | 1–2000 | 200 | 返回条数 |
| `offset` | ≥0 | 0 | 偏移量（分页） |
| `data_date` | `YYYY-MM-DD` / `latest` | `latest` | 查询哪天的数据 |

> **`watch` 维度说明**：通过 iTunes lookup API 的 `supportedDevices` 字段判断（出现 `Watch*-Watch*` 即视为支持）。当前大盘渗透率约 **6%**（3155 款里 180 款支持），是竞争度显著低于 iPhone/iPad 的细分维度。典型高渗透分类：Weather 80% / Health & Fitness 53% / Navigation 25% / Music 17%。可与 `category`、`max_release_days`、`countries` 等组合，定位"分类里做手表的少数派"——典型蓝海信号。

**返回 data 中单个 App 字段**
```json
{
  "id": "6801322823",
  "name": "App 名称",
  "developer": "开发者",
  "category": "Games",
  "url": "https://www.qimai.cn/app/baseinfo/appid/.../country/us",
  "releaseDate": "2024-01-15",
  "releaseDays": 952,            // null = 未知
  "isGame": true,
  "isWatch": true,                // Apple Watch 支持（基于 supportedDevices 含 Watch*-Watch*）
  "charts": ["free","paid"],     // 出现过的榜单类型
  "countries": ["us","jp"],      // 出现过的国家
  "bestRank": 3,                 // 跨段最佳排名
  "newToday": false,
  "newWeek": false,
  "recentRelease": true,
  "appear": [                    // 逐段出现明细
    {"c":"us","t":"free","rank":3},
    {"c":"jp","t":"paid","rank":12}
  ]
}
```

`meta` 会回显本次查询条件 + 匹配总数：
```json
"meta": {
  "data_date": "2026-08-28",
  "query_data_date": "latest",
  "query": { "chart":"free","game":"game","countries":["jp"], ... },
  "total_matched": 1, "returned": 1, "offset": 0, "limit": 5
}
```

### 5.7 跨日 diff /api/diff
回答"昨天 Top100 上的 App 今天还在不在？哪些新 App 携 watch 进入？哪些 App 排名大跳水"——agent 做趋势跟踪的核心能力。

> 🔴 **P0-1（11-25）采集面护栏**：采集段数变化 >20% 或 App 总量变化 >50% 时，
> 两天的 set diff 不可比。典型：2026-11-20→11-21 从 17 国扩到 63 国，
> `segments 53→189`（3.57×）、`total_apps 3101→6513`（2.10×）、`raw new_count=3737`，
> 绝大多数是补采伪新增。此时接口返回 **HTTP 409 / `ok:false`**，
> `error.code=NON_COMPARABLE_SNAPSHOTS`，`data.guard` 给出倍率与原因，
> `data.raw_summary` 保留原始数字仅供排查；**调用方不要把 raw_summary 当新机会**。
> 可比日的 `data.guard.comparable=true`，响应结构与原先一致。

```bash
# 默认 from = to 的前一天
curl -H "Authorization: Bearer <KEY>" \
  "http://127.0.0.1:8080/api/diff?to=2026-08-28"

# 显式指定
curl -H "Authorization: Bearer <KEY>" \
  "http://127.0.0.1:8080/api/diff?from=2026-08-27&to=2026-08-28"
```
**返回 data 字段**：
```json
{
  "summary": {
    "from_total": 3160, "to_total": 3129,
    "new_count": 345, "dropped_count": 376,
    "rank_changed_count": 5, "watch_new_count": 1,
    "watch_total_from": 186, "watch_total_to": 180
  },
  "new_apps":       [ {id, name, category, bestRank, releaseDays, isWatch, charts, countries_count}, ... ],
  "dropped_apps":   [ {id, name, category, bestRank_yesterday, releaseDays, isWatch}, ... ],
  "rank_changes":   [ {id, name, rank_yesterday, rank_today, rank_delta, isWatch}, ... ],   // 上升榜排前
  "watch_new":      [ ... watch-enabled new_apps ... ],
  "guard":          { "comparable": true, "from_segments": 189, "to_segments": 189, "reason": null },
  "meta":           { "from": "...", "to": "...", "guard": { ... } }
}
```

**参数**：`from`（默认 to 的前一天）、`to`（默认 latest）、`limit`（1-500，默认 50，控制每个列表长度）

**实战用法**：
- 看每天"是否有大厂新 App 入榜"：检查 `new_apps` top 项
- 看哪些 watch App 进来：`watch_new`（如 8-28 命中 Les Echos）
- 看哪些 App 暴跌：`rank_changes` 末尾按 rank_delta 降序

### 5.8 周度趋势摘要 /api/trends
把 diff + 分类动能 + 涨跌榜打包成一份"周报"，agent 一发请求就能写趋势分析。

```bash
curl -H "Authorization: Bearer <KEY>" "http://127.0.0.1:8080/api/trends"
curl -H "Authorization: Bearer <KEY>" "http://127.0.0.1:8080/api/trends?window=14"   # 14 天窗口
```

**返回 data 字段**：
```json
{
  "window":  {"from":"2026-08-27","to":"2026-08-28","days":7,"dates_used":2,
              "skipped_incomplete_dates":[{"date":"2026-08-25","apps":639}]},
  "summary": {"total_from":3160,"total_to":3129,"new_apps":345,"dropped_apps":376,
              "watch_apps_from":186,"watch_apps_to":180,"watch_delta":-6,
              "penetration_from_pct":5.9,"penetration_to_pct":5.8,"new_watch_apps":11},
  "category_momentum": [ {"category":"Games","new_apps":103,"new_watch_apps":2}, ... ],
  "top_risers":  [ {"id","name","category","rank_yesterday","rank_today","rank_delta","isWatch"}, ... ],
  "top_fallers": [ ... 同结构 ... ],
  "watch_new_apps": [ ... 本周新进榜且支持手表的 App ... ]
}
```

> **残缺日期自动跳过**：采集器某段 SKIP 会让当天只有几百款（正常 3000+）。trends 会自动跳过样本量 < 2000 的日期做基准（见 `window.skipped_incomplete_dates`），避免新进榜数虚高到几千。

参数：`window`（1-365 天，默认 7）

### 5.9 相似 App 推荐 /api/similar
基于**分类 + watch + 国家重合 + 排名接近度**推荐竞品/替代品。

```bash
curl -H "Authorization: Bearer <KEY>" "http://127.0.0.1:8080/api/similar?app_id=686449807&limit=5"
```

**评分规则**：
| 维度 | 权重 |
|------|------|
| 同分类 | +5 |
| 双方都支持 Apple Watch | +3 |
| 重合国家数 | +1/国（封顶 +5） |
| 排名接近度 | +max(0, 5 − \|Δrank\|/20) |

**返回**：
```json
{
  "target":  {"id":"686449807","name":"Telegram Messenger","category":"Social Networking","isWatch":true,"bestRank":1},
  "similar": [ {"id","name","category","isWatch","bestRank","countries_count",
                "releaseDays","score","reasons":["same_category","both_watch"],"url"}, ... ],
  "meta": {"data_date":"2026-08-28","returned":5}
}
```
实测（Telegram）：WhatsApp 17.80 / Fongo 16.85 / Threads 15.00 / Threema 14.95

参数：`app_id`（必填，纯数字）、`limit`（1-100，默认 10）、`data_date`

### 5.10 单个 App 排名轨迹 /api/app/<id>/history
追踪一个 App 在所有可用日期上的排名变化，看涨跌趋势。

```bash
curl -H "Authorization: Bearer <KEY>" "http://127.0.0.1:8080/api/app/686449807/history"
```

**返回**：
```json
{
  "app": {"id":"686449807","name":"Telegram Messenger","category":"Social Networking","isWatch":true},
  "summary": {
    "first_seen":"2026-08-25", "last_seen":"2026-08-28",
    "days_observed":4, "days_in_chart":4,
    "peak_rank":1, "first_rank":21, "current_rank":1,
    "rank_delta":20,          // 正=排名数字变小=上升
    "trend":"up",             // up | down | flat | unknown
    "countries":["br","de","us",...]
  },
  "timeline": [
    {"date":"2026-08-25","in_chart":true,"best_rank":21,
     "charts":{"us_free":21},"countries_count":2},
    ...
  ]
}
```
实测：Telegram 从 #21 → #1（涨 20 位，trend=up），覆盖国家 2 → 16 国。

参数：无（`data_date` 不适用，本端点跨全部日期）

### 5.11 单个 App /api/raw/<app_id>
```bash
curl -H "Authorization: Bearer <KEY>" http://127.0.0.1:8080/api/raw/479516143
# 命中 → data 为该 App 全量对象；未命中 → 404 NOT_FOUND
```

### 5.12 重载缓存 POST /api/reload
每日新数据写入后，调用此端点让接口内存缓存失效并重新聚合（需管理员 Key）：
```bash
curl -X POST -H "Authorization: Bearer <ADMIN_KEY>" http://127.0.0.1:8080/api/reload
# {"ok":true,"data":{"reloaded":true,"available_dates":[...]},"meta":null,"error":null}
```

---

## 6. 其他智能体调用示例（Python）

```python
import urllib.request, json

BASE = "http://<host>:8080"
KEY  = "YOUR_KEY"

def fetch(path):
    req = urllib.request.Request(BASE + path)
    req.add_header("Authorization", "Bearer " + KEY)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))

# 找出「日本免费榜近 7 天新上的非游戏 App」
res = fetch("/api/raw?countries=jp&chart=free&game=nongame&new_week=1&limit=50")
for app in res["data"]:
    print(app["name"], app["category"], "rank", app["bestRank"])

# 看大盘 watch 渗透率（一键判断竞争度）
meta = fetch("/api/meta")["data"]
print(f"watch 渗透率: {meta['watch']['penetration_pct']}% ({meta['watch']['total']} 款)")

# 找机会窗口分类：watch 渗透率 <10% + 至少 20 款 App
cats = fetch("/api/categories")["data"]
opps = [c for c in cats if c["watch_pct"] < 10 and c["total"] >= 20]
for c in opps[:10]:
    print(f"  {c['category']}: {c['watch_pct']}% watch ({c['watch_total']}/{c['total']})")

# 一键拿 watch + 上架 90 天内 + 跨段活跃的机会候选
cands = fetch("/api/blue-ocean?watch=1&max_release_days=90&limit=20")["data"]
for a in cands:
    print(f"  #{a['bestRank']} | {a['name']} | {a['category']} | days={a['releaseDays']}")

# 国家维度找 watch 空白窗口
countries = fetch("/api/countries")["data"]
gaps = [c for c in countries if c["watch_pct"] < 5 and c["total"] >= 300]
print(f"watch 空白大国: {[(c['country'], f\"{c['watch_pct']}%\") for c in gaps]}")

# 每日趋势跟踪（默认 from = to 的前一天）
diff = fetch("/api/diff?to=2026-08-28")["data"]
print(f"今日新增 {diff['summary']['new_count']} / 掉榜 {diff['summary']['dropped_count']} / watch 新增 {diff['summary']['watch_new_count']}")
for a in diff["new_apps"][:5]:
    print(f"  新增 #{a['bestRank']} | {a['name']} | watch={a['isWatch']}")

# 周度趋势一发拿到（agent 写周报用）
tr = fetch("/api/trends")["data"]
print(f"新进榜 {tr['summary']['new_apps']} / 掉榜 {tr['summary']['dropped_apps']} / watch 净变化 {tr['summary']['watch_delta']}")
print(f"涨最猛: {[x['name'] for x in tr['top_risers'][:3]]}")

# 找竞品：某 App 的相似品
sim = fetch("/api/similar?app_id=686449807&limit=8")["data"]
print(f"{sim['target']['name']} 的竞品: {[(s['name'], s['score']) for s in sim['similar'][:5]]}")

# 追踪某 App 的排名轨迹
hist = fetch("/api/app/686449807/history")["data"]
print(f"{hist['app']['name']}: {hist['summary']['first_rank']} → {hist['summary']['current_rank']} ({hist['summary']['trend']})")

# 读取某 App 全量信息
app = fetch("/api/raw/479516143")["data"]
print(app["name"], app["releaseDate"], app["countries"])
```

---

## 7. 部署提示（生产环境）

1. 用 `systemd` 或 `nohup` 常驻：`nohup python3 api_server.py --host 0.0.0.0 --port 8080 > api.log 2>&1 &`
2. 通过环境变量注入 Key，不要把 Key 写进命令行（会暴露给 `ps`）。
3. 在云服务器安全组 / 防火墙放行对应端口。
4. 建议前置 Nginx 反代并启用 HTTPS（Key 走 header 更安全）。
5. 数据每日由 `run_pipeline.py`（cron 09:00）刷新；如需接口立即反映新数据，调一次 `POST /api/reload`。

### 接入地址

部署在 `https://opening.yan.pub` 的接入地址：

**⚡ 推荐：直连 IP（绕过 CF Bot 防护，无 403）**
```bash
curl -H "Authorization: Bearer <KEY>" "http://154.8.237.35/api/meta"
```
IP 直连不受 CF Bot Fight Mode 阻拦（CF 只挡到域名的请求），适合 agent 自动化调用。
仅支持 HTTP（非 HTTPS），但 Key 走 header 已足够安全；其他路径（`/` 等）返回 403 拒绝访问。

**🌐 域名（HTTPS，需带浏览器 UA 或过 CF 挑战）**
```bash
curl -H "Authorization: Bearer <KEY>" "https://opening.yan.pub/api/meta"
```
浏览器可直接打开 `https://opening.yan.pub/api/health` 查看；curl 默认会被 CF Managed Challenge 拦（`403 cf-mitigated: challenge`），与所有 yan.pub 子域相同基线行为。

**🏠 本机（仅 localhost）**
```bash
python3 api_server.py --host 127.0.0.1 --port 8080 --key <KEY>
curl -H "Authorization: Bearer <KEY>" "http://127.0.0.1:8080/api/meta"
```

---

## 6. MCP 跨日聚合工具（P1-1）

`mcp_server.py` 现在共 14 个工具。原先 9 个都是单日/静态查询，新增 5 个变化类工具：

| 工具 | 数据源 | 回答什么 |
|---|---|---|
| `get_chart_diff` | `GET /api/diff` | 两天间新进榜 / 掉榜 / 排名跃升 |
| `get_trends` | `GET /api/trends` | 周度趋势、品类动能、涨跌榜 |
| `get_app_history` | `GET /api/app/<id>/history` | 单 App 逐日轨迹 + 爬升/覆盖/断档摘要 |
| `get_emerging_opportunities` | `/emergence_report.json` | 最近 10 天真涌现机会（逐日差分口径） |
| `get_metric_glossary` | `opportunity_contract.py` | 全站指标口径唯一字典 |

> 🔴 `get_chart_diff` 对 `409 NON_COMPARABLE_SNAPSHOTS` **不裸抛异常**：
> 返回 `usable=false` + `guard`（倍率/原因/hint）+ `rawSummary`，且**不返回 newApps**，
> 避免 Agent 把采集扩容的补采伪新增当新机会。可比日返回 `usable=true`。
>
> 🔴 `get_app_history` 的 `timeline.best_rank` 是**未加权**名次；
> 新涌现页的 `wLive` / `wBest` 是分榜型加权等效名次，两者不可直接比较。

### 6.1 `get_app_history` 慢端点与窗口口径（P1-1 线上验收修复）

> 🔴 **状态更新（#86 后）**：下表是 P1-1 当时**尚无索引**的实测。落盘索引上线后
> `days=0` 全历史实测 **0.027s**（原 71.7s），见 6.2。窗口下推与按调用放宽超时
> 仍保留，作为**索引缺失 / 尾部新日期回源补扫**时的兜底，不是主路径。

`/api/app/<id>/history` 缺省要逐日扫描**全部**采集日，服务器回环实测 **71.7s**，
超过 MCP 默认 60s 超时（真调用报 `TimeoutError`）。两条修复**都不增加常驻内存**：

| 手段 | 位置 | 实测 |
|---|---|---|
| `?days=N` 窗口下推到 API，只扫最近 N 个采集日 | `api_server.py::_get_app_history` | `days=14` → **15.4s**（冷）/ `days=1` → 0.013s（缓存） |
| 慢端点**按调用**放宽到 `SLOW_TIMEOUT=180s` + 结果 300s TTL 缓存 | `mcp_server.py` | `days=0` 全历史 71.7s 可正常返回 |

- 全局 `HTTP_TIMEOUT=60` **不变**，普通工具不受影响；`mcp.json` 的 server `timeout`
  已同步调到 180000ms（改后需重启 WorkBuddy 才生效）。
- 响应 `meta.window` 带 `days / from / to / available_days`；`days=0` 或缺省时
  `meta.window=null`，`summary.days_observed` 始终是实际扫描天数。
- MCP 返回里 `window.derivedScope="window-only"`：**`derived.shape` 只按本次
  `days` 窗口计算**，窗口含未上榜空白日会改变结论；它与
  `emergence_report.json` 的 `trajectoryShape`（固定 10 天涌现窗口、只数在榜段）
  **不是同一口径、不可直接比较**。该分歧已登记进
  `opportunity_contract.DERIVED_SHAPE_CAVEAT`，会随 `get_metric_glossary` 下发。

### 6.2 #86 根治：落盘按 App 分桶的轻量轨迹索引

P1-1 的 `days` 窗口只是**缓解**（少扫几天），`days=0` 仍需 71.7s。#86 把
「逐日重扫 90 天 × 189 段 + 72MB lookup」的结果一次性落盘：

| 项 | 做法 |
|---|---|
| 产物 | `data/history_index/bucket_NNN.jsonl`（`app_id % 256` 分桶，每天一行）+ `meta.json` |
| 单条记录 | 只有 `_build_app_history` 真正读的六字段 `name/category/isWatch/bestRank/appear/countries` |
| 等价性 | 构建时直接复用 `api_server.load_data(d, False)` 的 apps；**组装逻辑一行未改**；`_build_app_history_slow()` 强制走原快照路径做逐字段比对 |
| 铁律 | 不缓存全量 apps / 全量快照；API 只读**一个桶**，索引未覆盖的尾部日期自动回源补扫 |
| 更新 | `run_pipeline.py` STEPS 末尾 `build_history_index.py --daily`（共用主管线 flock，零空窗、无新 cron） |
| 首次建库 | `ionice -c 3 nice -n 15 python3 build_history_index.py --backfill`，串行、每天间 throttle、自带 mem_guard |
| 验证 | `python3 build_history_index.py --verify <app_id>` / `--status` |

🔴 分桶常量与规则的唯一出处是 `api_server.HISTORY_INDEX_*`；构建器只转引。
🔴 `appear` 必须保持 `_normalize` 后的 **dict 结构**，组装里是 `ap.get("c")`；
存成 `[c,t,rank]` 三元组会直接 `AttributeError`。

## 7. 机会口径契约（P1-2）

`opportunity_contract.py` 是全站口径的**唯一出处**（只声明，不改打分算法）：
四粒度「新」、四类「天」、`nCc`/`liveNcc`/`wBest` 等覆盖指标、三页不同窗口、
`CHART_WEIGHT` 转引 `market_tiers`、大市场 T0+T1 十国、采集扩容日、生产门槛常量。

生成器写盘前会调用断言，数字对不上抛 `ContractViolation` 并中止生成：
- `emit_emergence.py` → `assert_emergence_report()`（漏斗算术、分组求和、信号分型、覆盖口径、权重）
- `true_opportunity.py` → `assert_true_opportunity()`（门槛常量、漏斗末段、分组、权重）
- `score_emergence.py` → `assert_funnel()`

对**已部署**产物做复核（不重跑生成器）：
```bash
python3 check_opportunity_contract.py --dir /www/wwwroot/opening
```
服务器 cron 每日 10:30 自动跑一次审计，结果写 `cron.log`。
