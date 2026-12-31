"""Legacy technical-appendix CLI runner for Plan-Net & 2-county DuckDB Parquet exports.

Note: Weekly production CMS-0057-F telemetry, multi-surface portal/news/PDF crawling,
and web dataset refreshes run via `.github/workflows/weekly_probe.yml` and
`python -m pipeline.refresh_web_dataset` (see docs/DATA_COLLECTION_AND_PIPELINE.md).
"""

from __future__ import annotations

import argparse
import asyncio
import time

from pipeline import build_warehouse, capture_county_testbed, capture_federal_oracles, export_webapp_data, probe_plannet


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Open Lantern for Payers pipeline.")
    parser.add_argument(
        "--steps",
        nargs="+",
        choices=["probe", "federal", "counties", "warehouse", "export"],
        default=["probe", "federal", "counties", "warehouse", "export"],
        help="Subset of pipeline stages to run in order.",
    )
    parser.add_argument("--force-download", action="store_true", help="Re-download cached federal raw files.")
    args = parser.parse_args()

    t_all = time.monotonic()
    for step in args.steps:
        t0 = time.monotonic()
        print(f"\n================ STEP: {step.upper()} ================")
        if step == "probe":
            probe_plannet.main()
        elif step == "federal":
            capture_federal_oracles.run_capture(force_download=args.force_download)
        elif step == "counties":
            asyncio.run(capture_county_testbed.run_county_captures())
        elif step == "warehouse":
            build_warehouse.build_warehouse()
        elif step == "export":
            export_webapp_data.export_all()
        print(f"--- Finished {step} in {time.monotonic() - t0:.1f}s ---")

    print(f"\nAll requested steps completed in {time.monotonic() - t_all:.1f}s.")


if __name__ == "__main__":
    main()
