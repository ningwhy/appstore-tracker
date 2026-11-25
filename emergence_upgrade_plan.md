# 新涌现质量升级 + 蓝海发现：团队开发指导

> 生成：2026-11-26（基于 2026-11-25 线上数据全链路 MCP 实测裁定）
> 状态：方案定稿，待团队实施
> 前置裁定：系统「能力层已达」（漏斗完整、扩散发现真实、提前约 20 天入池、随机富集 3.42×），「质量层未达」（新品仅 12/244、头名是扩容伪信号、环比口径把回榜算扩散）

---

## 0. 结论先行

| 项 | 现状 | 目标 | 核心改动 |
|---|---|---|---|
| 伪扩散 | 环比求和把回榜算扩散（Blitzer 3 国中 2 国是回榜） | 净新增口径 | R1 改 verify_diffusion |
| 候选泄漏 | kinds 清空仍留池（Blitzer chartDays=93 泄漏入池） | 空 kinds 即剔除 | R2 改 scan_new_emergence |
| 新品被淹没 | 新品 12/244（4.9%），老品霸榜 | 分栏双榜，各自排序 | R3 改 score_emergence + emit_emergence |
| 付费降权盲区 | paid+grossing 双榜老品（Blitzer）无 penalty | 扩大降权覆盖 | R4 修 penalty 判定 |
| 蓝海无专题固化 | 胶片相机 4 家独立验证但无算法沉淀 | 新增「付费轻工具」蓝海带判据 | R5 新专题 + 集群检测 |
| 真机会漏召 | low_live_ncc=1718 被门槛杀 | 观察名单层（不进主榜） | R6 分层召回 |

**蓝海发现（基于 2026-11-25 数据）**：付费榜「轻量专业工具」带——上架 ≤120 天的非游戏付费 App 有 **7 个候选、7 家独立开发者**（TypeDraw $4.99/36 天/29 国扩散/8 大市场、ROLLIE'S $3/16 国、Pocket Mac Lab $5.99/14 国、play_music_theory $1.99/14 国、DuoFridge $1.99/5 国、FoldTick $0.99/5 国、GigClick $0.99/4 国）。叠加胶片相机集群 4 家独立验证（专题系统已裁决「观点被加强」）+ EE35 老品 3296 天仍在 4 国付费榜 = **供给端持续有人进入、需求端长青、不依赖买量、一人公司可复制**。这是当前算法压制的最强真信号（R1-R4 修复后会上浮到榜首）。

---

## 1. 根因清单（按优先级）

### R1 环比求和把「回榜」算成「扩散」🔴 最高优先级

**文件**：`verify_diffusion.py`
**代码位置**：`new_cc_events` 循环内 `added = sorted(cur - prev)` + `post_added = sum(e["n"] for e in post_events)`

**机制**：
```
逐日环比：added = 今日集合 - 昨日集合
掉榜又回榜的国家：eg 11-19 掉、11-24 回 → 11-24 被记为「新增」
postExpansionAddedCcs = 环比新增逐日求和（不去重、不扣回榜）
→ 3 天抖动 = 3 国「扩散」≥ 3 → isRealDiffusion = True
```

**铁证（Blitzer.de PRO 498732510，线上 emergence_verified.json）**：
```
postExpansionEvents:
  2026-11-23 added: ['gb']   ← gb 11-16 起就在榜，11-21 后消失，11-23 回榜
  2026-11-24 added: ['eg']   ← eg 11-16~11-18 在榜，掉 5 天后回榜
  2026-11-25 added: ['ar']   ← 唯一真新增
postExpansionAddedCcs = 3 ≥ 3 → isRealDiffusion = True
daily ccs: 11-16 [de,eg,gb,tr] → 11-25 [ar,de,eg,es,fr,it,ma,pl,tr,ua]
真实净新增（相对 11-20 基线 3 国）= 7 国全是扩容日补采，扩容后净新增仅 ar 1 国
```

