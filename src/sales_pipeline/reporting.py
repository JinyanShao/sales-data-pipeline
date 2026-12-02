"""Atomic CSV and JSON report generation."""

import json
import logging
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

import pandas as pd

from sales_pipeline.cleaning import CleaningResult
from sales_pipeline.exceptions import ExportError
from sales_pipeline.transformation import SalesSummaries
from sales_pipeline.validation import ValidationResult

MONEY_INTERNAL_COLUMNS = [
    "unit_price_cents",
    "gross_revenue_cents",
    "sales_revenue_cents",
    "revenue_cents",
]
MANAGED_MARKER = ".sales-pipeline-managed"
MANAGED_MARKER_CONTENT = "Sales Data Pipeline report directory\n"
LOGGER = logging.getLogger(__name__)

# Leading characters that spreadsheet applications (Excel, Google Sheets,
# LibreOffice Calc) treat as the start of a formula when a CSV cell is
# opened. Source data such as product names or customer identifiers is not
# trusted, so cells starting with these characters are neutralized before
# export to prevent CSV/formula injection (CWE-1236).
_FORMULA_TRIGGER_CHARS = ("=", "+", "-", "@", "\t", "\r")


def build_pipeline_summary(
    source: Path,
    validation: ValidationResult,
    summaries: SalesSummaries,
    *,
    run_id: str,
    started_at: str,
    completed_at: str,
    duration_seconds: float,
) -> dict[str, Any]:
    """Build run metadata, data-quality rates, and business metrics."""
    orders = summaries.orders
    sales_order_count = int(orders["status"].isin(summaries.revenue_statuses).sum())
    gross_revenue_cents = int(orders["gross_revenue_cents"].sum())
    sales_revenue_cents = int(orders["sales_revenue_cents"].sum())
    total_orders = validation.total_records
    return {
        "run_id": run_id,
        "started_at": started_at,
        "completed_at": completed_at,
        "duration_seconds": round(duration_seconds, 3),
        "source": str(source),
        "total_orders": total_orders,
        "valid_orders": validation.valid_records,
        "rejected_records": validation.invalid_records,
        "acceptance_rate": round(validation.valid_records / total_orders, 4),
        "rejection_rate": round(validation.invalid_records / total_orders, 4),
        "gross_revenue": gross_revenue_cents / 100,
        "total_sales_revenue": sales_revenue_cents / 100,
        "recognized_revenue_rate": round(sales_revenue_cents / gross_revenue_cents, 4)
        if gross_revenue_cents
        else 0.0,
        "average_order_value": round(sales_revenue_cents / sales_order_count) / 100
        if sales_order_count
        else 0.0,
        "unique_customers": int(orders["customer_id"].nunique()),
        "best_selling_product": _leading_value(
            summaries.by_product, "units_ordered", "product_name"
        ),
        "highest_revenue_product": _leading_value(
            summaries.by_product, "revenue_cents", "product_name"
        ),
        "highest_revenue_customer": _leading_value(
            summaries.by_customer, "revenue_cents", "customer_id"
        ),
        "monthly_revenue": {
            str(month): int(revenue_cents) / 100
            for month, revenue_cents in zip(
                summaries.by_month["order_month"],
                summaries.by_month["revenue_cents"],
                strict=True,
            )
        },
        "order_status_distribution": {
            str(status): int(count) for status, count in orders["status"].value_counts().items()
        },
        "issue_counts": validation.issue_counts,
    }


def _leading_value(frame: pd.DataFrame, value_column: str, label_column: str) -> str | None:
    if frame.empty:
        return None
    ranked = frame.sort_values([value_column, label_column], ascending=[False, True])
    return str(ranked.iloc[0][label_column])


def write_outputs(
    summaries: SalesSummaries,
    cleaning: CleaningResult,
    report: dict[str, Any],
    output_dir: Path,
) -> dict[str, Path]:
    """Stage every artifact and replace the previous complete output set."""
    output_dir = Path(output_dir)
    if output_dir.is_symlink():
        raise ExportError(f"Output directory must not be a symbolic link: {output_dir}")
    if output_dir.exists() and not output_dir.is_dir():
        raise ExportError(f"Output path is not a directory: {output_dir}")

    run_id = str(report["run_id"])
    staging_dir = output_dir.parent / f".{output_dir.name}.staging-{run_id}"
    backup_dir = output_dir.parent / f".{output_dir.name}.backup-{run_id}"
    staged_outputs = _output_paths(staging_dir)
    final_outputs = _output_paths(output_dir)
    staging_created = False
    backup_moved = False
    try:
        _validate_output_directory(output_dir)
        if backup_dir.exists() or backup_dir.is_symlink():
            raise ExportError(f"Backup path already exists: {backup_dir}")
        output_dir.parent.mkdir(parents=True, exist_ok=True)
        staging_dir.mkdir()
        staging_created = True
        if (output_dir / ".gitkeep").exists():
            shutil.copy2(output_dir / ".gitkeep", staging_dir / ".gitkeep")
        _write_staged_outputs(staged_outputs, summaries, cleaning, report)
        (staging_dir / MANAGED_MARKER).write_text(MANAGED_MARKER_CONTENT, encoding="utf-8")
        if output_dir.exists():
            output_dir.rename(backup_dir)
            backup_moved = True
            _validate_output_directory(backup_dir)
        staging_dir.rename(output_dir)
        staging_created = False
        if backup_moved:
            _remove_previous_reports(backup_dir)
    except Exception as exc:
        if staging_created:
            shutil.rmtree(staging_dir, ignore_errors=True)
        if backup_moved and not output_dir.exists():
            try:
                backup_dir.rename(output_dir)
                backup_moved = False
            except OSError:
                pass
        if backup_moved:
            raise ExportError(
                f"Could not write outputs to {output_dir}; previous reports remain at {backup_dir}"
            ) from exc
        raise ExportError(f"Could not atomically write outputs to {output_dir}: {exc}") from exc
    return final_outputs


