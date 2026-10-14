# -*- coding: utf-8 -*-
"""B4 基线：**LLM 零样本 / 少样本** 在冻结划分上评测（与 P1 标注同 prompt，保证可比）。

设计要点：
  · prompt 与 P1 语料标注**完全一致**（`p1_label_corpus.py` 的 SYS），仅取 `sound_complaint` 字段；
  · 两种设置：零样本 / 5 示例（示例取自 train 划分，种子固定，正负混合）；
  · 批量 30 条/次、4 路并发（与竞赛期 llm_baseline 的设置一致）；
  · **如实记录**：模型实际返回名、token 消耗、解析失败率；
  · 评测口径：本文任务的 v2-LLM 标签（注意：与 P1 标签同源，存在**循环性**，须在论文中声明）。

用法：python exp_b4_llm.py --split test --mode zeroshot|fewshot5|both
产物：v2/exp_b4llm_{zeroshot,fewshot5}_{split}.json、v2/exp_b4llm_stats.json
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import csv
import json
import os
import random
import re
import sys
import threading
import time
import urllib.request

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
API = "https://api.deepseek.com/chat/completions"
MODEL = "deepseek-chat"
BATCH = 30
WORKERS = 4

TYPES = ["连接/配对", "续航/充电", "做工/耐用", "佩戴/舒适", "麦克风/通话", "功能/操作",
         "物流/包装", "价格/性价比", "客服/售后", "描述不符/假货", "音质(听感)",
         "非负面/无抱怨", "其他"]
VAGUE = ["NONE", "sound_vague", "anc_only", "functional_not_sound", "weak_praise",
         "not_headphone", "insufficient"]
SYS = ("You are a strict annotator for a headphone-seller analytics tool. Read the review and "
       "answer JSON only: {\"sound_complaint\": 0|1, \"types\": [\"...\"], \"vague_reason\": \"...\"}. "
       "sound_complaint=1 only if the review complains about SOUND/listening experience "
       "(bass/clarity/noise/volume/treble/distortion, or ANC/leakage affecting listening); "
       "otherwise 0. types: 0+ items from " + json.dumps(TYPES, ensure_ascii=False) +
       " (use 非负面/无抱怨 for neutral or positive reviews; 音质(听感) when sound is the complaint). "
       "vague_reason: exactly one of " + json.dumps(VAGUE, ensure_ascii=False) +
       " — use anc_only when the only sound-related content is noise-cancelling, sound_vague when "
       "sound is mentioned without a concrete symptom, functional_not_sound for non-sound faults, "
       "weak_praise for mild praise, not_headphone when the product is not a headphone/earbud, "
       "insufficient when there is too little information, NONE otherwise.")
_stat = {"ok": 0, "fail": 0, "ptok": 0, "ctok": 0, "models": set()}
_lock = threading.Lock()


def call(items, key, shots=None, retries=2):
    """items: [(idx, text)]；返回 {idx: 0/1}。"""
    lines = []
    if shots:
        lines.append("Examples (review -> sound_complaint):")
        for t, y in shots:
            lines.append(f"- {t[:400]} -> {y}")
        lines.append("")
    lines.append("Reviews (respond as a JSON array of objects "
                 "{\"i\": <index>, \"sound_complaint\": 0|1}, nothing else):")
    for k, (i, t) in enumerate(items):
        lines.append(f"[{k}] {t[:1200]}")
    body = {"model": MODEL, "temperature": 0, "max_tokens": 4000,
            "messages": [{"role": "system", "content": SYS},
                         {"role": "user", "content": "\n".join(lines)}]}
    data = json.dumps(body).encode()
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(API, data=data, headers={
                "Content-Type": "application/json", "Authorization": f"Bearer {key}"})
            with urllib.request.urlopen(req, timeout=180) as r:
                d = json.loads(r.read().decode())
            with _lock:
                _stat["ok"] += 1
                _stat["ptok"] += int(d.get("usage", {}).get("prompt_tokens") or 0)
                _stat["ctok"] += int(d.get("usage", {}).get("completion_tokens") or 0)
                if d.get("model"):
                    _stat["models"].add(str(d["model"]))
            txt = d["choices"][0]["message"]["content"]
            m = re.search(r"\[.*\]", txt, re.S)
            arr = json.loads(m.group(0)) if m else []
            out = {}
            for obj in arr:
                try:
                    k = int(obj.get("i"))
                    out[items[k][0]] = int(obj.get("sound_complaint") or 0)
                except (TypeError, ValueError, IndexError):
                    continue
            if out:
                return out
        except Exception:  # noqa: BLE001
            time.sleep(2 * (attempt + 1))
    with _lock:
        _stat["fail"] += 1
    return {}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="test", choices=["val", "test"])
    ap.add_argument("--mode", default="both", choices=["zeroshot", "fewshot5", "both"])
    a = ap.parse_args()
    key = os.environ.get("DEEPSEEK_API_KEY", "")
    if not key:
        print("  [受限] 无 DEEPSEEK_API_KEY → B4 不运行（如实记录）")
        return 1
    sp = json.load(open(os.path.join(HERE, "v2", "thesis_split.json"), encoding="utf-8"))
    texts = {}
    with open(os.path.join(HERE, "labeled_llm.csv"), encoding="utf-8", errors="replace") as fh:
        for i, r in enumerate(csv.DictReader(fh)):
            texts[i] = r["text"]
    labels = {}
    with open(os.path.join(HERE, "labeled_llm.csv"), encoding="utf-8", errors="replace") as fh:
        for i, r in enumerate(csv.DictReader(fh)):
            labels[i] = 1 if str(r.get("sound_negative_llm")) == "1" else 0
    items = [(i, texts[i]) for i in sp["row_index"][a.split]]
    print(f"  B4 评测 {a.split}：{len(items)} 条｜批量 {BATCH}｜并发 {WORKERS}", flush=True)

    rng = random.Random(42)
    pos = [i for i in sp["row_index"]["train"] if labels[i] == 1]
    neg = [i for i in sp["row_index"]["train"] if labels[i] == 0]
    rng.shuffle(pos)
    rng.shuffle(neg)
    shots = [(texts[pos[k]], 1) for k in range(3)] + [(texts[neg[k]], 0) for k in range(2)]

    modes = ["zeroshot", "fewshot5"] if a.mode == "both" else [a.mode]
    for mode in modes:
        t0 = time.time()
        batches = [items[b:b + BATCH] for b in range(0, len(items), BATCH)]
        pred = {}
        with cf.ThreadPoolExecutor(max_workers=WORKERS) as ex:
            futs = {ex.submit(call, b, key, shots if mode == "fewshot5" else None): n
                    for n, b in enumerate(batches)}
            for fut in cf.as_completed(futs):
                pred.update(fut.result())
        miss = [i for i, _t in items if i not in pred]
        print(f"  [{mode}] 取得预测 {len(pred)}/{len(items)}｜未解析 {len(miss)}"
              f"｜{time.time()-t0:.0f}s", flush=True)
        json.dump({str(i): float(pred.get(i, 0)) for i, _t in items},
                  open(os.path.join(HERE, "v2", f"exp_b4llm_{mode}_{a.split}.json"), "w",
                       encoding="utf-8"))
    json.dump({"model_requested": MODEL, "model_returned": sorted(_stat["models"]),
               "calls_ok": _stat["ok"], "calls_failed": _stat["fail"],
               "prompt_tokens": _stat["ptok"], "completion_tokens": _stat["ctok"],
               "batch": BATCH, "workers": WORKERS, "split": a.split,
               "prompt_source": "p1_label_corpus.py 的 SYS（与 P1 语料标注完全一致）",
               "note": "与 P1 标注同源 → 评测存在循环性，论文中须声明"},
              open(os.path.join(HERE, "v2", "exp_b4llm_stats.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print("  [写出] v2/exp_b4llm_*.json、exp_b4llm_stats.json", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
