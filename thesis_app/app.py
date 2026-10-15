# -*- coding: utf-8 -*-
"""SoundInsight · 毕设系统 Web 界面（Gradio）。

功能（对应需求 R1–R5）：
  · 上传评论 CSV（须含 text；可选 product/price/rating）
  · 输出：三档分诊统计、五类归因分布、典型案例、**竞争情报三类决策信号**、监控对比
  · 顶部固定披露：**未判定 ≠ 正常** 与模型口径（人工盲判 P 75–78%／R 68.3%，CI 46–100%）
  · 全本地推理：不调用任何外部 API

启动：python thesis_app/app.py            （默认 http://127.0.0.1:7860）
     python thesis_app/app.py --port 7861
"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import gradio as gr  # noqa: E402

from competitive_intel import analyze as ci_analyze  # noqa: E402
from competitive_intel import render_markdown as ci_render  # noqa: E402

ISSUES = {"低音": "issue_bass", "清晰度": "issue_clarity", "杂音": "issue_noise",
          "音量": "issue_volume", "高音": "issue_treble"}
TIER_HIGH, TIER_LOW = 0.95, 0.5

DISCLOSURE = """
> ⚠️ **未判定 ≠ 正常**：未提到声音的评论一律标为"未判定"，系统**不对其做音质判定**。
> **口径（人工盲判，两张独立样本各 50 条）**：优先处理档 P 75–78%／R 68.3%（95% CI 46–100%）。
> 本系统是**分诊工具**（排序 + 归因线索），最终判断由人做。
> 全部推理在**本地**完成，数据不出境、单条边际成本 0。
"""


def run_pipeline(csv_path: str, run_monitor: bool):
    if not csv_path:
        return "请先上传 CSV（须含 `text` 列）", None, None, None, None
    import pandas as pd
    from predict_core import predict_batch
    df = pd.read_csv(csv_path, encoding="utf-8")
    if "text" not in df.columns:
        return ("CSV 缺少 `text` 列。可选列：`product`（启用竞品雷达）、"
                "`price`（启用定价依据）、`rating`"), None, None, None, None
    res = predict_batch(df["text"].fillna("").tolist())
    df = df.reset_index(drop=True)
    df["sound_negative_prob"] = [float(r.get("prob") or 0.0) for r in res]
    for zh, c in ISSUES.items():
        df[c] = [1 if zh in (r.get("issues") or []) else 0 for r in res]

    probs = df["sound_negative_prob"]
    hi = df[probs >= TIER_HIGH]
    mid = df[(probs >= TIER_LOW) & (probs < TIER_HIGH)]
    low = df[probs < TIER_LOW]
    summary = (f"### 总览\n\n"
               f"- 样本 **{len(df)}** 条｜优先处理档 **{len(hi)}**｜待复核档 **{len(mid)}**"
               f"｜未判定 **{len(low)}**（未提到声音，按需求 R3 **不做音质判定**）\n"
               f"- 告警率 **{len(hi)+len(mid)}/{len(df)}"
               f" = {(len(hi)+len(mid))/max(1,len(df))*100:.1f}%**")

    # 五类分布
    flagged = df[probs >= TIER_LOW]
    dist = {zh: int(flagged[c].sum()) for zh, c in ISSUES.items()} if len(flagged) else {}
    issue_md = "### 五类归因分布（仅告警条目）\n\n" + (
        "| 类别 | 条数 |\n|---|---|\n" + "\n".join(f"| {k} | {v} |" for k, v in dist.items())
        if dist else "（本次无告警条目）")

    # 典型案例（按概率降序，标注品类）
    rows = []
    for _, r in df.sort_values("sound_negative_prob", ascending=False).head(10).iterrows():
        if r["sound_negative_prob"] < TIER_LOW:
            break
        iss = [zh for zh, c in ISSUES.items() if int(r.get(c, 0)) == 1]
        rows.append([f"{r['sound_negative_prob']:.2f}", str(r["text"])[:160],
                     "、".join(iss) or "未指明"])
    case_md = ("### 典型案例（按置信度降序，前 10）\n\n"
               + ("| 置信度 | 原文（截断） | 归因 |\n|---|---|---|\n"
                  + "\n".join(f"| {a} | {b} | {c} |" for a, b, c in rows)
                  if rows else "（无）"))

    # 竞争情报（含三类决策信号）
    try:
        ci = ci_analyze(df)
        ci_md = "### 竞争情报（选品方向 / 定价策略 / 竞争打法）\n\n" + ci_render(ci)
    except Exception as e:  # noqa: BLE001
        ci_md = f"（竞争情报模块异常：{type(e).__name__}）"

    # 监控对比（可选）
    mon_md = ""
    if run_monitor:
        import io
        import contextlib
        state = os.path.join(ROOT, "v2", "monitor_state.json")
        buf = io.StringIO()
        try:
            import monitor as mon
            snap = mon.snapshot(df)
            old = {}
            if os.path.isfile(state):
                import json
                st = json.load(open(state, encoding="utf-8"))
                old = (st.get("history") or [{}])[-1]
            d = mon.diff(old, snap, 0.05)
            with contextlib.redirect_stdout(buf):
                print(mon.render(old, snap, d))
            mon_md = "### 与上次快照对比（持续监控）\n\n" + buf.getvalue()
            import json
            st = json.load(open(state, encoding="utf-8")) if os.path.isfile(state) else {}
            st.setdefault("history", []).append(snap)
            st["latest"] = snap
            json.dump(st, open(state, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        except Exception as e:  # noqa: BLE001
            mon_md = f"（监控对比异常：{type(e).__name__}）"

    report = "\n\n".join([DISCLOSURE, summary, issue_md, case_md, ci_md, mon_md])
    out = os.path.join(tempfile.gettempdir(), "soundinsight_report.md")
    open(out, "w", encoding="utf-8", newline="\n").write(report)
    return summary, issue_md, case_md, ci_md, out


def build():
    with gr.Blocks(title="SoundInsight · 评论音质差评分诊") as demo:
        gr.Markdown("# SoundInsight · 评论音质差评分诊与归因\n"
                    "本地推理 · 三档分诊 · 五类归因 · 竞争情报 · 持续监控")
        gr.Markdown(DISCLOSURE)
        with gr.Row():
            csv_in = gr.File(label="上传评论 CSV（须含 text 列；可选 product/price/rating）",
                             file_types=[".csv"])
            with gr.Column():
                mon_chk = gr.Checkbox(label="同时与上次快照对比（持续监控）", value=False)
                btn = gr.Button("开始分析", variant="primary")
        with gr.Tabs():
            with gr.Tab("总览与归因"):
                s1 = gr.Markdown()
                s2 = gr.Markdown()
            with gr.Tab("典型案例"):
                s3 = gr.Markdown()
            with gr.Tab("竞争情报"):
                s4 = gr.Markdown()
        out_file = gr.File(label="下载完整报告（Markdown）")
        btn.click(run_pipeline, [csv_in, mon_chk], [s1, s2, s3, s4, out_file])
        gr.Markdown("---\n"
                    "**使用说明**：① 上传 CSV → ② 查看三档与五类 → ③ 看竞争情报 → "
                    "④ 勾选「持续监控」再跑一次可看到变化。\n\n"
                    "> 模型口径与限制详见随附材料；本界面不调用任何外部 API。")
    return demo


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=7860)
    ap.add_argument("--share", action="store_true", help="生成公网链接（本机离线时不建议）")
    a = ap.parse_args()
    build().launch(server_name="127.0.0.1", server_port=a.port, share=a.share)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
