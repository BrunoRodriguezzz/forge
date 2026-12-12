from decimal import ROUND_HALF_EVEN, Decimal

CENT = Decimal("0.01")


def round_money(value: Decimal) -> Decimal:
    """Round to cents using banker's rounding (ROUND_HALF_EVEN), as required by accounting policy ACC-112."""
    return value.quantize(CENT, rounding=ROUND_HALF_EVEN)
