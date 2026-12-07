from decimal import Decimal

from billing.invoice import Line, apply_vat, invoice_total


def test_invoice_total_rounds_each_line():
    lines = [Line("tornillo", Decimal("0.125"), 1), Line("tuerca", Decimal("1.00"), 2)]
    assert invoice_total(lines) == Decimal("2.13")


def test_apply_vat_uses_default_rate():
    assert apply_vat(Decimal("100")) == Decimal("121.00")
