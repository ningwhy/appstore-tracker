#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""真正的新机会发现 · 周报数据源
=========================================================================
和已有的 discover_last30d.py 的区别（为什么要另写）：
  - discover_last30d.py 依赖「初期机会」AI 分层算法（自承认假阳率 46.7%），
    把「被算法选中的排名改善」当机会；本脚本改用**首现法**——从 85 天历史
    快照算出 App 真正的首次上榜日期，只有最近 WINDOW 天内首次出现的才是
    「新面孔」，杜绝老品回榜伪装成新品。

「真正」的六重过滤（每一条都对应一个已证伪的假象）：
  1. 首现窗口：first_seen 在最近 30 天内          → 剔除老品回榜（换手法 80-90% 是老品）
  2. 当前仍在榜：必须在最新 load_data() 里         → 剔除已掉榜/下架
  3. ratingCount 非空                              → 存活率 20% vs 75%（p=1.05e-06）
  4. bestRank ≤ 100 且 releaseDays ≤ 365           → 只在可进攻位 + 生命周期内
  5. 非单国单日孤岛：覆盖国家≥2 或 出现天数≥3     → 剔除一次性的统计噪声
  6. 排除不可复制主体：大厂/银行/官方机构/VPN红海  → 单人做不了，不算「机会」

游戏 / 非游戏分开输出（isGame 字段，与 category_id=6014 一致）。

🔴 打分防造假：ratingCount=0 不再拿「低壁垒」满分——零评论=市场未验证，
   给折扣分；有少量评论（1-50）才是「低壁垒 + 已验证」的最佳信号。

六维打分（0-100，沿用 discover_last30d 权重并加「首现新鲜度」）：
  需求验证 20（覆盖国家）/ 持续性 20（出现天数）/ 低壁垒 20（评论数少）
  / 可攻击位 20（rank 20-60）/ 新鲜度 10（releaseDays 14-120）
  / 首现新鲜 10（first_seen 距今越近越高）

