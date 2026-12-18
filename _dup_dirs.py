"""For each candidate cleanup directory: total size, and how many of its files
are byte-identical to a copy OUTSIDE it (i.e. safe to drop) vs unique."""
import json
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
d = json.load(open(os.path.join(ROOT, "_dup_report.json"), encoding="utf-8"))
groups = d["groups"]

# map path -> set of identical siblings
twins = {}
for paths in groups.values():
    for p in paths:
        twins[p] = [q for q in paths if q != p]

CANDS = [".ms_upload_tmp", "_coldstart_test", "_tmp_selftest", "deployment",
         "docs/gold_set", "exp03_LLM复核与标签清洗", "更新世界的锋芒_SoundInsight_复赛作品"]


def walk_dir(rel):
    out = []
    base = os.path.join(ROOT, rel.replace("/", os.sep))
    for b, _, names in os.walk(base):
        for n in names:
            p = os.path.join(b, n)
            out.append(os.path.relpath(p, ROOT).replace("\\", "/"))
    return out


for cand in CANDS:
    if not os.path.isdir(os.path.join(ROOT, cand.replace("/", os.sep))):
        print(f"\n### {cand}: 不存在")
        continue
    files = walk_dir(cand)
    total = sum(os.path.getsize(os.path.join(ROOT, f.replace("/", os.sep))) for f in files)
    pref = cand.rstrip("/") + "/"
    safe = [f for f in files if any(not t.startswith(pref) for t in twins.get(f, []))]
    unique = [f for f in files if f not in twins]
    safe_bytes = sum(os.path.getsize(os.path.join(ROOT, f.replace("/", os.sep))) for f in safe)
    uniq_bytes = sum(os.path.getsize(os.path.join(ROOT, f.replace("/", os.sep))) for f in unique)
    print(f"\n### {cand}")
    print(f"  files={len(files)}  total={total/1048576:.1f} MB")
    print(f"  完全重复(有外部副本)={len(safe)} 个 / {safe_bytes/1048576:.1f} MB")
    print(f"  独有(无可替代副本)={len(unique)} 个 / {uniq_bytes/1048576:.1f} MB")
    for f in sorted(unique, key=lambda x: -os.path.getsize(os.path.join(ROOT, x.replace("/", os.sep))))[:12]:
        print(f"    UNIQUE {os.path.getsize(os.path.join(ROOT, f.replace('/','  /'.replace('  ','')))) :>10,} B  {f}"
              if False else
              f"    UNIQUE {os.path.getsize(os.path.join(ROOT, f.replace('/', os.sep))):>10,} B  {f}")
