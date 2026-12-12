from decimal import Decimal

import pytest

from billing.invoice import Line, apply_vat, invoice_total
from billing.rounding import round_money


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2.344", "2.34"),
        ("2.346", "2.35"),
        ("2.345", "2.34"),
        ("2.355", "2.36"),
        ("0.125", "0.12"),
        ("0.135", "0.14"),
        ("-2.345", "-2.34"),
    ],
)
def test_round_money(value, expected):
    assert round_money(Decimal(value)) == Decimal(expected)


def test_invoice_total_rounds_each_line_half_even():
    lines = [Line("tornillo", Decimal("0.125"), 1), Line("tuerca", Decimal("1.00"), 2)]
    assert invoice_total(lines) == Decimal("2.12")


def test_apply_vat_default_rate():
    assert apply_vat(Decimal("10.25")) == Decimal("12.40")


def test_apply_vat_half_cent_goes_to_even():
    assert apply_vat(Decimal("0.50"), Decimal("0.25")) == Decimal("0.62")
