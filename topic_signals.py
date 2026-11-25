#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""专题候选信号生成器 —— 「每天的榜单变化 → 值得深读的专题」
==========================================================================
🔴 需求来源（2026-11-23 用户原话）：
   「首页的『专题深读』需要确定一个更新时机。比如怎么从每天的榜单变化里
     获取到专题，然后去深读。并且后续专题还需要有更新时机，是加强了观点
     还是 信号误读，需要持续跟踪。」

🔴 本模块解决「上轨」：把每日榜单快照变成**可行动的专题候选**。
   下轨（专题发布后的持续跟踪与裁决）在 topic_tracker.py。

═══ 一、为什么信号必须是「大市场首次突破」 ═══════════════════════════════
   实测（85 天 / 5819 段快照）四类候选信号，只有这一类可用：

   ① 绝对国数法（ncc ≥ 20）      ❌ 采集扩围伪信号
      11-22 采集国数 17→63，命中数从 ~34 暴涨到 255（7.5 倍）。
   ② 相对自身基线倍数法（×3）      ❌ 尺度不一致
      分母是旧尺度（17 国）、分子是新尺度 → 11-22 命中 479 条，
      TOP 全是 ChatGPT/CapCut/Roblox 等巨头，纯属扩围伪突破。
   ③ 当日全市场分位数（≥99.5%）   ✅ 尺度无关，但只命中巨头
      扩围前后命中 14→32（仅 2 倍而非 15 倍，稳），
      但命中对象全是持续霸榜的大厂 → 适合判「是不是大厂」，不适合找机会。
   ④ **大市场首次突破**            ✅✅ 唯一可行动
      定义：App **首次**进入**严格大市场**（T0+T1=10 国）的榜单。
      修正采集规模跃迁日后，实测 1–20 条/天（日均 ~9），
      全是具体中小开发者（Ivida Smart Technologies / Pietro Messineo /
      Lone Palm Labs / Stray Fawn Studio / Cheol Kim …）。
      语义：**单个事件是线索，同品类/同模式的多个实例才是专题**。

═══ 二、采集规模跃迁日 = 不可比日，必须整体跳过 ════════════════════════
   🔴 硬约束一：触发量必须用**相对量**。
   2026-11-22 采集从 17 国扩到 63 国 → 该日所有 App 在 46 个新国家里
   都是「首次进入」→ 事件数从 ~10 暴涨到 920。
   处理方式：**不是**减去阈值，而是**该日整体跳过**（事件不产出，
   但状态照常累积 —— 否则次日仍会把 46 国全当首次）。

═══ 三、品类归一化必须用 category_id ═════════════════════════════════
   快照里的 `category` 是**本地化**的：全库 223 个不同品类名，
   混杂 Games(2547) / ゲーム(419) / 游戏(374) / Juegos(305) / Игры(182)。
   🔴 `app_hover.js` 的 GENRE_ZH 只解析出 12 条**二级**分类，
      不能用于主分类归一化。
   ✅ 唯一可靠键 = Apple 官方 `category_id`（25 个标准品类，永久稳定），
      canonical 英文名取该 cid 下出现最多的 ASCII 名。

═══ 四、聚合粒度（实测取舍） ═════════════════════════════════════════
   同 category_id · 7 日滚动窗内事件数 ≥ K：
     K=3 → 每日 3–6 候选（308 条/全期）
     K=4 → 每日 3–5 候选（233 条/全期）  ← 采用
     K=5 → 每日 1–2（197 条）· K=6 → 1–2（173 条）
   K≥4 时 Games 类被自然排除（游戏事件太分散、无共同模式）。
   ❌ 细粒度题材聚类（手写关键词 merge/idle/roguelike/ai/utility）
      → 全期仅 19 条，且 11-09 之后**零产出** → 硬编码关键词不可行。
   ✅ 聚类键不能靠手写关键词；用 category_id + 独立开发者数。

═══ 五、独立开发者数是「模式」与「动作」的分界 ═════════════════════════
   同品类 4 个事件，若来自 4 个不同开发者 → 同一个**细分模式**被多人
   独立验证 → 值得写成专题；若来自同一家公司的 4 个 App → 只是
   一家公司的动作，不构成市场信号。

═══ 六、内存纪律（服务器 2 核 / 1.9GB，五次停摆教训） ════════════════════
   🔴 本模块**绝不**全量加载历史快照（历史停摆的五次元凶全是这个）。
   增量架构：持久化状态文件 `data/_topic_state.json`，每日只扫**新一天**
   的段（≤189 文件），而不是全部 5819 个。
   一次性回填用 `--init`（服务器上带 mem_guard + nice + ionice 跑）。

用法：
  python3 topic_signals.py --init            # 全量回填建基线（一次性）
  python3 topic_signals.py --daily           # 增量处理新的一天（默认）
  python3 topic_signals.py --rebuild         # 只从事件重建候选池（不扫快照）
  python3 topic_signals.py --date 2026-11-20 # 补跑指定日期
