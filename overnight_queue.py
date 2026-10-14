# -*- coding: utf-8 -*-
"""夜间实验队列：顺序执行 GPU 任务，逐步记录日志，单步失败不影响后续。

步骤：
  1) B3 更大模型基线（roberta-base）
  2) A3 五类多标签
  3) 迁移数据效率：K=100 的 scratch/fewshot
  4) 迁移数据效率：K=600 的 scratch/fewshot
  5) M-base（无硬负例）的 5 折 CV，用于高功效 A2 对比
  6) 汇总评测（B3 的指标、迁移多 K 对比）

日志：docs/thesis/OVERNIGHT_QUEUE.log（追加写，含时间戳与退出码）
用法：python overnight_queue.py
"""
from __future__ import annotations

import datetime
import os
import subprocess
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(HERE, "docs", "thesis", "OVERNIGHT_QUEUE.log")

STEPS = [
    ("B3 roberta-base 基线", [sys.executable, "exp_b3_bigger.py", "--epochs", "3"]),
    ("A3 五类多标签", [sys.executable, "exp_a3_multilabel.py", "--epochs", "5"]),
    ("迁移 scratch K=100", [sys.executable, "exp_transfer.py", "--phase", "scratch",
                          "--k", "100", "--epochs", "3"]),
    ("迁移 fewshot K=100", [sys.executable, "exp_transfer.py", "--phase", "fewshot",
                           "--k", "100", "--epochs", "3"]),
    ("迁移 scratch K=600", [sys.executable, "exp_transfer.py", "--phase", "scratch",
                          "--k", "600", "--epochs", "3"]),
    ("迁移 fewshot K=600", [sys.executable, "exp_transfer.py", "--phase", "fewshot",
                           "--k", "600", "--epochs", "3"]),
    ("M-base 5 折 CV", [sys.executable, "exp_cv.py", "--method", "m", "--folds", "5",
                        "--variant", "base"]),
    ("评测：B3 测试集指标", [sys.executable, "thesis_eval.py", "--pred",
                        "v2/exp_b3roberta_test.json", "--split", "test", "--name",
                        "B3 RoBERTa-base"]),
]


def w(msg: str) -> None:
    line = f"[{datetime.datetime.now().strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def main() -> int:
    w(f"=== 夜间队列启动（{len(STEPS)} 步）===")
    ok = fail = 0
    for i, (name, cmd) in enumerate(STEPS, 1):
        t0 = time.time()
        w(f"[{i}/{len(STEPS)}] 开始：{name}")
        try:
            r = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True,
                               encoding="utf-8", errors="replace")
            tail = [ln for ln in ((r.stdout or "") + (r.stderr or "")).splitlines() if ln.strip()]
            for ln in tail[-6:]:
                w(f"      {ln.strip()[:150]}")
            if r.returncode == 0:
                ok += 1
                w(f"[{i}/{len(STEPS)}] 完成：{name}（{time.time()-t0:.0f}s）")
            else:
                fail += 1
                w(f"[{i}/{len(STEPS)}] **失败**：{name}（rc={r.returncode}，"
                  f"{time.time()-t0:.0f}s）")
        except Exception as e:  # noqa: BLE001
            fail += 1
            w(f"[{i}/{len(STEPS)}] **异常**：{name}｜{type(e).__name__}: {e}")
    w(f"=== 夜间队列结束：成功 {ok}｜失败 {fail} ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
