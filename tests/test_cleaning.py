import pandas as pd

from sales_pipeline.cleaning import clean_orders
from sales_pipeline.validation import validate_orders


def test_clean_orders_normalizes_accepted_values(valid_orders):
    result = clean_orders(valid_orders, validate_orders(valid_orders))
    assert len(result.accepted) == 2
    assert result.accepted.loc[0, "product_name"] == "Mouse"
    assert result.accepted.loc[0, "status"] == "completed"
    assert pd.api.types.is_datetime64_any_dtype(result.accepted["order_date"])


def test_clean_orders_quarantines_multiple_quality_issues(valid_orders):
    bad = valid_orders.iloc[[0]].copy()
    bad.loc[:, "customer_id"] = None
    bad.loc[:, "quantity"] = -1
    bad.loc[:, "status"] = "unknown"
    data = pd.concat([valid_orders, bad], ignore_index=True)
    result = clean_orders(data, validate_orders(data))
    assert len(result.rejected) == 1
    reasons = result.rejected.loc[0, "rejection_reasons"]
    assert "missing_customer_id" in reasons
    assert "non_positive_quantity" in reasons
    assert "unsupported_status" in reasons


def test_clean_orders_isolates_duplicate_rows_and_order_ids(valid_orders):
    data = pd.concat(
        [valid_orders, valid_orders.iloc[[0]], valid_orders.iloc[[0]]], ignore_index=True
    )
    validation = validate_orders(data)
    result = clean_orders(data, validation)
    assert len(result.accepted) == 2
    assert len(result.rejected) == 2
    assert validation.issue_counts["duplicate_row"] == 2
    assert validation.issue_counts["duplicate_order_id"] == 2
    assert result.rejected["rejection_reasons"].tolist() == ["duplicate_row;duplicate_order_id"] * 2


def test_repeated_id_with_different_values_has_one_rejection_reason(valid_orders):
    repeated = valid_orders.iloc[[0]].copy()
    repeated["quantity"] = repeated["quantity"] + 1
    data = pd.concat([valid_orders, repeated], ignore_index=True)

    result = clean_orders(data, validate_orders(data))

    assert result.rejected["rejection_reasons"].tolist() == ["duplicate_order_id"]


def test_invalid_first_row_does_not_block_later_valid_order_id(valid_orders):
    invalid = valid_orders.iloc[[0]].copy()
    invalid.loc[:, "quantity"] = 0
    valid = valid_orders.iloc[[0]].copy()
    data = pd.concat([invalid, valid], ignore_index=True)

    validation = validate_orders(data)
    result = clean_orders(data, validation)

    assert len(result.accepted) == 1
    assert len(result.rejected) == 1
    assert "non_positive_quantity" in result.rejected.loc[0, "rejection_reasons"]
    assert validation.issue_counts.get("duplicate_order_id", 0) == 0
