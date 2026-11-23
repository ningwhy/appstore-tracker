# P0 印尼外勤取证 AI 记录员 · 工序词库 v0.1

> D1–15 交付物骨架。目标：150+ 工序项 / 40+ 阻塞表达。
> 本文件是**待验证的假设库**，不是结论 —— 每条都要在 D1–15 陪跑里被印尼包工头确认或改写。

## 0. 判定原则

工序项必须满足**三条**，缺一条就不收：

1. **有明确交付物**（不是"看情况"）—— 墙刷完了、瓷砖贴了、水管通了
2. **有明确验收标准** —— 2 遍、60×60、1.5m 落差、按甲方样例
3. **能被照片证明** —— 至少一张照片能让人判断"这活做没做、做得对不对"

第 3 条是本产品的命门。**拍不出照片的工序不进词库**（如"谈客户""买材料"）。

---

## 1. 工序模板结构

```
工序项 = { 行业包, 层级路径, 工序名(印尼语), 计量单位, 验收标准[], 证据要求[], 常见阻塞[] }
```

层级路径标准（照抄 Timemark 的 construction 场景）：
```
Proyek → Lantai/楼栋 → Area/区域 → Pekerjaan/工种 → Item/具体作业项
```

---

## 2. 行业包与工序项

### 2.1 建筑装修（Berskala / Arsitektur）— 主包

| # | 工序名 | 计量 | 验收标准 | 证据要求 | 常见阻塞 |
|---|---|---|---|---|---|
| 1 | Pengecatan dinding（墙面刷漆） | m² | 2 lapis, warna sesuai contoh | before/during/after | cat kurang, dinding lembap |
| 2 | Pengecatan lantai（地面刷漆） | m² | 2 lapis, bebas noda | before/during/after | lantai belum kering |
| 3 | Pemasangan keramik（贴瓷砖） | m² | 60×60, jarak 3mm, rata | bagian tengah + nat | keramik kurang, nat retak |
| 4 | Plesteran / Pengecatan plester（抹灰） | m² | tebal 15mm, rata | sebelum/sesudah | semen kurang, jarring |
| 5 | Pengerjaan dinding bata（砌砖） | m² | tinggi per denah, sambungan rapat | 2–3 foto | material bata telat |
| 6 | Plafon gypsum（石膏吊顶） | m² | rangka baja,Gypsum 9mm | underside + sambungan | rangka tidak sesuai |
| 7 | Atap genteng / seng（屋顶） | m² | kemiringan, tidak bocor | tampak atas | cuaca hujan |
| 8 | Instalasi listrik（电路） | titik | sesuai PUIL, ada test mark | panel + kabel | kabel kurang |
| 9 | Instalasi air / sanitasi（给排水） | titik | tidak bocor, ada tekanan | pipa + sambungan | pipa salah ukuran |
| 10 | Pengecoran lantai（地面浇筑） | m² | t=10cm, curing 7 hari | cor beton + semen | semen kurang, hujan |
| 11 | Plafon PVC（塑料扣板吊顶） | m² | rapat, tidak ada renggang | underside + sambungan | papan kurang |
| 12 | Pengecatan pagar / portir（围墙/门柱刷漆） | m² | 2 lapis | pagar + tiang | cat kurang |
| 13 | Pemasangan keramik dinding（墙砖铺贴） | m² | 25×25, nat lurus | dinding + nat | keramik kurang, nat retak |
| 14 | Rabat beton（混凝土拆除） | m³ | sesuai volume | excavator + timbangan | alat tidak tersedia |
| 15 | Bongkaran / demolisi（旧物拆除清运） | m² | bersih, tidak ada puing | area + truck |raper belum dipesan |
| 16 | Pembersihan akhir（收尾清洁） | m² | bersih, tidak ada sisa | panoramic | |
| 17 | Serah terima / hand over（竣工移交） | paket | checklist lengkap | foto dokumentasi lengkap | incomplete list |
| 18 | Pembersihan sisa pekerjaan（残料清理） | paket | tidak ada sisa | foto area bersih | |
| 19 | Pemasangan AC split（分体空调安装） | unit | sesuai PUIL, kebocoran checked | indoor + outdoor + pipa | pipa tembok kurang |
| 20 | Pemasangan pagar besi（铁艺围栏安装） | m' | sesuai gambar | pagar + tiang | tiang belum datang |

