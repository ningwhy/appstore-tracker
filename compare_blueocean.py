"""compare_blueocean.py —— 蓝海带两期的差分诊断。

🔴 为什么需要（2026-11-29 立项）
--------------------------------------------------------------------------------
11-29 蓝海带入带数从 11-27 的 6 个掉到 2 个，肉眼看是「市场变冷」。
但实测发现：**这不是市场变化，是口径漂移**。

根因：`generate_report.raw_lookup` 用 first-wins 合并 63 国的 lookup 结果 →
每个 App 的 **price 取它第一个被查到的国家区的本币**，而 by_cc 的遍历顺序
每天随采集结果变化 → 同一个 App 的 price 每天在变：
    TypeDraw：11-27 CNY 15.0 / 11-28 NGN 7900 / 11-29 EUR 5.99
而蓝海带的美元带是 $0.99–$9.99 → 25 个主池 App 里 21 个被误判「价格出带」。

🔴 本脚本的用途：每次蓝海带入带数变化时，**区分「市场变化」与「口径变化」**。
它回答三个问题：
  ① 入带数变化 = 主池变小（市场）还是判据变了（口径）？
  ② 每个 App 的入/出带是「自身属性变了」还是「判据变了」？
  ③ 哪条判据的拒绝计数变了？

用法：
    python3 compare_blueocean.py --old <scored_old.json> --new <scored_new.json>
    # 或直接比服务器上的历史（需要服务器数据）：
    python3 compare_blueocean.py --history            # 自动找 data/ 下的历史产物
"""

from __future__ import annotations

import argparse
import json
import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import blueocean_band as BB  # noqa: E402
import opportunity_contract as contract  # noqa: E402

REASON_LABELS = {
    "no_paid": "无付费榜",
    "price_out_of_band": "价格带外",
    "price_not_usd": "非美区价",
    "category_not_whitelisted": "品类不在白名单",
    "live_below_min": "覆盖不足",
    "release_days_out_of_band": "上架超 120 天",
    "excluded_subject": "大厂/主体排除",
}


def load_pool(path):
    """读 emergence_scored.json → {id: row} + meta。"""
    d = json.load(open(path, encoding="utf-8"))
    return {r["id"]: r for r in d.get("rows") or []}, d


def price_info(r, cur_lookup=None, aid=None):
    """取 (price, currency, is_usd)。

    🔴 币种字段是 11-29 才加的（priceCurrency），**旧数据没有** →
       不能只信 r 里的字段。传入 cur_lookup（{app_id: currency}）时用它补全。
       补不到就返回 currency="?" 并标 is_usd=True（旧数据假定美元，
       避免误报漂移；真正的新旧对比请提供 lookup）。
    """
    cur = (r.get("priceCurrency") or "").upper()
    p = r.get("price")
    if (not cur) and cur_lookup is not None and aid is not None:
        cur = (cur_lookup.get(str(aid)) or "").upper()
    is_usd = (not cur) or cur == "USD"
    return p, (cur or "?"), is_usd


def load_currency_map(lookup_dir, date):
    """从 lookup_<date>.json 读 {app_id: currency}。

    🔴 11-30：**按日期分别加载**，不合并 —— 旧期必须用旧期的币种、
    新期用新期的。合并会让旧期拿到新期的币种（修复后全是 USD）→
    掩盖「旧期本来就是本币」这个事实 → 误判为「口径未漂移」。
    """
    out = {}
    if not date:
        return out
    p = os.path.join(lookup_dir, f"lookup_{date}.json")
    if not os.path.exists(p):
        return out
    try:
        lk = json.load(open(p, encoding="utf-8"))
    except Exception:
        return out
    for aid, v in (lk or {}).items():
        if isinstance(v, dict) and v.get("currency"):
            out[str(aid)] = v["currency"]
    return out


