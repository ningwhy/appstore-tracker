#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
美国区付费榜 Top100 实时看板 —— 零依赖本地服务（Python 标准库）
================================================================
- 读取 appstore-tracker/data/ 下带时间戳的快照文件（由每日自动化任务写入）
- 提供 /api/snapshots（历史+排名变化计算）与 /api/refresh（实时拉取最新榜）
- 前端 index.html 轮询自动刷新，可点「立即刷新」触发实时采集

运行：python3 server.py  （默认 http://127.0.0.1:8799）
"""
import json
import os
import datetime
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse
import appstore_feed as feed

# ------------------------- 配置 -------------------------
BASE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE, "data")
PORT = 8799
REFRESH_LOCK = threading.Lock()

os.makedirs(DATA_DIR, exist_ok=True)


# ------------------------- 快照读写 -------------------------
def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def list_snapshot_files():
    return sorted(
        f for f in os.listdir(DATA_DIR)
        if f.startswith("snapshot_") and f.endswith(".json")
    )


def load_snapshots():
    snaps = []
    for f in list_snapshot_files():
        try:
            d = json.load(open(os.path.join(DATA_DIR, f), encoding="utf-8"))
            if "charts" in d:
                snaps.append(d)
        except Exception:
            pass
    snaps.sort(key=lambda x: x.get("ts", ""))
    return snaps


def save_snapshot(charts, country="us", type_="paid"):
    ts = now_iso()
    fn = "snapshot_" + datetime.datetime.now().strftime("%Y%m%d_%H%M%S") + ".json"
    path = os.path.join(DATA_DIR, fn)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"ts": ts, "country": country, "type": type_, "charts": charts},
                  f, ensure_ascii=False, indent=2)
    return path


def fetch_charts(country="us", type_="paid", limit=100):
    """实时拉取最新榜单（项目内联取数，无外部依赖）。"""
    return feed.fetch_charts(country, type_, limit=limit)


# ------------------------- 分析计算 -------------------------
def days_ago(release_date):
    if not release_date:
        return None
    try:
        dt = datetime.datetime.fromisoformat(release_date.replace("Z", "+00:00"))
        return (datetime.datetime.now(datetime.timezone.utc) - dt).days
    except Exception:
        return None


def compute(snaps):
    """返回看板所需的全部派生数据。"""
    if not snaps:
        return {"has_data": False}
    latest = snaps[-1]
    charts = latest["charts"]

    # 首发日期代理
    for r in charts:
        r["_days"] = days_ago(r.get("releaseDate", ""))
    recent = [r for r in charts if r["_days"] is not None and r["_days"] <= 180]
    recent.sort(key=lambda x: x["_days"])
    standout = [r for r in recent if r["_days"] <= 30 and r["rank"] <= 70]

    # 排名变化（需 >=2 快照）
    movement = []
    if len(snaps) >= 2:
        prev = {r["app_id"]: r["rank"] for r in snaps[-2]["charts"] if r.get("app_id")}
        names = {r["app_id"]: r["name"] for r in snaps[-2]["charts"] if r.get("app_id")}
        for r in charts:
            aid = r["app_id"]
            before = prev.get(aid)
            after = r["rank"]
            delta = (before - after) if before is not None else None  # 正=上升
            movement.append({
                "app_id": aid, "name": r["name"], "developer": r["developer"],
                "rank_before": before, "rank_after": after, "delta": delta,
                "is_new": before is None,
            })
        # 排序：新进榜单优先，其次 delta 大者优先
        movement.sort(key=lambda x: (0 if x["is_new"] else 1, -(x["delta"] or -9999)))

    # 分类分布
    from collections import Counter
    cat = Counter(r["category"] for r in charts)
    category_dist = [{"category": k, "count": v} for k, v in cat.most_common()]

    return {
        "has_data": True,
        "latest_ts": latest.get("ts"),
        "country": latest.get("country"),
        "type": latest.get("type"),
        "count": len(charts),
        "snapshots_total": len(snaps),
        "recent_count": len(recent),
        "standout_count": len(standout),
        "charts": charts,
        "recent": recent,
        "standout": standout,
        "movement": movement,
        "has_movement": len(snaps) >= 2,
        "category_dist": category_dist,
    }


# ------------------------- HTTP 处理 -------------------------
class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False)
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path in ("/", "/index.html"):
            try:
                with open(os.path.join(BASE, "index.html"), "rb") as f:
                    self._send(200, f.read(), "text/html; charset=utf-8")
            except FileNotFoundError:
                self._send(404, "index.html not found")
            return
        if path == "/api/snapshots":
            self._send(200, compute(load_snapshots()))
            return
        if path == "/api/refresh":
            with REFRESH_LOCK:
                try:
                    charts = fetch_charts()
                    path_saved = save_snapshot(charts)
                    result = compute(load_snapshots())
                    result["saved_to"] = os.path.basename(path_saved)
                    self._send(200, result)
                except Exception as e:
                    self._send(500, {"error": str(e)})
            return
        self._send(404, {"error": "not found"})

    def log_message(self, *args):
        pass


def main():
    srv = HTTPServer(("127.0.0.1", PORT), Handler)
    print(f"[dashboard] http://127.0.0.1:{PORT}  (Ctrl+C 退出)")
    srv.serve_forever()


if __name__ == "__main__":
    main()
