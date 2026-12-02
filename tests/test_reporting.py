import json

import pytest

from sales_pipeline.cleaning import clean_orders
from sales_pipeline.exceptions import ExportError
from sales_pipeline.reporting import build_pipeline_summary, write_outputs
from sales_pipeline.transformation import transform_orders
from sales_pipeline.validation import validate_orders


def build_report(source, validation, summaries):
    return build_pipeline_summary(
        source,
        validation,
        summaries,
        run_id="20260717T113000Z-a1b2c3",
        started_at="2026-07-17T11:30:00+00:00",
        completed_at="2026-07-17T11:30:00.420000+00:00",
        duration_seconds=0.42,
    )


def test_pipeline_summary_contains_quality_and_business_metrics(tmp_path, valid_orders):
    validation = validate_orders(valid_orders)
    cleaning = clean_orders(valid_orders, validation)
    summaries = transform_orders(cleaning.accepted)
    report = build_report(tmp_path / "source.csv", validation, summaries)
    assert report["run_id"] == "20260717T113000Z-a1b2c3"
    assert report["duration_seconds"] == 0.42
    assert report["total_orders"] == 2
    assert report["valid_orders"] == 2
    assert report["rejected_records"] == 0
    assert report["acceptance_rate"] == 1.0
    assert report["rejection_rate"] == 0.0
    assert report["gross_revenue"] == 70.0
    assert report["total_sales_revenue"] == 20.0
    assert report["recognized_revenue_rate"] == 0.2857
    assert report["average_order_value"] == 20.0
    assert report["best_selling_product"] == "Mouse"
    assert report["monthly_revenue"] == {"2026-01": 20.0, "2026-02": 0.0}
    assert report["order_status_distribution"] == {"completed": 1, "cancelled": 1}


@pytest.mark.parametrize(
    ("statuses", "expected_average"),
    [
        (["completed", "completed"], 50.0),
        (["completed", "shipped"], 50.0),
        (["completed", "cancelled"], 0.0),
        (["pending", "cancelled"], 0.0),
    ],
)
def test_average_order_value_includes_zero_price_qualifying_orders(
    tmp_path, valid_orders, statuses, expected_average
):
    valid_orders.loc[:, "status"] = statuses
    valid_orders.loc[:, "quantity"] = 1
    valid_orders.loc[:, "unit_price"] = [0.0, 100.0]
    validation = validate_orders(valid_orders)
    summaries = transform_orders(clean_orders(valid_orders, validation).accepted)

    report = build_report(tmp_path / "source.csv", validation, summaries)

    assert report["valid_orders"] == 2
    assert report["average_order_value"] == expected_average


def test_pipeline_summary_all_zero_revenue_orders(tmp_path, valid_orders):
    valid_orders.loc[:, "status"] = ["completed", "shipped"]
    valid_orders.loc[:, "unit_price"] = 0.0
    validation = validate_orders(valid_orders)
    cleaning = clean_orders(valid_orders, validation)
    summaries = transform_orders(cleaning.accepted)

    report = build_report(tmp_path / "source.csv", validation, summaries)

    assert report["valid_orders"] == 2
    assert report["total_sales_revenue"] == 0.0
    assert report["average_order_value"] == 0.0


def test_write_outputs_creates_named_artifacts(tmp_path, valid_orders):
    validation = validate_orders(valid_orders)
    cleaning = clean_orders(valid_orders, validation)
    summaries = transform_orders(cleaning.accepted)
    report = build_report(tmp_path / "source.csv", validation, summaries)
    outputs = write_outputs(summaries, cleaning, report, tmp_path / "reports")
    assert set(path.name for path in outputs.values()) == {
        "cleaned_orders.csv",
        "rejected_orders.csv",
        "customer_summary.csv",
        "product_summary.csv",
        "category_summary.csv",
        "monthly_summary.csv",
        "pipeline_summary.json",
    }
    assert all(path.exists() for path in outputs.values())
    assert json.loads(outputs["pipeline_summary"].read_text())["unique_customers"] == 2


def test_write_outputs_wraps_filesystem_errors(tmp_path, valid_orders):
    validation = validate_orders(valid_orders)
    cleaning = clean_orders(valid_orders, validation)
    summaries = transform_orders(cleaning.accepted)
    report = build_report(tmp_path / "source.csv", validation, summaries)
    output_file = tmp_path / "occupied"
    output_file.write_text("not a directory", encoding="utf-8")
    with pytest.raises(ExportError, match="not a directory"):
        write_outputs(summaries, cleaning, report, output_file)


def test_write_outputs_preserves_previous_set_when_staging_fails(
    tmp_path, valid_orders, monkeypatch
):
    validation = validate_orders(valid_orders)
    cleaning = clean_orders(valid_orders, validation)
    summaries = transform_orders(cleaning.accepted)
    report = build_report(tmp_path / "source.csv", validation, summaries)
    output_dir = tmp_path / "reports"
    write_outputs(summaries, cleaning, report, output_dir)
    previous = output_dir / "pipeline_summary.json"
    previous.write_text('{"run_id": "previous"}\n', encoding="utf-8")

    def fail_staging(*args, **kwargs):
        raise OSError("simulated staging failure")

    monkeypatch.setattr("sales_pipeline.reporting._write_staged_outputs", fail_staging)
    with pytest.raises(ExportError, match="atomically"):
        write_outputs(summaries, cleaning, report, output_dir)

    assert json.loads(previous.read_text())["run_id"] == "previous"
    assert not list(tmp_path.glob(".reports.staging-*"))


