#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""专题跟踪复核器 —— 「专题发布后，是加强了观点还是信号误读」
==========================================================================
🔴 需求来源（2026-11-23 用户原话）：
   「后续专题还需要有更新时机，是加强了观点 还是 信号误读，需要持续跟踪。」

🔴 本模块解决「下轨」。上轨（每天的榜单变化 → 专题候选）在 topic_signals.py。

═══ 一、为什么必须有「断言」字段 ═══════════════════════════════════════
   实测（5 份现有研究页）：全部只有「结论」，**零**「断言 / 观察指标 /
   跟踪记录 / 复核日期」字段 → 结论一旦写下就**永久冻结**，
   后续数据无论多强或多弱都无法裁决。
   例：research_antizuck.html 断言「病毒式流量尖峰，不是蓝海赛道」——
        这个断言**可以证伪**：若该品类后续有 ≥N 个独立开发者在大市场
        持续在榜，则「不是可长期经营的赛道」被推翻 → 判「观点被加强」；
        若它跌出所有大市场榜单 → 判「信号误读」（我们误读了尖峰）。
   🔴 铁律：**没有可观测指标的结论不进入跟踪**，只保留为一次性结论。

═══ 二、断言的写法（可证伪 + 可计算） ════════════════════════════════
   每条断言 = {命题, 指标, 方向, 阈值, 窗口}：
     命题    一句话，必须能被判真/假
     指标    可计算的量（见下表）
     方向    "gte"（实测 ≥ 阈值 → 成立）/ "lte"（≤ → 成立）
     阈值    数字
     窗口    回看天数
   可用指标（全部由 topic_signals 的事件流直接算出，不需额外采集）：
     theme_dev_count    该主题在窗口内的**独立开发者数**
     theme_app_count    该主题在窗口内的**不同 App 数**
     theme_event_count  事件总数
     theme_n_countries  涉及的大市场国家数
     theme_survivors    首次突破后**仍在大市场榜上**的 App 数（存活）
     theme_retention    存活率 = survivors / 首次突破 App 数
     category_dev_count 同品类的独立开发者数（宽口径对照）

═══ 三、四态裁决 ════════════════════════════════════════════════════
   仍成立(held)    实测在断言阈值附近，无实质变化 → 不写回（避免噪声）
   观点被加强(strengthened)
                   实测**明显超过**阈值 → 写回专题页，记录实测值
   需修正措辞(refine)
                   实测**明显低于**阈值但未归零 → 写回，提示措辞要改
   信号误读(misread)
                   实测归零 / 反向 → 写回，标注原信号被推翻
   🔴 判定必须用**相对量**（采集规模 17→63 国不影响阈值）。
      用「实测 / 阈值」的倍数 z：
        z ≥ 1.5  → 加强 · 0.67 ≤ z < 1.5 → 仍成立
        0 < z < 0.67 → 需修正 · z == 0 → 误读
      阈值来自**回测/实测**，不是拍脑袋。

═══ 四、写回纪律 ═════════════════════════════════════════════════════
   🔴 跟踪状态**每日重算**，但**只有跨过裁决阈值才写回专题页**，
      否则每天刷屏 → 专题页失去重点。
   🔴 写回是**追加**一条「跟踪记录」，不覆盖原结论 ——
      保留「当时的判断 + 后来的证伪」完整链条。
   🔴 四态判定必须**单元测试**（方向不能算反）。

用法：
  python3 topic_tracker.py --init-claims   # 初始化断言 sidecar 模板
  python3 topic_tracker.py --check          # 每日复核，输出裁决 JSON
  python3 topic_tracker.py --date 2026-11-20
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

from topic_signals import (                       # noqa: E402
    CANON_CATEGORY, STRICT_BIG_CCS, PUBLISHER_MIN_APPS,
    is_local_entity, index_snapshots, load_events, load_state,
    EVENT_SEMANTIC,
)

# ── 裁决参数 ───────────────────────────────────────────────────────────
# 🔴 判定阈值（倍数制，与采集规模无关）：
STRENGTHEN_Z = 1.5     # 实测/阈值 ≥ 此值 → 观点被加强
REFINE_Z = 0.67        # 0 < 实测/阈值 < 此值 → 需修正措辞
# 写回门槛：只有「加强 / 修正 / 误读」三种跨阈值状态才写回专题页
WRITE_BACK_STATES = ("strengthened", "refine", "misread")

