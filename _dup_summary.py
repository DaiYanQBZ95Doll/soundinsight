"""Summarize _dup_report.json: waste by group, by extension, by top-level dir."""
import collections
import json
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
d = json.load(open(os.path.join(ROOT, "_dup_report.json"), encoding="utf-8"))
partial = set(d["partial_fingerprint"])
groups = d["groups"]

rows = []
for key, paths in groups.items():
    size = int(key.split(":")[0])
    waste = size * (len(paths) - 1)
    rows.append({
        "waste": waste, "n": len(paths), "size": size,
        "partial": key in partial,
        "ext": os.path.splitext(paths[0])[1].lower(),
        "top": paths[0].split("/")[0] if "/" in paths[0] else "(root)",
        "paths": sorted(paths, key=len),
    })
rows.sort(key=lambda r: -r["waste"])

print(f"files={d['n_files']} groups={d['n_groups']} "
      f"redundant={d['n_redundant_copies']} reclaimable={d['reclaimable_bytes']/1048576:.1f} MB")

print("\n=== TOP 20 GROUPS BY WASTED BYTES ===")
for r in rows[:20]:
    tag = "PARTIAL" if r["partial"] else ""
    print(f"{r['waste']/1048576:9.1f} MB  x{r['n']:<3} {r['size']/1048576:8.1f}MB ea  {tag:7} {r['paths'][0]}")

ext_waste = collections.Counter()
dir_waste = collections.Counter()
for r in rows:
    ext_waste[r["ext"]] += r["waste"]
    dir_waste[r["top"]] += r["waste"]

print("\n=== WASTE BY EXTENSION ===")
for e, w in ext_waste.most_common():
    print(f"{e or '(none)':12} {w/1048576:9.1f} MB")

print("\n=== WASTE BY TOP-LEVEL LOCATION ===")
for t, w in dir_waste.most_common():
    print(f"{t:55} {w/1048576:9.1f} MB")

print("\n=== ALL NON-MODEL GROUPS (full list for review) ===")
shown = 0
for r in rows:
    if r["ext"] in (".safetensors",):
        continue
    shown += 1
    print(f"[{r['waste']:>9,} B] x{r['n']} {r['size']:>9,} B :: " + "  ||  ".join(r["paths"]))
print(f"\nnon-model groups: {shown}; model-weight groups: {len(rows)-shown}")
