# -*- coding: utf-8 -*-
"""论文实验编排：按依赖顺序重跑全部实验（可复现性附录用）。

用法：
    python run_thesis_experiments.py --stage all        # 全跑（含训练，数小时）
    python run_thesis_experiments.py --stage cheap      # 只跑无需 GPU 训练的部分
    python run_thesis_experiments.py --stage eval       # 只重算指标与表格

设计：每步独立 try/except，失败不影响后续；日志写 docs/thesis/THESIS_RUN.log。
前置：数据 labeled_llm.csv、本地底座 distilbert-base-uncased/ 与 roberta-base/ 就位。
"""
from __future__ import annotations

import argparse
import datetime
import os
import subprocess
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(HERE, "docs", "thesis", "THESIS_RUN.log")

P = sys.executable
STAGES = {
    # 数据与划分（必须先跑，其余实验依赖）
    "data": [("冻结划分", [P, "thesis_split.py"]),
             ("人工金标重建", [P, "build_human_gold.py"])],
    # 无需 GPU 训练的实验
    "cheap": [("B1 规则基线", [P, "exp_b1_rules.py"]),
              ("B2 TF-IDF 基线", [P, "exp_b2_tfidf.py"]),
              ("A3 多标签基线", [P, "exp_a3_baseline.py"]),
              ("A4 分诊阈值", [P, "exp_a4_triage.py"]),
              ("B2 的 CV", [P, "exp_cv.py", "--method", "b2", "--folds", "5"]),
              ("标签源与人工口径", [P, "exp_human_caliber.py"]),
              ("人工口径区间", [P, "exp_human_ci.py"]),
              ("B4 LLM 基线", [P, "exp_b4_llm.py", "--split", "test", "--mode", "both"]),
              ("B4 人工口径", [P, "exp_b4_human.py"])],
    # 需要 GPU 训练
    "train": [("M 主方法", [P, "exp_m_main.py", "--variant", "hard", "--epochs", "3"]),
              ("M 消融 base", [P, "exp_m_main.py", "--variant", "base", "--epochs", "3"]),
              ("B3 RoBERTa", [P, "exp_b3_bigger.py", "--epochs", "3"]),
              ("A3 多标签", [P, "exp_a3_multilabel.py", "--epochs", "5"]),
              ("A1/A5 消融", [P, "exp_a1_a5.py"]),
              ("迁移 prep/splits", [P, "exp_transfer.py", "--phase", "prep"]),
              ("迁移 splits", [P, "exp_transfer.py", "--phase", "splits"]),
              ("迁移源域模型", [P, "exp_transfer.py", "--phase", "hp", "--epochs", "3"]),
              ("迁移 K=100/300/600", [P, "exp_transfer.py", "--phase", "fewshot", "--k", "100"]),
              ("M 的 CV", [P, "exp_cv.py", "--method", "m", "--folds", "5", "--variant", "hard"]),
              ("M-base 的 CV", [P, "exp_cv.py", "--method", "m", "--folds", "5",
                              "--variant", "base"])],
    # 指标与表格（依赖上面的预测文件）
    "eval": [("主方法指标", [P, "thesis_eval.py", "--pred", "v2/exp_mhard_test.json",
                        "--split", "test", "--name", "M 本文方法(闸门+硬负例判别器)"]),
             ("B3 指标", [P, "thesis_eval.py", "--pred", "v2/exp_b3roberta_test.json",
                       "--split", "test", "--name", "B3 RoBERTa-base"]),
             ("B4 指标", [P, "thesis_eval.py", "--pred", "v2/exp_b4llm_zeroshot_test.json",
                       "--split", "test", "--name", "B4 LLM 零样本"]),
             ("CV 比较", [P, "exp_cv_compare3.py"]),
             ("表格生成", [P, "make_thesis_tables.py"])],
}


def w(msg: str) -> None:
    line = f"[{datetime.datetime.now().strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", default="eval",
                    choices=["data", "cheap", "train", "eval", "all"])
    a = ap.parse_args()
    order = ["data", "cheap", "train", "eval"] if a.stage == "all" else [a.stage]
    w(f"=== 编排启动：stage={a.stage}（{order}）===")
    ok = fail = 0
    for st in order:
        for name, cmd in STAGES[st]:
            try:
                r = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True,
                                   encoding="utf-8", errors="replace")
                tail = [ln for ln in (r.stdout or "").splitlines() if ln.strip()][-2:]
                w(f"[{st}] {name}：rc={r.returncode}"
                  + ("｜" + " / ".join(t.strip()[:80] for t in tail) if tail else ""))
                ok += r.returncode == 0
                fail += r.returncode != 0
            except Exception as e:  # noqa: BLE001
                w(f"[{st}] {name}：异常 {type(e).__name__}: {e}")
                fail += 1
    w(f"=== 编排结束：成功 {ok}｜失败 {fail} ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
