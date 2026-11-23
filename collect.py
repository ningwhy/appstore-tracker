#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
多国家 × 多榜单 采集器（项目自带，无外部依赖）
============================================
对 MATRIX 中每个 (国家, 榜单) 组合，调用 appstore_feed 拉取 Top100，
保存为带时间戳的独立快照文件：data/snapshot_{country}_{type}_{YYYYMMDD_HHMMSS}.json
字段：{ts, country, type, charts:[...]}

用法：python3 collect.py
依赖：仅标准库 + 同目录 appstore_feed.py（Apple 官方 RSS，无需密钥）。
"""
import json
import os
import datetime
import time
import appstore_feed as feed
from appstore_feed import COUNTRIES, COUNTRY_NAME, COUNTRY_EN, COUNTRY_FLAG, TYPES, SEG_ORDER, TYPE_NAME
import watch_support

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")

# 国家 × 榜单 矩阵：由 appstore_feed.COUNTRIES（全球人口 > 2000 万的全部国家，63 国）× TYPES 生成
MATRIX = SEG_ORDER


def fetch(country, type_, retries=3, delay=5):
    """抓取单段榜单，带重试以吸收瞬时错误（超时 / 脚本非零返回 / 输出非 JSON）。
    全部失败才返回 (None, err)。"""
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            charts = feed.fetch_charts(country, type_, limit=100)
            if not charts:
                last_err = "empty charts"
                if attempt < retries:
                    time.sleep(delay)
                    print(f"  [retry {attempt}/{retries}] {country}/{type_}: 空结果，{delay}s 后重试")
                    continue
            return charts, None
        except Exception as e:
            last_err = repr(e)
            print(f"  [retry {attempt}/{retries}] {country}/{type_}: {str(e)[:100]}，{delay}s 后重试")
            if attempt < retries:
                time.sleep(delay)
    return None, last_err


def count_new(charts):
    now = datetime.datetime.now(datetime.timezone.utc)
    n = 0
    for r in charts:
        rd = r.get("releaseDate", "")
        if not rd:
            continue
        try:
            dd = (now - datetime.datetime.fromisoformat(rd.replace("Z", "+00:00"))).days
            if dd <= 180:
                n += 1
        except Exception:
            pass
    return n


def enrich_watch(charts, cache):
    """对当前段的 app_id 做 watch 支持检测；把 isWatch 写回 chart 字典。
    cache 结构：{app_id_str: dict_with_watch_key} —— 用 watch_support.is_watch 兼容新旧格式。
    cache 会被原地更新（缓存命中不写盘，新数据走 enrich 内部写盘）。
    """
    if not charts:
        return cache
    ids = [str(r.get("app_id")) for r in charts if r.get("app_id")]
    cache = watch_support.enrich(ids, base_cache=cache, progress_cb=None)
    for r in charts:
        aid = str(r.get("app_id"))
        r["isWatch"] = watch_support.is_watch(cache, aid)
    return cache


def main():
    os.makedirs(DATA, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    summary = []
    # 全程共用 watch 缓存：跨段复用 lookup 结果，避免重复请求
    watch_cache = watch_support.load_cache()
    new_ids_total = 0
    for country, type_ in MATRIX:
        d, err = fetch(country, type_)
        if d is None:
            print(f"[SKIP] {country}/{type_}: {err[:120]}")
            summary.append((country, type_, None, None))
            continue
        charts = d
        # watch 富化：cache 命中跳过；新 app_id 走 lookup（enrich 内部批量+落盘）
        before = len(watch_cache)
        watch_cache = enrich_watch(charts, watch_cache)
        new_ids_total += max(0, len(watch_cache) - before)
        nwatch = sum(1 for r in charts if r.get("isWatch"))
        fn = f"snapshot_{country}_{type_}_{ts}.json"
        json.dump({"ts": now_iso, "country": country, "type": type_, "charts": charts},
                  open(os.path.join(DATA, fn), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)
        nnew = count_new(charts)
        summary.append((country, type_, len(charts), nnew))
        print(f"[OK]   {country}/{type_:<6} apps={len(charts):>3} new(<=180d)={nnew:<3} watch={nwatch:<3} -> {fn}")
    ok = sum(1 for s in summary if s[2] is not None)
    print(f"\n采集完成：{ok}/{len(MATRIX)} 段成功 | watch 富化新增 {new_ids_total} 个 AppID（缓存总 {len(watch_cache)}）")
    return summary


if __name__ == "__main__":
    # 🔴 2026-11-22：进程内内存护栏（详见 mem_guard.py 顶部说明）。
    import mem_guard
    mem_guard.install(limit_mb=1200)
    main()
