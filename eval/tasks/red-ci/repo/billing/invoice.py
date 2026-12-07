from dataclasses import dataclass
from decimal import Decimal

from billing.rounding import round_money

DEFAULT_VAT_RATE = Decimal("0.21")


@dataclass(frozen=True)
class Line:
    description: str
    unit_price: Decimal
    quantity: int


def line_total(line: Line) -> Decimal:
    return round_money(line.unit_price * line.quantity)


def invoice_total(lines: list[Line]) -> Decimal:
    return sum((line_total(line) for line in lines), Decimal("0"))


def apply_vat(amount: Decimal, rate: Decimal = DEFAULT_VAT_RATE) -> Decimal:
    return round_money(amount * (1 + rate))
