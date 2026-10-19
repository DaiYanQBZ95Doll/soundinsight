# -*- coding: utf-8 -*-
"""job_scout：把"人眼扫网页"变成"脚本拉取 + 去重 + 打分 + 只给你 top N"。

数据源（全部为**公开 RSS**，无需登录）：
  · V2EX 外包 / 远程工作 / 招聘 节点
  · 电鸭社区 latest
行为：
  1) 拉取全部源；2) 按 guid/link 去重（状态文件跨次累积）；
  3) 关键词打分（正/负），只输出**本次新增**的 top N；
  4) 产出：docs/job_scout/<日期>.md（人工看）＋ v2/job_scout_items.csv（累积库）。

用法：python job_scout.py [--top 10]
"""
from __future__ import annotations

import argparse
import csv
import datetime
import html
import json
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "v2", "job_scout_state.json")
DB = os.path.join(HERE, "v2", "job_scout_items.csv")
OUTDIR = os.path.join(HERE, "docs", "job_scout")

FEEDS = [
    ("电鸭", "https://eleduck.com/feed/latest.xml"),
]
# V2EX 在本环境内**程序化访问被拦**（global.v2ex.co TLS 凭证失败、www.v2ex.com 超时）；
# 其节点数据改由 `--import-file` 导入（由具备该通路的一方取回 JSON 后并入同一去重库与打分流程）。
IMPORT_HINT = ("V2EX-外包 / V2EX-远程：本环境程序化访问被拦，"
               "请用 --import-file 导入（格式：[{title, link, published}]）")

POS = ["AI", "大模型", "LLM", "数据", "标注", "评测", "评估", "Python", "自动化",
       "Agent", "智能体", "工作流", "RAG", "模型训练", "微调", "远程", "兼职",
       "项目", "合作", "外包", "交付", "爬虫", "数据处理", "报告"]
NEG = ["驻场", "坐班", "前端", "UI", "设计", "Crypto", "交易所", "编剧", "短剧",
       "SEO", "投放", "BD", "销售", "讲师", "客服", "运营", "主播", "剪辑",
       "Java", "PHP", "Go 后端", "Android", "iOS", "逆向", "广告联盟"]
# 强正：命中即可显著提分
STRONG = ["AI", "大模型", "LLM", "标注", "评测", "Python", "自动化", "Agent", "智能体",
          "模型训练", "微调", "数据"]


def fetch(url: str, timeout: int = 20) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "job-scout/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def parse_rss(xml_text: str, source: str) -> list[dict]:
    out = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return out
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        desc = (it.findtext("description") or "").strip()
        pub = (it.findtext("pubDate") or "").strip()
        guid = (it.findtext("guid") or link or title).strip()
        if not title or not link:
            continue
        desc_plain = html.unescape(re.sub(r"<[^>]+>", " ", desc))
        out.append({"source": source, "title": title, "link": link,
                    "guid": guid, "published": pub, "desc": desc_plain[:400]})
    return out


def score(item: dict) -> tuple[int, list[str], list[str]]:
    text = item["title"] + " " + item["desc"]
    pos = [k for k in POS if k.lower() in text.lower()]
    neg = [k for k in NEG if k.lower() in text.lower()]
    strong = [k for k in STRONG if k.lower() in text.lower()]
    s = 2 * len(strong) + len(pos) - 2 * len(neg)
    return s, pos, neg


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--import-file", default="",
                    help="导入外部取回的条目 JSON：[{title, link, published?}]")
    a = ap.parse_args()
    print(f"  {IMPORT_HINT}")
    state = {"seen": []}
    if os.path.isfile(STATE):
        try:
            state = json.load(open(STATE, encoding="utf-8"))
        except ValueError:
            state = {"seen": []}
    seen = set(state.get("seen") or [])

    items, errors, counts = [], [], {}
    for name, url in FEEDS:
        try:
            parsed = parse_rss(fetch(url), name)
            counts[name] = len(parsed)
            items += parsed
        except Exception as e:  # noqa: BLE001
            counts[name] = 0
            errors.append(f"{name}: {type(e).__name__}")
    print(f"  抓取 {len(items)} 条｜按源：" +
          "｜".join(f"{k} {v}" for k, v in counts.items()) +
          (f"｜失败 {errors}" if errors else ""))
    zero = [k for k, v in counts.items() if v == 0]
    if zero:
        print(f"  [警告] 以下源返回 0 条（可能是反爬/格式变化/需登录）：{zero}")

    if a.import_file and os.path.isfile(a.import_file):
        try:
            ext = json.load(open(a.import_file, encoding="utf-8"))
        except ValueError:
            ext = []
        added = 0
        for it in ext if isinstance(ext, list) else []:
            title, link = str(it.get("title") or "").strip(), str(it.get("link") or "").strip()
            if not title or not link:
                continue
            items.append({"source": str(it.get("source") or "imported"), "title": title,
                          "link": link, "guid": link, "published": str(it.get("published") or ""),
                          "desc": str(it.get("desc") or "")[:400]})
            added += 1
        print(f"  [导入] {added} 条（{os.path.basename(a.import_file)}）")

    fresh = [it for it in items if it["guid"] not in seen]
    for it in fresh:
        it["score"], it["pos"], it["neg"] = score(it)
    fresh.sort(key=lambda x: (-x["score"], x["title"]))
    first_run = not seen
    top = fresh[:a.top]

    os.makedirs(OUTDIR, exist_ok=True)
    today = datetime.date.today().isoformat()
    md = [f"# 需求扫描 {today}", "",
          f"> 抓取 {len(items)} 条｜**新增 {len(fresh)} 条**｜以下为按匹配度排序的 top {len(top)}"
          f"{'（首次运行：把当前全部当作新增）' if first_run else ''}", "",
          "| # | 分 | 来源 | 标题 | 命中 | 退避 | 链接 |",
          "|---|---|---|---|---|---|---|"]
    for i, it in enumerate(top, 1):
        t = it["title"].replace("|", "／")[:60]
        md.append(f"| {i} | {it['score']} | {it['source']} | {t} | "
                  f"{'、'.join(it['pos'][:4]) or '—'} | "
                  f"{'、'.join(it['neg'][:3]) or '—'} | [打开]({it['link']}) |")
    md += ["", f"> 累积库：`{os.path.relpath(DB, HERE)}`｜状态：`{os.path.relpath(STATE, HERE)}`"]
    out = os.path.join(OUTDIR, f"{today}.md")
    open(out, "w", encoding="utf-8", newline="\n").write("\n".join(md) + "\n")
    print("\n".join(md[3:3 + min(12, len(top) + 2)]))

    # 累积库
    new_db = not os.path.isfile(DB)
    with open(DB, "a", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        if new_db:
            w.writerow(["扫描日", "来源", "标题", "链接", "发布时间", "分数", "命中", "退避"])
        for it in fresh:
            w.writerow([today, it["source"], it["title"], it["link"], it["published"],
                        it["score"], "、".join(it["pos"]), "、".join(it["neg"])])

    state["seen"] = sorted(seen | {it["guid"] for it in items})
    state["last_run"] = datetime.datetime.now().isoformat(timespec="seconds")
    json.dump(state, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"\n  [写出] {os.path.relpath(out, HERE)}｜累积库已更新｜已记 {len(state['seen'])} 条去重键")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
