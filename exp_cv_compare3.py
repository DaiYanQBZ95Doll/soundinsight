# -*- coding: utf-8 -*-
"""三方法 CV-OOF 两两比较：B2 / M-hard / M-base（高功效，n=12,621）。

用途：① 主对比 B2 vs M 的高功效结论（已写入 §16）；② **A2 消融的最终判定**：
      硬负例在留出集上 p=1.0000，此处用全量 CV 复核是否仍无差异。
产物：v2/exp_cv_compare3.json
"""
from __future__ import annotations

import csv
import json
import math
import os
import random
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
FILES = {"B2": "cv_b2_oof.json", "M_hard": "cv_mhard_oof.json", "M_base": "cv_mbase_oof.json"}


def wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    r = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (max(0.0, (c - r) / d), min(1.0, (c + r) / d))


def boot(y, p, n=1000, seed=42):
    rng = random.Random(seed)
    N = len(y)
    v = []
    for _ in range(n):
        idx = [rng.randrange(N) for _ in range(N)]
        tp = sum(1 for i in idx if y[i] == 1 and p[i] >= 0.5)
        fp = sum(1 for i in idx if y[i] == 0 and p[i] >= 0.5)
        fn = sum(1 for i in idx if y[i] == 1 and p[i] < 0.5)
        P = tp / (tp + fp) if tp + fp else 0.0
        R = tp / (tp + fn) if tp + fn else 0.0
        v.append(2 * P * R / (P + R) if P + R else 0.0)
    v.sort()
    return v[25], v[975]


def main() -> int:
    labels = {}
    with open(os.path.join(HERE, "labeled_llm.csv"), encoding="utf-8", errors="replace") as fh:
        for i, r in enumerate(csv.DictReader(fh)):
            labels[i] = 1 if str(r.get("sound_negative_llm")) == "1" else 0
    src, missing = {}, []
    for k, f in FILES.items():
        p = os.path.join(HERE, "v2", f)
        if os.path.isfile(p):
            src[k] = json.load(open(p, encoding="utf-8"))
        else:
            missing.append(f)
    if missing:
        print(f"  [注意] 缺文件：{missing}")
    keys = sorted(set.intersection(*[set(v) for v in src.values()]), key=lambda x: int(x))
    y = [labels[int(k)] for k in keys]
    print(f"  可比条目 {len(keys):,}｜正例 {sum(y):,}｜方法 {list(src)}")
    out = {"n": len(keys), "pos": int(sum(y)), "methods": {}, "mcnemar": {}}
    preds = {}
    for name, d in src.items():
        p = [d[k] for k in keys]
        preds[name] = [1 if q >= 0.5 else 0 for q in p]
        tp = sum(1 for a, b in zip(y, p) if a == 1 and b >= 0.5)
        fp = sum(1 for a, b in zip(y, p) if a == 0 and b >= 0.5)
        fn = sum(1 for a, b in zip(y, p) if a == 1 and b < 0.5)
        P = tp / (tp + fp) if tp + fp else 0.0
        R = tp / (tp + fn) if tp + fn else 0.0
        F1 = 2 * P * R / (P + R) if P + R else 0.0
        plo, phi = wilson(tp, tp + fp)
        rlo, rhi = wilson(tp, tp + fn)
        flo, fhi = boot(y, p)
        out["methods"][name] = {"P": round(P, 4), "R": round(R, 4), "F1": round(F1, 4),
                                "P_ci": [round(plo, 4), round(phi, 4)],
                                "R_ci": [round(rlo, 4), round(rhi, 4)],
                                "F1_ci": [round(flo, 4), round(fhi, 4)],
                                "tp": tp, "fp": fp, "fn": fn}
        print(f"  [{name:7s}] P {P*100:.1f}%（{plo*100:.0f}–{phi*100:.0f}）｜"
              f"R {R*100:.1f}%（{rlo*100:.0f}–{rhi*100:.0f}）｜"
              f"F1 {F1*100:.1f}%（{flo*100:.0f}–{fhi*100:.0f}）｜TP{tp}/FP{fp}/FN{fn}")
    names = list(src)
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            A, B = preds[names[i]], preds[names[j]]
            oa = sum(1 for x, z, t in zip(A, B, y) if x == t and z != t)
            ob = sum(1 for x, z, t in zip(A, B, y) if z == t and x != t)
            chi = (abs(oa - ob) - 1) ** 2 / (oa + ob) if oa + ob else 0.0
            pv = math.erfc(math.sqrt(chi / 2)) if oa + ob else 1.0
            out["mcnemar"][f"{names[i]}_vs_{names[j]}"] = {
                "onlyA": oa, "onlyB": ob, "chi2": round(chi, 3), "p": round(pv, 6)}
            print(f"  [McNemar·CV] {names[i]} vs {names[j]}：只A对 {oa}｜只B对 {ob}｜"
                  f"χ²={chi:.1f}｜p={pv:.3g}")
    json.dump(out, open(os.path.join(HERE, "v2", "exp_cv_compare3.json"), "w",
                        encoding="utf-8"), ensure_ascii=False, indent=2)
    print("  [写出] v2/exp_cv_compare3.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
