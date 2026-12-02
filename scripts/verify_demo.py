"""Run the committed demo dataset and assert its stable business results."""

from __future__ import annotations

import argparse
import json
import shutil
import tempfile
from pathlib import Path

from sales_pipeline.config import PipelineConfig
from sales_pipeline.pipeline import run_pipeline

EXPECTED_REPORT = {
    "total_orders": 15,
    "valid_orders": 7,
    "rejected_records": 8,
    "gross_revenue": 475.28,
    "total_sales_revenue": 337.28,
    "unique_customers": 5,
    "best_selling_product": "Notebook Set",
    "highest_revenue_product": "USB-C Hub",
    "highest_revenue_customer": "CUST-002",
    "monthly_revenue": {"2026-01": 129.48, "2026-02": 36.75, "2026-03": 171.05},
}
EXPECTED_OUTPUTS = {
    "category_summary.csv",
    "cleaned_orders.csv",
    "customer_summary.csv",
    "monthly_summary.csv",
    "pipeline_summary.json",
    "product_summary.csv",
    "rejected_orders.csv",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="Keep generated reports here instead of using a temporary directory.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    project_root = Path(__file__).resolve().parents[1]
    temporary_output = args.output_dir is None
    output_dir = args.output_dir or Path(tempfile.mkdtemp(prefix="sales-pipeline-demo-"))

    try:
        result = run_pipeline(
            PipelineConfig(
                input_path=project_root / "data/raw/sales_orders.csv",
                output_dir=output_dir,
                run_id="demo-verification",
            )
        )
        mismatches = {
            key: (result.report.get(key), expected)
            for key, expected in EXPECTED_REPORT.items()
            if result.report.get(key) != expected
        }
        actual_outputs = {path.name for path in result.outputs.values()}
        if mismatches or actual_outputs != EXPECTED_OUTPUTS:
            raise AssertionError(
                f"Demo verification failed: metrics={mismatches}, outputs={sorted(actual_outputs)}"
            )
        written_report = json.loads(
            (output_dir / "pipeline_summary.json").read_text(encoding="utf-8")
        )
        if written_report["total_sales_revenue"] != EXPECTED_REPORT["total_sales_revenue"]:
            raise AssertionError("Written JSON report does not match the expected revenue.")
        print(
            "Demo verification passed: 15 input, 7 accepted, 8 rejected, recognized revenue 337.28."
        )
        print(f"Verified artifacts: {', '.join(sorted(actual_outputs))}")
        if not temporary_output:
            print(f"Reports retained in: {output_dir.resolve()}")
        return 0
    finally:
        if temporary_output:
            shutil.rmtree(output_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
