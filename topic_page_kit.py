#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""专题页「断言 / 跟踪 / 更新节奏」三字段注入器
==========================================================================
🔴 需求（2026-11-23 用户原话）：
   「后续专题还需要有更新时机，是加强了观点 还是 信号误读，需要持续跟踪。」

🔴 为什么需要这个注入器
────────────────────────
   实测：5 份现有研究页**全部**只有「结论」，零「断言 / 观察指标 /
   跟踪记录 / 复核日期」字段 → 结论一旦写下就永久冻结，
   后续数据再强或再弱都无法裁决。
   → 每篇专题必须补三个字段：
     ① 断言  一句**可证伪**的话 + 对应观察指标（可从榜单直接算出）
     ② 跟踪  最近复核日 · 实测值 · 与断言对比的裁决结果
     ③ 节奏  什么时候会有新的同主题专题 / 什么时候复核

🔴 为什么跟踪记录用 JS 动态拉取（而不是生成器渲染）
──────────────────────────────────────────────────────
   专题页是**手写静态页源文件**（上传即可生效，不需跑生成任务）。
   若把实测值烘焙进 HTML → 每次数据更新都要重跑生成器 + 重传页面，
   与「专题页是静态源」的部署纪律冲突。
   ✅ 折中：页面内嵌一个极小的 JS，从 data/topic_tracking.json 拉取
      本篇的裁决并渲染。静态页源文件只需上传一次；
      跟踪数据每日由 cron 更新 JSON，页面自动跟着变。
   🔴 降级：JSON 拉不到时显示「跟踪数据暂不可用」，页面主体不受影响。

用法：
  python3 topic_page_kit.py --check              # 检查各页是否有三字段
  python3 topic_page_kit.py --inject             # 注入到所有研究页
  python3 topic_page_kit.py --inject --only research_antizuck.html
