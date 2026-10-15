# -*- coding: utf-8 -*-
"""A3 对照：五类多标签的**传统基线**（逐类 TF-IDF + 逻辑回归）。

与 exp_a3_multilabel.py 完全同一划分、同一评价方式（逐类在 val 上调阈值），
用于回答："多标签归因上，预训练模型比传统基线好多少？"

产物：v2/exp_a3_baseline.json
"""
from __future__ import annotations

import csv
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))

import numpy as np  # noqa: E402
from sklearn.feature_extraction.text import TfidfVectorizer  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402

CLS = ["bass", "clarity", "noise", "volume", "treble"]
ZH = {"bass": "低音", "clarity": "清晰度", "noise": "杂音", "volume": "音量", "treble": "高音"}


def prf(y, p, thr):
    tp = sum(1 for a, b in zip(y, p) if a == 1 and b >= thr)
    fp = sum(1 for a, b in zip(y, p) if a == 0 and b >= thr)
    fn = sum(1 for a, b in zip(y, p) if a == 1 and b < thr)
    P = tp / (tp + fp) if tp + fp else 0.0
    R = tp / (tp + fn) if tp + fn else 0.0
    return P, R, (2 * P * R / (P + R) if P + R else 0.0), tp, fp, fn


def main() -> int:
    sp = json.load(open(os.path.join(HERE, "v2", "thesis_split.json"), encoding="utf-8"))
    texts, pos, ys = {}, set(), {}
    with open(os.path.join(HERE, "labeled_llm.csv"), encoding="utf-8", errors="replace") as fh:
        for i, r in enumerate(csv.DictReader(fh)):
            texts[i] = r["text"]
            if str(r.get("sound_negative_llm")) == "1":
                pos.add(i)
                ys[i] = [1 if str(r.get("issue_%s_llm" % c)) == "1" else 0 for c in CLS]
    tr = [i for i in sp["row_index"]["train"] if i in pos]
    va = [i for i in sp["row_index"]["val"] if i in pos]
    te = [i for i in sp["row_index"]["test"] if i in pos]
    print(f"  多标签样本：train {len(tr)}｜val {len(va)}｜test {len(te)}")
    vec = TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True,
                          strip_accents="unicode", max_features=200000)
    Xtr = vec.fit_transform([texts[i] for i in tr])
    Xva = vec.transform([texts[i] for i in va])
    Xte = vec.transform([texts[i] for i in te])
    res = {"n": {"train": len(tr), "val": len(va), "test": len(te)}, "classes": {}}
    for k, c in enumerate(CLS):
        ytr = np.array([ys[i][k] for i in tr])
        yva = [ys[i][k] for i in va]
        yte = [ys[i][k] for i in te]
        clf = LogisticRegression(class_weight="balanced", C=4.0, max_iter=2000,
                                 solver="liblinear")
        clf.fit(Xtr, ytr)
        pv = clf.predict_proba(Xva)[:, 1]
        pt = clf.predict_proba(Xte)[:, 1]
        best, bt = -1.0, 0.5
        for thr in np.arange(0.1, 0.91, 0.05):
            f1 = prf(yva, pv, float(thr))[2]
            if f1 > best:
                best, bt = f1, float(thr)
        P, R, F1, tp, fp, fn = prf(yte, pt, bt)
        P5, R5, F15, _a, _b, _c = prf(yte, pt, 0.5)
        res["classes"][c] = {"zh": ZH[c], "thr": round(bt, 2), "P": round(P, 4),
                             "R": round(R, 4), "F1": round(F1, 4),
                             "F1@0.5": round(F15, 4), "tp": tp, "fp": fp, "fn": fn,
                             "pos_test": int(sum(yte))}
        print(f"  [{ZH[c]}] 阈值 {bt:.2f}｜P {P*100:.1f}／R {R*100:.1f}／F1 {F1*100:.1f}"
              f"（@0.5 {F15*100:.1f}）｜测试正例 {sum(yte)}")
    macro = sum(v["F1"] for v in res["classes"].values()) / len(CLS)
    tp = sum(v["tp"] for v in res["classes"].values())
    fp = sum(v["fp"] for v in res["classes"].values())
    fn = sum(v["fn"] for v in res["classes"].values())
    micro = 2 * tp / (2 * tp + fp + fn) if (2 * tp + fp + fn) else 0.0
    res["macro_f1"], res["micro_f1"] = round(macro, 4), round(micro, 4)
    res["model"] = "TF-IDF(1-2gram) + LogisticRegression（逐类）"
    print(f"  ⇒ macro-F1 {macro*100:.1f}｜micro-F1 {micro*100:.1f}")
    json.dump(res, open(os.path.join(HERE, "v2", "exp_a3_baseline.json"), "w",
                        encoding="utf-8"), ensure_ascii=False, indent=2)
    print("  [写出] v2/exp_a3_baseline.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