**修法**：`post_added` 改为**净新增口径**——`post_added_ccs` 去重后过滤「曾在基线日或扩容前任何一天在榜过的国家」：
```python
# 现状（错误）：
post_events = [e for e in new_cc_events if e["date"] > EXPANSION_LAST]
post_added = sum(e["n"] for e in post_events)   # 环比求和，回榜计入

# 修法（正确）：
pre_seen = set().union(*[set(daily[d]["ccs"]) for d in window
                          if d not in COLLECTION_EXPANSION_DAYS
                          and d <= EXPANSION_LAST])
post_added_ccs = sorted(
    (set(today["ccs"]) - pre_seen) - set(daily[EXPANSION_LAST]["ccs"]))
post_added = len(post_added_ccs)   # 净新增：扩容前从未在榜 + 扩容日补采不算
```
- `postExpansionAddedList` 同步改为净新增列表；
- 保留 `postExpansionEvents` 原环比明细（诊断用），字段改名 `postExpansionDailyEvents` 防止下游误用旧口径；
- 🔴 下游消费方：`score_emergence.speed_score(v.get("postExpansionAddedCcs"))` 与回测脚本 `backtest_emergence_recall.py` 的 `post_expansion_added()` 必须同步换口径（回测脚本 158 行注释里已写「生产 postExpansionAddedCcs 口径」——两边必须继续一致，回测重跑验证）。

**验收断言（写进 test_emergence_productization.py）**：
1. 构造合成数据：App 在 d1 覆盖 {a,b}，d2 {a}（b 掉），d3 {a,b}（b 回）→ `postExpansionAddedCcs == 0`；
2. d1 {a,b}，d2 {a,b,c}，d3 {a,b,c,d} → 净新增 = {c,d} = 2；
3. 用线上 Blitzer 轨迹回放（daily ccs 序列硬编码进测试）→ `isRealDiffusion == False`；
4. Tidy Room! 轨迹回放 → 仍 `isRealDiffusion == True`（防误杀）。

### R2 扫描层「kinds 清空仍留池」泄漏

**文件**：`scan_new_emergence.py`
**代码位置**：`if "market" in kinds and ev["chartDays"] > MARKET_FRESH_MAX: kinds.discard("market")` 之后无条件 `rows.append(ev)`

**机制**：market 粒度被判定不可信（chartDays=93 的老品回榜触发 marketFirstToday），标签被丢弃，**但 App 本体留在候选池**——只要 liveNcc≥3 且 seen_days≥3 就 `pass=True` 进 passed，绕过了新鲜度闸门的全部意图。Blitzer 正是走这条路入池的（它的 chartFirst=2026-08-25 在窗口外，first 粒度不命中；仅靠 market 事件被拉进来）。

**修法**：discard 之后检查：
```python
if "market" in kinds and ev["chartDays"] > MARKET_FRESH_MAX:
    kinds.discard("market")
if not kinds:                 # 🔴 空 kinds = 没有任何可信的首登口径
    continue                  # 直接跳过，不 append、不进 rows
ev["kinds"] = sorted(kinds)
```
**验收**：合成数据——chartDays=93、仅 market 事件的 App 不出现在 `candidates` / `passed`；chartDays=3、market 事件的 App 保留且 `freshMarket=True`。

> **实施记录（2026-11-26 线上重跑发现）——R2 与 R5 结构性冲突，已修**
>
> `if not kinds: continue` 上线后主池 **244 → 17**（−93%），蓝海带入带 **7 → 0**，7 个 DoD 目标全部消失。
> **根因**：R2 的「`chartDays > 10` 一刀切」用「chartDays 小」代理「不是补采」，误杀了「上架后一直在榜的新品」——它们的 chartDays 随上架天数自然增长。这类 App 全是付费独占（first 粒度拿不到），全靠 market 粒度被采集，于是 market 被 discard → kinds 清空 → 整行剔除。**R2 在它们到达 R5 之前就把 R5 的整个定义域删光了。**
> **数据证据**（旧主池 220 个被剔对象）：TypeDraw `chartDays=35/releaseDays=36`（ratio 0.97）、Pocket Mac Lab `22/24`（0.92）、DuoFridge `15/17`（0.88）——`chartDays ≈ releaseDays` 意味着上架以来基本一直在榜，首登是真实扩散。而被剔群体的 175/220 是 `>365 天` 老品，`ratio<0.5`。
> **修法**：判据抽成 `scan.market_kind_trusted()`，加第二条可信路径——`chartDays ≥ MARKET_FRESH_RATIO(0.5) × releaseDays` 且 `releaseDays ≤ 365`（安全阀）。**ratio 判据对老品有天然免疫力**：老品 chartDays 被采集历史长度封顶，`>365 天且 ratio≥0.5` 的样本 = 0。
> **真实数据回放**（修正后的探针）：复活 18 / 仍剔 202（其中 175 个 >365 天老品）/ **DoD 目标 7/7 全中** / 老品泄漏 0 / 线上 17 个存活者判定改变 0。
> **教训（比 bug 本身重要）**：① R5 的 99 条断言全绿，是因为它回放的是 **R2 之前**的旧主池——测试验证了「给定含 7 个 App 的主池，R5 能筛出 7 个」，没验证「R2 之后主池里还有没有它们」。② 原 R2 测试**手写复刻了实现**而非调用它，且只喂了负样本（`releaseDays` 还硬编码成 40），所以实现对错测试都对。③ 修复后的回放探针第一版也假阴（读旧报告已 discard 的 `kinds=[]` 判 market 命中，判据函数从未被调用）——**探针本身也要被验证**。
> **残余**：仍有 3 个 `releaseDays≤120` 被剔（Sort Streak r=0.41、FamiGuru 0.18、Miloc 0.45）。按判据它们就是「上架后不到一半时间在榜」，**不为此调阈值**——0.5 是数据天然分界。

