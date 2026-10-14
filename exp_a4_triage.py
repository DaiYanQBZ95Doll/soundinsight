# -*- coding: utf-8 -*-
"""A4 分诊阈值消融：把二分类概率映射到产品的**三档分诊**语义，给出档级指标。

三档（沿用产品设计）：优先处理档 p≥0.95／待复核档 0.5≤p<0.95／范围外档 p<0.5。
产出：v2/exp_a4_triage.json（各阈值下 P/R/F1、档内条目数与纯度）
"""
from __future__ import annotations

import csv
import json
import math
import os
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


def main() -> int:
    sp = json.load(open(os.path.join(HERE, "v2", "thesis_split.json"), encoding="utf-8"))
    te = sp["row_index"]["test"]
    labels = {}
    with open(os.path.join(HERE, "labeled_llm.csv"), encoding="utf-8", errors="replace") as fh:
        for i, r in enumerate(csv.DictReader(fh)):
            labels[i] = 1 if str(r.get("sound_negative_llm")) == "1" else 0
    y = [labels[i] for i in te]
    out = {}
    for tag, f in (("M_hard", "exp_mhard_test.json"), ("B2", "exp_b2lr_test.json")):
        p = json.load(open(os.path.join(HERE, "v2", f), encoding="utf-8"))
        pr = [p[str(i)] for i in te]
        tiers = {}
        for name, lo, hi in (("优先处理档", 0.95, 1.01), ("待复核档", 0.5, 0.95),
                             ("范围外档", 0.0, 0.5)):
            idx = [k for k, q in enumerate(pr) if lo <= q < hi]
            n = len(idx)
            pos = sum(y[k] for k in idx)
            pur = pos / n if n else 0.0
            lo_ci, hi_ci = wilson(pos, n)
            tiers[name] = {"n": n, "pos": pos, "purity": round(pur, 4),
                           "purity_ci": [round(lo_ci, 4), round(hi_ci, 4)]}
        def m(thr):
            tp = sum(1 for a, b in zip(y, pr) if a == 1 and b >= thr)
            fp = sum(1 for a, b in zip(y, pr) if a == 0 and b >= thr)
            fn = sum(1 for a, b in zip(y, pr) if a == 1 and b < thr)
            P = tp / (tp + fp) if tp + fp else 0.0
            R = tp / (tp + fn) if tp + fn else 0.0
            return {"tp": tp, "fp": fp, "fn": fn, "P": round(P, 4), "R": round(R, 4),
                    "F1": round(2 * P * R / (P + R), 4) if P + R else 0.0}
        out[tag] = {"n": len(y), "pos": sum(y), "tiers": tiers,
                    "t0.5": m(0.5), "t0.9": m(0.9), "t0.95": m(0.95)}
        print(f"  [{tag}] 三档：优先 {tiers['优先处理档']['n']} 条"
              f"（纯度 {tiers['优先处理档']['purity']*100:.1f}%，"
              f"CI {tiers['优先处理档']['purity_ci'][0]*100:.0f}–"
              f"{tiers['优先处理档']['purity_ci'][1]*100:.0f}%）｜"
              f"待复核 {tiers['待复核档']['n']} 条（纯度 {tiers['待复核档']['purity']*100:.1f}%）｜"
              f"范围外 {tiers['范围外档']['n']} 条"
              f"（含真抱怨 {sum(y[k] for k, q in enumerate(pr) if q < 0.5)}）")
        print(f"       阈值 0.5：P {out[tag]['t0.5']['P']*100:.1f}／R {out[tag]['t0.5']['R']*100:.1f}"
              f"｜0.9：P {out[tag]['t0.9']['P']*100:.1f}／R {out[tag]['t0.9']['R']*100:.1f}"
              f"｜0.95：P {out[tag]['t0.95']['P']*100:.1f}／R {out[tag]['t0.95']['R']*100:.1f}")
    json.dump(out, open(os.path.join(HERE, "v2", "exp_a4_triage.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print("  [写出] v2/exp_a4_triage.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
