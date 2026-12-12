from decimal import Decimal
from pathlib import Path

import pytest

from ledger.parsing import parse_amount
from ledger.report import load_entries, main, total


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("250,00", Decimal("250.00")),
        ("1.234,56", Decimal("1234.56")),
        ("12.500,00", Decimal("12500.00")),
        ("1.000.000,01", Decimal("1000000.01")),
        (" 980,44 ", Decimal("980.44")),
        ("-1.234,56", Decimal("-1234.56")),
    ],
)
def test_parse_amount(raw, expected):
    assert parse_amount(raw) == expected


CSV = "concepto;monto\nExpensas;250,00\nSeguro;1.234,56\nLuz;980,44\nAlquiler;12.500,00\n"


def test_load_entries_keeps_amounts_with_thousands(tmp_path: Path):
    path = tmp_path / "marzo.csv"
    path.write_text(CSV, encoding="utf-8")
    assert len(load_entries(path)) == 4


def test_total_of_march(tmp_path: Path):
    path = tmp_path / "marzo.csv"
    path.write_text(CSV, encoding="utf-8")
    assert total(load_entries(path)) == Decimal("14965.00")


def test_cli_prints_march_total(tmp_path: Path, capsys):
    path = tmp_path / "marzo.csv"
    path.write_text(CSV, encoding="utf-8")
    main(["report", str(path)])
    assert capsys.readouterr().out.strip() == "Total: 14.965,00"
