# -*- coding: utf-8 -*-
"""论文表格生成器：扫描 v2/exp_*_metrics.json，输出 Markdown 表格（**禁止手抄数字**）。

产物：docs/thesis/tables/exp_results.md（含划分指纹与生成时刻，保证可追溯）
"""
from __future__ import annotations

import datetime
import glob
import hashlib
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
OUTDIR = os.path.join(HERE, "docs", "thesis", "tables")


def human_table() -> None:
    """人工口径表（n=581 分层样本）：绝对指标不可外推，仅用于配对比较。"""
    p = os.path.join(HERE, "v2", "exp_human_caliber.json")
    if not os.path.isfile(p):
        return
    d = json.load(open(p, encoding="utf-8"))
    la, hm, mc = d["label_agreement"], d["human_set_metrics"], d["mcnemar_human"]
    md = ["# 人工口径结果（脚本生成）", "",
          f"> 人工金标 n={d['n_human']}（**分数分层样本，非随机 → 绝对指标不可外推**）", "",
          "| 方法 | 准确率 | P | R | F1 |", "|---|---|---|---|---|"]
    for k in ("B1", "B2", "M_base", "M_hard"):
        if k in hm:
            v = hm[k]
            md.append(f"| {k} | {v['acc']*100:.1f}% | {v['P']*100:.1f}% | {v['R']*100:.1f}% | "
                      f"**{v['F1']*100:.1f}%** |")
    # LLM 在人工真值上的表现（B4，来自 exp_b4llm_human.json；不受循环性影响）
    p3 = os.path.join(HERE, "v2", "exp_b4llm_human.json")
    if os.path.isfile(p3):
        b4 = json.load(open(p3, encoding="utf-8"))["B4_zeroshot"]
        md.append(f"| **B4 LLM 零样本** | **{b4['acc']*100:.1f}%** | {b4['P']*100:.1f}% | "
                  f"{b4['R']*100:.1f}% | **{b4['F1']*100:.1f}%** |")
    md += ["", "## 三方标签一致性（Cohen's κ）", "",
           "| 对比 | 一致率 | κ |", "|---|---|---|"]
    for k, label in (("human_vs_v2llm", "人工 vs v2-LLM"), ("human_vs_v1", "人工 vs v1"),
                     ("v2llm_vs_v1", "v2-LLM vs v1")):
        if k in la:
            md.append(f"| {label} | {la[k]['agreement']*100:.1f}% | {la[k]['kappa']:.3f} |")
    md += ["", "## 配对检验（McNemar）", "", "| 对比 | 只A对 | 只B对 | p |", "|---|---|---|---|"]
    for k, v in mc.items():
        md.append(f"| {k} | {v['onlyA']} | {v['onlyB']} | {v['p']} |")
    out = os.path.join(OUTDIR, "human_caliber.md")
    open(out, "w", encoding="utf-8", newline="\n").write("\n".join(md) + "\n")
    print(f"  [写出] {os.path.relpath(out, HERE)}")

def main() -> int:
    os.makedirs(OUTDIR, exist_ok=True)
    sp_path = os.path.join(HERE, "v2", "thesis_split.json")
    sp = json.load(open(sp_path, encoding="utf-8"))
    sp_fp = hashlib.sha256(json.dumps(sp["stats"], sort_keys=True).encode()).hexdigest()[:16]
    st = sp["stats"]["test"]

    rows = []
    for p in sorted(glob.glob(os.path.join(HERE, "v2", "exp_*_test_metrics.json"))):
        m = json.load(open(p, encoding="utf-8"))
        t = m["thr0.5"]
        rows.append((m.get("name", os.path.basename(p)), m["n"], m["pos"],
                     t["P"], t["R"], t["F1"], m["P_ci"], m["R_ci"], m["F1_ci"],
                     m["auc_pr"], m["ece"], t["tp"], t["fp"], t["fn"]))
    rows.sort(key=lambda r: -r[5])

    md = [f"# 实验结果表（自动生成，{datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}）", "",
          f"> 划分：`v2/thesis_split.json`（指纹 `{sp_fp}`）｜测试集 n={st['n']}，"
          f"正例 {st['pos_v2llm']}（{st['rate_v2llm']*100:.2f}%）｜口径：**v2-LLM 标签**", "",
          "| 方法 | n | 正例 | P | P 95%CI | R | R 95%CI | F1 | F1 95%CI | AUC-PR | ECE | TP/FP/FN |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for (name, n, pos, P, R, F1, Pci, Rci, Fci, ap, ec, tp, fp, fn) in rows:
        pc = f"{Pci[0]*100:.0f}–{Pci[1]*100:.0f}"
        rc = f"{Rci[0]*100:.0f}–{Rci[1]*100:.0f}"
        fc = f"{Fci[0]*100:.0f}–{Fci[1]*100:.0f}"
        md.append(f"| {name} | {n} | {pos} | {P*100:.1f}% | {pc} | {R*100:.1f}% | {rc} | "
                  f"**{F1*100:.1f}%** | {fc} | {ap:.3f} | {ec:.3f} | {tp}/{fp}/{fn} |")
    md += ["", "> 口径说明：所有数字来自 `thesis_eval.py` 对冻结划分的计算；"
               "配对比较用 `--mcnemar`（同一测试集）。", ""]
    out = os.path.join(OUTDIR, "exp_results.md")
    open(out, "w", encoding="utf-8", newline="\n").write("\n".join(md))
    print(f"  [写出] {os.path.relpath(out, HERE)}（{len(rows)} 行）")
    human_table()
    print("\n".join(md[4:4 + min(6, len(rows))]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
