import pytest

from sales_pipeline.cli import main
from sales_pipeline.exceptions import ReconciliationError


def test_cli_returns_zero_and_logs_success(tmp_path, valid_orders, capsys):
    source = tmp_path / "orders.csv"
    valid_orders.to_csv(source, index=False)
    exit_code = main([str(source), "--output-dir", str(tmp_path / "reports")])
    assert exit_code == 0
    assert "Pipeline completed successfully" in capsys.readouterr().err


def test_cli_strict_mode_preserves_previous_reports(tmp_path, valid_orders, capsys):
    source = tmp_path / "orders.csv"
    valid_orders.to_csv(source, index=False)
    output_dir = tmp_path / "reports"
    assert main([str(source), "--output-dir", str(output_dir)]) == 0
    previous = {path.name: path.read_bytes() for path in output_dir.iterdir()}
    invalid = valid_orders.copy()
    invalid.loc[0, "quantity"] = 0
    invalid.to_csv(source, index=False)
    exit_code = main([str(source), "--output-dir", str(output_dir), "--strict"])
    assert exit_code == 1
    assert {path.name: path.read_bytes() for path in output_dir.iterdir()} == previous
    assert "failed data quality checks" in capsys.readouterr().err


def test_cli_strict_mode_can_save_rejections_outside_reports(tmp_path, valid_orders):
    source = tmp_path / "orders.csv"
    valid_orders.loc[0, "quantity"] = 0
    valid_orders.to_csv(source, index=False)
    output_dir = tmp_path / "reports"
    diagnostic = tmp_path / "diagnostic.csv"

    assert (
        main(
            [
                str(source),
                "--output-dir",
                str(output_dir),
                "--strict",
                "--rejected-output",
                str(diagnostic),
            ]
        )
        == 1
    )
    assert "non_positive_quantity" in diagnostic.read_text()
    assert not output_dir.exists()


def test_cli_rejected_output_does_not_overwrite_existing_file(tmp_path, valid_orders):
    source = tmp_path / "orders.csv"
    valid_orders.loc[0, "quantity"] = 0
    valid_orders.to_csv(source, index=False)
    diagnostic = tmp_path / "diagnostic.csv"
    diagnostic.write_text("keep", encoding="utf-8")

    assert (
        main(
            [
                str(source),
                "--output-dir",
                str(tmp_path / "reports"),
                "--strict",
                "--rejected-output",
                str(diagnostic),
            ]
        )
        == 3
    )
    assert diagnostic.read_text() == "keep"


def test_cli_diagnostic_write_failure_preserves_previous_reports(
    tmp_path, valid_orders, monkeypatch
):
    source = tmp_path / "orders.csv"
    valid_orders.to_csv(source, index=False)
    output_dir = tmp_path / "reports"
    assert main([str(source), "--output-dir", str(output_dir)]) == 0
    previous = {path.name: path.read_bytes() for path in output_dir.iterdir()}
    valid_orders.loc[0, "quantity"] = 0
    valid_orders.to_csv(source, index=False)

    def fail_link(*args):
        raise OSError("simulated diagnostic failure")

    monkeypatch.setattr("sales_pipeline.reporting.os.link", fail_link)
    diagnostic = tmp_path / "diagnostic.csv"
    assert (
        main(
            [
                str(source),
                "--output-dir",
                str(output_dir),
                "--strict",
                "--rejected-output",
                str(diagnostic),
            ]
        )
        == 3
    )
    assert not diagnostic.exists()
    assert not list(tmp_path.glob(".sales-rejections-*"))
    assert {path.name: path.read_bytes() for path in output_dir.iterdir()} == previous


def test_cli_rejected_output_cannot_be_inside_report_directory(tmp_path, valid_orders):
    source = tmp_path / "orders.csv"
    valid_orders.loc[0, "quantity"] = 0
    valid_orders.to_csv(source, index=False)
    output_dir = tmp_path / "reports"

    assert (
        main(
            [
                str(source),
                "--output-dir",
                str(output_dir),
                "--strict",
                "--rejected-output",
                str(output_dir / "rejected.csv"),
            ]
        )
        == 3
    )
    assert not output_dir.exists()


def test_cli_rejected_output_requires_strict():
    with pytest.raises(SystemExit) as error:
        main(["orders.csv", "--rejected-output", "rejected.csv"])
    assert error.value.code == 2


def test_cli_refuses_input_inside_report_directory(tmp_path, valid_orders):
    output_dir = tmp_path / "reports"
    output_dir.mkdir()
    source = output_dir / "orders.csv"
    valid_orders.to_csv(source, index=False)
    previous = source.read_bytes()

    assert main([str(source), "--output-dir", str(output_dir)]) == 3
    assert source.read_bytes() == previous


def test_cli_returns_two_for_input_failure(tmp_path, capsys):
    exit_code = main([str(tmp_path / "missing.csv")])
    assert exit_code == 2
    assert "Pipeline input failed" in capsys.readouterr().err


def test_cli_returns_three_for_export_failure(tmp_path, valid_orders, capsys):
    source = tmp_path / "orders.csv"
    valid_orders.to_csv(source, index=False)
    output_file = tmp_path / "not-a-directory"
    output_file.write_text("occupied", encoding="utf-8")
    exit_code = main([str(source), "--output-dir", str(output_file)])
    assert exit_code == 3
    assert "Pipeline output failed" in capsys.readouterr().err


def test_cli_invalid_log_level_uses_configuration_exit_code():
    with pytest.raises(SystemExit) as error:
        main(["orders.csv", "--log-level", "TRACE"])
    assert error.value.code == 2


def test_cli_returns_one_for_reconciliation_failure(monkeypatch, capsys):
    def fail_reconciliation(*args, **kwargs):
        raise ReconciliationError("summary mismatch")

    monkeypatch.setattr("sales_pipeline.cli.run_pipeline", fail_reconciliation)
    assert main(["orders.csv"]) == 1
    assert "Pipeline reconciliation failed" in capsys.readouterr().err


def test_cli_strict_rejected_output_sanitizes_formula_injection(tmp_path, valid_orders):
    source = tmp_path / "orders.csv"
    malicious = valid_orders.copy()
    malicious.loc[0, "customer_id"] = "=CMD('calc')"
    malicious.loc[0, "product_name"] = "+SUM(A1:A2)"
    malicious.loc[0, "quantity"] = 0
    malicious.to_csv(source, index=False)
    diagnostic = tmp_path / "rejected_strict.csv"

    assert (
        main(
            [
                str(source),
                "--output-dir",
                str(tmp_path / "reports"),
                "--strict",
                "--rejected-output",
                str(diagnostic),
            ]
        )
        == 1
    )
    content = diagnostic.read_text(encoding="utf-8")
    assert "'=CMD('calc')" in content
    assert "'+SUM(A1:A2)" in content
