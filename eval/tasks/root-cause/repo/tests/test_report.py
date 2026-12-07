from decimal import Decimal

from ledger.parsing import parse_amount
from ledger.report import Entry, format_amount, total


def test_parses_amount_with_decimal_comma():
    assert parse_amount("250,00") == Decimal("250.00")


def test_total_sums_all_entries():
    entries = [Entry("a", Decimal("10.50")), Entry("b", Decimal("2.25"))]
    assert total(entries) == Decimal("12.75")


def test_format_groups_thousands_with_dots():
    assert format_amount(Decimal("14965")) == "14.965,00"
