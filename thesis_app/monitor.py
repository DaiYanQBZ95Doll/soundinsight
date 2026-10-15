# -*- coding: utf-8 -*-
"""持续监控模块：把"一次性批量报告"升级为**可周期运行 + 变化检测**的形态。

（竞赛复盘指出：赛道文本要求"持续监控／实时转化"，而竞赛期产品是"上传 CSV → 出一份报告"。）

用法：
    python thesis_app/monitor.py --csv 本周评论.csv --state v2/monitor_state.json [--report out.md]
行为：
    ① 跑管线（与 demo 同一套口径）；
    ② 与上次快照对比：总量、告警率、档位分布、五类归因占比的**变化**；
    ③ 产出"**新增/加剧的抱怨簇**"清单（阈值可配），并给出建议动作；
    ④ 更新快照（保留历史，供趋势）。
产物：快照 JSON（含 history 数组）＋ Markdown 监控报告
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

ISSUES = {"低音": "issue_bass", "清晰度": "issue_clarity", "杂音": "issue_noise",
          "音量": "issue_volume", "高音": "issue_treble"}
TIER_HIGH, TIER_LOW = 0.95, 0.5


def snapshot(df) -> dict:
    import pandas as pd  # noqa: F401
    probs = df["sound_negative_prob"]
    flagged = df[probs >= TIER_LOW]
    high = df[probs >= TIER_HIGH]
    snap = {
        "ts": datetime.datetime.now().isoformat(timespec="seconds"),
        "n": int(len(df)),
        "n_flagged": int(len(flagged)),
        "flag_rate": round(len(flagged) / max(1, len(df)), 4),
        "n_high": int(len(high)),
        "n_mid": int(len(flagged) - len(high)),
        "n_low": int(len(df) - len(flagged)),
        "issue_share": {zh: round(float(flagged[c].mean()), 4)
                        for zh, c in ISSUES.items() if c in flagged.columns},
    }
    return snap


def diff(old: dict, new: dict, thr: float = 0.05) -> dict:
    """返回变化与"新增/加剧的抱怨簇"。"""
    if not old:
        return {"first_run": True, "changes": {}, "alerts": []}
    ch = {"flag_rate": round(new["flag_rate"] - old.get("flag_rate", 0), 4),
          "n": new["n"] - old.get("n", 0),
          "n_high": new["n_high"] - old.get("n_high", 0),
          "n_mid": new["n_mid"] - old.get("n_mid", 0)}
    alerts = []
    for zh, v in new["issue_share"].items():
        d = v - (old.get("issue_share", {}) or {}).get(zh, 0.0)
        if abs(d) >= thr:
            alerts.append({"issue": zh, "delta": round(d, 4), "now": v,
                           "direction": "上升" if d > 0 else "下降"})
    alerts.sort(key=lambda x: -abs(x["delta"]))
    return {"first_run": False, "changes": ch, "alerts": alerts}


def render(old, new, d) -> str:
    L = [f"# 评论监控报告（{new['ts']}）", "",
         f"- 本次样本：**{new['n']}** 条｜告警 {new['n_flagged']} 条"
         f"（{new['flag_rate']*100:.1f}%）",
         f"- 档位：优先处理 **{new['n_high']}**｜待复核 {new['n_mid']}｜未判定 {new['n_low']}", ""]
    if d.get("first_run"):
        L += ["> 首次运行：已建立基线快照，下次运行即可给出变化。"]
    else:
        c = d["changes"]
        L += ["## 与上次对比", "",
              f"- 样本量变化 **{c['n']:+d}**｜告警率变化 **{c['flag_rate']*100:+.1f} 个百分点**",
              f"- 优先处理档 **{c['n_high']:+d}**｜待复核档 **{c['n_mid']:+d}**", ""]
        if d["alerts"]:
            L += ["## 新增／加剧的抱怨簇（阈值 ±5 个百分点）", "",
                  "| 问题类 | 方向 | 变化 | 当前占比 |", "|---|---|---|---|"]
            for a in d["alerts"]:
                L.append(f"| {a['issue']} | {a['direction']} | {a['delta']*100:+.1f} pt | "
                         f"{a['now']*100:.1f}% |")
            L += ["", "**建议动作**：对上升类目优先抽查原文，确认是否为新批次/新批次供应商问题；"
                      "对下降类目可降低复核频次。"]
        else:
            L += ["> 未检测到超过阈值的抱怨簇变化。"]
    L += ["", "## 当前五类占比", "", "| 问题类 | 占比 |", "|---|---|"]
    for zh, v in new["issue_share"].items():
        L.append(f"| {zh} | {v*100:.1f}% |")
    return "\n".join(L) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", required=True)
    ap.add_argument("--state", default=os.path.join(ROOT, "v2", "monitor_state.json"))
    ap.add_argument("--report", default="")
    ap.add_argument("--threshold", type=float, default=0.05)
    a = ap.parse_args()
    import pandas as pd
    from predict_core import predict_batch
    df = pd.read_csv(a.csv, encoding="utf-8")
    if "text" not in df.columns:
        print("  [FAIL] CSV 需要 text 列")
        return 1
    res = predict_batch(df["text"].fillna("").tolist())
    df = df.reset_index(drop=True)
    df["sound_negative_prob"] = [float(r.get("prob") or 0.0) for r in res]
    for zh, c in ISSUES.items():
        df[c] = [1 if zh in (r.get("issues") or []) else 0 for r in res]

    new = snapshot(df)
    state = {}
    if os.path.isfile(a.state):
        try:
            state = json.load(open(a.state, encoding="utf-8"))
        except ValueError:
            state = {}
    old = (state.get("history") or [{}])[-1] if state else {}
    d = diff(old, new, a.threshold)
    md = render(old, new, d)
    print(md)
    state.setdefault("history", []).append(new)
    state["latest"] = new
    json.dump(state, open(a.state, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"  [写出] 快照 {os.path.relpath(a.state, ROOT)}（历史 {len(state['history'])} 次）")
    if a.report:
        open(a.report, "w", encoding="utf-8", newline="\n").write(md)
        print(f"  [写出] 报告 {a.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
