# -*- coding: utf-8 -*-
"""功能测试：直接调用 app.run_pipeline（CSV → 三档/五类/案例/竞争情报/报告）。"""
from __future__ import annotations

import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from app import run_pipeline  # noqa: E402

csv = os.path.join(ROOT, "sample_reviews_100.csv")
summary, issues, cases, ci, out = run_pipeline(csv, run_monitor=True)
print("  === 总览 ===")
print("  " + (summary or "").replace("\n", "\n  ")[:300])
print("  === 五类归因 ===")
print("  " + (issues or "").replace("\n", "\n  ")[:180])
print("  === 竞争情报（节选）===")
print("  " + (ci or "").replace("\n", "\n  ")[:300])
size = os.path.getsize(out) if out and os.path.isfile(out) else 0
print(f"  === 报告文件 ===\n  {out}｜{size} 字节")
ok = bool(summary and issues and cases and ci and size > 0)
print(f"\n  功能测试：{'通过 ✓' if ok else '失败 ✗'}")
raise SystemExit(0 if ok else 1)