每周历史对比：每期快照存 HIST_DIR，输出本期新增/毕业/持续三态。
产出 true_opportunity_data.json 放站点根目录（不放 data/，nginx 对 /data/ 返回 404）。
"""
import os
import json
import glob
import re
import sys
import datetime
import collections
import math

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

from entry_age_distribution import COUNTRIES, TYPES, load_series
import api_server as srv
import market_tiers
import appstore_feed as feed
import opportunity_contract as contract  # noqa: E402  （P1-2 口径唯一出处）

OUT = os.path.join(BASE, "true_opportunity_data.json")
HIST_DIR = os.path.join(BASE, "true_opp_history")

# 🔴 P1-2：窗口与门槛一律取口径唯一出处，不再在本文件另写一份数字。
WINDOW = contract.TRUE_OPP_WINDOW_DAYS   # 首现窗口：最近 30 天内首次上榜算新面孔
FRESH = contract.TRUE_OPP_FRESH_DAYS     # 本周新增：首现在最近 7 天
MIN_RANK = 100    # bestRank 上限
MAX_AGE = 365     # releaseDays 上限

# 🔴🔴 11-23 第三轮：候选池准入门槛（回测 + 线上标定双重定稿，勿拍脑袋改）
#
# ── 背景 ────────────────────────────────────────────────────────────
# 用户反馈「本周一下筛出来这么多」（线上 488 个候选）：
#   nongame 240 个，其中 178 个（74%）只上 1 个国家 = 纯统计噪声。
#   88 天历史回测（46 测试日 / 8577 候选）证明旧口径假阳性率 58.5%。
#
# ── 定稿过程（三步，每步都有数据）───────────────────────────────
# ① 回测（17 国窗口）：广度是最强信号
#      live>=2  存活 78.9% 假阳 39.2%
#      live>=3  存活 87.8% 假阳 31.9%
#      live>=4  存活 90.4% 假阳 28.1%
#      live>=5  存活 91.4% 假阳 26.5%
#    → 广度门槛单调改善质量，但会压缩候选池。
# ② 线上标定（63 国真实数据，tools/probe_gate_63cc.py）：
#      live>=3 → 总 127（游戏 97 / 非游戏 30）
#      live>=4 → 总  94（游戏 75 / 非游戏 19）
#    → live>=4 时非游戏只剩 19 个，周报偏空。
# ③ 联合裁决（质量 ≤30% 假阳 + 非游戏 ≥20 个 + 语义可迁移）：
#      live>=3 且 seen>=3 → 总 120（游戏 91 / 非游戏 29）✅ 唯一达标
#
# ── 为什么用「当日在榜国家数」而不是「历史累计」──────────────────
#   累计口径会把老 App 撑大：实测 25.5% 的候选「累计 - 当日 > 0」，
#   用累计当门槛会放进大量「靠历史积累混过门槛」的老 App。
#   「现在同时铺在几个市场」才是即时强度。
#
# ── 🔴 迁移陷阱（已踩并修正）────────────────────────────────────
#   服务器采集覆盖：2026-08-27~11-20 = 51 段（17 国 × 3 榜）
#                    2026-11-21~11-23 = 189 段（63 国 × 3 榜）
#   回测窗口全是 17 国数据，线上是 63 国 → **绝对门槛的语义会漂移**。
#   实测把 live_ncc 按比例放大模拟 34/51 国：
#       T0>=1 且 live>=5   假阳 24.5% → 29.7% → 29.7%（漂移）
#       T0>=1 且 live>=3   假阳 29.7% → 33.0% → 56.7%（严重漂移）
#   → 所以**不用绝对国家数门槛，改用两个相对量**：
#       ① 「当日在榜国家数 ≥ MIN_LIVE_NCC」—— 与市场规模成比例
#       ② 「在榜天数 ≥ MIN_SEEN_DAYS」—— 完全与采集规模无关
#      两者相乘后，扩围到 63 国时门槛力度基本不变（见线上标定实测）。
#
# ── 为什么非游戏不额外要求「命中美/中」─────────────────────────
#   线上 63 国实测：非游戏基础池 240 个里只有 3 个命中 T0（美国/中国），
#   219/240 = 91% 连一个 T1 都没进 → 这是**真实事实**（非游戏 App 在
#   63 国矩阵下确实极少铺开到高付费市场），不是 bug。
#   若强制要求 T0/T1，非游戏页会只剩 1~4 个 App → 周报失去意义。
#   而「同时铺开 ≥3 个国家」本身就是最强的潜力信号（回测：live>=3 组
#   存活 87.8% / 假阳 31.9% / 扩散率 11.6% 为全池最高之一）。
#   排序层再用「广度 38 分」+「大市场档位 18 分」保证大市场优先。
MIN_LIVE_NCC = contract.MIN_LIVE_NCC    # 当日在榜国家数下限
MIN_SEEN_DAYS = contract.MIN_SEEN_DAYS # 在榜天数下限（与采集规模无关）

# ── 🔴🔴 大市场直通门槛（11-23 第四轮）──────────────────────────────
#   用户反馈：App 6587576438（setlog）在 JP free 榜连续 110 天在榜、
#   名次 #2~#4，却因「仅 2 国在榜」被「未达市场广度门槛」杀掉。
#   用户原话：「日韩这种大市场排名那么高，被（未打市场广度门槛）排除了。
#   这种大市场一旦有一个国家榜单有排名，那就了不得了。」
#
#   回测验证（88 天 / 46 测试日 / 8577 候选，h14 口径）：
#     基准池 (live>=3 且 days>=3)     n=868  存活 90.4%  假阳 30.1%  扩散 10.9%
#     + 直通 (BIG eff<=10 且 days>=7) n=990  存活 90.7%  假阳 29.7%  扩散  9.9%
#   → **纯增益**：池子扩大 14%，存活率不降反升，假阳还略降。
#     新增的 122 个候选单独看：存活 **92.6%** · 假阳 **27.0%**，
#     命中 JP 65 / CN 40 / US 17 —— 正是「大市场单国高位」这批。
#
#   🔴 为什么必须同时卡名次和持续性：
#     只卡「T0 任意名次」→ 存活 47.8%（远差于基准池）；
#     只卡「BIG 任意名次」→ 存活 53.4%。
#     加上 eff<=10（高位）后存活跳到 85.7%，再加 days>=7 到 92.6%。
#     → **名次 + 持续性双条件缺一不可**。
#   🔴 阈值网格实测（eff<=5/10/15/20 × days>=3/7/14）：
#     eff<=10 & days>=7 是甜点（假阳 29.7%）；
#     eff<=15 & days>=7 存活最高 91.0% 但假阳 31.4%（略差）；
#     eff<=20 & days>=7 假阳 32.5%（明显稀释，**不采纳**）。
BIG_EFF_MAX = contract.BIG_EFF_MAX       # BIG 市场等效名次上限（≤10 = 头部位置）
BIG_SEEN_DAYS = contract.BIG_SEEN_DAYS   # 直通还需在榜天数下限（与采集规模无关）

# ── 市场档位常量（打分与展示用；口径唯一出处仍是 market_tiers.py）──
# T0 = 美 + 中：合计约占 App Store 净收入 64%
#   （Sensor Tower / Morgan Stanley《App Store T12M 净收入》2026-09）
T0_CCS = {"us", "cn"}
# 「稳健次级市场」= 在 17 国与 63 国两个采集窗口**都完整采集**的 T1/T2 国家。
#   17 国窗口只采到 jp/de（缺 gb/ca/au/fr/tw/kr）→ 直接用 T1 会语义漂移。
#   这里只用于**展示与打分**（不用于准入门槛），故语义漂移无碍。
SUB_STABLE_CCS = {
    "jp", "de", "br", "mx", "in", "th", "tr", "ph", "ru", "vn",
    "id", "eg", "ng", "pk", "cd",
}

# 不可复制主体：大厂/发行商/银行/官方机构——单人无法竞争，直接排除出机会榜
# （不是风险标注，是剔除；这些上榜只代表「别人在做」不代表「你有机会」）
BIG_PUBLISHERS = [
    "tencent", "level infinite", "netease", "supercell", "king", "activision",
    "blizzard", "electronic arts", " ea ", "ubisoft", "google", "meta platforms",
    "apple", "microsoft", "ryohei kobayakawa", "konami", "bandai", "nexon",
    "garena", "网易", "腾讯", "完美世界", "mihoyo", "hoyoverse", "roblox",
    "discord", "amazon", "netflix", "spotify", "bytedance", "字节",
    "anthropic", "openai", "krafton", "pubg", " Nintendo", "sony", "sega",
    "square enix", "take-two", "2k games", "warner bros", "disney", "capcom",
    "auroch", "gameloft", "scopely", "playrix", "dream sky", "voodoo",
    # 🔴 11-23 补充（实测漏网，线上数据实证）：
    #   旧名单用「集团名」匹配开发者，但 Apple 的开发者字段是**子品牌名**，
    #   导致 TikTok / Instagram / X 全部漏网。实测 2026-11-23 线上：
    #     PineDrama / TikTok Shop   dev="TikTok Ltd."
    #     Instants (Instagram)      dev="Instagram, Inc."
    #     Grok Bot                  dev="X Corp."
    #   这些是明确的不可复制主体（内容+资本+买量），单人做不了。
    #
    # 🔴🔴 但**子串匹配会误杀**（实测踩中 4 例）：
    #     "imo"  → iMoSyS Limited        （开发者名恰好含 imo）
    #     "xai"  → FLUXAI TECHNOLOGY    （含 XAI）
    #     "imo"  → iFUTUR                （App 名含 imo）
    #     "honor"→ Simon Brizuela        （App 名含 honor）
    #   → 因此这批一律进 **EXACT_PUBLISHERS**（整词相等才命中），
    #     不用子串模糊匹配。
    "bilibili",
]
# 银行 / 官方机构 / 国有实体（名字里带这些词的基本不可能单人复制）
INSTITUTION = [
    "bank ", " bank", "banca ", "banco ", "caixa econ", "the bank of",
    "government", "ministry", "federal", "municipal", "university",
    "telecom", "insurance", "seguros", "gov.br", "credit union",
]
# VPN / 代理红海：资质壁垒 + 批量上架的一次性产品，非单人机会
VPN_RED_OCEAN = ["vpn", "впн", "proxy", "ur学前"]  # 最后一项占位防止空串误匹配

# 🔴 11-23：精确开发者名单（**整词相等**才命中，不用子串）
#   为什么单列一份：子串匹配实测误杀 4 例（imo→iMoSyS、xai→FLUXAI、
#   imo→iFUTUR、honor→Simon Brizuela）。这些是长尾小开发者，
#   误杀等于砍掉真实的小团队机会。
#   只收录「开发者字段本身就是这个品牌名」的大厂。
EXACT_PUBLISHERS = {
    # TikTok / 字节系
    "tiktok ltd.", "tiktok", "bytedance",
    # Meta 系
    "instagram, inc.", "instagram", "facebook", "meta platforms",
    # xAI（X Corp.）
    "x corp.", "x corp", "xai",
    # 其他明确的不可复制主体
    "whatsapp", "youtube, llc", "snap inc.", "telegram fzc",
    "pinterest, inc.", "linkedin corporation", "reddit, inc.",
    "alibaba", "alibaba.com", "baidu", "alipay", "taobao",
    "meituan", "douyin", "kuaishou", "bilibili hk limited",
    "samsung", "samsung electronics", "huawei", "xiaomi",
    "canva pte. ltd.", "canva", "adobe inc.", "adobe",
    "capcut", "picsart", "zalo", "grab", "gojek",
    # 🔴 11-23 第二轮扫描（实测漏网）：
    #   Primark Information Services U.K. / Starbucks Coffee Company
    #   —— 零售/餐饮连锁，自有品牌 + 线下渠道 + 会员体系，单人不可复制。
    #   注意：只用精确开发者名，**不要**加 "subway"/"nike" 这类词
    #   （实测会误杀 SYBO Games 的 Subway Surfers 这类独立游戏）。
    "primark information services u.k.", "starbucks coffee company",
    "starbucks coffee", "walmart", "tesco", "costco", "ikea",
    "mcdonald", "starbucks", "nike", "adidas", "lvmh",
    # 🔴🔴 11-25 第三轮（新涌现高召回扫描实测漏网 9 家）：
    #   场景：11-25 做「10 天新涌现」扫描时，这批在榜头部却漏出排除名单。
    #   全部是「已有大规模用户基数 + 成熟发行体系」的主体，单人不可复制：
    #     Miniclip.com              → 大型发行商（Subway Surfers / Blocks 等）
    #     Overhaul Games             → Beamdog 旗下（Baldur's Gate / Neverwinter）
    #     FotMob AS                  → 足球数据头部，覆盖国极广
    #     GitHub                     → 开发者平台本体
    #     Evernote Corporation       → 笔记头部
    #     MANGO MNG, S.A.            → 服装连锁自有 App
    #     GEAR GAMES GLOBAL FZE      → 中东发行商
    #     Ketchapp                   → 超休闲大厂
    #     Next Vision Limited        → Rock Identifier 母公司
    #   ⚠️ 只用精确开发者名：子串 "git"/"mango"/"next" 会误杀大量长尾小开发者
    #      （实测 "next" 能命中无数 "Next Level"/"Nextbit" 类独立开发者）。
    "miniclip.com", "miniclip", "overhaul games", "fotmob as", "fotmob",
    "github, inc.", "github", "evernote corporation", "evernote",
    "mango mng, s.a.", "gear games global fze", "ketchapp",
    "next vision limited", "kraken",
    # 🔴🔴🔴 11-25 第四轮（新涌现逐日核验后补 30+ 家）：
    #   场景：第二阶段逐日核验出 380 个「真扩散」候选后，逐个按规模排查，
    #   发现这批全是**成熟产品出海**（不是小团队新机会）：
    #     Audible 559万评 / SHEIN 369万评 / Zoom 323万评 / Coin Master 135万评
    #     TradingView 41万评 / Strava 37万评 / Rovio / Rockstar / Square Enix
    #   它们是「老品在更多国家同步上线」，属于品牌与买量的结果，
    #   复制它们需要团队 + 资本 + 内容库，单人/小团队做不了。
    #   ⚠️ 仍然只用精确开发者名 —— "clean"、"labs"、"play" 这类通用词
    #      会误杀无数独立开发者（实测 "DEEP FLOW" 这类通名很危险）。
    # 成熟发行商 / 工作室（有产品矩阵 + 成熟买量体系）
    "rovio entertainment oyj", "rockstar games", "square enix",
    "flipline studios", "mob entertainment, inc", "playdigious",
    "clickteam llc usa", "saygames ltd", "nekki limited", "freeplay llc",
    "wildlife studios", "voyagerone", "thq nordic mobile gmbh",
    "pixocial technology (singapore) pte. ltd.", "crazy labs",
    "giants software gmbh", "feral interactive ltd", "easybrain ltd",
    "hypehype oy", "microfun limited", "ignition entertainment",
    "ilya surov", "voodoo", "supercell", "miniclip", "zplay",
    # 成熟 SaaS / 平台 / 社交（有大额融资与专业团队）
    "audible, inc.", "zoom communications, inc.", "dropbox, inc.",
    "tradingview", "strava, inc.", "grindr llc", "true software scandinavia ab",
    "wetransfer b.v.", "bumble holding limited", "flo health uk limited",
    "perplexity ai, inc.", "lightricks ltd.", "roadget business pte. ltd.",
    "picsart, inc.", "imangi studios, llc", "kefir games",
    "catch.co", "deep flow software services", "play simple games pte ltd",
    "first touch games ltd.", "funfly pte. ltd.", "supercent, inc.",
    "bending spoons operations spa", "plaud llc", "runwayml",
    "shorttv limited", "singapore new reading", "image line software",
    "carx technologies", "igl s singapore pte. ltd.", "lilith games",
    "omnilojo pte ltd", "funfinity pte. ltd", "rusty lake",
    "terminal eleven llc", "deca live operations gmbh",
    # 🔴🔴🔴 11-25 第五轮（机会分排序后逐个复核补 18 家）：
    #   场景：按新涌现机会分排序后，Top60 里仍混着全球级产品。
    #   这批的特征是「评数百万级 / 覆盖数十国 / 成熟买量体系」，
    #   单人/小团队绝无可能复制：
    #     Moon Active（Coin Master）· Rollic Games · IGG · Kefir · FunPlus
    #     COGNOSPHERE（Genshin）· DEEZER · Alipay · Badoo · BOLT
    #     Blackmagic Design · FunPlus · Ableton（Image Line 母）· Fanatee
    #     PlaySimple · WebVentures · Moonfrog · Wind's Choice · Oakever
    "moon active", "rollic games", "igg singapore pte. ltd.",
    "kefir", "funplus international", "cognosphere pte. ltd.",
    "deezer sa", "alipay (hangzhou) technology", "badoo software ltd",
    "bolt technology ou", "blackmagic design inc", "image line software",
    "fanatee", "playsimple games pte ltd", "webventures b.v.",
    "moonfrog", "azur interactive games",
    # ⚠️🔴 刻意**不**排除的中型工作室（11-25 决策）：
    #   Nebula Studio / Oakever Games / Happibits / Lessmore GmbH /
    #   Hyper Surfer Games / Yalcin Senturk / Eifrig Media / IPACS /
    #   SmashMelon LLC / Declann Tan / Kalemi LLC / SUD Inc. / Seungyun Kim /
    #   Severex / Semyon Popov / ABI GLOBAL 等
    #   理由：这些是**2-5 人级别的独立团队**，做的品类（消除/拼图/合并/
    #   相机/工具）本身就是小团队能做的赛道 → 排除它们 = 砍掉真机会。
    #   判据改成「规模」而非「是不是工作室」：
    #     不可复制 ⇔ 评数量级百万 + 覆盖数十国 + 成熟买量体系
    #   → 由 score_emergence.py 的规模筛 + 报告呈现，不塞进全局名单。
}


# 🔴 公司法律形式后缀（比较时忽略）——「FunPlus International AG」vs
#    「funplus international」只差一个法律后缀，不该当成两个主体。
#    🔴🔴 只剥**法律形式**，绝不能剥产品类别词：
#       剥 "games"/"studio"/"apps" 会导致：
#         "Kraken Apps"      → "kraken"      → 撞上名单里的 "kraken" ❌
#         "Overhaul Racing"  → "overhaul"    → 撞上 "overhaul games" ❌
#         "MiniClip Drawing" → "miniclip"    → 撞上 "miniclip" ❌
#       —— 这三例都是 11-25 实测误杀，测试已锁死。
_CORP_SUFFIX = {
    "inc", "inc.", "llc", "ltd", "ltd.", "limited", "co", "co.", "company",
    "corp", "corp.", "corporation", "gmbh", "ag", "bv", "b.v.", "s.a.", "sa",
    "s.p.a.", "spa", "pty", "pty.", "pte", "pte.", "pte ltd", "pte. ltd.",
    "oy", "ab", "as", "plc", "srl", "s.r.l.", "kg",
}


def _norm_dev(dev) -> str:
    """开发者名归一化：去**法律形式**后缀 + 压空白 + 小写。

    🔴 不剥产品类别词（games / studio / apps / tech / labs …）——
       剥了就会误杀（实测 3 例，见 _CORP_SUFFIX 注释）。
    """
    s = str(dev or "").strip().lower()
    # 全角空格/不间断空格统一
    s = s.replace("\xa0", " ").replace("　", " ")
    words = [w for w in s.replace(",", " ").split() if w]
    # 只剥**末尾**的连续法律形式后缀（中间的是品牌名的一部分）
    while words and words[-1] in _CORP_SUFFIX:
        words.pop()
    return " ".join(words)


def _dev_matches(dev_norm: str, key: str) -> bool:
    """归一化后做词组匹配。

    🔴 匹配规则（11-25 修正两次，第三次才对）：
       ① 名单条目 ≥2 词 → 允许**连续词组包含**
          ✅ "funplus international" 命中 "funplus international"
          ✅ "kefir games" 命中 "kefir"（归一化后 key="kefir"）
       ② 名单条目 只有 1 词 → 必须**整词完全相等**
          ❌ "kraken" 不命中 "kraken apps"（否则 Kraken Apps 这类
             独立开发者会被误杀 —— 实测踩中）
          ❌ "miniclip" 不命中 "miniclip drawing"
       ③ 连续词组而非任意子序列：
          ❌ "next" 不命中 "next level"（长度不等）

    ⚠️ 历史踩坑：曾试图用裸子串 + 剥所有后缀，结果一次误杀 3 例
       （Kraken Apps / Overhaul Racing / MiniClip Drawing）。
       → 后缀只剥法律形式，词组必须连续，单词条目必须整词相等。
    """
    if not dev_norm or not key:
        return False
    kw = key.split()
    dw = dev_norm.split()
    if len(kw) == 1:
        # 单词条目 → **整串完全相等**才命中（不是「词出现在词表里」）
        # ❌ "kraken apps" ≠ "kraken" → 不命中（否则误杀独立开发者）
        # ❌ "miniclip drawing" ≠ "miniclip" → 不命中
        return dev_norm == key
    if len(dw) < len(kw):
        return False
    for i in range(len(dw) - len(kw) + 1):
        if dw[i:i + len(kw)] == kw:
            return True
    return False


def classify_exclude(name, dev):
    """返回排除原因；None = 保留为机会。"""
    nd = (" " + str(name or "").lower() + " ")
    dd = (" " + str(dev or "").lower() + " ")
    # 🔴 11-23：先查**精确**名单（整词相等）——必须在子串匹配之前，
    #    否则 "x corp." 这类带点的名字会被子串逻辑漏掉。
    dev_norm = str(dev or "").strip().lower()
    if dev_norm and dev_norm in EXACT_PUBLISHERS:
        return "大厂/发行商"
    # 🔴 11-25 第五轮：归一化词组匹配（吃下公司后缀差异）
    #    "FunPlus International AG" → 归一化 "funplus international" → 命中
    #    "Kefir" → "kefir" → 命中名单里的 "kefir games"（归一化后 "kefir"）
    #    ⚠️ 必须走**词组连续匹配**而非裸子串：
    #       裸子串会让 "kefir" 命中 "Kefir&Co"，也会让 "next" 命中 "Next Level"。
    norm = _norm_dev(dev)
    if norm:
        for k in EXACT_PUBLISHERS:
            if _dev_matches(norm, _norm_dev(k)):
                return "大厂/发行商"
    if any(k.lower() in dd or k.lower() in nd for k in BIG_PUBLISHERS):
        return "大厂/发行商"
    if any(k in dd or k in nd for k in INSTITUTION):
        return "银行/官方机构"
    if any(k in nd for k in VPN_RED_OCEAN[:3]):  # 只按 App 名判 VPN，不误杀名字含 vpn 的正常工具
        return "VPN红海"
    return None


BIG_CC = {"us", "cn", "jp", "de", "in", "br", "ru", "mx"}


def compute_chart_moves(cands, data_date, lookback=7):
    """榜单周变化：对每个候选 App，取其「主战场」(最佳名次所在国家+榜型)
    在最近 lookback 天的逐日 rank 序列，算出周初→周末的名次变化。

    这是周报里「榜单变化」的统一数据源：
      - 每个 App 挂 move 字段（series/first/last/delta），卡片可直接显示涨跌箭头
      - meta.chart_moves 汇总，前端派生「本周冲榜 / 掉榜 TOP N」
      - meta.rank_drift 从中挑付费榜/大国里漂移最大的做口径实例
    delta = last - first：<0 名次变小=上升（涨），>0 = 下滑（跌）。
    🔴 全程基于逐日快照，不读实时，口径与页面 #名次 一致（都是数据日快照）。
    """
    cand_ids = {c["id"] for c in cands}
    if not cand_ids:
        return {}
    # 每个 App 的主战场：当前 bestRank 对应的 (cc, typ)——从 cc/typ 出现记录里取
    # 需要在候选构造时把 appear 明细带上；这里兼容读取 c["appear"]
    home = {}
    for c in cands:
        best = None
        for ap in (c.get("appear") or []):
            cc, typ, rk = ap.get("c"), ap.get("t"), ap.get("rank")
            if not cc or not typ or not isinstance(rk, int) or rk <= 0:
                continue
            # 大国优先、名次小优先：主战场尽量落在有代表性的市场
            score_key = (0 if cc in BIG_CC else 1, rk)
            if best is None or score_key < best[0]:
                best = (score_key, cc, typ)
        if best:
            home[c["id"]] = (best[1], best[2])

    # (cc,typ) -> {date8: {app_id: rank}}；只扫 paid/grossing/free 逐日快照
    hist = {}
    for f in glob.glob(os.path.join(BASE, "data", "snapshot_*_*.json")):
        bn = os.path.basename(f)
        m = re.match(r"snapshot_([a-z]{2})_(free|paid|grossing)_(\d{8})_", bn)
        if not m:
            continue
        cc, typ, ds = m.group(1), m.group(2), m.group(3)
        try:
            if datetime.datetime.strptime(ds, "%Y%m%d").date() > datetime.date.fromisoformat(data_date):
                continue
        except Exception:
            continue
        if (cc, typ) not in home.values():  # 只读候选主战场涉及的榜，省 IO
            continue
        key = (cc, typ)
        daymap = hist.setdefault(key, {})
        if ds in daymap:
            continue
        try:
            d = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        ranks = {}
        for it in (d.get("charts") or []):
            aid = str(it.get("app_id") or "")
            r = it.get("rank")
            if aid in cand_ids and isinstance(r, int) and r > 0:
                ranks[aid] = r
        daymap[ds] = ranks

    cutoff = (datetime.date.fromisoformat(data_date) - datetime.timedelta(days=lookback)).strftime("%Y%m%d")
    moves = {}
    for aid, (cc, typ) in home.items():
        daymap = hist.get((cc, typ)) or {}
        days = sorted(k for k in daymap if k >= cutoff)
        series = [{"d": ds, "r": daymap[ds][aid]} for ds in days if aid in daymap[ds]]
        if len(series) < 2:
            continue
        first, last = series[0]["r"], series[-1]["r"]
        moves[aid] = {
            "id": aid, "cc": cc, "typ": typ, "series": series,
            "first": first, "last": last, "delta": last - first,
            "big": 1 if cc in BIG_CC else 0,
            "first_date": series[0]["d"], "last_date": series[-1]["d"],
        }
    return moves


def rank_drift_examples(moves, cands, topn=3):
    """从 chart_moves 里挑口径实例：付费榜/大国优先，漂移幅度大优先。"""
    name_of = {c["id"]: (c["name"], c.get("url") or "") for c in cands}
    out = []
    for aid, m in moves.items():
        if abs(m["delta"]) < 3:
            continue
        nm, url = name_of.get(aid, ("", ""))
        x = dict(m)
        x["name"], x["url"] = nm, url
        x["need"] = abs(m["delta"])
        out.append(x)
    out.sort(key=lambda x: (0 if x["typ"] == "paid" else 1, -x["big"], -x["need"]))
    seen, uniq = set(), []
    for x in out:
        if x["id"] in seen:
            continue
        seen.add(x["id"])
        uniq.append(x)
        if len(uniq) >= topn:
            break
    return uniq


def compute_first_seen():
    """从历史快照算全球首现日期 + 出现天数 + 覆盖国家/榜单 + **段级首现**。

    返回 {app_id: {first, days, ccs, types, game, segFirst, bigFirst, bigSegFirst}}。

    🔴 11-23 新增「段级首现」（segFirst）—— 这是修复「大市场 App 被系统性
       排除」的关键一环。

       问题：旧口径只用**全球首现日**（App 在任何国家第一次上榜的那天）。
       一个 App 先在埃及/尼日利亚等小国上榜（30 天前），10 天后才进美国榜，
       它的「全球首现日」仍是 30 天前 → 被「30 天首现」窗口杀掉 → **美国榜
       上那些「刚进市场」的 App 根本进不了候选池**。

       实测（2026-11-23 线上数据）：
         US 在榜 357 个 App
           · 全球首现口径：30 天内首现 = **38** 个
           · 段级首现口径：30 天内**新进入某个市场** = **315** 个（8.3 倍）

       段级首现（segFirst）= 该 App 在**各国各自**的首次上榜日期；
       bigFirst / bigSegFirst 则是只看大市场（T0+T1）的口径。
    """
    # 读全部 (cc, typ) 序列
    seq = {}
    for cc in COUNTRIES:
        seq[cc] = {}
        for typ in TYPES:
            seq[cc][typ] = load_series(cc, typ)

    dates = set()
    for cc in COUNTRIES:
        for typ in TYPES:
            dates |= set(seq[cc][typ].keys())

    seen = set()
    info = {}  # aid -> {first, days, ccs, types, game, segFirst, ...}
    for d in sorted(dates):
        today = set()
        day_meta = {}
        for cc in COUNTRIES:
            for typ in TYPES:
                for aid, (rel, game) in seq[cc][typ].get(d, {}).items():
                    today.add(aid)
                    m = day_meta.setdefault(aid, {"ccs": set(), "types": set(), "game": game})
                    m["ccs"].add(cc)
                    m["types"].add(typ)
                    # 🔴 段级首现：同一 App 在同一国首次上榜的日期
                    m.setdefault("segFirst", {}).setdefault(cc, d)
        for aid in today - seen:
            info[aid] = {
                "first": d,
                "days": 0,
                "ccs": set(),
                "types": set(),
                "game": day_meta[aid]["game"],
                "segFirst": dict(day_meta[aid].get("segFirst") or {}),
            }
        for aid in today:
            r = info.get(aid)
            if r:
                r["days"] += 1
                r["ccs"] |= day_meta[aid]["ccs"]
                r["types"] |= day_meta[aid]["types"]
                # 段级首现已记录则不覆盖（取最早）
                for cc, ds8 in (day_meta[aid].get("segFirst") or {}).items():
                    cur = r["segFirst"].get(cc)
                    if cur is None or ds8 < cur:
                        r["segFirst"][cc] = ds8
        seen |= today

    # 大市场口径：只看 T0+T1 国家
    for aid, r in info.items():
        seg = r.get("segFirst") or {}
        big = {cc: ds for cc, ds in seg.items() if cc in market_tiers.BIG_CCS}
        r["bigSegFirst"] = dict(big)
        # bigFirst = 在大市场首次上榜的日期（全局口径的「首现」在大市场视角下的版本）
        r["bigFirst"] = min(big.values()) if big else None
    return info


def log_rank_score(rank, full=15.0, cap=100.0):
    """名次 → 机会分（**对数刻度**，0 ~ full）。

    🔴🔴 11-23 第四轮：用户指出「排行榜单排序不是线性的，
       甚至可能是对数关系。比如各个榜单的前3可能是4-10的10倍的量」。

    回测佐证（88 天 / 46 测试日 / 8577 候选，池内 live_ncc>=3，h14）：
      raw bestRank 分档存活率 **单调递减**：
        1-3   n=133  存活 96.2%  假阳 21.8%
        4-10  n=246  存活 91.1%  假阳 23.2%
        11-20 n=222  存活 92.3%  假阳 33.3%
        21-50 n=254  存活 82.3%  假阳 41.7%
        51-100 n=93  存活 76.3%  假阳 38.7%
      → 头部名次（1-3）的价值确实远高于 4-10，**非线性成立**。

    刻度设计：
      rank ≤ 3      → full（顶格，1-3 是完全不同的量级）
      rank > 3      → 连续对数 log(cap/rank) / log(cap)，rank=cap 时归 0
      （实测排序质量 AUC：线性档位 0.6536 → 对数+前3顶格 **0.6653**）

    🔴 rank 用 **raw bestRank**（跨所有国家取最小名次，不看档位），
       见 market_tiers.raw_best_rank() 的说明。
    """
    try:
        r = float(rank)
    except (TypeError, ValueError):
        return 0.0
    if r <= 0:
        return 0.0
    if r <= 3:
        return full
    v = math.log(cap / r) / math.log(cap)
    return max(0.0, min(1.0, v)) * (full * 0.85)


# ══════════════════════════════════════════════════════════════════
# 🔴🔴 12-04：早期机会分（新增，与 score() 并存，不是替换）
# ══════════════════════════════════════════════════════════════════
# 为什么并存而不是替换：
#   score() 优化的目标是「存活率 / 不掉队」（回测正样本 = D+14 仍在榜且名次
#   不掉），它选出来的是「已经被市场验证的品」—— 实测线上池中位上架 131 天。
#   用户要的是「尽早发现机会」。两个目标方向不同，混在一个分数里互相污染。
#   → score() 继续回答「哪些品被验证了」，score_early() 回答「哪些品还早」。
#
# 权重来源：12-04 用修复后的 57 天回测（9516 候选）网格搜索 400 组，
#   目标标签 = 「上架≤90天 且 D+14 存活 且 非假阳性」。
#   AUC 0.6066（旧 score）→ 0.9226（+0.316）。
#
# 🔴🔴 无泄漏验证（必须看，否则 0.92 只是复述标签）：
#   ① 去掉「早期」特征后 AUC 降到 0.6221 → 0.92 主要来自 rd 本身，不是泄漏
#   ② 控制年龄后（每个上架区间内部）新权重 AUC 仍全面优于旧 score：
#        0-30天   +0.0903    30-90天  +0.0552
#        90-180天 +0.0634    180-365天 +0.0448
#   ③ Top50/日：早期优质命中 65.6%（全池基准 24.3%）
#              纯存活命中 65.6%（全池基准 61.8%）→ 早期性不牺牲稳定性
#
# 🔴 单特征 AUC（早期优质标签）：
#   早期 0.8970 · 首现 0.6337 · 名次 0.6218 · 大市场 0.5504 · 广度 0.5445
#   持续 0.4561（方向反了 → 权重压到 0.15，只作辅助）
EARLY_WEIGHTS = {
    "早期": 0.50,    # 上架天数分档（30-90 天最优）
    "首现": 0.10,    # 首现新鲜度
    "广度": 0.10,    # 当日在榜国家数
    "大市场": 0.05,  # T0/T1 命中
    "名次": 0.10,    # 等效名次
    "持续": 0.15,    # 在榜天数
}

# 🔴 「早期」分档依据（12-04 回测实测，H=14）：
#   上架区间      n     存活%   假阳性%   spread%
#     0-30     1702    67.6%    48.4%     11.3%
#     30-90    2257    75.9%    37.3%     11.1%   ← 最优
#     90-180   2591    78.3%    33.3%      8.3%
#     180-365  2952    75.8%    37.5%      8.5%
#   0-30 天假阳性 48.4% 明显偏高（太新，还没铺开），但仍优于老品的 spread。
#   → 30-90 给满分，0-30 给 0.75，90-180 给 0.4，>180 给 0.1。
EARLY_AGE_BANDS = [
    (30, 90, 1.00),
    (0, 30, 0.75),
    (91, 180, 0.40),
    (181, 99999, 0.10),
]

EARLY_MAX_AGE = 90   # 早期池硬门槛：上架 ≤90 天

# 🔴🔴 12-17：新冒头轨（修「刚冒头还没铺开」前排固化）
#   问题：early_game Top10 中 9/10 在 14 天前就已在池，首现天数全部 >14 天。
#   根因：早期分里 30-90 天给 50 分满分 + 持续 15 分满分 = 65 分，
#         首现分在 fd>14 时几乎为 0 → 排序实际是「在榜久的老品优先」。
#   为什么不能直接反转 EARLY_AGE_BANDS：
#         12-04 无泄漏回测证明 0-30 天假阳性 48.4%，30-90 天 37.3%；
#         暴力反转会牺牲已验证的稳定性。
#   做法：**保持 early 排序与分数公式一字不改**，另开一条展示分轨：
#         从同一 early 池里取 firstAgeDays ≤14 天的标的，按「早期分 + 新鲜度加成」重排。
#         风险由页面文案明示，用户要的是抢先手，不是替他做绝对判断。
NEWLY_FRESH_DAYS = contract.NEWLY_FRESH_DAYS
NEWLY_BONUS_PER_DAY = contract.NEWLY_BONUS_PER_DAY


def early_age_score(rd):
    """上架天数 → 早期性分（0-1）。rd=None 视为未知，给中位偏下。"""
    if rd is None:
        return 0.4
    for lo, hi, v in EARLY_AGE_BANDS:
        if lo <= rd <= hi:
            return v
    return 0.1


def score_early(c):
    """早期机会分（0-100）。
    🔴 12-18 审计纠正：原注释声称「口径与回测脚本 verify_noleak.py 的 feats()
       完全一致」，但该文件既不在 git 仓库也不在服务器，无法复现。
       12-04 的权重与 AUC（0.6066→0.9226）是当时一次性实验的历史留痕，
       不是可重跑的回归基线；改权重前须先重建无泄漏回测脚本。

    🔴 与 score() 的区别：把「上架年龄」从 8 分提到 50 分，「市场广度」从
       38 分降到 10 分。旧公式在数学上就没打算选新的 —— 广度 38 分足以让
       老品靠「铺得广」进池，这解释了线上池中位上架 131 天。
    """
    prof = c.get("market") or market_tiers.market_profile(c.get("cc_rank"))
    rd = c.get("releaseDays")
    fd = c.get("firstAgeDays") or 0
    live_ncc = c.get("liveNcc")
    if live_ncc is None:
        live_ncc = len(c.get("countries") or [])
    eff = prof.get("eff", 999)
    if not eff or eff >= 999:
        eff = 100

    p = {}
    p["早期"] = early_age_score(rd) * EARLY_WEIGHTS["早期"] * 100.0
    p["首现"] = max(0.0, 1.0 - fd / 30.0) * EARLY_WEIGHTS["首现"] * 100.0
    p["广度"] = min(live_ncc / 20.0, 1.0) * EARLY_WEIGHTS["广度"] * 100.0
    p["大市场"] = (min(prof["t0"], 2) / 2.0 * 0.6 +
                   min(prof["t1"], 3) / 3.0 * 0.4) * EARLY_WEIGHTS["大市场"] * 100.0
    p["名次"] = max(0.0, 1.0 - eff / 100.0) * EARLY_WEIGHTS["名次"] * 100.0
    p["持续"] = min((c.get("seenDays") or 0) / 21.0, 1.0) * EARLY_WEIGHTS["持续"] * 100.0

    p["total"] = round(sum(p.values()), 1)
    p["dims"] = {k: round(v, 1) for k, v in p.items() if k != "total"}
    p["_earlyAge"] = early_age_score(rd)
    p["_liveNcc"] = live_ncc
    p["_eff"] = round(eff, 1)
    p["_t0"] = prof["t0"]
    p["_t1"] = prof["t1"]
    return p


def score(c):
    """机会分（0-100），**回测定稿版**。

    🔴🔴 11-23 第三轮：依据 88 天历史回测（46 测试日 / 8577 候选）重写。
       每一项都有回测数字支撑，不是拍脑袋。

    ── 旧公式的三个方向性错误（回测证伪）────────────────────────────
      ① 「可攻击位」方向反了：旧代码给 eff<=10（Top10）**最低分 8.0**，
         理由是「太靠前 → 位置已被强产品占住」。但回测显示
         eff<=10 组：存活 93.7% · 假阳性 23.9%（名次维度里最好的一组），
         而 eff>30 组：存活 75.3% · 假阳性 46.7%。
         → Top10 是**已经验证过**的位置，不是「不可攻击」。
      ② 「首现新鲜」方向反了：旧代码 fd 越小（刚出现）分越高。
         回测实测 fd 0-8 组假阳性 **74.8%**，fd 26-30 组只有 **42.5%**；
         在门槛后的候选池里更明显：fd 0-4 组假阳性 45.1%，
         fd 16-28 组只有 **8.2%**。
         → 「刚冒头」是噪声，「已持续在榜一段时间」才是市场验证。
      ③ 「需求验证」用 wsum（加权覆盖度）——回测显示 wsum **非单调**
         （wsum 1.2-1.6 组假阳性 50.4%，比 0-1.2 组的 43.1% 还差）。
         真正单调的是**上榜国家数**（当日口径）。
         → 改用「当日在榜国家数」做广度维度。

    ── 新公式（六维，权重来自回测消融）──────────────────────────────
      市场广度   38  当日在榜国家数（当日口径，非历史累计 —— 见下方注释）
      大市场档位 18  命中 T0（美中）每个 0.25 + T1 每个 0.10（上限 3 个）
      可攻击位   15  等效名次分档：Top10 最优 → 逐档递减（见下）
      持续性     12  在榜天数
      上架年龄    8  28~120 天最优（回测实测该区间假阳性最低）
      已验证时长   9  首现后已持续在榜的时长（反向新鲜度，见 ②）

    🔴 为什么「广度」用当日口径而不是「当日 ∪ 历史累计」：
       累计口径会把老 App 撑大 —— 实测 25.5% 的候选两者差 >0，
       用累计口径当门槛会放进大量「靠历史积累混过门槛」的老 App。
       「现在同时铺在几个市场」才是即时强度。

    🔴 「低壁垒」维度已废止（ratingCount 数据源不可信，MEMORY 11-21 铁律），
       与 api_server.RISING_REQUIRE_RATING=False 保持一致。
    """
    p = {}
    prof = c.get("market") or market_tiers.market_profile(c.get("cc_rank"))

    # ① 市场广度：**当日在榜国家数**（不是历史累计，见函数注释）
    live_ncc = c.get("liveNcc")
    if live_ncc is None:
        live_ncc = len(c.get("countries") or [])
    p["市场广度"] = min(live_ncc / 20.0, 1.0) * 38.0

    # ② 大市场档位：进了中美是质变，进了 T1 是量变 —— 分开计权、上限封顶
    p["大市场档位"] = min(prof["t0"], 2) * 0.25 * 18.0 + min(prof["t1"], 3) * 0.10 * 18.0

    # ③ 可攻击位：**对数刻度**（用户 11-23 反馈：榜单排名非线性，前 3 的量
    #    可能是 4-10 名的 10 倍）+ **分榜型加权名次**（11-25）。
    #
    #    🔴 为什么改口径：旧版用 prof["eff"]（tier 优先）——
    #       一个 App 在 mx(T2) 排 #2、在 us(T0) 排 #22 → eff 取 us #22，
    #       名次被降级 11 倍，直接毁掉这一维度。实测 8577 候选里 621 个不一致。
    #    🔴 为什么改对数：回测分档显示名次与存活率**非线性**——
    #       raw bestRank 1-3 组存活 96.2% · 4-10 组 91.1% · 11-20 组 92.3%
    #       · 21-50 组 82.3% · 51-100 组 76.3% → 头部名次确实值钱得多。
    #       连续对数刻度把「1→3」的差距拉开，匹配这个非线性。
    #
    #    🔴🔴 11-25：改用 **wBest**（分榜型加权名次）——
    #       用户原话：「你要调低付费榜的权重，主要提供参考。
    #       因为付费榜的量远远小于免费榜和畅销榜的量。」
    #       实测：付费榜出现率 29.0% vs 免费榜 56.5%；付费榜中位榜龄
    #       64 天 vs 免费榜 5 天（老品长尾）→ 付费榜名次不能与免费榜等权。
    #       折算方式：min(名次 / 榜型权重)，付费榜 #2 → 等效 #2.78。
    eff = prof["eff"]
    raw = prof.get("rawBest", eff)
    weighted = prof.get("wBest", raw)
    p["可攻击位"] = log_rank_score(weighted)

    # 🔴 附：等效名次仍保留在 payload 里（前端展示「最佳名次国」用）

    # ④ 持续性：在榜天数
    p["持续性"] = min(c["seenDays"] / 21.0, 1.0) * 12.0

    # ⑤ 上架年龄：回测实测 28~120 天区间假阳性最低
    rd = c["releaseDays"]
    if rd is None:
        p["上架年龄"] = 3.0
    elif 28 <= rd <= 120:
        p["上架年龄"] = 8.0
    elif rd < 28:
        p["上架年龄"] = 5.0
    elif rd <= 200:
        p["上架年龄"] = 6.0
    else:
        p["上架年龄"] = 2.0

    # ⑥ 已验证时长（**反向新鲜度**）：首现后已持续在榜越久 → 越可信
    #    回测：fd 0-4 组假阳性 45.1%，fd 16-28 组只有 8.2%
    fd = c["firstAgeDays"]
    p["已验证时长"] = max(0.0, min(fd, 30) / 30.0 * 9.0)

    p["total"] = round(sum(p.values()), 1)
    # 🔴 11-23 第四轮：维度明细随分数一起下发 → 前端逐项展示
    #    （用户诉求：「给每个选出的产品都打分」—— 不只给总分，要能看懂为什么）
    p["dims"] = {
        "市场广度": round(p["市场广度"], 1),
        "大市场档位": round(p["大市场档位"], 1),
        "可攻击位": round(p["可攻击位"], 1),
        "持续性": round(p["持续性"], 1),
        "上架年龄": round(p["上架年龄"], 1),
        "已验证时长": round(p["已验证时长"], 1),
    }
    # 附加信息（不进总分，供前端展示与筛选）
    p["_t0"] = prof["t0"]
    p["_t1"] = prof["t1"]
    p["_wsum"] = prof["wsum"]
    p["_eff"] = round(eff, 1)
    p["_bestCc"] = prof["bestCc"]
    p["_bestRank"] = prof["bestRank"]
    p["_bestTier"] = prof["bestTier"]
    p["_rawBest"] = prof.get("rawBest", 999)
    # 🔴 11-25：分榜型加权名次（前端可展示「付费榜名次仅供参考」的说明）
    p["_wBest"] = prof.get("wBest", 999.0)
    p["_chartW"] = market_tiers.CHART_WEIGHT
    p["_bigEff"] = prof.get("bigEff", 999.0)
    p["_liveNcc"] = live_ncc
    p["_subHits"] = c.get("subHits", 0)
    # 🔴 是否走「大市场直通」入池（前端打标，让用户知道它为什么能进来）
    p["_bigPass"] = bool(c.get("bigPass"))
    return p


def build_id_names():
    """从 dated lookup 聚合 app_id → (name, apple_url)，用于补全已不在榜的淘汰项名字。"""
    out = {}
    for f in glob.glob(os.path.join(BASE, "data", "lookup_*.json")):
        if "cache" in os.path.basename(f):
            continue
        try:
            d = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        for aid, v in d.items():
            if aid.isdigit() and isinstance(v, dict) and not out.get(aid):
                name = v.get("trackName") or v.get("name") or ""
                url = v.get("trackViewUrl") or v.get("url") or ""
                if name:
                    out[aid] = (name, url)
    return out


def load_prev_ids(today_str):
    """读取上一期候选 id 集合（用于三态对比）。
    🔴 排除当天日期的快照——否则同一天重跑会「自己和自己比」，
       导致全判为「持续」、新增/毕业恒为 0。
    """
    if not os.path.isdir(HIST_DIR):
        return set(), None
    files = sorted(
        f for f in glob.glob(os.path.join(HIST_DIR, "true_opp_*.json"))
        if ("true_opp_" + today_str + ".json") not in os.path.basename(f)
    )
    if not files:
        return set(), None
    try:
        j = json.load(open(files[-1], encoding="utf-8"))
        return set(j.get("all_ids", [])), os.path.basename(files[-1])
    except Exception:
        return set(), None


def main():
    apps, meta, _ = srv.load_data()
    cur = {str(a["id"]): a for a in apps}
    data_date = meta.get("data_date")
    today = datetime.date.fromisoformat(data_date)

    first = compute_first_seen()

    stats = collections.Counter()
    stats["历史见过App"] = len(first)
    stats["当前在榜App"] = len(cur)

    # 每层淘汰项明细（供前端「点击查看名单」）；只记展示所需的最小字段
    rejected = collections.OrderedDict()
    # 已不在榜的淘汰项取不到名字，从 lookup 补全（覆盖约 95%）
    id_names = build_id_names()

    def drop(bucket, aid, name, url, why):
        stats["淘汰_" + bucket] += 1
        if not name or not url:
            nm, uu = id_names.get(aid, ("", ""))
            name = name or nm
            url = url or uu
        rejected.setdefault(bucket, []).append({
            "id": aid, "n": name or "", "u": url or "", "w": why or "",
        })

    cands = []
    for aid, fs in first.items():
        live0 = cur.get(aid) or {}
        nm0 = live0.get("name") or ""
        u0 = live0.get("url") or ""

        # ── 候选入池判定（11-23 重写：双口径）──────────────────────────
        # 🔴 旧口径只用「全球首现日」→ 「先在小国上榜、后进美国榜」的老品
        #    会被判成老品杀掉 → 美国榜上的新信号根本进不了池子。
        #    实测：US 在榜 357 个 App，全球首现口径只留下 38 个，
        #    段级首现口径留下 315 个（8.3 倍）。
        #
        #    新口径（两者取并集，用 srcType 标签区分）：
        #      A. 全球首现   —— App 在**任何**国家第一次上榜就在 30 天内
        #                       → 「真新品」
        #      B. 大市场突破 —— App 在 30 天内**首次进入大市场**（T0+T1）
        #                       → 老品出海 / 新市场突破
        #    两者都不是 → 淘汰（计入「非30天首现」桶）
        fd = (today - datetime.date.fromisoformat(fs["first"])).days
        seg_first = fs.get("segFirst") or {}
        big_seg_first = fs.get("bigSegFirst") or {}

        is_global_new = (0 <= fd <= WINDOW)
        # 大市场突破：30 天内首次进入的**大市场**里，取最早的那个
        big_new_ages = []
        for cc, ds8 in big_seg_first.items():
            try:
                age = (today - datetime.date.fromisoformat(ds8)).days
            except Exception:
                continue
            if 0 <= age <= WINDOW:
                big_new_ages.append((age, cc, ds8))
        big_new_ages.sort()
        is_big_break = bool(big_new_ages)

        if not (is_global_new or is_big_break):
            stats["淘汰_非30天首现"] += 1       # 第 1/2 层不做展开（量太大且非「机会」判断）
            continue

        if is_global_new:
            src_type = "全球首现" if is_big_break else "全球首现"
            if is_big_break:
                # 同时命中两种口径 → 标记为「双命中」（质量最高）
                src_type = "双命中"
            src_date = fs["first"]
            src_ccs = []
        else:
            src_type = "大市场突破"
            src_date = big_new_ages[0][2]
            src_ccs = [cc for _, cc, _ in big_new_ages]

        live = cur.get(aid)
        if not live:
            drop("已掉榜", aid, nm0, u0, "首现 %s，现已不在榜" % fs["first"])
            continue                                   # 过滤 2

        # 🔴 11-23：废止「无评分数据」硬过滤（ratingCount 数据源不可信，
        #    MEMORY 11-21 已定铁律；实测该层误杀了 12 个 CN 榜 App）。
        #    ratingCount 仍作为**展示字段**保留（前端标「参考」）。
        rc = live.get("ratingCount")

        br = live.get("bestRank") or 999
        rd = live.get("releaseDays")
        if br > MIN_RANK or (rd is not None and rd > MAX_AGE):
            why = []
            if br > MIN_RANK:
                why.append("榜位 #%d > %d" % (br, MIN_RANK))
            if rd is not None and rd > MAX_AGE:
                why.append("上架 %d 天 > %d" % (rd, MAX_AGE))
            drop("排名或年龄越界", aid, live.get("name"), live.get("url"), "；".join(why))
            continue                                   # 过滤 4

        countries = live.get("countries") or []
        ncc = len(set(countries) | fs["ccs"])
        if fs["days"] < 3 and ncc < 2:
            drop("单国单日孤岛", aid, live.get("name"), live.get("url"),
                 "仅 %d 国 / 上榜 %d 天" % (ncc, fs["days"]))
            continue                                   # 过滤 5

        # 过滤 6：不可复制主体（大厂/银行/官方/VPN红海）——单人做不了
        ex = classify_exclude(live.get("name"), live.get("developer"))
        if ex:
            drop(ex, aid, live.get("name"), live.get("url"),
                 "开发者：%s" % (live.get("developer") or "")[:40])
            continue

        # 逐国排名：从当前 appear 聚合各国最佳名次（一国多榜取最小 rank）
        # 供前端在国名前显示 #rank 并按排名升序排列
        cc_rank = {}
        # 🔴🔴 11-25：分榜型名次（{chart_type: {cc: rank}}）
        #   用途：按榜型权重折算名次（付费榜 0.85 / 畅销榜 0.90 / 免费榜 1.00）。
        #   依据实测：付费榜出现率 29.0% vs 免费榜 56.5%，付费榜中位榜龄
        #   64 天 vs 免费榜 5 天 → 付费榜头部长年被老品占据，
        #   它的名次不能与免费榜等权。见 market_tiers.CHART_WEIGHT。
        cc_rank_by_chart = {}
        for ap in (live.get("appear") or []):
            cc = ap.get("c")
            rk = ap.get("rank")
            typ = ap.get("t")
            if not cc or not rk:
                continue
            if cc not in cc_rank or rk < cc_rank[cc]:
                cc_rank[cc] = rk
            if typ:
                d = cc_rank_by_chart.setdefault(typ, {})
                if cc not in d or rk < d[cc]:
                    d[cc] = rk

        # 🔴 11-23 第三轮：市场广度用**当日在榜国家数**（不是历史累计）
        live_ncc = len(countries)
        t0_hits = len(set(countries) & T0_CCS)
        sub_hits = len(set(countries) & SUB_STABLE_CCS)

        # 🔴🔴 过滤 7：候选池准入门槛（回测 + 线上标定双重定稿）
        #   路径 A（广度门槛）：当日在榜国家数 ≥ MIN_LIVE_NCC
        #                      且 在榜天数 ≥ MIN_SEEN_DAYS
        #   路径 B（大市场直通）：命中 BIG 市场（T0+T1）且等效名次 ≤ BIG_EFF_MAX
        #                      且 在榜天数 ≥ BIG_SEEN_DAYS
        #   🔴 路径 B 是 11-23 第四轮新增 —— 「大市场单国高位」不该被广度门槛杀掉。
        #      回测：路径 A 池 868 存活 90.4%/假阳 30.1%；
        #            A+B 池 990 存活 90.7%/假阳 29.7%（纯增益）
        #      线上标定（63 国）：总 120（游戏 91 / 非游戏 29）
        prof_pre = market_tiers.market_profile(cc_rank, cc_rank_by_chart)
        big_eff = prof_pre["bigEff"]
        # 直通判定：名次 + 持续性双条件，缺一不可（实测只卡名次存活率会掉到 85.7%，
        #           再加持续性才到 92.6%）
        big_pass = (big_eff <= BIG_EFF_MAX and fs["days"] >= BIG_SEEN_DAYS)
        if not big_pass and (live_ncc < MIN_LIVE_NCC or fs["days"] < MIN_SEEN_DAYS):
            why = []
            if live_ncc < MIN_LIVE_NCC:
                why.append("仅 %d 国在榜（需≥%d）" % (live_ncc, MIN_LIVE_NCC))
            if fs["days"] < MIN_SEEN_DAYS:
                why.append("在榜仅 %d 天（需≥%d）" % (fs["days"], MIN_SEEN_DAYS))
            drop("未达市场广度门槛", aid, live.get("name"), live.get("url"), "；".join(why))
            continue

        # 🔴 11-23：市场画像（加权的唯一度量来源，market_tiers.market_profile）
        prof = prof_pre

        c = {
            "id": aid,
            "name": live.get("name") or "",
            "category": live.get("category") or "",
            "developer": live.get("developer") or "",
            "url": live.get("url") or "",
            "isGame": bool(live.get("isGame") or fs["game"]),
            "bestRank": br,
            "releaseDays": rd,
            "releaseDate": (live.get("releaseDate") or "")[:10],
            "ratingCount": rc,
            "rating": live.get("rating"),
            "price": live.get("formattedPrice") or live.get("price"),
            "countries": sorted(set(countries) | fs["ccs"]),
            "liveCountries": sorted(countries),   # 🔴 11-23：当日在榜国家（广度口径）
            "cc_rank": cc_rank,
            "liveNcc": live_ncc,                   # 🔴 当日在榜国家数（打分用）
            "subHits": sub_hits,                   # 🔴 稳健次级市场命中数
            "t0Hits": t0_hits,                     # 🔴 T0（美中）命中数
            "appear": live.get("appear") or [],  # 主战场判定用（周变化数据源）
            "charts": sorted(live.get("charts") or []),
            "firstSeen": fs["first"],
            "firstAgeDays": fd,
            # 🔴🔴 12-04 P1：上架→首现延迟（天）。
            #   「上架天数短」不等于「我们发现得早」——上架 35 天才首现，
            #   等于已经错过 35 天窗口。延迟必须作为独立指标，不能被 releaseDays 掩盖。
            #   rd=None（上架日未知）→ None，前端显示「—」而不是 0（0 会被误读成「当天发现」）。
            "detectDelay": (rd - fd) if rd is not None else None,
            "seenDays": fs["days"],
            "isFresh": fd <= FRESH,
            "veteran": (rd is not None and rd > 180),  # 老品换榜：上架>180天，非新品
            "isWatch": bool(live.get("isWatch")),
            # ── 11-23 新增字段 ──
            "genre": live.get("genre") or "",          # 细分类（内联，解决筛选器计数）
            "srcType": src_type,                        # 全球首现 / 大市场突破 / 双命中
            "srcDate": src_date,                        # 该口径的首现日
            "srcCcs": src_ccs,                          # 新进的大市场国家码
            "market": {                                 # 市场画像（前端据此渲染标签）
                "wsum": prof["wsum"],
                "t0": prof["t0"],
                "t1": prof["t1"],
                "n": prof["n"],
                "bestCc": prof["bestCc"],
                "bestRank": prof["bestRank"],
                "bestTier": prof["bestTier"],
                "eff": round(prof["eff"], 1),
                # 🔴 11-23 第四轮：新增 raw bestRank（不看档位）与 BIG 等效名次
                "rawBest": prof.get("rawBest", 999),
                # 🔴 11-25：分榜型加权名次（付费榜 0.85 / 畅销榜 0.90 / 免费榜 1.00）
                "wBest": prof.get("wBest", 999.0),
                "bigEff": round(prof.get("bigEff", 999.0), 1),
            },
            "chartRank": cc_rank_by_chart,   # 🔴 11-25：分榜型名次明细（前端展示用）
            "bigPass": big_pass,       # 是否走「大市场直通」入池
            "bigEff": round(big_eff, 1),  # 直通用：BIG 市场最佳等效名次
        }
        c["score"] = score(c)
        # 🔴 12-04：早期分与旧分并存。旧分回答「被验证了吗」，早期分回答「还早吗」。
        c["scoreEarly"] = score_early(c)
        cands.append(c)

    # 三态对比（与上一期）
    prev_ids, prev_file = load_prev_ids(data_date)
    cur_ids = set(c["id"] for c in cands)
    for c in cands:
        c["state"] = "新增" if c["id"] not in prev_ids else "持续"
    graduated = sorted(prev_ids - cur_ids)

    # 🔴🔴 11-23 第三轮：排序 = **纯分数降序**（移除上一轮的软分层）
    #
    # 为什么推翻上一轮的「软分层」：
    #   上一轮担心硬分档会把「只在美国一国上榜、其它信号弱」的 App 顶到
    #   「8 个 T1 国全覆盖」前面，于是改成 (tier, -total, -wsum) 软分层。
    #   **回测证明软分层有害**：Top-N 存活率对比（H=14）
    #       Top10  纯分数 94.6% 假阳性 23.0%  vs  软分层 87.2% 假阳性 31.1%
    #       Top20  纯分数 86.3% 假阳性 36.0%  vs  软分层 84.4% 假阳性 36.9%
    #   原因：软分层把「T0 但只 1-2 国」的候选顶到好候选前面 ——
    #   实测 Top10 里「T0但仅1-2国」占比：软分层 9% vs 纯分数 4%，
    #   而该子集的假阳性率高达 47.6%（纯分数下只有 26.3%）。
    #
    #   🔴 现在有了**门槛**（T0≥1 且次级市场≥3），这类坏候选在入池阶段
    #      就被剔除了 → 分层不再必要，纯分数排序即可。
    #      回测复核：门槛下纯分数 vs 软分层 Top10 存活 91.6% vs 91.4%
    #      （等价）→ 取纯分数，语义更简单。
    def sort_key(c):
        s = c["score"]
        # 同分时用「当日在榜国家数」破平 → 广度优先
        return (-s["total"], -s.get("_liveNcc", 0), -s.get("_eff", 999))

    game = sorted([c for c in cands if c["isGame"]], key=sort_key)
    nongame = sorted([c for c in cands if not c["isGame"]], key=sort_key)

    # 🔴🔴 12-04：早期池 —— 上架 ≤90 天，按早期分降序。
    #   与主池是**子集关系**（同一批候选，只是不含老品），
    #   前端并列展示「已验证」与「还早」两组，不互相覆盖。
    # 🔴🔴 12-04 P1：发现延迟统计。
    #   🔴 口径铁律：延迟 = releaseDays - firstAgeDays，两者都必须非 None。
    #   负值不是「提前发现」，是数据异常（首现日早于上架日 = 苹果侧上架日被回填/改期），
    #   必须单列计数而不是混进分位数里把中位数拉低。
    def _delay_stats(rows):
        ds = [c["detectDelay"] for c in rows if c.get("detectDelay") is not None]
        neg = [d for d in ds if d < 0]
        pos = sorted(d for d in ds if d >= 0)
        bands = [("0-3天", 0, 3), ("4-7天", 4, 7), ("8-14天", 8, 14),
                 ("15-30天", 15, 30), ("31-60天", 31, 60), (">60天", 61, 10**9)]
        out = {
            "n": len(ds),
            "n_neg": len(neg),
            "bands": [{"label": lb, "lo": lo, "hi": (hi if hi < 10**9 else None),
                       "n": sum(1 for d in pos if lo <= d <= hi)}
                      for lb, lo, hi in bands],
        }
        if pos:
            def _q(p):
                i = min(len(pos) - 1, int(round(p * (len(pos) - 1))))
                return pos[i]
            out.update({"min": pos[0], "p25": _q(0.25), "median": _q(0.5),
                        "p75": _q(0.75), "max": pos[-1],
                        "within3": sum(1 for d in pos if d <= 3),
                        "within3_pct": round(sum(1 for d in pos if d <= 3) / len(pos) * 100, 1)})
        else:
            out.update({"min": None, "p25": None, "median": None,
                        "p75": None, "max": None, "within3": 0, "within3_pct": None})
        return out

    def early_sort_key(c):
        e = c["scoreEarly"]
        return (-e["total"], -e.get("_liveNcc", 0), -e.get("_eff", 999))

    early_cands = [c for c in cands
                   if c.get("releaseDays") is not None
                   and c["releaseDays"] <= EARLY_MAX_AGE]
    early_game = sorted([c for c in early_cands if c["isGame"]], key=early_sort_key)
    early_nongame = sorted([c for c in early_cands if not c["isGame"]], key=early_sort_key)

    # 🔴🔴 12-17 新冒头轨：同一 early 池的「首现 ≤14 天」子集，按新鲜度重排。
    #    只加字段、不改动 early_game / early_nongame 的顺序和分数（回测定稿口径不变）。
    newly_cands = [c for c in early_cands
                   if isinstance(c.get("firstAgeDays"), int)
                   and 0 <= c["firstAgeDays"] <= NEWLY_FRESH_DAYS]
    for c in newly_cands:
        fd = c["firstAgeDays"]
        base = c["scoreEarly"]["total"]
        bonus = round(max(0, NEWLY_FRESH_DAYS - fd) * NEWLY_BONUS_PER_DAY, 1)
        c["earlyId"] = c["id"]
        c["scoreNewly"] = {
            "base": base,
            "freshBonus": bonus,
            "total": round(base + bonus, 1),
            "note": ("早期分 + 首现新鲜度加成：首现距今每少 1 天 +%.1f 分，"
                     "≤%d 天为 0。仅用于新冒头轨排序，不改变回测定稿的早期分。"
                     % (NEWLY_BONUS_PER_DAY, NEWLY_FRESH_DAYS)),
        }

    def newly_sort_key(c):
        sn = c["scoreNewly"]
        return (-sn["total"], -sn["base"],
                -c["scoreEarly"].get("_liveNcc", 0), -c["scoreEarly"].get("_eff", 999))

    newly_game = sorted([c for c in newly_cands if c["isGame"]], key=newly_sort_key)
    newly_nongame = sorted([c for c in newly_cands if not c["isGame"]], key=newly_sort_key)

    # 榜单周变化：每个候选 App 主战场的逐日名次漂移（周报「榜单变化」统一数据源）
    try:
        chart_moves = compute_chart_moves(cands, data_date)
        for c in cands:
            c["move"] = chart_moves.get(c["id"])
        rank_drift = rank_drift_examples(chart_moves, cands)
    except Exception as e:
        chart_moves, rank_drift = {}, []
        for c in cands:
            c["move"] = None
        print("  ⚠ chart_moves 生成失败：%s" % e)

    # 漏斗序列：起始池 → 逐层扣减 → 最终。顺序与代码真实过滤顺序一致。
    # 第 1 层「非30天首现」从第 2 个历史日起算，其输入=历史见过 App 总数。
    funnel_steps = []
    remaining = len(first)
    funnel_steps.append({"key": "start", "label": "历史见过", "dropped": 0, "left": remaining})
    for key, label in [
        ("淘汰_非30天首现", "非30天首现"),
        ("淘汰_已掉榜", "已掉榜"),
        ("淘汰_排名或年龄越界", "排名/年龄越界"),
        ("淘汰_单国单日孤岛", "单国孤岛"),
        ("淘汰_大厂/发行商", "大厂/发行商"),
        ("淘汰_VPN红海", "VPN红海"),
        ("淘汰_银行/官方机构", "银行/官方"),
        ("淘汰_未达市场广度门槛", "未达市场广度门槛"),
    ]:
        d = stats.get(key, 0)
        remaining -= d
        funnel_steps.append({"key": key, "label": label, "dropped": d, "left": remaining})
    funnel_steps.append({"key": "final", "label": "最终机会池",
                         "dropped": 0, "left": len(cands)})

    payload = {
        "meta": {
            "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "data_date": data_date,
            "window": WINDOW,
            "fresh": FRESH,
            "stats": dict(stats),
            "funnel": funnel_steps,
            "rejected": rejected,
            "prev_file": prev_file,
            "graduated_count": len(graduated),
            "rank_drift": rank_drift,
            "chart_moves": chart_moves,
            # 🔴 11-23：市场分档随数据下发 → 前端不硬编码国家权重（单一来源）
            "market_tiers": market_tiers.payload(),
            # 🔴 11-23 第三轮：国家中文名随数据下发 → 前端不再硬编码 17 国 CC_ZH。
            #    采集已扩到 63 国，候选实际覆盖 62 个，前端旧表会让 45 个国家显示成
            #    「ZA / IN / BR」这类代码。唯一来源 = appstore_feed.COUNTRY_NAME。
            "country_names": feed.COUNTRY_NAME,
            "src_types": ["全球首现", "大市场突破", "双命中"],
            # 🔴 11-23 第三/四轮：门槛参数随数据下发（前端据此显示门槛说明）
            "gate": {
                "live_ncc_required": MIN_LIVE_NCC,
                "seen_days_required": MIN_SEEN_DAYS,
                "big_eff_max": BIG_EFF_MAX,
                "big_seen_days": BIG_SEEN_DAYS,
                "t0_ccs": sorted(T0_CCS),
                "note": "候选池准入门槛（双路径）："
                        "路径A 当日在榜国家数 ≥ %d 且 在榜天数 ≥ %d；"
                        "路径B 大市场直通 —— 命中 T0/T1 且等效名次 ≤ %d 且 在榜天数 ≥ %d。"
                        "均经 88 天历史回测 + 63 国线上标定双重验证；"
                        "在榜天数条件与采集规模无关，扩围后门槛力度不变。"
                        % (MIN_LIVE_NCC, MIN_SEEN_DAYS, BIG_EFF_MAX, BIG_SEEN_DAYS),
            },
            # 🔴 11-23 第四轮：可攻击位的对数刻度参数随数据下发（前端据此说明）
            "rank_scale": {
                "kind": "log",
                "cap": 100.0,
                "full": 15.0,
                "top_tier": 3,
                "note": "可攻击位采用对数刻度：榜单排名非线性，"
                        "前3 名与 4-10 名的量级差显著。",
            },
            # 🔴🔴 11-25：榜单类型权重随数据下发（前端据此提示「付费榜名次仅供参考」）
            "chart_weight": {
                "weights": market_tiers.CHART_WEIGHT,
                "note": market_tiers.CHART_WEIGHT_NOTE,
                "formula": "加权名次 = min( 各榜名次 / 该榜权重 )",
            },
            # 🔴🔴 12-04：早期池参数随数据下发（前端据此显示口径说明）
            "early": {
                "max_age": EARLY_MAX_AGE,
                "weights": EARLY_WEIGHTS,
                "age_bands": [{"lo": lo, "hi": (hi if hi < 99999 else None), "score": v}
                              for lo, hi, v in EARLY_AGE_BANDS],
                "count": len(early_cands),
                # 🔴🔴 12-04 P1：发现延迟分布（前端据此讲清「上架短 ≠ 发现早」）
                "delay_stats": _delay_stats(early_cands),
                "count_game": len(early_game),
                "count_nongame": len(early_nongame),
                # 🔴🔴 12-17：新冒头轨参数随数据下发，前端不硬编码
                "newly": {
                    "fresh_days": NEWLY_FRESH_DAYS,
                    "bonus_per_day": NEWLY_BONUS_PER_DAY,
                    "count": len(newly_cands),
                    "count_game": len(newly_game),
                    "count_nongame": len(newly_nongame),
                    "note": ("新冒头轨 = 早期池里首现距今 ≤%d 天的子集，按"
                             "「早期分 + 首现新鲜度加成」重排。它不动 12-04 回测定稿的"
                             "早期分公式（30-90 天仍满分、0-30 天假阳性 48.4 pct），"
                             "只解决「前排总是那些产品」：已验证轨看谁稳，新冒头轨看谁刚冒头。"
                             % NEWLY_FRESH_DAYS),
                },
                # 🔴 不要用 % 格式化：note 里有「65.6%」这类百分号会被当占位符
                #    → TypeError: not enough arguments for format string。
                #    这里用 f-string 只插一个变量，其余百分号原样保留。
                "note": (f"早期池 = 主池里上架 ≤{EARLY_MAX_AGE} 天的子集，按早期分降序。"
                         f"🔴 12-17 起分两轨展示：「新冒头」取首现 ≤{NEWLY_FRESH_DAYS} 天、"
                         "加新鲜度权重；「已验证早期」保留回测定稿排序一字不改。"
                         "早期分六维权重来自 12-04 修复后 57 天回测（9516 候选）"
                         "网格搜索 400 组，AUC 0.6066(旧分) → 0.9226。"
                         "🔴 无泄漏验证：控制年龄后各区间 AUC 仍全面优于旧分"
                         "（0-30天 +0.090 / 30-90天 +0.055 / 90-180天 +0.063 / "
                         "180-365天 +0.045）；Top50/日 早期优质命中 65.6 pct"
                         "（全池基准 24.3 pct），纯存活命中 65.6 pct（基准 61.8 pct）。"
                         "🔴 与主池是子集关系不是替代：主池回答「被验证了吗」，"
                         "早期池回答「还早吗」。"),
            },
            "note": "双口径首现（30天内全球首现 / 30天内首次进入大市场）+ 六重硬过滤"
                    "（仍在榜/榜位与上架年龄/非单国孤岛/非大厂红海/市场广度门槛）。"
                    "机会分为六维（广度38·大市场档位18·可攻击位15·持续性12·"
                    "上架年龄8·已验证时长9），各项权重来自 88 天历史回测。"
                    "🔴 11-25：可攻击位改用**分榜型加权名次**（免费榜 1.00 / 畅销榜 0.90 / "
                    "付费榜 0.85）——付费榜体量仅为免费榜一半（出现率 29.0% vs 56.5%），"
                    "名次只作参考不与免费榜等权；付费榜不剔除，仍是付费意愿的唯一信号。"
                    "游戏按 isGame/category_id=6014 判定。逐国排名为数据日快照，非实时。",
        },
        "game": game,
        "nongame": nongame,
        # 🔴🔴 12-04：早期池（主池的 ≤90 天子集，按早期分降序）
        "early_game": early_game,
        "early_nongame": early_nongame,
        # 🔴🔴 12-17：新冒头轨（首现 ≤14 天，与 early 池同源、不改回测排序）
        "newly_game": newly_game,
        "newly_nongame": newly_nongame,
        "all_ids": sorted(cur_ids),
        "graduated": graduated,
    }
    # 🔴 P1-2：写盘前校验门槛常量 / 漏斗 / 分组 / 权重与「口径唯一出处」一致。
    #    真机会页是周报，只在周一生成；一旦数字对不上，宁可这次不出页。
    contract.assert_true_opportunity(payload, where=os.path.basename(OUT))
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))

    # 存本期快照供下周对比
    os.makedirs(HIST_DIR, exist_ok=True)
    snap = os.path.join(HIST_DIR, "true_opp_%s.json" % data_date)
    json.dump({"all_ids": sorted(cur_ids), "generated_at": payload["meta"]["generated_at"]},
              open(snap, "w", encoding="utf-8"), ensure_ascii=False)

    print("→ %s (%d B)" % (OUT, os.path.getsize(OUT)))
    print("数据日 %s | 首现窗口 %d 天 | 对比上期 %s" % (data_date, WINDOW, prev_file or "无"))
    print("\n=== 过滤漏斗 ===")
    for k, v in stats.items():
        print("  %-20s %d" % (k, v))
    print("  最终候选          %d（游戏 %d / 非游戏 %d）" % (len(cands), len(game), len(nongame)))
    print("  本周新增 %d | 毕业 %d" % (len([c for c in cands if c["isFresh"]]), len(graduated)))
    print("  新冒头轨 %d（游戏 %d / 非游戏 %d，首现 ≤%d 天）" % (
        len(newly_cands), len(newly_game), len(newly_nongame), NEWLY_FRESH_DAYS))

    for label, arr in (("新冒头·非游戏", newly_nongame), ("新冒头·游戏", newly_game)):
        print("\n=== %s TOP 10（首现 ≤%d 天）===" % (label, NEWLY_FRESH_DAYS))
        for i, c in enumerate(arr[:10], 1):
            sn = c["scoreNewly"]
            print("%2d %-30s 首现%2d天前 早期分%5.1f +新鲜%4.1f = %5.1f" % (
                i, str(c["name"])[:30], c["firstAgeDays"], sn["base"],
                sn["freshBonus"], sn["total"]))

    for label, arr in (("非游戏", nongame), ("游戏", game)):
        print("\n=== %s TOP 15（★=本周新增）===" % label)
        print("%-3s %-30s %-12s %4s %4s %4s %6s %5s" % (
            "#", "App", "来源口径", "T0", "T1", "当日国数", "等效榜位", "分"))
        for i, c in enumerate(arr[:15], 1):
            flag = "★" if c["isFresh"] else " "
            s = c["score"]
            print("%-3d %s%-28s %-12s %4d %4d %4d %6.1f %5.1f" % (
                i, flag, c["name"][:28], c.get("srcType", "-"),
                s.get("_t0", 0), s.get("_t1", 0), s.get("_liveNcc", 0),
                s.get("_eff", 0), s["total"]))

    # 大市场覆盖统计（验证用户要求是否达成）
    print("\n=== 大市场覆盖（验证「大市场权重提高」）===")
    for label, arr in (("非游戏", nongame), ("游戏", game)):
        t0 = sum(1 for c in arr if c["score"].get("_t0"))
        t1 = sum(1 for c in arr if c["score"].get("_t1"))
        only = sum(1 for c in arr if not c["score"].get("_t0") and not c["score"].get("_t1"))
        top = arr[:15]
        print("  %s 全榜 %d：T0命中 %d | T1命中 %d | 仅小国 %d" % (label, len(arr), t0, t1, only))
        print("  %s 前15：T0命中 %d | T1命中 %d" % (
            label, sum(1 for c in top if c["score"].get("_t0")),
            sum(1 for c in top if c["score"].get("_t1"))))
    src_stat = collections.Counter(c.get("srcType", "-") for c in cands)
    print("  来源口径分布：%s" % dict(src_stat))


if __name__ == "__main__":
    main()
