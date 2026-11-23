#!/usr/bin/env python3
"""Render the last30days 30-day research page for opening.yan.pub.

Reads the bundle JSON produced by ``run_l30d_daily.py`` and renders a
self-contained HTML page: no CDN, no external JS/CSS, no fonts fetched over
the wire. Everything is inline so nginx can serve it straight off disk and a
Cloudflare edge can cache/revalidate it without a second origin round-trip.

Design notes
------------
The page is narrative-first, not table-first. last30days output is
*clusters of related discussion*, so the page leads with what a cluster is
about and what the source links are, then falls back to the flat result list
per topic. It reuses the momentum page's palette (ink/scale/accent) so the two
pages read as one site, but the layout is a different shape on purpose.

Server-side::

    python3 build_l30d_page.py \
        --bundle /www/wwwroot/opening/data/l30d_bundle.json \
        --out /www/wwwroot/opening/last30days.html

Local preview::

    python signal_lib/build_l30d_page.py --bundle /tmp/bundle.json \
        --out /tmp/l30d.html
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from pathlib import Path
from typing import Any

# --------------------------------------------------------------- palette ---
# Mirrors build_dashboard.py so both pages feel like one product.
INK = "#14181f"
INK_2 = "#3d4654"
INK_3 = "#6b7688"
INK_4 = "#98a2b3"
LINE = "#e4e7ec"
BG = "#fbfbfa"
CARD = "#ffffff"
ACCENT = "#1f3a5f"
ACCENT_SOFT = "#eef2f7"
UP = "#c0392b"
WARN = "#b7791f"
OK = "#1e8449"

# Source status semantics. "ok" is the only fully healthy state; everything
# else is surfaced verbatim so the reader can judge coverage honestly instead
# of reading a confident-looking page built from one source.
STATUS_STYLE = {
    "ok": (OK, "在线"),
    "no-results": (INK_3, "无结果"),
    "unreachable": (WARN, "不可达"),
    "skipped": (INK_3, "已跳过"),
    "error": (UP, "错误"),
    "timeout": (WARN, "超时"),
    "blocked": (UP, "被拦截"),
}


def esc(v: object) -> str:
    return html.escape(str(v if v is not None else ""))


def fmt_int(v: object) -> str:
    try:
        return f"{int(v):,}"
    except (TypeError, ValueError):
        return "-"


CSS = f"""
*{{box-sizing:border-box;margin:0;padding:0}}
body{{font-family:-apple-system,BlinkMacSystemFont,"SF Pro SC","PingFang SC",
 "Hiragino Sans GB","Microsoft YaHei",sans-serif;
 background:{BG};color:{INK};line-height:1.6;
 -webkit-font-smoothing:antialiased}}
.wrap{{max-width:1180px;margin:0 auto;padding:40px 24px 80px}}
header{{border-bottom:1px solid {LINE};padding-bottom:22px;margin-bottom:28px}}
.eyebrow{{font-size:11px;letter-spacing:.16em;text-transform:uppercase;
 color:{INK_3};font-weight:600}}
h1{{font-size:27px;font-weight:680;letter-spacing:-.02em;margin:8px 0 6px}}
.sub{{font-size:13px;color:{INK_3};max-width:820px}}
.stamp{{display:flex;gap:18px;flex-wrap:wrap;margin-top:14px;font-size:12px;
 color:{INK_2}}}