CLAIMS_FILE = "_topic_claims.json"
TRACK_FILE = "_topic_tracking.json"
OUT_FILE = "topic_tracking.json"

# 🔴 主题 token 的规范化：候选里的 theme 是小写 token，
#    但同一模式可能有多个 token（camera / film / scanner 都指向相机类）。
#    断言里用 theme_groups 声明同义组。
THEME_ALIAS = {
    "camera": ["camera", "film", "cam"],
    "watch": ["watch", "recorder"],
    "qr": ["scan", "scanner", "qrcode"],
    "maker": ["maker", "generator"],
}


def resolve_themes(themes):
    """把断言里的 theme 展开为实际 token 集合（含同义组）。"""
    out = set()
    for t in themes:
        out.add(t.lower())
        out.update(THEME_ALIAS.get(t.lower(), []))
    return out


# ── 指标计算 ───────────────────────────────────────────────────────────
def survivors_on_date(app_ids, data_dir, data_date):
    """返回 {aid: 最佳名次} —— 这些 App 在**数据日当天**仍在大市场榜上。

    🔴 口径必须与页面「#名次」一致（都是数据日快照），不读实时。
    🔴 只查数据日当天的段（≤30 文件），内存与 IO 都很小。
    🔴 只看大市场（STRICT_BIG_CCS）—— 「在大市场活下来」才是存活。
    """
    if not app_ids:
        return {}
    want = str(data_date).replace("-", "")
    idx = index_snapshots(data_dir)
    segs = idx.get(want, [])
    out = {}
    for cc, typ, path in segs:
        if cc not in STRICT_BIG_CCS:
            continue
        try:
            with open(path, encoding="utf-8") as f:
                snap = json.load(f)
        except Exception:
            continue
        for ch in snap.get("charts", []):
            aid = ch.get("app_id")
            if aid not in app_ids:
                continue
            try:
                rank = int(ch.get("rank"))
            except (TypeError, ValueError):
                continue
            if aid not in out or rank < out[aid]:
                out[aid] = rank
    return out


def compute_metrics(events, claims, data_date, dev_apps=None,
                    data_dir=None):
    dev_apps = dev_apps or {}
    evs = [e for e in events
           if not e.get("excl") and e.get("sem") == EVENT_SEMANTIC]
    if data_date:
        evs = [e for e in evs if e["d"] <= data_date]

    results = []
    for cl in claims.get("claims", []):
        themes = resolve_themes(cl.get("themes", []))
        cats = {c.lower() for c in cl.get("categories", [])}
        win = int(cl.get("window_days", 30))

        # 取窗口内事件
        cutoff = _d(data_date)
        pool = []
        for e in evs:
            if cutoff and (cutoff - _d(e["d"])).days > win:
                continue
            if themes:
                toks = {t.lower() for t in re.findall(
                    r"[A-Za-z][A-Za-z0-9]{1,}", e.get("name") or "")}
                if not (themes & toks):
                    continue
            if cats and (e.get("cat") or "").lower() not in cats:
                continue
            pool.append(e)

        devs = {e["dev"] for e in pool if e.get("dev")}
        apps = {e["aid"] for e in pool if e.get("aid")}
        ccs = {e["cc"] for e in pool if e.get("cc")}
        # 存活：这些 App 在**数据日当天**仍在大市场榜上
        survivors = survivors_on_date(apps, data_dir, data_date) if data_dir else {}

        metric = cl.get("metric", "theme_dev_count")
        values = {
            "theme_dev_count": len(devs),
            "theme_app_count": len(apps),
            "theme_event_count": len(pool),
            "theme_n_countries": len(ccs),
            "theme_survivors": len(survivors),
            "theme_retention": (round(len(survivors) / len(apps), 3)
                                if apps else 0.0),
        }
        results.append({
            "id": cl.get("id"),
            "topic": cl.get("topic"),
            "metric": metric,
            "value": values.get(metric, 0),
            "all_values": values,
            "window_days": win,
            "themes": sorted(themes),
        })
    return results


