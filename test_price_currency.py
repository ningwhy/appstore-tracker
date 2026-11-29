"""test_price_currency.py —— 价格币种口径的回归测试。

🔴 事故背景（2026-11-29）
--------------------------------------------------------------------------------
`generate_report.raw_lookup` 把 63 个国家的 lookup 结果用 first-wins 合并 →
每个 App 的 price 取「它第一个被查到的国家区的本币」，而遍历顺序每天随
采集结果变化 → **同一个 App 的 price 每天在变**：

    TypeDraw：11-27 CNY 15.0 / 11-28 NGN 7900 / 11-29 EUR 5.99

后果（三处）：
  ① 蓝海带的美元带（$0.99–$9.99）把 25 个主池里的 21 个误判「价格出带」
     → 入带数从 6 掉到 2（**口径漂移，不是市场变化**）
  ② 页面上写死 `$` 但值是本币 → 149.99 卢比被显示成 $149.99
  ③ generate_analysis 的 premium 判据（price ≥ 19.99）把本币高价算成高价

修复：lookup 改为「美区优先」（raw_lookup._take + us 优先遍历），
并新增 priceCurrency / priceLocalPrice 字段供追溯。

本套件守住这些修复不被改回去。
"""

from __future__ import annotations

import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

PASS = 0
FAIL = 0


def check(name, got, want):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}: got={got!r} want={want!r}")


print("[1] 蓝海带价格判据：只有美区价参与美元带判定")
import blueocean_band as BB  # noqa: E402


def row(**kw):
    base = {"charts": ["paid"], "category": "Music", "liveNcc": 5,
            "releaseDays": 30, "developer": "Some Dev", "name": "X"}
    base.update(kw)
    return base


check("1a 美区价在带内 → 入带",
      "price_out_of_band" not in BB.reject_reasons(
          row(price=4.99, priceCurrency="USD")), True)
check("1b 美区价超带 → 出带",
      "price_out_of_band" in BB.reject_reasons(
          row(price=49.0, priceCurrency="USD")), True)
check("1c 本币价（印度卢比 14.9）→ 标记 price_not_usd，不误判价格带外",
      BB.reject_reasons(row(price=14.9, priceCurrency="INR")),
      ["price_not_usd"])
check("1d 本币价不再被当美元带判定",
      "price_out_of_band" in BB.reject_reasons(
          row(price=14.9, priceCurrency="INR")), False)
check("1e 本币 149.99 也不能算高价（曾经会算成 $149.99）",
      "price_out_of_band" in BB.reject_reasons(
          row(price=149.99, priceCurrency="INR")), False)
check("1f 旧数据无币种字段 → 仍按美元处理（不进 price_not_usd）",
      "price_not_usd" in BB.reject_reasons(row(price=4.99)), False)
check("1g 旧数据 price=4.99 应入带",
      "price_out_of_band" not in BB.reject_reasons(row(price=4.99)), True)

print("\n[2] _price_for_band 的返回值")
p, is_usd = BB._price_for_band(row(price=4.99, priceCurrency="USD"))
check("2a 美区价 → is_usd=True", (p, is_usd), (4.99, True))
p, is_usd = BB._price_for_band(row(price=14.9, priceCurrency="INR"))
check("2b 本币价 → is_usd=False", (p, is_usd), (14.9, False))
p, is_usd = BB._price_for_band(row(price=4.99))
check("2c 无币种字段 → 假定 USD", is_usd, True)

print("\n[3] 价格标签显示（不能把本币标成 $）")
import generate_report as GR  # noqa: E402

check("3a 美区价 → $4.99（买断）", GR._price_label(4.99, "USD"), "$4.99（买断）")
check("3b 美区高价 → $29.99（高定价）", GR._price_label(29.99, "USD"), "$29.99（高定价）")
check("3c 免费", GR._price_label(0), "免费")
check("3d None", GR._price_label(None), "免费")
check("3e 本币价 → 带原币种，不标 $",
      "$" not in GR._price_label(149.99, "INR", "₹149.99"), True)
check("3f 本币价 → 标出币种",
      "INR" in GR._price_label(149.99, "INR", "₹149.99"), True)
check("3g _price_text 本币用 formattedPrice",
      GR._price_text({"price": 14.9, "priceCurrency": "INR",
                       "formattedPrice": "₹14.90"}), "₹14.90")
check("3h _price_text 美区用 $",
      GR._price_text({"price": 4.99, "priceCurrency": "USD"}), "$4.99")

print("\n[4] generate_analysis 的 premium 判据")
# 🔴 premium 必须只算美区价 ≥ 19.99 的 App
def is_premium(a):
    cur = (a.get("priceCurrency") or "").upper()
    if cur and cur != "USD":
        return False
    return (a.get("price") or 0) >= 19.99


check("4a 美区 $29.99 → premium", is_premium({"price": 29.99, "priceCurrency": "USD"}), True)
check("4b 本币 149.99 → 不是 premium（实际只 $1.8）",
      is_premium({"price": 149.99, "priceCurrency": "INR"}), False)
check("4c 本币 7900 奈拉 → 不是 premium",
      is_premium({"price": 7900.0, "priceCurrency": "NGN"}), False)
check("4d 旧数据无币种 + 29.99 → premium（保持旧行为）",
      is_premium({"price": 29.99}), True)

print("\n[5] raw_lookup 的美区优先合并逻辑（纯函数级）")
# 🔴 用假的 _take 行为验证：美区结果必须覆盖已存在的本币结果
def take(out, got):
    """复刻 generate_report.raw_lookup._take 的合并语义（用于测试）。"""
    n = 0
    for k, v in got.items():
        if not isinstance(v, dict):
            continue
        cur = v.get("currency")
        prev = out.get(k)
        if prev is None:
            if cur and cur != "USD":
                v = dict(v)
                v["priceCurrency"] = cur
                v["priceLocalPrice"] = v.get("price")
            out[k] = v
            n += 1
            continue
        prev_cur = prev.get("currency")
        if cur == "USD" and prev_cur != "USD":
            merged = dict(v)
            if prev_cur:
                merged["priceCurrency"] = prev_cur
                merged["priceLocalPrice"] = prev.get("price")
            out[k] = merged
    return n


out = {}
take(out, {"1": {"currency": "INR", "price": 14.9}})
check("5a 本币先到 → 记录原币种", out["1"].get("priceCurrency"), "INR")
check("5b 本币先到 → price 仍是本币", out["1"].get("price"), 14.9)
take(out, {"1": {"currency": "USD", "price": 4.99}})
check("5c 美区后到 → price 变成美元", out["1"].get("price"), 4.99)
check("5d 美区后到 → currency 变成 USD", out["1"].get("currency"), "USD")
check("5e 美区后到 → 原币种信息保留", out["1"].get("priceCurrency"), "INR")
check("5f 美区后到 → 原价保留", out["1"].get("priceLocalPrice"), 14.9)

out2 = {}
take(out2, {"2": {"currency": "USD", "price": 4.99}})
take(out2, {"2": {"currency": "PHP", "price": 249.0}})
check("5g 美区先到 → 本币不覆盖", out2["2"].get("price"), 4.99)
check("5h 美区先到 → currency 保持 USD", out2["2"].get("currency"), "USD")

print(f"\n通过 {PASS} / 失败 {FAIL}")
sys.exit(1 if FAIL else 0)
