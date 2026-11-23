#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""重渲染报告壳页（加日期导航），不重算任何数据。

为什么要有这个脚本：
    generate_analysis.py --all 会先求「全时期 app_id 并集」再预热 lookup 缓存。
    实测并集 9967 个、缓存只覆盖 2525，需要联网补抓 7442 个 —— 在 2 核 2G 的
    生产机上这个阶段会把 RSS 顶到 680MB+ 并持续上涨，10-04 就是这样把机器打挂的。

    但「给历史页加日期导航」根本不需要重算数据：
    analysis_<date>.html / report_<date>.html 只是壳页（约 6KB），
    内容由 <script> 从 *_fragments_<date>.json 拉取。
    所以只要用新模板 + 同一个 frag_url 重写壳页即可，秒级完成、内存几乎不涨。

用法（在 /www/wwwroot/opening 下）：
    python3 rerender_shells.py            # 重渲染全部
    python3 rerender_shells.py --dry-run  # 只统计不写文件
"""
import os
import re
import sys
import glob
import datetime

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import generate_analysis as ga
import generate_report as gr

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _dates_for(prefix):
    """按前缀扫描真实存在的 fragments，返回降序日期。"""
    out = []
    for f in glob.glob(os.path.join(BASE, prefix + "*.json")):
        d = os.path.basename(f)[len(prefix):-len(".json")]
        if DATE_RE.match(d):
            out.append(d)
    return sorted(set(out), reverse=True)


def main():
    dry = "--dry-run" in sys.argv
    today = datetime.date.today().strftime("%Y-%m-%d")

    a_dates = _dates_for("analysis_fragments_")
    r_dates = _dates_for("report_fragments_")
    print(f"[scan] analysis fragments: {len(a_dates)} 天 ({a_dates[-1] if a_dates else '—'} → {a_dates[0] if a_dates else '—'})")
    print(f"[scan] report   fragments: {len(r_dates)} 天 ({r_dates[-1] if r_dates else '—'} → {r_dates[0] if r_dates else '—'})")
    if dry:
        print("[dry-run] 不写文件")
        return

    # ---------- analysis 壳页 ----------
    ok_a = 0
    for d in a_dates:
        try:
            html = ga.render_page("analysis_fragments_" + d + ".json", cur_date=d)
            with open(os.path.join(BASE, "analysis_" + d + ".html"), "w", encoding="utf-8") as fh:
                fh.write(html)
            ok_a += 1
        except Exception as e:
            print(f"  [error] analysis {d}: {e}")
    # 常驻入口指向最新一天。
    # 与 generate_analysis 的差别：那边为防"历史回填覆盖当日入口"，只在 is_today 时写
    # analysis.html；这里是**主动修壳页**，最新一天就是用户该看到的入口，直接对齐。
    if a_dates:
        newest = a_dates[0]
        html = ga.render_page("analysis_fragments_" + newest + ".json", cur_date=newest)
        with open(os.path.join(BASE, "analysis.html"), "w", encoding="utf-8") as fh:
            fh.write(html)
        flag = "" if newest == today else f"（注意：最新数据日 {newest} ≠ 系统日 {today}）"
        print(f"[ok] analysis.html → {newest}（常驻入口）{flag}")
    print(f"[done] analysis 壳页 {ok_a}/{len(a_dates)}")

    # ---------- report 壳页 ----------
    # render_page 的 free/paid/grossing 三个参数在模板体内并未使用
    # （模板只有 frag_url + 导航），故传 None 安全。
    ok_r = 0
    for d in r_dates:
        try:
            html = gr.render_page(None, None, None, "report_fragments_" + d + ".json", cur_date=d)
            with open(os.path.join(BASE, "report_" + d + ".html"), "w", encoding="utf-8") as fh:
                fh.write(html)
            ok_r += 1
        except Exception as e:
            print(f"  [error] report {d}: {e}")
    if r_dates:
        newest = r_dates[0]
        html = gr.render_page(None, None, None, "report_fragments_" + newest + ".json", cur_date=newest)
        with open(os.path.join(BASE, "report.html"), "w", encoding="utf-8") as fh:
            fh.write(html)
        print(f"[ok] report.html → {newest}（常驻入口）")
    print(f"[done] report 壳页 {ok_r}/{len(r_dates)}")

    # ---------- 自检 ----------
    print("\n[verify] 抽查导航是否写入：")
    for p in ("analysis.html", "report.html"):
        fp = os.path.join(BASE, p)
        if os.path.exists(fp):
            h = open(fp, encoding="utf-8").read()
            print(f"  {p:16s} datenav={h.count('datenav')}  options={h.count('<option value=')}  size={os.path.getsize(fp)}")


if __name__ == "__main__":
    main()