"""
import os
import re
import sys
import json
import glob
import argparse

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

# ── 专题页清单与各自的断言定义 ───────────────────────────────────────
# 🔴 断言必须「可证伪」：命题 + 观察指标 + 阈值 + 读法。
#    这里只放**人工撰写的断言**；实测值由 topic_tracker.py 每日算出。
TOPICS = {
    "research_antizuck.html": {
        "id": "antizuck_viral_spike",
        "claim": "蹭「Meta 智能眼镜隐私丑闻」的单功能工具是病毒式流量尖峰，"
                 "不是可长期经营的赛道 —— 该模式无法被独立开发者复制。",
        "metric_label": "30 天内大市场上「扫描/检测」类独立开发者 App 数",
        "read": "若 ≥5 个独立开发者同时做扫描/检测类 App 并进大市场榜，"
                "说明存在可复制市场，本结论被推翻（判「观点被加强」）；"
                "若长期只有 0–1 个，则结论成立（判「信号误读」）。",
    },
    "research_sensor_competition.html": {
        "id": "sensor_tool_red_ocean",
        "claim": "传感器类小工具看起来热，但叠加真实竞争度后已是红海 —— "
                 "「市场焦虑」会系统性高估机会。",
        "metric_label": "30 天内大市场上传感器/追踪类独立开发者 App 数",
        "read": "若 ≥6 个独立开发者做传感器/追踪类工具并进大市场榜，"
                "说明竞争度被高估、本结论有误（判「观点被加强」）；"
                "若持续 ≤2 个，红海判断成立（判「需修正措辞」→ 实际更红海）。",
    },
    "research_sensor_analysis_tools.html": {
        "id": "sensor_tool_red_ocean",
        "claim": "传感器数据分析类小工具的空白点，是真实存在但被竞品数量掩盖的。",
        "metric_label": "同上（与竞争度校准页共用同一条断言）",
        "read": "与「竞争度校准」页共用一条断言 —— 两页结论必须互相一致，"
                "不允许一页说红海、另一页说有空白。",
    },
    "research_small_tool_opportunities.html": {
        "id": "antizuck_viral_spike",
        "claim": "从 Antizuck 拆出的同类小工具机会清单里，大部分是可复制的 —— "
                 "但复制的是「形态」而非「热点」。",
        "metric_label": "同上（与 Antizuck 单品深读共用一条断言）",
        "read": "与 Antizuck 单品页共用一条断言 —— 清单页不能比单品页更乐观。",
    },
    "topic_film_camera.html": {
        "id": "film_camera_niche",
        "claim": "胶片相机 App 是一个正在被多人独立验证的细分模式 —— "
                 "但模式成立 ≠ 市场成立，榜位集体偏低说明需求尚未起量。",
        "metric_label": "60 天内大市场上相机/胶片类独立开发者 App 数",
        "read": "若 ≥4 个独立开发者做相机/胶片类 App 并进大市场榜，"
                "说明该细分模式成立（当前实测 11，判「观点被加强」）；"
                "若持续 ≤2 个，则该模式只是零散尝试，需修正为「个体现象」。",
    },
    "opportunity_2026-11-05_v9_photo_filter_metapreset.html": {
        "id": "filter_meta_lut",
        "claim": "相机滤镜方向存在「元滤镜」机会：AI 生成 LUT 让用户自定义滤镜成为可能。",
        "metric_label": "60 天内大市场上相机/滤镜类独立开发者 App 数",
        "read": "若 ≥4 个独立开发者做相机/滤镜类 App 并进大市场榜，"
                "说明该细分已被验证（元滤镜机会真实存在）；"
                "若持续 ≤2 个，则只是零散尝试，需修正为「个体现象」。",
    },
}

# ── 共享 CSS ─────────────────────────────────────────────────────────
KIT_CSS = """
/* ── 专题页：断言 / 跟踪 / 节奏（第六轮新增）──────────────── */
.tk { margin:14px 0 0; border:1px solid #e4e8f0; border-radius:12px;
  background:#fff; overflow:hidden; }
.tk-h { background:#f8f9fb; border-bottom:1px solid #e4e8f0; padding:11px 15px;
  display:flex; align-items:center; gap:9px; flex-wrap:wrap; }
.tk-h h3 { margin:0; font-size:15px; color:#364fbd; }
.tk-h .tk-tag { font-size:11px; background:#eef2ff; color:#3b5bdb;
  padding:2px 8px; border-radius:6px; }
.tk-h .tk-rhythm { margin-left:auto; font-size:11px; color:#8a8f99; }
.tk-b { padding:13px 15px; }
.tk-row { display:grid; grid-template-columns:82px 1fr; gap:8px 12px;
  font-size:13px; line-height:1.7; }
.tk-row > b { color:#5b6b8a; font-weight:600; }
.tk-claim { color:#1f2329; }
.tk-metric { color:#343a40; }
.tk-read { color:#5b636e; font-size:12.5px; }
.tk-track { margin-top:11px; padding-top:11px; border-top:1px dashed #e4e8f0; }
.tk-tstate { display:inline-block; padding:2px 9px; border-radius:7px;
  font-size:12px; font-weight:600; }
.tk-st-held { background:#e6fcf5; color:#0c8599; }
.tk-st-strengthened { background:#e7f5ff; color:#1971c2; }
.tk-st-refine { background:#fff4e6; color:#d9480f; }
.tk-st-misread { background:#ffe3e3; color:#c92a2a; }
.tk-st-unknown { background:#f1f3f5; color:#5b636e; }
.tk-meta { font-size:11.5px; color:#8a8f99; margin-top:5px; }
.tk-hist { margin-top:8px; font-size:12px; }
.tk-hist li { margin:3px 0; color:#495057; }
.tk-err { color:#c92a2a; font-size:12.5px; }
@media (max-width:640px){ .tk-row { grid-template-columns:1fr; gap:2px; }
  .tk-h .tk-rhythm { margin-left:0; width:100%; } }
"""

# ── 共享 JS（动态渲染跟踪结果）───────────────────────────────────────
# 🔴 铁律：脚本必须在 DOM 就绪后才拿元素。
#    实测踩坑：opportunity_2026-11-05 页的 .tk 块被注入在 JS 之后
#    → getElementById 返回 null → `if (!el) return;` 静默退出
#    → 页面永远停在「正在加载…」，且**无任何 JS 异常**（最难查的一类静默失效）。
#    → 所以：① 用 DOMContentLoaded 兜底启动 ② 注入器保证块永远在 JS 之前。
KIT_JS = """
(function(){
function boot(){
  var el = document.getElementById('tk-track-body');
  if (!el){
    // 再试一次（DOMContentLoaded 之后仍拿不到 → 页面本身没这块）
    if (el === null && !document.getElementById('tk-track-body')){
      console.warn('[topic-kit] 未找到 #tk-track-body，跳过跟踪渲染');
    }
    return;
  }
  var topic = el.getAttribute('data-topic');
  var cid = el.getAttribute('data-claim');
  // 🔴 根目录优先（data/ 被 nginx 屏蔽 → 404）；再退回 data/（本地开发用）
  var urls = ['topic_tracking.json', 'data/topic_tracking.json',
              '../topic_tracking.json'];
  function show(html){ el.innerHTML = html; }
  function label(s){ return ({held:'结论仍成立', strengthened:'观点被加强',
    refine:'需修正措辞', misread:'信号误读'})[s] || s; }
  function esc(s){ return String(s==null?'':s).replace(/[&<>"]/g, function(c){
    return ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'})[c]; }); }
  function tryLoad(i){
    if (i >= urls.length){
      show('<div class="tk-err">跟踪数据暂不可用（JSON 未生成）—— ' +
           '结论本身不受影响，待下一次每日复核后恢复。</div>');
      return;
    }
    fetch(urls[i]).then(function(r){ return r.ok ? r.json() : Promise.reject(); })
      .then(function(j){
        var vs = (j.verdicts||[]).filter(function(v){ return v.id === cid; });
        if (!vs.length){
          show('<div class="tk-err">本篇尚未登记断言跟踪 —— ' +
               '需在 data/_topic_claims.json 中登记后才纳入复核。</div>');
          return;
        }
        var v = vs[0];
        var st = v.state || 'held';
        var h = '<div><span class="tk-tstate tk-st-' + esc(st) + '">' +
          esc(label(st)) + '</span></div>';
        h += '<div class="tk-meta">最近复核日 ' + esc(j.meta.data_date||'—') +
          ' · 指标「' + esc(v.metric||'') + '」实测 <b>' + esc(v.value) +
          '</b> / 阈值 <b>' + esc(v.threshold) + '</b> · 回看 ' +
          esc(v.window_days) + ' 天</div>';
        var hist = (j.history && j.history[cid]) || [];
        if (hist.length){
          h += '<div class="tk-hist"><b>跟踪记录</b><ul>';
          hist.slice(-6).forEach(function(x){
            h += '<li>' + esc(x.date) + ' → ' + esc(label(x.state)) +
                 '（实测 ' + esc(x.value) + ' / 阈值 ' + esc(x.threshold) + '）</li>';
          });
          h += '</ul></div>';
        }
        show(h);
      })
      .catch(function(){ tryLoad(i+1); });
  }
  tryLoad(0);
}
if (document.readyState === 'loading'){
  document.addEventListener('DOMContentLoaded', boot);
} else {
  boot();
}
})();
"""


def build_block(filename, meta):
    """生成一页的「断言 / 跟踪 / 节奏」三字段 HTML。"""
    topic_id = meta["id"]
    rhythm = ("新专题：同主题在候选池攒够信号时触发（见首页机制看板）· "
              "本篇：每日自动复核实测值")
    return f"""<div class="tk">
<div class="tk-h"><h3>🧭 可证伪断言 · 持续跟踪</h3>
<span class="tk-tag">跟踪中</span>
<span class="tk-rhythm">{rhythm}</span></div>
<div class="tk-b">
  <div class="tk-row">
    <b>断言</b><div class="tk-claim">{meta['claim']}</div>
    <b>观察指标</b><div class="tk-metric">{meta['metric_label']}</div>
    <b>怎么读</b><div class="tk-read">{meta['read']}</div>
  </div>
  <div class="tk-track">
    <b style="font-size:13px;color:#5b6b8a">跟踪记录</b>
    <div id="tk-track-body" data-topic="{filename}" data-claim="{topic_id}"
         style="margin-top:6px"><div class="tk-meta">正在加载…</div></div>
  </div>
</div>
</div>"""


def inject_into_html(html, filename, meta, force=False):
    """把三字段块 + CSS + JS 注入到专题页。"""
    # ① CSS：插到 </style> 前（同样用显式标记，便于替换）
    cstart = "<!--topic-kit-css:start-->"
    cend = "<!--topic-kit-css:end-->"
    if cstart in html:
        i = html.index(cstart)
        j = html.index(cend) + len(cend)
        html = html[:i] + cstart + "\n" + KIT_CSS + "\n" + cend + html[j:]
    else:
        html = html.replace("</style>",
                            cstart + "\n" + KIT_CSS + "\n" + cend + "\n</style>", 1)
    # ② 三字段块：插到 <div class="foot"> 前
    if 'id="tk-track-body"' not in html:
        block = build_block(filename, meta)
        if '<div class="foot">' in html:
            html = html.replace('<div class="foot">', block + "\n\n<div class=\"foot\">", 1)
        else:
            html = html.replace("</body>", block + "\n</body>", 1)
    # ③ JS：**永远重插到最后**（</body> 前）。
    #    🔴 顺序错了脚本会在元素存在前就执行 → getElementById 返回 null
    #    → 静默退出 → 页面永远「正在加载…」，且无任何 JS 异常（最难查的一类）。
    #    实测踩坑：opportunity_2026-11-05 页的 .tk 块排在 JS 之后（tk=29181 > js=27076）。
    #    做法：先整段摘掉旧 JS 块，再无条件插到 </body> 前 —— 顺序由构造保证，不靠巧合。
    start = "<!--topic-kit-js:start-->"
    end = "<!--topic-kit-js:end-->"
    if start in html and end in html:
        i = html.index(start)
        j = html.index(end) + len(end)
        html = html[:i] + html[j:]
    if "tk-track-body" in html:
        html = html.replace(
            "</body>",
            f"{start}\n<script>{KIT_JS}</script>\n{end}\n</body>", 1)
    return html


def check_claim_consistency():
    """🔴 断言两侧必须一致（页面声明 vs 跟踪器登记）。

    本轮真实踩过的坑：topic_page_kit 声明了 filter_meta_lut，
    topic_tracker.DEFAULT_CLAIMS 里**漏了**它 → 专题页显示
    「本篇尚未登记断言跟踪」，跟踪机制静默失效。
    → 每次改动断言都必须跑这个检查。
    """
    try:
        from topic_tracker import DEFAULT_CLAIMS
    except Exception as e:
        return [f"无法导入 topic_tracker: {e}"]
    tracker_ids = {c.get("id") for c in DEFAULT_CLAIMS.get("claims", [])}
    page_ids = {v.get("id") for v in TOPICS.values()}
    problems = []
    for pid in sorted(page_ids - tracker_ids):
        problems.append(f"页面声明了 {pid}，但跟踪器未登记 → 该页不会被复核")
    for tid in sorted(tracker_ids - page_ids):
        problems.append(f"跟踪器登记了 {tid}，但没有页面声明 → 跟踪结果无处展示")
    # 🔴 共用断言是**设计意图**（两页结论必须互相一致，不允许一页比另一页乐观），
    #    所以 tracker.topic 是「主展示页」，其他页共用同一条断言是正常的。
    #    只在「该断言的主页面不在 TOPICS 里」时才算问题。
    tracker_topic = {c.get("id"): c.get("topic") for c in DEFAULT_CLAIMS.get("claims", [])}
    for cid, t in tracker_topic.items():
        if cid not in page_ids:
            problems.append(f"跟踪器登记了 {cid}，但没有任何专题页声明它 → 跟踪结果无处展示")
    return problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--inject", action="store_true", help="注入三字段")
    ap.add_argument("--check", action="store_true", help="检查状态")
    ap.add_argument("--only", help="只处理指定文件")
    ap.add_argument("--force", action="store_true",
                    help="强制重写 JS/CSS（改过 JS 模板后必须用）")
    args = ap.parse_args()

    # 🔴 一致性自检 always run（不只在 --check 时）
    problems = check_claim_consistency()
    if problems:
        print("❌ 断言两侧不一致：")
        for p in problems:
            print("   -", p)
    else:
        print("✅ 断言两侧一致（页面声明 ↔ 跟踪器登记）")

    files = ([args.only] if args.only else sorted(TOPICS.keys()))
    print("=== 专题页三字段状态 ===")
    changed = []
    for fn in files:
        p = os.path.join(BASE, fn)
        if not os.path.exists(p):
            print(f"  [skip] {fn} 不存在")
            continue
        html = open(p, encoding="utf-8").read()
        has = ('id="tk-track-body"' in html)
        has_css = "tk-st-strengthened" in html
        has_js = "tryLoad" in html
        status = "✅ 完整" if (has and has_css and has_js) else \
                 ("⚠️  部分缺失" + ("" if has else "·块")
                  + ("" if has_css else "·css") + ("" if has_js else "·js"))
        print(f"  {status}  {fn}")
        need = args.force or not (has and has_css and has_js)
        if args.inject and need:
            new = inject_into_html(html, fn, TOPICS[fn], force=args.force)
            with open(p, "w", encoding="utf-8") as f:
                f.write(new)
            changed.append(fn)
            print(f"        → 已注入（{len(html)} → {len(new)} 字节）")
    if changed:
        print(f"\n[done] 注入 {len(changed)} 个文件: {changed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
