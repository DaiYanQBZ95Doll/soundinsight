# -*- coding: utf-8 -*-
"""CV-OOF 高功效比较：在全部 12,621 条（正例 1,193）上比较 B2 与本文方法。

动机：留出集只有 120 正例，B2 vs M 的 McNemar p=0.129（不显著，功效不足）。
用 5 折 CV 的袋外预测后，配对比较样本量提升 10 倍。

产物：v2/exp_cv_compare.json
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


def wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    r = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (max(0.0, (c - r) / d), min(1.0, (c + r) / d))


def boot_ci(y, p, n=1000, seed=42):
    rng = random.Random(seed)
    N = len(y)
    vals = []
    for _ in range(n):
        idx = [rng.randrange(N) for _ in range(N)]
        yy = [y[i] for i in idx]
        pp = [p[i] for i in idx]
        tp = sum(1 for a, b in zip(yy, pp) if a == 1 and b >= 0.5)
        fp = sum(1 for a, b in zip(yy, pp) if a == 0 and b >= 0.5)
        fn = sum(1 for a, b in zip(yy, pp) if a == 1 and b < 0.5)
        P = tp / (tp + fp) if tp + fp else 0.0
        R = tp / (tp + fn) if tp + fn else 0.0
        vals.append(2 * P * R / (P + R) if P + R else 0.0)
    vals.sort()
    return vals[25], vals[975]


def main() -> int:
    labels = {}
    with open(os.path.join(HERE, "labeled_llm.csv"), encoding="utf-8", errors="replace") as fh:
        for i, r in enumerate(csv.DictReader(fh)):
            labels[i] = 1 if str(r.get("sound_negative_llm")) == "1" else 0
    A = json.load(open(os.path.join(HERE, "v2", "cv_b2_oof.json"), encoding="utf-8"))
    B = json.load(open(os.path.join(HERE, "v2", "cv_m_oof.json"), encoding="utf-8"))
    keys = sorted(set(A) & set(B), key=lambda k: int(k))
    y = [labels[int(k)] for k in keys]
    print(f"  共同可比条目 {len(keys):,}｜正例 {sum(y):,}"
          f"（B2 覆盖 {len(A):,}、M 覆盖 {len(B):,}）")

    out = {"n": len(keys), "pos": int(sum(y)), "methods": {}}
    preds = {}
    for name, src in (("B2", A), ("M", B)):
        p = [src[k] for k in keys]
        preds[name] = [1 if q >= 0.5 else 0 for q in p]
        tp = sum(1 for a, b in zip(y, p) if a == 1 and b >= 0.5)
        fp = sum(1 for a, b in zip(y, p) if a == 0 and b >= 0.5)
        fn = sum(1 for a, b in zip(y, p) if a == 1 and b < 0.5)
        P = tp / (tp + fp) if tp + fp else 0.0
        R = tp / (tp + fn) if tp + fn else 0.0
        F1 = 2 * P * R / (P + R) if P + R else 0.0
        f1lo, f1hi = boot_ci(y, p)
        plo, phi = wilson(tp, tp + fp)
        rlo, rhi = wilson(tp, tp + fn)
        out["methods"][name] = {"P": round(P, 4), "R": round(R, 4), "F1": round(F1, 4),
                                "P_ci": [round(plo, 4), round(phi, 4)],
                                "R_ci": [round(rlo, 4), round(rhi, 4)],
                                "F1_ci": [round(f1lo, 4), round(f1hi, 4)],
                                "tp": tp, "fp": fp, "fn": fn}
        print(f"  [{name}] P {P*100:.1f}%（{plo*100:.0f}–{phi*100:.0f}）｜"
              f"R {R*100:.1f}%（{rlo*100:.0f}–{rhi*100:.0f}）｜"
              f"**F1 {F1*100:.1f}%（{f1lo*100:.0f}–{f1hi*100:.0f}）**｜TP{tp}/FP{fp}/FN{fn}")

    a_, b_ = preds["B2"], preds["M"]
    onlyA = sum(1 for x, z, t in zip(a_, b_, y) if (x == t) and (z != t))
    onlyB = sum(1 for x, z, t in zip(a_, b_, y) if (z == t) and (x != t))
    chi = (abs(onlyA - onlyB) - 1) ** 2 / (onlyA + onlyB) if onlyA + onlyB else 0.0
    p = math.erfc(math.sqrt(chi / 2)) if onlyA + onlyB else 1.0
    out["mcnemar_B2_vs_M"] = {"onlyA": onlyA, "onlyB": onlyB, "chi2": round(chi, 3),
                              "p": round(p, 6)}
    print(f"\n  [McNemar·CV 全量] B2 vs M：只 B2 对 {onlyA}｜只 M 对 {onlyB}"
          f"｜χ²={chi:.1f}｜**p={p:.2e}**")
    print(f"  → {'差异显著' if p < 0.05 else '未观察到显著差异'}"
          f"（对比：留出集上 p=0.129）")
    json.dump(out, open(os.path.join(HERE, "v2", "exp_cv_compare.json"), "w",
                        encoding="utf-8"), ensure_ascii=False, indent=2)
    print("  [写出] v2/exp_cv_compare.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