.stamp b{{font-weight:600;color:{INK}}}
.timeaxis{{margin-top:16px;padding:14px 16px;background:#fbfcfe;border:1px solid #e3e8f0;
  border-left:4px solid #364fbd;border-radius:10px}}
.timeaxis .tk{{font-size:13px;font-weight:650;color:#1f2329;margin-bottom:10px}}
.timeaxis .tgrid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:10px}}
.timeaxis .tgrid > div{{background:#fff;border:1px solid #e6eaf0;border-radius:9px;padding:10px 12px}}
.timeaxis .tgrid .k{{font-size:10.5px;font-weight:700;color:#3b5bdb;letter-spacing:.3px;margin-bottom:3px}}
.timeaxis .tgrid .v{{font-size:13px;font-weight:650;color:#1f2329;line-height:1.45}}
.timeaxis .tgrid .d{{font-size:11.5px;color:#5b636e;margin-top:4px;line-height:1.55}}
.timeaxis .tgrid .d b{{color:#364fbd}}

.kpis{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));
 gap:12px;margin-bottom:30px}}
.kpi{{background:{CARD};border:1px solid {LINE};border-radius:12px;padding:16px 18px}}
.kpi .lbl{{font-size:11px;color:{INK_3};letter-spacing:.04em}}
.kpi .val{{font-size:26px;font-weight:660;letter-spacing:-.02em;margin-top:3px;
 font-variant-numeric:tabular-nums}}
.kpi .note{{font-size:11px;color:{INK_3};margin-top:2px}}

/* --- source health strip --- */
.health{{background:{CARD};border:1px solid {LINE};border-radius:12px;
 padding:16px 18px;margin-bottom:30px}}
.health h2{{font-size:12px;font-weight:640;color:{INK_2};letter-spacing:.06em;
 text-transform:uppercase;margin-bottom:10px}}
.hrow{{display:flex;gap:8px;flex-wrap:wrap;align-items:center}}
.hchip{{display:inline-flex;align-items:center;gap:5px;font-size:12px;
 padding:4px 10px;border-radius:999px;border:1px solid {LINE};
 background:{ACCENT_SOFT};color:{INK_2}}}
.hchip .dot{{width:7px;height:7px;border-radius:50%;flex:0 0 auto}}
.hnote{{font-size:11px;color:{INK_4};margin-top:10px;line-height:1.55}}

/* --- topic blocks --- */
.topic{{margin-bottom:34px}}
.tchead{{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;
 margin-bottom:12px}}
.tchead h2{{font-size:18px;font-weight:660;letter-spacing:-.01em}}
.tchead .q{{font-size:11px;color:{INK_3};background:{ACCENT_SOFT};
 padding:2px 8px;border-radius:5px;font-family:ui-monospace,SFMono-Regular,Menlo,monospace}}
.tchead .meta{{font-size:11px;color:{INK_4};margin-left:auto}}

.cluster{{background:{CARD};border:1px solid {LINE};border-radius:12px;
 padding:15px 18px;margin-bottom:10px}}
/* Single-item clusters add no grouping, so they render as bare rows — a card
   border per item reads as "these belong together" when they don't. */
.cluster.solo{{background:transparent;border:0;padding:2px 0 2px;
 margin-bottom:0}}
.cluster.solo .citems{{gap:2px}}
.cluster .ctitle{{font-size:14px;font-weight:620;line-height:1.5;
 margin-bottom:3px}}
.cluster .csummary{{font-size:12px;color:{INK_3};margin-bottom:8px}}
.citems{{display:flex;flex-direction:column;gap:6px}}
.citem{{display:flex;align-items:baseline;gap:9px;font-size:13px;
 padding:3px 0}}
.citem .date{{font-size:11px;color:{INK_4};flex:0 0 84px;
 white-space:nowrap;font-variant-numeric:tabular-nums}}
.citem a{{color:{INK};text-decoration:none;font-weight:520}}
.citem a:hover{{color:{ACCENT};text-decoration:underline}}
.citem .eng{{font-size:11px;color:{INK_3};flex:0 0 auto;
 font-variant-numeric:tabular-nums}}
/* Per-item source badge. Needed once more than one source is configured —
   with a single source it is noise, with two it is the difference between
   "a discussion" and "a repository" reading as the same kind of evidence. */
.citem .src{{font-size:10px;color:{INK_4};flex:0 0 auto;
 border:1px solid {LINE};border-radius:3px;padding:0 4px;
 letter-spacing:.02em;white-space:nowrap}}
/* Body wraps the link plus its (optional) summary and original-text toggle,
   so the link line can wrap without pushing the date/engagement columns
   out of alignment. */
.cbody{{flex:1 1 auto;min-width:0}}
.zhsum{{font-size:12px;color:{INK_3};margin-top:1px;line-height:1.5}}

/* English original, one click away. Native <details> keeps it dependency-free
   (the page ships zero JS) and lets the reader verify the machine translation
   against the source without navigating away. */
details.en{{margin-top:2px}}
details.en>summary{{font-size:11px;color:{INK_4};cursor:pointer;
 list-style:none;display:inline-block;user-select:none}}
details.en>summary::-webkit-details-marker{{display:none}}
details.en>summary::before{{content:"⤷ ";font-size:10px}}
details.en>summary:hover{{color:{ACCENT}}}
details.en[open]>summary::before{{content:"⌄ "}}
details.en>span{{display:block;font-size:11px;color:{INK_4};line-height:1.5;
 margin-top:2px;padding-left:2px}}

.empty{{background:{CARD};border:1px solid {LINE};border-radius:12px;
 padding:14px 18px;font-size:12px;color:{INK_3};font-style:italic}}

footer{{border-top:1px solid {LINE};margin-top:44px;padding-top:18px;
 font-size:11px;color:{INK_4};line-height:1.7}}
footer a{{color:{ACCENT};text-decoration:none}}
footer a:hover{{text-decoration:underline}}
code{{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:11px;
 background:{ACCENT_SOFT};padding:1px 5px;border-radius:4px;color:{INK_2}}}

@media (max-width:640px){{
 .wrap{{padding:28px 16px 60px}}
 h1{{font-size:22px}}
 .citem{{flex-wrap:wrap;gap:4px 9px}}
 .citem .date{{flex-basis:auto}}
}}
"""


def _has_cjk(text: str) -> bool:
    """True when the string contains at least one CJK ideograph.

    Used to tell a real Chinese translation apart from an English string
    that merely survived the best-effort translator untouched.
    """
    return any("一" <= ch <= "鿿" for ch in text)


def strip_markup_noise(text: str) -> str:
    """Drop markdown scaffolding that GitHub issue bodies arrive with.

    The machine translator treats markdown as prose and localises it:
    "## Description" comes back as "# # # 描述", and raw <img> tags survive
    as literal text. None of that is content, and the spaced-out hashes read
    as a rendering bug. Strip the markers, keep the words. Applied to the
    display copy only — the 原文 toggle keeps the untouched source.
    """
    if not text:
        return ""
    cleaned = re.sub(r"<img[^>]*>", "", text, flags=re.I)
    cleaned = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", cleaned)
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", cleaned)
    cleaned = re.sub(r"https?://\S+", "", cleaned)
    # "## Description" -> "# # # 描述": drop the run of spaced hashes, then
    # any leftover bare hashes, and collapse the blank lines they leave.
    cleaned = re.sub(r"(?:[#*]\s*){2,}", "", cleaned)
    cleaned = re.sub(r"^[#*\s]+$", "", cleaned, flags=re.M)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def cjk_spacing(text: str) -> str:
    """Insert a space at every CJK↔Latin boundary.

    Machine translation returns mixed strings like "从App Store中删除" and
    "Meta的新Muse AI代理" — no space at the script boundary. That reads badly
    in a CJK typeface and is technically wrong typography: Han characters
    should not butt directly against Latin words. A CSS-only fix isn't
    possible (no <span> boundary to hang a margin on without splitting every
    character), so do it in the string.
    """
    if not text:
        return text
    out: list[str] = []
    for index, ch in enumerate(text):
        if index:
            prev = text[index - 1]
            prev_cjk = "　" <= prev <= "鿿" or "＀" <= prev <= "￯"
            cur_cjk = "　" <= ch <= "鿿" or "＀" <= ch <= "￯"
            # CJK punctuation shouldn't gain a space on its outer side, and
            # full-width punctuation already carries visual space.
            if prev_cjk != cur_cjk:
                prev_punct = prev in "，。：；、！？（）《》“”‘’—…·【】"
                cur_punct = ch in "，。：；、！？（）《》“”‘’—…·【】"
                if not prev_punct and not cur_punct:
                    out.append(" ")
        out.append(ch)
    return "".join(out)


def engagement_text(eng: Any) -> str:
    """Render an engagement dict compactly (points / comments)."""
    if not isinstance(eng, dict):
        return ""
    bits = []
    for key, label in (("points", "pts"), ("comments", "cmt"), ("score", "score")):
        value = eng.get(key)
        if isinstance(value, (int, float)) and value:
            bits.append(f"{fmt_int(value)} {label}")
    return " · ".join(bits)


def render_health(bundle: dict[str, Any]) -> str:
    """Source health strip: which sources answered, which did not."""
    # Union across topics so a source that only responded for one topic is
    # still surfaced. Statuses are merged with precedence: any "ok" wins,
    # otherwise the first non-ok wins (they're all "did not produce usable
    # signal", so picking any is not misleading).
    merged: dict[str, str] = {}
    precedence = {"ok": 0, "no-results": 1, "skipped": 2, "unreachable": 3, "timeout": 4, "error": 5, "blocked": 6}
    for topic in bundle.get("topics", []):
        for source, status in (topic.get("source_status") or {}).items():
            current = merged.get(source)
            if current is None or precedence.get(status, 9) < precedence.get(current, 9):
                merged[source] = status

    # `sources_all` 是引擎**能力清单**（它支持的所有源），不是本轮
    # 实际请求的源。把没出现在 source_status 里的源标成「未查询」是错的：
    # 它暗示「本该查但漏了」，实际是「本轮 plan 根本没配置这个源」。
    # 两者对读者的含义完全不同，所以只有真正被请求过的源才进 chips。
    queried = set(merged)
    for source in bundle.get("sources_all") or []:
        _ = source  # 引擎能力清单，仅供调试，不进 UI

    if not merged:
        return (
            '<div class="health"><h2>数据源状态</h2>'
            '<div class="hrow"><span class="hchip">本轮无源状态记录</span></div></div>'
        )

    chips = []
    for source in sorted(queried):
        status = merged[source]
        color, label = STATUS_STYLE.get(status, (INK_3, status))
        chips.append(
            f'<span class="hchip"><span class="dot" style="background:{color}"></span>'
            f"<b>{esc(source)}</b> {esc(label)}</span>"
        )

    ok_sources = [s for s, st in merged.items() if st == "ok"]
    note = (
        f"本轮实际查询 {len(queried)} 个源，产出数据的："
        f"{esc('、'.join(ok_sources)) if ok_sources else '无'}。"
        "下方列表只呈现真实抓到的内容，不做补齐、不做生成。"
        "该管线每日重建（重建≠每天都有新内容），落盘快照保留最近 30 天窗口。"
    )

    return (
        '<div class="health"><h2>数据源状态</h2>'
        f'<div class="hrow">{"".join(chips)}</div>'
        f'<div class="hnote">{note}</div></div>'
    )


def render_item(item: dict[str, Any]) -> str:
    """One result line: date · linked title (中文优先) · engagement.

    The collector adds ``title_zh`` / ``summary_zh`` alongside the originals.
    Chinese is the primary reading surface; the English original stays one
    click away in a native <details> so a reader can verify the machine
    translation against the source without leaving the page. When translation
    failed the ``_zh`` field simply mirrors the English, and the toggle is
    suppressed rather than showing the same string twice.
    """
    url = item.get("url") or ""
    date = str(item.get("published_at") or "")[:10]
    eng = engagement_text(item.get("engagement"))

    original = (item.get("title") or url or "").strip()
    zh = (item.get("title_zh") or "").strip()
    # Same string on both sides means translation didn't happen (or the
    # source was already Chinese) — don't offer a pointless toggle.
    translated = bool(zh) and zh != original
    summary_zh = (item.get("summary_zh") or "").strip()
    summary_en = (item.get("summary") or "").strip()
    # Judge summary redundancy against the *title*, not against the English
    # summary. The engine sets summary = title for every item (33/33 measured),
    # so both sides translated to the same string — comparing summary_zh
    # against summary_en says "they differ" (both changed) and we'd render the
    # headline twice. The English pair is compared too, since a truncated
    # English title can make them look distinct.
    # Redundancy is judged on the *pair* relationship, with a length guard.
    # A bare `zh.startswith(summary_zh)` is wrong once summaries are real
    # prose: a short title that happens to be a prefix of a longer summary
    # ("为伴侣应用提供平台标准导航" vs a summary beginning with those same
    # characters) reads as "the summary adds nothing" and drops content the
    # reader needs. Only treat it as redundant when the two are near-equal
    # in length, which is what "the summary IS the title" actually looks like.
    def _near_duplicate(a: str, b: str) -> bool:
        if not a or not b:
            return False
        if a == b:
            return True
        shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
        return longer.startswith(shorter) and len(shorter) >= 0.8 * len(longer)

    show_summary = bool(summary_zh) and not (
        (summary_en and summary_en == original)
        or _near_duplicate(zh, summary_zh)
    )

    # Never let an untranslated summary surface as if it were the Chinese one.
    # The translator is best-effort: on failure it leaves the English in place
    # and both fields hold the same string. The redundancy checks above are
    # title-vs-summary, so a genuinely new English summary (GitHub issue
    # bodies, for example) would pass them and render raw English under a
    # Chinese headline. A summary carrying no CJK next to a Chinese title is
    # either untranslated or code/URL soup — both belong in the 原文 toggle,
    # not in the reading surface.
    if show_summary and zh and not _has_cjk(summary_zh):
        show_summary = False

    # cjk_spacing runs on the raw string; esc() must come after, never before
    # — escaping first would turn `&` into `&amp;` and the boundary scan would
    # see `amp;` as Latin text.
    heading = esc(cjk_spacing(zh or original))
    title_link = f'<a href="{esc(url)}" target="_blank" rel="noopener">{heading}</a>'

    summary_html = (
        f'<div class="zhsum">{esc(cjk_spacing(strip_markup_noise(summary_zh)))}</div>'
        if show_summary
        else ""
    )
    # One "原文" toggle per row, not two. The engine derives an item's summary
    # from the same representative title, so the English summary is usually
    # the title again — rendering both toggles stacked two identical-looking
    # rows per item. When the English summary genuinely differs (a fuller,
    # untruncated title), fold it into the same disclosure.
    en_summary_html = ""
    if translated:
        extra = ""
        # `show_summary` is False for an untranslated summary, but that text
        # still has to reach the reader — gating this on show_summary (as an
        # earlier version did) silently dropped GitHub issue bodies entirely.
        # The right question is only "is the English summary different from
        # the English title", never "was it shown in Chinese above".
        if summary_en and summary_en != original:
            extra = f"<br><span>{esc(summary_en)}</span>"
        title_link += (
            '<details class="en"><summary>原文</summary>'
            f"<span>{esc(original)}{extra}</span></details>"
        )

    return (
        '<div class="citem">'
        f'<span class="date">{esc(date or "—")}</span>'
        f'<div class="cbody">{title_link}{summary_html}{en_summary_html}</div>'
        + (f'<span class="eng">{esc(eng)}</span>' if eng else "")
        + (f'<span class="src">{esc(item.get("source"))}</span>' if item.get("source") else "")
        + "</div>"
    )


def render_cluster(cluster: dict[str, Any]) -> str:
    """One cluster card: title, summary, then its inlined member links.

    Members arrive pre-grouped under ``items`` by the collector — the
    engine's agent export emits clusters as a flat array keyed by the integer
    ``results[].cluster`` index and does *not* export candidate_ids, so
    grouping has to happen at collection time.
    """
    items = cluster.get("items") or []
    size = len(items)

    # A cluster whose summary merely repeats its title adds no information —
    # the engine derives both from the same representative item, so in
    # practice they collide. Don't render the duplicate line.
    #
    # They're not always byte-identical either: the engine builds the cluster
    # title from a *truncated* representative title ("Desensitization Part 2")
    # while the summary keeps the full one ("Desensitization Part 2: Bypassing
    # the App Store Gatekeeper"). So compare with the title as a prefix too,
    # otherwise every card shows the same sentence twice.
    #
    # Redundancy is judged on the Chinese pair, and the dedup carries to the
    # English pair — the two languages carry the same information, so if one
    # collapses the other usually does too. But they're computed separately:
    # the engine truncates the *English* title, and a machine translation of
    # "Part 2" can legitimately expand in Chinese while the English summary
    # still reads as a prefix, so the two pairs don't always agree.
    summary_en = (cluster.get("summary") or "").strip()
    title_en = (cluster.get("title") or "").strip()
    summary_zh = (cluster.get("summary_zh") or "").strip()
    title_zh = (cluster.get("title_zh") or "").strip()

    def _redundant(lo: str, hi: str) -> bool:
        return (
            not lo
            or not hi
            or lo == hi
            or lo.startswith(hi)
            or hi.startswith(lo)
        )

    # Display the Chinese side when we have it, else the English original.
    display_title = title_zh or title_en
    display_summary = "" if _redundant(title_zh or title_en, summary_zh or summary_en) else (summary_zh or summary_en)

    # One merged "原文" toggle for the whole card, same as per-item rows:
    # two stacked toggles per card reads as noise, and the engine's cluster
    # summary is usually the title again.
    original_html = ""
    if title_zh and title_en and title_zh != title_en:
        extra = ""
        if display_summary and summary_en and summary_en != title_en:
            extra = f"<br><span>{esc(summary_en)}</span>"
        original_html = (
            '<details class="en"><summary>原文</summary>'
            f"<span>{esc(title_en)}{extra}</span></details>"
        )

    summary_html = (
        f'<div class="csummary">{esc(cjk_spacing(strip_markup_noise(display_summary)))}</div>'
        if display_summary
        else ""
    )
    summary_html += original_html

    total = cluster.get("engagement_total")
    total_html = (
        f' <span style="font-size:11px;color:{INK_4};font-weight:400">'
        f"· 总互动 {fmt_int(total)}</span>"
        if isinstance(total, (int, float)) and total
        else ""
    )
    size_html = (
        f' <span style="font-size:11px;color:{INK_4};font-weight:400">· {fmt_int(size)} 项</span>'
    )

    body = (
        f'<div class="citems">{"".join(render_item(i) for i in items)}</div>'
        if items
        else '<div class="csummary" style="font-style:italic">该话题组的成员链接未在保留窗口内</div>'
    )
    # A single-item cluster carries no grouping information: its title is the
    # item's own title, so the card header and the link below it say the same
    # thing twice. Empirically the engine returns mostly 1-item clusters when
    # only one source is reachable, so this is the common case, not an edge
    # case — render those as plain rows and reserve cards for real groups.
    if size == 1:
        return (
            f'<div class="cluster solo"><div class="citems">'
            f"{render_item(items[0])}</div></div>"
        )

    return (
        f'<div class="cluster"><div class="ctitle">{esc(cjk_spacing(display_title or "未命名话题组"))}'
        f"{size_html}{total_html}</div>{summary_html}{body}</div>"
    )


def render_topic(topic: dict[str, Any]) -> str:
    """One topic block: header, clusters, and (if needed) a flat fallback."""
    if not topic.get("ok"):
        err = topic.get("error") or "未知错误"
        return (
            '<div class="topic"><div class="tchead">'
            f'<h2>{esc(topic.get("label") or topic.get("id"))}</h2>'
            f'<span class="q">{esc(topic.get("search_query"))}</span></div>'
            f'<div class="empty">本主题采集失败：{esc(err)}</div></div>'
        )

    results = topic.get("results") or []
    clusters = topic.get("clusters") or []

    if not results:
        return (
            '<div class="topic"><div class="tchead">'
            f'<h2>{esc(topic.get("label") or topic.get("id"))}</h2>'
            f'<span class="q">{esc(topic.get("search_query"))}</span>'
            f'<span class="meta">0 条</span></div>'
            '<div class="empty">该主题在当前可达数据源中本窗口内没有命中</div></div>'
        )

    # Safety net: grouping happens at collection time, and if that step ever
    # breaks (schema drift in the engine's agent export, an unexpected cluster
    # index type) the cards would render empty and silently swallow every real
    # link. So verify the clusters actually account for the results before
    # trusting them; otherwise fall back to a flat list.
    grouped = sum(len(c.get("items") or []) for c in clusters) if clusters else 0

    if clusters and grouped >= len(results):
        cluster_html = "".join(render_cluster(c) for c in clusters)
    else:
        if clusters and grouped < len(results):
            # Grouping lost rows — keep the grouped ones but append the rest
            # rather than dropping data on the floor.
            seen = {id(i) for c in clusters for i in (c.get("items") or [])}
            orphans = [i for i in results if id(i) not in seen]
            parts = [render_cluster(c) for c in clusters if c.get("items")]
            if orphans:
                parts.append(render_cluster({
                    "title": "未归组条目",
                    "summary": "这些条目未能并入任何话题组，按原始顺序保留。",
                    "items": orphans,
                }))
            cluster_html = "".join(parts) or (
                f'<div class="cluster"><div class="citems">'
                f'{"".join(render_item(i) for i in results)}</div></div>'
            )
        else:
            # No clustering at all (single-item topics happen) — flat list.
            cluster_html = (
                f'<div class="cluster"><div class="citems">'
                f'{"".join(render_item(i) for i in results)}</div></div>'
            )

    meta = f'{fmt_int(len(results))} 条 · {fmt_int(len(clusters))} 组'
    return (
        '<div class="topic"><div class="tchead">'
        f'<h2>{esc(topic.get("label") or topic.get("id"))}</h2>'
        f'<span class="q">{esc(topic.get("search_query"))}</span>'
        f'<span class="meta">{meta}</span></div>'
        f"{cluster_html}</div>"
    )


def build_html(bundle: dict[str, Any]) -> str:
    topics = bundle.get("topics") or []
    ok_topics = [t for t in topics if t.get("ok") and t.get("result_count", 0) > 0]
    total_results = sum(t.get("result_count", 0) for t in topics)
    total_clusters = sum(t.get("cluster_count", 0) for t in topics)
    window = bundle.get("window_days") or 30
    generated = bundle.get("generated_at") or "-"

    # "covered" counts only topics that actually produced hits. A topic that
    # ran fine but returned nothing is a legitimate "this window was quiet"
    # answer, not a failure — but it must not be dressed up as coverage.
    # Translation coverage is a headline number, not a footnote: if the
    # translator silently degraded, every title on the page would still look
    # fine (it falls back to English) while being unreadable to the reader.
    tr = {"translated": 0, "cached": 0, "failed": 0}
    for topic in topics:
        for key in tr:
            tr[key] += (topic.get("translate") or {}).get(key, 0) or 0
    tr_total = tr["translated"] + tr["cached"] + tr["failed"]

    # ---- 「每日重建」≠「每日新增」：算出本轮窗口内真正新出现的内容量 ----
    # 用户 11-20 反馈：「30 天资讯的更新怎么是每日？」——根因是页面把
    # 「管线每日重跑」写成了「内容每日更新」。实际上窗口是滚动 30 天，
    # 某天完全可能零新增。这里显式算出近 7 天的新条目数，把两件事分开。
    from datetime import date as _date, timedelta as _td
    _today = _date.today()
    _fresh7 = 0
    _oldest = None
    for _t in topics:
        for _r in (_t.get("results") or []):
            _pa = (_r.get("published_at") or "")[:10]
            if len(_pa) == 10:
                try:
                    _d = _date.fromisoformat(_pa)
                except ValueError:
                    continue
                if _oldest is None or _d < _oldest:
                    _oldest = _d
                if (_today - _d).days <= 7:
                    _fresh7 += 1
    _age_span = (_oldest.isoformat() if _oldest else "—")

    kpis = [
        ("研究窗口", f"{window} 天", "滚动窗口 · 每日重建"),
        ("近 7 天新增", fmt_int(_fresh7), "本窗口内真正新出现的内容"),
        ("产出主题", f"{len(ok_topics)}/{len(topics)}", "本轮有真实命中的主题"),
        ("命中条目", fmt_int(total_results), "去重后的独立链接"),
        ("话题聚类", fmt_int(total_clusters), "相关讨论归并后的组数"),
        (
            "标题中文化",
            f"{fmt_int(tr['translated'] + tr['cached'])}/{fmt_int(tr_total)}" if tr_total else "—",
            f"本轮新译 / 复用缓存 · 失败 {fmt_int(tr['failed'])} 条保留英文",
        ),
    ]
    kpi_html = "".join(
        f'<div class="kpi"><div class="lbl">{esc(lbl)}</div>'
        f'<div class="val">{esc(val)}</div>'
        f'<div class="note">{esc(note)}</div></div>'
        for lbl, val, note in kpis
    )

    topic_html = "".join(render_topic(t) for t in topics) or (
        '<div class="empty">本轮无主题数据</div>'
    )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>30 天研究 · opening.yan.pub</title>
<meta name="description" content="last30days 管线在可达数据源上的真实 30 天研究结果，按话题聚类呈现。">
<style>{CSS}</style>
</head>
<body>
<div class="wrap">
<header>
  <div class="eyebrow">Last 30 Days Research</div>
  <h1>30 天研究 · 真实命中</h1>
  <p class="sub">由 last30days 管线<b>每日重建</b>——但<b>重建不等于每天都有新内容</b>：本页覆盖的是滚动 {window} 天的外部情报，某一轮可能零新增（当天没有值得记录的外部变化）。真正新出现的内容见下方「近 7 天新增」。标题为机器翻译，点「原文」可对照英文原始标题；每条内容都来自实际抓取，不可达的数据源直接标注为不可达，不做补齐、不做生成。</p>
  <div class="stamp">
    <span>重建于 <b>{esc(generated)}</b></span>
    <span>统计窗口 <b>滚动 {esc(window)} 天</b></span>
    <span>近 7 天新增 <b>{fmt_int(_fresh7)} 条</b></span>
    <span>内容最早 <b>{esc(_age_span)}</b></span>
    <span>本轮耗时 <b>{esc(bundle.get('elapsed_s', '-'))}s</b></span>
  </div>
  <div class="timeaxis">
    <div class="tk">🕒 本页的时间口径</div>
    <div class="tgrid">
      <div><div class="k">更新节奏</div><div class="v">每日 09:50 自动重建</div>
        <div class="d">管线每天跑一次，重新检索 + 重新聚类。<b>重建 ≠ 新增</b>。</div></div>
      <div><div class="k">统计窗口</div><div class="v">滚动 {window} 天</div>
        <div class="d">每轮都检索最近 {window} 天，所以老内容会反复出现——<b>这不是 bug</b>，
        看的是窗口内全量，不是每天的增量。</div></div>
      <div><div class="k">本轮新增</div><div class="v">{fmt_int(_fresh7)} 条（近 7 天）</div>
        <div class="d">窗口内 <b>7 天内</b>才发布的条目数。这个数字才代表「最近有什么新东西」。
        某天为 0 说明当天确实没有值得记录的外部变化。</div></div>
    </div>
  </div>
</header>

<div class="kpis">{kpi_html}</div>
{render_health(bundle)}

{topic_html}

<footer>
  <p>管线：last30days 引擎 + 本地计划器（<code>signal_lib</code>）。聚类相关讨论按标题与实体重合度归并，代表项按参与度选取。</p>
  <p>榜单位置与真实市场数据见 <a href="momentum.html">7 日动量榜</a>；总览见 <a href="index.html">首页</a>。</p>
</footer>
</div>
</body>
</html>"""


def main() -> int:
    parser = argparse.ArgumentParser(description="render last30days 30-day research page")
    parser.add_argument("--bundle", required=True, help="bundle JSON from run_l30d_daily.py")
    parser.add_argument("--out", required=True, help="output HTML path")
    args = parser.parse_args()

    bundle_path = Path(args.bundle)
    if not bundle_path.is_file():
        print(f"[l30d-page] bundle not found: {bundle_path}", file=sys.stderr)
        return 2
    bundle = json.loads(bundle_path.read_text(encoding="utf-8"))

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(build_html(bundle), encoding="utf-8")

    topics = bundle.get("topics") or []
    ok = sum(1 for t in topics if t.get("ok"))
    print(
        f"[l30d-page] wrote {out_path} · {ok}/{len(topics)} topics · "
        f"{bundle.get('results_total', 0)} results",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
