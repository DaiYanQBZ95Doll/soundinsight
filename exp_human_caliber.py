# -*- coding: utf-8 -*-
"""标签源对照 + 人工口径分析（论文核心章节的数据）。

三件事：
  ① **三方标签一致性**：人工（597 条）vs v2-LLM 标签 vs v1 冻结标签 → 一致率 + Cohen's κ
     ＋ 不一致类型分解（模型误报/漏报/类目缺口）
  ② **各方法在人工集上的表现**：B1/B2/M-base/M-hard 在同一批人工条目上的 P/R/F1 与配对 McNemar
     ⚠️ 诚实前提：人工集为**分数分层样本**（非随机），故这里的绝对指标**不能外推为总体指标**，
        仅用于**方法间配对比较**与**口径差异**分析。
  ③ **标签源敏感性**：同一模型在 v1 标签 vs v2 标签下的测试集指标差异

产物：v2/exp_human_caliber.json、v2/exp_label_sensitivity.json
"""
from __future__ import annotations

import collections
import csv
import json
import math
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))

import numpy as np  # noqa: E402


def kappa(pairs):
    n = len(pairs)
    if not n:
        return 0.0, 0.0, 0.0
    cats = sorted({x for p in pairs for x in p})
    po = sum(1 for a, b in pairs if a == b) / n
    pe = sum((sum(1 for a, _ in pairs if a == c) / n) * (sum(1 for _a, b in pairs if b == c) / n)
             for c in cats)
    return po, pe, ((po - pe) / (1 - pe) if pe != 1 else 0.0)


def mcnemar(pa, pb, y):
    b = c = 0
    for x, z, t in zip(pa, pb, y):
        ca, cb = (x == t), (z == t)
        if ca and not cb:
            b += 1
        elif cb and not ca:
            c += 1
    chi = (abs(b - c) - 1) ** 2 / (b + c) if b + c else 0.0
    return {"onlyA": b, "onlyB": c, "chi2": round(chi, 3),
            "p": round(math.erfc(math.sqrt(chi / 2)), 5) if b + c else 1.0}


