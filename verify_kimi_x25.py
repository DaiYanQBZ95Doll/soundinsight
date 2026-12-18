# -*- coding: utf-8 -*-
"""独立复核 Kimi 段 2 的两条复算（我自己的 X-25 结论可能错了）。

要复算的四件事：
 ① v1 划分重放：train 80,000/1,006 正例、val 20,000/251 正例（seed 待定，先试 42）；
 ② val_v2 对 v1 **真实训练侧** 的重合（Kimi 报 6.30%）；
 ③ 人类真值场对 v1 真实训练侧的重合（Kimi 报金标 390/500 = 78.0%）；
 ④ val_v3_test 对 v1 真实训练侧 / 对 v2 训练侧（索引级与文本级，Kimi 报 v2 索引级 0、文本级 6.37%）。
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))


def h(t):
    return hashlib.sha256(re.sub(r"\s+", " ", str(t)).strip()
                          .encode("utf-8", "replace")).hexdigest()


def texts_of(path, col="text"):
    out = []
    with open(path, encoding="utf-8", errors="replace") as fh:
        for r in csv.DictReader(fh):
            out.append(str(r.get(col) or ""))
    return out


# v1 语料与标签
before = texts_of(os.path.join(HERE, "labeled_llm_before_treble.csv"))
lab = []
with open(os.path.join(HERE, "labeled_llm_before_treble.csv"), encoding="utf-8",
          errors="replace") as fh:
    for r in csv.DictReader(fh):
        lab.append(int(float(r.get("sound_negative_llm") or r.get("label") or 0)))
print(f"v1 语料文件：{len(before):,} 行｜正例 {sum(lab):,}｜唯一文本 {len({h(t) for t in before}):,}")

from sklearn.model_selection import train_test_split  # noqa: E402
ok_seed = None
for seed in (42, 0, 1, 2024, 2025, 2026, 123, 7):
    tr, va = train_test_split(list(range(len(lab))), test_size=0.2, random_state=seed,
                              stratify=lab)
    n_tr_pos = sum(lab[i] for i in tr)
    n_va_pos = sum(lab[i] for i in va)
    if len(tr) == 80000 and n_tr_pos == 1006 and n_va_pos == 251:
        ok_seed = seed
        print(f"  ① 划分重放命中：seed={seed}｜train {len(tr):,}/{n_tr_pos}｜val {len(va):,}/{n_va_pos}")
        tr_set, va_set = set(tr), set(va)
        break
if ok_seed is None:
    print("  ① 未能在常见 seed 上重放四数 → 需从 w6 manifest 取 v1 划分方式")
    sys.exit(1)

h_train = {h(before[i]) for i in tr_set}
h_val = {h(before[i]) for i in va_set}

# ② val_v2 对 v1 真实训练侧
v2t = texts_of(os.path.join(HERE, "val_v2.csv"))
in_tr = sum(1 for t in v2t if h(t) in h_train)
in_va = sum(1 for t in v2t if h(t) in h_val)
print(f"  ② val_v2 {len(v2t):,} 条：对 v1 **真实训练侧** 重合 {in_tr:,}"
      f"（{in_tr/len(v2t)*100:.2f}%）｜对 val 侧 {in_va:,}（{in_va/len(v2t)*100:.2f}%）")

# ③ 人工真值场
cases = {}
key = json.load(open(os.path.join(HERE, "v2", "gold_set_key.json"), encoding="utf-8"))["items"]
cases["金标 500"] = [it["row_index"] for it in key]
for f, label in (("docs/gold_set/attribution_test.csv", "归因 50"),
                 ("docs/gold_set/clean_alerts.csv", "干净告警 115"),
                 ("docs/gold_set/vocab_test.csv", "词表 100"),
                 ("docs/gold_set/p0_accept.csv", "验收 100"),
                 ("docs/gold_set/recheck.csv", "复核 100")):
    p = os.path.join(HERE, f)
    if os.path.isfile(p):
        with open(p, encoding="utf-8-sig", errors="replace") as fh:
            cases[label] = [int(r["row_index"]) for r in csv.DictReader(fh)
                            if str(r.get("row_index", "")).strip()]
corpus = texts_of(os.path.join(HERE, "labeled_llm.csv"))
for label, idxs in cases.items():
    ts = [corpus[i] for i in idxs if 0 <= i < len(corpus)]
    a = sum(1 for t in ts if h(t) in h_train)
    b = sum(1 for t in ts if h(t) in h_val)
    print(f"  ③ {label:<10} n={len(ts):<4}｜对 v1 训练侧 {a:>4}（{a/max(1,len(ts))*100:5.1f}%）"
          f"｜对 val 侧 {b:>4}（{b/max(1,len(ts))*100:5.1f}%）")

# ④ val_v3_test 对两侧 + 对 v2 训练侧
v3 = texts_of(os.path.join(HERE, "val_v3_test.csv"))
a = sum(1 for t in v3 if h(t) in h_train)
b = sum(1 for t in v3 if h(t) in h_val)
lab_all = []
with open(os.path.join(HERE, "labeled_llm.csv"), encoding="utf-8", errors="replace") as fh:
    for r in csv.DictReader(fh):
        lab_all.append(int(float(r.get("sound_negative_llm") or 0)))
tr2, va2 = train_test_split(list(range(len(lab_all))), test_size=0.2, random_state=42,
                            stratify=lab_all)
h_t2 = {h(corpus[i]) for i in tr2}
h_v2 = {h(corpus[i]) for i in va2}
c = sum(1 for t in v3 if h(t) in h_t2)
d = sum(1 for t in v3 if h(t) in h_v2)
print(f"  ④ val_v3_test {len(v3):,} 条：对 v1 训练侧 {a:,}（{a/len(v3)*100:.2f}%）"
      f"｜对 v1 val 侧 {b:,}｜对 v2 训练侧（文本级）{c:,}（{c/len(v3)*100:.2f}%）"
      f"｜对 v2 留出侧 {d:,}（{d/len(v3)*100:.2f}%）")
json.dump({"v1_seed": ok_seed, "val_v2_vs_v1_train_pct": round(in_tr / len(v2t) * 100, 2),
           "val_v3_vs_v1_train_pct": round(a / len(v3) * 100, 2),
           "val_v3_vs_v2_train_pct": round(c / len(v3) * 100, 2)},
          open(os.path.join(HERE, "v2", "kimi_x25_recheck.json"), "w", encoding="utf-8"),
          ensure_ascii=False, indent=2)
print("[写出] v2/kimi_x25_recheck.json")