def _d(s):
    s = str(s).replace("-", "")
    if len(s) != 8:
        return None
    return datetime.date(int(s[:4]), int(s[4:6]), int(s[6:8]))


# ── 裁决 ───────────────────────────────────────────────────────────────
def judge(metric_value, threshold, direction="gte"):
    """四态裁决。🔴 方向不能算反 —— 有单元测试（test_guards.py）。"""
    if direction == "lte":
        if metric_value == 0:
            return "misread"
        z = threshold / metric_value if metric_value else 0
    else:  # gte
        if metric_value == 0:
            return "misread"
        z = metric_value / threshold if threshold else 0
    if z >= STRENGTHEN_Z:
        return "strengthened"
    if z < REFINE_Z:
        return "refine"
    return "held"


STATE_LABEL = {
    "held": "结论仍成立",
    "strengthened": "观点被加强",
    "refine": "需修正措辞",
    "misread": "信号误读",
}


# ── 断言 sidecar ──────────────────────────────────────────────────────
DEFAULT_CLAIMS = {
    "version": 1,
    "note": ("专题断言登记表。每条断言必须【可证伪】：指标可从榜单快照"
             "直接算出。🔴 无可观测指标的结论不要写进这里 —— 留在专题页正文，"
             "但不进跟踪体系。"),
    "claims": [
        {
            "id": "antizuck_viral_spike",
            "topic": "research_antizuck.html",
            "title": "反智能眼镜扫描是病毒式尖峰，不是可长期经营的赛道",
            "themes": ["scanner", "scan"],
            "categories": ["Utilities"],
            "metric": "theme_app_count",
            "direction": "gte",
            "threshold": 5,
            "window_days": 30,
            "read": ("若 30 天内 Utilities 品类出现 ≥5 个独立开发者做的"
                     "「扫描/检测」类 App 在大市场榜上，则「只有热点尖峰、"
                     "无可复制市场」的判断被推翻。"),
        },
        {
            "id": "sensor_tool_red_ocean",
            "topic": "research_sensor_competition.html",
            "title": "传感器小工具赛道竞争度高于焦虑感所示",
            "themes": ["sensor", "tracker", "monitor"],
            "categories": ["Utilities", "Health & Fitness", "Medical"],
            "metric": "theme_dev_count",
            "direction": "gte",
            "threshold": 6,
            "window_days": 30,
            "read": ("若 30 天内有 ≥6 个独立开发者做传感器/追踪类工具"
                     "在大市场榜上，则「看着热其实已红海」的判断被推翻。"),
        },
        {
            "id": "filter_meta_lut",
            "topic": "opportunity_2026-11-05_v9_photo_filter_metapreset.html",
            "title": "相机滤镜方向存在「元滤镜」机会：AI 生成 LUT 让用户自定义滤镜成为可能",
            "themes": ["camera", "film", "filter"],
            "categories": ["Photo & Video"],
            "metric": "theme_dev_count",
            "direction": "gte",
            "threshold": 4,
            "window_days": 60,
            "read": ("若 60 天内有 ≥4 个独立开发者做相机/滤镜类 App 在大市场榜上，"
                     "说明该细分已被验证（元滤镜机会真实存在）；"
                     "若持续 ≤2 个，则只是零散尝试，需修正为「个体现象」。"),
        },
        {
            "id": "film_camera_niche",
            "topic": "topic_film_camera.html",
            "title": "胶片相机 App 是一个正在被多人独立验证的细分模式",
            "themes": ["film", "camera"],
            "categories": ["Photo & Video"],
            "metric": "theme_dev_count",
            "direction": "gte",
            "threshold": 4,
            "window_days": 60,
            "read": ("若 60 天内有 ≥4 个独立开发者做胶片/相机类 App 在大市场榜上，"
                     "则该细分模式成立；若持续下滑至 1–2 个，则需修正为"
                     "「个例而非模式」。"),
        },
    ],
}


def load_claims(data_dir):
    p = os.path.join(data_dir, CLAIMS_FILE)
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return DEFAULT_CLAIMS


def save_claims(data_dir, claims):
    p = os.path.join(data_dir, CLAIMS_FILE)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(claims, f, ensure_ascii=False, indent=2)
    return p


