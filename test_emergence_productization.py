#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P0-3 回归测试：新涌现管线必须产品化落地，而不是继续写 /tmp。

锁死四件事：
  P1 四个阶段的默认输入/输出都在站点根目录，不在 /tmp。
  P2 编排器所有产物路径都在站点根目录。
  P3 HTML 渲染包含关键区块，并对 App 名/开发者名做转义。
  P4 首页与 cron 配置确实接入 emergence.html / 10:15。
  P5 API Key 读取跳过中文注释行，绝不拼进 Authorization header。
"""
import os
import pathlib
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import emit_emergence  # noqa: E402
import run_emergence_pipeline  # noqa: E402
import scan_new_emergence  # noqa: E402
import score_emergence  # noqa: E402
import verify_diffusion  # noqa: E402
import opportunity_contract  # noqa: E402

FAILED = []
PASSED = []


def check(name, cond, detail=""):
    if cond:
        PASSED.append(name)
        print("  ok   %s" % name)
    else:
        FAILED.append((name, detail))
        print("  FAIL %s %s" % (name, detail))


def under_base(path):
    try:
        return os.path.commonpath([os.path.abspath(path), HERE]) == HERE
    except ValueError:
        return False


# ── P1：默认路径 ──────────────────────────────────────────────────────
print("[P1] 四阶段默认路径不在 /tmp")
defaults = [
    ("scan.DEFAULT_OUT", scan_new_emergence.DEFAULT_OUT),
    ("verify.DEFAULT_CANDIDATES", verify_diffusion.DEFAULT_CANDIDATES),
    ("verify.DEFAULT_OUT", verify_diffusion.DEFAULT_OUT),
    ("score.DEFAULT_IN", score_emergence.DEFAULT_IN),
    ("score.DEFAULT_OUT", score_emergence.DEFAULT_OUT),
    ("emit.DEFAULT_IN", emit_emergence.DEFAULT_IN),
    ("emit.DEFAULT_OUT", emit_emergence.DEFAULT_OUT),
    ("emit.DEFAULT_HTML", emit_emergence.DEFAULT_HTML),
]
for name, path in defaults:
    check("P1 %s 在站点根目录" % name, under_base(path), str(path))
    check("P1 %s 不在 /tmp" % name, not str(path).startswith("/tmp"), str(path))

# ── P2：编排器产物 ────────────────────────────────────────────────────
print()
print("[P2] run_emergence_pipeline 产物全部落站点根目录")
for name, path in run_emergence_pipeline.OUTPUTS.items():
    check("P2 %s 在站点根目录" % name, under_base(path), str(path))
    check("P2 %s 不在 /tmp" % name, not str(path).startswith("/tmp"), str(path))
check("P2 HTML 产物名为 emergence.html",
      os.path.basename(run_emergence_pipeline.OUTPUTS["html"]) == "emergence.html")
check("P2 JSON 产物名为 emergence_report.json",
      os.path.basename(run_emergence_pipeline.OUTPUTS["report"]) == "emergence_report.json")

# ── P3：HTML 渲染与转义 ───────────────────────────────────────────────
print()
print("[P3] render_html 输出完整页面且转义动态文本")
row = {
    "id": "1000000001",
    "name": "<script>alert(1)</script>",
    "developer": "Indie <Dev>",
    "category": "Games",
    "isGame": True,
    "releaseDays": 6,
    "chartDays": 4,
    "charts": ["free"],
    "bigHits": ["us"],
    "wLive": 2.0,
    "url": "https://apps.apple.com/app/id1000000001",
    "signalType": "A_新品首发",
    "score": {
        "total": 99, "speed": 30, "reach": 15, "rank": 25,
        "big": 14, "bonus": 10, "penalty": 0, "trajectory": 13,
    },
    "verify": {
        "liveNcc": 37,
        "postExpansionAddedCcs": 20,
        "trajectory": {
            "qualified": True,
            "shape": "先铺量再提排名",
            "coverBeforeRank": True,
            "reentryDetected": False,
            "firstWRank": 23.0,
            "lastWRank": 2.0,
            "rankRiseSpeed": 7.0,
            "firstNcc": 17,
            "lastNcc": 37,
        },
    },
}
out = {
    "dataDate": "2026-11-25",
    "window": ["2026-11-16", "2026-11-25"],
    "expansionDays": ["2026-11-21"],
    "chartWeight": {"free": 1.0, "paid": 0.85, "grossing": 0.9},
    "trajectoryFilter": {"MIN_STABLE_OBS": 2, "RANK_COLLAPSE": -10, "MAX_SCORE": 15},
    "funnel": {
        "firstHits": 100, "excludedSubjects": 5, "candidates": 95,
        "passedGate": 10, "verified": 10, "realDiffusion": 4,
        "scaledOut": 1, "trajectoryRejected": 1, "subjectRejected": 1,
        "scored": 1,
    },
    "total": 1,
    "byLine": {"game": [row], "nongame": []},
    "signalTypes": {"A_新品首发": [row], "B_老品出海": []},
    "paidOnly": [],
    "gameCategories": {"Puzzle": 1},
    "nongameCategories": {},
    "rows": [row],
}
html_text = emit_emergence.render_html(out)
check("P3.1 包含页面标题", "新涌现机会" in html_text)
check("P3.2 包含数据日", "2026-11-25" in html_text)
check("P3.3 包含窗口", "2026-11-16" in html_text and "2026-11-25" in html_text)
check("P3.4 App 名被转义", "&lt;script&gt;" in html_text)
# 🔴 11-25：页面现在自带两个合法 script 标签（fallback JSON + app_hover.js）。
#    旧断言 "<script>" not in html_text 会把合法标签也误判成注入；
#    真正要防的是用户提供的 App 名里那段未转义脚本。
check("P3.5 不出现未转义的用户注入 script",
      "<script>alert(1)</script>" not in html_text)
check("P3.6 开发者名被转义", "Indie &lt;Dev&gt;" in html_text)
check("P3.7 包含轨迹形态", "先铺量再提排名" in html_text)
check("P3.8 包含轨迹分", "轨迹" in html_text)
check("P3.9 包含付费榜独占说明", "付费榜独占" in html_text)
check("P3.10 是完整 HTML", html_text.startswith("<!DOCTYPE html>"))
check("P3.11 漏斗从双口径命中开始", "双口径命中 100" in html_text)
check("P3.12 漏斗逐段到计分", "真扩散 4" in html_text and "计分 1" in html_text)
check("P3.13 不再出现「扫描 N」假漏斗", "扫描 100" not in html_text)
check("P3.14 卡片链接走七麦 appid 路径（上游 Apple url 必须被忽略）",
      "www.qimai.cn/app/baseinfo/appid/1000000001/country/" in html_text
      and "apps.apple.com" not in html_text)
check("P3.15 引入全站 hover 组件", 'app_hover.js?v=' in html_text)
check("P3.16 注入兜底明细且内联 JSON 已转义 <",
      '__emergenceFallback' in html_text and "\\u003cscript" in html_text)
check("P3.17 兜底明细含该 App 的真实字段",
      "Indie \\u003cDev\\u003e" in html_text and '"liveNcc":37' in html_text)

# ── P4：首页与 cron 配置 ──────────────────────────────────────────────
print()
print("[P4] 首页报告地图 / 时刻表 / cron / ignore 均已接入")
build_index_src = pathlib.Path(HERE, "build_index.py").read_text(encoding="utf-8")
cron_src = pathlib.Path(HERE, "setup_cron.sh").read_text(encoding="utf-8")
ignore_src = pathlib.Path(HERE, ".gitignore").read_text(encoding="utf-8")
check("P4.1 build_index 有 emergence.html 卡片", 'card("emergence.html"' in build_index_src)
check("P4.2 build_index 有占位页生成", "ensure_emergence_placeholder()" in build_index_src)
check("P4.3 时刻表含 10:15", '"10:15"' in build_index_src)
check("P4.4 setup_cron 含 OPENING_EMERGENCE", "OPENING_EMERGENCE" in cron_src)
check("P4.5 setup_cron 调度 10:15", "15 10 * * *" in cron_src)
check("P4.6 setup_cron 调用编排器", "run_emergence_pipeline.py" in cron_src)
check("P4.7 .gitignore 排除 emergence.html", "emergence.html" in ignore_src)
check("P4.8 .gitignore 排除最终 JSON", "emergence_report.json" in ignore_src)
check("P4.9 setup_cron 含 10:30 口径审计",
      "OPENING_CONTRACT_AUDIT" in cron_src
      and "check_opportunity_contract.py" in cron_src)
check("P4.10 .gitignore 排除 P1-3 回测产物", "recall_backtest.json" in ignore_src)

# ── P5：API Key 读取（中文注释行事故回归） ────────────────────────────
# 事故：api_keys.txt 首行是中文说明，整文件 .strip() 会把中文拼进
# Authorization header → urllib latin-1 编码抛 UnicodeEncodeError。
print()
print("[P5] api_keys.txt 中文注释不得进入 Authorization header")


def key_from(mod, content, env=""):
    """在隔离临时目录里真调用 mod._api_key()，用完恢复模块全局。"""
    saved_base, saved_key = mod.BASE, mod.API_KEY
    try:
        with tempfile.TemporaryDirectory() as d:
            pathlib.Path(d, "api_keys.txt").write_text(content, encoding="utf-8")
            mod.BASE, mod.API_KEY = d, env
            return mod._api_key()
    finally:
        mod.BASE, mod.API_KEY = saved_base, saved_key


MODS = [("scan", scan_new_emergence), ("verify", verify_diffusion)]
COMMENT_FILE = "# 自动生成的 API Key，可在此追加多行；admin: 前缀表示管理员\n\nT0KEN_ASCII_ONLY_32_CHARS_XYZ\n"
for tag, mod in MODS:
    k = key_from(mod, COMMENT_FILE)
    check("P5.1 %s 跳过中文注释行" % tag, k == "T0KEN_ASCII_ONLY_32_CHARS_XYZ", repr(k))
    check("P5.2 %s key 全 ASCII" % tag, all(ord(c) < 128 for c in k), repr(k))
    check("P5.3 %s key 无中文" % tag, not any(ord(c) > 127 for c in k), repr(k))
    try:
        ("Bearer " + k).encode("latin-1")
        ok_header = True
    except UnicodeEncodeError:
        ok_header = False
    check("P5.4 %s Authorization 可 latin-1 编码" % tag, ok_header, repr(k))
    k2 = key_from(mod, "# 说明\nadmin: ADMIN_TOKEN_123\n")
    check("P5.5 %s 处理 admin: 前缀" % tag, k2 == "ADMIN_TOKEN_123", repr(k2))
    k3 = key_from(mod, COMMENT_FILE, env="ENV_PRIORITY_KEY")
    check("P5.6 %s 环境变量优先" % tag, k3 == "ENV_PRIORITY_KEY", repr(k3))
    try:
        key_from(mod, "# 只有注释，没有有效 key\n")
        no_key_raises = False
    except SystemExit:
        no_key_raises = True
    check("P5.7 %s 无有效 key 时显式报错" % tag, no_key_raises)

# ── P6：编排器不得把陈旧产物 / 占位页当成功 ──────────────────────────
print()
print("[P6] run_step 新鲜度 + assert_outputs 占位页识别")
check("P6.1 真实报告标记已定义",
      "<title>新涌现机会 · App Store 多市场榜单</title>" in run_emergence_pipeline.REAL_PAGE_MARKERS)
check("P6.2 占位页文案已定义",
      run_emergence_pipeline.PLACEHOLDER_TEXT == "今日报告正在生成")

saved_base = run_emergence_pipeline.BASE
try:
    with tempfile.TemporaryDirectory() as d:
        run_emergence_pipeline.BASE = d
        env = os.environ.copy()
        stale = os.path.join(d, "stale.json")
        pathlib.Path(stale).write_text("{}", encoding="utf-8")
        os.utime(stale, (time.time() - 86400, time.time() - 86400))
        # 假脚本：退出码 0 但什么都不写 —— 旧逻辑只看 exists 会误判成功
        noop = os.path.join(d, "_noop.py")
        pathlib.Path(noop).write_text("pass\n", encoding="utf-8")
        try:
            run_emergence_pipeline.run_step(
                "noop", "_noop.py", [], 30, env, [], stale)
            stale_rejected = False
        except RuntimeError as e:
            stale_rejected = "本轮已刷新=False" in str(e)
        check("P6.3 陈旧产物不得冒充本轮结果", stale_rejected)

        fresh = os.path.join(d, "fresh.json")
        writer = os.path.join(d, "_writer.py")
        pathlib.Path(writer).write_text(
            "import pathlib,sys\npathlib.Path(sys.argv[1]).write_text('{\"ok\":1}')\n",
            encoding="utf-8")
        steps = []
        run_emergence_pipeline.run_step(
            "writer", "_writer.py", [fresh], 30, env, steps, fresh)
        check("P6.4 本轮真重写才算成功", steps[0]["ok"] and steps[0]["refreshed"])
finally:
    run_emergence_pipeline.BASE = saved_base

# 占位页必须被 assert_outputs 拒绝（真调用，不是读源码文本）
saved_out = run_emergence_pipeline.OUTPUTS
try:
    with tempfile.TemporaryDirectory() as d:
        rp, hp = os.path.join(d, "r.json"), os.path.join(d, "h.html")
        pathlib.Path(rp).write_text('{"total":1,"dataDate":"2026-11-25"}', encoding="utf-8")
        pathlib.Path(hp).write_text(
            '<!DOCTYPE html><title>新涌现机会</title>今日报告正在生成', encoding="utf-8")
        run_emergence_pipeline.OUTPUTS = dict(saved_out, report=rp, html=hp)
        try:
            run_emergence_pipeline.assert_outputs()
            placeholder_rejected = False
        except RuntimeError as e:
            placeholder_rejected = "占位页" in str(e)
        check("P6.5 占位页被识别并拒绝", placeholder_rejected)
        pathlib.Path(hp).write_text(
            '<!DOCTYPE html><title>新涌现机会 · App Store 多市场榜单</title>'
            '生成器：emit_emergence.py', encoding="utf-8")
        rep = run_emergence_pipeline.assert_outputs()
        check("P6.6 真实报告可正常通过", rep["total"] == 1)
finally:
    run_emergence_pipeline.OUTPUTS = saved_out

# ── P7：漏斗算术自检（数字对不上必须直接失败） ────────────────────────
print()
print("[P7] 漏斗逐段自洽，不再用下游 total 冒充扫描数")
fake_src = {"total": 10, "realDiffusion": [1, 2, 3, 4]}
fake_scan = {"firstHits": 100, "excludedSubjects": 5,
             "candidates": 95, "passedGate": 10}
f_ok = score_emergence.build_funnel(fake_scan, fake_src, 1, 1, 1, 1)
check("P7.1 四项去向合计 == 真扩散",
      f_ok["scaledOut"] + f_ok["trajectoryRejected"]
      + f_ok["subjectRejected"] + f_ok["scored"] == f_ok["realDiffusion"])
check("P7.2 上游计数被透传", f_ok["firstHits"] == 100 and f_ok["verified"] == 10)
check("P7.3 不含旧的 scanned 假字段", "scanned" not in f_ok)
try:
    score_emergence.build_funnel(fake_scan, fake_src, 1, 1, 0, 1)
    inconsistent_fails = False
except opportunity_contract.ContractViolation as e:
    # 🔴 P1-2：算术自检已下沉到口径唯一出处，异常类型与文案都由此定义。
    inconsistent_fails = "算术不自洽" in str(e)
check("P7.4 数字对不上时抛 ContractViolation", inconsistent_fails)
line = emit_emergence.funnel_line(f_ok)
check("P7.5 渲染含全链路阶段",
      "双口径命中 100" in line and "逐日核验 10" in line and "计分 1" in line, line)
check("P7.6 旧版产物明确标注而非伪造 0", "旧版产物" in emit_emergence.funnel_line({}))

# ── P8：服务器侧内存护栏（真调用，不是只读源码文本） ──────────────────
print()
print("[P8] 两个重脚本在生产机装 mem_guard，本机不装")
import types  # noqa: E402

stub = types.ModuleType("mem_guard")
guard_calls = []
stub.install = lambda **kw: guard_calls.append(kw)
saved_module = sys.modules.get("mem_guard")
saved_isdir = os.path.isdir
sys.modules["mem_guard"] = stub
try:
    server_isdir = lambda p: (True if p == "/www/wwwroot/opening"
                              else saved_isdir(p))
    os.path.isdir = server_isdir
    for tag, mod in MODS:
        guard_calls.clear()
        installed = mod.maybe_install_mem_guard()
        check("P8.1 %s 生产机装护栏" % tag,
              installed is True and len(guard_calls) == 1
              and guard_calls[0].get("limit_mb") == 1200,
              str(guard_calls))
    os.path.isdir = lambda p: (False if p == "/www/wwwroot/opening"
                               else saved_isdir(p))
    guard_calls.clear()
    check("P8.2 本机调试不装护栏",
          scan_new_emergence.maybe_install_mem_guard() is False
          and not guard_calls)
finally:
    os.path.isdir = saved_isdir
    if saved_module is None:
        del sys.modules["mem_guard"]
    else:
        sys.modules["mem_guard"] = saved_module

print()
print("通过 %d / 失败 %d" % (len(PASSED), len(FAILED)))
if FAILED:
    for name, detail in FAILED:
        print("  - %s: %s" % (name, detail))
    sys.exit(1)
print("✅ P0-3 产品化落地测试通过")
