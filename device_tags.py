"""device_tags.py —— 从 App Store 描述原文提取「设备形态标签」。

🔴 为什么需要它（2026-11-27 发现）
--------------------------------------------------------------------------------
新机会研判里，「iPhone Duo 原生 App 潮」是靠**一次性探针**扫全量 lookup
描述原文发现的（6713 个 App 中 49 个明确写 "iPhone Duo"）。但那是一次性动作，
明天不会自动追踪。

按品类聚类看不到这类机会：TypeDraw(Productivity) / Toastie(Games) /
Tiny Computers(Entertainment) / Deck-Man(Music) 四个 App 品类完全不同，
按品类看毫无关联；按**设备形态**看，它们是同一个潮头。
→ 设备标签是独立于品类的一维信号，必须单独进管线。

🔴 与 emergence_trajectory 的关系
--------------------------------------------------------------------------------
emergence_trajectory 看「时间维度」：在榜轨迹、覆盖扩张、等效名次变化。
device_tags 看「形态维度」：这个 App 是否为某种新设备/新交互形态而做。
两者正交，都进入 score 阶段的准入判断与展示，但互不替代。

🔴 误命中防线（本模块存在的理由）
--------------------------------------------------------------------------------
「duo」和「hinge」在普通 App 描述里极常见，裸关键词匹配会大量误伤：
  · Spotify: "duo" 出现在 "Premium Duo" 套餐名里 → 不是设备
  · Hinge Dating App: 公司名就叫 Hinge → 与物理铰链无关
  · 普通描述里的 "hinge" 常指「关键枢纽」→ 不是折叠屏
因此规则必须：
  ① 优先匹配完整短语（"iphone duo"），而不是裸词
  ② 对 "hinge" 要求同时出现折叠/开合语境
  ③ 应用名本身命中的（如 "Hinge Dating"）要单独排除

用法：
    import device_tags as DT
    tags = DT.extract(description_text, track_name)
    # → {"duo": True, "hinge": False, "foldable": False, ...}
    # 或
    tags = DT.tag_list(description_text, track_name)   # → ["duo"]
"""

from __future__ import annotations

import re

# 🔴 标签集合是「设备形态」维度，不是品类、不是功能。
#    新增标签前先想清楚：它是否只能由某类硬件形态解释？
TAGS = ("duo", "hinge", "foldable", "inner_display", "cover_display", "fold")

# ── 规则表 ────────────────────────────────────────────────────────────────────
# 每条规则: (标签, 判定函数) 或 (标签, 正则)。命中即打标。
#
# 🔴 只用「短语级」正则，不用裸单词 —— 误命中率决定这个模块有没有用。

# iPhone Duo（苹果折叠双屏机，2026-09-10 发布）
#   必须匹配 "iphone duo"；裸 "duo" 会命中 Spotify "Premium Duo" 等。
_DUO_RE = re.compile(r"\bi[\s\-]?phone[\s\-]+duo\b", re.I)

# 折叠形态关键词（hinge / foldable / fold）
#   "fold" 单用太宽（"fold in the egg whites"），只在设备语境词附近才认。
_FOLDABLE_RE = re.compile(r"\b(foldable|folding\s+phone|folding\s+device)\b", re.I)
_FOLD_DEVICE_RE = re.compile(
    r"\b(fold(?:s|ed|ing)?\s+(?:the\s+|your\s+)?(?:phone|device|screen|display|handset))"
    r"|\b(phone|device)\s+(?:that\s+)?folds\b",
    re.I,
)

# 铰链（hinge）
#   🔴 必须与「折叠/开合/角度」同现，否则 "hinge"（枢纽/关键）会误伤。
#   物理铰链语境词：open/close/fold/unfold/angle/crease/half-open 等。
#   🔴 例外（11-29 实测）：「hinge is the toy」这类**把铰链当交互主体**的表述
#      不含任何折叠语境词，但恰恰是最典型的 hinge 原生信号。
#      → 补一条「铰链主体」句式：hinge + (the/a) + 名词/代词，且描述里出现
#        duo/双屏语境 → 判为物理铰链。
_HINGE_RE = re.compile(r"\bhinge\b", re.I)
_HINGE_CTX_RE = re.compile(
    r"\b(fold|folding|foldable|unfold|unfolding|open(?:s|ed|ing)?|clos(?:e|es|ed|ing)"
    r"|crease|creases|half[\-\s]?open|angle|hinge[\-\s]?axis)\b",
    re.I,
)
# 「铰链是主角」的句式：the hinge is / the hinge as / hinge becomes / at the hinge…
_HINGE_SUBJECT_RE = re.compile(
    r"\b(?:the|your|a|its)\s+hinge\s+(?:is|as|becomes|became|doubles|turns|matters|answers)\b"
    r"|\bat\s+the\s+hinge\b",
    re.I,
)

