#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Apple iTunes Lookup 缓存（watch + 完整元数据）
================================================
Apple 没有独立的 watchOS 榜单 API。但 iTunes lookup API 同时返回
supportedDevices（含 Watch4-Watch4 等标记）和 userRatingCount / averageUserRating /
price / formattedPrice / primaryGenreName 等元数据 —— 一次 lookup 同时支持两种用途。

watch 判定：`any(d.lower().startswith("watch") for d in supported_devices)`
实测：AutoSleep ✓ / Peloton ✓ / WorkOutDoors ✓ / TikTok ✗ / Candy Crush ✗

缓存结构（data/lookup_cache.json）：
  {
    "_meta": {"version": 2, "updated_at": int, ...},
    "ids": { app_id_str: {
              "watch": bool,
              "userRatingCount": int | None,
              "averageUserRating": float | None,
              "price": float | None,
              "formattedPrice": str | None,
              "primaryGenreName": str | None,
              "currentVersionReleaseDate": str | None,
              "version": str | None,
              "fileSizeBytes": int | None,
              "releaseDate": str | None,
              "trackName": str | None,
            }, ... }
  }

老版本（纯 {id: bool} 的 watch_cache.json）也会被 load_cache() 兼容读取，
但新写入统一走 lookup_cache.json。
"""
import json
import os
import time
import urllib.request
import urllib.error

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")
LEGACY_CACHE = os.path.join(DATA, "watch_cache.json")
CACHE = os.path.join(DATA, "lookup_cache.json")

LOOKUP_URL = "https://itunes.apple.com/lookup?id={ids}&country=us"


def is_watch_app(supported_devices):
    if not supported_devices:
        return False
    return any(isinstance(d, str) and d.lower().startswith("watch") for d in supported_devices)


def _normalize(record):
    """从 iTunes lookup 的单条 record 抽取本项目用到的字段。"""
    return {
        "watch": is_watch_app(record.get("supportedDevices") or []),
        "userRatingCount": record.get("userRatingCount"),
        "averageUserRating": record.get("averageUserRating"),
        "price": record.get("price"),
        "formattedPrice": record.get("formattedPrice", ""),
        "primaryGenreName": record.get("primaryGenreName", ""),
        "currentVersionReleaseDate": record.get("currentVersionReleaseDate", ""),
        "version": record.get("version", ""),
        "fileSizeBytes": record.get("fileSizeBytes"),
        "releaseDate": record.get("releaseDate", ""),
        "trackName": record.get("trackName", ""),
    }


def load_cache():
    """加载 lookup 缓存。返回 {app_id_str: normalized_dict}。

    兼容老 watch_cache.json（{id: bool} 格式）与 lookup_cache.json 中残留的 bool 值
    —— 一律转成新结构 {id: {"watch": bool}}，缺其他字段的会被下次 enrich 补全。
    """
    raw = _read_cache_raw()
    if raw is None:
        return {}
    # 新格式：{"_meta":..., "ids": {id: dict_or_bool}}
    if "ids" in raw and isinstance(raw["ids"], dict):
        out = {}
        for k, v in raw["ids"].items():
            if isinstance(v, dict):
                out[str(k)] = v
            elif isinstance(v, bool):
                out[str(k)] = {"watch": v}
        return out
    # 极老格式：纯 {id: bool}
    return {str(k): (v if isinstance(v, dict) else {"watch": bool(v)}) for k, v in raw.items()}


def _read_cache_raw():
    if os.path.exists(CACHE):
        try:
            return json.load(open(CACHE, encoding="utf-8"))
        except Exception:
            pass
    if os.path.exists(LEGACY_CACHE):
        try:
            return json.load(open(LEGACY_CACHE, encoding="utf-8"))
        except Exception:
            pass
    return None


def save_cache(cache, meta=None):
    """原子写盘（先写 .tmp 再 rename）。"""
    os.makedirs(DATA, exist_ok=True)
    payload = {"_meta": {"version": 2, "updated_at": int(time.time()), **(meta or {})},
               "ids": {str(k): v for k, v in cache.items()}}
    tmp = CACHE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CACHE)


def _lookup_batch(ids, timeout=20, retries=2):
    """单次请求最多 200 个 id（Apple lookup URL 长度限制）。
    返回 {app_id_str: full_record_dict}，失败返回 ({}, err)。
    """
    url = LOOKUP_URL.format(ids=",".join(str(i) for i in ids))
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                results = json.loads(r.read().decode("utf-8")).get("results") or []
            return {str(r["trackId"]): r for r in results}, None
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            last_err = repr(e)
            if attempt < retries:
                time.sleep(1.5)
    return {}, last_err


def enrich(ids, *, base_cache=None, progress_cb=None, batch_size=200, delay=0.2):
    """对 ids 批量 lookup，缺失的才发请求。返回合并后的完整 cache。

    cache 结构：{app_id_str: {watch, userRatingCount, averageUserRating, ...}}
    调用方拿 cache.get(id, {}).get("watch") 判断 watch。
    """
    cache = dict(base_cache) if base_cache is not None else load_cache()
    # 规范化任何残留的 bool → {"watch": bool}
    for k, v in list(cache.items()):
        if not isinstance(v, dict):
            cache[k] = {"watch": bool(v)}
    # 缺关键元数据（userRatingCount）才重新 lookup
    missing = [str(i) for i in ids
               if str(i) not in cache
               or "userRatingCount" not in cache.get(str(i), {})
               or cache.get(str(i), {}).get("userRatingCount") is None]
    if not missing:
        return cache
    total = len(missing)
    ok = 0
    fail = 0
    new_added = 0
    for off in range(0, total, batch_size):
        batch = missing[off:off + batch_size]
        results_map, err = _lookup_batch(batch)
        if err:
            # 整批失败：保守处理 —— 写入最小可用结构（watch=False，无评分）
            for aid in batch:
                if aid not in cache:
                    cache[aid] = {"watch": False}
                    new_added += 1
            fail += len(batch)
        else:
            for aid in batch:
                rec = results_map.get(aid)
                if rec is not None:
                    cache[aid] = _normalize(rec)
                    new_added += 1
                else:
                    # lookup 返回了结果但该 id 不在 results（id 不存在）
                    cache[aid] = {"watch": False}
                    new_added += 1
            ok += len(batch)
        if progress_cb:
            progress_cb(min(off + batch_size, total), total, ok, fail)
        if off + batch_size < total:
            time.sleep(delay)
    save_cache(cache, meta={"last_enrich_count": new_added})
    return cache


def is_watch(cache, app_id):
    """从 cache 字典查某个 app_id 的 watch 判定（兼容调用旧接口）。"""
    rec = cache.get(str(app_id))
    if rec is None:
        return False
    if isinstance(rec, dict):
        return bool(rec.get("watch", False))
    return bool(rec)  # 老格式纯 bool


def lookup_one(app_id, *, timeout=15):
    """单条查询（不走缓存），返回 normalized dict 或 None（失败）。"""
    results_map, err = _lookup_batch([app_id], retries=1)
    if err:
        return None
    rec = results_map.get(str(app_id))
    if rec is None:
        return {"watch": False}
    return _normalize(rec)


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("用法: python3 watch_support.py <app_id[,app_id,...]>")
        raise SystemExit(0)
    ids = [int(x) for x in sys.argv[1].split(",") if x.strip().isdigit()]
    cache = enrich(ids)
    for i in ids:
        rec = cache.get(str(i), {})
        print(f"  {i}: watch={rec.get('watch')} ratings={rec.get('userRatingCount')} "
              f"avg={rec.get('averageUserRating')} price={rec.get('formattedPrice')} "
              f"genre={rec.get('primaryGenreName')}")