def load_tracking(data_dir):
    p = os.path.join(data_dir, TRACK_FILE)
    if not os.path.exists(p):
        return {"history": {}, "last_states": {}}
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def save_tracking(data_dir, tr):
    p = os.path.join(data_dir, TRACK_FILE)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(tr, f, ensure_ascii=False, indent=2)
    return p


# ── 主流程 ─────────────────────────────────────────────────────────────
def run(data_dir, data_date=None):
    claims = load_claims(data_dir)
    events = load_events(data_dir)
    state = load_state(data_dir)
    if not data_date:
        data_date = state.get("last_date") or ""
    if not data_date:
        return {"ok": False, "error": "no data_date"}

    from topic_signals import dev_app_counts
    dev_apps = dev_app_counts(data_dir, {e["d"] for e in events})

    metrics = compute_metrics(events, claims, data_date, dev_apps,
                               data_dir=data_dir)
    tracking = load_tracking(data_dir)

    verdicts = []
    for m in metrics:
        cl = next((c for c in claims["claims"] if c.get("id") == m["id"]), {})
        threshold = float(cl.get("threshold", 1))
        direction = cl.get("direction", "gte")
        state_ = judge(m["value"], threshold, direction)
        prev = tracking.get("last_states", {}).get(m["id"])
        changed = (prev is not None and prev != state_)
        verdicts.append({
            "id": m["id"],
            "topic": cl.get("topic"),
            "title": cl.get("title"),
            "metric": m["metric"],
            "value": m["value"],
            "threshold": threshold,
            "direction": direction,
            "state": state_,
            "state_label": STATE_LABEL[state_],
            "prev_state": prev,
            "changed": changed,
            "window_days": m["window_days"],
            "all_values": m["all_values"],
            "read": cl.get("read"),
        })

    # 写回纪律：只有跨阈值状态才追加记录
    write_back = [v for v in verdicts if v["state"] in WRITE_BACK_STATES]
    history = tracking.setdefault("history", {})
    for v in write_back:
        h = history.setdefault(v["id"], [])
        # 同一天同一状态不重复记录
        if h and h[-1]["date"] == data_date and h[-1]["state"] == v["state"]:
            continue
        h.append({
            "date": data_date,
            "state": v["state"],
            "state_label": v["state_label"],
            "value": v["value"],
            "threshold": v["threshold"],
            "metric": v["metric"],
        })
    tracking["last_states"] = {v["id"]: v["state"] for v in verdicts}
    save_tracking(data_dir, tracking)

    out = {
        "meta": {
            "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
            "data_date": data_date,
            "claims": len(claims.get("claims", [])),
            "params": {
                "strengthen_z": STRENGTHEN_Z,
                "refine_z": REFINE_Z,
                "write_back_states": list(WRITE_BACK_STATES),
            },
        },
        "verdicts": verdicts,
        "history": history,
        "summary": {
            "held": sum(1 for v in verdicts if v["state"] == "held"),
            "strengthened": sum(1 for v in verdicts if v["state"] == "strengthened"),
            "refine": sum(1 for v in verdicts if v["state"] == "refine"),
            "misread": sum(1 for v in verdicts if v["state"] == "misread"),
            "write_back": len(write_back),
        },
    }
    # 🔴 输出到**站点根目录**（不是 data/）—— data/ 被 nginx 屏蔽，
    #    专题页的 JS 拉不到 → 跟踪区会显示「数据暂不可用」。
    #    实测：https://opening.yan.pub/data/xxx.json → 404，
    #         https://opening.yan.pub/xxx.json → 200。
    p = os.path.join(BASE, OUT_FILE)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    out["out"] = p
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default=os.path.join(BASE, "data"))
    ap.add_argument("--date", help="数据日 YYYY-MM-DD（默认取状态里的最后一天）")
    ap.add_argument("--init-claims", action="store_true", help="写出断言 sidecar 模板")
    ap.add_argument("--check", action="store_true", help="每日复核（默认）")
    args = ap.parse_args()

    data_dir = args.data_dir
    os.makedirs(data_dir, exist_ok=True)

    if args.init_claims:
        p = save_claims(data_dir, DEFAULT_CLAIMS)
        print(json.dumps({"ok": True, "claims": p}, ensure_ascii=False))
        return

    res = run(data_dir, args.date)
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