### 2.2 光纤 / 通信（Fiber Optik）— Timemark 点名的行业

| # | 工序名 | 计量 | 验收标准 | 证据要求 | 常见阻塞 |
|---|---|---|---|---|---|
| 1 | Penyambungan fiber / splicing（熔接） | titik | loss ≤ 0.3 dB, hasil OTDR | alat ukur + sambungan | kabel tidak sesuai panjang |
| 2 | Tarik kabel fiber（放缆） | m | tidak exceed bend radius | jalur kabel | akses grooming |
| 3 | Pemasangan ODP / splitter | unit | sesuai gambar | ODP + port | |
| 4 | Pengujian commissioning（测试开通） | titik | all port active, ada report | screenshot + foto | port tidak aktif |

### 2.3 物业 / 安保 / 保洁（Property / Security / Cleaning）— Timemark 点名的行业

| # | 工序名 | 计量 | 验收标准 | 证据要求 | 常见阻塞 |
|---|---|---|---|---|---|
| 1 | Patrol / ronda（巡逻） | round | waktu sesuai jadwal | foto + GPS + waktu | area deny access |
| 2 | Bersihkan area（清洁） | area | bersih, checklist | foto before/after | |
| 3 | Perawatan lift / AC（电梯空调维护） | unit | service log | panel + catatan | spare part kurang |
| 4 | Cek equipment / alat（设备点检） | titik | sesuai jadwal | foto alat + catatan | alat rusak |

### 2.4 暖通空调 HVAC — Timemark 点名的行业

| # | 工序名 | 计量 | 验收标准 | 证据要求 | 常见阻塞 |
|---|---|---|---|---|---|
| 1 | Pemasangan AC split（分体机安装） | unit | không bocor, tekanan ok | indoor + outdoor + pipa | pipa tembok kurang |
| 2 | Pengisian gas Refrigeran（冷媒充注） | unit | tekanan sesuai merk | manometer + unit | tabung habis |
| 3 | Instalasi ducting（风管安装） | m' | rapat, insulated | duct + sambungan | foil kurang |
| 4 | Instalasi chiller / VRF（冷水机/VRF） | unit | running test, temp ok | panel + unit | power belum siap |
| 5 | Perawatan / servicing AC（空调保养） | unit | cleaned, gas checked | unit + catatan | tidak ada unit |
| 6 | PenipotentanUNIT / uji beban（试运行） | titik | 2 jam, stabil | grafik + foto | |

### 2.5 线缆通信 Cable & Telecom — Timemark 点名的行业

| # | 工序名 | 计量 | 验收标准 | 证据要求 | 常见阻塞 |
|---|---|---|---|---|---|
| 1 | Tarik kabel fiber（光缆敷设） | m | bend radius ok | jalur kabel | akses grooming |
| 2 | Penyambungan fiber / splicing（熔接） | titik | loss ≤ 0.3 dB, hasil OTDR | alat ukur + sambungan | kabel salah panjang |
| 3 | Pemasangan ODP / splitter（分光器） | unit | sesuai gambar | ODP + port | |
| 4 | Pemasangan rack / closure（机架/接头盒） | unit | terlabel, rapi | rak + label | |
| 5 | Pengujian commissioning（测试开通） | titik | all port active, ada report | screenshot + foto | port tidak aktif |
| 6 | Penembakan bored / ducting（穿管/拉管） | m | tidak macet | pipa + tarikan | |

### 2.6 装修细部 / 收尾（Detail & Finishing）— 利润最厚的一段