def test_write_outputs_atomically_replaces_previous_set(tmp_path, valid_orders):
    validation = validate_orders(valid_orders)
    cleaning = clean_orders(valid_orders, validation)
    summaries = transform_orders(cleaning.accepted)
    report = build_report(tmp_path / "source.csv", validation, summaries)
    output_dir = tmp_path / "reports"
    output_dir.mkdir()
    (output_dir / ".gitkeep").write_text("keep", encoding="utf-8")
    outputs = write_outputs(summaries, cleaning, report, output_dir)
    outputs["pipeline_summary"].write_text('{"run_id": "previous"}\n', encoding="utf-8")

    outputs = write_outputs(summaries, cleaning, report, output_dir)

    assert all(path.exists() for path in outputs.values())
    assert (output_dir / ".gitkeep").read_text() == "keep"
    assert json.loads(outputs["pipeline_summary"].read_text())["run_id"] == report["run_id"]
    assert not list(tmp_path.glob(".reports.backup-*"))


@pytest.mark.parametrize("kind", ["file", "directory", "symlink", "unmarked_report"])
def test_write_outputs_refuses_unmanaged_content(tmp_path, valid_orders, kind):
    validation = validate_orders(valid_orders)
    cleaning = clean_orders(valid_orders, validation)
    summaries = transform_orders(cleaning.accepted)
    report = build_report(tmp_path / "source.csv", validation, summaries)
    output_dir = tmp_path / "reports"
    output_dir.mkdir()
    if kind == "directory":
        (output_dir / "unrelated").mkdir()
    elif kind == "symlink":
        (output_dir / "cleaned_orders.csv").symlink_to(tmp_path / "elsewhere")
    else:
        name = "unrelated.txt" if kind == "file" else "pipeline_summary.json"
        (output_dir / name).write_text("keep", encoding="utf-8")

    with pytest.raises(ExportError):
        write_outputs(summaries, cleaning, report, output_dir)

    assert len(list(output_dir.iterdir())) == 1
    if kind in {"file", "unmarked_report"}:
        assert next(output_dir.iterdir()).read_text() == "keep"


def test_write_outputs_refuses_unknown_file_in_managed_directory(tmp_path, valid_orders):
    validation = validate_orders(valid_orders)
    cleaning = clean_orders(valid_orders, validation)
    summaries = transform_orders(cleaning.accepted)
    report = build_report(tmp_path / "source.csv", validation, summaries)
    output_dir = tmp_path / "reports"
    outputs = write_outputs(summaries, cleaning, report, output_dir)
    old_report = outputs["pipeline_summary"].read_bytes()
    unrelated = output_dir / "unrelated.txt"
    unrelated.write_text("keep", encoding="utf-8")

    with pytest.raises(ExportError, match="unrecognized"):
        write_outputs(summaries, cleaning, report, output_dir)

    assert unrelated.read_text() == "keep"
    assert outputs["pipeline_summary"].read_bytes() == old_report


def test_write_outputs_preserves_file_added_during_staging(tmp_path, valid_orders, monkeypatch):
    from sales_pipeline.reporting import _write_staged_outputs

    validation = validate_orders(valid_orders)
    cleaning = clean_orders(valid_orders, validation)
    summaries = transform_orders(cleaning.accepted)
    report = build_report(tmp_path / "source.csv", validation, summaries)
    output_dir = tmp_path / "reports"
    outputs = write_outputs(summaries, cleaning, report, output_dir)
    old_report = outputs["pipeline_summary"].read_bytes()

    def add_file_during_staging(*args):
        _write_staged_outputs(*args)
        (output_dir / "unrelated.txt").write_text("keep", encoding="utf-8")

    monkeypatch.setattr("sales_pipeline.reporting._write_staged_outputs", add_file_during_staging)
    with pytest.raises(ExportError, match="unrecognized"):
        write_outputs(summaries, cleaning, report, output_dir)

    assert (output_dir / "unrelated.txt").read_text() == "keep"
    assert outputs["pipeline_summary"].read_bytes() == old_report


def test_write_outputs_rejects_directory_replaced_by_symlink(tmp_path, valid_orders, monkeypatch):
    from sales_pipeline.reporting import _write_staged_outputs

    validation = validate_orders(valid_orders)
    cleaning = clean_orders(valid_orders, validation)
    summaries = transform_orders(cleaning.accepted)
    report = build_report(tmp_path / "source.csv", validation, summaries)
    output_dir = tmp_path / "reports"
    outputs = write_outputs(summaries, cleaning, report, output_dir)
    previous = outputs["pipeline_summary"].read_bytes()
    saved_dir = tmp_path / "saved"

    def replace_dir_during_staging(*args):
        _write_staged_outputs(*args)
        output_dir.rename(saved_dir)
        output_dir.symlink_to(saved_dir, target_is_directory=True)

    monkeypatch.setattr(
        "sales_pipeline.reporting._write_staged_outputs", replace_dir_during_staging
    )
    with pytest.raises(ExportError, match="symbolic link"):
        write_outputs(summaries, cleaning, report, output_dir)

    assert output_dir.is_symlink()
    assert (saved_dir / "pipeline_summary.json").read_bytes() == previous


