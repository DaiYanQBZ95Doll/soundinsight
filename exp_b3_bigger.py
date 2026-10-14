# -*- coding: utf-8 -*-
"""B3 基线：**更大预训练模型**（RoBERTa-base）在冻结划分上微调。

说明（如实标注）：本地离线环境**没有** bert-base-uncased，故以 **roberta-base**（≈125M 参数，
约为 DistilBERT 66M 的两倍）作为"更大预训练模型"对照；论文中须写明该替代。

用法：python exp_b3_bigger.py --epochs 3
产物：v2/model_thesis_roberta/、v2/exp_b3roberta_{val,test}.json、v2/exp_b3roberta_config.json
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
from transformers import (RobertaForSequenceClassification,  # noqa: E402
                          RobertaTokenizer)


class DS(Dataset):
    def __init__(self, texts, labels, tok, max_len):
        self.enc = tok(texts, padding=True, truncation=True, max_length=max_len,
                       return_tensors="pt")
        self.y = torch.tensor(labels, dtype=torch.long)

    def __len__(self):
        return len(self.y)

    def __getitem__(self, i):
        return {k: v[i] for k, v in self.enc.items()}, self.y[i]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--lr", type=float, default=2e-5)
    ap.add_argument("--batch", type=int, default=16)
    ap.add_argument("--max_len", type=int, default=192)
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()
    random.seed(a.seed)
    np.random.seed(a.seed)
    torch.manual_seed(a.seed)

    sp = json.load(open(os.path.join(HERE, "v2", "thesis_split.json"), encoding="utf-8"))
    texts, labels = {}, {}
    with open(os.path.join(HERE, "labeled_llm.csv"), encoding="utf-8", errors="replace") as fh:
        for i, r in enumerate(csv.DictReader(fh)):
            texts[i] = r["text"]
            labels[i] = 1 if str(r.get("sound_negative_llm")) == "1" else 0
    tr, va, te = (sp["row_index"][k] for k in ("train", "val", "test"))
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    base = os.path.join(HERE, "roberta-base")
    tok = RobertaTokenizer.from_pretrained(base)
    model = RobertaForSequenceClassification.from_pretrained(base, num_labels=2).to(dev)
    print(f"  B3 底座 {os.path.relpath(base, HERE)}｜train {len(tr)}｜设备 {dev}", flush=True)

    dl = DataLoader(DS([texts[i] for i in tr], [labels[i] for i in tr], tok, a.max_len),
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

    model.save_pretrained(os.path.join(HERE, "v2", "model_thesis_roberta"))
    tok.save_pretrained(os.path.join(HERE, "v2", "model_thesis_roberta"))

    def predict(items):
        model.eval()
        ps = []
        with torch.no_grad():
            for b in range(0, len(items), 32):
                e = tok([texts[i] for i in items[b:b + 32]], padding=True, truncation=True,
                        max_length=a.max_len, return_tensors="pt")
                e = {k: v.to(dev) for k, v in e.items()}
                ps += torch.softmax(model(**e).logits, -1)[:, 1].cpu().tolist()
        return ps

    pv, pt = predict(va), predict(te)
    json.dump({str(i): float(p) for i, p in zip(va, pv)},
              open(os.path.join(HERE, "v2", "exp_b3roberta_val.json"), "w", encoding="utf-8"))
    json.dump({str(i): float(p) for i, p in zip(te, pt)},
              open(os.path.join(HERE, "v2", "exp_b3roberta_test.json"), "w", encoding="utf-8"))
    json.dump({"model": "roberta-base（本地离线可得；非 bert-base，如实标注替代）",
               "epochs": a.epochs, "lr": a.lr, "batch": a.batch, "max_len": a.max_len,
               "seed": a.seed, "n_train": len(tr), "seconds": round(time.time() - t0, 1)},
              open(os.path.join(HERE, "v2", "exp_b3roberta_config.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print(f"  [写出] v2/exp_b3roberta_{{val,test}}.json｜{time.time()-t0:.0f}s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