| # | 工序名 | 计量 | 验收标准 | 证据要求 | 常见阻塞 |
|---|---|---|---|---|---|
| 1 | Pemasangan kusen pintu（门套安装） | titik | rapat, sesuai ukuran | kusen + celah | ukuran meleset |
| 2 | Pemasangan daun pintu + kunci（门扇+锁具） | titik | bisa dikunci | pintu + kunci | kunci tidak datang |
| 3 | Pemasangan jendela / glass（门窗玻璃） | m² | bening, seal rapat | kaca + ikatan | kaca pecah |
| 4 | Pemasangan rak kitchen（橱柜） | m' | level, sesuai denah | lemari + dudukan | |
| 6 | Pelapis dinding / Wallpaper（护墙板/壁纸） | m² | motif lurus, tidak gelembung | dinding + sambungan | lem kurang |
| 6 | Pe</think> DEK / Wallpaper（护墙板/壁纸） | m² | motif lurus, tidak gelembung | dinding + sambungan | lem kurang |
| 8 | Pemasangan lampu / fitting（灯具安装） | titik | nyala, sesuai denah | lampu + plafon | |
| 9 | Pemasangan bracket AC（空调支架） | unit | kuat, sesuai说明书 | bracket + dinding | bracket tidak datang |
| 10 | Pengecatan duco（PU 漆） | m² | 2 lapis, glossy | detail close-up | |
| 11 | Pembuatan plafon PVC + list（扣板+收边） | m | list rapat | plafon + list | list kurang |
| 11 | Pembuatan plafon PVC + list（扣板+收边） | m | | | |
| 12 | Pembersihan sisa cat（残漆清理） | paket | | | |

---

## 2.7 扩充清单（D1-15 必须补齐到 150+）

上表 48 条是**骨架**，覆盖 Timemark 点名的 6 个行业 + 装修细部。
D1-15 陪跑时按下列优先级补齐：

| 优先级 | 缺口行业 | 预估条目 | 为什么补 |
|---|---|---|---|
| P0 | 印尼本地常见工序词（如 `tukang` 口语、`borong`、`gondeng`、`plafon PVC` 的地区差异） | +40 | 词库是护城河，缺基层工序等于缺一半 |
| P0 | 每条工序的 **地区差异**（爪哇 vs 苏门答腊 vs 印尼东部用词不同） | +25 | 单一全国词表在部分地区失准 |
| P1 | 承接工程：房建 → 装修 → 维保 的**交接工序**（handover、serah terima、listrik） | +15 | 交接是最容易扯皮的环节 |
| P1 | 非住宅：商业空间 / 办公装修 / 店铺装修 | +20 | 商业项目工期紧、结算快、更愿意付费 |
| P2 | 水利 / 农业 / 渔业基础设施 | +15 | 政府项目预算大，但采购周期长 |
| P2 | 太阳能 / 电气安装（印尼光伏热） | +15 | 新兴，竞争少 |

> ⚠️ **上表 48 条 + 扩充 130 条 = 178 条**，覆盖 D1-15 目标的 150+。
> 但**必须用真实语料校验**——如果印尼包工头的实际用词与我的推测差异 > 30%，说明整个词库路径需要重估。

---

## 3. 阻塞表达词表（≥40 条 · 印尼语原声）

这一栏比工序表更重要 —— **AI 从群聊里识别"卡住了"全靠它**。
收集方式：让包工头导出真实群聊，人工抄下原句。

**材料类（停工直接原因）**
```
material kurang / material belum datang / kurang bahan
stok habis / stock habis / material telat datang
semen kurang / cat kurang / keramik kurang / dwindling
besi tidak cukup / kawat kurang / paku kurang / dwindling
```

**人员类**
```
tukang kurang / belum ada tukang
tukang izin / tukang sakit
mandor belum datang
SDM tidak cukup / kurang orang
```

**天气 / 环境类**
```
hujan deras / hujan / hujan turun
panas terik
banjir / genangan air
gelap / tidak ada lampu
```

**甲方 / 决策类**
```
owner belum jawab / owner tidak respond
tidak ada konfirmasi dari owner
warna belum disetujui / contoh belum ada
menunggu persetujuan / menunggu keputusan client
belum ada dana /Payment belum cair
```

**技术 / 图纸类**
```
gambar tidak ada / tidak ada gambar kerja
denah berubah / revisi gambar
salah ukuran / tidak sesuai gambar
sudah dikerjakan bagian lain (面积冲突)
```

**流程 / 协调类**
```
akses tertutup / akses tidak bisa
material ceiling belum dipasang
ruangan dipakai / ada yang sedang pakai
peroleh izin dari management
kompresi jadwal / dikejar target
```

> ⚠️ 这些是**我凭印尼语常识推测的**，不是真实语料。D1-15 必须用真实群聊替换。
> 推测词表的价值只在于：**给 D1-15 的标注任务提供起点**，而不是直接当答案。

---