def test_write_outputs_preserves_previous_set_when_replacement_fails(
    tmp_path, valid_orders, monkeypatch
):
    validation = validate_orders(valid_orders)
    cleaning = clean_orders(valid_orders, validation)
    summaries = transform_orders(cleaning.accepted)
    report = build_report(tmp_path / "source.csv", validation, summaries)
    output_dir = tmp_path / "reports"
    outputs = write_outputs(summaries, cleaning, report, output_dir)
    previous = outputs["pipeline_summary"].read_bytes()
    original_rename = type(output_dir).rename

    def fail_staging_rename(path, target):
        if ".staging-" in path.name:
            raise OSError("simulated rename failure")
        return original_rename(path, target)

    monkeypatch.setattr(type(output_dir), "rename", fail_staging_rename)
    with pytest.raises(ExportError, match="atomically"):
        write_outputs(summaries, cleaning, report, output_dir)

    assert outputs["pipeline_summary"].read_bytes() == previous
    assert not list(tmp_path.glob(".reports.staging-*"))
    assert not list(tmp_path.glob(".reports.backup-*"))


def test_write_outputs_reports_backup_when_restore_fails(tmp_path, valid_orders, monkeypatch):
    validation = validate_orders(valid_orders)
    cleaning = clean_orders(valid_orders, validation)
    summaries = transform_orders(cleaning.accepted)
    report = build_report(tmp_path / "source.csv", validation, summaries)
    output_dir = tmp_path / "reports"
    outputs = write_outputs(summaries, cleaning, report, output_dir)
    previous = outputs["pipeline_summary"].read_bytes()
    backup_dir = tmp_path / f".reports.backup-{report['run_id']}"
    original_rename = type(output_dir).rename

    def fail_staging_and_restore(path, target):
        if ".staging-" in path.name or path == backup_dir:
            raise OSError("simulated rename failure")
        return original_rename(path, target)

    monkeypatch.setattr(type(output_dir), "rename", fail_staging_and_restore)
    with pytest.raises(ExportError, match="previous reports remain at") as error:
        write_outputs(summaries, cleaning, report, output_dir)

    assert str(backup_dir) in str(error.value)
    assert (backup_dir / "pipeline_summary.json").read_bytes() == previous


def test_write_outputs_preserves_unknown_file_added_to_backup(tmp_path, valid_orders, monkeypatch):
    validation = validate_orders(valid_orders)
    cleaning = clean_orders(valid_orders, validation)
    summaries = transform_orders(cleaning.accepted)
    report = build_report(tmp_path / "source.csv", validation, summaries)
    output_dir = tmp_path / "reports"
    write_outputs(summaries, cleaning, report, output_dir)
    backup_dir = tmp_path / f".reports.backup-{report['run_id']}"
    original_rename = type(output_dir).rename

    def add_file_after_replacement(path, target):
        result = original_rename(path, target)
        if ".staging-" in path.name:
            (backup_dir / "unrelated.txt").write_text("keep", encoding="utf-8")
        return result

    monkeypatch.setattr(type(output_dir), "rename", add_file_after_replacement)
    write_outputs(summaries, cleaning, report, output_dir)

    assert (backup_dir / "unrelated.txt").read_text() == "keep"
    assert (output_dir / "pipeline_summary.json").exists()


def test_write_outputs_does_not_delete_existing_staging_directory(tmp_path, valid_orders):
    validation = validate_orders(valid_orders)
    cleaning = clean_orders(valid_orders, validation)
    summaries = transform_orders(cleaning.accepted)
    report = build_report(tmp_path / "source.csv", validation, summaries)
    staging = tmp_path / f".reports.staging-{report['run_id']}"
    staging.mkdir()
    keep = staging / "unrelated.txt"
    keep.write_text("keep", encoding="utf-8")

    with pytest.raises(ExportError):
        write_outputs(summaries, cleaning, report, tmp_path / "reports")

    assert keep.read_text() == "keep"


def test_write_outputs_does_not_delete_existing_backup_directory(tmp_path, valid_orders):
    validation = validate_orders(valid_orders)
    cleaning = clean_orders(valid_orders, validation)
    summaries = transform_orders(cleaning.accepted)
    report = build_report(tmp_path / "source.csv", validation, summaries)
    backup = tmp_path / f".reports.backup-{report['run_id']}"
    backup.mkdir()
    keep = backup / "unrelated.txt"
    keep.write_text("keep", encoding="utf-8")

    with pytest.raises(ExportError, match="Backup path already exists"):
        write_outputs(summaries, cleaning, report, tmp_path / "reports")

    assert keep.read_text() == "keep"