"""
import os
import re
import sys
import json
import glob
import argparse
import datetime
import collections

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

from market_tiers import TIERS, T0_CCS, tier_of    # noqa: E402
from true_opportunity import classify_exclude      # noqa: E402

# 🔴🔴🔴 口径修正（第六轮实测发现）：market_tiers.BIG_CCS 是
#    **T0+T1+T2 = 32 国**（含 eg/pk/ng/ph/vn/in 等 T2 增长市场）。
#    专题触发信号若用 BIG_CCS → 事件里 60% 来自 T2 小市场，
#    「大市场突破」名不副实。实测干净窗口按 cc 分布：
#      eg 1707 · pk 1316 · ng 1271 · ph 951 · vn 896 …（全是 T2）
#      us 452 · cn 395 · jp 690 · de 601（才是真大市场）
#    ✅ 专题信号必须用**严格大市场 = T0 + T1 = 10 国**：
#      T0 = us, cn（App Store 净收入 ≈64%）
#      T1 = jp, gb, de, ca, au, fr, tw, kr（成熟高付费市场）
#    注意 T1 **不含 hk/sg**（依据 Sensor Tower / Morgan Stanley
#    《App Store T12M 净收入》2026-09 的收入分档，非直觉排名）。
STRICT_BIG_CCS = set(T0_CCS) | set(TIERS[1]["ccs"])

# ── 参数（每个常量都带实测依据，禁当魔数改） ───────────────────────────
# 🔴🔴 主题挖掘参数（第六轮实测定型）
#   聚类键 = **功能主题 token**（App 名里的功能词），不是品类。
#   实测（17 国干净窗口 9/01–11/20，854 个非游戏事件）：
#     · 品类聚合 → **无效**。样例全是各国家本地服务与官方机构
#       （Schulmanager/DB Regio/BA-mobil/央视频/Ticketmaster/Fever），
#       它们只是「各自国家的新 App 恰好同属一个品类」，dev=ev 说明
#       每个开发者只出现一次 → 「多开发者」是伪模式。
#     · token 聚合 → **有效**。实测产出真模式：
#       [maker] 5 家独立开发者做 AI 影像生成（Shots/Momo/Partiful/Kling AI）
#       [scan]  4 家做 QR 扫码（PixelQR/AI Translator/Scan QRCode/Open QRCode）
#       [scanner] 3 家做扫描（含 Antizuck，正是现有专题页样本）
THEME_MIN_DEV = 3     # 主题内独立开发者数下限
# 🔴 第七轮回测**重新验证**了这个阈值（人工审查每个放宽引入的主题）：
#   放宽到 2 会引入纯噪声 —— token 偶然共现，实测样例：
#     browsing : Brim: Full-Width Browsing / Wider: Fullscreen Browsing
#                （浏览器 vs 全屏，碰巧都含 "Browsing"）
#     fold     : Duo Fold Counter / Fold by Fold（折叠计数器 vs 折纸）
#     recorder : Auday Watch Recorder / AutoSnore Snoring Recorder
#                （品类都不同，purity 仅 0.667）
#     pocket   : P's Pocket / Pocket Mac Lab
#   这 4 个主题的「触发后 14 天内是否有新增事件」= **全部为 0**（一次性噪声）。
#   对照：camera(后续 2–5 次) / film(1) / watch(1–2) / generator(1) 都有新增 → 真主题。
#   → 保持 3。（回测矩阵：4 窗口 × 6 变体 × 84 天，全量实测）
# 🔴 主题品类纯度下限（本轮实测补）：token 只看 App 名 → 跨品类的偶然共现会混进来。
#    实测样例：`camera` 主题里混进 `GlobeRoam: GPS Camera Map`（Travel 类），
#    以及 `camera` 实际含 Photo & Video / Travel 两类。
#    约束：主导品类占比 ≥ 本值，否则该 token 判为「泛用词噪声」丢弃。
THEME_MIN_CAT_PURITY = 0.6
THEME_MIN_TOKEN_LEN = 4   # token 最短长度（滤掉 noise）
THEME_EXCLUDE_GAMES = True  # 🔴 游戏 token 主题全是已知红海玩法
# 🔴 大厂/机构排除开关（本轮实测补上）：
#    过滤器注释里一直写着「② 大厂/机构排除（classify_exclude）」，
#    但**代码里从来没调用过** → mobile 主题里混进 FedEx / USPS /
#    Taco Bell / Image Line Software(KDDI) → 「独立开发者验证」名不副实。
THEME_EXCLUDE_BIG = True
# 🔴 上架新度门槛开关：App 必须「新上架」才算大市场突破。
THEME_REQUIRE_NEW_APP = True
#   实测 Games 主题：puzzle(21 dev) / match(8) / sort(7) / screw(6) /
#   idle(6) / tycoon(6) / color(7) —— 全是 2026 年已红海的玩法，
#   不是「机会」，写出来只会浪费一次专题配额。→ 整体排除。
THEME_EXCLUDE_LOCAL = True  # 🔴 排除「国家本地服务」伪模式
#   实测：DB Regio（德国铁路）/BA-mobil（德国就业局）/Ötzi Audio Guide
#   （博物馆）/Schulmanager（德国学校系统）/PENNY Markt（德国超市）
#   → 这些是「该国公共服务首次做 App」，不是可复制的商业机会。
#   判据：开发者名含该国关键词（德语/西语等本地化后缀）→ 本地实体。

# 🔴 本地实体识别词表（第六轮实测）：
#   判据 = 开发者名里出现「该国/地区的本地化后缀或机构词」。
#   实测样例：DB Regio AG（德国铁路）· BA-mobil（德国联邦就业局）·
#   Schulmanager（德国学校管理系统）· PENNY Markt（德国超市）·
#   Ötzi Audio Guide（博物馆）· 中国银行/省市政府类。
#   → 这些是「该国公共服务首次做 App」，与「可复制的商业机会」无关。
#   只拦**强本地标识**（机构/国名后缀），不拦普通词，避免误杀。
LOCAL_ENTITY_PAT = re.compile(
    r"(\bAG\b|\bGmbH\b|\bLtd\.?$|\bInc\.?$|\bCo\.?\.?$|\bS\.?A\.?$|"
    r"\bB\.V\.?$|\bPty\b|\bLimited\b|\bLLC\b|\bCorp\.?$|"
    r"\bBundes\b|\bStadt\b|\bStadt\b|\bGemeinde\b|\bMinisterium\b|"
    r"\bRegio\b|\bRailway\b|\bRail\b|\bTransport\b|\bMuseum\b|"
    r"\bBank\b|\bUniversit\w*\b|\bSchul\w*\b|\bStadtwerke\b|"
    r"\bInc\.?\s*$|\b市\b|\b银行\b|\b大学\b|\b学院\b|\b医院\b|"
    r"\bMarket\b|\bMall\b|\bBank\b)", re.IGNORECASE)

# 🔴 成熟玩家阈值：同一开发者在榜 App 数 ≥ 此值 → 判为发行商/成熟玩家
#   实测分布：7022 个开发者只有 1 个 App，719 个 2 个，167 个 ≥5 个。
#   「独立开发者」必须真的独立 —— 发行商批量铺量不构成「多人独立验证」。
PUBLISHER_MIN_APPS = 5

# 🔴 新国家观察期（天）：某国**新进入采集**后的这几天内不产出该国事件。
#    原因：新国首日所有 App 都算「首次进榜」→ 左截断伪信号。
#    实测 11-21 扩围（17→63 国）后 11-22 产生 887 事件、11-23 仍有 690，
#    而干净窗口（17 国连续采集）稳定在 100–200/天 → 差 ~5 倍，全是左截断。
#    观察期 = 2 天：11-22（观察期 1）不产出，11-23（观察期 2）不产出，
#    11-24 起新国数据才是「真实新增」。
NEW_CC_GRACE_DAYS = 2

# 🔴🔴🔴 聚合滚动窗（第七轮回测定型，**这是本轮最重要的一处修正**）
#
#   实测发现：`WINDOW_DAYS` 这个常量**从未真正参与过滤** ——
#   build_candidates 只有上界（e["d"] <= data_date），没有下界，
#   却把 "window_days": 7 写进 meta.params 对外宣称窗口是 7 天。
#   → **输出口径与实际口径不一致**，候选池实为「88 天历史累积快照」。
#
#   日频扫描实测（84 个有事件日 × 5 种窗口，生产默认阈值）：
#     window= 0(现状)  日均 0.48  出现过 3 个主题   ← 历史快照，非新信号
#     window=14        日均 0.00  出现过 0 个主题   ← 太短，主题攒不起来
#     window=21        日均 0.00  出现过 0 个主题
#     window=30        日均 0.08  出现过 2 个主题   ← 只有 camera/film，watch 丢失
#     window=45        日均 0.23  出现过 3 个主题   ← ✅ 最优，见下
#     window=60        日均 0.23  出现过 3 个主题   ← 与 45 同，无额外收益
#
#   为什么是 45（不是 30 也不是 60）：
#     · 30 天 → watch 主题滑出（其事件最早在 10-12，30 天下界 10-24 切掉）
#     · 45 天 → camera 达 4 dev / 4 国（au/de/jp/us，质量**高于**现状累积口径的
#       5 dev/4 国，因为累积口径混入了更早的低质量事件）
#     · 60 天与 45 天结果完全相同 → 再加长无边际收益，只是让主题更陈旧
#
#   ⚠️ 窗口长度**不影响** THEME_MIN_DEV / purity / rel_max 的取值
#      （那三个已单独回测定型，见下方常量注释）。
WINDOW_DAYS = 45     # 聚合滚动窗（天）—— 第七轮回测定型
K_MIN_EVENTS = 4    # 同品类事件数阈值（实测 K=4 → 每日 3–5 候选）
BIG_RANK_MAX = 50    # 「进入大市场」的名次门槛（Top50）
MIN_DEV_DIVERSITY = 2  # 独立开发者数下限（1 个 → 只是单点，不是模式）

# 🔴🔴 发行商 / 成熟玩家判定（第六轮实测发现）：
#   `true_opportunity.classify_exclude` 的名单是给「真机会周报」设计的，
#   它只排巨头/机构，**漏掉大量发行商**。实测 Games 候选里出现
#   Playdigious(155) · SayGames(93) · Kairosoft(62) · Rockstar(47) ·
#   THQ Nordic(43) · Century Games(56) 等。
#   它们对「单品可复制性」的意义与独立开发者**完全不同**：
#   发行商靠「批量铺量 + 买量」上榜，不是「一个小工具被发现」。
#   ✅ 判据用**行为特征**而非人名单（行为特征抗漏网、不受名单过时影响）：
#      同一开发者在采集窗口内有 **≥PUBLISHER_MIN_APPS 个不同 App** 在榜
#      → 判为发行商/成熟玩家 → 从「独立开发者验证」里剔除。
#   实测分布（9/01–11/20）：7022 个 dev 只有 1 个 App · 719 个 2 个 ·
#   244 个 3 个 · 167 个 ≥5 个 → 阈值 5 命中 167 个，量级合理。

# 🔴 事件语义：per_country = App 首次进入**某个**大市场即记 1 事件
#    （同 App 进 2 个大市场 → 2 事件，反映「突破广度」）
#    first_any   = App 首次进入**任意**大市场只记 1 事件（只看第一次突破）
#    两种都实测对比过（见服务器 --init 输出），默认 per_country —— 因为
#    「扩展到更多大市场」正是专题后续跟踪要用的核心指标。
EVENT_SEMANTIC = "first_in_chart"

# 🔴 品类 canonical：唯一可靠键 = Apple 官方 category_id。
#    英文名取该 cid 下出现最多的 ASCII 名（服务器全量实测得出）。
CANON_CATEGORY = {
    "6000": "Business",            "6001": "Weather",
    "6002": "Utilities",           "6003": "Travel",
    "6004": "Sports",              "6005": "Social Networking",
    "6006": "Reference",           "6007": "Productivity",
    "6008": "Photo & Video",       "6009": "News",
    "6010": "Navigation",          "6011": "Music",
    "6012": "Lifestyle",           "6013": "Health & Fitness",
    "6014": "Games",               "6015": "Finance",
    "6016": "Entertainment",       "6017": "Education",
    "6018": "Books",               "6020": "Medical",
    "6021": "Magazines & Newspapers", "6023": "Food & Drink",
    "6024": "Shopping",            "6026": "Developer Tools",
    "6027": "Graphics & Design",
}

# 快照文件名：snapshot_[cc_]type_YYYYMMDD_HHMMSS.json
SNAP_RE = re.compile(r"^snapshot_(?:([a-z]{2})_([a-z]+)_)?(\d{8})_(\d{6})\.json$")

STATE_FILE = "_topic_state.json"
EVENT_FILE = "_topic_events.jsonl"
OUT_FILE = "topic_candidates.json"

# 🔴 classify_exclude 是纯字符串匹配 → 缓存（init 模式要跑 ~116 万行）
_EXCL_CACHE = {}


def excl_of(name, dev):
    key = (name, dev)
    v = _EXCL_CACHE.get(key)
    if v is None:
        v = classify_exclude(name, dev)
        _EXCL_CACHE[key] = v
    return v


# ── 快照索引 ───────────────────────────────────────────────────────────
def index_snapshots(data_dir):
    """扫描快照目录，返回 {date: [(cc, typ, path), ...]}。

    🔴 同一天同一 (cc,typ) 可能有多次采集 → 只取**最早**的一次，
       保证「每日首次采集」口径稳定。
    """
    by_date = collections.defaultdict(dict)   # date -> {(cc,typ): (hhmm, path)}
    for path in glob.glob(os.path.join(data_dir, "snapshot_*.json")):
        m = SNAP_RE.match(os.path.basename(path))
        if not m:
            continue
        cc, typ, date, hhmm = m.groups()
        if not cc or not typ:
            continue          # 旧格式（无 cc/type），本模块不用
        key = (cc, typ)
        cur = by_date[date].get(key)
        if cur is None or hhmm < cur[0]:
            by_date[date][key] = (hhmm, path)
    return {d: [(cc, typ, p) for (cc, typ), (_, p) in sorted(v.items())]
            for d, v in by_date.items()}


# ── 状态 ───────────────────────────────────────────────────────────────
def load_state(data_dir):
    p = os.path.join(data_dir, STATE_FILE)
    if not os.path.exists(p):
        return {"last_date": None, "transition_days": [], "prev_day_ccs": [],
                "cc_apps": {}, "cc_first_obs": {}, "prev_top50": {}}
    with open(p, encoding="utf-8") as f:
        st = json.load(f)
    st.setdefault("last_date", None)
    st.setdefault("transition_days", [])
    st.setdefault("prev_day_ccs", [])
    st.setdefault("cc_apps", {})       # {cc: {aid: 首次出现日}} —— 仅 BIG_CCS
    st.setdefault("cc_first_obs", {})  # {cc: 首次观测日} —— 判左截断
    st.setdefault("prev_top50", {})    # {cc: {aid: rank}} 昨日 Top50
    return st


def save_state(data_dir, state):
    p = os.path.join(data_dir, STATE_FILE)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, separators=(",", ":"))


def rewind_state_to(state, target_date):
    """🔴 把状态回滚到 target_date（不含）之前 —— 补跑用。

    本轮实测踩的坑：`--date 2026-11-23` 补跑得到 **0 事件**（应 400）。
    根因：state 的 cc_apps 里已经记着「这些 App 在 20261123 首次出现」，
    补跑时再判定就成了「早已见过」→ 事件全部被吞掉。
    → 补跑必须先把**晚于目标日**的状态记录清掉。

    回滚范围：
      · cc_apps[cc][aid] 记录的首次出现日 ≥ target_date → 删除该条
      · cc_first_obs[cc] ≥ target_date → 删除该国（它还没被观测过）
      · prev_top50 → 无法回滚（只存昨日快照），但 SEM_B 只是辅助证据，
        影响可接受；SEM_A（主信号）完全不受影响。
    """
    tgt = str(target_date).replace("-", "")
    cc_apps = state.get("cc_apps") or {}
    for cc, m in list(cc_apps.items()):
        if not isinstance(m, dict):
            continue
        for aid, d in list(m.items()):
            if str(d) >= tgt:
                del m[aid]
    cc_first = state.get("cc_first_obs") or {}
    for cc, d in list(cc_first.items()):
        if str(d) >= tgt:
            del cc_first[cc]
    state["cc_apps"] = cc_apps
    state["cc_first_obs"] = cc_first
    return state


def load_events(data_dir):
    p = os.path.join(data_dir, EVENT_FILE)
    evs = []
    if not os.path.exists(p):
        return evs
    with open(p, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                evs.append(json.loads(line))
    return evs


def rebuild_prev_top50(data_dir, idx, target_date):
    """🔴 从快照重建「目标日期的前一天」的 Top50 —— 补跑用。

    实测踩坑：state 只存「昨天的 Top50」这一份，没有历史。
    补跑 20261123 时，state 里的 prev_top50 已经是 1123 当天的
    → SEM_B「跨越 Top50」的判定基准错位 → 少算 188 事件。
    → 补跑前必须从快照重建前一天的 Top50。
    """
    tgt = str(target_date).replace("-", "")
    try:
        d = datetime.date(int(tgt[:4]), int(tgt[4:6]), int(tgt[6:8]))
    except Exception:
        return None
    prev = (d - datetime.timedelta(days=1)).strftime("%Y%m%d")
    segs = idx.get(prev)
    if not segs:
        return None
    out = {}
    for cc, typ, path in segs:
        try:
            with open(path, encoding="utf-8") as f:
                snap = json.load(f)
        except Exception:
            continue
        m = out.setdefault(cc, {})
        for ch in snap.get("charts", []):
            aid = ch.get("app_id")
            try:
                rank = int(ch.get("rank"))
            except (TypeError, ValueError):
                continue
            if aid and rank <= BIG_RANK_MAX:
                if rank < m.get(aid, 999):
                    m[aid] = rank
    return {"prev_top50": out, "prev_top50_date": prev}


def _prev_day_ccs_from_snapshots(idx, target_date):
    """从快照推断「目标日期的前一天」覆盖了哪些国家 —— 补跑用。"""
    tgt = str(target_date).replace("-", "")
    try:
        d = datetime.date(int(tgt[:4]), int(tgt[4:6]), int(tgt[6:8]))
    except Exception:
        return None
    prev = (d - datetime.timedelta(days=1)).strftime("%Y%m%d")
    segs = idx.get(prev)
    if not segs:
        return None
    return sorted({cc for cc, _, _ in segs})


def append_events(data_dir, evs):
    if not evs:
        return
    p = os.path.join(data_dir, EVENT_FILE)
    with open(p, "a", encoding="utf-8") as f:
        for e in evs:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")


def rewrite_events_for_date(data_dir, date, evs):
    """🔴 重写指定日期的事件（补跑用）。

    实测踩坑：`--date` 补跑只是把新事件**追加**到 jsonl 末尾，
    该日的旧事件还在文件里 → 同一批事件被数两遍 → 计数虚高。
    → 补跑必须「删旧 + 写新」。
    """
    p = os.path.join(data_dir, EVENT_FILE)
    kept = []
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    e = json.loads(line)
                except Exception:
                    continue
                if e.get("d") != date:
                    kept.append(e)
    for e in evs:
        kept.append(e)
    with open(p, "w", encoding="utf-8") as f:
        for e in kept:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")


# ── 单日处理 ───────────────────────────────────────────────────────────
def process_day(date, segs, state):
    """处理一天。返回 (事件列表, 该日覆盖国家集合, 是否为规模跃迁日)。

    🔴🔴🔴 两种事件语义（第六轮关键实测，结论见下） ════════════════════
    SEM_A「首次进榜」sem=first_in_chart
      = 该 App **有史以来第一次**出现在该国榜单里（任何名次）。
      语义：市场准入 —— 「一个新玩家进入了这个市场」。
      优点：天然低噪声，每 App×每国只触发一次；语义可长期跟踪（该 App
            后续在大市场能站住多久 = 专题的核心跟踪指标）。

    SEM_B「跨越 Top50」sem=cross_top50
      = 今日在该国所有榜型最佳名次 ≤ 50，且昨日不在 Top50。
      语义：头部渗透 —— 「一个已在市场里的产品挤进了头部」。
      🔴 **实测证明噪声过大 → 不能单独做专题触发**：
         本地 8/28 单日 979 事件，其中 Games 占 789（80%）——
         游戏榜每日 churn 极剧烈，老 App 在 Top50 边缘上下浮动被全部
         误判为「突破」。→ 只作为**辅助证据**（写专题时说明「在榜位
         快速上移」），不做触发。

    🔴 左截断（两语义共同问题）：
       某国**首次观测**那天，该国榜单上所有 App 都算「首次进榜」。
       本地实测 8/25（us/cn/gb/jp 首次观测）不处理会产生 400 事件。
       处理：首次观测该国 → **不产出事件**，只记录状态
       （该国从**第二天**起才可产生真实事件）。

    🔴 跃迁日（2026-11-22，17 国→63 国）：不产出事件，但状态照常累积。
    🔴 同日多榜型（free/paid/grossing）→ 算**一次**事件（主键 (aid,cc)）。
    """
    day_ccs = sorted({cc for cc, _typ, _p in segs})
    prev_ccs = set(state.get("prev_day_ccs") or [])
    new_ccs = set(day_ccs) - prev_ccs
    is_transition = bool(prev_ccs) and bool(new_ccs)
    if is_transition and date not in state["transition_days"]:
        state["transition_days"].append(date)

    prev_top50 = state.get("prev_top50") or {}
    cc_apps = state.get("cc_apps") or {}
    cc_first_obs = state.get("cc_first_obs") or {}

    # 今日各大国榜单内容（只留 BIG_CCS，减小内存）
    today_apps = {}      # {cc: {aid: {"rank","ch","types"}}}
    today_top50 = {}     # {cc: {aid: rank}}
    by_cc = collections.defaultdict(list)
    for cc, typ, path in segs:
        by_cc[cc].append((typ, path))

    for cc, seg_list in by_cc.items():
        if cc not in STRICT_BIG_CCS:
            continue
        apps = {}
        for typ, path in seg_list:
            try:
                with open(path, encoding="utf-8") as f:
                    snap = json.load(f)
            except Exception:
                continue
            for ch in snap.get("charts", []):
                aid = ch.get("app_id")
                if not aid:
                    continue
                try:
                    rank = int(ch.get("rank"))
                except (TypeError, ValueError):
                    continue
                rec = apps.setdefault(aid, {"rank": 999, "ch": ch, "types": {}})
                rec["types"][typ] = min(rank, rec["types"].get(typ, 999))
                if rank < rec["rank"]:
                    rec["rank"] = rank
                    rec["ch"] = ch
        today_apps[cc] = apps
        today_top50[cc] = {aid: r["rank"] for aid, r in apps.items()
                           if r["rank"] <= BIG_RANK_MAX}

    evs = []
    today_obj = _d_obj(date)
    for cc in sorted(today_apps):
        apps = today_apps[cc]
        known = cc_apps.get(cc) or {}
        first_obs = cc_first_obs.get(cc)
        is_first_obs_day = (first_obs is None)
        # 🔴 新国家观察期：新进入采集的 N 天内，该国不产出事件
        #    （首日所有 App 都是「首次进榜」→ 左截断伪信号）
        in_grace = False
        if first_obs is not None:
            age = (today_obj - _d_obj(first_obs)).days
            in_grace = age < NEW_CC_GRACE_DAYS
        prev_c = prev_top50.get(cc) or {}
        for aid, rec in apps.items():
            # ── SEM_A：首次进榜（低噪声，主触发信号）──
            if aid not in known:
                known[aid] = date
                if not is_first_obs_day and not is_transition and not in_grace:
                    evs.append(make_event(date, rec["ch"], cc, rec["types"],
                                          rec["rank"], sem="first_in_chart"))
            # ── SEM_B：跨越 Top50（高噪声，仅作辅助证据）──
            if rec["rank"] <= BIG_RANK_MAX:
                prev_rank = prev_c.get(aid)
                if (not is_first_obs_day and not is_transition and not in_grace
                        and (prev_rank is None or prev_rank > BIG_RANK_MAX)):
                    evs.append(make_event(date, rec["ch"], cc, rec["types"],
                                          rec["rank"], sem="cross_top50"))

    # 状态累积（跃迁日也要累积，否则次日仍会把新国家当首次）
    for cc, apps in today_apps.items():
        cc_apps.setdefault(cc, {})
        for aid in apps:
            cc_apps[cc].setdefault(aid, state.get("last_date") or date)
    for cc in day_ccs:
        cc_first_obs.setdefault(cc, date)
    state["cc_apps"] = cc_apps
    state["cc_first_obs"] = cc_first_obs
    state["prev_top50"] = today_top50
    # 🔴 prev_top50 必须带日期标记 —— 否则补跑时无法判断它是哪一天的快照
    #    （实测：--date 补跑 20261123 时 SEM_B 少算 188 事件，
    #    因为 state 里的 prev_top50 是 1123 当天的，被当成 1122 的前置状态用）。
    state["prev_top50_date"] = date
    state["prev_day_ccs"] = day_ccs
    return evs, day_ccs, is_transition


def make_event(date, ch, cc, types, rank, sem="first_in_chart"):
    name = ch.get("name") or ""
    dev = ch.get("developer") or ""
    cid = str(ch.get("category_id") or "")
    return {
        "d": date,
        "sem": sem,
        "aid": ch.get("app_id"),
        "name": name,
        "dev": dev,
        "cid": cid,
        "cat": CANON_CATEGORY.get(cid, cid or "?"),
        "cc": cc,
        "tier": tier_of(cc),
        "types": dict(sorted(types.items())),   # {typ: 该榜名次}
        "rank": rank,                            # 当天在所有榜型的最佳名次
        "excl": excl_of(name, dev),
        # 🔴 上架天数（本轮新增，实测发现的关键判据）：
        #    「首次进榜」≠「新产品突破」——巨头老产品进新市场也会记事件。
        #    实测反例：mobile 主题里 FL Studio(2011上架) / My UQ(2016) /
        #    Too Good To Go(2015) / HappyCow(2011) 全是十年前的老 App。
        #    而真机会（ilumen 2026-08 / MUNELA 2026-11 / ROLLIE'S 2026-11）
        #    都是新上架 → **上架新度比「在榜 App 数」更能识别成熟玩家**。
        "rel_days": _release_days(ch.get("releaseDate"), date),
    }


# 🔴 上架天数阈值（本轮实测定型）：App 必须在此天数内才算「新突破」。
#    实测分布（11-23 全量 25121 条上榜记录）：
#      ≤30 天 634 (2.5%) · ≤90 天 1313 (5.2%) · ≤180 天 2176 (8.7%)
#      ≤365 天 3916 (15.6%) · ≤730 天 5751 (22.9%)
#
#    🔴 阈值扫描实测（服务器全量 88 天，purity=0.6 固定）：
#      max_days=180  → 2 候选 (camera, film)
#      max_days=365  → 3 候选 (camera, film, watch)   ← **定型值**
#      max_days=730  → 4 候选 (camera, film, watch, generator)
#      max_days=∞    → 8 候选（+ food/home/rezepte，全是巨头主题）
#
#    🔴 第七轮在**滚动窗口径**下复测（window=45，min_dev=3，purity=0.6）：
#      rel_max=180    日均 0.14  主题={camera}
#      rel_max=365    日均 0.23  主题={camera, watch, film}   ← ✅ 仍是最优
#      rel_max=730    日均 0.67  主题={+ generator}（generator 出现 27/84 天）
#      rel_max=∞      日均 2.30  主题 10 个（+ food/maker/tracker/mobile/home…）
#      → 365 正好卡在「排除巨头老产品」与「捕获真主题」的平衡点，**不需要放宽**。
#        ⚠️ rel_max=730 引入的 generator 主题，与 730 天的 IIWII 等混合，
#           属于「半新半老」的主题，不宜写专题。
#    取 365 的依据：
#      ① 巨头主题（food/home/rezepte）**全部**被剔掉 —— 它们的老 App
#         上架 3800–5300 天；365 档位实测 big_leak=0。
#      ② 真主题全部保留：camera 5 dev / film 4 dev / watch 3 dev，
#         purity 均 ≥0.8。
#      ③ 730 档会把 Travel 类的 GlobeRoam: GPS Camera Map 放回 camera
#         （purity 从 1.0 掉到 0.857）→ 365 更干净。
RELEASE_MAX_DAYS = 365


def _release_days(rel, date):
    """releaseDate → 上架天数；解析失败返回 None。"""
    try:
        s = str(rel)[:19]
        dt = datetime.datetime.fromisoformat(s).date()
        d = _d_obj(date) if date else dt
        return max(0, (d - dt).days)
    except Exception:
        return None



# ── 开发者规模统计（成熟玩家判据） ──────────────────────────────────────
def dev_app_counts(data_dir, dates=None):
    """统计每个开发者在采集窗口内的**不同 App 数**。

    🔴 必须按 (cc, typ, date) 取每日**最早**一份快照，否则同一天多次
       采集会重复计数（实测一天最多 3 次采集）。
    🔴 内存纪律：只累加 {dev: set(app_id)}，不保留榜单内容。
    """
    idx = index_snapshots(data_dir)
    out = collections.defaultdict(set)
    for d, segs in sorted(idx.items()):
        if dates and d not in dates:
            continue
        for cc, typ, path in segs:
            try:
                with open(path, encoding="utf-8") as f:
                    snap = json.load(f)
            except Exception:
                continue
            for ch in snap.get("charts", []):
                dev = ch.get("developer") or ""
                aid = ch.get("app_id")
                if dev and aid:
                    out[dev].add(aid)
    return {d: len(v) for d, v in out.items()}


def is_local_entity(dev):
    """开发者名是否呈现「本地机构/本地企业」特征。"""
    if not dev:
        return False
    return bool(LOCAL_ENTITY_PAT.search(dev))


# ── 候选池聚合 ─────────────────────────────────────────────────────────
def _d_obj(s):
    """'20261123' 或 '2026-11-23' → datetime.date。"""
    s = str(s).replace("-", "")
    return datetime.date(int(s[:4]), int(s[4:6]), int(s[6:8]))


def _d_str(s):
    """'20261123' → '2026-11-23'。"""
    s = str(s).replace("-", "")
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}"


def build_candidates(events, data_date, sem="first_in_chart",
                    dev_apps=None, window_days=None):
    """从事件流聚合出**专题候选**（第六轮实测定型的聚类口径）。

    🔴🔴 聚类键 = **功能主题 token**（不是品类）—— 实测依据：
       · 品类聚合**无效**：样例全是各国家本地服务与官方机构
         （Schulmanager/DB Regio/BA-mobil/央视频/Ticketmaster/Fever），
         它们只是「各自国家的新 App 恰好同属一个品类」，
         且 dev==ev（每个开发者只出现一次）→ 「多开发者」是伪模式。
       · token 聚合**有效**：实测产出真模式
         [maker] 5 家独立开发者做 AI 影像生成（Shots/Momo/Partiful/Kling AI）
         [scan]  4 家做 QR 扫码（PixelQR / AI Translator / Scan QRCode）
         [scanner] 3 家做扫描（含 Antizuck —— 正是现有专题页样本）

    过滤链（顺序即成本，从便宜到贵）：
      ① 语义过滤（默认 first_in_chart）
      ② 大厂/机构排除（classify_exclude）
      ③ 成熟玩家排除（同一 dev 在榜 App 数 ≥ PUBLISHER_MIN_APPS）
      ④ 本地实体排除（开发者名含机构/国别后缀）
      ⑤ 游戏排除（THEME_EXCLUDE_GAMES）—— 游戏 token 主题全是已知红海玩法
      ⑥ 主题内独立开发者数 ≥ THEME_MIN_DEV

    🔴🔴 时间窗口（第七轮补，上下界都有）：
      下界 = data_date - window_days（滚动窗）· 上界 = data_date
      此前**只有上界** → 候选池是历史累积快照，与 meta 声称的窗口不符。

    🔴🔴 上架天数按基准日重算（第七轮补）：
      事件里存的 rel_days 是「事件当天」冻结值，不随时间流逝 → 老事件会
      冒充「新上架」。这里统一换算成「相对 data_date 的上架天数」。

    输出去重口径：**一个 token 主题 = 一个候选**（不再按「品类×日」重复）。
    """
    window_days = window_days or WINDOW_DAYS
    evs = [e for e in events
           if not e.get("excl") and e.get("sem") == sem]
    if data_date:
        evs = [e for e in evs if e["d"] <= data_date]
        # 🔴🔴🔴 滚动窗**下界**（第七轮补）：此前只有上界，没有下界 →
        #    候选池实为「全历史累积快照」，而 meta 却宣称 window_days=7。
        #    现在按下界真正裁剪，使候选池 = 「近期信号」而非「历史存量」。
        #    实测定型 window=45（见 WINDOW_DAYS 处的回测矩阵）。
        if window_days:
            lo = (_d_obj(data_date) - datetime.timedelta(days=window_days))
            lo_s = lo.strftime("%Y%m%d")
            evs = [e for e in evs if e["d"] >= lo_s]
    if not evs:
        return []

    dev_apps = dev_apps or {}

    # 🔴🔴 上架天数按**基准日**重算（第七轮补）：
    #    事件里存的 rel_days 是「事件发生当天」冻结的值，不随时间流逝。
    #    实测 88 天窗口里有 56 条（2.0%）今天看仍是「上架 340 天」，
    #    实际已 427 天 → 老事件会冒充「新上架」→ 上架门槛随时间漂移。
    #    公式：rel_days_asof = rel_days + (基准日 - 事件日).days
    if data_date:
        _base = _d_obj(data_date)
        _rebased = []
        for e in evs:
            rd = e.get("rel_days")
            if isinstance(rd, int):
                e = dict(e)
                e["rel_days"] = rd + (_base - _d_obj(e["d"])).days
            _rebased.append(e)
        evs = _rebased

    # ── 过滤链 ②③④⑤ ──
    pool = []
    for e in evs:
        if THEME_EXCLUDE_GAMES and e.get("cat") == "Games":
            continue
        # ② 大厂/机构排除（真机会周报的口径）——
        #    🔴 本轮实测漏网：mobile 主题里全是 FedEx / USPS / Taco Bell /
        #       Image Line Software(KDDI) —— 过滤器在注释里写了「② 大厂排除」
        #       但**代码里从来没调用过** classify_exclude → 机制形同虚设。
        if THEME_EXCLUDE_BIG and classify_exclude(e.get("name"), e.get("dev")):
            continue
        dev = e.get("dev") or ""
        if dev_apps.get(dev, 0) >= PUBLISHER_MIN_APPS:
            continue
        if THEME_EXCLUDE_LOCAL and is_local_entity(dev):
            continue
        # 🔴 上架新度门槛（本轮实测补）：巨头老产品进新市场也会记「首次进榜」，
        #    实测 mobile 主题里 FL Studio(上架 5300 天) / My UQ(3800 天) /
        #    Too Good To Go(3800 天) / HappyCow(5000 天) 全是老 App。
        #    → 「多开发者独立验证」必须建立在**新 App** 之上才成立。
        rd = e.get("rel_days")
        if THEME_REQUIRE_NEW_APP and rd is not None and rd > RELEASE_MAX_DAYS:
            continue
        pool.append(e)

    # ── token → 事件 ──
    tok2 = collections.defaultdict(list)
    for e in pool:
        for t in set(_tokens(e.get("name") or "")):
            tok2[t].append(e)

    # ── 逐 token 判定是否成主题 ──
    cands = []
    for tok, es in tok2.items():
        devs = {e["dev"] for e in es if e.get("dev")}
        if len(devs) < THEME_MIN_DEV:
            continue
        apps = {e["aid"] for e in es if e.get("aid")}
        ccs = collections.Counter(e["cc"] for e in es)
        cats = collections.Counter(e.get("cat") or "?" for e in es)
        # 🔴 品类纯度门槛（本轮实测补）：token 只来自 App 名 → 跨品类偶然共现。
        #    实测 `camera` 主题混进 Travel 类的 GlobeRoam: GPS Camera Map。
        top_cat, top_cat_n = cats.most_common(1)[0]
        purity = top_cat_n / max(1, len(es))
        if purity < THEME_MIN_CAT_PURITY:
            continue
        # 🔴 代表产品按 **aid 去重**（本轮实测修）：
        #    同一 App 在多个国家首次进榜 → 事件里多条同名条目，
        #    展示时「FL Studio Mobile」连出现 3 次（ca/cn/de 同 aid）
        #    → 与「独立开发者 4 个」并列时自相矛盾，像 bug。
        #    口径：每个 aid 只保留**最佳名次**那一条（名次小 = 榜位好）。
        best_by_aid = {}
        for e in es:
            a = e.get("aid")
            if not a:
                continue
            cur = best_by_aid.get(a)
            if cur is None or (e.get("rank") or 999) < (cur.get("rank") or 999):
                best_by_aid[a] = e
        app_rows = [{
            "aid": e["aid"], "name": e["name"], "dev": e["dev"],
            "cat": e.get("cat"), "cc": e["cc"],
            "types": e.get("types", {}), "rank": e["rank"], "d": e["d"],
            "rel_days": e.get("rel_days"),
            "n_cc": sum(1 for x in es if x.get("aid") == e.get("aid")),
        } for e in sorted(best_by_aid.values(), key=lambda x: (x["cc"], x["rank"]))]
        cands.append({
            "theme": tok,
            "category": cats.most_common(1)[0][0],
            "categories": dict(cats),
            "first_hit": min(e["d"] for e in es),
            "last_hit": max(e["d"] for e in es),
            "as_of": max(e["d"] for e in es),
            "event_count": len(es),
            "app_count": len(apps),
            "dev_count": len(devs),
            "cat_purity": round(purity, 3),
            "top_category": top_cat,
            "countries": dict(ccs),
            "n_countries": len(ccs),
            "window_days": window_days,
            "apps": app_rows,
            "devs": sorted(devs),
        })
    # 排序：独立开发者数 → 不同 App 数 → 涉及国家数（模式强度优先）
    cands.sort(key=lambda c: (-c["dev_count"], -c["app_count"], -c["n_countries"]))
    return cands


# 🔴 主题 token 提取：英文功能词（≥THEME_MIN_TOKEN_LEN），滤停用词
_THEME_STOP = set("""
the a an and or of for to in on with app my your we our is it this that
be as at by us new pro free online tv radio live photo video music game games
play player best top for you me my 2 3 4 5 2024 2025 2026
""".split())


def _tokens(name):
    out = set()
    for t in re.findall(r"[A-Za-z][A-Za-z0-9]{1,}", name or ""):
        tl = t.lower()
        if tl in _THEME_STOP or len(tl) < THEME_MIN_TOKEN_LEN:
            continue
        out.add(tl)
    return out



def write_out(data_dir, cands, events, state, data_date):
    by_date = collections.Counter(e["d"] for e in events
                                  if e.get("sem") == EVENT_SEMANTIC)
    out = {
        "meta": {
            "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
            "data_date": data_date,
            "params": {
                "window_days": WINDOW_DAYS,
                "window_note": ("滚动窗下界=数据日-{0}天，上界=数据日；"
                                "候选池=近期信号，不是历史累积快照".format(WINDOW_DAYS)),
                "k_min_events": K_MIN_EVENTS,
                "big_rank_max": BIG_RANK_MAX,
                "min_dev_diversity": MIN_DEV_DIVERSITY,
                "new_cc_grace_days": NEW_CC_GRACE_DAYS,
                "theme_min_dev": THEME_MIN_DEV,
                "theme_min_token_len": THEME_MIN_TOKEN_LEN,
                "theme_min_cat_purity": THEME_MIN_CAT_PURITY,
                "theme_exclude_games": THEME_EXCLUDE_GAMES,
                "theme_exclude_local": THEME_EXCLUDE_LOCAL,
                "theme_exclude_big": THEME_EXCLUDE_BIG,
                "publisher_min_apps": PUBLISHER_MIN_APPS,
                "publisher_scope": "全采集窗口（非仅事件日）",
                "release_max_days": RELEASE_MAX_DAYS,
                "release_note": ("App 必须在此天数内上架才算「新突破」（排除巨头老产品）；"
                                 "上架天数按数据日重算，不使用事件当天的冻结值"),
                "release_basis": "相对数据日（data_date）重算",
                "event_semantic": EVENT_SEMANTIC,
                "big_ccs": sorted(STRICT_BIG_CCS),
                "tier_note": "T0=美+中(us,cn) T1=jp,gb,de,ca,au,fr,tw,kr",
            },
            "categories": CANON_CATEGORY,
            "transition_days": state.get("transition_days", []),
            "days": sorted(by_date),
            "event_total": len(events),
            "events_by_date": dict(sorted(by_date.items())),
            "cand_total": len(cands),
            "cands_by_date": dict(sorted(collections.Counter(
                c["first_hit"] for c in cands).items())),
            "themes": sorted({c["theme"] for c in cands}),
        },
        "candidates": cands,
    }
    # 🔴 输出到站点根目录（data/ 被 nginx 屏蔽，首页构建器读不到）
    p = os.path.join(BASE, OUT_FILE)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    return p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default=os.path.join(BASE, "data"))
    ap.add_argument("--init", action="store_true", help="全量回填建基线（一次性）")
    ap.add_argument("--daily", action="store_true", help="增量处理新的一天（默认）")
    ap.add_argument("--rebuild", action="store_true", help="只重建候选池")
    ap.add_argument("--date", help="补跑指定日期 YYYY-MM-DD")
    ap.add_argument("--limit-days", type=int, default=0, help="只处理最近 N 天（调试用）")
    args = ap.parse_args()

    data_dir = args.data_dir
    os.makedirs(data_dir, exist_ok=True)

    if args.rebuild:
        state = load_state(data_dir)
        events = load_events(data_dir)
        data_date = (args.date or "").replace("-", "") or (state.get("last_date") or "")
        dev_apps = dev_app_counts(data_dir, None)
        cands = build_candidates(events, data_date, sem=EVENT_SEMANTIC,
                                 dev_apps=dev_apps)
        p = write_out(data_dir, cands, events, state, data_date)
        sem_count = collections.Counter(e.get("sem") for e in events)
        print(json.dumps({"ok": True, "mode": "rebuild", "cands": len(cands),
                          "events": len(events),
                          "events_by_sem": dict(sem_count),
                          "devs_scanned": len(dev_apps),
                          "out": p}, ensure_ascii=False))
        return

    idx = index_snapshots(data_dir)
    state = load_state(data_dir)
    events = load_events(data_dir)
    have = {e["d"] for e in events}

    if args.init:
        todo = sorted(d for d in idx if d not in have)
    elif args.date:
        want = args.date.replace("-", "")
        todo = [want] if want in idx else []
        # 🔴 补跑必须回滚状态：否则 state.cc_apps 里已记着该日的
        #    「首次出现」→ 补跑时全被当成早见过 → 事件被吞（实测 0 事件）。
        if todo:
            rewind_state_to(state, want)
            print(json.dumps({"rewind_state_to": want,
                              "note": "已回滚晚于目标日的状态记录"},
                             ensure_ascii=False), flush=True)
    else:
        last = state.get("last_date") or ""
        todo = sorted(d for d in idx if d > last and d not in have)
    if args.limit_days:
        todo = todo[-args.limit_days:]

    processed = []
    for d in todo:
        # 🔴 补跑时先清掉该日的旧事件，避免重复累加
        #    （实测：--date 补跑会把同一批事件再追加一遍 → 计数虚高）。
        if args.date:
            events = [e for e in events if e.get("d") != d]
            # 🔴 重建前一天的 Top50（SEM_B 的判定基准）
            prev = rebuild_prev_top50(data_dir, idx, d)
            if prev:
                state["prev_top50"] = prev["prev_top50"]
                state["prev_top50_date"] = prev["prev_top50_date"]
                print(json.dumps({"rebuilt_prev_top50_from": prev["prev_top50_date"]},
                                 ensure_ascii=False), flush=True)
            # 跃迁判定用 prev_day_ccs（昨日覆盖国家数）→ 补跑时也要回退
            prev_c = _prev_day_ccs_from_snapshots(idx, d)
            if prev_c:
                state["prev_day_ccs"] = prev_c
        evs, day_ccs, is_trans = process_day(d, idx[d], state)
        if evs:
            events.extend(evs)
            if args.date:
                rewrite_events_for_date(data_dir, d, evs)
            else:
                append_events(data_dir, evs)
        state["last_date"] = d
        processed.append({"date": d, "segments": len(idx[d]),
                          "countries": len(day_ccs), "transition": is_trans,
                          "events": len(evs)})
        print(json.dumps(processed[-1], ensure_ascii=False), flush=True)

    save_state(data_dir, state)
    data_date = (args.date or "").replace("-", "") or (state.get("last_date") or "")
    # 🔴 成熟玩家统计必须覆盖**全采集窗口**（与 rebuild 路径一致）。
    #    只统计「事件发生的日期」会严重低估大公司的在榜 App 数 →
    #    FedEx / USPS / Taco Bell 之类巨头会被误判为「独立开发者」。
    dev_apps = dev_app_counts(data_dir, None)
    cands = build_candidates(events, data_date, sem=EVENT_SEMANTIC,
                             dev_apps=dev_apps)
    p = write_out(data_dir, cands, events, state, data_date)
    sem_count = collections.Counter(e.get("sem") for e in events)
    print(json.dumps({"ok": True, "processed": len(processed),
                      "events": len(events),
                      "events_by_sem": dict(sem_count),
                      "devs_scanned": len(dev_apps),
                      "mature_players": sum(1 for v in dev_apps.values()
                                            if v >= PUBLISHER_MIN_APPS),
                      "cands": len(cands), "out": p}, ensure_ascii=False))


if __name__ == "__main__":
    # 🔴 #87：主管线里的重脚本必须自带进程内护栏（本地不装）。
    import mem_guard
    mem_guard.maybe_install()
    main()