### R3 新品首发与老品出海分栏（结构性）

**现状**：244 个候选里 `A_新品首发` 12 个、`B_老品出海` 232 个，混在一个分数榜排序——老品在 rank/reach 维度天然占优（积累 91 天 vs 新品 4 天），新品 bonus +10 不足以对抗。业务口径的「进入机会」若指新品，这个池子 95% 是噪声。

**设计**（改 `emit_emergence.py` 渲染 + `score_emergence.py` 不动打分公式）：
1. `emergence.html` 顶部两个 tab：「🆕 新品首发（≤30 天）」/「🚢 老品出海」；默认 tab = 新品；
2. 每栏各自按现有 score 降序；老品栏头部加提示文案「这些是已验证产品的市场扩张信号，适合对标学习，不是新进入窗口」；
3. `get_emerging_opportunities`（MCP）增加 `signal` 参数已支持 `new|old|all`（现状即支持，前端对齐即可）；
4. 🔴 打分公式不改（回测已定案权重不动），只改展示分组——这是展示层改造不是算法层改造，避免重跑回测。

**验收**：CDP 探针——新品 tab 首位是 TypeDraw 或 Pocket Mac Lab（R1/R2 修复后 Blitzer/Deengo 出局），不是 Blitzer；两个 tab 的 App 数之和 = total。

### R4 付费降权盲区：paid+grossing 双榜老品

**现状**：`penalty = -8 if charts == {"paid"} else 0`——只罚 paid 独占。Blitzer（paid+grossing）无 penalty；且它的 wBest=1.18（de_paid #1 折算）吃满 rank 分 25。

**修法**（`score_emergence.py`）：
```python
paid_only = charts == {"paid"}
paid_heavy = (not paid_only) and "paid" in charts and "free" not in charts
# 付费主导（paid 无 free 兜底）：中惩罚，力度回测定
penalty = -8 if paid_only else (-4 if paid_heavy else 0)
```
🔴 `-4` 的取值**不能拍脑袋**：先用历史快照回测 paid+grossing 双榜来源候选的 D+14 覆盖跌幅，与纯 free / 纯 paid 对照，按实测差距定档（0/-4/-8）。回测通过才上线。
**验收**：Blitzer 回放 score 下降（73 → 约 69，排序位次下移）；TypeDraw（paid 独占）排序不变。

> **实施记录（2026-11-26）：R4 的 -4 档被回测否决，不上线。**
> 回测脚本 `backtest_paid_penalty.py`（不是文档原写的 `backtest_chart_weight.py`——那是给 true_opportunity 的榜型权重定档的，与 emergence 的 penalty 不是一回事）。服务器 20 测试日 / 4043 候选 / D+14 真机会率：
>
> | 组 | n | 真机会率 | lift | 可信 |
> |---|---|---|---|---|
> | free | 1798 | 23.8% | 1.01 | ✓ |
> | paid_only | 1874 | 23.4% | **0.99** | ✓ |
> | paid_grossing | 7 | 0.0% | 0.00 | ✗ n<30 |
>
> ① `paid_only` 的 lift=0.99 与 free 无统计差异——**-8 本身在榜型维度上就没有数据依据**；Blitzer 的问题是名次维度（付费榜小池塘 #1 折算后仍 1.18 吃满 25 分），不是榜型维度。② paid_grossing 在 4043 里只有 7 个，为一个个例建一档惩罚是过拟合。③ Blitzer 已被 R1（净新增只剩 ar 1 国）+ R2 挡在池外，R4 要修的症状已不存在。
> 处置：-8 保留（已上线、改它要重跑 recall 全套），-4 不上线，`paid_penalty()` 注释保留否决留痕。`backtest_paid_penalty.py` / `test_backtest_paid_penalty.py`（12 断言）入库。

