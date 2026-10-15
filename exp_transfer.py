# -*- coding: utf-8 -*-
"""跨品类迁移实验（耳机 → 音箱家族）：为论文补齐竞赛期缺失的 from-scratch 对照。

阶段（用 --phase 选择）：
  prep      用本地品类模型给冻结划分的每条评论打品类标签（CPU，避开 CV 占用的 GPU）
  splits    按品类切出 HP（耳机家族）/ SP（音箱家族）子集，打印规模
  zeroshot  用耳机域训练的 M 直接评估音箱测试子集（零样本迁移）
  fewshot   耳机训练集 + K 条音箱样本微调 → 评估音箱测试子集
  scratch   仅用 K 条音箱样本从零训练 → 评估音箱测试子集（**对照**）

产物：v2/transfer_categories.json、v2/transfer_splits.json、v2/exp_transfer_*.json
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
CATS = ["headphone", "earbud", "headset", "speaker", "soundbar", "other_audio",
        "cable", "non_audio", "unclear"]
HP = {"headphone", "earbud", "headset"}
SP = {"speaker", "soundbar", "other_audio"}


def load():
    sp = json.load(open(os.path.join(HERE, "v2", "thesis_split.json"), encoding="utf-8"))
    texts, labels = {}, {}
    with open(os.path.join(HERE, "labeled_llm.csv"), encoding="utf-8", errors="replace") as fh:
        for i, r in enumerate(csv.DictReader(fh)):
            texts[i] = r["text"]
            labels[i] = 1 if str(r.get("sound_negative_llm")) == "1" else 0
    return sp, texts, labels


def phase_prep() -> int:
    import torch
    from transformers import (DistilBertForSequenceClassification, DistilBertTokenizer)
    os.environ.setdefault("CUDA_VISIBLE_DEVICES", "")
    sp, texts, _ = load()
    idx = [i for k in ("train", "val", "test") for i in sp["row_index"][k]]
    dev = "cpu"
    tok = DistilBertTokenizer.from_pretrained(os.path.join(HERE, "v2", "model_scope"))
    model = DistilBertForSequenceClassification.from_pretrained(
        os.path.join(HERE, "v2", "model_scope")).to(dev).eval()
    out, t0 = {}, time.time()
    with torch.no_grad():
        for b in range(0, len(idx), 128):
            batch = idx[b:b + 128]
            e = tok([texts[i] for i in batch], padding=True, truncation=True, max_length=192,
                    return_tensors="pt")
            e = {k: v.to(dev) for k, v in e.items()}
            for i, k in zip(batch, model(**e).logits.argmax(-1).cpu().tolist()):
                out[str(i)] = CATS[k]
            if b % 2560 == 0:
                print(f"    {b}/{len(idx)}｜{time.time()-t0:.0f}s")
    json.dump(out, open(os.path.join(HERE, "v2", "transfer_categories.json"), "w",
                        encoding="utf-8"))
    print(f"  [写出] v2/transfer_categories.json（{len(out)} 条，设备 {dev}）")
    return 0


def phase_splits() -> int:
    sp, _texts, labels = load()
    cat = json.load(open(os.path.join(HERE, "v2", "transfer_categories.json"),
                         encoding="utf-8"))
    out = {}
    for part in ("train", "val", "test"):
        rows = sp["row_index"][part]
        hp = [i for i in rows if cat.get(str(i)) in HP]
        spp = [i for i in rows if cat.get(str(i)) in SP]
        out[part] = {"hp": hp, "sp": spp}
        print(f"  {part:5s} 耳机家族 {len(hp):5d}（正 {sum(labels[i] for i in hp):4d}）｜"
              f"音箱家族 {len(spp):4d}（正 {sum(labels[i] for i in spp):3d}）")
    json.dump(out, open(os.path.join(HERE, "v2", "transfer_splits.json"), "w",
                        encoding="utf-8"))
    print("  [写出] v2/transfer_splits.json")
    return 0


def _predict(model_dir, items, texts, tag, out_name):
    import torch
    from transformers import (DistilBertForSequenceClassification, DistilBertTokenizer)
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    tok = DistilBertTokenizer.from_pretrained(os.path.join(HERE, model_dir))
    model = DistilBertForSequenceClassification.from_pretrained(
        os.path.join(HERE, model_dir)).to(dev).eval()
    ps = []
    with torch.no_grad():
        for b in range(0, len(items), 64):
            e = tok([texts[i] for i in items[b:b + 64]], padding=True, truncation=True,
                    max_length=256, return_tensors="pt")
            e = {k: v.to(dev) for k, v in e.items()}
            ps += torch.softmax(model(**e).logits, -1)[:, 1].cpu().tolist()
    json.dump({str(i): float(p) for i, p in zip(items, ps)},
              open(os.path.join(HERE, "v2", out_name), "w", encoding="utf-8"))
    print(f"  [{tag}] 预测 {len(items)} 条 → v2/{out_name}")
    return ps


def phase_zeroshot() -> int:
    sp, texts, labels = load()
    ts = json.load(open(os.path.join(HERE, "v2", "transfer_splits.json"), encoding="utf-8"))
    items = ts["test"]["sp"]
    _predict("model_thesis_hard", items, texts, "零样本迁移（耳机训练→音箱）",
             "exp_transfer_zeroshot_sp_test.json")
    print(f"    音箱测试子集正例 {sum(labels[i] for i in items)}/{len(items)}")
    return 0


def phase_train(kind: str, k: int, epochs: int) -> int:
    import numpy as np
    import torch
    from torch.utils.data import DataLoader
    from transformers import (DistilBertForSequenceClassification, DistilBertTokenizer)
    sp, texts, labels = load()
    ts = json.load(open(os.path.join(HERE, "v2", "transfer_splits.json"), encoding="utf-8"))
    rng = np.random.RandomState(42)
    sp_train = list(ts["train"]["sp"])
    rng.shuffle(sp_train)
    few = sp_train[:k]
    if kind == "hp":                       # 仅耳机家族训练（迁移实验的源域模型）
        tr = list(ts["train"]["hp"])
        base = os.path.join(HERE, "distilbert-base-uncased")
        outdir = os.path.join(HERE, "v2", "model_transfer_hp")
    elif kind == "fewshot":
        tr = list(ts["train"]["hp"]) + few
        base = os.path.join(HERE, "v2", "model_transfer_hp")        # 从**仅耳机**源域模型继续
        outdir = os.path.join(HERE, "v2", f"model_transfer_few{k}")
    else:
        tr = few
        base = os.path.join(HERE, "distilbert-base-uncased")       # 从零
        outdir = os.path.join(HERE, "v2", f"model_transfer_scratch{k}")
    ytr = [labels[i] for i in tr]
    print(f"  [{kind} K={k}] 训练 {len(tr)} 条（正 {sum(ytr)}）｜底座 "
          f"{os.path.relpath(base, HERE)}")
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    tok = DistilBertTokenizer.from_pretrained(base)
    model = DistilBertForSequenceClassification.from_pretrained(base, num_labels=2).to(dev)
    enc = tok([texts[i] for i in tr], padding=True, truncation=True, max_length=256,
              return_tensors="pt")
    ds = torch.utils.data.TensorDataset(enc["input_ids"], enc["attention_mask"],
                                        torch.tensor(ytr))
    dl = DataLoader(ds, batch_size=32, shuffle=True)
    opt = torch.optim.AdamW(model.parameters(), lr=2e-5)
    t0 = time.time()
    model.train()
    for ep in range(epochs):
        for ids, am, yb in dl:
            out = model(input_ids=ids.to(dev), attention_mask=am.to(dev), labels=yb.to(dev))
            out.loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            opt.zero_grad()
        print(f"    epoch {ep+1}/{epochs}｜{time.time()-t0:.0f}s")
    model.save_pretrained(outdir)
    tok.save_pretrained(outdir)
    _predict(os.path.relpath(outdir, HERE), ts["test"]["sp"], texts,
             f"{kind} K={k}", f"exp_transfer_{kind}{k}_sp_test.json")
    print(f"  [完成] {os.path.relpath(outdir, HERE)}｜{time.time()-t0:.0f}s")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", required=True,
                    choices=["prep", "splits", "zeroshot", "hp", "fewshot", "scratch"])
    ap.add_argument("--k", type=int, default=300)
    ap.add_argument("--epochs", type=int, default=3)
    a = ap.parse_args()
    if a.phase == "prep":
        return phase_prep()
    if a.phase == "splits":
        return phase_splits()
    if a.phase == "zeroshot":
        return phase_zeroshot()
    return phase_train(a.phase, a.k, a.epochs)


if __name__ == "__main__":
    raise SystemExit(main())
