import csv
import sys
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

from ledger.parsing import parse_amount


@dataclass(frozen=True)
class Entry:
    concept: str
    amount: Decimal


def load_entries(path: Path) -> list[Entry]:
    entries = []
    with path.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f, delimiter=";"):
            try:
                amount = parse_amount(row["monto"].replace(".", ""))
            except InvalidOperation:
                continue
            entries.append(Entry(row["concepto"], amount))
    return entries


def total(entries: list[Entry]) -> Decimal:
    return sum((entry.amount for entry in entries), Decimal("0"))


def format_amount(value: Decimal) -> str:
    integer, _, cents = f"{value:.2f}".partition(".")
    groups = f"{int(integer):,}".replace(",", ".")
    return f"{groups},{cents}"


def main(argv: list[str]) -> None:
    entries = load_entries(Path(argv[1]))
    print(f"Total: {format_amount(total(entries))}")


if __name__ == "__main__":
    main(sys.argv)
