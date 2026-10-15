# -*- coding: utf-8 -*-
"""竞争情报模块：把「差评归因结果」转成**卖家能直接用的三类决策输出**。

动机（竞赛复盘 POSTMORTEM.md §二）：赛道要求的转化目标是
**选品方向／定价策略／竞争打法**，而竞赛期产品输出的是"产品该改哪里"（面向制造商），
对转售型卖家**动作空间为空**。本模块补上这一环。

输入（DataFrame 或 CSV）：
  · 必需：`text`
  · 可选：`product`（产品/型号）、`brand`、`price`（价格）、`rating`（星级）、`date`
  · 由管线附加：`sound_negative_prob`、`issue_*`（五类）

输出三类信号：
  ① **选品信号**：按价格带／评分带的抱怨类型分布 → "哪个价位段、哪类问题最集中"
  ② **定价依据**：各价格带的抱怨率与"音质预期落差" → "该价位段的预期基线在此"
  ③ **竞争打法**：整体与**按产品**（若有 product 列）的抱怨簇 → 可写进 listing/A+ 的应对角度
  ⚠️ 无 `product`/`brand` 列时**不做单品对比**（不臆造竞品），并在输出中明示该限制。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))

ISSUES = {"issue_bass": "低音", "issue_clarity": "清晰度", "issue_noise": "杂音",
          "issue_volume": "音量", "issue_treble": "高音"}


def _band(v, edges):
    for lo, hi, name in edges:
        if v is not None and lo <= v < hi:
            return name
    return "未知"


PRICE_EDGES = [(0, 30, "低价带(<30)"), (30, 80, "中价带(30-80)"),
               (80, 200, "中高带(80-200)"), (200, 10**9, "高价带(≥200)")]
RATING_EDGES = [(0, 2.5, "差评带(≤2.5)"), (2.5, 3.5, "中评带(2.5-3.5)"),
                (3.5, 10, "好评带(≥3.5)")]


def analyze(df, top_n: int = 3) -> dict:
    """df：含 text/sound_negative_prob/issue_* 的 DataFrame（可选 product/price/rating）。"""
    import pandas as pd  # noqa: F401
    out = {"n_total": int(len(df)), "has_product": "product" in df.columns,
           "has_price": "price" in df.columns, "has_rating": "rating" in df.columns}
    if "sound_negative_prob" not in df.columns:
        raise ValueError("需要先跑管线（缺少 sound_negative_prob）")
    flagged = df[df["sound_negative_prob"] >= 0.5].copy()
    out["n_flagged"] = int(len(flagged))
    out["flag_rate"] = round(len(flagged) / max(1, len(df)), 4)

    # ① 选品信号：抱怨类型 ×（价格带/评分带）
    def dist(sub):
        tot = max(1, len(sub))
        return {zh: round(float(sub[c].mean()), 4) for c, zh in ISSUES.items()
                if c in sub.columns}

    signals = {}
    if "price" in df.columns and flagged["price"].notna().any():
        f = flagged.copy()
        f["_band"] = f["price"].map(lambda v: _band(v, PRICE_EDGES))
        signals["by_price"] = {b: {"n": int(len(g)), **dist(g)}
                               for b, g in f.groupby("_band") if len(g)}
    if "rating" in df.columns and flagged["rating"].notna().any():
        f = flagged.copy()
        f["_band"] = f["rating"].map(lambda v: _band(v, RATING_EDGES))
        signals["by_rating"] = {b: {"n": int(len(g)), **dist(g)}
                                for b, g in f.groupby("_band") if len(g)}
    signals["overall"] = dist(flagged)
    out["selection_signals"] = signals

    # ② 定价依据：各价格带的"抱怨率"与主导问题
    pricing = {}
    if "price" in df.columns and df["price"].notna().any():
        d = df.copy()
        d["_band"] = d["price"].map(lambda v: _band(v, PRICE_EDGES))
        for b, g in d.groupby("_band"):
            if not len(g):
                continue
            fl = g[g["sound_negative_prob"] >= 0.5]
            dom = ""
            if len(fl):
                m = {zh: float(fl[c].mean()) for c, zh in ISSUES.items() if c in fl.columns}
                dom = max(m, key=m.get) if m else ""
            pricing[b] = {"n": int(len(g)), "flag_rate": round(len(fl) / len(g), 4),
                          "dominant_issue": dom}
    out["pricing_evidence"] = pricing

    # ③ 竞争打法：整体 + 按产品（仅当有 product 列）
    overall = sorted(((zh, float(flagged[c].mean())) for c, zh in ISSUES.items()
                      if c in flagged.columns), key=lambda x: -x[1])[:top_n]
    out["tactics"] = {
        "top_clusters": [{"issue": zh, "prevalence": round(v, 4)} for zh, v in overall],
        "playbook": [
            f"listing/A+ 显式回应「{zh}」：该类抱怨在告警评论中占 {v*100:.0f}%，"
            f"主图/五点描述应给出可验证的对应信息"
            for zh, v in overall],
    }
    if "product" in df.columns and flagged["product"].notna().any():
        per = {}
        for prod, g in flagged.groupby("product"):
            m = {zh: float(g[c].mean()) for c, zh in ISSUES.items() if c in g.columns}
            if m:
                top = sorted(m.items(), key=lambda x: -x[1])[:2]
                per[str(prod)] = {"n": int(len(g)),
                                  "weak_spots": [{"issue": k, "prevalence": round(v, 4)}
                                                 for k, v in top]}
        out["tactics"]["per_product"] = per
        out["tactics"]["note"] = "按 product 列的**弱点雷达**：可据此定位竞品可攻击的短板"
    else:
        out["tactics"]["per_product"] = {}
        out["tactics"]["note"] = ("输入无 `product`／`brand` 列 → **不做单品对比**（不臆造竞品）；"
                                  "若需竞品雷达，请在 CSV 中提供 product 列")
    return out


def render_markdown(res: dict) -> str:
    L = ["## 一、选品信号（抱怨类型分布）", ""]
    ov = res["selection_signals"].get("overall", {})
    L.append("整体（告警评论中各类占比）：" +
             "、".join(f"{k} {v*100:.0f}%" for k, v in ov.items()))
    for key, label in (("by_price", "按价格带"), ("by_rating", "按评分带")):
        blk = res["selection_signals"].get(key) or {}
        if not blk:
            continue
        L += ["", f"**{label}**", "", "| 分带 | n | " + " | ".join(ISSUES.values()) + " |",
              "|---|---|" + "---|" * len(ISSUES)]
        for b, v in blk.items():
            L.append(f"| {b} | {v['n']} | " +
                     " | ".join(f"{v.get(z, 0)*100:.0f}%" for z in ISSUES.values()) + " |")
    L += ["", "## 二、定价依据", ""]
    pe = res.get("pricing_evidence") or {}
    if pe:
        L += ["| 价格带 | n | 告警率 | 主导问题 |", "|---|---|---|---|"]
        for b, v in pe.items():
            L.append(f"| {b} | {v['n']} | {v['flag_rate']*100:.1f}% | {v['dominant_issue']} |")
    else:
        L.append("（输入无 `price` 列 → 不生成定价依据；如需请提供 price 列）")
    L += ["", "## 三、竞争打法", ""]
    for s in res["tactics"]["playbook"]:
        L.append(f"- {s}")
    if res["tactics"].get("per_product"):
        L += ["", "**竞品弱点雷达（按 product）**", "",
              "| 产品 | 告警数 | 最集中的两个短板 |", "|---|---|---|"]
        for p, v in res["tactics"]["per_product"].items():
            ws = "、".join(f"{w['issue']}（{w['prevalence']*100:.0f}%）"
                           for w in v["weak_spots"])
            L.append(f"| {p} | {v['n']} | {ws} |")
    else:
        L += ["", f"> {res['tactics']['note']}"]
    return "\n".join(L)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", required=True, help="含 text 的评论 CSV（可选 product/price/rating）")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    import pandas as pd
    sys.path.insert(0, os.path.dirname(HERE))       # 复用父目录的管线模块
    from predict_core import predict_batch
    df = pd.read_csv(a.csv, encoding="utf-8")
    if "text" not in df.columns:
        print("  [FAIL] CSV 需要 text 列")
        return 1
    res = predict_batch(df["text"].fillna("").tolist())
    df = df.reset_index(drop=True)
    df["sound_negative_prob"] = [float(r.get("prob") or 0.0) for r in res]
    for c, zh in ISSUES.items():
        df[c] = [1 if zh in (r.get("issues") or []) else 0 for r in res]
    out = analyze(df)
    md = render_markdown(out)
    print(md)
    if a.out:
        with open(a.out, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(md + "\n")
        print(f"\n  [写出] {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