### R5 蓝海专题固化：「付费榜轻量专业工具」

**现状**：专题系统（topic_signals/topic_tracker）基于「同主题 ≥3 独立开发者」触发，当前只有 camera/film/watch 3 个候选主题。付费轻工具带已被数据验证但**没有主题判据**——它不是功能主题聚类，是「价格带 × 榜型 × 品类」的结构性机会。

**设计**（新模块 `blueocean_band.py`，输出 `blueocean_band.json` + 首页区块）：
1. **判据**（全部从现有数据取，无新采集）：
   - 榜型：paid 在 charts 中（不要求独占）；
   - 价格带：$0.99 ≤ price ≤ $9.99（排除 $0 免费转内购和 $19.99+ 重专业工具）；
   - 品类白名单：Photo & Video / Music / Utilities / Productivity / Navigation / Health & Fitness（当前 paid 扩散主带）；
   - 规模：liveNcc ≥ 3（进过生产门槛）；
   - 独立性：开发者不在 `EXACT_PUBLISHERS / BIG_PUBLISHERS`（复用 true_opportunity 分类器）。
2. **集群信号**：该带内 ≥3 家独立开发者 + 各自 spreadNcc ≥ 5 → 触发「蓝海带告警」，按品类细分带（如「付费相机工具带 4 家」「付费乐手工具带 3 家」）；
3. **专题页**：`blueocean_paid_tools.html`，每张卡带「独立开发者验证 N 家 / 价格带 / 扩散中位数 / 大市场命中」；
4. **可证伪断言**（接入 topic_tracker 四态裁决）：「付费轻工具带的新进入者在 14 天内 liveNcc 中位数 ≥ 5」——若跌破即「需修正」。
5. cron：并入 `run_pipeline.py` 的 generate 阶段，排在 emergence 之后 build_index 之前。

**验收**：用 2026-11-25 数据回放，蓝海带应命中 ≥7 家独立开发者（TypeDraw/ROLLIE'S/Pocket Mac Lab/play_music_theory/DuoFridge/FoldTick/GigClick 全中）；Blitzer 不命中（price=$0.49 在带外 + 大厂媒体公司）。

> **实施记录（2026-11-26）：已落地，11-25 回放入带恰为 7 App / 7 家独立开发者，与验收清单逐一对上。三处对文档的修订，均由真实数据裁定：**
> ① **判据补「上架 ≤120 天」**。文档 §4.1 数据底稿标题带着这个条件，但 R5 判据清单漏抄。不加会把 Slow Shutter Cam（6118 天）/ Streaks（4195 天）收进带 → 入带 29 而非 7。老品是「需求长青」证据，不是「带的进入者」。
> ② **白名单加 `Lifestyle`**。文档验收要求 DuoFridge 必中，而它品类正是 Lifestyle——判据与验收自相矛盾，以验收为准；Apple 官方定义 Lifestyle（home improvement / hobbies）与 Utilities 同属单任务轻工具。另：Blitzer 不入带的原因是价格 $0.49 在带外，**不是**「大厂媒体公司」——`classify_exclude("Blitzer.de PRO","Eifrig Media")` 返回 None，这句原文有误。
> ③ **接入点不是 `run_pipeline.py`（09:00）而是 `run_emergence_pipeline.py` emit 之后（10:15）**。09:00 时 `emergence_report.json` 还是昨天的，接在那里会读到错一天的主池。审计并入 10:30 已有的 `check_opportunity_contract.py`，不新开 cron。
> **集群用宽口径池**（不卡上架天数）：「这个品类有没有多人独立验证」与「谁刚进来」是两个问题；11-25 实测 4 条告警带（Utilities 6 家 / Photo & Video 5 家 / Productivity 5 家 / Music 5 家），每条由「新进入者 + 老品验证者」构成，胶片相机带由集群检测独立复现（IIWII 322 天 / NightCap 4731 天）。
> **可证伪断言实测**：「新进入者 14 天 liveNcc 中位数 ≥5」→ 4 个成熟样本 `[2,3,4,4]`，中位数 **3.5**，z=0.7 → **held（下沿，离 refine 仅 0.03）**。这是真实信号强度：付费轻工具新品的扩散就是慢，与 R6「真机会漏召」互证。不为好看调阈值。断言裁决复用 `topic_tracker.judge()`（同函数同阈值），成熟样本 <3 标 `lowSample`，MCP 不得当结论透传。

