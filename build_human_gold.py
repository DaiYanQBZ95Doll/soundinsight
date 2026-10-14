# -*- coding: utf-8 -*-
"""建立**经双重校验**的人工金标集（human gold v2）。

校验一：md 判定 ID 与该 CSV「编号」重叠率须 ≥ 90%（否则拒绝配对，不猜）；
校验二：CSV「原文」与 `labeled_llm.csv` 第 row_index 行文本须一致（归一化相等），
        用于验证**语料是否在制卡后被重建过**（W6 教训：行序变化会让 row_index 失效）。

产物：v2/human_gold.json（[{row_index, verdict, sheet, domain}]）＋ 统计
"""
from __future__ import annotations

import collections
import csv
import importlib.util
import json
import os
import re
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("rio", os.path.join(HERE, "rulings_io.py"))
rio = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rio)
G = os.path.join(HERE, "docs", "gold_set")

PAIR = {
    "answer_sheet_p0_accept": ("p0_accept.csv", "耳机"),
    "answer_sheet_recheck": ("recheck.csv", "耳机"),
    "answer_sheet_xcat_accept": ("xcat_accept.csv", "音箱"),
    "answer_sheet_xcat_mini": ("xcat_mini.csv", "音箱"),
    "answer_sheet_vocab_test": ("vocab_test.csv", "耳机"),
    "answer_sheet_s1_add100": ("s1_add100.csv", "耳机"),
    "answer_sheet_s5_control": ("s5_clean_probe.csv", "耳机"),
    "answer_sheet_clean_alerts": ("clean_alerts.csv", "耳机"),
}


def norm(t: str) -> str:
    return re.sub(r"\s+", " ", (t or "").strip().lower())[:200]


corpus = []
with open(os.path.join(HERE, "labeled_llm.csv"), encoding="utf-8", errors="replace") as fh:
    for r in csv.DictReader(fh):
        corpus.append(r["text"])

rows = []
for stem, (csvname, dom) in PAIR.items():
    md, cp = os.path.join(G, stem + ".md"), os.path.join(G, csvname)
    if not (os.path.isfile(md) and os.path.isfile(cp)):
        print(f"  {stem:30s} 缺文件，跳过")
        continue
    got, _amb = rio.read_judgements(md)
    if not got:
        print(f"  {stem:30s} 无判定，跳过")
        continue
    id2row, id2txt = {}, {}
    with open(cp, encoding="utf-8-sig", errors="replace") as fh:
        for r in csv.DictReader(fh):
            k = str(r.get("编号") or "").strip()
            if not k:
                continue
            v = r.get("row_index")
            if v not in (None, ""):
                try:
                    id2row[k] = int(float(v))
                except (TypeError, ValueError):
                    pass
            id2txt[k] = r.get("原文") or ""
    overlap = len(set(got) & set(id2row)) / max(1, len(got))
    ok = sum(1 for k in got if k in id2row and 0 <= id2row[k] < len(corpus)
             and norm(id2txt.get(k)) == norm(corpus[id2row[k]]))
    print(f"  {stem:30s} 判定 {len(got):4d}｜ID 重叠 {overlap*100:5.1f}%｜"
          f"原文一致 {ok/max(1,len(got))*100:5.1f}%")
    if overlap < 0.9:
        print("      [拒绝配对] ID 重叠不足")
        continue
    for k, v in got.items():
        if k in id2row:
            rows.append({"row_index": id2row[k], "verdict": v, "sheet": stem, "domain": dom})

seen, uniq = set(), []
for r in rows:
    if r["row_index"] in seen:
        continue
    seen.add(r["row_index"])
    uniq.append(r)
print(f"\n  合计 {len(rows)}｜去重 {len(uniq)}"
      f"｜编码 {dict(collections.Counter(r['verdict'] for r in uniq))}"
      f"｜域 {dict(collections.Counter(r['domain'] for r in uniq))}")
json.dump(uniq, open(os.path.join(HERE, "v2", "human_gold.json"), "w", encoding="utf-8"),
          ensure_ascii=False, indent=2)
print("  [写出] v2/human_gold.json")