# 内屏 / 外屏（折叠机双屏术语）
_INNER_RE = re.compile(r"\b(inner\s+(?:screen|display)|inner[\-\s]display)\b", re.I)
_COVER_RE = re.compile(r"\b(cover\s+(?:screen|display)|cover[\-\s]display|outer\s+(?:screen|display))\b", re.I)

# 🔴 误命中排除：应用名本身含这些词但与设备形态无关。
#    🔴 注意「duo aquarium」不在这里 —— 它描述里明确写了 iPhone Duo，是真命中。
#    排除的是「名字里带 duo/hinge 但说的是别的品牌/功能」的。
_NAME_EXCLUDE_RE = re.compile(
    r"\bhinge\s+dating\b|\bedicer\s+duo\b|\bduopod\b", re.I
)


def _is_excluded_name(track_name: str) -> bool:
    """应用名本身命中排除表 → 整条描述不做 hinge/duo 判定。"""
    if not track_name:
        return False
    return bool(_NAME_EXCLUDE_RE.search(track_name))


def extract(description: str, track_name: str = "") -> dict:
    """从描述原文 + 应用名提取设备形态标签。

    返回 {tag: bool}，键为 TAGS 里的全部标签。
    """
    desc = description or ""
    name = track_name or ""
    hay = f"{name}\n{desc}"

    out = {t: False for t in TAGS}
    excluded = _is_excluded_name(name)

    # ── duo：只认 "iphone duo" 完整短语 ──
    if not excluded and _DUO_RE.search(hay):
        out["duo"] = True

    # ── foldable ──
    if _FOLDABLE_RE.search(hay) or _FOLD_DEVICE_RE.search(hay):
        out["foldable"] = True

    # ── fold（设备语境）──
    if _FOLD_DEVICE_RE.search(hay):
        out["fold"] = True

    # ── hinge：需物理语境 + 名称未命中排除表 ──
    #    三条通路任一成立即算：① 折叠/开合语境 ② 铰链主体句式
    #    ③ 描述里同时出现 duo 或双屏术语（折叠机语境已确定）
    if not excluded and _HINGE_RE.search(hay):
        if (_HINGE_CTX_RE.search(hay)
                or _HINGE_SUBJECT_RE.search(hay)
                or out["duo"] or out["inner_display"] or out["cover_display"]):
            out["hinge"] = True

    # ── inner / cover display ──
    if _INNER_RE.search(hay):
        out["inner_display"] = True
    if _COVER_RE.search(hay):
        out["cover_display"] = True

    # ── 派生：命中 inner/cover display 隐含折叠形态 ──
    if out["inner_display"] or out["cover_display"]:
        out["fold"] = True
        out["foldable"] = True

    return out


def tag_list(description: str, track_name: str = "") -> list:
    """只返回命中的标签列表（空列表 = 非设备形态专属 App）。"""
    t = extract(description, track_name)
    return [k for k in TAGS if t.get(k)]


def is_device_native(description: str, track_name: str = "") -> bool:
    """是否为「设备形态原生」App —— 即明确为某种新硬件形态而做。

    🔴 口径说明：只有 duo / foldable / hinge / inner_display / cover_display
    之一命中才算。「fold」单独命中（无其它标签）不算 —— 折叠可以是次要功能，
    而 duo/hinge 才是「为折叠屏重新设计交互」的核心信号。
    """
    t = extract(description, track_name)
    core = ("duo", "foldable", "hinge", "inner_display", "cover_display")
    return any(t.get(k) for k in core)


def summarize(rows) -> dict:
    """对一批带 deviceTags 的行做聚合统计（供 emergence meta 用）。

    rows: [{id, name, deviceTags: [...], bigHits: [...], charts: [...]}]
    返回 {tag: 数量} + deviceNative 总数 / 其中大市场命中数 / 开发者数。
    """
    counts = {t: 0 for t in TAGS}
    native_ids = set()
    native_devs = set()
    native_big = 0
    for r in rows or []:
        tags = r.get("deviceTags") or []
        if not tags:
            continue
        for t in tags:
            if t in counts:
                counts[t] += 1
        if any(t in ("duo", "foldable", "hinge", "inner_display", "cover_display")
               for t in tags):
            aid = str(r.get("id") or "")
            if aid:
                native_ids.add(aid)
            dev = r.get("developer")
            if dev:
                native_devs.add(dev)
            if r.get("bigHits"):
                native_big += 1
    return {
        "tagCounts": counts,
        "deviceNative": len(native_ids),
        "deviceNativeDevs": len(native_devs),
        "deviceNativeBig": native_big,
    }