def main() -> int:
    rows, labels, v1 = [], {}, {}
    with open(os.path.join(HERE, "labeled_llm.csv"), encoding="utf-8", errors="replace") as fh:
        for i, r in enumerate(csv.DictReader(fh)):
            rows.append(r["text"])
            labels[i] = 1 if str(r.get("sound_negative_llm")) == "1" else 0
            v1[i] = 1 if str(r.get("sound_negative")) == "1" else 0
    gold = json.load(open(os.path.join(HERE, "v2", "human_gold.json"), encoding="utf-8"))
    g = [(r["row_index"], r["verdict"], r["domain"]) for r in gold if r["verdict"] in ("0", "1")]
    print(f"  人工集（可用于一致性/配对）：{len(g)} 条"
          f"｜正例 {sum(1 for _i, v, _d in g if v == '1')}")

    # ---------- ① 三方一致性 ----------
    hp = [(int(v), labels[i]) for i, v, _d in g]           # 人工 vs v2-LLM
    hv1 = [(int(v), v1[i]) for i, v, _d in g]              # 人工 vs v1
    l12 = [(labels[i], v1[i]) for i, _v, _d in g]          # v2 vs v1
    out1 = {}
    for nm, pr in (("human_vs_v2llm", hp), ("human_vs_v1", hv1), ("v2llm_vs_v1", l12)):
        po, pe, k = kappa(pr)
        out1[nm] = {"n": len(pr), "agreement": round(po, 4), "kappa": round(k, 4)}
        print(f"  [一致性] {nm:16s} n={len(pr)}｜一致率 {po*100:.1f}%｜κ {k:.3f}")
    fp = sum(1 for h, m in hp if m == 1 and h == 0)        # 模型说正、人工说负
    fn_ = sum(1 for h, m in hp if m == 0 and h == 1)
    out1["disagreement_types"] = {"llm_false_positive": fp, "llm_false_negative": fn_}
    print(f"  不一致分解（人工 vs v2-LLM）：模型误报 {fp}｜模型漏报 {fn_}")

    # ---------- ② 各方法在人工集上的表现（配对比较用） ----------
    idx = [i for i, _v, _d in g]
    y = [int(v) for _i, v, _d in g]
    import importlib.util
    spec = importlib.util.spec_from_file_location("b1", os.path.join(HERE, "exp_b1_rules.py"))
    b1 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(b1)
    preds = {"B1": [1 if b1.score(rows[i]) >= 0.5 else 0 for i in idx]}

    # B2：现场训练（train 划分）后预测人工集
    sp = json.load(open(os.path.join(HERE, "v2", "thesis_split.json"), encoding="utf-8"))
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    tr = sp["row_index"]["train"]
    vec = TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True,
                          strip_accents="unicode", max_features=400000)
    Xtr = vec.fit_transform([rows[i] for i in tr])
    clf = LogisticRegression(class_weight="balanced", C=4.0, max_iter=3000, solver="liblinear")
    clf.fit(Xtr, np.array([labels[i] for i in tr]))
    pb2 = clf.predict_proba(vec.transform([rows[i] for i in idx]))[:, 1]
    preds["B2"] = [1 if p >= 0.5 else 0 for p in pb2]

    # M（两个变体）：用已保存模型预测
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
            for b in range(0, len(idx), 64):
                e = tok([rows[i] for i in idx[b:b + 64]], padding=True, truncation=True,
                        max_length=256, return_tensors="pt")
                e = {k: v.to(dev) for k, v in e.items()}
                ps += torch.softmax(model(**e).logits, -1)[:, 1].cpu().tolist()
        preds[tag] = [1 if p >= 0.5 else 0 for p in ps]

    res2 = {}
    for nm, p in preds.items():
        tp = sum(1 for a, b in zip(y, p) if a == 1 and b == 1)
        fp2 = sum(1 for a, b in zip(y, p) if a == 0 and b == 1)
        fn2 = sum(1 for a, b in zip(y, p) if a == 1 and b == 0)
        P = tp / (tp + fp2) if tp + fp2 else 0.0
        R = tp / (tp + fn2) if tp + fn2 else 0.0
        F1 = 2 * P * R / (P + R) if P + R else 0.0
        acc = (tp + sum(1 for a, b in zip(y, p) if a == 0 and b == 0)) / len(y)
        res2[nm] = {"acc": round(acc, 4), "P": round(P, 4), "R": round(R, 4), "F1": round(F1, 4),
                    "tp": tp, "fp": fp2, "fn": fn2}
        print(f"  [人工集] {nm:7s} 准确率 {acc*100:.1f}%｜P {P*100:.1f}｜R {R*100:.1f}"
              f"｜F1 {F1*100:.1f}｜TP{tp}/FP{fp2}/FN{fn2}")
    pairs = {}
    names = list(preds)
    for a in range(len(names)):
        for b in range(a + 1, len(names)):
            pairs[f"{names[a]}_vs_{names[b]}"] = mcnemar(preds[names[a]], preds[names[b]], y)
    for k2, v2_ in pairs.items():
        print(f"  [McNemar·人工集] {k2:16s} 只A对 {v2_['onlyA']}｜只B对 {v2_['onlyB']}"
              f"｜p {v2_['p']}")

    # ---------- ③ 标签源敏感性（测试集） ----------
    out3 = {}
    te = sp["row_index"]["test"]
    for tag, f in (("M_hard", "exp_mhard_test.json"), ("B2", "exp_b2lr_test.json")):
        pth = os.path.join(HERE, "v2", f)
        if not os.path.isfile(pth):
            continue
        pr = json.load(open(pth, encoding="utf-8"))
        row = {}
        for lname, lmap in (("v2llm", labels), ("v1", v1)):
            yy = [lmap[i] for i in te]
            pp = [pr[str(i)] for i in te]
            tp = sum(1 for a, b in zip(yy, pp) if a == 1 and b >= 0.5)
            fp3 = sum(1 for a, b in zip(yy, pp) if a == 0 and b >= 0.5)
            fn3 = sum(1 for a, b in zip(yy, pp) if a == 1 and b < 0.5)
            P = tp / (tp + fp3) if tp + fp3 else 0.0
            R = tp / (tp + fn3) if tp + fn3 else 0.0
            row[lname] = {"pos": int(sum(yy)), "P": round(P, 4), "R": round(R, 4),
                          "F1": round(2 * P * R / (P + R), 4) if P + R else 0.0}
        out3[tag] = row
        print(f"  [标签源敏感性] {tag}: v2-LLM 正例 {row['v2llm']['pos']}／F1 "
              f"{row['v2llm']['F1']:.3f}｜v1 正例 {row['v1']['pos']}／F1 {row['v1']['F1']:.3f}")

    json.dump({"n_human": len(g), "label_agreement": out1,
               "human_set_metrics": res2, "mcnemar_human": pairs,
               "caveat": ("人工集为分数分层样本（非随机）→ 绝对指标不可外推总体，"
                          "仅用于方法间配对比较与口径差异分析")},
              open(os.path.join(HERE, "v2", "exp_human_caliber.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    json.dump(out3, open(os.path.join(HERE, "v2", "exp_label_sensitivity.json"), "w",
                         encoding="utf-8"), ensure_ascii=False, indent=2)
    print("  [写出] v2/exp_human_caliber.json、v2/exp_label_sensitivity.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
