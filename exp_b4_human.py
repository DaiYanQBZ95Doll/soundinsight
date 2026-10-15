# -*- coding: utf-8 -*-
"""B4 在**人工金标集**上的评测：把 LLM 纳入人工口径对比（此前只有 B1/B2/M）。

用途：论文"人工口径"表需含 LLM 一行——这是最具政策意义的对比
（"本地小模型 vs 云端大模型，在人工真值下谁更准"）。

口径与注意：
  · 使用与 P1 标注**完全一致**的 prompt（见 03_LLM冻结记录.md），仅取 sound_complaint；
  · **循环性**：评测标签为人工判定（非 LLM 生成），故此处的对比**不受循环性影响** ✓
    （这正是本实验的价值：人工真值下的公平对比）；
  · 批量 30、并发 4、temperature 0。

产物：v2/exp_b4llm_human.json、v2/exp_b4llm_human_stats.json
"""
from __future__ import annotations

import concurrent.futures as cf
import csv
import importlib.util
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

BATCH, WORKERS = 30, 4


def main() -> int:
    key = os.environ.get("DEEPSEEK_API_KEY", "")
    if not key:
        print("  [受限] 无 DEEPSEEK_API_KEY → 跳过（如实记录）")
        return 1
    spec = importlib.util.spec_from_file_location("b4", os.path.join(HERE, "exp_b4_llm.py"))
    b4 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(b4)

    gold = json.load(open(os.path.join(HERE, "v2", "human_gold.json"), encoding="utf-8"))
    items_meta = [(r["row_index"], r["verdict"]) for r in gold if r["verdict"] in ("0", "1")]
    texts = []
    with open(os.path.join(HERE, "labeled_llm.csv"), encoding="utf-8", errors="replace") as fh:
        for r in csv.DictReader(fh):
            texts.append(r["text"])
    items = [(i, texts[i]) for i, _v in items_meta]
    y = [int(v) for _i, v in items_meta]
    print(f"  人工集：n={len(items)}｜正例 {sum(y)}", flush=True)

    batches = [items[b:b + BATCH] for b in range(0, len(items), BATCH)]
    pred = {}
    with cf.ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = [ex.submit(b4.call, b, key, None) for b in batches]
        for f in cf.as_completed(futs):
            pred.update(f.result())
    miss = [i for i, _t in items if i not in pred]
    print(f"  取得预测 {len(pred)}/{len(items)}｜未解析 {len(miss)}", flush=True)

    p = [int(pred.get(i, 0)) for i, _t in items]
    tp = sum(1 for a, b in zip(y, p) if a == 1 and b == 1)
    fp = sum(1 for a, b in zip(y, p) if a == 0 and b == 1)
    fn = sum(1 for a, b in zip(y, p) if a == 1 and b == 0)
    tn = len(y) - tp - fp - fn
    P = tp / (tp + fp) if tp + fp else 0.0
    R = tp / (tp + fn) if tp + fn else 0.0
    F1 = 2 * P * R / (P + R) if P + R else 0.0
    acc = (tp + tn) / len(y)
    print(f"  [B4 LLM 零样本·人工口径] acc {acc*100:.1f}%｜P {P*100:.1f}%｜R {R*100:.1f}%"
          f"｜F1 {F1*100:.1f}%｜TP{tp}/FP{fp}/FN{fn}/TN{tn}", flush=True)

    # 与本地模型在同一批条目上配对
    import math
    import torch
    from transformers import (DistilBertForSequenceClassification, DistilBertTokenizer)
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    out = {"n": len(y), "pos": int(sum(y)),
           "B4_zeroshot": {"acc": round(acc, 4), "P": round(P, 4), "R": round(R, 4),
                           "F1": round(F1, 4), "tp": tp, "fp": fp, "fn": fn, "tn": tn},
           "mcnemar": {}, "tokens": {"prompt": b4._stat["ptok"],
                                     "completion": b4._stat["ctok"]},
           "note": "人工真值 → 本对比不受循环性影响"}
    idx_list = [i for i, _t in items_meta]
    for tag, d in (("M_hard", "model_thesis_hard"), ("M_base", "model_thesis_base")):
        pth = os.path.join(HERE, "v2", d)
        if not os.path.isdir(pth):
            continue
        tok = DistilBertTokenizer.from_pretrained(pth)
        model = DistilBertForSequenceClassification.from_pretrained(pth).to(dev).eval()
        ps = []
        with torch.no_grad():
            for b in range(0, len(idx_list), 64):
                e = tok([texts[i] for i in idx_list[b:b + 64]], padding=True, truncation=True,
                        max_length=256, return_tensors="pt")
                e = {k: v.to(dev) for k, v in e.items()}
                ps += torch.softmax(model(**e).logits, -1)[:, 1].cpu().tolist()
        pm = [1 if q >= 0.5 else 0 for q in ps]
        oa = sum(1 for x, z, t in zip(p, pm, y) if x == t and z != t)   # LLM 对、模型错
        ob = sum(1 for x, z, t in zip(p, pm, y) if z == t and x != t)   # 模型对、LLM 错
        chi = (abs(oa - ob) - 1) ** 2 / (oa + ob) if oa + ob else 0.0
        pv = math.erfc(math.sqrt(chi / 2)) if oa + ob else 1.0
        out["mcnemar"][f"B4_vs_{tag}"] = {"onlyB4": oa, "onlyM": ob, "chi2": round(chi, 3),
                                          "p": round(pv, 5)}
        tpm = sum(1 for a, b in zip(y, pm) if a == 1 and b == 1)
        fpm = sum(1 for a, b in zip(y, pm) if a == 0 and b == 1)
        fnm = sum(1 for a, b in zip(y, pm) if a == 1 and b == 0)
        Pm = tpm / (tpm + fpm) if tpm + fpm else 0.0
        Rm = tpm / (tpm + fnm) if tpm + fnm else 0.0
        out[tag] = {"P": round(Pm, 4), "R": round(Rm, 4),
                    "F1": round(2 * Pm * Rm / (Pm + Rm), 4) if Pm + Rm else 0.0}
        print(f"  [{tag}·同一人工集] P {Pm*100:.1f}%｜R {Rm*100:.1f}%"
              f"｜F1 {(2*Pm*Rm/(Pm+Rm) if Pm+Rm else 0)*100:.1f}%"
              f"｜B4 vs {tag}: 只B4对 {oa}／只{tag}对 {ob}｜p={pv:.4f}", flush=True)
    json.dump(out, open(os.path.join(HERE, "v2", "exp_b4llm_human.json"), "w",
                        encoding="utf-8"), ensure_ascii=False, indent=2)
    print("  [写出] v2/exp_b4llm_human.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
