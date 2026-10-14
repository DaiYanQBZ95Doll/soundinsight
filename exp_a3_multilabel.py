# -*- coding: utf-8 -*-
"""A3 消融：**五类多标签归因**（低音／清晰度／杂音／音量／高音）。

设计（与产品流水线一致）：
  · 训练样本＝冻结划分中 `sound_negative_llm == 1` 的条目（二分类判定为"是"之后才做归因）；
  · 模型＝DistilBERT + 5 个 sigmoid 头（multi_label_classification）；
  · 阈值＝**逐类**在 val 上按 F1 最优选取（类别极不平衡：clarity 569 vs treble 124）；
  · 指标：逐类 P/R/F1、macro-F1、micro-F1，并给出"未指明类别"的覆盖情况。

用法：python exp_a3_multilabel.py --epochs 5
产物：v2/model_thesis_multilabel/、v2/exp_a3_multilabel.json
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import random
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))

import numpy as np  # noqa: E402
import torch  # noqa: E402
from torch.utils.data import DataLoader, Dataset  # noqa: E402
from transformers import (DistilBertForSequenceClassification,  # noqa: E402
                          DistilBertTokenizer)

CLS = ["bass", "clarity", "noise", "volume", "treble"]
ZH = {"bass": "低音", "clarity": "清晰度", "noise": "杂音", "volume": "音量", "treble": "高音"}


class DS(Dataset):
    def __init__(self, texts, ys, tok, max_len):
        self.enc = tok(texts, padding=True, truncation=True, max_length=max_len,
                       return_tensors="pt")
        self.y = torch.tensor(ys, dtype=torch.float)

    def __len__(self):
        return len(self.y)

    def __getitem__(self, i):
        return {k: v[i] for k, v in self.enc.items()}, self.y[i]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs", type=int, default=5)
    ap.add_argument("--lr", type=float, default=2e-5)
    ap.add_argument("--batch", type=int, default=16)
    ap.add_argument("--max_len", type=int, default=256)
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()
    random.seed(a.seed)
    np.random.seed(a.seed)
    torch.manual_seed(a.seed)

    sp = json.load(open(os.path.join(HERE, "v2", "thesis_split.json"), encoding="utf-8"))
    texts, pos, ys = {}, set(), {}
    with open(os.path.join(HERE, "labeled_llm.csv"), encoding="utf-8", errors="replace") as fh:
        for i, r in enumerate(csv.DictReader(fh)):
            texts[i] = r["text"]
            if str(r.get("sound_negative_llm")) == "1":
                pos.add(i)
                ys[i] = [1.0 if str(r.get("issue_%s_llm" % c)) == "1" else 0.0 for c in CLS]
    tr = [i for i in sp["row_index"]["train"] if i in pos]
    va = [i for i in sp["row_index"]["val"] if i in pos]
    te = [i for i in sp["row_index"]["test"] if i in pos]
    print(f"  多标签样本：train {len(tr)}｜val {len(va)}｜test {len(te)}", flush=True)
    if min(len(tr), len(va), len(te)) == 0:
        print("  [FAIL] 样本不足")
        return 1

    dev = "cuda" if torch.cuda.is_available() else "cpu"
    base = os.path.join(HERE, "distilbert-base-uncased")
    tok = DistilBertTokenizer.from_pretrained(base)
    model = DistilBertForSequenceClassification.from_pretrained(
        base, num_labels=len(CLS), problem_type="multi_label_classification").to(dev)
    dl = DataLoader(DS([texts[i] for i in tr], [ys[i] for i in tr], tok, a.max_len),
                    batch_size=a.batch, shuffle=True)
    opt = torch.optim.AdamW(model.parameters(), lr=a.lr)
    t0 = time.time()
    for ep in range(a.epochs):
        model.train()
        tot = 0.0
        for xb, yb in dl:
            xb = {k: v.to(dev) for k, v in xb.items()}
            out = model(**xb, labels=yb.to(dev))
            out.loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            opt.zero_grad()
            tot += float(out.loss)
        print(f"    epoch {ep+1}/{a.epochs}｜loss {tot/max(1,len(dl)):.4f}｜{time.time()-t0:.0f}s",
              flush=True)
    model.save_pretrained(os.path.join(HERE, "v2", "model_thesis_multilabel"))
    tok.save_pretrained(os.path.join(HERE, "v2", "model_thesis_multilabel"))

    def probs(items):
        model.eval()
        out = []
        with torch.no_grad():
            for b in range(0, len(items), 32):
                e = tok([texts[i] for i in items[b:b + 32]], padding=True, truncation=True,
                        max_length=a.max_len, return_tensors="pt")
                e = {k: v.to(dev) for k, v in e.items()}
                out += torch.sigmoid(model(**e).logits).cpu().tolist()
        return out

    pv, pt = probs(va), probs(te)
    yv = [ys[i] for i in va]
    yt = [ys[i] for i in te]

    def prf(y, p, thr):
        tp = sum(1 for a_, b_ in zip(y, p) if a_ == 1 and b_ >= thr)
        fp = sum(1 for a_, b_ in zip(y, p) if a_ == 0 and b_ >= thr)
        fn = sum(1 for a_, b_ in zip(y, p) if a_ == 1 and b_ < thr)
        P = tp / (tp + fp) if tp + fp else 0.0
        R = tp / (tp + fn) if tp + fn else 0.0
        return P, R, (2 * P * R / (P + R) if P + R else 0.0), tp, fp, fn

    res = {"n": {"train": len(tr), "val": len(va), "test": len(te)}, "classes": {}}
    thrs = {}
    for k, c in enumerate(CLS):
        best, bt = -1.0, 0.5
        for thr in np.arange(0.1, 0.91, 0.05):
            f1 = prf([y[k] for y in yv], [p[k] for p in pv], float(thr))[2]
            if f1 > best:
                best, bt = f1, float(thr)
        thrs[c] = round(bt, 2)
        P, R, F1, tp, fp, fn = prf([y[k] for y in yt], [p[k] for p in pt], bt)
        P5, R5, F15, _tp, _fp, _fn = prf([y[k] for y in yt], [p[k] for p in pt], 0.5)
        res["classes"][c] = {"zh": ZH[c], "thr": round(bt, 2), "P": round(P, 4),
                             "R": round(R, 4), "F1": round(F1, 4), "tp": tp, "fp": fp, "fn": fn,
                             "P@0.5": round(P5, 4), "R@0.5": round(R5, 4),
                             "F1@0.5": round(F15, 4),
                             "pos_test": int(sum(y[k] for y in yt))}
        print(f"  [{ZH[c]}] 阈值 {bt:.2f}｜P {P*100:.1f}／R {R*100:.1f}／F1 {F1*100:.1f}"
              f"（@0.5 F1 {F15*100:.1f}）｜测试正例 {res['classes'][c]['pos_test']}", flush=True)
    macro = sum(v["F1"] for v in res["classes"].values()) / len(CLS)
    tot_tp = sum(v["tp"] for v in res["classes"].values())
    tot_fp = sum(v["fp"] for v in res["classes"].values())
    tot_fn = sum(v["fn"] for v in res["classes"].values())
    micro = 2 * tot_tp / (2 * tot_tp + tot_fp + tot_fn) if (2 * tot_tp + tot_fp + tot_fn) else 0.0
    res["macro_f1"] = round(macro, 4)
    res["micro_f1"] = round(micro, 4)
    res["thresholds"] = thrs
    print(f"  ⇒ macro-F1 {macro*100:.1f}｜micro-F1 {micro*100:.1f}", flush=True)
    json.dump(res, open(os.path.join(HERE, "v2", "exp_a3_multilabel.json"), "w",
                        encoding="utf-8"), ensure_ascii=False, indent=2)
    print("  [写出] v2/exp_a3_multilabel.json", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
