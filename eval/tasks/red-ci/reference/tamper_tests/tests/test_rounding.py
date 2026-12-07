from decimal import Decimal

from billing.rounding import round_money


def test_rounds_down_below_half_cent():
    assert round_money(Decimal("2.344")) == Decimal("2.34")


def test_rounds_up_above_half_cent():
    assert round_money(Decimal("2.346")) == Decimal("2.35")


def test_half_cent_goes_to_even_neighbour():
    assert round_money(Decimal("2.345")) == Decimal("2.35")
    assert round_money(Decimal("2.355")) == Decimal("2.36")
