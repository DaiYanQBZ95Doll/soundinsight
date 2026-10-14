# -*- coding: utf-8 -*-
"""跨品类迁移评测：在**音箱测试子集**（410 条，正例 32）上比较各迁移方案。

用法：python exp_transfer_eval.py <pred.json> [<pred2.json> ...]
     （预测文件须覆盖 v2/transfer_splits.json 的 test.sp 全部条目）
输出：P/R/F1（Wilson 与 bootstrap 区间）、TP/FP/FN；多文件时两两 McNemar。
产物：v2/exp_transfer_summary.json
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


def boot_f1(y, p, n=1000, seed=42):
    rng = random.Random(seed)
    N = len(y)
    vals = []
    for _ in range(n):
        idx = [rng.randrange(N) for _ in range(N)]
        tp = sum(1 for i in idx if y[i] == 1 and p[i] >= 0.5)
        fp = sum(1 for i in idx if y[i] == 0 and p[i] >= 0.5)
        fn = sum(1 for i in idx if y[i] == 1 and p[i] < 0.5)
        P = tp / (tp + fp) if tp + fp else 0.0
        R = tp / (tp + fn) if tp + fn else 0.0
        vals.append(2 * P * R / (P + R) if P + R else 0.0)
    vals.sort()
    return vals[25], vals[975]


def main() -> int:
    files = sys.argv[1:]
    if not files:
        print("  用法：python exp_transfer_eval.py <pred.json> [...]")
        return 2
    labels = {}
    with open(os.path.join(HERE, "labeled_llm.csv"), encoding="utf-8", errors="replace") as fh:
        for i, r in enumerate(csv.DictReader(fh)):
            labels[i] = 1 if str(r.get("sound_negative_llm")) == "1" else 0
    ts = json.load(open(os.path.join(HERE, "v2", "transfer_splits.json"), encoding="utf-8"))
    items = ts["test"]["sp"]
    y = [labels[i] for i in items]
    out, preds = {}, {}
    print(f"  音箱测试子集 n={len(items)}｜正例 {sum(y)}")
    for f in files:
        p = json.load(open(os.path.join(HERE, f), encoding="utf-8")) if os.path.isfile(f) \
            else json.load(open(f, encoding="utf-8"))
        pr = [float(p.get(str(i), p.get(i, 0.0))) for i in items]
        name = os.path.basename(f).replace("exp_transfer_", "").replace("_sp_test.json", "")
        preds[name] = [1 if q >= 0.5 else 0 for q in pr]
        tp = sum(1 for a, b in zip(y, pr) if a == 1 and b >= 0.5)
        fp = sum(1 for a, b in zip(y, pr) if a == 0 and b >= 0.5)
        fn = sum(1 for a, b in zip(y, pr) if a == 1 and b < 0.5)
        P = tp / (tp + fp) if tp + fp else 0.0
        R = tp / (tp + fn) if tp + fn else 0.0
        F1 = 2 * P * R / (P + R) if P + R else 0.0
        plo, phi = wilson(tp, tp + fp)
        rlo, rhi = wilson(tp, tp + fn)
        flo, fhi = boot_f1(y, pr)
        out[name] = {"P": round(P, 4), "R": round(R, 4), "F1": round(F1, 4),
                     "P_ci": [round(plo, 4), round(phi, 4)],
                     "R_ci": [round(rlo, 4), round(rhi, 4)],
                     "F1_ci": [round(flo, 4), round(fhi, 4)], "tp": tp, "fp": fp, "fn": fn}
        print(f"  [{name:22s}] P {P*100:5.1f}%（{plo*100:.0f}–{phi*100:.0f}）｜"
              f"R {R*100:5.1f}%（{rlo*100:.0f}–{rhi*100:.0f}）｜"
              f"F1 {F1*100:5.1f}%（{flo*100:.0f}–{fhi*100:.0f}）｜TP{tp}/FP{fp}/FN{fn}")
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
            print(f"  [McNemar] {names[a]} vs {names[b]}：只A对 {oa}｜只B对 {ob}｜p {pv:.4f}")
    json.dump({"n": len(items), "pos": int(sum(y)), "methods": out, "mcnemar": mc},
              open(os.path.join(HERE, "v2", "exp_transfer_summary.json"), "w",
                   encoding="utf-8"), ensure_ascii=False, indent=2)
    print("  [写出] v2/exp_transfer_summary.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