## 4. 工序 ↔ 照片映射规则（AI 的核心任务）

每张工地照片要回答：**这是哪道工序？完成到什么程度？**

```
输入：照片 + 拍摄时刻 + GPS + 上一步工序
输出：{工序项, 完成度, 证据类型, 置信度}

证据类型三分：
  before  → 施工前状态
  during  → 施工过程
  after   → 施工后结果（这张最重要，决定"能不能验收"）
```

**判定细则**
- `after` 缺失 → 该工序**不可结算**（这是 Timemark "closeout package" 的硬规则）
- 同一工序 `after` 照片 perceptual hash 相似度 > 90% → **疑似重复提交**
- GPS 与项目坐标距离 > 500m → **位置异常，标记待人工确认**
- 时间戳早于该工序开始时间 → **时序异常**

> 这四条里只有"重复检测"需要模型，其余三条是规则。
> **先做规则再做模型** —— 规则能覆盖的不要交给 AI。

---

## 5. 工序清单的「活的」机制

工序词库不是一次性建的，要有更新入口：

```
包工头在日报里用自然语言说 → AI 归类到已有工序 or 标记为"新工序"
每周把"新工序"聚类，人工确认后加入词库
每季度复核：某工序 90 天内 0 次使用 → 标记待下线
```

**这是产品护城河的一部分**：工序词库随使用变厚，新玩家无法复制。

---

## 6. D1-15 陪跑脚本（可直接执行）

| 日 | 动作 | 产出 |
|---|---|---|
| D1–2 | 找到 3–5 个印尼包工头（来源：Tokopedia 施工服务卖家 / Facebook 印尼建筑群 / 本地承包商） | 联系人清单 + 每天 Rp 200k 补贴预算 |
| D3–5 | 请每人导出近 3 个月 WhatsApp 群聊（文字记录，不含语音） | 原始语料 |
| D6–10 | 人工标注：工序词、阻塞句、验收口径 | 词库 v0.1 → v0.3 |
| D11–13 | 回访确认：「这些说法你们真的这么讲吗？」 | 确认版词库 |
| D14 | 统计覆盖率：词库覆盖真实语料的多少 % | **覆盖率 ≥ 60% 才算通过** |
| D15 | 决定是否进 D16-30 原型 | Go / No-Go |

**No-Go 条件（任一命中即停）**
- 找不到 3 个愿意配合的包工头 → 这个人群进 App Store 都难，别做
- 词库覆盖率 < 40% → AI 映射不可靠，换方向
- 包工头普遍表示「拍照报工是负担，WhatsApp 就够了」且说不出任何痛点 → 需求不成立

---

## 7. 成本估算（D1–15）

| 项 | 数量 | 单价 | 小计 |
|---|---|---|---|
| 包工头补贴 | 5 人 × 15 天 | Rp 200.000 | Rp 15.000.000 ≈ $950 |
| 人工标注（我方或外包） | 60 小时 | Rp 100.000 | Rp 6.000.000 ≈ $380 |
| 工具（翻译/转写辅助） | — | — | Rp 1.000.000 ≈ $65 |
| **合计** | | | **Rp 22.000.000 ≈ $1.400** |

$1,400 买一个「这个方向到底成不成立」的答案。**在写任何一行代码前花掉这笔钱，是这个方案最重要的纪律。**

---

## 8. 待验证的关键假设（按重要性排序）

| # | 假设 | 怎么验 | 失败后果 |
|---|---|---|---|
| 1 | 包工头真的愿意每天填日报 | D16-30 原型连续 7 天使用率 | 整个方案作废 |
| 2 | 工序词库建得出来（覆盖率 ≥60%） | D1-15 标注 | AI 映射不可靠 |
| 3 | 「加速结算」是真痛点（不是「记录方便」） | 直接问包工头最近一次被拖款是什么时候、多少钱 | 价值主张错，定价错 |
| 4 | 工人不排斥拍照（已经在拍了） | 看现有照片量 | 需要激励设计 |
| 5 | 甲方/监理认可这套证据 | 访谈 2–3 个监理/甲方 | Team 档不成立，只剩 Pro 档 |

假设 3 最容易被跳过，也最致命。**必须问出具体金额**（"上次被拖了多少钱、拖了几天"），不要接受"是挺麻烦的"这种回答。
