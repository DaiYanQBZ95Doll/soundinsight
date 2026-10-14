# -*- coding: utf-8 -*-
"""跨品类迁移的**人工口径**评测：在 132 条音箱人工判定上比较三个迁移方案。

数据：v2/human_gold.json 中 domain=音箱 且判定为 0/1 的条目（xcat_accept 92 + xcat_mini 40）。
说明：这些条目**不在**冻结划分内（建划分时已排除），故对论文模型是干净留出集。
产物：v2/exp_transfer_human.json
"""
from __future__ import annotations

import csv
import json
import math
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))

import torch  # noqa: E402
from transformers import (DistilBertForSequenceClassification,  # noqa: E402
                          DistilBertTokenizer)

MODELS = [("零样本迁移", "v2/model_transfer_hp"),
          ("从零训练K300", "v2/model_transfer_scratch300"),
          ("少样本微调K300", "v2/model_transfer_few300")]


def wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    r = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (max(0.0, (c - r) / d), min(1.0, (c + r) / d))


def main() -> int:
    gold = json.load(open(os.path.join(HERE, "v2", "human_gold.json"), encoding="utf-8"))
    items = [(r["row_index"], int(r["verdict"])) for r in gold
             if r["domain"] == "音箱" and r["verdict"] in ("0", "1")]
    texts = []
    with open(os.path.join(HERE, "labeled_llm.csv"), encoding="utf-8", errors="replace") as fh:
        for r in csv.DictReader(fh):
            texts.append(r["text"])
    y = [v for _i, v in items]
    print(f"  音箱人工集 n={len(items)}｜正例 {sum(y)}")
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    out, preds = {}, {}
    for name, d in MODELS:
        pth = os.path.join(HERE, d)
        if not os.path.isdir(pth):
            print(f"  [{name}] 模型缺失，跳过")
            continue
        tok = DistilBertTokenizer.from_pretrained(pth)
        model = DistilBertForSequenceClassification.from_pretrained(pth).to(dev).eval()
        pr = []
        with torch.no_grad():
            for b in range(0, len(items), 64):
                batch = items[b:b + 64]
                e = tok([texts[i] for i, _v in batch], padding=True, truncation=True,
                        max_length=256, return_tensors="pt")
                e = {k: v.to(dev) for k, v in e.items()}
                pr += torch.softmax(model(**e).logits, -1)[:, 1].cpu().tolist()
        preds[name] = [1 if q >= 0.5 else 0 for q in pr]
        tp = sum(1 for a, b in zip(y, preds[name]) if a == 1 and b == 1)
        fp = sum(1 for a, b in zip(y, preds[name]) if a == 0 and b == 1)
        fn = sum(1 for a, b in zip(y, preds[name]) if a == 1 and b == 0)
        P = tp / (tp + fp) if tp + fp else 0.0
        R = tp / (tp + fn) if tp + fn else 0.0
        F1 = 2 * P * R / (P + R) if P + R else 0.0
        acc = (tp + sum(1 for a, b in zip(y, preds[name]) if a == 0 and b == 0)) / len(y)
        plo, phi = wilson(tp, tp + fp)
        out[name] = {"acc": round(acc, 4), "P": round(P, 4), "R": round(R, 4), "F1": round(F1, 4),
                     "P_ci": [round(plo, 4), round(phi, 4)], "tp": tp, "fp": fp, "fn": fn}
        print(f"  [{name:14s}] acc {acc*100:5.1f}%｜P {P*100:5.1f}%（{plo*100:.0f}–{phi*100:.0f}）"
              f"｜R {R*100:5.1f}%｜F1 {F1*100:5.1f}%｜TP{tp}/FP{fp}/FN{fn}")
    names = list(preds)
    mc = {}
    for a in range(len(names)):
        for b in range(a + 1, len(names)):
            A, B = preds[names[a]], preds[names[b]]
            oa = sum(1 for x, z, t in zip(A, B, y) if x == t and z != t)
            ob = sum(1 for x, z, t in zip(A, B, y) if z == t and x != t)
            chi = (abs(oa - ob) - 1) ** 2 / (oa + ob) if oa + ob else 0.0
            pv = math.erfc(math.sqrt(chi / 2)) if oa + ob else 1.0
            mc[f"{names[a]}_vs_{names[b]}"] = {"onlyA": oa, "onlyB": ob, "p": round(pv, 5)}
            print(f"  [McNemar·人工] {names[a]} vs {names[b]}：只A对 {oa}｜只B对 {ob}｜p {pv:.4f}")
    json.dump({"n": len(items), "pos": int(sum(y)), "methods": out, "mcnemar": mc,
               "note": "音箱人工判定 132 条（xcat_accept 92 + xcat_mini 40）；不在冻结划分内"},
              open(os.path.join(HERE, "v2", "exp_transfer_human.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print("  [写出] v2/exp_transfer_human.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
