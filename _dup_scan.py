"""Exact-duplicate analysis for the soundinsight tree.

Groups files by (size, md5). Files >= 300 MB use a partial fingerprint
(size + md5 of head 8 MB + tail 8 MB) and are marked, never deleted.
Writes _dup_report.json and prints a summary. Read-only.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.abspath(__file__))
BIG = 300 * 1024 * 1024
CHUNK = 8 * 1024 * 1024


def md5_full(path: str) -> str:
    h = hashlib.md5()
    with open(path, "rb") as fh:
        while True:
            b = fh.read(4 * 1024 * 1024)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def md5_partial(path: str) -> str:
    h = hashlib.md5()
    size = os.path.getsize(path)
    with open(path, "rb") as fh:
        h.update(fh.read(CHUNK))
        if size > 2 * CHUNK:
            fh.seek(size - CHUNK)
            h.update(fh.read(CHUNK))
    return "partial:" + h.hexdigest()


def main() -> int:
    files = []
    for base, dirs, names in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in {"_dedupe_quarantine"}]
        for n in names:
            files.append(os.path.join(base, n))

    groups = defaultdict(list)
    for i, p in enumerate(files, 1):
        try:
            size = os.path.getsize(p)
            key = md5_full(p) if size < BIG else md5_partial(p)
        except OSError as e:
            print(f"[skip] {p}: {e}", file=sys.stderr)
            continue
        groups[(size, key)].append(os.path.relpath(p, ROOT).replace("\\", "/"))
        if i % 200 == 0:
            print(f"  hashed {i}/{len(files)}", file=sys.stderr)

    dups = {f"{sz}:{k}": sorted(v) for (sz, k), v in groups.items() if len(v) > 1}
    payload = {
        "root": ROOT,
        "n_files": len(files),
        "n_groups": len(dups),
        "n_redundant_copies": sum(len(v) - 1 for v in dups.values()),
        "reclaimable_bytes": sum(int(k.split(":")[0]) * (len(v) - 1) for k, v in dups.items()),
        "partial_fingerprint": [k for k in dups if "partial:" in k],
        "groups": dups,
    }
    with open(os.path.join(ROOT, "_dup_report.json"), "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1)

    print(f"files={len(files)} groups={len(dups)} redundant={payload['n_redundant_copies']} "
          f"reclaimable={payload['reclaimable_bytes'] / 1048576:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