def diagnose(old_path, new_path, lookup_dir=None, verbose=True):
    old_rows, old_doc = load_pool(old_path)
    new_rows, new_doc = load_pool(new_path)

    # 🔴 币种补全：11-29 之前的产品没有 priceCurrency 字段 → 从 lookup 文件补。
    #    🔴 11-30：两期**分别**用各自那天的 lookup（不合并）——
    #    合并会让旧期拿到新期（修复后）的币种 → 掩盖旧期本来就是本币的事实。
    cur_map_old = {}
    cur_map_new = {}
    if lookup_dir:
        cur_map_old = load_currency_map(lookup_dir, old_doc.get("dataDate"))
        cur_map_new = load_currency_map(lookup_dir, new_doc.get("dataDate"))

    old_hit = {aid for aid, r in old_rows.items() if not BB.reject_reasons(r)}
    new_hit = {aid for aid, r in new_rows.items() if not BB.reject_reasons(r)}

    print("=" * 78)
    print("蓝海带差分诊断")
    print("=" * 78)
    print(f"旧：{old_doc.get('dataDate')}  主池 {len(old_rows)}  入带 {len(old_hit)}")
    print(f"新：{new_doc.get('dataDate')}  主池 {len(new_rows)}  入带 {len(new_hit)}")
    print()

    # ── ① 主池 vs 判据：谁造成了入带数变化 ──
    only_new = set(new_rows) - set(old_rows)
    only_old = set(old_rows) - set(new_rows)
    both = set(old_rows) & set(new_rows)
    print(f"① 结构变化")
    print(f"   主池：新增 {len(only_new)} · 掉出 {len(only_old)} · 共同 {len(both)}")
    print(f"   入带：新增 {len(new_hit - old_hit)} · 掉出 {len(old_hit - new_hit)} "
          f"· 保持 {len(new_hit & old_hit)}")
    # 关键：如果「共同 App 里的入带/掉出」很多 → 判据变了（属性或阈值）
    common_flip = [aid for aid in both
                   if (aid in old_hit) != (aid in new_hit)]
    if common_flip:
        print(f"   ⚠️ 共同 App 中入带状态翻转 {len(common_flip)} 个 → 判据侧变化")
    else:
        print(f"   ✓ 共同 App 的入带状态无翻转 → 变化来自主池构成")
    print()

    # ── ② 逐个 App 的入/出带原因 ──
    print(f"② 入带/出带明细")
    all_ids = list(old_hit ^ new_hit)
    if not all_ids:
        print("   （无进出带变化）")
    for aid in sorted(all_ids, key=lambda a: -(new_rows.get(a, old_rows.get(a))
                                               .get("liveNcc") or 0)):
        r_new = new_rows.get(aid)
        r_old = old_rows.get(aid)
        src = r_new or r_old
        name = src.get("name")
        direction = "入带" if aid in new_hit else "出带"
        p_new, cur_new, _ = price_info(r_new, cur_map_new, aid) if r_new else (None, "?", True)
        p_old, cur_old, _ = price_info(r_old, cur_map_old, aid) if r_old else (None, "?", True)
        print(f"   [{direction}] {name[:30]:30s} "
              f"price {p_old}({cur_old})→{p_new}({cur_new}) "
              f"ncc {(r_old or {}).get('liveNcc')}→{(r_new or {}).get('liveNcc')} "
              f"cat {(r_old or {}).get('category')}→{(r_new or {}).get('category')}")
        if r_new:
            print(f"          新判据拒绝原因：{BB.reject_reasons(r_new) or '无'}")
        if not r_new:
            print(f"          ⚠️ 不在新一期主池 → 是「主池掉出」，不是被蓝海带剔掉")
    print()

    # ── ③ 判据拒绝计数对比 ──
    print(f"③ 判据拒绝计数对比（主池口径）")
    def counts(rows):
        c = {}
        for r in rows.values():
            for k in BB.reject_reasons(r):
                c[k] = c.get(k, 0) + 1
        return c
    co, cn = counts(old_rows), counts(new_rows)
    keys = sorted(set(co) | set(cn))
    print(f"   {'判据':16s} {'旧':>5s} {'新':>5s} {'Δ':>6s}")
    for k in keys:
        a, b = co.get(k, 0), cn.get(k, 0)
        mark = "  ← 变了" if a != b else ""
        print(f"   {REASON_LABELS.get(k, k):16s} {a:5d} {b:5d} {b-a:+6d}{mark}")
    print()

    # ── ④ 判定结论 ──
    print(f"④ 结论")
    # 🔴 11-30 修正判定口径：**只有币种变了**才算「口径漂移」。
    #    price 数值变了但币种没变 = App 改价（真实元数据变化）→ 属市场变化。
    #    旧版把两者混为一谈 → 修复后会误报「口径变化」。
    cur_changed = []      # 币种变了 = 口径漂移
    price_only = []       # 币种没变、价格变了 = App 改价
    for aid in both:
        p_o, c_o, _ = price_info(old_rows[aid], cur_map_old, aid)
        p_n, c_n, _ = price_info(new_rows[aid], cur_map_new, aid)
        cur_diff = (c_o != c_n)
        price_diff = (p_o is not None and p_n is not None
                      and abs(p_o - p_n) > 0.001)
        if cur_diff:
            cur_changed.append((old_rows[aid].get("name"), p_o, c_o, p_n, c_n))
        elif price_diff:
            price_only.append((old_rows[aid].get("name"), p_o, p_n))
    if cur_changed:
        print(f"   🔴 价格口径漂移：{len(cur_changed)} 个共同 App 的**币种**变了")
        for nm, po, co_, pn, cn_ in cur_changed[:8]:
            print(f"      {str(nm)[:28]:28s} {po}({co_ or '?'}) → {pn}({cn_ or '?'})")
        print(f"   → 这是**口径变化**，不是市场变化。入带数差异不可解读为机会增减。")
    else:
        print(f"   ✓ 价格口径未漂移（所有共同 App 的币种一致）")
        if price_only:
            print(f"   · {len(price_only)} 个 App 价格变了但币种未变（App 改价，属市场变化）：")
            for nm, po, pn in price_only[:6]:
                print(f"      {str(nm)[:28]:28s} {po} → {pn}")
        if common_flip:
            print(f"   → 入带变化来自共同 App 的属性变化（扩散/品类/上架天数），"
                  f"属**市场变化**。")
        else:
            print(f"   → 入带变化来自主池构成（新增/掉出），属**市场变化**。")

    # ── ⑤ 口径断层提示 ──
    # 🔴 11-30：11-30 是 price 币种修复后的**第一份**数据，
    #    与修复前的数据之间存在**口径断层**（旧期币种随机、新期统一）。
    #    这种断层期的对比结论不能直接解读为机会增减 —— 要等两期都修复后才干净。
    # 🔴 判据不能用「美元占比」：美区优先只对**美区也有上架**的 App 生效，
    #    区域独占 App（只在某国上架）只能取本币 → 修复后美元占比也只有 ~54%
    #    （实测 11-30 = 54%），不能当阈值。
    #    → 改用**本质信号**：新期数据是否带 priceCurrency 字段（修复后才加）。
    if lookup_dir:
        _new_has_cs = sum(1 for r in new_rows.values() if r.get("priceCurrency"))
        _old_has_cs = sum(1 for r in old_rows.values() if r.get("priceCurrency"))
        _old_usd = sum(1 for v in cur_map_old.values() if v == "USD")
        _new_usd = sum(1 for v in cur_map_new.values() if v == "USD")
        _old_pct = 100.0 * _old_usd / max(1, len(cur_map_old))
        _new_pct = 100.0 * _new_usd / max(1, len(cur_map_new))
        print(f"⑤ 口径断层检查")
        print(f"   旧期：lookup 美元占比 {_old_pct:.0f}% · 主池带 priceCurrency 字段 {_old_has_cs} 行")
        print(f"   新期：lookup 美元占比 {_new_pct:.0f}% · 主池带 priceCurrency 字段 {_new_has_cs} 行")
        if _old_has_cs == 0 and _new_has_cs > 0:
            print(f"   ⚠️ **存在口径断层**：旧期是修复前（priceCurrency 字段不存在），"
                  f"新期是修复后（字段已落盘）")
            print(f"      → 本次对比的入带数差异**含口径因素**，不能解读为市场增减。")
            print(f"      → 需要再等一期（两期都修复后）才能得到干净的市场对比。")
        elif _old_has_cs > 0 and _new_has_cs > 0:
            print(f"   ✓ 两期都是修复后口径（都带 priceCurrency）→ 对比干净，可解读为市场变化")
        else:
            print(f"   · 两期口径状态一致 → 对比可解读")
        print(f"   注：美元占比不可能到 100% —— 美区优先只对「美区也有上架」的 App 生效，")
        print(f"       区域独占 App 只能取本币（美区查不到），这部分不算漂移。")
    print()
    return {
        "oldDate": old_doc.get("dataDate"),
        "newDate": new_doc.get("dataDate"),
        "oldPool": len(old_rows), "newPool": len(new_rows),
        "oldHit": len(old_hit), "newHit": len(new_hit),
        "priceDrift": len(cur_changed),
        "priceOutOfBand": (co.get("price_out_of_band", 0), cn.get("price_out_of_band", 0)),
    }


def find_history():
    """在 data/ 下找历史 emergence_scored 副本（如果手动备份过）。"""
    d = os.path.join(BASE, "data")
    hits = []
    for root, _dirs, files in os.walk(d):
        for f in files:
            if f.startswith("scored") and f.endswith(".json"):
                hits.append(os.path.join(root, f))
    return sorted(hits)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--old", help="旧的 emergence_scored.json 路径")
    ap.add_argument("--new", help="新的 emergence_scored.json 路径")
    ap.add_argument("--history", action="store_true", help="列出可用的历史产物")
    ap.add_argument("--lookup-dir", help="lookup_<date>.json 所在目录（补全旧数据的币种）")
    args = ap.parse_args()

    if args.history:
        for p in find_history():
            print(p)
        return
    if not args.old or not args.new:
        ap.error("需要 --old 与 --new（或用 --history 查看可用的历史产物）")
    diagnose(args.old, args.new, lookup_dir=args.lookup_dir)


if __name__ == "__main__":
    main()
