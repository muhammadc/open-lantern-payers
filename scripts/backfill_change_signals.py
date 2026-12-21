#!/usr/bin/env python3
"""Backfill field/signal-level change-tracking attributes into archived weekly run snapshots.

Offline only: reads archived `web/data/dataset.json` blobs from local git history (no network
probes, no `data/raw/` reads) and enriches the matching rows in
`data/history/run_snapshots.jsonl` with Da Vinci workflow states, developer portal / FHIR base
URLs, delegated UM fingerprints, PA hub routing and a v2 (45/25/15/15) rescore, so historical
diffs are computed with the same rubric and field set as the current run.

Idempotent: rerunning rewrites identical values.

Usage:
    PYTHONPATH=. python3 scripts/backfill_change_signals.py
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pipeline.build_change_history import (  # noqa: E402
    RUN_SNAPSHOTS_PATH,
    _load_jsonl,
    _save_jsonl,
    enrich_snapshot_with_signals,
)

# run_id -> commit whose web/data/dataset.json reproduces that run's scores / ePA tiers / postures
ARCHIVE_COMMITS: dict[str, str] = {
    "2026-12-08": "86c5725",
    "2026-12-13": "bdeeede",
    "2026-12-14": "0e2db2b",
}


def _git_dataset(commit: str) -> dict:
    blob = subprocess.run(
        ["git", "show", f"{commit}:web/data/dataset.json"],
        cwd=ROOT,
        check=True,
        capture_output=True,
    ).stdout
    return json.loads(blob)


def main() -> int:
    runs = _load_jsonl(RUN_SNAPSHOTS_PATH)
    touched = 0
    for run in runs:
        commit = ARCHIVE_COMMITS.get(str(run.get("run_id")))
        if not commit:
            continue
        ds = _git_dataset(commit)
        n = enrich_snapshot_with_signals(run, ds, source_label=f"git:{commit}:web/data/dataset.json")
        print(f"[backfill] {run['run_id']} <- {commit}: {n} payers enriched")
        touched += 1
    _save_jsonl(RUN_SNAPSHOTS_PATH, runs)
    print(f"[backfill] rewrote {RUN_SNAPSHOTS_PATH.relative_to(ROOT)} ({touched} runs enriched)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