def _remove_previous_reports(backup_dir: Path) -> None:
    paths = [
        *_output_paths(backup_dir).values(),
        backup_dir / ".gitkeep",
        backup_dir / MANAGED_MARKER,
    ]
    try:
        for path in paths:
            path.unlink(missing_ok=True)
        backup_dir.rmdir()
    except OSError:
        LOGGER.warning(
            "Could not remove previous report directory; contents remain at %s", backup_dir
        )


def _validate_output_directory(output_dir: Path) -> None:
    if output_dir.is_symlink():
        raise ExportError(f"Output directory must not be a symbolic link: {output_dir}")
    if not output_dir.exists():
        return
    entries = list(output_dir.iterdir())
    allowed = {path.name for path in _output_paths(output_dir).values()} | {
        ".gitkeep",
        MANAGED_MARKER,
    }
    if any(
        entry.name not in allowed or entry.is_symlink() or not entry.is_file() for entry in entries
    ):
        raise ExportError(f"Output directory contains unrecognized files: {output_dir}")
    marker = output_dir / MANAGED_MARKER
    if any(entry.name != ".gitkeep" for entry in entries) and (
        not marker.is_file() or marker.read_text(encoding="utf-8") != MANAGED_MARKER_CONTENT
    ):
        raise ExportError(f"Output directory is not managed by this pipeline: {output_dir}")


def write_rejected_orders(rejected: pd.DataFrame, path: Path) -> None:
    """Write diagnostics to a new path without replacing an existing file."""
    try:
        with tempfile.TemporaryDirectory(prefix=".sales-rejections-", dir=path.parent) as directory:
            staged = Path(directory) / "rejected_orders.csv"
            _for_export(rejected).to_csv(staged, index=False, date_format="%Y-%m-%d")
            os.link(staged, path)
    except OSError as exc:
        raise ExportError(f"Could not write rejected records to {path}: {exc}") from exc


def _output_paths(directory: Path) -> dict[str, Path]:
    return {
        "cleaned_orders": directory / "cleaned_orders.csv",
        "rejected_orders": directory / "rejected_orders.csv",
        "customer_summary": directory / "customer_summary.csv",
        "product_summary": directory / "product_summary.csv",
        "category_summary": directory / "category_summary.csv",
        "monthly_summary": directory / "monthly_summary.csv",
        "pipeline_summary": directory / "pipeline_summary.json",
    }


def _write_staged_outputs(
    outputs: dict[str, Path],
    summaries: SalesSummaries,
    cleaning: CleaningResult,
    report: dict[str, Any],
) -> None:
    _for_export(summaries.orders).to_csv(
        outputs["cleaned_orders"], index=False, date_format="%Y-%m-%d"
    )
    _for_export(cleaning.rejected).to_csv(
        outputs["rejected_orders"], index=False, date_format="%Y-%m-%d"
    )
    _for_export(summaries.by_customer).to_csv(outputs["customer_summary"], index=False)
    _for_export(summaries.by_product).to_csv(outputs["product_summary"], index=False)
    _for_export(summaries.by_category).to_csv(outputs["category_summary"], index=False)
    _for_export(summaries.by_month).to_csv(outputs["monthly_summary"], index=False)
    outputs["pipeline_summary"].write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


def _for_export(frame: pd.DataFrame) -> pd.DataFrame:
    return _sanitize_for_csv(frame.drop(columns=MONEY_INTERNAL_COLUMNS, errors="ignore"))


def _sanitize_for_csv(frame: pd.DataFrame) -> pd.DataFrame:
    """Neutralize formula-injection payloads in text columns before CSV export.

    Values in text/object columns that start with a spreadsheet formula
    trigger character are prefixed with a single quote, matching the
    standard CSV-injection mitigation. Numeric, date, and other non-text
    columns are left untouched.
    """
    sanitized = frame.copy()
    for column in sanitized.columns:
        if sanitized[column].dtype not in ("object", "string"):
            continue
        sanitized[column] = sanitized[column].map(_escape_formula_prefix)
    return sanitized


def _escape_formula_prefix(value: Any) -> Any:
    if isinstance(value, str) and value.startswith(_FORMULA_TRIGGER_CHARS):
        return "'" + value
    return value