> **⚠️ 线上重跑修正（2026-11-26 当晚）——上面这段「7 入带 / 4 集群 / held 3.5」是在 R2 生效前的旧主池上算的，前提已不成立**
>
> R2 的 `if not kinds: continue` 上线后主池 244 → 17，R5 入带 7 → 0（详见 R2 实施记录）。修复 R2 后主池 29，但入带只有 **4**：DuoFridge / FoldTick / GigClick（liveNcc 3–4）在 verify 真扩散 / score 轨迹闸门被筛掉——scan 层已放行（回放确认），属下游对小体量的正当过滤，**不为凑数放宽闸门**。
> **集群归零**：集群检测的原料是「同品类成熟老品」（Slow Shutter Cam 6118 天等），它们全是付费独占、全靠 market 粒度被采集，R2 生效后在 scan 即被正确挡掉，宽口径池只剩 5 个新品。**这是 R2 生效后的真实状态，不是故障**；检测逻辑保留，主池出现 ≥3 家同品类时自然触发。
> **断言如实为 `refine` + `lowSample=true`**（成熟样本仅 1 个，值 2.0）。
> **测试夹具同步固化**：R5 的真实数据回放改为读 `fixtures/blueocean_2026-11-25_prer2.json`（R2 之前的主池切片，30 行）。上一版读磁盘上活的 `emergence_report.json`——那是随重跑变化的产物，于是「本地过（旧文件 244）/ 服务器不过（新文件 29）」，且 dataDate 一变整组静默跳过。**分工**：夹具回放只验证「给定含目标 App 的 byLine，R5 能正确筛出」（R5 判据）；「上游 R2 之后还能产出它们」由 R2c.10 单独锁。

### R6 观察名单层（分层召回，不动主榜门槛）

**现状**：回测漏召 1718 个 `low_live_ncc`（D+14 是真机会但当日覆盖 <3 国）。门槛本身是防抖设计，不能降——但可以把「2 国在榜 + 其中 1 国是大市场 Top20」的边缘样本放进**观察名单**，不下沉进主榜、不打分排序，只按「大市场命中 + 名次」排列供人工扫描。

**设计**：`emergence_report.json` 新增 `watchlist` 数组（≤30 条）；emergence.html 底部折叠区块「低覆盖观察名单（未过扩散门槛，不代表进入机会）」；MCP `get_emerging_opportunities` 增加 `signal=watchlist`。
🔴 边界：观察名单**不进打分、不进漏斗、不进 byLine**——`assert_emergence_report` 的 total/scored 不变式不许被它破坏（单独数组，断言单独写：`len(watchlist) <= 30` 且每个元素 `liveNcc < MIN_LIVE_NCC`）。

