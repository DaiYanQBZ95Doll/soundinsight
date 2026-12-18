"""Careful, reversible-by-manifest duplicate cleanup for the soundinsight tree.

Deletion rules (all must hold):
  R1. The file is byte-identical to another file that survives the plan, OR it
      lives in a directory the project itself documents as regenerable staging.
  R2. It is not tracked-source evidence: docs/gold_set data, docs/thesis, v2/*.json,
      model weight directories other than the staging copies, submission packages.

Two deletion classes:
  A. whole trees : .ms_upload_tmp/ (documented ModelScope upload staging),
                   every __pycache__/, stray *.pyc
  B. byte-identical copies : docs/gold_set/*.bak-20261002-164234 / -164244
      (the -164300 set is kept, and review_notes.md / assisted_worksheet.csv
      live copies are identical to it)

Usage:  python _dedupe_clean.py            # dry run, writes manifest, deletes nothing
        python _dedupe_clean.py --apply    # perform the deletions
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
STAGING = ".ms_upload_tmp"
BAK_BASES = ("answer_sheet.md", "assisted_worksheet.csv", "review_notes.md")
# 164300 是每组 .bak 的最后一份；更早的两份若与它逐字节相同即属冗余。
BAK_KEEP_SUFFIX = ".bak-20261002-164300"
BAK_OLDER = (".bak-20261002-164234", ".bak-20261002-164244")


def md5(path: str) -> str:
    h = hashlib.md5()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(4 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def walk(rel: str):
    base = os.path.join(ROOT, rel)
    out = []
    for b, dirs, names in os.walk(base):
        dirs[:] = [d for d in dirs if d != ".git"]
        for n in names:
            out.append(os.path.join(b, n))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    plan = []  # (abspath, relpath, size, class, reason, twin)
    skipped = []

    # ---- class A: staging tree -------------------------------------------------
    staging = os.path.join(ROOT, STAGING)
    if os.path.isdir(staging):
        for p in walk(STAGING):
            plan.append((p, os.path.relpath(p, ROOT).replace("\\", "/"),
                         os.path.getsize(p), "A-staging",
                         "ModelScope 推送暂存区（.gitignore 第 32 行；file_inventory.md 第 22 行；三个打包脚本已排除）", ""))

    # ---- class A: bytecode -----------------------------------------------------
    for b, dirs, names in os.walk(ROOT):
        if os.sep + ".git" in b or b.endswith(".git"):
            continue
        if STAGING in os.path.relpath(b, ROOT).split(os.sep):
            continue
        if os.path.basename(b) == "__pycache__":
            for n in names:
                p = os.path.join(b, n)
                plan.append((p, os.path.relpath(p, ROOT).replace("\\", "/"),
                             os.path.getsize(p), "A-bytecode", "Python 字节码缓存，可重新生成", ""))

    # ---- class B: identical .bak sets -----------------------------------------
    gs = os.path.join(ROOT, "docs", "gold_set")
    for base in BAK_BASES:
        live_p = os.path.join(gs, base)
        keep_p = os.path.join(gs, base + BAK_KEEP_SUFFIX)
        live_md5 = md5(live_p) if os.path.isfile(live_p) else ""
        keep_md5 = md5(keep_p) if os.path.isfile(keep_p) else ""

        # the kept .bak is itself redundant when it merely copies the live file
        if keep_md5 and keep_md5 == live_md5:
            plan.append((keep_p, f"docs/gold_set/{base}{BAK_KEEP_SUFFIX}",
                         os.path.getsize(keep_p), "B-copy",
                         f"与仍在的 docs/gold_set/{base} 逐字节相同（该备份无额外信息）",
                         f"docs/gold_set/{base}"))
            keep_md5 = ""  # nothing left to compare against below

        for suf in BAK_OLDER:
            p = os.path.join(gs, base + suf)
            if not os.path.isfile(p):
                skipped.append((base + suf, "not found"))
                continue
            d = md5(p)
            if keep_md5 and d == keep_md5:
                why, tw = (f"与仍在的 docs/gold_set/{base}{BAK_KEEP_SUFFIX} 逐字节相同",
                           f"docs/gold_set/{base}{BAK_KEEP_SUFFIX}")
            elif live_md5 and d == live_md5:
                why, tw = (f"与仍在的 docs/gold_set/{base} 逐字节相同",
                           f"docs/gold_set/{base}")
            else:
                skipped.append((base + suf, "not byte-identical to any survivor"))
                continue
            plan.append((p, f"docs/gold_set/{base}{suf}", os.path.getsize(p),
                         "B-copy", why, tw))

    total = sum(x[2] for x in plan)
    by_class = {}
    for x in plan:
        c = by_class.setdefault(x[3], [0, 0])
        c[0] += 1
        c[1] += x[2]

    print(f"{'APPLY' if args.apply else 'DRY RUN'} — {len(plan)} files, {total/1048576:.1f} MB")
    for c, (n, sz) in sorted(by_class.items()):
        print(f"  {c:12} {n:5} files  {sz/1048576:9.1f} MB")
    if skipped:
        print("skipped:")
        for s, why in skipped:
            print(f"  {s}: {why}")

    # what stays inside the staging tree (git object databases are NOT removed)
    if os.path.isdir(staging):
        left = 0
        left_n = 0
        for b, dirs, names in os.walk(staging):
            for n in names:
                left += os.path.getsize(os.path.join(b, n))
                left_n += 1
        left -= total
        n_staged = sum(1 for x in plan if x[3] == "A-staging")
        print(f"\n留在 .ms_upload_tmp/ 未动：{left_n - n_staged} 个文件 / {left/1048576:.1f} MB"
              f"（其中绝大部分是 3 个内嵌 .git 对象库；删除它等于销毁本地仓库状态，需你点头）")

    man = os.path.join(ROOT, "_dedupe_manifest.csv")
    if not args.apply:
        with open(man, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["relative_path", "bytes", "class", "reason", "identical_copy_kept_at"])
            for _, rel, sz, cls, why, tw in sorted(plan, key=lambda x: -x[2]):
                w.writerow([rel, sz, cls, why, tw])
        print(f"\nmanifest -> {man}")
        print("nothing deleted.")
        return 0

    removed = 0
    with open(man, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["relative_path", "bytes", "class", "reason", "identical_copy_kept_at"])
        for p, rel, sz, cls, why, tw in sorted(plan, key=lambda x: -x[2]):
            try:
                os.remove(p)
                removed += sz
                w.writerow([rel, sz, cls, why, tw])
            except OSError as e:
                print(f"[keep] {rel}: {e}", file=sys.stderr)

    # prune now-empty directories inside the staging tree only
    for b, dirs, names in os.walk(staging, topdown=False):
        if os.path.abspath(b) == os.path.abspath(staging):
            continue
        try:
            if not os.listdir(b):
                os.rmdir(b)
        except OSError:
            pass
    if os.path.isdir(staging) and not os.listdir(staging):
        os.rmdir(staging)

    print(f"removed {removed/1048576:.1f} MB")
    print(f"manifest -> {man}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
