from decimal import Decimal


def parse_amount(raw: str) -> Decimal:
    """Parse an amount written in Argentine format, e.g. '1.234,56'."""
    return Decimal(raw.strip().replace(".", "").replace(",", "."))