> **实施记录（2026-11-26 线上重跑）——修了一个逻辑矛盾；并查清「观察名单 vs 1718 漏召」的真实关系**
>
> **① watchlist 曾恒为 0（已修）**：观察候选的筛选借用了 scan 的 `pass` 开关（`pass ∧ liveNcc<3 ∧ bigHits`）。但 `pass = pass_breadth ∨ pass_big`，liveNcc<3 时 pass_breadth 必为 False，只能走 pass_big——而它要求 `bigRank≤10 ∧ chartDays≥7`。四重叠加后，线上 76 个「live<3 ∧ 命中大市场」样本**全部**落选（66 个 bigRank>10、10 个 chartDays<7）。观察层是人工复核入口、不是主池的影子 → 抽成 `verify_diffusion.is_watch_candidate()`，用自己的判据：liveNcc<3 ∧ 命中大市场 ∧ `bigRank ≤ WATCH_BIG_RANK_MAX(20)` ∧ `chartDays ≥ WATCH_MIN_SEEN_DAYS(3)`（计划文档原意就是 Top20）。修复后线上观察候选 0 → 1。
> **② 但 R6 与 `low_live_ncc` 漏召几乎不相交（探针实测，非推测）**：对回测同口径复现的 1718 条 `low_live_ncc` 漏召（去重 566 个 App）逐层套 R6 条件——
>
> | 条件层 | 剩余 | 占比 |
> |---|---|---|
> | low_live_ncc 全部 | 566 | 100% |
> | ∧ 命中大市场（R6 硬条件） | 126 | 22.3% |
> | ∧ bestRank ≤ 20（**上界**，chartDays 未建模） | **15** | **2.7%** |
>
> R6 即便按最宽松算，最多覆盖 `low_live_ncc` 的 **2.7%**、全部漏召的 **0.5%**。在榜国数分布：396 个仅 1 国、170 个 2 国——70% 是只在单一国家上榜的本地尾部 App，本就不是机会。
> **③ 那上界命中的 15 个是谁**：抖音、微信、支付宝、MONOPOLY GO!、Blitzer、Muse from Meta、同花顺、动物森友会……**清一色大厂**。「只在 1–2 国在榜却排进大市场 Top20」的，只可能是只在本土市场上榜的巨头，不是「刚出海的独立开发者宝藏」。→ R6 加 `bigRank≤20` 这道门**恰好挡住了它们**，只放进真正的边缘小产品，判据设计是对的，**不放宽**。
> **④ 对 DoD 第 4 条的最终结论**：「low_live_ncc 因观察名单分流而显著下降」**在数据上不可能成立**，两个集合近乎不相交。此前修订给的理由（「R6 是独立数组不进主池」）只是表层，真实原因更根本。`low_live_ncc` 的 1718 若要真正召回，是另一个问题（门槛设计本身），不在 R6 范围内，列为待明确事项。
> **⑤ 测试侧的同一个盲区**：R6.1–R6.6 测的是**消费者** `emit.build_watchlist`——把现成的行喂给它当然对，但线上从来没有行能到达它。与 R2⊗R5 同构：**测了下游消费者，没测上游生产者能否产出原料**。补 R6b.1–13 直接测 `is_watch_candidate`（含线上真实样本 `live=2/bigRank=14/chartDays=3/pass=False`）+ 生产者→消费者对接。

---

## 2. 实施顺序与依赖

```
R1 伪扩散修复 ──┐
R2 泄漏修复 ────┤（两处独立可并行，都是「谁进池」问题）
                ├→ R3 分栏（依赖 R1/R2 先清干净池子，否则新品 tab 首位还是伪信号）
R4 降权盲区 ────┘（依赖服务器回测定档，可与 R3 并行）

R5 蓝海带模块 ──→ 独立，随时可开工（只读现有 JSON，不依赖 R1-R4）
R6 观察名单 ────→ 独立，最后做（防止把 R1 修掉的回榜样本又捞回来：观察名单也必须用净新增口径）
```

**顺序**：R1 + R2（第一批，当日上线重跑）→ R3 + R4（第二批）→ R5（第三批）→ R6（第四批）。

每批的统一验收流程（不许跳）：
1. 本地单测全绿（新增断言 + 19 套存量回归）；
2. `run_emergence_pipeline.py` 服务器重跑（serial，前一步 `ps` 确认退出）；
3. 线上 `emergence_pipeline.json` ok=true + 漏斗各段与预期对账；
4. CDP 探针（emergence 页 + 新区块）；
5. 🔴 回测一致性：`backtest_emergence_recall.py` 与生产口径同步改动后重跑，recall/lift 数字只许因口径修正而**更真实**（R1 净新增会让回测的 spread 判定同步变严——这是预期行为，不是回归）。

---

## 3. 团队分工建议（按 1 人公司 + agent 协作模式）

| 角色 | 任务 | 交付 |
|---|---|---|
| 算法工程 | R1/R2/R4（含回测定档） | verify_diffusion.py / scan_new_emergence.py / score_emergence.py 改动 + 单测 |
| 前端工程 | R3 分栏 + R6 折叠区 + ASSET_VER bump（五处同步） | emit_emergence.py + app_hover.js 版本号 |
| 数据/专题 | R5 蓝海带模块 + 可证伪断言接入 topic_tracker | blueocean_band.py + 专题页 + cron 接线 |
| QA | 全批 CDP 探针 + 回测对账 | probe_*.js + 验收记录 |

