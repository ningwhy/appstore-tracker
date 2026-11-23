#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""细分类口径单一来源 —— 生成器与前端共用
================================================
全站「二级分类筛选器」用到的分类口径只在这里定义一次。任何生成器
（generate_raw.py / build_app_media.py / true_opportunity.py /
social_breakout.py）都 import 这里，不得各自复制一份 —— 复制必分叉，
分叉的症状是「筛选器选『模拟』，但分类列显示的是别的名字」。

🔴 口径裁定（2026-11-22，实测 3009 个 App 的 iTunes lookup genres 后定案）
------------------------------------------------------------------------
iTunes lookup 返回的 `genres` 是一个**数组**，但它**不是**统一的分类树：

  · **游戏侧**：确实是分类树 → ['Games','Puzzle','Casual']
      index 1 = 真二级分类（解谜/模拟/策略/冒险/角色扮演…）
      index 2 = 更细的子类
      → 游戏侧取 index 1，**可靠**。

  · **非游戏侧**：**App Store 官方分类树里非游戏本来就没有第二层**，
      genres[1] 是「相关标签」而非分类。实测 1739 个非游戏 App 里
      1265 个（72.7%）genres[1] != genres[0]，且是明显无业务意义的标签对：
          ['Food & Drink','Shopping']       McDonald's
          ['Music','Entertainment']          票务类
          ['Photo & Video','Productivity']   Canva
          ['Sports','Photo & Video']         运动相机
      强行当「二级分类」会产出「美食→购物」「音乐→娱乐」这种伪层级，
      并且让用户明确点名的「财务 / 效率 / 社交」三个分类**全部落空**
      （它们在非游戏侧都是 genres[0]）。
      → 非游戏侧取 index 0（一级分类）。

  · **游戏侧无二级**：genres 长度 1（共 19 个）→ 回退 'Games'，不丢样本。

  · **无 genres**：返回 ''（页面按「未知」处理，不硬塞一个假分类）。

🔴 与页面「游戏 / 非游戏」判定的一致性
----------------------------------------
页面的 isGame 来自**榜单快照的 category**（feed.canon_category），
而这里的 genres 来自 iTunes lookup。两者偶尔不一致。若各自独立判定，
会出现「筛选器把某 App 归在游戏组，但细分类是『财务』」的自相矛盾。
→ 调用方**必须**把 isGame 显式传进来（见 secondary_genre 的参数）。
"""


def secondary_genre(genres, is_game=None):
    """从 iTunes lookup 的 genres 数组取**筛选用的细分类**。

    genres : list | None  —— lookup 里的原始 genres 数组
    is_game : bool | None —— 页面唯一口径的游戏判定；None 时按 genres[0]=='Games' 自行判定

    返回：英文分类名（可经 GENRE_ZH 转中文），无分类时返回 ''
    """
    if not isinstance(genres, list) or not genres:
        return ""
    g0 = genres[0]
    if not isinstance(g0, str) or not g0:
        return ""
    if is_game is None:
        is_game = (g0 == "Games")
    if is_game:
        # 游戏：有二级分类取 index 1，否则回退 'Games'
        if len(genres) >= 2 and isinstance(genres[1], str) and genres[1]:
            return genres[1]
        return "Games"
    # 非游戏：一级分类即最终分类
    return g0


def is_game_genre(g):
    """判断一个分类名是否属于游戏侧（用于把 lookup 的 genres[0] 与榜单 category 对齐时的兜底）。"""
    return g == "Games"
