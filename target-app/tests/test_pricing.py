"""Tests for the pricing service."""

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pytest
from services.pricing import apply_discount, calculate_total


# ---------------------------------------------------------------------------
# apply_discount
# ---------------------------------------------------------------------------

class TestApplyDiscount:
    def test_ten_percent(self):
        assert apply_discount(100.0, 0.10) == pytest.approx(90.0)

    def test_fifty_percent(self):
        assert apply_discount(200.0, 0.50) == pytest.approx(100.0)

    def test_zero_discount(self):
        assert apply_discount(49.99, 0.0) == pytest.approx(49.99)

    def test_full_discount(self):
        assert apply_discount(75.0, 1.0) == pytest.approx(0.0)

    def test_valid_discount_code(self):
        assert apply_discount(100.0, "SAVE20") == pytest.approx(80.0)

    def test_unknown_discount_code_returns_original_price(self):
        assert apply_discount(100.0, "UNKNOWN") == pytest.approx(100.0)


# ---------------------------------------------------------------------------
# calculate_total — normal cases
# ---------------------------------------------------------------------------

class TestCalculateTotal:
    def test_single_item_no_discount(self):
        result = calculate_total([{"product_id": "PROD-001", "quantity": 2}])
        assert result["subtotal"] == pytest.approx(59.98)
        assert result["discount_amount"] == 0.0
        assert result["total"] == pytest.approx(59.98)

    def test_multiple_items(self):
        items = [
            {"product_id": "PROD-001", "quantity": 1},
            {"product_id": "PROD-003", "quantity": 3},
        ]
        result = calculate_total(items)
        expected = 29.99 + 49.99 * 3
        assert result["subtotal"] == pytest.approx(expected)
        assert result["total"] == pytest.approx(expected)

    def test_valid_discount_code(self):
        items = [{"product_id": "PROD-002", "quantity": 1}]
        result = calculate_total(items, discount_code="SAVE10")
        assert result["subtotal"] == pytest.approx(89.99)
        assert result["discount_amount"] == pytest.approx(9.0)
        assert result["total"] == pytest.approx(80.99)

    def test_unknown_discount_code_treated_as_zero(self):
        """An unrecognized discount code should NOT crash — just no discount."""
        items = [{"product_id": "PROD-001", "quantity": 1}]
        result = calculate_total(items, discount_code="BOGUS")
        assert result["subtotal"] == pytest.approx(29.99)
        assert result["discount_amount"] == 0.0
        assert result["total"] == pytest.approx(29.99)

    def test_line_items_populated(self):
        items = [{"product_id": "PROD-005", "quantity": 2}]
        result = calculate_total(items)
        assert len(result["line_items"]) == 1
        line = result["line_items"][0]
        assert line["product_id"] == "PROD-005"
        assert line["quantity"] == 2
        assert line["unit_price"] == pytest.approx(59.99)
        assert line["line_total"] == pytest.approx(119.98)


# ---------------------------------------------------------------------------
# calculate_total — error cases
# ---------------------------------------------------------------------------

class TestCalculateTotalErrors:
    def test_unknown_product_raises(self):
        with pytest.raises(ValueError, match="Unknown product"):
            calculate_total([{"product_id": "NOPE", "quantity": 1}])

    def test_zero_quantity_raises(self):
        with pytest.raises(ValueError, match="Quantity must be >= 1"):
            calculate_total([{"product_id": "PROD-001", "quantity": 0}])

    def test_empty_items_raises(self):
        with pytest.raises(ValueError, match="at least one item"):
            calculate_total([])