---

## 4. 蓝海侦察数据底稿（2026-11-25，全部可复核）

### 4.1 付费榜 + 上架 ≤120 天 + 非游戏（7 家独立开发者）

| App | 价格 | 上架天数 | 扩散国 | 当日在榜 | 大市场命中 | 品类 |
|---|---|---|---|---|---|---|
| TypeDraw | $4.99 | 36 | 29 | 21 | 8 | Productivity |
| ROLLIE'S: 35mm Film Camera | $3.00 | 76 | 16 | 16 | 8 | Photo & Video |
| Pocket Mac Lab | $5.99 | 24 | 14 | 12 | 2 | Productivity |
| play_music_theory | $1.99 | 98 | 14 | 7 | 4 | Music |
| DuoFridge | $1.99 | 17 | 5 | 4 | 3 | Lifestyle |
| FoldTick: Duo Fold Counter | $0.99 | 20 | 5 | 4 | 0 | Utilities |
| GigClick: Metronome, Setlist | $0.99 | 29 | 4 | 3 | 0 | Music |

### 4.2 胶片相机集群（专题系统已独立验证）

IIWII（$1.99/322 天/12 国）、YoungPhoto（$1.99/152 天/18 国）、MUNELA（20 天）、ROLLIE'S（$3/76 天/16 国）——4 家独立开发者；EE35（$1.99/**3296 天**/4 国）证明需求长青。专题裁决 `film_camera_niche = strengthened`（theme_dev_count 12 vs 阈值 4）。

### 4.3 需要排除的「伪蓝海」

- **短剧/内容流**（TopShort/FreeDrama/ReelyGo/Yacine TV/Vids AI，free+grossing 扩散）：需要资本+内容库+买量，**不是一人公司切口**——按项目三榜壁垒框架，free+grossing 只确认「方向有钱有量」；
- **Blitzer/Deengo 类扩容/回榜伪信号**：R1/R2 修复后自动出局；
- **11-21 扩容日首批补采**（1486 个伪首现）：已剔除，勿回捞。

### 4.4 关键口径备忘（实施时禁止互转）

- `postExpansionAddedCcs` 修复后 = 净新增；`postExpansionDailyEvents` = 诊断用环比明细，两者不混用；
- `liveNcc`（当日在榜）永远不与 `spreadNcc`（窗口新增）互换；
- 回测 recall 是**上界**（规模筛未建模）；lift 3.42× 是富集倍数不是准确率；
- `signal` 参数取值 `all|new|old`（MCP 层已定型，前端对齐）。

---

## 5. 完成定义（DoD）

1. 线上 emergence.html 新品 tab 首位 = TypeDraw 或 Pocket Mac Lab（不再是被修复前的 Blitzer）；
2. Blitzer.de PRO / Deengo 不在 244 主池（进 watchlist 或出局）；
3. 蓝海带专题页上线且命中 ≥7 家独立开发者；
4. 回测重跑：recall 口径注明「净新增」；漏召 breakdown 的 low_live_ncc 显著下降（观察名单分流）；
5. 全部单测 + CDP 探针 + 一致性断言绿；git 提交 + 部署铁律照旧（只传源码，服务器 cron 重生成产物）。

> **DoD 修订（2026-11-26 实施后）**：原 DoD 第 4 条「low_live_ncc 显著下降」的预期需要修正——观察名单（R6）是**独立数组**，不进主池、不进漏斗，所以回测的 `missedBreakdown.low_live_ncc` **不会**因 R6 而下降（它统计的是「未被主池捕获的真机会」，R6 的样本按定义仍在主池外）。R6 的正确验收是 `report.watchlist` 非空且每条 `liveNcc<3` + 命中大市场 + 净新增>0，而非回测数字变化。

