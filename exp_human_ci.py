# -*- coding: utf-8 -*-
"""人工口径的补充统计：bootstrap 区间 + 按域（耳机/音箱）拆分 + 分卡来源明细。

动机：`exp_human_caliber.py` 只给了点估计；论文要求所有指标带区间，且人工集由
多个不同抽样框的卡片构成（p0/recheck 触发档、clean_alerts、vocab_test…），
按来源拆分可避免"把不同抽样框混为一谈"。

产物：v2/exp_human_ci.json
"""
from __future__ import annotations

import csv
import importlib.util
import json
import os
import random
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))


def boot(y, p, n=2000, seed=42):
    rng = random.Random(seed)
    N = len(y)
    if N == 0:
        return (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    accs, Ps, Rs, F1s = [], [], [], []
    for _ in range(n):
        idx = [rng.randrange(N) for _ in range(N)]
        yy = [y[i] for i in idx]
        pp = [p[i] for i in idx]
        tp = sum(1 for a, b in zip(yy, pp) if a == 1 and b == 1)
        fp = sum(1 for a, b in zip(yy, pp) if a == 0 and b == 1)
        fn = sum(1 for a, b in zip(yy, pp) if a == 1 and b == 0)
        tn = len(yy) - tp - fp - fn
        P = tp / (tp + fp) if tp + fp else 0.0
        R = tp / (tp + fn) if tp + fn else 0.0
        Ps.append(P)
        Rs.append(R)
        F1s.append(2 * P * R / (P + R) if P + R else 0.0)
        accs.append((tp + tn) / len(yy))
    q = lambda v: (sorted(v)[int(0.025 * n)], sorted(v)[int(0.975 * n)])  # noqa: E731
    return (*q(accs), *q(Ps), *q(Rs), *q(F1s))


def main() -> int:
    gold = json.load(open(os.path.join(HERE, "v2", "human_gold.json"), encoding="utf-8"))
    rows, labels = [], {}
    with open(os.path.join(HERE, "labeled_llm.csv"), encoding="utf-8", errors="replace") as fh:
        for i, r in enumerate(csv.DictReader(fh)):
            rows.append(r["text"])
            labels[i] = 1 if str(r.get("sound_negative_llm")) == "1" else 0
    g = [r for r in gold if r["verdict"] in ("0", "1")]
    item_idx = [r["row_index"] for r in g]
    y = [int(r["verdict"]) for r in g]

    # 各方法在人工集上的二值预测
    preds = {}
    spec = importlib.util.spec_from_file_location("b1", os.path.join(HERE, "exp_b1_rules.py"))
    b1 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(b1)
    preds["B1"] = [1 if b1.score(rows[i]) >= 0.5 else 0 for i in item_idx]
    for tag, f in (("B2", "exp_b2lr_test.json"), ("M_hard", "exp_mhard_test.json"),
                   ("B4_zeroshot", "exp_b4llm_zeroshot_test.json")):
        p = os.path.join(HERE, "v2", f)
        if not os.path.isfile(p):
            continue
        d = json.load(open(p, encoding="utf-8"))
        # 这些预测只覆盖划分；人工集不在划分内 → 用模型重新预测（见下方模型分支）
    import numpy as np
    import torch
    from transformers import (DistilBertForSequenceClassification, DistilBertTokenizer)
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    for tag, d in (("M_hard", "model_thesis_hard"), ("M_base", "model_thesis_base")):
        pth = os.path.join(HERE, "v2", d)
        if not os.path.isdir(pth):
            continue
        tok = DistilBertTokenizer.from_pretrained(pth)
        model = DistilBertForSequenceClassification.from_pretrained(pth).to(dev).eval()
        ps = []
        with torch.no_grad():
            for b in range(0, len(item_idx), 64):
                e = tok([rows[i] for i in item_idx[b:b + 64]], padding=True, truncation=True,
                        max_length=256, return_tensors="pt")
                e = {k: v.to(dev) for k, v in e.items()}
                ps += torch.softmax(model(**e).logits, -1)[:, 1].cpu().tolist()
        preds[tag] = [1 if q >= 0.5 else 0 for q in ps]

    out = {"n": len(g), "pos": int(sum(y)), "methods": {}}
    print(f"  人工集 n={len(g)}（正 {sum(y)}）")
    for name, p in preds.items():
        acc_lo, acc_hi, P_lo, P_hi, R_lo, R_hi, F_lo, F_hi = boot(y, p)
        tp = sum(1 for a, b in zip(y, p) if a == 1 and b == 1)
        fp = sum(1 for a, b in zip(y, p) if a == 0 and b == 1)
        fn = sum(1 for a, b in zip(y, p) if a == 1 and b == 0)
        tn = len(y) - tp - fp - fn
        P = tp / (tp + fp) if tp + fp else 0.0
        R = tp / (tp + fn) if tp + fn else 0.0
        F1 = 2 * P * R / (P + R) if P + R else 0.0
        out["methods"][name] = {
            "acc": round((tp + tn) / len(y), 4), "acc_ci": [round(acc_lo, 4), round(acc_hi, 4)],
            "P": round(P, 4), "P_ci": [round(P_lo, 4), round(P_hi, 4)],
            "R": round(R, 4), "R_ci": [round(R_lo, 4), round(R_hi, 4)],
            "F1": round(F1, 4), "F1_ci": [round(F_lo, 4), round(F_hi, 4)],
            "tp": tp, "fp": fp, "fn": fn, "tn": tn}
        print(f"  [{name:12s}] acc {out['methods'][name]['acc']*100:.1f}%"
              f"（{acc_lo*100:.0f}–{acc_hi*100:.0f}）｜F1 {F1*100:.1f}%"
              f"（{F_lo*100:.0f}–{F_hi*100:.0f}）｜P {P*100:.1f}%（{P_lo*100:.0f}–{P_hi*100:.0f}）")

    # 按域拆分（仅人工集内部；各域抽样框不同，仅作描述性对比）
    print("\n  按域拆分（描述性，不跨域合并）：")
    for dom in sorted({r["domain"] for r in g}):
        sel = [k for k, r in enumerate(g) if r["domain"] == dom]
        yy = [y[k] for k in sel]
        line = {"n": len(sel), "pos": int(sum(yy)), "methods": {}}
        for name, p in preds.items():
            pp = [p[k] for k in sel]
            tp = sum(1 for a, b in zip(yy, pp) if a == 1 and b == 1)
            fp = sum(1 for a, b in zip(yy, pp) if a == 0 and b == 1)
            fn = sum(1 for a, b in zip(yy, pp) if a == 1 and b == 0)
            P = tp / (tp + fp) if tp + fp else 0.0
            R = tp / (tp + fn) if tp + fn else 0.0
            line["methods"][name] = {"P": round(P, 4), "R": round(R, 4),
                                     "F1": round(2 * P * R / (P + R), 4) if P + R else 0.0}
        out[f"domain_{dom}"] = line
        print(f"    [{dom}] n={len(sel)}（正 {sum(yy)}）｜" +
              "｜".join(f"{k} F1 {v['F1']*100:.1f}%" for k, v in line["methods"].items()))

    # 按卡来源明细（抽样框不同，避免混池）
    print("\n  按卡来源（抽样框不同，须分别说明）：")
    per = {}
    for sheet in sorted({r["sheet"] for r in g}):
        sel = [k for k, r in enumerate(g) if r["sheet"] == sheet]
        yy = [y[k] for k in sel]
        per[sheet] = {"n": len(sel), "pos": int(sum(yy))}
        print(f"    {sheet:28s} n={len(sel):3d}（正 {sum(yy):3d}）")
    out["per_sheet"] = per
    json.dump(out, open(os.path.join(HERE, "v2", "exp_human_ci.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print("  [写出] v2/exp_human_ci.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