> **DoD 二次修订（2026-11-26 线上重跑后）——三处预期基于错误前提，按线上实测修订**
>
> 线上重跑暴露了一个**跨模块冲突**：R2 的 `if not kinds: continue` 把「付费独占 + 上架 11~120 天」的 App 全部清空，而那正是 R5 蓝海带的定义域（这类 App 的 first 粒度拿不到，全靠 market 粒度被采集，而 chartDays>10 会让 market 被 discard）。各模块单测全绿、组合是错的。已修（`market_kind_trusted()` 第二条路径，见 R2 实施记录），主池 17 → 29。但修复后下列三条的**原始预期仍不成立**，因为它们是在 R2 生效前的旧主池上算出来的：
>
> - **第 2 条修订**：Deengo **保留在主池**，属正当信号。线上实测 `chartDays=5 / releaseDays=201 / liveNcc=13 / spreadNcc=13`，走新鲜度路径①（≤10），R1 净新增口径下 13 国扩散也挡不住。原文把它与 Blitzer 并列是没核对字段。Blitzer（`chartDays=93 / releaseDays=5355`，ratio 0.017）仍被挡 ✓。
> - **第 3 条修订**：入带 **≥4 家**（原 ≥7）。DuoFridge / FoldTick / GigClick（liveNcc 3–4，贴 MIN_LIVE_NCC 下沿）在 verify 真扩散 / score 轨迹闸门被筛掉——scan 层已放行（回放确认），是下游对小体量的正当过滤，不为凑数放宽闸门。实测入带 4：TypeDraw / ROLLIE'S / Pocket Mac Lab / play_music_theory。
> - **集群告警改为「就绪即报」**（原预期 4 条）：集群检测的原料是「同品类成熟老品」（Slow Shutter Cam 6118 天等），它们全是付费独占、全靠 market 粒度被采集——R2 生效后在 scan 即被正确挡掉，宽口径池只剩 5 个新品。**集群归零是 R2 生效后的真实状态，不是故障**。检测逻辑保留，主池出现 ≥3 家同品类时自然触发。
> - **断言如实为 `refine` + `lowSample=true`**（成熟样本仅 1 个）。按既定规则样本不足不下结论，页面/MCP 明示；不为让它变 held 调阈值。
> - **R6 watchlist**：首跑为 0，查明是筛选借用 `pass` 的逻辑矛盾（已修，见 R6 实施记录①），修复后为 1（Ralph Lauren，live=2 / bigRank=14 / 净新增 2）。**R6 的正确验收不是「非空」，而是「有边缘样本时能被捞到」**——观察层在 11-25 数据上本来就几乎没有原料（见 R6 实施记录②③）。
> - **回测重跑结果（净新增口径，15 测试日）**：召回 3.4%（中位 3.1%）· 富集 1.63× · 提前发现中位 16 天。漏召归因：`low_live_ncc 1718` / `too_old_no_recent_spread 1331` / `trajectory_rank_collapse 22` / 其余 4。`low_live_ncc` 与改造前**完全相同**，且已探明它与 R6 几乎不相交（上界 2.7%），第 4 条「显著下降」撤销。

> **待明确事项（需主理人裁定，不自行处理）**
>
> 1. **`low_live_ncc = 1718` 是召回率的真实瓶颈，但不在 R1–R6 范围内**。它占全部漏召的 56%；其中 70% 是只在单一国家上榜的本地尾部 App（大概率不是机会），但剩余 30%（2 国在榜）里是否有值得召回的，需要单独设计判据——那是门槛设计问题，不是加一个旁路数组能解决的。建议另开议题，用回测定量后再动，不要拍脑袋降 `MIN_LIVE_NCC`（它是防抖设计）。
> 2. **`too_old_no_recent_spread = 1331`（43%）**：首现超过窗口且窗口内净新增 <3 的「真机会」。这批的本质是「慢扩散」——当前 10 天窗 + 净新增 ≥3 的口径天然抓不到。是否值得为慢扩散产品单开一条观察通道，同样是独立议题。
> 3. **verify 阶段内存峰值**：今晚轮询采到一次 `MemAvailable 253MB` 的瞬时低点（verify 建全量索引时），随即回到 ~800MB，`mem_guard` 未触发、进程正常完成。单次采样不是泄漏，但离 1020MB 软阈值不远。建议给 verify 阶段单独测一次 RSS 峰值（按铁律：写盘后分进程加载、实测而非估算）。
> 4. **回测 C(t) 未建模 R2 的 `releaseDays≤365` 边界**（见 `backtest_emergence_recall.py` 头部口径说明），故 recall 仍是上界。要让回测与生产严格对齐，加载器需多存 `releaseDays`。
